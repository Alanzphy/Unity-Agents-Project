"""OpenVINO backend for ``YoloDetector`` (ADR 0004, ADR 0009).

Loads an exported Ultralytics IR (``yolo11n_openvino_model/``, ``.xml`` + ``.bin``) once and
compiles it once for one device. Every ``VisionNode`` shares the detector, hence this one
compiled model; inference runs on a fresh infer request per call, so requests are never shared.

Pre- and post-processing mirror the Ultralytics predict pipeline (letterbox with ``auto=False``,
best-class filter, class-aware NMS with IoU 0.5, max 300 detections), so the boxes match the
PyTorch path within FP16 noise. The model output is raw ``[1, 84, 8400]`` (``nms: null`` in the
export): 4 ``xywh`` values in input pixels plus 80 COCO class scores.
"""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

PERSON_CLASS_ID = 0
"""COCO class ``person``; the only class this detector returns (docs/api.md)."""

IOU_THRESHOLD = 0.5
"""NMS IoU threshold, the Ultralytics ``predict`` default (``PREDICT_IOU``)."""

MAX_DETECTIONS = 300
"""Maximum detections per frame, the Ultralytics ``max_det`` default."""

PADDING_VALUE = 114
"""Letterbox pad value, the Ultralytics default."""

INPUT_CHANNELS = 3


def resolve_device(device: str | None) -> str:
    """Map a ``YoloDetector`` ``device`` to an OpenVINO device name.

    ``None`` and ``"cpu"`` become ``"CPU"``; ``"cuda"`` (any index) becomes ``"GPU"``;
    anything else is uppercased as given (e.g. ``"GPU.1"``).
    """
    if device is None:
        return "CPU"
    name = device.split(":")[0].upper()
    return {"CPU": "CPU", "CUDA": "GPU"}.get(name, name)


def resolve_xml(model_path: str | Path) -> Path:
    """The ``.xml`` file of an IR given the file itself or its export folder.

    :raises FileNotFoundError: if the folder has no ``.xml`` or the ``.bin`` weights are missing.
    """
    path = Path(model_path)
    if path.is_file() and path.suffix == ".xml":
        xml = path
    elif path.is_dir():
        candidates = sorted(path.glob("*.xml"))
        if not candidates:
            raise FileNotFoundError(f"no .xml file in OpenVINO model folder {path}")
        xml = candidates[0]
    else:
        raise FileNotFoundError(f"OpenVINO model not found: {path}")
    if not xml.with_suffix(".bin").is_file():
        raise FileNotFoundError(f"OpenVINO weights not found: {xml.with_suffix('.bin')}")
    return xml


class OpenVinoBackend:
    """Preprocess -> compiled inference -> postprocess for one frame at a time."""

    def __init__(self, model_path: str | Path, device: str | None = None, imgsz: int = 640) -> None:
        self.imgsz = imgsz
        self.device = resolve_device(device)
        xml = resolve_xml(model_path)  # before the import: a missing IR is a config error
        import openvino as ov  # imported here: CI runs the tests without openvino installed

        core = ov.Core()
        ir = core.read_model(model=str(xml), weights=str(xml.with_suffix(".bin")))
        self.compiled_model = core.compile_model(ir, self.device)
        logger.info("OpenVINO model %s compiled for %s", xml, self.device)

    def infer(self, image: np.ndarray, conf_min: float) -> list[tuple[list[float], float]]:
        """People in one BGR frame.

        :param image: BGR ``numpy`` image (already validated by the caller).
        :param conf_min: minimum confidence (strictly greater, as in Ultralytics).
        :return: ``[([x1, y1, x2, y2], confidence), ...]`` in original-frame pixels,
            best confidence first. The caller rounds and clamps to the frame.
        """
        blob, (ratio, pad_left, pad_top) = _letterbox(image, self.imgsz)
        outputs = self.compiled_model(blob)
        output = next(iter(outputs.values()))  # (1, 84, 8400)
        rows = output[0].transpose(1, 0)  # (8400, 84): xywh then 80 class scores
        return _postprocess(rows, image.shape, ratio, pad_left, pad_top, conf_min)


