from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from vision.detector import yolo_detector
from vision.detector.yolo_detector import YoloDetector

FRAME = np.zeros((480, 640, 3), dtype=np.uint8)


class _FakeBox:
    def __init__(self, cls_id: int, conf: float, xyxy: list[float]) -> None:
        self.cls = [cls_id]
        self.conf = [conf]
        self.xyxy = [xyxy]


class _FakeResult:
    def __init__(self, boxes: list[_FakeBox]) -> None:
        self.boxes = boxes


class _FakeYOLO:
    """Stand-in for ultralytics.YOLO: no weights, no network."""

    instances: list[_FakeYOLO] = []
    raise_on_init = False

    def __init__(self, *args: object, **kwargs: object) -> None:
        if _FakeYOLO.raise_on_init:
            raise RuntimeError("model load failed")
        self.boxes: list[_FakeBox] = []
        self.predict_kwargs: dict[str, object] = {}
        self.predict_calls = 0
        self.raise_on_predict = False
        _FakeYOLO.instances.append(self)

    def predict(self, **kwargs: object) -> list[_FakeResult]:
        self.predict_calls += 1
        self.predict_kwargs = kwargs
        if self.raise_on_predict:
            raise RuntimeError("inference failed")
        source = kwargs["source"]
        count = len(source) if isinstance(source, list) else 1
        return [_FakeResult(self.boxes) for _ in range(count)]


@pytest.fixture
def detector(monkeypatch: pytest.MonkeyPatch) -> YoloDetector:
    _FakeYOLO.instances.clear()
    _FakeYOLO.raise_on_init = False
    monkeypatch.setattr(yolo_detector, "YOLO", _FakeYOLO)
    return YoloDetector()


def _fake_boxes(detector: YoloDetector) -> list[_FakeBox]:
    assert isinstance(detector.model, _FakeYOLO)
    return detector.model.boxes


def test_output_schema_is_exactly_api_md(detector: YoloDetector) -> None:
    _fake_boxes(detector).append(_FakeBox(0, 0.87, [312.4, 140.2, 380.6, 300.1]))

    detections = detector.detect(FRAME, "mav-1")

    assert len(detections) == 1
    detection = detections[0]
    assert set(detection) == {"drone_id", "bbox", "confidence"}
    assert isinstance(detection["drone_id"], str)
    assert detection["drone_id"] == "mav-1"
    assert isinstance(detection["bbox"], list)
    assert len(detection["bbox"]) == 4
    assert all(isinstance(value, int) for value in detection["bbox"])
    assert isinstance(detection["confidence"], float)


def test_bbox_is_rounded_and_clamped_to_frame(detector: YoloDetector) -> None:
    _fake_boxes(detector).append(_FakeBox(0, 0.9, [-10.4, -5.6, 700.2, 500.8]))

    bbox = detector.detect(FRAME, "mav-1")[0]["bbox"]

    assert bbox == [0, 0, 640, 480]


def test_only_person_class_is_returned(detector: YoloDetector) -> None:
    boxes = _fake_boxes(detector)
    boxes.append(_FakeBox(0, 0.9, [10.0, 10.0, 50.0, 50.0]))
    boxes.append(_FakeBox(2, 0.8, [60.0, 60.0, 90.0, 90.0]))  # car

    detections = detector.detect(FRAME, "mav-1")

    assert len(detections) == 1
    assert detector.model.predict_kwargs["classes"] == [0]


@pytest.mark.parametrize(
    "frame",
    [None, np.array([]), np.zeros((0, 640, 3), dtype=np.uint8), "/no/such/file.jpg", 42],
    ids=["none", "empty-array", "zero-rows", "missing-path", "bad-type"],
)
def test_invalid_frames_return_empty_list(detector: YoloDetector, frame: object) -> None:
    assert detector.detect(frame, "mav-1") == []  # type: ignore[arg-type]


def test_image_path_is_accepted(detector: YoloDetector, tmp_path: Path) -> None:
    path = tmp_path / "frame.jpg"

    # missing path already covered above; here an unreadable one
    path.write_bytes(b"not an image")
    assert detector.detect(path, "mav-1") == []

    assert cv2.imwrite(str(path), FRAME)
    _fake_boxes(detector).append(_FakeBox(0, 0.5, [1.0, 2.0, 3.0, 4.0]))
    assert len(detector.detect(str(path), "mav-1")) == 1


def test_model_load_failure_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(yolo_detector, "YOLO", _FakeYOLO)
    _FakeYOLO.raise_on_init = True

    with pytest.raises(RuntimeError, match="model load failed"):
        YoloDetector()


def test_detect_batch_returns_one_entry_per_mav(detector: YoloDetector) -> None:
    _fake_boxes(detector).append(_FakeBox(0, 0.7, [1.0, 2.0, 3.0, 4.0]))

    batch = detector.detect_batch({"mav-1": FRAME, "mav-2": FRAME, "mav-3": "/no/such/file.jpg"})

    assert list(batch) == ["mav-1", "mav-2", "mav-3"]
    assert len(batch["mav-1"]) == 1
    assert len(batch["mav-2"]) == 1
    assert batch["mav-3"] == []
    assert batch["mav-1"][0]["drone_id"] == "mav-1"
    assert batch["mav-2"][0]["drone_id"] == "mav-2"


def test_conf_min_is_forwarded_to_model(detector: YoloDetector) -> None:
    detector.detect(FRAME, "mav-1", conf_min=0.6)

    assert detector.model.predict_kwargs["conf"] == 0.6


def test_detect_batch_runs_one_inference_for_all_valid_frames(detector: YoloDetector) -> None:
    frames = {"mav-1": FRAME, "mav-2": None, "mav-3": FRAME}

    detector.detect_batch(frames)  # type: ignore[arg-type]

    assert detector.model.predict_calls == 1
    source = detector.model.predict_kwargs["source"]
    assert isinstance(source, list)
    assert len(source) == 2  # the invalid frame is skipped


def test_failed_inference_returns_empty_lists(detector: YoloDetector) -> None:
    _fake_boxes(detector).append(_FakeBox(0, 0.9, [1.0, 2.0, 3.0, 4.0]))
    detector.model.raise_on_predict = True

    assert detector.detect(FRAME, "mav-1") == []
    assert detector.detect_batch({"mav-1": FRAME, "mav-2": FRAME}) == {"mav-1": [], "mav-2": []}
