"""Contract tests for server.py against docs/api.md."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import server

MISSION = {
    "description": "Person with an orange jacket in the north quadrant",
    "area": {"min": [-50, 0, -50], "max": [50, 30, 50]},
    "drones": [
        {"id": "mav-1", "position": [-40, 10, -40]},
        {"id": "mav-2", "position": [0, 10, -40]},
        {"id": "mav-3", "position": [40, 10, -40]},
    ],
    "tick_interval": 0.5,
    "time_limit": 300,
}


def _drone(drone_id: str, position: list[float], collided: bool = False) -> dict:
    return {
        "id": drone_id,
        "position": position,
        "velocity": [0.0, 0.0, 0.0],
        "battery": 0.9,
        "collided": collided,
        "camera": {
            "width": 640,
            "height": 480,
            "fov_deg": 60,
            "position": position,
            "rotation": [0.0, 0.0, 0.0, 1.0],
            "image_jpeg_b64": "",
        },
    }


def _step(mission_id: str, tick: int = 0, sim_time: float = 0.0, drones=None) -> dict:
    if drones is None:
        drones = [_drone(d["id"], d["position"]) for d in MISSION["drones"]]
    return {"mission_id": mission_id, "tick": tick, "sim_time": sim_time, "drones": drones}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("RUNS_DIR", str(tmp_path))
    server.reset_state()
    return TestClient(server.app)


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_DEMO", "1")


@pytest.fixture
def mission(client: TestClient) -> dict:
    response = client.post("/mission", json=MISSION)
    assert response.status_code == 200
    return response.json()


def test_each_step_is_logged_for_evaluation(
    client: TestClient, mission: dict, tmp_path: Path
) -> None:
    for tick in range(3):
        client.post("/step", json=_step(mission["mission_id"], tick=tick, sim_time=tick * 0.5))

    log = tmp_path / f"{mission['mission_id']}.jsonl"
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert [x["tick"] for x in lines] == [0, 1, 2]
    assert lines[-1]["status"] == "searching"
    assert set(lines[-1]["zones"]) == {z["id"] for z in mission["zones"]}
    assert lines[-1]["drones"]["mav-1"] == MISSION["drones"][0]["position"]


def test_mission_assigns_one_zone_per_drone(mission: dict) -> None:
    assert mission["mission_id"] == "m-001"
    zones = mission["zones"]
    assert [z["id"] for z in zones] == ["zone-1", "zone-2", "zone-3"]
    assert sorted(z["drone_id"] for z in zones) == ["mav-1", "mav-2", "mav-3"]
    for zone in zones:
        assert set(zone) == {"id", "drone_id", "min", "max"}
        assert len(zone["min"]) == 3 and len(zone["max"]) == 3


def test_mission_uses_priority_direction_from_description(mission: dict) -> None:
    # "north quadrant": the north half (z >= 0) is split first, as in docs/api.md.
    first = mission["zones"][0]
    assert first["min"] == [-50.0, 0.0, 0.0]
    assert first["max"] == [0.0, 30.0, 50.0]


def test_new_mission_gets_a_new_id(client: TestClient, mission: dict) -> None:
    second = client.post("/mission", json=MISSION).json()
    assert second["mission_id"] == "m-002"


@pytest.mark.parametrize(
    "change",
    [
        {"drones": []},
        {
            "drones": [
                {"id": "mav-1", "position": [0, 0, 0]},
                {"id": "mav-1", "position": [1, 0, 1]},
            ]
        },
        {"area": {"min": [10, 0, 10], "max": [0, 30, 0]}},
        {"drones": [{"id": "control", "position": [0, 0, 0]}]},
        {"area": {"min": [0, 0], "max": [1, 1, 1]}},
    ],
    ids=["no-drones", "duplicate-ids", "min-greater-than-max", "control-id", "vector-of-two"],
)
def test_invalid_mission_returns_422(client: TestClient, change: dict) -> None:
    assert client.post("/mission", json={**MISSION, **change}).status_code == 422


def test_unknown_fields_are_ignored(client: TestClient) -> None:
    response = client.post("/mission", json={**MISSION, "future_field": 1})
    assert response.status_code == 200


def test_step_echoes_tick_and_follows_contract(client: TestClient, mission: dict) -> None:
    response = client.post("/step", json=_step(mission["mission_id"], tick=42, sim_time=21.0))

    assert response.status_code == 200
    body = response.json()
    assert body["tick"] == 42
    assert body["detections"] == []
    assert body["events"] == []
    assert body["mission"] == {"status": "searching", "coverage": 0.0, "collisions": 0}
    assert len(body["commands"]) == 3
    for command in body["commands"]:
        assert command["type"] == "goto"
        assert set(command) == {"drone_id", "type", "target", "speed"}


def test_demo_sends_each_drone_to_its_zone_center_at_its_altitude(
    client: TestClient, mission: dict, demo
) -> None:
    body = client.post("/step", json=_step(mission["mission_id"])).json()

    commands = {c["drone_id"]: c for c in body["commands"]}
    for zone in mission["zones"]:
        center_x = (zone["min"][0] + zone["max"][0]) / 2
        center_z = (zone["min"][2] + zone["max"][2]) / 2
        assert commands[zone["drone_id"]]["target"] == [center_x, 10.0, center_z]


def test_demo_drone_at_its_zone_center_hovers(client: TestClient, mission: dict, demo) -> None:
    zone = mission["zones"][0]
    center = [(zone["min"][0] + zone["max"][0]) / 2, 10.0, (zone["min"][2] + zone["max"][2]) / 2]

    body = client.post(
        "/step", json=_step(mission["mission_id"], drones=[_drone(zone["drone_id"], center)])
    ).json()

    assert body["commands"] == [{"drone_id": zone["drone_id"], "type": "hover"}]


def test_step_counts_collided_drones(client: TestClient, mission: dict) -> None:
    drones = [_drone("mav-1", [0, 10, 0], collided=True), _drone("mav-2", [0, 10, 0])]

    body = client.post("/step", json=_step(mission["mission_id"], drones=drones)).json()

    assert body["mission"]["collisions"] == 1


def test_step_after_time_limit_reports_timeout(client: TestClient, mission: dict) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], sim_time=300.0)).json()

    assert body["mission"]["status"] == "timeout"
    assert all(c["type"] == "hover" for c in body["commands"])


def test_step_with_wrong_mission_id_returns_409(client: TestClient, mission: dict) -> None:
    assert client.post("/step", json=_step("m-999")).status_code == 409


def test_step_without_mission_returns_409(client: TestClient) -> None:
    assert client.post("/step", json=_step("m-001")).status_code == 409


def test_step_with_missing_field_returns_422(client: TestClient, mission: dict) -> None:
    request = _step(mission["mission_id"])
    del request["drones"][0]["camera"]
    assert client.post("/step", json=request).status_code == 422


def test_step_climbs_straight_up_to_patrol_altitude(client: TestClient, mission: dict) -> None:
    body = client.post("/step", json=_step(mission["mission_id"])).json()

    commands = {c["drone_id"]: c for c in body["commands"]}
    for drone in MISSION["drones"]:
        x, _, z = drone["position"]
        # PATROL_ALTITUDE (145) clamped to the area (y <= 30); no diagonal climb through trees
        assert commands[drone["id"]]["target"] == [x, 30.0, z]


def test_swarm_covers_the_area_and_reports_not_found(client: TestClient, mission: dict) -> None:
    """Fly the drones like Unity would (speed * tick_interval toward each goto target)."""
    positions = {d["id"]: d["position"] for d in MISSION["drones"]}
    dt = MISSION["tick_interval"]
    coverage = []
    for tick in range(2000):
        drones = [_drone(i, p) for i, p in positions.items()]
        body = client.post(
            "/step", json=_step(mission["mission_id"], tick=tick, sim_time=tick * dt, drones=drones)
        ).json()
        coverage.append(body["mission"]["coverage"])
        if body["mission"]["status"] != "searching":
            break
        for c in body["commands"]:
            if c["type"] == "goto":
                pos, target = positions[c["drone_id"]], c["target"]
                delta = [t - p for t, p in zip(target, pos, strict=True)]
                dist = sum(d * d for d in delta) ** 0.5
                k = min(1.0, c["speed"] * dt / dist) if dist else 0.0
                positions[c["drone_id"]] = [p + d * k for p, d in zip(pos, delta, strict=True)]

    assert body["mission"]["status"] == "not_found"
    assert coverage[-1] == 1.0 and coverage == sorted(coverage)
    for zone in mission["zones"]:  # patrol stayed inside each zone
        x, _, z = positions[zone["drone_id"]]
        assert zone["min"][0] <= x <= zone["max"][0] and zone["min"][2] <= z <= zone["max"][2]
    assert all(c["type"] == "hover" for c in body["commands"])


# --- Demo mode (STUB_DEMO=1) ---------------------------------------------------------------------


def _zone_of(mission: dict, drone_id: str) -> dict:
    return next(z for z in mission["zones"] if z["drone_id"] == drone_id)


def test_demo_is_off_by_default(client: TestClient, mission: dict) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=5)).json()

    assert body["detections"] == []
    assert body["events"] == []


def test_demo_detection_and_confirm_request(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=5)).json()

    zone = _zone_of(mission, "mav-1")
    ground = [(zone["min"][0] + zone["max"][0]) / 2, 0.0, (zone["min"][2] + zone["max"][2]) / 2]
    assert body["detections"] == [
        {
            "drone_id": "mav-1",
            "bbox": [312, 140, 380, 300],
            "confidence": 0.62,
            "match_score": 0.71,
            "world_position": ground,
        }
    ]
    assert body["events"] == [{"type": "confirm_request", "from": "mav-1", "position": ground}]
    assert body["mission"]["status"] == "confirming"


def test_demo_votes_from_the_other_drones(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=6)).json()

    assert body["events"] == [
        {"type": "vote", "from": "mav-2", "yes": True, "confidence": 0.81},
        {"type": "vote", "from": "mav-3", "yes": True, "confidence": 0.81},
    ]
    assert body["mission"]["status"] == "confirming"


def test_demo_target_confirmed(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=7)).json()

    zone = _zone_of(mission, "mav-1")
    ground = [(zone["min"][0] + zone["max"][0]) / 2, 0.0, (zone["min"][2] + zone["max"][2]) / 2]
    assert body["events"] == [{"type": "target_confirmed", "position": ground, "votes": 3}]
    assert body["mission"]["status"] == "found"


def test_demo_detecting_drone_rotates_each_cycle(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=25)).json()

    assert body["detections"][0]["drone_id"] == "mav-2"


def test_demo_coverage_grows_with_time(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], tick=0, sim_time=75.0)).json()

    assert body["mission"]["coverage"] == 0.25
    assert body["events"] == []


def test_demo_timeout_sends_everyone_home(client: TestClient, mission: dict, demo) -> None:
    body = client.post("/step", json=_step(mission["mission_id"], sim_time=300.0)).json()

    assert body["mission"]["status"] == "timeout"
    assert body["mission"]["coverage"] == 1.0
    assert body["commands"] == [
        {"drone_id": d, "type": "return_home"} for d in ("mav-1", "mav-2", "mav-3")
    ]
