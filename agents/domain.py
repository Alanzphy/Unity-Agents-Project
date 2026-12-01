"""Shared vocabulary of the swarm (docs/data-model.md, docs/class-diagram.md).

Units: meters and seconds, Unity world space (left-handed, Y up). Vectors are [x, y, z].
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal


@dataclass(frozen=True)
class Vec3:
    x: float
    y: float
    z: float

    @classmethod
    def from_list(cls, values: list[float] | tuple[float, ...]) -> Vec3:
        x, y, z = values
        return cls(float(x), float(y), float(z))

    def to_list(self) -> list[float]:
        return [self.x, self.y, self.z]

    def __add__(self, other: Vec3) -> Vec3:
        return Vec3(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: Vec3) -> Vec3:
        return Vec3(self.x - other.x, self.y - other.y, self.z - other.z)

    def __mul__(self, k: float) -> Vec3:
        return Vec3(self.x * k, self.y * k, self.z * k)

    def length(self) -> float:
        return math.sqrt(self.x**2 + self.y**2 + self.z**2)

    def distance_to(self, other: Vec3) -> float:
        return (self - other).length()


@dataclass(frozen=True)
class Bounds:
    """Axis-aligned box."""

    min: Vec3
    max: Vec3

    def __post_init__(self) -> None:
        if self.min.x > self.max.x or self.min.y > self.max.y or self.min.z > self.max.z:
            raise ValueError(f"min must be <= max on every axis: {self}")

    @classmethod
    def from_lists(cls, min_: list[float], max_: list[float]) -> Bounds:
        return cls(Vec3.from_list(min_), Vec3.from_list(max_))

    @property
    def center(self) -> Vec3:
        return (self.min + self.max) * 0.5

    @property
    def size(self) -> Vec3:
        return self.max - self.min

    def contains(self, p: Vec3) -> bool:
        return (
            self.min.x <= p.x <= self.max.x
            and self.min.y <= p.y <= self.max.y
            and self.min.z <= p.z <= self.max.z
        )


class Direction(StrEnum):
    """Compass directions. Assumption: north = +z, east = +x (Unity forward/right)."""

    NORTH = "north"
    SOUTH = "south"
    EAST = "east"
    WEST = "west"


class MissionStatus(StrEnum):
    SEARCHING = "searching"
    CONFIRMING = "confirming"
    FOUND = "found"
    NOT_FOUND = "not_found"
    TIMEOUT = "timeout"


class MAVState(StrEnum):
    PATROLLING = "patrolling"
    VERIFYING = "verifying"
    RETURNING = "returning"
    IDLE = "idle"


@dataclass(frozen=True)
class MissionDescription:
    description: str
    area: Bounds
    drone_ids: list[str]
    drone_positions: list[Vec3]
    tick_interval: float = 0.5
    time_limit: float = 300.0


@dataclass
class Zone:
    id: str
    drone_id: str
    bounds: Bounds
    coverage: float = 0.0


@dataclass(frozen=True)
class Detection:
    drone_id: str
    tick: int
    bbox: tuple[int, int, int, int]
    confidence: float
    match_score: float
    world_position: Vec3


@dataclass(frozen=True)
class Vote:
    voter_id: str
    yes: bool
    confidence: float
    tick: int


@dataclass
class Finding:
    position: Vec3
    votes: list[Vote]
    tick: int
    status: Literal["confirmed", "false_positive"] = "confirmed"


Performative = Literal[
    "request",
    "inform",
    "cfp",
    "propose",
    "accept-proposal",
    "reject-proposal",
    "refuse",
]


@dataclass(frozen=True)
class Message:
    """FIPA-ACL style message between agents (docs/protocol.md)."""

    performative: Performative
    sender: str
    receiver: str
    content: dict[str, Any] = field(default_factory=dict)


CommandType = Literal["goto", "hover", "return_home"]


@dataclass(frozen=True)
class Command:
    drone_id: str
    type: CommandType
    target: Vec3 | None = None
    speed: float | None = None

    def __post_init__(self) -> None:
        if self.type == "goto" and (self.target is None or self.speed is None):
            raise ValueError("goto commands need target and speed")
