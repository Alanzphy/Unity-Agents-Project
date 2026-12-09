"""SwarmModel: one AgentPy step per Unity tick (ADR 0003, docs/api.md).

Usage from server.py (never ``model.run()``)::

    model = SwarmModel({"drone_ids": ["mav-1", "mav-2", "mav-3"]})
    model.sim_setup()
    zones = model.start_mission(mission)              # POST /mission
    ...
    model.apply_unity_state(step_request_as_dict)     # POST /step
    model.apply_detections({"mav-1": [...], ...})     # from each MAV's VisionNode
    model.sim_step()
    reply = model.collect_reply()

Protocol events for Unity (``events[]`` in docs/api.md) are added with ``model.emit(event)``
during the step; ``collect_reply`` returns the ones emitted in the current tick.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import agentpy as ap

from agents.central_control import CONTROL_ID, CentralControl
from agents.domain import Detection, MissionDescription, Vec3, Zone
from agents.mav import MAV


class SwarmModel(ap.Model):
    def setup(self) -> None:
        self.control = CentralControl(self)
        self.mavs = ap.AgentList(self, [MAV(self, drone_id=i) for i in self.p["drone_ids"]])
        for mav in self.mavs:
            mav.peers = [i for i in self.p["drone_ids"] if i != mav.drone_id]
        self.tick = 0
        self.sim_time = 0.0
        self.events: list[dict[str, Any]] = []  # emitted during the current tick

    def mav(self, drone_id: str) -> MAV:
        return next(m for m in self.mavs if m.drone_id == drone_id)

    def start_mission(self, mission: MissionDescription) -> list[Zone]:
        for drone_id, position in zip(mission.drone_ids, mission.drone_positions, strict=True):
            self.mav(drone_id).position = position
        zones = self.control.start_mission(mission)
        self._deliver()  # assign_zone messages reach the MAVs, applied in their next step
        return zones

    def apply_unity_state(self, state: Mapping[str, Any]) -> None:
        """Copy a ``POST /step`` request body (docs/api.md) into the agents."""
        self.tick = state["tick"]
        self.sim_time = state["sim_time"]
        for mav in self.mavs:
            mav.sim_time = self.sim_time
            mav.receive_detections([])  # replaced by apply_detections when vision runs
        known = {m.drone_id for m in self.mavs}
        for drone in state["drones"]:
            if drone["id"] in known:
                self.mav(drone["id"]).update_from_unity(
                    Vec3.from_list(drone["position"]),
                    Vec3.from_list(drone["velocity"]),
                    drone["battery"],
                    drone["collided"],
                )

    def apply_detections(self, detections: Mapping[str, list[Detection]]) -> None:
        """Give each MAV the detections of its VisionNode for this tick (call before sim_step)."""
        for drone_id, found in detections.items():
            self.mav(drone_id).receive_detections(found)

    def emit(self, event: dict[str, Any]) -> None:
        """Queue one protocol event (docs/api.md ``events[]``) for this tick's reply."""
        self.events.append(event)

    def step(self) -> None:
        self.events = []
        self.mavs.step()
        self._deliver()  # status reports reach CentralControl
        self.control.step(self.sim_time)
        self._deliver()
        self.mavs.read_inbox()  # e.g. mission_end applies to this tick's commands

    def _deliver(self) -> None:
        """Move every outbox message to its receiver's inbox."""
        inboxes = {m.drone_id: m.inbox for m in self.mavs} | {CONTROL_ID: self.control.inbox}
        for sender in [self.control, *self.mavs]:
            for msg in sender.outbox:
                inboxes[msg.receiver].append(msg)
            sender.outbox = []

    def collect_reply(self) -> dict[str, Any]:
        """Build the ``POST /step`` response body (docs/api.md)."""
        commands = []
        for mav in self.mavs:
            cmd = mav.next_command()
            out: dict[str, Any] = {"drone_id": cmd.drone_id, "type": cmd.type}
            if cmd.type == "goto":
                out |= {"target": cmd.target.to_list(), "speed": cmd.speed}
            commands.append(out)
        return {
            "tick": self.tick,
            "commands": commands,
            "detections": [
                {
                    "drone_id": d.drone_id,
                    "bbox": list(d.bbox),
                    "confidence": d.confidence,
                    "match_score": d.match_score,
                    "world_position": d.world_position.to_list(),
                }
                for m in self.mavs
                for d in m.detections
            ],
            "events": list(self.events),
            "mission": {
                "status": str(self.control.status),
                "coverage": self.control.coverage,
                "collisions": sum(m.collided for m in self.mavs),
            },
        }
