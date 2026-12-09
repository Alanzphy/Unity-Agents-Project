import agentpy as ap
import pytest

from agents.domain import Bounds, MAVState, Message, Vec3, Zone
from agents.mav import MAV, plan_lawnmower
from agents.params import PATROL_ALTITUDE, STUCK_SECONDS, SWEEP_SPACING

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
    assert mav.outbox == []  # not in a /step yet: no status report


def test_mav_in_step_reports_status() -> None:
    mav = _mav_with_zone()
    mav.update_from_unity(mav.position, Vec3(0, 0, 0), 1.0, False)
    mav.step()
    status = mav.outbox[-1].content
    assert status["action"] == "status" and status["coverage"] == 0.0 and not status["done"]
    assert status["position"] == mav.position and status["uncovered"] is None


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


def _tick(mav: MAV, dt: float = 0.5, position: Vec3 | None = None) -> None:
    """One /step: advance sim time, report the position (unchanged = held by Unity)."""
    mav.sim_time += dt
    mav.update_from_unity(position or mav.position, Vec3(0, 0, 0), 1.0, False)
    mav.step()


def _fly(mav: MAV, dt: float = 0.5, speed: float = 4.0, hold: dict[int, float] | None = None):
    """Follow the commands like Unity would; hold[i] = seconds held before waypoint index i."""
    hold = dict(hold or {})
    for _ in range(10_000):
        cmd = mav.next_command()
        if cmd.type != "goto":
            return
        if hold.get(mav.waypoint_index, 0) > 0:
            hold[mav.waypoint_index] -= dt
            _tick(mav, dt)
            continue
        delta = cmd.target - mav.position
        dist = delta.length()
        k = min(1.0, speed * dt / dist) if dist else 0.0
        _tick(mav, dt, mav.position + delta * k)


def test_held_drone_retries_skipped_waypoint_and_covers_the_zone() -> None:
    mav = _mav_with_zone()
    n = len(mav.waypoints)
    _fly(mav, hold={3: 5.0})  # held 5 s in the middle of the path
    assert len(mav.waypoints) == n + 1  # the skipped waypoint was queued again
    assert mav.coverage == pytest.approx(1.0)
    assert mav.path_done and mav.state == MAVState.IDLE


def test_vertical_climb_is_never_skipped() -> None:
    mav = _mav_with_zone()  # climb target is (0, 30, 0)
    for _ in range(4 * int(STUCK_SECONDS / 0.5)):
        _tick(mav)  # held at the start
    assert mav.waypoint_index == 0
    assert mav.next_command().target == Vec3(0, 30, 0)


def test_waypoint_blocked_twice_is_dropped_and_reported_done() -> None:
    mav = _mav_with_zone()
    n = len(mav.waypoints)
    blocked = n - 1  # last lane end; its retry is waypoint n
    _fly(mav, hold={blocked: 60.0, n: 60.0})
    assert mav.path_done and mav.state == MAVState.IDLE
    assert mav.coverage < 1.0
    assert mav.outbox[-1].content["done"] is True


@pytest.mark.parametrize("dt", [0.01, 0.5, 2.0])
def test_stuck_detection_does_not_depend_on_tick_interval(dt: float) -> None:
    mav = _mav_with_zone()
    _fly(mav, dt=dt)
    assert len(mav.retried) == 0  # nothing was skipped
    assert mav.coverage == pytest.approx(1.0)


def test_repeated_tick_and_missing_drone_do_not_count_as_stuck() -> None:
    mav = _mav_with_zone()
    for _ in range(20):  # same sim_time again and again
        _tick(mav, dt=0.0)
    for _ in range(20):  # drone missing from /step: time passes, no update
        mav.sim_time += 0.5
        mav.step()
    assert mav.waypoint_index == 0 and not mav.retried
