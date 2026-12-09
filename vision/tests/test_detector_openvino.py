from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np
import pytest

from vision.detector.ov_backend import OpenVinoBackend, resolve_device, resolve_xml
from vision.detector.yolo_detector import YoloDetector

FRAME = np.zeros((480, 640, 3), dtype=np.uint8)
# (cx, cy, w, h, confidence, class) in 640x640 input space, as the raw IR outputs them
PersonRow = tuple[float, float, float, float, float, int]


def _person(cx: float = 320.0, cy: float = 320.0, conf: float = 0.9, **box: float) -> PersonRow:
    return (cx, cy, box.get("w", 64.0), box.get("h", 128.0), conf, 0)


class _FakeCompiled:
    """Callable standing in for a compiled OpenVINO model: raw [1, 84, 8400] output."""

    rows: list[PersonRow] = []
    raise_on_call = False

    def __init__(self) -> None:
        self.blobs: list[np.ndarray] = []

    def __call__(self, blob: np.ndarray) -> dict[int, np.ndarray]:
        if _FakeCompiled.raise_on_call:
            raise RuntimeError("inference failed")
        self.blobs.append(blob)
        output = np.zeros((1, 84, 8400), dtype=np.float32)
        for index, (cx, cy, width, height, conf, cls) in enumerate(_FakeCompiled.rows):
            output[0, 0:4, index] = (cx, cy, width, height)
            output[0, 4 + cls, index] = conf
        return {0: output}


class _FakeCore:
    """Stand-in for ``openvino.Core``: records read/compile calls, no weights, no network."""

    instances: list[_FakeCore] = []
    raise_on_compile = False

    def __init__(self) -> None:
        self.read_calls: list[tuple[str, str]] = []
        self.compile_calls: list[tuple[object, str]] = []
        self.compiled: _FakeCompiled | None = None
        _FakeCore.instances.append(self)

    def read_model(self, *, model: str, weights: str) -> object:
        self.read_calls.append((model, weights))
        return ("ir", model)

    def compile_model(self, ir: object, device: str, **kwargs: object) -> _FakeCompiled:
        if _FakeCore.raise_on_compile:
            raise RuntimeError("compile failed")
        self.compile_calls.append((ir, device))
        self.compiled = _FakeCompiled()
        return self.compiled


@pytest.fixture
def ir_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "yolo11n_openvino_model"
    folder.mkdir()
    (folder / "yolo11n.xml").write_text("<net/>")
    (folder / "yolo11n.bin").write_bytes(b"\x00")
    return folder


@pytest.fixture
def detector(monkeypatch: pytest.MonkeyPatch, ir_folder: Path) -> YoloDetector:
    _FakeCore.instances.clear()
    _FakeCore.raise_on_compile = False
    _FakeCompiled.rows = []
    _FakeCompiled.raise_on_call = False
    openvino = types.ModuleType("openvino")
    openvino.Core = _FakeCore  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openvino", openvino)
    return YoloDetector(ir_folder)


def _only_core() -> _FakeCore:
    assert len(_FakeCore.instances) == 1
    return _FakeCore.instances[0]


