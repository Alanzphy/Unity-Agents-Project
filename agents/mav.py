"""MAV agent: lawnmower patrol of its zone and coverage (docs/agents.md, issue #23)."""

from __future__ import annotations

import math

import agentpy as ap
import numpy as np

from agents.central_control import CONTROL_ID
from agents.domain import Bounds, Command, Detection, MAVState, Message, Vec3, Zone
from agents.params import (
    ARRIVAL_RADIUS,
    COVERAGE_CELL,
    PATROL_ALTITUDE,
    PATROL_SPEED,
    STUCK_DISTANCE,
    STUCK_SECONDS,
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
    """One drone. Hybrid agent; for now only the patrol part."""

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
        self.climb_first = False
        self.retried: set[Vec3] = set()
        self.path_done = False
        self.sim_time = 0.0
        self.updated = False  # this drone was in the last POST /step
        self._last_time: float | None = None
        self._anchor: Vec3 | None = None  # where the drone last counted as moving
        self._still_seconds = 0.0
        self.visited = np.zeros((0, 0), dtype=bool)
        self.detections: list[Detection] = []  # from this MAV's VisionNode, current tick only
        self.inbox: list[Message] = []
        self.outbox: list[Message] = []

    # --- perception ---------------------------------------------------------------------------

    def update_from_unity(
        self, position: Vec3, velocity: Vec3, battery: float, collided: bool
    ) -> None:
        self.position, self.velocity = position, velocity
        self.battery, self.collided = battery, collided
        self.updated = True

    def receive_detections(self, detections: list[Detection]) -> None:
        """Detections of this MAV's VisionNode for the current tick (replaces the previous ones)."""
        self.detections = list(detections)

    @property
    def coverage(self) -> float:
        return float(self.visited.mean()) if self.visited.size else 0.0

    # --- decisions ----------------------------------------------------------------------------

    def assign_zone(self, zone: Zone) -> None:
        self.zone = zone
        # stay inside the mission airspace: PATROL_ALTITUDE clamped to the zone's y range
        self.altitude = min(max(PATROL_ALTITUDE, zone.bounds.min.y), zone.bounds.max.y)
        self.waypoints = plan_lawnmower(zone.bounds, self.position, self.altitude)
        self.climb_first = abs(self.position.y - self.altitude) > ARRIVAL_RADIUS
        if self.climb_first:
            # climb straight up first: a diagonal climb can hit tree trunks
            climb = Vec3(self.position.x, self.altitude, self.position.z)
            self.waypoints.insert(0, climb)
        self.waypoint_index = 0
        self.retried = set()
        self.path_done = False
        self._anchor, self._still_seconds = None, 0.0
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
        stuck = self._update_stuck()
        self.updated = False
        if self.zone is None:
            return
        self._mark_visited()
        if self.state == MAVState.PATROLLING:
            target = self.waypoints[self.waypoint_index]
            if self.position.distance_to(target) <= ARRIVAL_RADIUS:
                self._advance()
            elif stuck and not (self.climb_first and self.waypoint_index == 0):
                # never skip the vertical climb; retry any other waypoint once, at the end
                if target not in self.retried:
                    self.retried.add(target)
                    self.waypoints.append(target)
                self._advance()
        self.outbox.append(
            Message(
                "inform",
                self.drone_id,
                CONTROL_ID,
                {"action": "status", "coverage": self.coverage, "done": self.path_done},
            )
        )

    def _advance(self) -> None:
        self.waypoint_index += 1
        self._anchor, self._still_seconds = self.position, 0.0
        if self.waypoint_index == len(self.waypoints):
            # path finished; coverage < 1 means some waypoints stayed blocked
            self.path_done = True
            self.state = MAVState.IDLE

    def _update_stuck(self) -> bool:
        """True after STUCK_SECONDS of sim time without moving STUCK_DISTANCE.

        Uses sim time, so it does not depend on the tick interval. A repeated tick (same
        sim_time) or a tick where the drone was missing from /step adds no time.
        """
        dt = 0.0 if self._last_time is None else max(0.0, self.sim_time - self._last_time)
        self._last_time = self.sim_time
        if not self.updated:
            return False
        if self._anchor is None or self.position.distance_to(self._anchor) > STUCK_DISTANCE:
            self._anchor, self._still_seconds = self.position, 0.0
        else:
            self._still_seconds += dt
        return self._still_seconds >= STUCK_SECONDS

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
