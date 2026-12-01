# vision/

YOLO person detection. Rules: [AGENTS.md](AGENTS.md).

> **Prototype runtime (ADR 0008).** Inference here uses **Ultralytics + PyTorch, no OpenVINO
> yet**. OpenVINO stays the target runtime: model loading is isolated in the `YoloDetector`
> constructor (`model_path`, `device`), so switching later does not touch `detect()` or
> `detect_batch()`.

## Install

From the repo root (Python 3.12, exact pins in `requirements.txt`):

```bash
uv pip install -r requirements.txt      # or: pip install -r requirements.txt
```

`yolo11n.pt` (~5.4 MB) downloads automatically on first use and is git-ignored — never commit it.

## Use

```python
from vision.detector import YoloDetector

detector = YoloDetector(model_path="yolo11n.pt")  # device = cuda if present, else cpu
dets = detector.detect(frame_bgr, mav_id="mav-1", conf_min=0.25)
# [{"drone_id": "mav-1", "bbox": [x1, y1, x2, y2], "confidence": 0.88}, ...]

batch = detector.detect_batch({"mav-1": f1, "mav-2": f2, "mav-3": f3})
# {"mav-1": [...], "mav-2": [...], "mav-3": [...]}
```

- `frame` is a **BGR** `numpy` array or a path (`str` / `Path`) to an image.
- Invalid frame (`None`, empty array, missing/unreadable path) or a failed inference returns
  `[]` and logs a warning — a bad frame never stops the simulation.
- A model that fails to load **raises in the constructor**: it is a configuration error, so it
  fails at startup instead of returning no detections on every frame.
- `detect_batch` takes `{mav_id: frame}` and returns `{mav_id: [detections]}`. All valid frames
  go to the model in **one** batched inference; invalid ones get `[]`.

### What the detector returns vs. `docs/api.md`

The detector returns only the three fields it can compute:

| Field | Type | Notes |
|---|---|---|
| `drone_id` | `str` | the `mav_id` you passed in |
| `bbox` | `list[int]` | `[x1, y1, x2, y2]` pixels, origin top-left, rounded and clamped to the frame |
| `confidence` | `float` | person confidence |

`class` is **not** part of the contract (it appears nowhere in `docs/api.md`,
`docs/data-model.md` or `docs/class-diagram.md`); only class `0` (`person`) is returned.

`match_score` and `world_position` are **not** returned — the detector gets neither the mission
description nor the camera pose. They belong to **`VisionNode`** in `vision/`
(`docs/data-model.md`) and come in a later change:

- `match_score`: compare the detection crop against the mission description.
- `world_position`: ray-cast the bbox bottom-center through the camera pose onto `y = 0`
  (see "World position of a detection" in `docs/api.md`).

Frames from Unity arrive as **640x480 JPEG, base64, one per drone per tick** inside
`POST /step`. Decode before calling `detect()`:

```python
frame = cv2.imdecode(
    np.frombuffer(base64.b64decode(image_jpeg_b64), np.uint8), cv2.IMREAD_COLOR
)  # -> BGR numpy, ready for detect()
```

## Benchmark

```bash
# from the repo root
python -m vision.benchmark --image /path/bus.jpg --frames 30 --warmup 5 --imgsz 320 640 1280
```

Prints average latency (ms) and FPS per inference size, plus how many persons it found.

## Tests

```bash
# from the repo root
python -m pytest vision/tests -v

# without torch/ultralytics installed (what CI does)
PYTHONPATH=vision/tests/stubs python -m pytest vision/tests -v
```

CI runs the second form: `vision/tests/stubs/` holds tiny stand-ins for `torch` and
`ultralytics`, so the job installs only numpy, OpenCV and pytest (versions from
`requirements.txt`) instead of several GB of PyTorch. For OpenCV, CI installs
`opencv-python-headless` at the same version as the pinned `opencv-python`.

Tests use a fake model (no weights, no network); the real end-to-end run is the benchmark above.

## Model files

- Training/export uses `ultralytics`; this prototype also runs inference with it.
- `.pt` weights and datasets are not committed.
- Exported OpenVINO IR (`.xml` + `.bin`) is committed through Git LFS.
