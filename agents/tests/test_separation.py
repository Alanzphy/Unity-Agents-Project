"""Issue #45: separation between MAVs (protocol P4) and zone reassignment, with a fake Unity."""

from __future__ import annotations

import itertools
from collections.abc import Callable

from agents.domain import MAVState, Vec3
from agents.model import SwarmModel
from agents.params import PATROL_ALTITUDE, SAFE_RADIUS
from agents.tests.test_model import IDS, STARTS, _fake_unity, _start

ALT = PATROL_ALTITUDE


def _loop(
    model: SwarmModel,
    positions: dict[str, Vec3],
    ticks: int,
    held: Callable[[int], set[str]] = lambda tick: set(),
    missing: Callable[[int], set[str]] = lambda tick: set(),
    first_tick: int = 0,
) -> list[dict]:
    """Fake Unity: drones in held(tick) do not move, drones in missing(tick) are not in /step."""
    replies, reply = [], None
    for tick in range(first_tick, first_tick + ticks):
        frozen = {i: positions[i] for i in held(tick)}
        state = _fake_unity(model, positions, tick, reply)
        positions.update(frozen)
        state["drones"] = [
            {**d, "position": positions[d["id"]].to_list()}
            for d in state["drones"]
            if d["id"] not in missing(tick)
        ]
        model.apply_unity_state(state)
        model.sim_step()
        reply = model.collect_reply()
        replies.append(reply)
        if reply["mission"]["status"] != "searching":
            break
    return replies


def _send_to(model: SwarmModel, drone_id: str, start: Vec3, goal: Vec3) -> None:
    mav = model.mav(drone_id)
    mav.position = start
    mav.waypoints, mav.waypoint_index, mav.climb_first = [goal, goal], 0, False


def test_crossing_mavs_never_get_closer_than_safe_radius() -> None:
    model = _start()
    model.sim_step()  # zones applied
    # three drones at patrol altitude fly through the same point from three sides
    starts = {"mav-1": Vec3(15, ALT, 180), "mav-2": Vec3(45, ALT, 180), "mav-3": Vec3(30, ALT, 162)}
    goals = {"mav-1": Vec3(45, ALT, 180), "mav-2": Vec3(15, ALT, 180), "mav-3": Vec3(30, ALT, 198)}
    for i in IDS:
        _send_to(model, i, starts[i], goals[i])
    positions, reply = dict(starts), None
    closest, arrived = float("inf"), set()
    for tick in range(1, 60):
        model.apply_unity_state(_fake_unity(model, positions, tick, reply))
        model.sim_step()
        reply = model.collect_reply()
        for a, b in itertools.combinations(IDS, 2):
            closest = min(closest, positions[a].distance_to(positions[b]))
        arrived |= {i for i in IDS if positions[i].distance_to(goals[i]) <= 1.0}
    assert closest >= SAFE_RADIUS
    assert arrived == set(IDS)  # nobody is blocked by the others


def test_far_apart_mavs_fly_straight_to_their_waypoint() -> None:
    model = _start()
    model.sim_step()
    mav = model.mav("mav-1")
    _send_to(model, "mav-1", Vec3(15, ALT, 165), Vec3(15, ALT, 195))
    mav.neighbors = {"mav-2": Vec3(45, ALT, 165), "mav-3": Vec3(45, ALT, 195)}
    mav.neighbors_time = {"mav-2": mav.sim_time, "mav-3": mav.sim_time}
    assert mav.next_command().target == Vec3(15, ALT, 195)
    assert mav.altitude_offset == 0.0


def test_stale_neighbor_position_is_ignored() -> None:
    model = _start()
    model.sim_step()
    mav = model.mav("mav-1")
    _send_to(model, "mav-1", Vec3(15, ALT, 165), Vec3(15, ALT, 195))
    mav.neighbors = {"mav-2": Vec3(15, ALT, 168)}  # 3 m ahead, but from an old tick
    mav.neighbors_time = {"mav-2": mav.sim_time - 1.0}
    assert mav.next_command().target == Vec3(15, ALT, 195)


def test_held_mav_zone_is_finished_by_a_free_mav() -> None:
    model = _start()
    positions = dict(zip(IDS, STARTS, strict=True))
    # Unity keeps mav-1 braked once it reached patrol altitude (e.g. trunks all around)
    replies = _loop(model, positions, 2000, held=lambda tick: {"mav-1"} if tick >= 20 else set())
    control = model.control
    zone_1 = next(z for z in control.zones if z.drone_id == "mav-1")
    assert replies[-1]["mission"]["status"] == "not_found"
    leftovers = [z for z in control.tasks.values() if z.id.startswith(f"{zone_1.id}-left")]
    assert len(leftovers) == 1 and leftovers[0].drone_id != "mav-1"
    assert model.mav("mav-1").coverage < 0.5  # mav-1 itself covered little of its zone
    assert zone_1.coverage >= 0.95  # the free MAV covered the rest


def test_lost_mav_zone_is_finished_by_a_free_mav() -> None:
    model = _start()
    positions = dict(zip(IDS, STARTS, strict=True))
    replies = _loop(model, positions, 2000, missing=lambda tick: {"mav-2"} if tick >= 20 else set())
    assert replies[-1]["mission"]["status"] == "not_found"
    assert "mav-2" in model.control.lost
    zone_2 = next(z for z in model.control.zones if z.drone_id == "mav-2")
    assert zone_2.coverage >= 0.95
    helpers = [
        z.drone_id for z in model.control.tasks.values() if z.id.startswith(f"{zone_2.id}-left")
    ]
    assert helpers and "mav-2" not in helpers


def test_leftover_is_not_handed_on_again() -> None:
    model = _start()
    positions = dict(zip(IDS, STARTS, strict=True))
    # every drone braked after the climb: leftovers go round once, then the mission ends
    replies = _loop(model, positions, 2000, held=lambda tick: set(IDS) if tick >= 20 else set())
    assert replies[-1]["mission"]["status"] == "not_found"
    assert len(model.control.parents) <= len(IDS)
    assert all(m.state == MAVState.IDLE for m in model.mavs)
