# 0008 — Ultralytics runtime for the vision prototype

- Status: Superseded by [ADR 0009](0009-openvino-runtime.md) (2026-12-08)
- Date: 2026-12-01
- Amends: ADR 0004 (runtime backend only)

## Context

ADR 0004 and `vision/AGENTS.md` fix OpenVINO as the only runtime for inference. The first
detector (`YoloDetector`, issue #6) needs to run end to end before an OpenVINO export pipeline
exists, so it uses Ultralytics + PyTorch directly.

## Decision

During the prototype, runtime inference **may use Ultralytics + PyTorch** (`yolo11n.pt`).
OpenVINO stays the target runtime. Model loading is isolated in the `YoloDetector` constructor
(`model_path`, `device`), so switching backends does not change `detect()` or `detect_batch()`.

Everything else in ADR 0004 still holds: one `VisionNode` per MAV, all sharing **one** loaded
model.

## Consequences

- The detector works now; measured on CPU (`bus.jpg`): 320 -> 9.5 ms, 640 -> 26.3 ms,
  1280 -> 95.3 ms per frame.
- PyTorch is needed at runtime (already pinned through `ultralytics`).
- Until the switch to OpenVINO, the "optimized with OpenVINO" part of the challenge is not met.

## Rejected alternatives

- **OpenVINO from the start:** blocks the first detector on the export pipeline.
