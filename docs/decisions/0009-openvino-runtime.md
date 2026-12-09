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

Ultralytics + PyTorch remain only for training, export and the comparison in
`vision/benchmark.py`; the server defaults to the IR (`YOLO_MODEL`). INT8 is not shipped: it
needs `nncf` and a calibration set captured in Unity — the "keep INT8 only if it loses at most
2 points of mAP@50 against PyTorch" rule already lives in `vision/forest_benchmark.py`.

## Consequences

- Measured with `vision/benchmark.py` on CPU at 640 (`bus.jpg` 810x1080, 60 frames, warm-up 10,
  Apple M5, openvino 2026.4.1): PyTorch **25.8 ms** (38.8 FPS) vs OpenVINO **18.6 ms**
  (53.9 FPS) per frame — 1.39x, both find the same 4 persons. Well inside the 500 ms tick
  budget of the simulation.
- The model (~5.3 MB) lives in the repo through Git LFS; every clone can run inference without
  downloading weights.
- The detector compiles once at startup; nodes never compile per frame or per node.

## Rejected alternatives

- **Ultralytics OpenVINO backend (`YOLO("model.xml")`):** same IR, but it still imports torch
  at runtime and hides the compile inside the predictor; the challenge asks for OpenVINO
  explicitly and ADR 0004 speaks of a compiled model.
- **INT8 now:** needs a new pin (`nncf`, which requires an ADR) and the forest calibration set;
  FP16 already meets the latency budget.
