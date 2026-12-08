from __future__ import annotations

import pytest

from evaluate import evaluate

TRUTH = {
    "mission_id": "m-001",
    "people": [
        {
            "id": "person-1",
            "position": [10.0, 9.0, 20.0],
            "is_target": True,
            "appearance": "orange jacket",
        },
        {
            "id": "person-2",
            "position": [30.0, 8.0, 20.0],
            "is_target": False,
            "appearance": "blue jacket",
        },
    ],
}


def _tick(t: float, status: str, detections=(), events=()) -> dict:
    return {
        "tick": int(t * 2),
        "sim_time": t,
        "status": status,
        "coverage": 0.5,
        "zones": {"zone-1": 0.5},
        "collisions": 0,
        "drones": {},
        "detections": list(detections),
        "events": list(events),
    }


def _seen(x: float, z: float, match: float) -> dict:
    return {
        "drone_id": "mav-1",
        "bbox": [0, 0, 1, 2],
        "confidence": 0.5,
        "match_score": match,
        "world_position": [x, 9.0, z],
    }


@pytest.mark.parametrize(("x", "is_target"), [(11.0, True), (29.0, False)])
def test_only_confirming_the_target_counts_as_success(x: float, is_target: bool) -> None:
    confirmed = {"type": "target_confirmed", "position": [x, 9.0, 21.0], "votes": 2}
    metrics = evaluate(
        [
            _tick(0.0, "searching", [_seen(10.5, 20.0, 0.9), _seen(30.0, 21.0, 0.1)]),
            _tick(3.0, "found", events=[confirmed]),
        ],
        TRUTH,
    )
    assert metrics["success"] is is_target
    assert metrics["findings"][0]["person"] == ("person-1" if is_target else "person-2")
    assert metrics["findings"][0]["error_m"] == pytest.approx(1.41, abs=0.01)
    assert metrics["first_target_match_s"] == 0.0
    assert metrics["sightings"]["person-1"]["matched"] == 1
    assert metrics["sightings"]["person-2"] == {"seen": 1, "matched": 0, "median_error_m": 1.0}


def test_far_detections_and_findings_belong_to_nobody() -> None:
    confirmed = {"type": "target_confirmed", "position": [50.0, 9.0, 50.0], "votes": 2}
    metrics = evaluate([_tick(1.0, "found", [_seen(50.0, 50.0, 0.9)], [confirmed])], TRUTH)
    assert metrics["success"] is False
    assert metrics["findings"][0]["person"] is None
    assert metrics["sightings"]["none"]["seen"] == 1
    assert metrics["first_target_match_s"] is None
