"""MAV agent: patrol, coverage and detection confirmation (docs/agents.md, protocol P3)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import agentpy as ap
import numpy as np

from agents.central_control import CONTROL_ID
from agents.domain import Bounds, Command, Detection, MAVState, Message, Vec3, Vote, Zone
from agents.params import (
    ARRIVAL_RADIUS,
    COVERAGE_CELL,
    PATROL_ALTITUDE,
    PATROL_SPEED,
    QUORUM,
    SAFE_RADIUS,
    SEPARATION_ALTITUDE_STEP,
    SEPARATION_RANGE,
    STUCK_DISTANCE,
    STUCK_SECONDS,
    SWEEP_SPACING,
    T_LOW,
    VERIFY_SPEED,
    VERIFY_TIMEOUT,
    VIEW_DISTANCE_FACTOR,
    VOTE_RADIUS,
)

VOTE_MARGIN = 1.0
"""Extra seconds the detector waits for the vote after the verifier's own timeout."""


def horizontal_distance(a: Vec3, b: Vec3) -> float:
    return math.hypot(a.x - b.x, a.z - b.z)


@dataclass
class Confirmation:
    """Detector side of an open confirmation (protocol P3)."""

    position: Vec3
    match_score: float
    deadline: float
    answers: dict[str, float | None] = field(default_factory=dict)  # peer -> eta, None = refuse
    verifier: str | None = None


