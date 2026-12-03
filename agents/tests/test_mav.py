import agentpy as ap
import pytest

from agents.domain import Bounds, MAVState, Message, Vec3, Zone
from agents.mav import MAV, plan_lawnmower
from agents.params import PATROL_ALTITUDE, STUCK_TICKS, SWEEP_SPACING

ZONE = Bounds(Vec3(0, 0, 0), Vec3(40, 30, 20))


def test_lawnmower_stays_in_zone_at_patrol_altitude() -> None:
    path = plan_lawnmower(ZONE, Vec3(0, 10, 0))
    for p in path:
        assert ZONE.min.x <= p.x <= ZONE.max.x and ZONE.min.z <= p.z <= ZONE.max.z
        assert p.y == PATROL_ALTITUDE


def test_lawnmower_lanes_along_longer_side_and_close_enough() -> None:
    path = plan_lawnmower(ZONE, Vec3(0, 10, 0))
    lanes = sorted({p.z for p in path})  # zone is longer in x, so lanes have constant z
    assert len(path) == 2 * len(lanes)
    gaps = [b - a for a, b in zip(lanes, lanes[1:], strict=False)]
    assert all(g <= SWEEP_SPACING for g in gaps)
    assert lanes[0] - ZONE.min.z <= SWEEP_SPACING / 2
    assert ZONE.max.z - lanes[-1] <= SWEEP_SPACING / 2


@pytest.mark.parametrize("start", [Vec3(0, 0, 0), Vec3(40, 0, 20), Vec3(40, 0, 0), Vec3(0, 0, 20)])
def test_lawnmower_starts_at_nearest_corner(start: Vec3) -> None:
    first = plan_lawnmower(ZONE, start)[0]
    assert abs(first.x - start.x) <= 1e-9
    assert abs(first.z - start.z) <= SWEEP_SPACING / 2


def _mav_with_zone() -> MAV:
    mav = MAV(ap.Model(), drone_id="mav-1")
    mav.position = Vec3(0, 110, 0)
    mav.inbox.append(
        Message(
            "inform",
            "control",
            "mav-1",
            {"action": "assign_zone", "zone": Zone("zone-1", "mav-1", ZONE)},
        )
    )
    mav.step()
    return mav


def test_assign_zone_message_starts_patrol() -> None:
    mav = _mav_with_zone()
    assert mav.state == MAVState.PATROLLING
    cmd = mav.next_command()
    assert cmd.type == "goto" and cmd.target == mav.waypoints[0]
    assert mav.outbox[-1].content == {"action": "status", "coverage": 0.0}


def test_mav_without_zone_hovers() -> None:
    mav = MAV(ap.Model(), drone_id="mav-1")
    mav.step()
    assert mav.next_command().type == "hover"


def test_following_the_path_covers_the_zone() -> None:
    mav = _mav_with_zone()
    for wp in list(mav.waypoints):
        # fly the lane in 1 m steps, as Unity would between ticks
        start = mav.position
        n = max(1, int(start.distance_to(wp)))
        for k in range(1, n + 1):
            mav.position = start + (wp - start) * (k / n)
            mav.step()
    assert mav.coverage == pytest.approx(1.0)
    assert mav.state == MAVState.IDLE
    assert mav.next_command().type == "hover"


def test_patrol_altitude_is_clamped_to_the_zone() -> None:
    mav = _mav_with_zone()  # ZONE y range is 0..30
    assert mav.altitude == 30
    assert all(p.y == 30 for p in mav.waypoints)


def test_mav_climbs_straight_up_before_patrolling() -> None:
    mav = _mav_with_zone()  # starts at y 110, zone altitude 30
    assert mav.waypoints[0] == Vec3(0, 30, 0)
    assert mav.waypoints[1:] == plan_lawnmower(ZONE, Vec3(0, 110, 0), 30)


def test_stuck_drone_skips_to_next_waypoint() -> None:
    mav = _mav_with_zone()
    mav.position = Vec3(0, 30, 0)  # climbed
    mav.step()
    assert mav.waypoint_index == 1
    for _ in range(STUCK_TICKS):  # Unity holds it in place (obstacle ahead)
        mav.step()
    assert mav.waypoint_index == 2
    assert mav.next_command().target == mav.waypoints[2]
