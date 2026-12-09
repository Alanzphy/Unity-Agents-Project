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

`match_score` and `world_position` are added by **`VisionNode`** (`vision/node.py`), one per
MAV, all sharing one detector (ADR 0004). `server.py` runs each drone's frame through its node
every `/step`:

```python
from vision.node import CameraPose, VisionNode, decode_jpeg_b64

node = VisionNode("mav-1", detector, "Person with an orange jacket")
frame = decode_jpeg_b64(drone["camera"]["image_jpeg_b64"])  # BGR, or None if invalid
found = node.infer(
    frame, CameraPose.from_api(drone["camera"]), tick
)  # list[agents.domain.Detection]
```

- `match_score`: share of torso pixels (15-55% of the bbox height) in the description's color
  word, weighted by the person confidence; equals `confidence` when the description has no color.
  Tuned on night frames of the forest scene, where everything is tinted blue.
- `world_position`: feet position from the camera pose and the person's apparent size (no terrain
  model, see `docs/api.md`).

## Benchmark

```bash
# from the repo root
python -m vision.benchmark --image /path/bus.jpg --frames 30 --warmup 5 --imgsz 320 640 1280
```

Prints average latency (ms) and FPS per inference size, plus how many persons it found.

**In the simulation** (baseline for the OpenVINO switch, #46): whole `POST /step` with three
drones, i.e. three 640x480 JPEG decodes + three `VisionNode.infer` + one model step, measured over
a forest mission (61 ticks) with Ultralytics + PyTorch on CPU (Apple M3):

| | ms |
|---|---|
| first tick (loads YOLO once) | 2462 |
| median | 147 |
| p90 | 176 |
| max | 266 |

Unity sends a tick every 500 ms, so the server keeps up (0 ticks over 500 ms).

### Forest benchmark: PyTorch vs OpenVINO FP16/INT8

1. **Test set.** In Unity, open `BosqueNocturno_Colisiones` and run *MAV Swarm > Capture forest
   test set* (about 1 min). It writes `runs/forest_testset/` (git-ignored): `test/` (60 drone-camera
   frames, 640x480, YOLO labels) for the metrics and `calib/` (60 other poses) for INT8
   calibration. Labels come from the scene, not by hand: each box is the visible part of a person
   (the pixels that change when Unity hides that person), so canopy-hidden people are not labeled.
   Poses are seeded, so every machine captures the same set.
2. **Exports** (#46). INT8 needs `nncf` and calibrates on the forest frames:

   ```bash
   yolo export model=yolo11n.pt format=openvino half=True
   yolo export model=yolo11n.pt format=openvino int8=True data=runs/forest_testset/forest_calib.yaml
   ```

3. **Run** (one command, about 5 min on a laptop):

   ```bash
   python -m vision.forest_benchmark --fp16 yolo11n_openvino_model --int8 yolo11n_int8_openvino_model
   ```

For PyTorch CPU and each OpenVINO model on the Intel CPU and integrated GPU it reports Precision,
Recall and mAP@50 (`yolo val`), model-only latency (mean, p95, FPS), process CPU and peak RAM,
and model size; plus full `POST /step` updates (3 drones) per model. It prints the table, applies
the rule "INT8 only if it loses at most 2 points of mAP@50 against PyTorch, else FP16", and saves
`results.json`, `results.md` and `latency.png` to `runs/benchmark/<host>-<time>/`. Missing models
or devices are skipped and listed.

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
