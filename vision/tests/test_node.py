from __future__ import annotations

import base64
import math

import cv2
import numpy as np
import pytest

from agents.domain import Vec3
from vision.node import CameraPose, VisionNode, decode_jpeg_b64, feet_position, parse_color


def _pitched_camera(pitch_deg: float, position: Vec3, fov: float = 40.0) -> CameraPose:
    """Unity camera rotated `pitch_deg` about x (positive = looking down), facing +z."""
    half = math.radians(pitch_deg) / 2
    return CameraPose(position, (math.sin(half), 0.0, 0.0, math.cos(half)), fov, 640, 480)


def _project(camera: CameraPose, p: Vec3) -> tuple[float, float]:
    """World point -> pixel (u, v), the inverse of CameraPose.ray (rotate by q*)."""
    x, y, z, w = camera.rotation
    inverse = CameraPose(camera.position, (-x, -y, -z, w), camera.fov_deg, 640, 480)
    local = inverse.rotate(p - camera.position)
    f = camera.focal_px
    return 320 + f * local.x / local.z, 240 - f * local.y / local.z


@pytest.mark.parametrize(
    ("pitch", "feet"),
    [(50.0, Vec3(2.0, 5.0, 25.0)), (35.0, Vec3(-4.0, 8.0, 40.0)), (60.0, Vec3(0.0, 0.0, 14.0))],
)
def test_feet_position_recovers_a_person_on_uneven_ground(pitch: float, feet: Vec3) -> None:
    camera = _pitched_camera(pitch, Vec3(0.0, 30.0, 0.0))
    # a person is a 1.7 m tall, 0.45 m deep column standing on `feet` (its near edge)
    corners = [feet + Vec3(0.0, y, dz) for y in (0.0, 1.7) for dz in (0.0, 0.45)]
    rows = [_project(camera, c)[1] for c in corners]
    u_feet, _ = _project(camera, feet)
    bbox = (round(u_feet) - 4, round(min(rows)), round(u_feet) + 4, round(max(rows)))
    estimate = feet_position(camera, bbox)
    distance = (feet - camera.position).length()
    assert estimate.distance_to(feet) < 0.06 * distance  # pixel rounding on a ~30 px person


class _FakeDetector:
    def __init__(self, boxes: list[tuple[list[int], float]]) -> None:
        self.boxes = boxes

    def detect(self, frame: np.ndarray, mav_id: str, conf_min: float = 0.25) -> list[dict]:
        return [{"drone_id": mav_id, "bbox": b, "confidence": c} for b, c in self.boxes]


def _frame_with_people() -> tuple[np.ndarray, list[int], list[int]]:
    """Dark night frame with a person in an orange jacket and one in a blue jacket."""
    frame = np.full((480, 640, 3), (40, 30, 25), dtype=np.uint8)
    orange, blue = [100, 200, 116, 240], [300, 200, 316, 240]
    for (x1, y1, x2, y2), bgr in ((orange, (20, 70, 150)), (blue, (150, 60, 20))):
        frame[y1:y2, x1:x2] = (35, 35, 35)  # legs and head
        frame[y1 + 6 : y1 + 22, x1:x2] = bgr  # jacket
    return frame, orange, blue


def test_described_color_ranks_the_target_above_the_distractor() -> None:
    frame, orange, blue = _frame_with_people()
    node = VisionNode(
        "mav-1", _FakeDetector([(orange, 0.4), (blue, 0.6)]), "Person with an orange jacket"
    )
    camera = _pitched_camera(50.0, Vec3(0.0, 30.0, 0.0))
    target, distractor = node.infer(frame, camera, tick=7)
    assert target.match_score >= 0.5 > distractor.match_score
    assert (target.drone_id, target.tick, target.bbox) == ("mav-1", 7, tuple(orange))
    assert list(node.history) == [target, distractor]


def test_without_a_color_word_match_score_is_the_person_confidence() -> None:
    frame, orange, _ = _frame_with_people()
    node = VisionNode("mav-1", _FakeDetector([(orange, 0.42)]), "Person in the north quadrant")
    [found] = node.infer(frame, _pitched_camera(50.0, Vec3(0.0, 30.0, 0.0)), tick=0)
    assert found.match_score == 0.42


@pytest.mark.parametrize(
    ("description", "color"),
    [
        ("Person with an orange jacket in the north quadrant", "orange"),
        ("person, Grey coat", "gray"),
        ("someone wearing RED", "red"),
        ("a reddish person", None),
        ("Person in the forest", None),
    ],
)
def test_parse_color(description: str, color: str | None) -> None:
    assert parse_color(description) == color


def test_decode_jpeg_b64() -> None:
    ok, jpeg = cv2.imencode(".jpg", np.zeros((480, 640, 3), dtype=np.uint8))
    assert ok
    assert decode_jpeg_b64(base64.b64encode(jpeg.tobytes()).decode()).shape == (480, 640, 3)
    for bad in ("", "<base64>", base64.b64encode(b"not a jpeg").decode()):
        assert decode_jpeg_b64(bad) is None
