from agents.domain import Bounds, Detection, MissionDescription, Vec3
from agents.model import SwarmModel
from agents.params import PATROL_ALTITUDE

# night forest search area (unity/night-forest), ground at y ~104-119
AREA = Bounds(Vec3(9.11, 100, 159.43), Vec3(50.43, 160, 201.05))
IDS = ["mav-1", "mav-2", "mav-3"]
STARTS = [Vec3(15, 120, 165), Vec3(30, 120, 165), Vec3(45, 120, 165)]
DT = 0.5


def _start(time_limit: float = 300.0) -> SwarmModel:
    model = SwarmModel({"drone_ids": IDS})
    model.sim_setup()
    model.start_mission(
        MissionDescription("orange jacket, north quadrant", AREA, IDS, STARTS, DT, time_limit)
    )
    return model


def _fake_unity(model: SwarmModel, positions: dict[str, Vec3], tick: int, reply: dict | None):
    """Move each drone toward its last goto target at its speed, like Unity physics would."""
    if reply:
        for cmd in reply["commands"]:
            if cmd["type"] == "goto":
                pos, target = positions[cmd["drone_id"]], Vec3.from_list(cmd["target"])
                d = target - pos
                dist = d.length()
                step = min(dist, cmd["speed"] * DT)
                positions[cmd["drone_id"]] = pos + d * (step / dist) if dist else pos
    return {
        "mission_id": "m-001",
        "tick": tick,
        "sim_time": tick * DT,
        "drones": [
            {
                "id": i,
                "position": p.to_list(),
                "velocity": [0, 0, 0],
                "battery": 1.0,
                "collided": False,
            }
            for i, p in positions.items()
        ],
    }


def _run(model: SwarmModel, ticks: int) -> list[dict]:
    positions = dict(zip(IDS, STARTS, strict=True))
    replies, reply = [], None
    for tick in range(ticks):
        model.apply_unity_state(_fake_unity(model, positions, tick, reply))
        model.sim_step()
        reply = model.collect_reply()
        replies.append(reply)
        if reply["mission"]["status"] != "searching":
            break
    return replies


def test_first_reply_matches_contract() -> None:
    reply = _run(_start(), 1)[0]
    assert reply["tick"] == 0
    assert reply["detections"] == [] and reply["events"] == []
    assert reply["mission"] == {"status": "searching", "coverage": 0.0, "collisions": 0}
    assert sorted(c["drone_id"] for c in reply["commands"]) == IDS
    for cmd in reply["commands"]:
        assert cmd["type"] == "goto" and cmd["speed"] > 0
        assert cmd["target"][1] == PATROL_ALTITUDE


def test_swarm_covers_the_area_and_ends_not_found() -> None:
    replies = _run(_start(time_limit=1e9), 2000)
    coverages = [r["mission"]["coverage"] for r in replies]
    assert coverages == sorted(coverages)  # never goes down
    assert replies[-1]["mission"]["status"] == "not_found"
    assert replies[-1]["mission"]["coverage"] == 1.0
    assert all(c["type"] == "hover" for c in replies[-1]["commands"])


def test_timeout() -> None:
    replies = _run(_start(time_limit=5.0), 100)
    assert replies[-1]["mission"]["status"] == "timeout"
    assert replies[-1]["tick"] == 10


def _state(tick: int) -> dict:
    return _fake_unity(None, dict(zip(IDS, STARTS, strict=True)), tick, None)


def test_detections_reach_their_mav_and_the_reply_for_one_tick_only() -> None:
    model = _start()
    seen = Detection("mav-2", 0, (10, 20, 30, 40), 0.8, 0.7, Vec3(20, 105, 180))
    model.apply_unity_state(_state(0))
    model.apply_detections({"mav-2": [seen]})
    model.sim_step()
    assert model.mav("mav-2").detections == [seen] and model.mav("mav-1").detections == []
    assert model.collect_reply()["detections"] == [
        {
            "drone_id": "mav-2",
            "bbox": [10, 20, 30, 40],
            "confidence": 0.8,
            "match_score": 0.7,
            "world_position": [20.0, 105.0, 180.0],
        }
    ]
    model.apply_unity_state(_state(1))  # next tick without vision output
    model.sim_step()
    assert model.collect_reply()["detections"] == []


def test_emitted_events_are_sent_in_the_current_tick_only() -> None:
    model = _start()
    model.apply_unity_state(_state(0))
    model.sim_step()
    event = {"type": "confirm_request", "from": "mav-2", "position": [20.0, 105.0, 180.0]}
    model.emit(event)
    assert model.collect_reply()["events"] == [event]
    model.apply_unity_state(_state(1))
    model.sim_step()
    assert model.collect_reply()["events"] == []
