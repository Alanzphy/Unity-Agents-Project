"""Protocol P3 (detection confirmation) with a fake Unity and scripted detections, no YOLO."""

from __future__ import annotations

from collections.abc import Callable

from agents.domain import Detection, MAVState, Vec3
from agents.mav import horizontal_distance
from agents.model import SwarmModel
from agents.tests.test_model import IDS, STARTS, _fake_unity, _start

PERSON = Vec3(30.0, 110.0, 190.0)  # on the ground, north part of the search area
DETECT_TICK = 30  # every MAV is patrolling by then (climb takes about 13 ticks)

Vision = Callable[[SwarmModel, int], dict[str, list[Detection]]]


def _seen(drone_id: str, tick: int, score: float = 0.8) -> Detection:
    position = Vec3(PERSON.x + 1.0, PERSON.y, PERSON.z - 1.0)  # about 1.4 m of error
    return Detection(drone_id, tick, (300, 200, 40, 90), 0.9, score, position)


def _detector_sees_once(model: SwarmModel, tick: int) -> dict[str, list[Detection]]:
    return {"mav-1": [_seen("mav-1", tick)]} if tick == DETECT_TICK else {}


def _person_is_there(model: SwarmModel, tick: int) -> dict[str, list[Detection]]:
    """mav-1 detects it once; a verifier sees it once it is in front of it, within 30 m."""
    found = _detector_sees_once(model, tick)
    for mav in model.mavs:
        if mav.state == MAVState.VERIFYING and horizontal_distance(mav.position, PERSON) < 30:
            found[mav.drone_id] = [_seen(mav.drone_id, tick)]
    return found


def _detector_keeps_seeing(model: SwarmModel, tick: int) -> dict[str, list[Detection]]:
    """Like the forest run: after the first detection the detector sees the person every tick."""
    found = _person_is_there(model, DETECT_TICK) if tick >= DETECT_TICK else {}
    if tick > DETECT_TICK:
        found["mav-1"] = [_seen("mav-1", tick)]
    return found


def _run(model: SwarmModel, ticks: int, vision: Vision, hold_verifier: bool = False) -> list:
    """Run until the mission ends or one tick after a false_positive.

    With hold_verifier, Unity never moves a verifying MAV (as when it brakes before a trunk).
    """
    positions = dict(zip(IDS, STARTS, strict=True))
    replies, reply = [], None
    for tick in range(ticks):
        held = {m.drone_id for m in model.mavs if m.state == MAVState.VERIFYING and hold_verifier}
        frozen = {i: positions[i] for i in held}
        state = _fake_unity(model, positions, tick, reply)
        positions.update(frozen)
        for drone in state["drones"]:
            drone["position"] = positions[drone["id"]].to_list()
        model.apply_unity_state(state)
        model.apply_detections(vision(model, tick))
        model.sim_step()
        reply = model.collect_reply()
        replies.append(reply)
        if reply["mission"]["status"] in ("found", "not_found", "timeout"):
            break
        if any(e["type"] == "false_positive" for r in replies[-2:-1] for e in r["events"]):
            break  # one tick after it: the close message reaches CentralControl
    return replies


def _back_to_patrol(mav) -> bool:
    """Not verifying anymore: patrolling, or idle because its path was already done."""
    return mav.verification is None and (
        mav.state == MAVState.PATROLLING or (mav.state == MAVState.IDLE and mav.path_done)
    )


def _events(replies: list) -> list[dict]:
    return [e for r in replies for e in r["events"]]


def _types(replies: list) -> list[str]:
    return [e["type"] for e in _events(replies)]


def test_true_target_is_confirmed_and_mission_ends_found() -> None:
    model = _start()
    replies = _run(model, 400, _person_is_there)
    types = _types(replies)
    assert replies[-1]["mission"]["status"] == "found"
    assert types[0] == "confirm_request"
    assert types.count("propose") + types.count("refuse") == 2  # one answer per peer
    assert types[-3:] == ["vote", "target_confirmed", "mission_end"]
    vote = next(e for e in _events(replies) if e["type"] == "vote")
    assert vote["yes"] and vote["from"] != "mav-1"
    confirmed = next(e for e in _events(replies) if e["type"] == "target_confirmed")
    assert confirmed["votes"] == 2
    assert horizontal_distance(Vec3.from_list(confirmed["position"]), PERSON) < 5
    assert all(c["type"] == "hover" for c in replies[-1]["commands"])
    assert any(r["mission"]["status"] == "confirming" for r in replies)
    assert model.control.findings[0].status == "confirmed"


def test_false_detection_is_marked_and_both_resume_patrol() -> None:
    model = _start()
    replies = _run(model, 150, _detector_sees_once)
    types = _types(replies)
    assert "false_positive" in types
    assert "target_confirmed" not in types
    vote = next(e for e in _events(replies) if e["type"] == "vote")
    assert not vote["yes"]
    assert replies[-1]["mission"]["status"] == "searching"
    assert all(_back_to_patrol(m) for m in model.mavs)
    assert model.control.findings[-1].status == "false_positive"


def test_known_false_positive_is_not_asked_again() -> None:
    model = _start()
    _run(model, 150, _detector_sees_once)
    model.mav("mav-2").receive_detections([_seen("mav-2", 999)])
    model.sim_step()
    assert "confirm_request" not in _types([model.collect_reply()])
    assert model.mav("mav-2").confirmation is None


def test_no_vote_before_timeout_counts_as_false_positive() -> None:
    model = _start()
    # the verifier is held by Unity and never reaches its viewpoint, so it never votes
    replies = _run(model, 200, _detector_sees_once, hold_verifier=True)
    types = _types(replies)
    assert "vote" not in types
    assert "false_positive" in types
    assert all(_back_to_patrol(m) for m in model.mavs)
    assert replies[-1]["mission"]["status"] == "searching"


def test_nothing_new_after_target_confirmed() -> None:
    model = _start()
    replies = _run(model, 400, _detector_keeps_seeing)
    assert replies[-1]["mission"]["status"] == "found"
    for tick in range(5):  # keep ticking after found, the detector still sees the person
        model.apply_unity_state(
            _fake_unity(model, dict(zip(IDS, STARTS, strict=True)), 1000 + tick, None)
        )
        model.apply_detections({"mav-1": [_seen("mav-1", 1000 + tick)]})
        model.sim_step()
        replies.append(model.collect_reply())
    types = _types(replies)
    after = types[types.index("target_confirmed") + 1 :]
    assert after == ["mission_end"]
    assert types.count("confirm_request") == 1