def _letterbox(image: np.ndarray, imgsz: int) -> tuple[np.ndarray, tuple[float, int, int]]:
    """Resize preserving aspect ratio, center-pad to ``imgsz`` x ``imgsz`` with 114.

    Mirrors Ultralytics ``LetterBox(auto=False, center=True)`` as used by ``predict`` on a
    non-PyTorch backend.

    :return: ``(blob, (ratio, pad_left, pad_top))``; blob is ``(1, 3, imgsz, imgsz)`` float32
        in RGB order scaled to [0, 1].
    """
    height, width = image.shape[:2]
    ratio = min(imgsz / width, imgsz / height)
    new_width = max(round(width * ratio), 1)
    new_height = max(round(height * ratio), 1)
    resized = (
        cv2.resize(image, (new_width, new_height), interpolation=cv2.INTER_LINEAR)
        if (new_width, new_height) != (width, height)
        else image
    )
    pad_x = imgsz - new_width
    pad_y = imgsz - new_height
    left = round(pad_x / 2 - 0.1)
    top = round(pad_y / 2 - 0.1)
    right = round(pad_x / 2 + 0.1)
    bottom = round(pad_y / 2 + 0.1)
    padded = cv2.copyMakeBorder(
        resized,
        top,
        bottom,
        left,
        right,
        cv2.BORDER_CONSTANT,
        value=(PADDING_VALUE,) * INPUT_CHANNELS,
    )
    blob = padded[:, :, ::-1].transpose(2, 0, 1)[np.newaxis]  # BGR -> RGB, HWC -> NCHW, batch
    blob = np.ascontiguousarray(blob, dtype=np.float32) / 255.0
    return blob, (ratio, left, top)


def _postprocess(
    rows: np.ndarray,
    image_shape: tuple[int, ...],
    ratio: float,
    pad_left: int,
    pad_top: int,
    conf_min: float,
) -> list[tuple[list[float], float]]:
    """Raw ``(8400, 84)`` rows to people in original-frame pixels, best confidence first."""
    class_scores = rows[:, 4 : 4 + 80]
    best_class = class_scores.argmax(axis=1)
    confidence = class_scores.max(axis=1)
    # best class only and strictly above the threshold, as Ultralytics does
    keep = (best_class == PERSON_CLASS_ID) & (confidence > conf_min)
    if not keep.any():
        return []
    boxes = xywh_to_xyxy(rows[keep, :4])
    confidence = confidence[keep]

    order = np.argsort(-confidence, kind="stable")
    boxes, confidence = boxes[order], confidence[order]
    kept = _nms(boxes, confidence)[:MAX_DETECTIONS]

    height, width = image_shape[:2]
    detections: list[tuple[list[float], float]] = []
    for index in kept:
        x1, y1, x2, y2 = boxes[index]
        detections.append(
            (
                [
                    (x1 - pad_left) / ratio,
                    (y1 - pad_top) / ratio,
                    (x2 - pad_left) / ratio,
                    (y2 - pad_top) / ratio,
                ],
                float(confidence[index]),
            )
        )
    logger.debug(
        "%d people above conf %.2f (frame %dx%d)", len(detections), conf_min, width, height
    )
    return detections


def xywh_to_xyxy(boxes: np.ndarray) -> np.ndarray:
    """``[cx, cy, w, h]`` to ``[x1, y1, x2, y2]`` (columns)."""
    cx, cy, width, height = boxes.T
    return np.stack([cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2], axis=1)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float = IOU_THRESHOLD) -> list[int]:
    """Greedy NMS on ``xyxy`` boxes; ``scores`` must already be sorted best first.

    Single class here (``person`` only), so class-aware and class-agnostic NMS coincide.
    """
    x1, y1, x2, y2 = boxes.T
    areas = np.maximum(x2 - x1, 0) * np.maximum(y2 - y1, 0)
    remaining = np.arange(len(boxes))
    kept: list[int] = []
    while remaining.size:
        best = int(remaining[0])
        kept.append(best)
        rest = remaining[1:]
        if not rest.size:
            break
        xx1 = np.maximum(x1[best], x1[rest])
        yy1 = np.maximum(y1[best], y1[rest])
        xx2 = np.minimum(x2[best], x2[rest])
        yy2 = np.minimum(y2[best], y2[rest])
        intersection = np.maximum(xx2 - xx1, 0) * np.maximum(yy2 - yy1, 0)
        union = areas[best] + areas[rest] - intersection
        overlap = intersection / np.where(union > 0, union, 1)
        remaining = rest[overlap <= iou_threshold]
    return kept
