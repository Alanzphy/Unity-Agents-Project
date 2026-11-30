import pytest

from agents.domain import Bounds, Command, Vec3


def test_vec3_math() -> None:
    a, b = Vec3(1, 2, 3), Vec3(4, 6, 3)
    assert a + b == Vec3(5, 8, 6)
    assert b - a == Vec3(3, 4, 0)
    assert a.distance_to(b) == pytest.approx(5)
    assert Vec3.from_list([1, 2, 3]).to_list() == [1.0, 2.0, 3.0]


def test_bounds() -> None:
    b = Bounds.from_lists([-50, 0, -50], [50, 30, 50])
    assert b.center == Vec3(0, 15, 0)
    assert b.contains(Vec3(10, 5, -10))
    assert not b.contains(Vec3(60, 5, 0))
    with pytest.raises(ValueError):
        Bounds(Vec3(1, 0, 0), Vec3(0, 0, 0))


def test_goto_needs_target_and_speed() -> None:
    Command("mav-1", "hover")
    Command("mav-1", "goto", Vec3(0, 10, 0), 4.0)
    with pytest.raises(ValueError):
        Command("mav-1", "goto")
