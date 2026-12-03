"""MAV agent: lawnmower patrol of its zone and coverage (docs/agents.md, issue #23)."""

from __future__ import annotations

import math

import agentpy as ap
import numpy as np

from agents.central_control import CONTROL_ID
from agents.domain import Bounds, Command, MAVState, Message, Vec3, Zone
from agents.params import (
    ARRIVAL_RADIUS,
    COVERAGE_CELL,
    PATROL_ALTITUDE,
    PATROL_SPEED,
    STUCK_DISTANCE,
    STUCK_TICKS,
    SWEEP_SPACING,
)


def plan_lawnmower(
    zone: Bounds, start: Vec3, altitude: float = PATROL_ALTITUDE, spacing: float = SWEEP_SPACING
) -> list[Vec3]:
    """Back-and-forth path that covers the zone, starting at the corner closest to `start`.

    Lanes run along the longer horizontal side (fewer turns) and are at most `spacing` apart.
    """
    along_x = zone.size.x >= zone.size.z
    # u = axis across the lanes, v = axis along each lane
    u_min, u_max = (zone.min.z, zone.max.z) if along_x else (zone.min.x, zone.max.x)
    v_min, v_max = (zone.min.x, zone.max.x) if along_x else (zone.min.z, zone.max.z)
    lanes = max(1, math.ceil((u_max - u_min) / spacing))
    lane_u = [u_min + (i + 0.5) * (u_max - u_min) / lanes for i in range(lanes)]

    def point(u: float, v: float) -> Vec3:
        return Vec3(v, altitude, u) if along_x else Vec3(u, altitude, v)

    best: list[Vec3] = []
    for us in (lane_u, lane_u[::-1]):
        for first_v in ((v_min, v_max), (v_max, v_min)):
            path = []
            for i, u in enumerate(us):
                a, b = first_v if i % 2 == 0 else first_v[::-1]
                path += [point(u, a), point(u, b)]
            if not best or start.distance_to(path[0]) < start.distance_to(best[0]):
                best = path
    return best


class MAV(ap.Agent):
    """One drone. Hybrid agent; this issue covers only the patrol part."""

    def setup(self, drone_id: str) -> None:
        self.drone_id = drone_id
        self.position = Vec3(0, 0, 0)
        self.velocity = Vec3(0, 0, 0)
        self.battery = 1.0
        self.collided = False
        self.state = MAVState.IDLE
        self.zone: Zone | None = None
        self.altitude = PATROL_ALTITUDE
        self.waypoints: list[Vec3] = []
        self.waypoint_index = 0
        self.last_position: Vec3 | None = None
        self.still_ticks = 0
        self.visited = np.zeros((0, 0), dtype=bool)
        self.inbox: list[Message] = []
        self.outbox: list[Message] = []

    # --- perception ---------------------------------------------------------------------------

    def update_from_unity(
        self, position: Vec3, velocity: Vec3, battery: float, collided: bool
    ) -> None:
        self.position, self.velocity = position, velocity
        self.battery, self.collided = battery, collided

    @property
    def coverage(self) -> float:
        return float(self.visited.mean()) if self.visited.size else 0.0

    # --- decisions ----------------------------------------------------------------------------

    def assign_zone(self, zone: Zone) -> None:
        self.zone = zone
        # stay inside the mission airspace: PATROL_ALTITUDE clamped to the zone's y range
        self.altitude = min(max(PATROL_ALTITUDE, zone.bounds.min.y), zone.bounds.max.y)
        self.waypoints = plan_lawnmower(zone.bounds, self.position, self.altitude)
        if abs(self.position.y - self.altitude) > ARRIVAL_RADIUS:
            # climb straight up first: a diagonal climb can hit tree trunks
            climb = Vec3(self.position.x, self.altitude, self.position.z)
            self.waypoints.insert(0, climb)
        self.waypoint_index = 0
        self.still_ticks = 0
        cols = max(1, math.ceil(zone.bounds.size.x / COVERAGE_CELL))
        rows = max(1, math.ceil(zone.bounds.size.z / COVERAGE_CELL))
        self.visited = np.zeros((rows, cols), dtype=bool)
        self.state = MAVState.PATROLLING

    def handle_message(self, msg: Message) -> None:
        action = msg.content.get("action")
        if action == "assign_zone":
            self.assign_zone(msg.content["zone"])
        elif action == "mission_end":
            self.state = MAVState.IDLE

    def read_inbox(self) -> None:
        for msg in self.inbox:
            self.handle_message(msg)
        self.inbox = []

    def step(self) -> None:
        self.read_inbox()
        if self.zone is None:
            return
        self._mark_visited()
        if self.state == MAVState.PATROLLING:
            target = self.waypoints[self.waypoint_index]
            if self.position.distance_to(target) <= ARRIVAL_RADIUS or self._is_stuck():
                self.waypoint_index += 1
                self.still_ticks = 0
                if self.waypoint_index == len(self.waypoints):
                    self.state = MAVState.IDLE  # zone done; CentralControl decides what's next
        self.last_position = self.position
        self.outbox.append(
            Message(
                "inform", self.drone_id, CONTROL_ID, {"action": "status", "coverage": self.coverage}
            )
        )

    def _is_stuck(self) -> bool:
        """True after STUCK_TICKS ticks without moving (Unity holds drones facing an obstacle)."""
        moved = (
            self.last_position is None
            or self.position.distance_to(self.last_position) > STUCK_DISTANCE
        )
        self.still_ticks = 0 if moved else self.still_ticks + 1
        return self.still_ticks >= STUCK_TICKS

    def _mark_visited(self) -> None:
        """Mark cells within half a lane spacing of the drone (only while at patrol altitude)."""
        if self.zone is None or abs(self.position.y - self.altitude) > ARRIVAL_RADIUS:
            return
        b, r = self.zone.bounds, SWEEP_SPACING / 2
        rows, cols = self.visited.shape
        xs = b.min.x + (np.arange(cols) + 0.5) * (b.size.x / cols)
        zs = b.min.z + (np.arange(rows) + 0.5) * (b.size.z / rows)
        near_x = np.abs(xs - self.position.x) <= r
        near_z = np.abs(zs - self.position.z) <= r
        self.visited |= np.outer(near_z, near_x)

    # --- actions ------------------------------------------------------------------------------

    def next_command(self) -> Command:
        if self.state == MAVState.PATROLLING:
            target = self.waypoints[self.waypoint_index]
            return Command(self.drone_id, "goto", target, PATROL_SPEED)
        return Command(self.drone_id, "hover")
