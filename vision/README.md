# vision/

YOLO person detection. Rules: [AGENTS.md](AGENTS.md).

> **Runtime: OpenVINO (ADR 0009).** Inference loads the committed INT8 IR (`yolo11n_int8_openvino_model/`)
> once and compiles it once; every `VisionNode` shares that one detector (ADR 0004).
> Ultralytics + PyTorch remains only for training, export and the benchmark comparison.

## Install

From the repo root (Python 3.12, exact pins in `requirements.txt`):

```bash
uv pip install -r requirements.txt      # or: pip install -r requirements.txt
```

The OpenVINO IR is committed through Git LFS, so inference needs no download.
`yolo11n.pt` (~5.4 MB) — only for export and the PyTorch benchmark — downloads automatically on
first use and is git-ignored: never commit it.

## Use

```python
from vision.detector import YoloDetector

detector = YoloDetector(model_path="yolo11n_openvino_model")  # OpenVINO IR, compiled for CPU
# detector = YoloDetector(model_path="yolo11n.pt")  # Ultralytics + PyTorch (export/benchmark)
dets = detector.detect(frame_bgr, mav_id="mav-1", conf_min=0.25)
# [{"drone_id": "mav-1", "bbox": [x1, y1, x2, y2], "confidence": 0.88}, ...]

batch = detector.detect_batch({"mav-1": f1, "mav-2": f2, "mav-3": f3})
# {"mav-1": [...], "mav-2": [...], "mav-3": [...]}
```

- The backend follows `model_path`: an OpenVINO IR (its folder with `.xml` + `.bin`, or the
  `.xml` itself) compiles once with OpenVINO; a `.pt` path loads Ultralytics + PyTorch.
  `device` is `CPU` for OpenVINO by default (`"GPU"` for the Intel GPU), and `cuda`/`cpu`
  (auto) for PyTorch.
- `frame` is a **BGR** `numpy` array or a path (`str` / `Path`) to an image.
- Invalid frame (`None`, empty array, missing/unreadable path) or a failed inference returns
  `[]` and logs a warning — a bad frame never stops the simulation.
- A model that fails to load **raises in the constructor**: it is a configuration error, so it
  fails at startup instead of returning no detections on every frame.
- `detect_batch` takes `{mav_id: frame}` and returns `{mav_id: [detections]}`. All valid frames
  go to the model in **one** inference pass (a single `predict` for PyTorch, one call per frame
  on the shared compiled model for OpenVINO); invalid ones get `[]`.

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
# from the repo root: one model, several sizes
python -m vision.benchmark --image /path/bus.jpg --frames 30 --warmup 5 --imgsz 320 640 1280

# PyTorch vs OpenVINO on CPU at 640 (what ADR 0009 reports)
python -m vision.benchmark --image /path/bus.jpg --imgsz 640 --device cpu \
    --model yolo11n.pt yolo11n_openvino_model
```

Prints one row per model and size: average latency (ms), FPS and how many persons it found.

**PyTorch vs OpenVINO at 640 on CPU** (`bus.jpg` 810x1080, 60 frames, warm-up 10, Apple M5,
openvino 2026.4.1):

| Model | Avg ms | FPS | Persons |
|---|---|---|---|
| `yolo11n.pt` (PyTorch) | 25.8 | 38.8 | 4 |
| `yolo11n_openvino_model` (OpenVINO FP16) | **18.6** | **53.9** | 4 |

OpenVINO is 1.39x faster per frame and finds the same persons.

**In the simulation** (PyTorch baseline, ADR 0009): whole `POST /step` with three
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
2. **Models.** Both IRs are committed (Git LFS), so `git lfs pull` is enough; the export commands
   are only to regenerate them (see "Model files").
3. **Run** (one command, about 5 min on a laptop):

   ```bash
   python -m vision.forest_benchmark
   ```

For PyTorch CPU and each OpenVINO model on the Intel CPU and integrated GPU it reports Precision,
Recall and mAP@50 (`yolo val`), model-only latency (mean, p95, FPS), process CPU and peak RAM,
and model size; plus full `POST /step` updates (3 drones) per model. It prints the table, applies
the rule "INT8 only if it loses at most 2 points of mAP@50 against PyTorch, else FP16", and saves
`results.json`, `results.md` and `latency.png` to `runs/benchmark/<host>-<time>/`. Missing models
or devices are skipped and listed.

Result on the target machine (Intel i7-10750H, UHD Graphics iGPU, 16 GB, Windows 11; 60 frames,
96 people):

| Setup | Avg ms | p95 ms | FPS | Precision | Recall | mAP@50 | Size MB |
|---|---|---|---|---|---|---|---|
| PyTorch CPU | 58.1 | 69.2 | 17.2 | 0.836 | 0.637 | 0.753 | 5.6 |
| FP16 CPU | 54.2 | 80.0 | 18.4 | 0.823 | 0.677 | 0.756 | 5.7 |
| FP16 GPU | 25.7 | 27.6 | 38.9 | 0.807 | 0.698 | 0.763 | 5.7 |
| INT8 CPU | 29.8 | 34.8 | 33.5 | 0.846 | 0.698 | 0.768 | 3.4 |
| INT8 GPU | 29.5 | 31.6 | 33.9 | 0.854 | 0.656 | 0.763 | 3.4 |

Full `POST /step` with 3 drones, median: PyTorch 225 ms, FP16 149 ms, INT8 106 ms (0 of 40 over
500 ms). OpenVINO FP16 on the iGPU is 2.26x PyTorch CPU; INT8 gains 1.5 points of mAP@50, so the
rule picks INT8, the server default.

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
`opencv-python-headless` at the same version as the pinned `opencv-python`. The OpenVINO tests
inject a fake `openvino` module through `sys.modules`, so CI needs no OpenVINO install either.

Tests use a fake model (no weights, no network); the real end-to-end run is the benchmark above.

## Model files

- Inference runs an OpenVINO IR committed at the repo root: `yolo11n_int8_openvino_model/` (INT8, the
  server default: post-training quantization with `nncf`, calibrated on the 60 `calib/` frames of
  the forest test set) and `yolo11n_openvino_model/` (FP16). `.bin` through Git LFS, `.xml` and
  `metadata.yaml` as plain Git. `YOLO_MODEL=yolo11n_openvino_model` runs the server on FP16.
- `.pt` weights and datasets are not committed; `yolo11n.pt` (~5.4 MB) downloads automatically
  on first use and is git-ignored.
- Regenerate the IRs from `yolo11n.pt` and commit them again (INT8 needs the forest test set,
  see above):

  ```bash
  yolo export model=yolo11n.pt format=openvino half=True
  yolo export model=yolo11n.pt format=openvino int8=True data=runs/forest_testset/forest_calib.yaml
  ```

- Training and export use `ultralytics`; INT8 also uses `nncf` (pinned, ADR 0009).
