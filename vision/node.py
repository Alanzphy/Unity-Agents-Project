"""VisionNode: the perception agent of one MAV (ADR 0004, docs/agents.md).

Each MAV has one node. Every node shares one detector (one loaded model). A node turns its
drone's camera frame into ``agents.domain.Detection`` objects (docs/api.md ``detections[]``):

- ``confidence``: YOLO's "this is a person".
- ``match_score``: how well the person matches the mission description. Today only the color
  word is used (e.g. "orange jacket"): the share of torso pixels in that color, weighted by
  ``confidence``. Without a color word it equals ``confidence``.
- ``world_position``: the person's feet in world space. A ray from the camera pose through the
  bbox bottom-center, at the distance where a person of ``PERSON_HEIGHT`` spans the bbox height.
  Needs no terrain model (the forest ground is not flat).
"""

from __future__ import annotations

import base64
import binascii
import math
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np

from agents.domain import Detection, Vec3

PERSON_HEIGHT = 1.7
"""Assumed height (m) of a standing person, used to estimate the distance."""

PERSON_DEPTH = 0.45
"""Assumed front-to-back size (m) of a person (shoulders, torso). Seen from above it adds to the
bbox height: from 50 deg down a person spans about 30% more pixels than its height alone."""

TORSO = (0.15, 0.55)
"""Rows of the bbox (fraction of its height, from the top) where a jacket is."""

FULL_MATCH_SHARE = 0.35
"""Share of torso pixels in the described color that counts as a full color match."""

HISTORY = 20
"""Detections each node remembers (latest first out)."""

# OpenCV HSV: hue 0-179, saturation and value 0-255. Night frames are dark and blue-tinted, so the
# chromatic colors need only moderate saturation and value.
_HUES: dict[str, tuple[tuple[int, int], ...]] = {
    "red": ((0, 3), (165, 179)),
    "orange": ((3, 22),),
    "yellow": ((22, 35),),
    "green": ((35, 85),),
    "blue": ((95, 130),),
    "purple": ((130, 165),),
}
_MIN_SATURATION = 50
_MIN_VALUE = 30
_COLOR_WORDS = re.compile(r"\b(" + "|".join([*_HUES, "white", "black", "gray", "grey"]) + r")\b")


class PersonDetector(Protocol):
    """What a node needs from the shared detector (``vision.detector.YoloDetector``)."""

    def detect(self, frame: np.ndarray, mav_id: str, conf_min: float = 0.25) -> list[Any]: ...


def parse_color(description: str) -> str | None:
    """First color word of the description ("Person with an orange jacket" -> "orange")."""
    match = _COLOR_WORDS.search(description.lower())
    if match is None:
        return None
    return "gray" if match.group(1) == "grey" else match.group(1)


def color_share(image: np.ndarray, color: str) -> float:
    """Share of pixels of a BGR image that look like ``color``."""
    if image.size == 0:
        return 0.0
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    if color in _HUES:
        hue = np.zeros(h.shape, dtype=bool)
        for lo, hi in _HUES[color]:
            hue |= (h >= lo) & (h <= hi)
        mask = hue & (s >= _MIN_SATURATION) & (v >= _MIN_VALUE)
    elif color == "white":
        mask = (s < _MIN_SATURATION) & (v >= 120)
    elif color == "black":
        mask = v < 45
    else:  # gray
        mask = (s < _MIN_SATURATION) & (v >= 45) & (v < 120)
    return float(mask.mean())


