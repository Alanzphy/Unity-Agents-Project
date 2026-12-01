"""YOLO person detector (prototype, Ultralytics + PyTorch only).

Returns a subset of the ``detections[]`` object from ``docs/api.md``: only the fields this
detector can compute. ``match_score`` and ``world_position`` are completed by ``VisionNode``
(``docs/data-model.md``) using the mission description and the camera pose.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict

import cv2
import numpy as np
import torch
from ultralytics import YOLO

logger = logging.getLogger(__name__)

PERSON_CLASS_ID = 0  # COCO: "person" only


def _clamp_px(value: float, limit: int) -> int:
    """Round to a pixel and clamp to the [0, limit] range."""
    return max(0, min(round(value), limit))


class Detection(TypedDict):
    """Computable subset of ``detections[]`` (docs/api.md)."""

    drone_id: str
    bbox: list[int]
    confidence: float


FrameInput = np.ndarray | str | Path


class YoloDetector:
    """Detect people with YOLO11n.

    Model loading is isolated in the constructor (``model_path`` and ``device``), so swapping
    to an OpenVINO backend later does not touch :meth:`detect` or :meth:`detect_batch`.

    :param model_path: path or name of the weights (downloaded automatically if missing).
    :param device: ``"cuda"`` / ``"cpu"``. When omitted, uses CUDA if available, else CPU.
    :param imgsz: inference side length (the benchmark uses it for 320/640/1280).
    """

    def __init__(
        self,
        model_path: str | Path = "yolo11n.pt",
        device: str | None = None,
        imgsz: int = 640,
    ) -> None:
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.imgsz = imgsz
        self.model: YOLO | None = None
        try:
            self.model = YOLO(str(model_path))
        except Exception:
            logger.exception("Could not load YOLO model from %s", model_path)

    def detect(self, frame: FrameInput, mav_id: str, conf_min: float = 0.25) -> list[Detection]:
        """Detect people in a frame.

        :param frame: BGR ``numpy`` image or a path to an image.
        :param mav_id: drone id, copied into ``drone_id``.
        :param conf_min: minimum confidence.
        :return: list of ``{"drone_id", "bbox", "confidence"}`` (docs/api.md).
            ``match_score`` and ``world_position`` are added by VisionNode from the
            description and the camera pose. An invalid frame or a dead model returns
            ``[]`` instead of raising.
        """
        if self.model is None:
            logger.warning("YOLO model not loaded; returning no detections")
            return []

        image = self._load_frame(frame)
        if image is None:
            return []

        try:
            results = self.model.predict(
                source=image,
                classes=[PERSON_CLASS_ID],
                conf=conf_min,
                imgsz=self.imgsz,
                device=self.device,
                verbose=False,
            )
        except Exception:
            logger.exception("YOLO inference failed for %s", mav_id)
            return []

        height, width = image.shape[:2]
        detections: list[Detection] = []
        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue
            for box in boxes:
                if int(box.cls[0]) != PERSON_CLASS_ID:
                    continue
                x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
                detections.append(
                    {
                        "drone_id": str(mav_id),
                        "bbox": [
                            _clamp_px(x1, width),
                            _clamp_px(y1, height),
                            _clamp_px(x2, width),
                            _clamp_px(y2, height),
                        ],
                        "confidence": float(box.conf[0]),
                    }
                )
        return detections

    def detect_batch(
        self, frames_by_mav: Mapping[str, FrameInput], conf_min: float = 0.25
    ) -> dict[str, list[Detection]]:
        """Detect people for several drones in a single call.

        :param frames_by_mav: ``{mav_id: frame}``.
        :param conf_min: minimum confidence.
        :return: ``{mav_id: [detections]}``, one entry per drone even when empty.
        """
        return {
            str(mav_id): self.detect(frame, mav_id, conf_min=conf_min)
            for mav_id, frame in frames_by_mav.items()
        }

    @staticmethod
    def _load_frame(frame: FrameInput) -> np.ndarray | None:
        """Convert the frame to a BGR ``numpy`` array; return ``None`` if it is invalid."""
        if frame is None:
            logger.warning("Frame is None; ignoring")
            return None

        if isinstance(frame, str | Path):
            path = Path(frame)
            if not path.is_file():
                logger.warning("Frame path does not exist: %s", path)
                return None
            image = cv2.imread(str(path))
        elif isinstance(frame, np.ndarray):
            image = frame
        else:
            logger.warning("Unsupported frame type: %s", type(frame).__name__)
            return None

        if image is None or image.size == 0:
            logger.warning("Empty or unreadable frame")
            return None
        return image
