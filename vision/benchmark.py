"""Measure the average latency and FPS of YoloDetector at several inference sizes.

Usage (from the repo root):

    python -m vision.benchmark --image /path/to/bus.jpg --imgsz 320 640 1280
"""

from __future__ import annotations

import argparse
import time

import cv2
import numpy as np

try:
    from vision.detector import YoloDetector
except ModuleNotFoundError:  # run as a script: python vision/benchmark.py
    from detector import YoloDetector


def run_size(
    image: np.ndarray,
    imgsz: int,
    frames: int,
    warmup: int,
    model_path: str,
    device: str | None,
) -> tuple[str, float, float, int]:
    """Run the benchmark for one inference size.

    :return: ``(device, average_latency_ms, fps, persons_on_first_frame)``.
    """
    try:
        detector = YoloDetector(model_path=model_path, device=device, imgsz=imgsz)
    except Exception as error:
        raise SystemExit(f"ERROR: could not load model {model_path}: {error}") from error

    for _ in range(warmup):
        detector.detect(image, "benchmark")

    persons = 0
    start = time.perf_counter()
    for index in range(frames):
        detections = detector.detect(image, "benchmark")
        if index == 0:
            persons = len(detections)
    elapsed = time.perf_counter() - start

    avg_ms = elapsed / frames * 1000.0
    fps = frames / elapsed
    return detector.device, avg_ms, fps, persons


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="path to the test image")
    parser.add_argument("--model", default="yolo11n.pt", help="model path or name")
    parser.add_argument("--device", default=None, help="cuda|cpu (auto by default)")
    parser.add_argument("--frames", type=int, default=30, help="frames to measure per size")
    parser.add_argument("--warmup", type=int, default=5, help="warm-up frames")
    parser.add_argument("--imgsz", type=int, nargs="+", default=[640], help="inference sizes")
    args = parser.parse_args()

    image = cv2.imread(args.image)
    if image is None:
        raise SystemExit(f"ERROR: could not read image {args.image}")
    height, width = image.shape[:2]

    rows: list[tuple[int, str, float, float, int]] = []
    for imgsz in args.imgsz:
        device, avg_ms, fps, persons = run_size(
            image, imgsz, args.frames, args.warmup, args.model, args.device
        )
        rows.append((imgsz, device, avg_ms, fps, persons))

    print("=" * 64)
    print(f"model={args.model}  device={rows[0][1]}  image={args.image}  ({width}x{height})")
    print(f"frames={args.frames}  warmup={args.warmup}")
    print("=" * 64)
    print(f"{'imgsz':>6} | {'avg (ms)':>9} | {'FPS':>7} | persons")
    print(f"{'-' * 6}-+-{'-' * 9}-+-{'-' * 7}-+-{'-' * 7}")
    for imgsz, _device, avg_ms, fps, persons in rows:
        print(f"{imgsz:>6} | {avg_ms:>9.2f} | {fps:>7.2f} | {persons}")
    print("=" * 64)


if __name__ == "__main__":
    main()