@dataclass
class Verification:
    """Verifier side: fly to the viewpoint, then slowly toward the position, then vote."""

    detector: str
    position: Vec3
    viewpoint: Vec3
    inspecting: bool = False
    deadline: float = math.inf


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
    """One drone. Hybrid agent: patrols its zone and confirms detections with its peers."""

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
        self.peers: list[str] = []  # ids of the other MAVs (set by the model)
        self.mission_over = False
        self.open_position: Vec3 | None = None  # confirmation open in the swarm (own or a peer's)
        self.false_positives: list[Vec3] = []
        self.confirmation: Confirmation | None = None  # this MAV is the detector
        self.verification: Verification | None = None  # this MAV is the verifier
        self.neighbors: dict[str, Vec3] = {}  # last position each peer sent (protocol P4)
        self.neighbors_moving: dict[str, bool] = {}  # whether that peer is flying somewhere
        self.neighbors_time: dict[str, float] = {}  # sim time of that position
        self.altitude_offset = 0.0  # separation layer of the last goto command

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
            self.mission_over = True
            self.confirmation = self.verification = None
        elif action == "position":
            self.neighbors[msg.sender] = msg.content["position"]
            self.neighbors_moving[msg.sender] = msg.content.get("moving", True)
            self.neighbors_time[msg.sender] = self.sim_time
        elif action == "verify":
            self._handle_verify(msg)
        elif action == "vote":
            self._handle_vote(msg)
        elif action == "confirmation_closed":
            position = msg.content["position"]
            self.open_position = None
            if msg.content["result"] == "confirmed":
                self.mission_over = True  # found: no new confirmation before mission_end arrives
            if msg.content["result"] == "false_positive":
                self.false_positives.append(position)
            if self.verification is not None and self.verification.position == position:
                self._resume()  # the detector gave up waiting for this vote

    def read_inbox(self) -> None:
        for msg in self.inbox:
            self.handle_message(msg)
        self.inbox = []

    def step(self) -> None:
        self.read_inbox()
        stuck = self._update_stuck()
        reported, self.updated = self.updated, False
        if reported:
            for peer in self.peers:  # neighbors need it this tick to keep their distance
                position = {"action": "position", "position": self.position, "moving": self.moving}
                self._send("inform", peer, position)
        if self.zone is None:
            return
        self._mark_visited()
        self._check_confirmation()
        if self.state == MAVState.VERIFYING:
            self._verify()
        elif self.state == MAVState.PATROLLING:
            target = self.waypoints[self.waypoint_index]
            if self._arrived(target):
                self._advance()
            elif stuck and not (self.climb_first and self.waypoint_index == 0):
                # never skip the vertical climb; retry any other waypoint once, at the end
                if target not in self.retried:
                    self.retried.add(target)
                    self.waypoints.append(target)
                self._advance()
        if reported:  # a MAV missing from /step stops reporting (CentralControl notices)
            status = {
                "action": "status",
                "coverage": self.coverage,
                "done": self.path_done,
                "position": self.position,
                "uncovered": self.uncovered_bounds() if self.path_done else None,
            }
            self._send("inform", CONTROL_ID, status)

    @property
    def moving(self) -> bool:
        """Flying somewhere (patrol or verification), as opposed to hovering."""
        return not self.mission_over and self.state in (MAVState.PATROLLING, MAVState.VERIFYING)

    def uncovered_bounds(self) -> Bounds | None:
        """Smallest box around the zone cells not visited yet (None when fully covered)."""
        if self.zone is None or not self.visited.size or self.visited.all():
            return None
        rows, cols = np.nonzero(~self.visited)
        b = self.zone.bounds
        n_rows, n_cols = self.visited.shape
        cell_x, cell_z = b.size.x / n_cols, b.size.z / n_rows
        return Bounds(
            Vec3(b.min.x + cols.min() * cell_x, b.min.y, b.min.z + rows.min() * cell_z),
            Vec3(b.min.x + (cols.max() + 1) * cell_x, b.max.y, b.min.z + (rows.max() + 1) * cell_z),
        )

    def _advance(self) -> None:
        self.waypoint_index += 1
        self._anchor, self._still_seconds = self.position, 0.0
        if self.waypoint_index == len(self.waypoints):
            # path finished; coverage < 1 means some waypoints stayed blocked
            self.path_done = True
            self.state = MAVState.IDLE

    # --- consensus (protocol P3) ----------------------------------------------------------------

    def _send(self, performative: str, receiver: str, content: dict) -> None:
        self.outbox.append(Message(performative, self.drone_id, receiver, content))

    def _best_match(self, near: Vec3 | None = None) -> Detection | None:
        """Best own detection with match_score >= T_LOW (near a position, if given)."""
        candidates = [
            d
            for d in self.detections
            if d.match_score >= T_LOW
            and (near is None or horizontal_distance(d.world_position, near) <= VOTE_RADIUS)
        ]
        return max(candidates, key=lambda d: d.match_score, default=None)

    def _is_free(self) -> bool:
        climbing = (
            self.state == MAVState.PATROLLING and self.climb_first and self.waypoint_index == 0
        )
        return (
            not self.mission_over
            and self.zone is not None
            and self.confirmation is None
            and self.verification is None
            and not climbing
        )

    def _check_confirmation(self) -> None:
        """Start a confirmation for a new detection; give up on one whose vote is late."""
        c = self.confirmation
        if c is not None:
            if self.sim_time >= c.deadline:
                self._close("false_positive")
            return
        if not self._is_free() or self.open_position is not None:
            return  # one confirmation open at a time
        best = self._best_match()
        if best is None or any(
            horizontal_distance(best.world_position, p) <= VOTE_RADIUS for p in self.false_positives
        ):
            return
        position = best.world_position
        self.confirmation = Confirmation(position, best.match_score, self.sim_time + VERIFY_TIMEOUT)
        self.open_position = position
        self.model.emit(
            {"type": "confirm_request", "from": self.drone_id, "position": position.to_list()}
        )
        self._send("inform", CONTROL_ID, {"action": "confirmation_open", "position": position})
        if not self.peers:
            self._close("no_verifier")
        for peer in self.peers:
            self._send("cfp", peer, {"action": "verify", "position": position})

    def _handle_verify(self, msg: Message) -> None:
        content = msg.content
        if msg.performative == "cfp":
            self.open_position = content["position"]
            if self._is_free():
                eta = self._eta(content["position"])
                self._send("propose", msg.sender, {"action": "verify", "eta": eta})
                self.model.emit({"type": "propose", "from": self.drone_id})
            else:
                self._send("refuse", msg.sender, {"action": "verify"})
                self.model.emit({"type": "refuse", "from": self.drone_id})
        elif msg.performative in ("propose", "refuse"):
            c = self.confirmation
            if c is None or c.verifier is not None:
                return
            c.answers[msg.sender] = content["eta"] if msg.performative == "propose" else None
            if len(c.answers) < len(self.peers):
                return
            proposals = {peer: eta for peer, eta in c.answers.items() if eta is not None}
            if not proposals:
                self._close("no_verifier")  # nobody free: retried on the next detection
                return
            c.verifier = min(proposals, key=lambda peer: (proposals[peer], peer))
            c.deadline = self.sim_time + proposals[c.verifier] + VERIFY_TIMEOUT + VOTE_MARGIN
            for peer in proposals:
                if peer == c.verifier:
                    self._send(
                        "accept-proposal", peer, {"action": "verify", "position": c.position}
                    )
                else:
                    self._send("reject-proposal", peer, {"action": "verify"})
        elif msg.performative == "accept-proposal" and self._is_free():
            position = content["position"]
            self.verification = Verification(msg.sender, position, self._viewpoint(position))
            self.state = MAVState.VERIFYING

    def _viewpoint(self, target: Vec3) -> Vec3:
        """Patrol-altitude point VIEW_DISTANCE_FACTOR * height before the target, on our side."""
        dx, dz = target.x - self.position.x, target.z - self.position.z
        dist = math.hypot(dx, dz)
        ux, uz = (dx / dist, dz / dist) if dist > 1e-6 else (1.0, 0.0)
        back = VIEW_DISTANCE_FACTOR * max(0.0, self.altitude - target.y)
        return Vec3(target.x - ux * back, self.altitude, target.z - uz * back)

    def _eta(self, target: Vec3) -> float:
        return self.position.distance_to(self._viewpoint(target)) / PATROL_SPEED

    def _verify(self) -> None:
        v = self.verification
        assert v is not None
        seen = self._best_match(near=v.position)
        if seen is not None:
            self._vote(True, seen.match_score)
            return
        if not v.inspecting and self._arrived(v.viewpoint):
            v.inspecting = True
            v.deadline = self.sim_time + VERIFY_TIMEOUT
        if v.inspecting and self.sim_time >= v.deadline:
            self._vote(False, 0.0)

    def _vote(self, yes: bool, confidence: float) -> None:
        v = self.verification
        assert v is not None
        self._send("inform", v.detector, {"action": "vote", "yes": yes, "confidence": confidence})
        self.model.emit(
            {"type": "vote", "from": self.drone_id, "yes": yes, "confidence": confidence}
        )
        self._resume()

    def _resume(self) -> None:
        """Back to the zone after a verification (or idle if the path was already done)."""
        self.verification = None
        self.state = MAVState.IDLE if self.path_done or self.mission_over else MAVState.PATROLLING
        self._anchor, self._still_seconds = None, 0.0

    def _handle_vote(self, msg: Message) -> None:
        c = self.confirmation
        if c is None or msg.sender != c.verifier:
            return
        tick = self.model.tick
        votes = [
            Vote(self.drone_id, True, c.match_score, tick),  # the detection counts as a yes
            Vote(msg.sender, msg.content["yes"], msg.content["confidence"], tick),
        ]
        confirmed = sum(v.yes for v in votes) >= QUORUM
        self._close("confirmed" if confirmed else "false_positive", votes)

    def _close(self, result: str, votes: list[Vote] | None = None) -> None:
        """End the own confirmation: confirmed, false_positive or no_verifier."""
        c = self.confirmation
        assert c is not None
        votes = votes or []
        if result == "confirmed":
            self.mission_over = True  # found: no new confirmation before mission_end arrives
            self.model.emit(
                {
                    "type": "target_confirmed",
                    "position": c.position.to_list(),
                    "votes": sum(v.yes for v in votes),
                }
            )
        elif result == "false_positive":
            self.false_positives.append(c.position)
            self.model.emit({"type": "false_positive", "position": c.position.to_list()})
        content = {
            "action": "confirmation_closed",
            "position": c.position,
            "result": result,
            "votes": votes,
        }
        for receiver in [*self.peers, CONTROL_ID]:
            self._send("inform", receiver, content)
        self.confirmation = None
        self.open_position = None

    # --- helpers -------------------------------------------------------------------------------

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
        # a separation layer (protocol P4) still counts as patrol altitude
        tolerance = ARRIVAL_RADIUS + SEPARATION_ALTITUDE_STEP * len(self.peers)
        if self.zone is None or abs(self.position.y - self.altitude) > tolerance:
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
        """Runs after this tick's messages were read, so neighbor positions are current."""
        target, speed = None, PATROL_SPEED
        if self.state == MAVState.PATROLLING:
            target = self.waypoints[self.waypoint_index]
        elif self.state == MAVState.VERIFYING and self.verification is not None:
            v = self.verification
            target = v.viewpoint
            if v.inspecting:
                target, speed = Vec3(v.position.x, self.altitude, v.position.z), VERIFY_SPEED
        if target is None:
            self.altitude_offset = 0.0
            return Command(self.drone_id, "hover")
        return Command(self.drone_id, "goto", self.avoid_neighbors(target), speed)

    def avoid_neighbors(self, target: Vec3) -> Vec3:
        """Protocol P4: symmetric separation rule, the same on every MAV (no negotiation).

        Neighbors within SEPARATION_RANGE (horizontal) split into altitude layers by id (lowest id
        keeps its altitude, hovering MAVs go first). Until every close neighbor is SAFE_RADIUS
        above or below, the MAV only changes altitude; closer than SAFE_RADIUS to a neighbor it
        also moves away horizontally.
        """
        p = self.position
        close = {
            peer: q
            for peer, q in self.neighbors.items()
            if horizontal_distance(p, q) < SEPARATION_RANGE
            # a peer missing from /step stops sending its position: forget it after one tick
            and self.neighbors_time.get(peer, -math.inf) >= self.sim_time
        }
        if not close:
            self.altitude_offset = 0.0
            return target
        # hovering neighbors keep their place (layer 0 first), moving ones go around them
        order = sorted(
            [self.drone_id, *close],
            key=lambda d: (
                self.moving if d == self.drone_id else self.neighbors_moving.get(d, True),
                d,
            ),
        )
        layer = order.index(self.drone_id)
        offset = layer * SEPARATION_ALTITUDE_STEP
        top = self.zone.bounds.max.y if self.zone is not None else math.inf
        if target.y + offset > top:
            offset = -offset  # no room above: layers go down
        self.altitude_offset = offset
        y = target.y + offset
        # until every close neighbor is SAFE_RADIUS above or below, only climb or descend
        layered = all(abs(q.y - p.y) >= SAFE_RADIUS for q in close.values())
        x, z = (target.x, target.z) if layered else (p.x, p.z)
        for peer, q in close.items():
            if p.distance_to(q) >= SAFE_RADIUS:
                continue
            ax, az = p.x - q.x, p.z - q.z
            dist = math.hypot(ax, az)
            if dist < 1e-6:  # right above or below: opposite directions by id
                ax, az, dist = (1.0 if self.drone_id < peer else -1.0), 0.0, 1.0
            x, z = p.x + ax / dist * SAFE_RADIUS, p.z + az / dist * SAFE_RADIUS
        return Vec3(x, y, z)

    def _arrived(self, target: Vec3) -> bool:
        """At the target, allowing for the separation layer the MAV was sent to."""
        shifted = Vec3(target.x, target.y + self.altitude_offset, target.z)
        return min(self.position.distance_to(target), self.position.distance_to(shifted)) <= (
            ARRIVAL_RADIUS
        )
