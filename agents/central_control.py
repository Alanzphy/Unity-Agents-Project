"""CentralControl: mission start, zone partition and assignment (docs/agents.md, protocol P1)."""

from __future__ import annotations

import itertools
import math
import re

import agentpy as ap

from agents.domain import (
    Bounds,
    Direction,
    Finding,
    Message,
    MissionDescription,
    MissionStatus,
    Vec3,
    Zone,
)
from agents.params import LOST_SECONDS

CONTROL_ID = "control"
"""Sender/receiver id of CentralControl in messages."""

_MAX_EXACT_ASSIGNMENT = 8
"""Up to this many drones the optimal assignment is found by brute force (8! = 40320)."""

_ENDED = (MissionStatus.FOUND, MissionStatus.NOT_FOUND, MissionStatus.TIMEOUT)

_DIRECTION_PATTERN = re.compile(r"\b(north|south|east|west)", re.IGNORECASE)


def parse_priority(description: str) -> Direction | None:
    """Return the first compass direction mentioned in the description, if any."""
    match = _DIRECTION_PATTERN.search(description)
    return Direction(match.group(1).lower()) if match else None


def _split(bounds: Bounds, axis: str, parts: int) -> list[Bounds]:
    """Split a box into `parts` equal strips along `axis` ("x" or "z")."""
    lo, hi = getattr(bounds.min, axis), getattr(bounds.max, axis)
    step = (hi - lo) / parts
    strips = []
    for i in range(parts):
        a = lo + i * step
        b = hi if i == parts - 1 else lo + (i + 1) * step
        if axis == "x":
            strips.append(
                Bounds(Vec3(a, bounds.min.y, bounds.min.z), Vec3(b, bounds.max.y, bounds.max.z))
            )
        else:
            strips.append(
                Bounds(Vec3(bounds.min.x, bounds.min.y, a), Vec3(bounds.max.x, bounds.max.y, b))
            )
    return strips


def _halves(area: Bounds, priority: Direction) -> tuple[Bounds, Bounds, str]:
    """Return (priority half, other half, axis along which to split each half)."""
    c = area.center
    north = Bounds(Vec3(area.min.x, area.min.y, c.z), area.max)
    south = Bounds(area.min, Vec3(area.max.x, area.max.y, c.z))
    east = Bounds(Vec3(c.x, area.min.y, area.min.z), area.max)
    west = Bounds(area.min, Vec3(c.x, area.max.y, area.max.z))
    return {
        Direction.NORTH: (north, south, "x"),
        Direction.SOUTH: (south, north, "x"),
        Direction.EAST: (east, west, "z"),
        Direction.WEST: (west, east, "z"),
    }[priority]


def partition_area(area: Bounds, n: int, priority: Direction | None = None) -> list[Bounds]:
    """Split the search area into `n` non-overlapping zones that cover it completely.

    Without a priority, the area is cut into `n` strips along its longest horizontal axis.
    With a priority direction, the area is cut in two halves; the priority half gets
    ceil(n / 2) drones (smaller zones, covered sooner) and is returned first.
    """
    if n < 1:
        raise ValueError("need at least one drone")
    if priority is None or n == 1:
        axis = "x" if area.size.x >= area.size.z else "z"
        return _split(area, axis, n)
    first, second, axis = _halves(area, priority)
    n_first = math.ceil(n / 2)
    return _split(first, axis, n_first) + _split(second, axis, n - n_first)


def _horizontal_distance(a: Vec3, b: Vec3) -> float:
    return math.hypot(a.x - b.x, a.z - b.z)


