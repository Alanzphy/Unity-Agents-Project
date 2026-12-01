"""Python entry point for Unity: FastAPI app that implements docs/api.md (ADR 0007).

Run from the repo root:

    uvicorn server:app --reload        # http://127.0.0.1:8000, try it at /docs

Status: **skeleton**. The request/response models mirror ``docs/api.md`` so the Unity bridge can
be built against the real endpoints now.

- ``POST /mission`` is real: zones come from ``agents.central_control`` (partition + assignment).
- ``POST /step`` is a **stub** until the AgentPy model and ``VisionNode`` are wired in: each
  drone flies to its zone center at its current altitude and hovers there; no detections or
  events yet; ``status`` is ``searching`` until ``time_limit``, then ``timeout``.
"""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

from agents.central_control import assign_zones, parse_priority, partition_area
from agents.domain import Bounds
from agents.domain import Vec3 as DomainVec3

Vec3 = Annotated[list[float], Field(min_length=3, max_length=3)]
Quaternion = Annotated[list[float], Field(min_length=4, max_length=4)]

STUB_SPEED = 4.0
"""m/s used by the stub ``goto`` commands."""

STUB_ARRIVAL_RADIUS = 1.0
"""Horizontal distance (m) at which the stub considers a drone arrived and makes it hover."""


# --- POST /mission -----------------------------------------------------------------------------


class Area(BaseModel):
    min: Vec3
    max: Vec3

    @model_validator(mode="after")
    def _min_le_max(self) -> Area:
        if any(lo > hi for lo, hi in zip(self.min, self.max, strict=True)):
            raise ValueError("area.min must be <= area.max on every axis")
        return self


class DroneStart(BaseModel):
    id: str
    position: Vec3


class MissionRequest(BaseModel):
    description: str
    area: Area
    drones: list[DroneStart] = Field(min_length=1)
    tick_interval: float = Field(gt=0)
    time_limit: float = Field(gt=0)

    @model_validator(mode="after")
    def _unique_drone_ids(self) -> MissionRequest:
        ids = [drone.id for drone in self.drones]
        if len(set(ids)) != len(ids):
            raise ValueError("drone ids must be unique")
        return self


class ZoneOut(BaseModel):
    id: str
    drone_id: str
    min: Vec3
    max: Vec3


class MissionResponse(BaseModel):
    mission_id: str
    zones: list[ZoneOut]


# --- POST /step --------------------------------------------------------------------------------


class Camera(BaseModel):
    width: int
    height: int
    fov_deg: float
    position: Vec3
    rotation: Quaternion
    image_jpeg_b64: str


class DroneState(BaseModel):
    id: str
    position: Vec3
    velocity: Vec3
    battery: float
    collided: bool
    camera: Camera


class StepRequest(BaseModel):
    mission_id: str
    tick: int = Field(ge=0)
    sim_time: float = Field(ge=0)
    drones: list[DroneState]


class Command(BaseModel):
    drone_id: str
    type: Literal["goto", "hover", "return_home"]
    target: Vec3 | None = None
    speed: float | None = None


class DetectionOut(BaseModel):
    drone_id: str
    bbox: Annotated[list[int], Field(min_length=4, max_length=4)]
    confidence: float
    match_score: float
    world_position: Vec3


class MissionState(BaseModel):
    status: Literal["searching", "confirming", "found", "not_found", "timeout"]
    coverage: float
    collisions: int


class StepResponse(BaseModel):
    tick: int
    commands: list[Command]
    detections: list[DetectionOut]
    events: list[dict[str, Any]]
    mission: MissionState


# --- App ---------------------------------------------------------------------------------------


class _State:
    """Running mission. One mission at a time (single uvicorn worker)."""

    def __init__(self) -> None:
        self.missions_started = 0
        self.mission_id: str | None = None
        self.time_limit = 0.0
        self.zone_centers: dict[str, tuple[float, float]] = {}


_state = _State()


def reset_state() -> None:
    """Forget the running mission (used by tests)."""
    global _state
    _state = _State()


app = FastAPI(title="MAV swarm API", description="Contract: docs/api.md")


@app.post("/mission", response_model=MissionResponse)
def start_mission(request: MissionRequest) -> MissionResponse:
    area = Bounds.from_lists(request.area.min, request.area.max)
    bounds = partition_area(area, len(request.drones), parse_priority(request.description))
    zones = assign_zones(
        bounds,
        [drone.id for drone in request.drones],
        [DomainVec3.from_list(drone.position) for drone in request.drones],
    )

    _state.missions_started += 1
    _state.mission_id = f"m-{_state.missions_started:03d}"
    _state.time_limit = request.time_limit
    _state.zone_centers = {
        zone.drone_id: (zone.bounds.center.x, zone.bounds.center.z) for zone in zones
    }
    return MissionResponse(
        mission_id=_state.mission_id,
        zones=[
            ZoneOut(
                id=zone.id,
                drone_id=zone.drone_id,
                min=zone.bounds.min.to_list(),
                max=zone.bounds.max.to_list(),
            )
            for zone in zones
        ],
    )


@app.post("/step", response_model=StepResponse, response_model_exclude_none=True)
def step(request: StepRequest) -> StepResponse:
    if _state.mission_id is None or request.mission_id != _state.mission_id:
        raise HTTPException(
            status_code=409,
            detail=f"mission_id {request.mission_id!r} does not match the running mission "
            f"({_state.mission_id!r})",
        )

    timed_out = request.sim_time >= _state.time_limit
    commands = [_stub_command(drone, timed_out) for drone in request.drones]
    return StepResponse(
        tick=request.tick,
        commands=commands,
        detections=[],
        events=[],
        mission=MissionState(
            status="timeout" if timed_out else "searching",
            coverage=0.0,
            collisions=sum(drone.collided for drone in request.drones),
        ),
    )


def _stub_command(drone: DroneState, timed_out: bool) -> Command:
    """Fly to the zone center at the current altitude; hover when there or when time is up."""
    center = _state.zone_centers.get(drone.id)
    if timed_out or center is None:
        return Command(drone_id=drone.id, type="hover")

    x, y, z = drone.position
    if math.hypot(center[0] - x, center[1] - z) <= STUB_ARRIVAL_RADIUS:
        return Command(drone_id=drone.id, type="hover")
    return Command(
        drone_id=drone.id, type="goto", target=[center[0], y, center[1]], speed=STUB_SPEED
    )
