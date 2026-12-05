"""Python entry point for Unity: FastAPI app that implements docs/api.md (ADR 0007).

Run from the repo root:

    uvicorn server:app --reload        # http://127.0.0.1:8000, try it at /docs

- ``POST /mission`` creates the AgentPy ``SwarmModel`` (``agents/``): zone partition and
  assignment, one MAV agent per drone.
- ``POST /step`` runs exactly one ``model.sim_step()`` per Unity tick (ADR 0003): each drone
  patrols its zone (lawnmower at ``PATROL_ALTITUDE``); ``coverage`` and ``status``
  (``searching``, ``timeout``, ``not_found``) come from the model. No detections or events yet:
  ``VisionNode`` and the consensus protocol are wired in later.

Demo mode, to test the Unity side without vision (``STUB_DEMO=1 uvicorn server:app``): the
scripted stub instead of the model. Each drone flies to its zone center and hovers; every
20 ticks one drone (in turn) reports a detection at its zone center, then the protocol plays
``confirm_request`` -> ``vote`` from the others -> ``target_confirmed``; ``coverage`` grows with
``sim_time``; at ``time_limit`` every drone gets ``return_home``. Only event types with an
example in ``docs/api.md`` are emitted.
"""

from __future__ import annotations

import math
import os
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

from agents.central_control import CONTROL_ID
from agents.domain import Bounds, MissionDescription
from agents.domain import Vec3 as DomainVec3
from agents.model import SwarmModel

Vec3 = Annotated[list[float], Field(min_length=3, max_length=3)]
Quaternion = Annotated[list[float], Field(min_length=4, max_length=4)]

STUB_SPEED = 4.0
"""m/s used by the stub ``goto`` commands."""

STUB_ARRIVAL_RADIUS = 1.0
"""Horizontal distance (m) at which the stub considers a drone arrived and makes it hover."""

DEMO_CYCLE_TICKS = 20
"""Demo mode: one detection/confirmation sequence every this many ticks (10 s at 0.5 s/tick)."""

DEMO_DETECT_PHASE = 5
"""Demo mode: tick within the cycle with the detection; votes and confirmation follow."""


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
        if CONTROL_ID in ids:
            raise ValueError(f"drone id {CONTROL_ID!r} is reserved for CentralControl")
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
        self.model: SwarmModel | None = None


_state = _State()


def reset_state() -> None:
    """Forget the running mission (used by tests)."""
    global _state
    _state = _State()


app = FastAPI(title="MAV swarm API", description="Contract: docs/api.md")


@app.post("/mission", response_model=MissionResponse)
def start_mission(request: MissionRequest) -> MissionResponse:
    drone_ids = [drone.id for drone in request.drones]
    mission = MissionDescription(
        description=request.description,
        area=Bounds.from_lists(request.area.min, request.area.max),
        drone_ids=drone_ids,
        drone_positions=[DomainVec3.from_list(drone.position) for drone in request.drones],
        tick_interval=request.tick_interval,
        time_limit=request.time_limit,
    )
    model = SwarmModel({"drone_ids": drone_ids})
    model.sim_setup()  # never model.run(): Unity drives the steps (ADR 0003)
    zones = model.start_mission(mission)

    _state.missions_started += 1
    _state.mission_id = f"m-{_state.missions_started:03d}"
    _state.time_limit = request.time_limit
    _state.model = model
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

    if not _demo_enabled() and _state.model is not None:
        _state.model.apply_unity_state(request.model_dump())
        _state.model.sim_step()
        return StepResponse(**_state.model.collect_reply())
    return _demo_step(request)


def _demo_step(request: StepRequest) -> StepResponse:
    """Scripted reply for STUB_DEMO=1 (see module docstring)."""
    detections: list[DetectionOut] = []
    events: list[dict[str, Any]] = []
    status: str = "searching"

    if request.sim_time >= _state.time_limit:
        status = "timeout"
        commands = [Command(drone_id=drone.id, type="return_home") for drone in request.drones]
    else:
        commands = [_stub_command(drone) for drone in request.drones]
        detections, events, status = _demo_protocol(request)

    return StepResponse(
        tick=request.tick,
        commands=commands,
        detections=detections,
        events=events,
        mission=MissionState(
            status=status,
            coverage=min(1.0, request.sim_time / _state.time_limit),
            collisions=sum(drone.collided for drone in request.drones),
        ),
    )


def _demo_enabled() -> bool:
    return os.environ.get("STUB_DEMO") == "1"


def _demo_protocol(request: StepRequest) -> tuple[list[DetectionOut], list[dict[str, Any]], str]:
    """Scripted detection -> confirm_request -> votes -> target_confirmed (demo mode only)."""
    drone_ids = sorted(drone.id for drone in request.drones if drone.id in _state.zone_centers)
    cycle, tick_in_cycle = divmod(request.tick, DEMO_CYCLE_TICKS)
    phase = tick_in_cycle - DEMO_DETECT_PHASE
    if not drone_ids or phase not in (0, 1, 2):
        return [], [], "searching"

    detector = drone_ids[cycle % len(drone_ids)]
    center_x, center_z = _state.zone_centers[detector]
    target = [center_x, 0.0, center_z]
    voters = [drone_id for drone_id in drone_ids if drone_id != detector]

    if phase == 0:
        detection = DetectionOut(
            drone_id=detector,
            bbox=[312, 140, 380, 300],
            confidence=0.62,
            match_score=0.71,
            world_position=target,
        )
        event = {"type": "confirm_request", "from": detector, "position": target}
        return [detection], [event], "confirming"
    if phase == 1:
        votes = [{"type": "vote", "from": v, "yes": True, "confidence": 0.81} for v in voters]
        return [], votes, "confirming"
    confirmed = {"type": "target_confirmed", "position": target, "votes": 1 + len(voters)}
    return [], [confirmed], "found"


def _stub_command(drone: DroneState) -> Command:
    """Fly to the zone center at the current altitude; hover when there (or without a zone)."""
    center = _state.zone_centers.get(drone.id)
    if center is None:
        return Command(drone_id=drone.id, type="hover")

    x, y, z = drone.position
    if math.hypot(center[0] - x, center[1] - z) <= STUB_ARRIVAL_RADIUS:
        return Command(drone_id=drone.id, type="hover")
    return Command(
        drone_id=drone.id, type="goto", target=[center[0], y, center[1]], speed=STUB_SPEED
    )