def assign_zones(zones: list[Bounds], drone_ids: list[str], positions: list[Vec3]) -> list[Zone]:
    """Give each drone one zone, minimizing the total distance from drones to zone centers.

    Zone ids follow the order of `zones` (zone-1, zone-2, ...).
    """
    if not (len(zones) == len(drone_ids) == len(positions)):
        raise ValueError("zones, drone_ids and positions must have the same length")
    n = len(zones)

    def cost(order: tuple[int, ...]) -> float:
        # order[z] = index of the drone that gets zone z
        return sum(_horizontal_distance(positions[d], zones[z].center) for z, d in enumerate(order))

    if n <= _MAX_EXACT_ASSIGNMENT:
        best = min(itertools.permutations(range(n)), key=cost)
    else:  # greedy: each zone takes the nearest free drone
        free = set(range(n))
        greedy = []
        for z in range(n):
            d = min(free, key=lambda i: (_horizontal_distance(positions[i], zones[z].center), i))
            free.remove(d)
            greedy.append(d)
        best = tuple(greedy)

    return [
        Zone(id=f"zone-{z + 1}", drone_id=drone_ids[d], bounds=zones[z]) for z, d in enumerate(best)
    ]


class CentralControl(ap.Agent):
    """Deliberative coordinator: one per model."""

    def setup(self) -> None:
        self.mission: MissionDescription | None = None
        self.zones: list[Zone] = []
        self.findings: list[Finding] = []
        self.status = MissionStatus.SEARCHING
        self.outbox: list[Message] = []
        self.inbox: list[Message] = []
        self.ended = False  # mission_end already sent
        self._reset()

    def _reset(self) -> None:
        self.finished: set[str] = set()  # MAVs that finished their current path
        self.lost: set[str] = set()  # MAVs that stopped reporting
        self.tasks: dict[str, Zone] = {}  # what each MAV is covering now (own zone or a leftover)
        self.parents: dict[str, tuple[Zone, float]] = {}  # leftover id -> (zone, its coverage then)
        self.pending: list[tuple[Zone, Bounds]] = []  # leftovers waiting for a free MAV
        self.positions: dict[str, Vec3] = {}
        self.last_report: dict[str, float] = {}
        self.started_at: float | None = None

    def partition_area(self, n: int) -> list[Bounds]:
        if self.mission is None:
            raise RuntimeError("no mission started")
        return partition_area(self.mission.area, n, parse_priority(self.mission.description))

    def start_mission(self, mission: MissionDescription) -> list[Zone]:
        """Partition the area, assign one zone per drone and queue assign_zone messages."""
        if len(mission.drone_ids) != len(mission.drone_positions):
            raise ValueError("drone_ids and drone_positions must have the same length")
        if len(set(mission.drone_ids)) != len(mission.drone_ids):
            raise ValueError("drone ids must be unique")
        if CONTROL_ID in mission.drone_ids:
            raise ValueError(f"{CONTROL_ID!r} is reserved for CentralControl")
        self.mission = mission
        self.status = MissionStatus.SEARCHING
        self.findings = []
        self.ended = False
        self._reset()
        bounds = self.partition_area(len(mission.drone_ids))
        self.zones = assign_zones(bounds, mission.drone_ids, mission.drone_positions)
        self.tasks = {z.drone_id: z for z in self.zones}
        self.positions = dict(zip(mission.drone_ids, mission.drone_positions, strict=True))
        self.outbox = [
            Message("inform", CONTROL_ID, z.drone_id, {"action": "assign_zone", "zone": z})
            for z in self.zones
        ]
        return self.zones

    @property
    def coverage(self) -> float:
        """Coverage of the whole area: zone coverages weighted by zone area."""
        weights = [z.bounds.size.x * z.bounds.size.z for z in self.zones]
        total = sum(weights)
        if not total:
            return 0.0
        return sum(w * z.coverage for w, z in zip(weights, self.zones, strict=True)) / total

    def step(self, sim_time: float) -> None:
        """Read MAV reports, reassign leftover areas and update the mission status."""
        if self.started_at is None:
            self.started_at = sim_time
        for msg in self.inbox:
            action = msg.content.get("action")
            if action == "status" and msg.sender in self.tasks:
                self._status(msg.sender, msg.content, sim_time)
            elif action == "confirmation_open" and self.status == MissionStatus.SEARCHING:
                self.status = MissionStatus.CONFIRMING
            elif action == "confirmation_closed":
                self._confirmation_closed(msg.content)
        self.inbox = []
        if self.mission is not None and self.status not in _ENDED:
            self._find_lost(sim_time)
            self._reassign()
            if sim_time >= self.mission.time_limit:
                self.status = MissionStatus.TIMEOUT
            elif (
                self.status == MissionStatus.SEARCHING
                and self.zones
                and (
                    all(z.coverage >= 1.0 for z in self.zones)
                    or all(d in self.finished or d in self.lost for d in self.tasks)
                )
            ):
                # every zone covered, or every MAV finished (or was lost) and no leftover area
                # can be given to another MAV: what is left stayed blocked
                self.status = MissionStatus.NOT_FOUND
        if self.status in _ENDED and not self.ended:
            self.ended = True
            if hasattr(self.model, "emit"):
                self.model.emit({"type": "mission_end"})  # only SwarmModel has events
            self.outbox += [
                Message(
                    "inform",
                    CONTROL_ID,
                    z.drone_id,
                    {"action": "mission_end", "status": str(self.status)},
                )
                for z in self.zones
            ]

    def _confirmation_closed(self, content: dict) -> None:
        """A detector closed its confirmation (protocol P3): found, or back to searching."""
        result, votes = content["result"], content.get("votes", [])
        if result == "confirmed":
            self.findings.append(Finding(content["position"], votes, self.model.tick))
            if self.status not in _ENDED:
                self.status = MissionStatus.FOUND
            return
        if result == "false_positive":
            self.findings.append(
                Finding(content["position"], votes, self.model.tick, "false_positive")
            )
        if self.status == MissionStatus.CONFIRMING:
            self.status = MissionStatus.SEARCHING

    # --- zone reassignment (#45) ----------------------------------------------------------------

    def _status(self, drone_id: str, content: dict, sim_time: float) -> None:
        self.last_report[drone_id] = sim_time
        self.lost.discard(drone_id)
        if content.get("position") is not None:
            self.positions[drone_id] = content["position"]
        task = self.tasks[drone_id]
        task.coverage = content["coverage"]
        if task.id in self.parents:  # a leftover: estimate the gain on its zone
            zone, before = self.parents[task.id]
            zone.coverage = max(zone.coverage, before + (1.0 - before) * task.coverage)
        if content.get("done") and drone_id not in self.finished:
            self.finished.add(drone_id)
            uncovered = content.get("uncovered")
            if task.coverage < 1.0 and uncovered is not None and task.id not in self.parents:
                self.pending.append((task, uncovered))  # a leftover is not handed on again

    def _find_lost(self, sim_time: float) -> None:
        """A MAV that has not reported for LOST_SECONDS: its uncovered area goes to another."""
        for drone_id, task in self.tasks.items():
            if drone_id in self.finished or drone_id in self.lost:
                continue
            last = self.last_report.get(drone_id, self.started_at or 0.0)
            if sim_time - last <= LOST_SECONDS:
                continue
            self.lost.add(drone_id)
            if task.id in self.parents:
                self.pending.append((self.parents[task.id][0], task.bounds))
            elif task.coverage < 1.0:
                self.pending.append((task, task.bounds))

    def _reassign(self) -> None:
        """Give each leftover to the nearest free MAV other than the zone's own."""
        still: list[tuple[Zone, Bounds]] = []
        for zone, bounds in self.pending:
            free = [
                d
                for d in self.tasks
                if d in self.finished and d not in self.lost and d != zone.drone_id
            ]
            if not free:
                still.append((zone, bounds))
                continue
            center = bounds.center
            helper = min(free, key=lambda d: (_horizontal_distance(self.positions[d], center), d))
            leftover = Zone(f"{zone.id}-left-{len(self.parents) + 1}", helper, bounds)
            self.parents[leftover.id] = (zone, zone.coverage)
            self.tasks[helper] = leftover
            self.finished.discard(helper)
            self.outbox.append(
                Message("inform", CONTROL_ID, helper, {"action": "assign_zone", "zone": leftover})
            )
        self.pending = still
