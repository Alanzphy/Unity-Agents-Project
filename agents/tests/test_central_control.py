import itertools

import agentpy as ap
import pytest

from agents.central_control import (
    CentralControl,
    assign_zones,
    parse_priority,
    partition_area,
)
from agents.domain import Bounds, Direction, Message, MissionDescription, Vec3

AREA = Bounds(Vec3(-50, 0, -50), Vec3(50, 30, 50))


def _area_xz(b: Bounds) -> float:
    return b.size.x * b.size.z


def _overlap_xz(a: Bounds, b: Bounds) -> float:
    dx = min(a.max.x, b.max.x) - max(a.min.x, b.min.x)
    dz = min(a.max.z, b.max.z) - max(a.min.z, b.min.z)
    return max(dx, 0) * max(dz, 0)


def _assert_valid_partition(area: Bounds, zones: list[Bounds]) -> None:
    for z in zones:
        assert area.contains(z.min) and area.contains(z.max)
        assert z.min.y == area.min.y and z.max.y == area.max.y
    for a, b in itertools.combinations(zones, 2):
        assert _overlap_xz(a, b) == pytest.approx(0)
    assert sum(_area_xz(z) for z in zones) == pytest.approx(_area_xz(area))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Person with an orange jacket in the north quadrant", Direction.NORTH),
        ("someone near the SOUTHERN fence", Direction.SOUTH),
        ("red cap, east side", Direction.EAST),
        ("person with a blue shirt", None),
    ],
)
def test_parse_priority(text: str, expected: Direction | None) -> None:
    assert parse_priority(text) == expected


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7])
@pytest.mark.parametrize("priority", [None, *Direction])
def test_partition_covers_area_without_overlap(n: int, priority: Direction | None) -> None:
    zones = partition_area(AREA, n, priority)
    assert len(zones) == n
    _assert_valid_partition(AREA, zones)


def test_partition_north_matches_api_example() -> None:
    zones = partition_area(AREA, 3, Direction.NORTH)
    # docs/api.md: two zones in the north half (z >= 0), one in the south half
    assert zones[0] == Bounds(Vec3(-50, 0, 0), Vec3(0, 30, 50))
    assert zones[1] == Bounds(Vec3(0, 0, 0), Vec3(50, 30, 50))
    assert zones[2] == Bounds(Vec3(-50, 0, -50), Vec3(50, 30, 0))


@pytest.mark.parametrize("priority", list(Direction))
def test_priority_half_gets_smaller_zones(priority: Direction) -> None:
    zones = partition_area(AREA, 3, priority)
    assert _area_xz(zones[0]) < _area_xz(zones[2])


def test_partition_rejects_zero_drones() -> None:
    with pytest.raises(ValueError):
        partition_area(AREA, 0)


def test_assign_zones_sends_each_drone_to_nearest_zone() -> None:
    zones = partition_area(AREA, 3, Direction.NORTH)
    ids = ["mav-1", "mav-2", "mav-3"]
    # mav-1 starts in the south, mav-2 north-east, mav-3 north-west
    positions = [Vec3(0, 10, -40), Vec3(40, 10, 40), Vec3(-40, 10, 40)]
    assigned = {z.id: z.drone_id for z in assign_zones(zones, ids, positions)}
    assert assigned == {"zone-1": "mav-3", "zone-2": "mav-2", "zone-3": "mav-1"}


def test_assign_zones_greedy_for_many_drones() -> None:
    n = 10
    zones = partition_area(AREA, n)
    ids = [f"mav-{i + 1}" for i in range(n)]
    positions = [z.center for z in reversed(zones)]
    result = assign_zones(zones, ids, positions)
    assert sorted(z.drone_id for z in result) == sorted(ids)
    # every drone ends in the zone that contains its start
    by_id = dict(zip(ids, positions, strict=True))
    assert all(z.bounds.contains(by_id[z.drone_id]) for z in result)


def _mission(description: str = "Person with an orange jacket in the north quadrant"):
    return MissionDescription(
        description=description,
        area=AREA,
        drone_ids=["mav-1", "mav-2", "mav-3"],
        drone_positions=[Vec3(-40, 10, -40), Vec3(0, 10, -40), Vec3(40, 10, -40)],
    )


def test_central_control_start_mission() -> None:
    model = ap.Model()
    control = CentralControl(model)
    zones = control.start_mission(_mission())

    assert [z.id for z in zones] == ["zone-1", "zone-2", "zone-3"]
    assert sorted(z.drone_id for z in zones) == ["mav-1", "mav-2", "mav-3"]
    assert control.zones == zones
    # one assign_zone message per drone
    assert [(m.performative, m.receiver) for m in control.outbox] == [
        ("inform", z.drone_id) for z in zones
    ]
    assert all(m.content["action"] == "assign_zone" for m in control.outbox)


def test_central_control_rejects_duplicate_ids() -> None:
    control = CentralControl(ap.Model())
    bad = MissionDescription("x", AREA, ["mav-1", "mav-1"], [Vec3(0, 0, 0), Vec3(1, 0, 1)])
    with pytest.raises(ValueError):
        control.start_mission(bad)


def test_central_control_ends_mission_when_all_zones_covered() -> None:
    control = CentralControl(ap.Model())
    zones = control.start_mission(_mission())
    control.outbox = []
    control.inbox = [
        Message("inform", z.drone_id, "control", {"action": "status", "coverage": 1.0})
        for z in zones
    ]
    control.step(sim_time=10.0)
    assert control.status == "not_found"
    assert control.coverage == pytest.approx(1.0)
    assert sorted(m.receiver for m in control.outbox) == ["mav-1", "mav-2", "mav-3"]
    assert all(m.content["action"] == "mission_end" for m in control.outbox)


def test_central_control_timeout() -> None:
    control = CentralControl(ap.Model())
    control.start_mission(_mission())
    control.step(sim_time=300.0)
    assert control.status == "timeout"


def test_mission_ends_when_every_mav_finished_its_path() -> None:
    control = CentralControl(ap.Model())
    zones = control.start_mission(_mission())
    control.inbox = [
        Message("inform", z.drone_id, "control", {"action": "status", "coverage": c, "done": True})
        for z, c in zip(zones, [1.0, 0.8, 1.0], strict=True)
    ]
    control.step(sim_time=10.0)
    assert control.status == "not_found"


def test_drone_id_control_is_rejected() -> None:
    bad = MissionDescription("x", AREA, ["control", "mav-2"], [Vec3(0, 0, 0), Vec3(1, 0, 1)])
    with pytest.raises(ValueError):
        CentralControl(ap.Model()).start_mission(bad)
