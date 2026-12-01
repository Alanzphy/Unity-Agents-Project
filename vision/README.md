# vision/

YOLO person detection. Rules: [AGENTS.md](AGENTS.md).

> **Prototype / deliberate deviation from ADR 0004.** Runtime here uses **Ultralytics +
> PyTorch only, no OpenVINO**. ADR 0004 and `AGENTS.md` require OpenVINO for production, so this
> is a prototype: model loading is isolated in the `YoloDetector` constructor (`model_path`,
> `device`), so switching to an OpenVINO model later does not touch `detect()` or
> `detect_batch()`. No new ADR was written and none was modified.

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
- Invalid frame (`None`, empty array, missing/unreadable path) or a model that failed to load
  returns `[]` and logs a warning — it never raises.
- `detect_batch` takes `{mav_id: frame}` and returns `{mav_id: [detections]}`.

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
description nor the camera pose. **server / Mesa completes them**:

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
```

Tests use a fake model (no weights, no network); the real end-to-end run is the benchmark above.

## Model files

- Training/export uses `ultralytics`; this prototype also runs inference with it.
- `.pt` weights and datasets are not committed.
- Exported OpenVINO IR (`.xml` + `.bin`) is committed through Git LFS.