def test_detects_people_in_the_api_schema(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [_person()]  # center of the letterboxed 640x640 input

    detections = detector.detect(FRAME, "mav-1")

    assert len(detections) == 1
    detection = detections[0]
    assert set(detection) == {"drone_id", "bbox", "confidence"}
    assert detection["drone_id"] == "mav-1"
    assert isinstance(detection["confidence"], float)
    # 640x480 letterboxes to gain 1.0 with 80 px of pad top/bottom: cy 320 -> y 240
    assert detection["bbox"] == [288, 176, 352, 304]
    assert all(isinstance(value, int) for value in detection["bbox"])


def test_model_is_read_and_compiled_once(detector: YoloDetector) -> None:
    core = _only_core()

    assert len(core.read_calls) == 1
    assert len(core.compile_calls) == 1
    assert core.compile_calls[0][1] == "CPU"
    assert detector.device == "CPU"
    assert isinstance(detector.model, OpenVinoBackend)


def test_one_detector_is_compiled_once_and_reused(
    monkeypatch: pytest.MonkeyPatch, ir_folder: Path
) -> None:
    # Every VisionNode shares one detector (ADR 0004): many frames, one compile. Creating a
    # second detector (a second node not sharing) compiles its own model, never per frame.
    _FakeCore.instances.clear()
    _FakeCore.raise_on_compile = False
    _FakeCompiled.raise_on_call = False
    openvino = types.ModuleType("openvino")
    openvino.Core = _FakeCore  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openvino", openvino)

    shared = YoloDetector(ir_folder)
    for _ in range(3):
        shared.detect(FRAME, "mav-1")
    second = YoloDetector(ir_folder)
    del second

    assert len(_FakeCore.instances) == 2
    assert all(len(core.compile_calls) == 1 for core in _FakeCore.instances)
    assert len(_FakeCore.instances[0].compiled.blobs) == 3  # type: ignore[union-attr]


def test_conf_min_is_a_strict_threshold(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [_person(conf=0.5)]

    assert detector.detect(FRAME, "mav-1", conf_min=0.5) == []
    assert len(detector.detect(FRAME, "mav-1", conf_min=0.49)) == 1


def test_only_the_person_class_is_returned(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [
        (320.0, 320.0, 64.0, 128.0, 0.95, 2),  # car, higher score than the person below
        _person(conf=0.9),
    ]

    detections = detector.detect(FRAME, "mav-1")

    assert len(detections) == 1
    assert detections[0]["confidence"] == pytest.approx(0.9)


def test_nms_keeps_the_best_of_overlapping_people(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [
        _person(cx=300.0, conf=0.9),
        _person(cx=305.0, conf=0.7),  # almost the same box
        _person(cx=500.0, conf=0.8),  # far away, kept
    ]

    detections = detector.detect(FRAME, "mav-1")

    assert [d["confidence"] for d in detections] == [pytest.approx(0.9), pytest.approx(0.8)]


@pytest.mark.parametrize(
    "frame",
    [None, np.array([]), np.zeros((0, 640, 3), dtype=np.uint8), "/no/such/file.jpg", 42],
    ids=["none", "empty-array", "zero-rows", "missing-path", "bad-type"],
)
def test_invalid_frames_return_empty_list(detector: YoloDetector, frame: object) -> None:
    assert detector.detect(frame, "mav-1") == []  # type: ignore[arg-type]


def test_failed_inference_returns_empty_lists(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [_person()]
    _FakeCompiled.raise_on_call = True

    assert detector.detect(FRAME, "mav-1") == []
    assert detector.detect_batch({"mav-1": FRAME, "mav-2": FRAME}) == {"mav-1": [], "mav-2": []}


def test_detect_batch_returns_one_entry_per_mav(detector: YoloDetector) -> None:
    _FakeCompiled.rows = [_person()]

    batch = detector.detect_batch({"mav-1": FRAME, "mav-2": FRAME, "mav-3": "/no/such/file.jpg"})

    assert list(batch) == ["mav-1", "mav-2", "mav-3"]
    assert len(batch["mav-1"]) == 1
    assert len(batch["mav-2"]) == 1
    assert batch["mav-3"] == []
    assert batch["mav-1"][0]["drone_id"] == "mav-1"


def test_every_frame_is_inferred(detector: YoloDetector) -> None:
    detector.detect_batch({"mav-1": FRAME, "mav-2": FRAME})

    core = _only_core()
    assert core.compiled is not None
    assert len(core.compiled.blobs) == 2
    assert core.compiled.blobs[0].shape == (1, 3, 640, 640)
    assert core.compiled.blobs[0].dtype == np.float32


def test_missing_weights_raise_at_startup(tmp_path: Path) -> None:
    folder = tmp_path / "broken_openvino_model"
    folder.mkdir()
    (folder / "model.xml").write_text("<net/>")  # no .bin

    with pytest.raises(FileNotFoundError, match="weights"):
        YoloDetector(folder)


def test_compile_failure_raises_at_startup(
    monkeypatch: pytest.MonkeyPatch, ir_folder: Path
) -> None:
    openvino = types.ModuleType("openvino")
    openvino.Core = _FakeCore  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openvino", openvino)
    _FakeCore.raise_on_compile = True

    with pytest.raises(RuntimeError, match="compile failed"):
        YoloDetector(ir_folder)


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        (None, "CPU"),
        ("cpu", "CPU"),
        ("CPU", "CPU"),
        ("cuda", "GPU"),
        ("cuda:1", "GPU"),
        ("GPU.1", "GPU.1"),
    ],
)
def test_resolve_device_maps_torch_style_names(device: str | None, expected: str) -> None:
    assert resolve_device(device) == expected


def test_resolve_xml_accepts_file_and_folder(ir_folder: Path) -> None:
    assert resolve_xml(ir_folder) == ir_folder / "yolo11n.xml"
    assert resolve_xml(ir_folder / "yolo11n.xml") == ir_folder / "yolo11n.xml"


def test_resolve_xml_rejects_a_folder_without_ir(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no .xml"):
        resolve_xml(tmp_path)
