# 0009 — OpenVINO runtime for YOLO inference

- Status: Accepted
- Date: 2026-12-08
- Supersedes: ADR 0008

## Context

ADR 0008 let the first detector run on Ultralytics + PyTorch before an OpenVINO export pipeline
existed. The export pipeline is in place, `VisionNode` (ADR 0004) needs the runtime the
architecture promised, and the challenge requires "YOLO optimized with OpenVINO".

## Decision

Runtime inference uses the committed OpenVINO IR of YOLO11n FP16 (`yolo11n_openvino_model/`,
`.bin` through Git LFS). `YoloDetector` loads the IR once and compiles it once per detector;
every `VisionNode` shares that detector, so one compiled model for the whole swarm (ADR 0004).
Pre- and post-processing mirror the Ultralytics predict pipeline (letterbox to 640 with pad 114,
best-class filter, NMS IoU 0.5, max 300 boxes), so `detect()` / `detect_batch()` and their
return format are unchanged.

Regenerate the IR from the (git-ignored) `yolo11n.pt`:

```bash
yolo export model=yolo11n.pt format=openvino half=True
```

Ultralytics + PyTorch remain only for training, export and the comparisons in
`vision/benchmark.py` and `vision/forest_benchmark.py`; the server defaults to the FP16 IR
(`YOLO_MODEL`).

An INT8 IR is committed next to it (`yolo11n_int8_openvino_model/`): post-training quantization
with `nncf`, calibrated on the 60 `calib/` frames of the forest test set (Unity, seeded poses
that never repeat the `test/` frames):

```bash
yolo export model=yolo11n.pt format=openvino int8=True data=runs/forest_testset/forest_calib.yaml
```

Which one the system runs follows the rule in `vision/forest_benchmark.py`: INT8 only if it loses
at most 2 points of mAP@50 against PyTorch on the forest test set, measured on the Intel target
machine; otherwise FP16. On that machine (Intel i7-10750H) INT8 scored 0.768 mAP@50 against
PyTorch's 0.753, so **the server runs the INT8 IR by default** (`YOLO_MODEL` selects FP16).

## Consequences

- Measured with `vision/benchmark.py` on CPU at 640 (`bus.jpg` 810x1080, 60 frames, warm-up 10,
  Apple M5, openvino 2026.4.1): PyTorch **25.8 ms** (38.8 FPS) vs OpenVINO **18.6 ms**
  (53.9 FPS) per frame — 1.39x, both find the same 4 persons. Well inside the 500 ms tick
  budget of the simulation.
- The models (~5.3 MB FP16, ~3.3 MB INT8) live in the repo through Git LFS; every clone can run
  inference without downloading weights.
- The detector compiles once at startup; nodes never compile per frame or per node.
- `nncf` is pinned (`requirements.in`); resolving it moved `networkx` from 3.7 to 3.6.1, a
  transitive dependency of PyTorch. First check on the forest test set (Apple M3, CPU): INT8
  mAP@50 0.772 vs PyTorch 0.748.
- Forest benchmark on the Intel i7-10750H (60 frames): PyTorch CPU 58.1 ms per frame, FP16 CPU
  54.2, FP16 iGPU 25.7 (2.26x), INT8 CPU 29.8, INT8 iGPU 29.5; full `/step` with 3 drones 225 ms
  (PyTorch) -> 106 ms (INT8). Table in `vision/README.md`.

## Rejected alternatives

- **Ultralytics OpenVINO backend (`YOLO("model.xml")`):** same IR, but it still imports torch
  at runtime and hides the compile inside the predictor; the challenge asks for OpenVINO
  explicitly and ADR 0004 speaks of a compiled model.
- **FP16 only:** simpler, but the challenge asks for quantization and the forest calibration set
  exists, so INT8 is shipped and the benchmark decides.