def decode_jpeg_b64(data: str) -> np.ndarray | None:
    """Decode ``camera.image_jpeg_b64`` (docs/api.md) to a BGR frame; ``None`` if invalid."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw:
        return None
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


@dataclass(frozen=True)
class CameraPose:
    """Camera of one drone in one tick (``camera`` in ``POST /step``)."""

    position: Vec3
    rotation: tuple[float, float, float, float]  # quaternion x, y, z, w (Unity)
    fov_deg: float  # vertical
    width: int
    height: int

    @classmethod
    def from_api(cls, camera: Mapping[str, Any]) -> CameraPose:
        x, y, z, w = (float(c) for c in camera["rotation"])
        return cls(
            Vec3.from_list(camera["position"]),
            (x, y, z, w),
            float(camera["fov_deg"]),
            int(camera["width"]),
            int(camera["height"]),
        )

    @property
    def focal_px(self) -> float:
        return (self.height / 2) / math.tan(math.radians(self.fov_deg) / 2)

    def rotate(self, v: Vec3) -> Vec3:
        """Rotate a camera-space vector to world space (v' = q v q*)."""
        qx, qy, qz, qw = self.rotation
        # t = 2 * cross(q.xyz, v); v' = v + w * t + cross(q.xyz, t)
        tx = 2 * (qy * v.z - qz * v.y)
        ty = 2 * (qz * v.x - qx * v.z)
        tz = 2 * (qx * v.y - qy * v.x)
        return Vec3(
            v.x + qw * tx + (qy * tz - qz * ty),
            v.y + qw * ty + (qz * tx - qx * tz),
            v.z + qw * tz + (qx * ty - qy * tx),
        )

    def ray(self, u: float, v: float) -> Vec3:
        """World unit direction through pixel (u, v), origin top-left. Unity camera: +z forward."""
        local = Vec3(u - self.width / 2, self.height / 2 - v, self.focal_px)
        d = self.rotate(local)
        return d * (1 / d.length())


def feet_position(camera: CameraPose, bbox: tuple[int, int, int, int]) -> Vec3:
    """World position of the feet of a person seen in ``bbox`` (x1, y1, x2, y2)."""
    x1, y1, x2, y2 = bbox
    ray = camera.ray((x1 + x2) / 2, y2)
    # A person seen from `elevation` below the horizon spans about
    # focal * (height * cos(elevation) + depth * sin(elevation)) / distance pixels.
    elevation = math.asin(max(-1.0, min(1.0, -ray.y)))
    extent = PERSON_HEIGHT * math.cos(elevation) + PERSON_DEPTH * math.sin(elevation)
    distance = camera.focal_px * extent / max(1, y2 - y1)
    return camera.position + ray * distance


class VisionNode:
    """Perception of one MAV. All nodes share one ``detector`` (one loaded model, ADR 0004)."""

    def __init__(
        self, drone_id: str, detector: PersonDetector, description: str, conf_min: float = 0.25
    ) -> None:
        self.drone_id = drone_id
        self.detector = detector
        self.color = parse_color(description)
        self.conf_min = conf_min
        self.history: deque[Detection] = deque(maxlen=HISTORY)

    def match_score(
        self, frame: np.ndarray, bbox: tuple[int, int, int, int], confidence: float
    ) -> float:
        if self.color is None:
            return confidence
        x1, y1, x2, y2 = bbox
        height = y2 - y1
        torso = frame[y1 + int(TORSO[0] * height) : y1 + max(1, int(TORSO[1] * height)), x1:x2]
        color = min(1.0, color_share(torso, self.color) / FULL_MATCH_SHARE)
        return round(color * (0.5 + 0.5 * min(1.0, confidence / 0.5)), 3)

    def infer(self, frame: np.ndarray, camera: CameraPose, tick: int) -> list[Detection]:
        """People in this tick's frame, as Detections for this node's MAV."""
        found = []
        for raw in self.detector.detect(frame, self.drone_id, self.conf_min):
            bbox = tuple(raw["bbox"])
            found.append(
                Detection(
                    drone_id=self.drone_id,
                    tick=tick,
                    bbox=bbox,
                    confidence=raw["confidence"],
                    match_score=self.match_score(frame, bbox, raw["confidence"]),
                    world_position=feet_position(camera, bbox),
                )
            )
        self.history.extend(found)
        return found
