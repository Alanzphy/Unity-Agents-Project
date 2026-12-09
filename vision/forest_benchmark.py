r"""Compare YOLO11n in PyTorch against its OpenVINO FP16 and INT8 exports on the forest test set.

For every model and device it measures accuracy (Precision, Recall, mAP@50 with ``yolo val``),
model-only latency per frame (mean, p95, FPS), process CPU and peak RAM, and model size. It also
times full ``/step`` updates of ``server.py`` (3 drones: vision + agents + request handling) once
per model. Each measurement runs in a fresh process so memory and device state do not leak.

The forest test set comes from Unity (menu *MAV Swarm > Capture forest test set*, written to
``runs/forest_testset``). Usage from the repo root:

    python -m vision.forest_benchmark \
        --fp16 yolo11n_openvino_model --int8 yolo11n_int8_openvino_model

Writes ``results.json``, ``results.md`` and ``latency.png`` to ``runs/benchmark/<host>-<time>/``.
Missing models and devices are skipped and reported.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import statistics
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from multiprocessing import get_context
from pathlib import Path
from typing import Any

DESCRIPTION = "Person with an orange jacket in the north quadrant"
FOREST_AREA = {"min": [0.0, -5.0, 0.0], "max": [41.32, 37.0, 41.62]}  # BosqueNocturno_Colisiones
DRONES = ("mav-1", "mav-2", "mav-3")
TICK_BUDGET_MS = 500.0
INT8_MAX_MAP50_LOSS = 0.02  # keep INT8 only if it loses at most 2 points of mAP@50
IMGSZ = 640
CONF = 0.25  # VisionNode's default threshold


@dataclass
class Variant:
    """One model on one device."""

    name: str  # "PyTorch", "FP16" or "INT8"
    model: str
    device: str  # Ultralytics names: "cpu", or "xpu" for the Intel GPU through OpenVINO

    @property
    def label(self) -> str:
        return f"{self.name} {'GPU' if self.device == 'xpu' else 'CPU'}"


def _dataset_yaml(data: Path, folder: Path) -> Path:
    """Write a data YAML with an absolute path so ``yolo val`` works from any working directory."""
    yaml = folder / "forest_test.yaml"
    images = (data / "test" / "images").resolve()
    yaml.write_text(f"path: {images.parent}\ntrain: images\nval: images\nnames:\n  0: person\n")
    return yaml


def _model_size_mb(model: Path) -> float:
    files = [model] if model.is_file() else [*model.glob("*.bin"), *model.glob("*.xml")]
    return sum(f.stat().st_size for f in files) / 1e6


def _measure(variant: Variant, data: str, repeats: int) -> dict[str, Any]:
    """Accuracy, latency and resources of one variant. Runs in its own process."""
    import cv2
    import psutil
    from ultralytics import YOLO

    process = psutil.Process()
    model = YOLO(variant.model, task="detect")
    with tempfile.TemporaryDirectory() as folder:
        metrics = model.val(
            data=str(_dataset_yaml(Path(data), Path(folder))),
            imgsz=IMGSZ,
            batch=1,
            device=variant.device,
            classes=[0],
            plots=False,
            verbose=False,
            project=folder,
            name="val",
        )

    frames = [cv2.imread(str(p)) for p in sorted((Path(data) / "test" / "images").glob("*.jpg"))]

    def predict(frame: Any) -> None:
        model.predict(
            frame, imgsz=IMGSZ, conf=CONF, classes=[0], device=variant.device, verbose=False
        )

    for frame in frames[:10]:  # warm-up: first inferences compile kernels and allocate buffers
        predict(frame)
    process.cpu_percent(None)
    peak_rss = process.memory_info().rss
    times_ms: list[float] = []
    for _ in range(repeats):
        for frame in frames:
            start = time.perf_counter()
            predict(frame)
            times_ms.append((time.perf_counter() - start) * 1000.0)
            peak_rss = max(peak_rss, process.memory_info().rss)
    cpu = process.cpu_percent(None) / psutil.cpu_count()

    mean = statistics.fmean(times_ms)
    return {
        **asdict(variant),
        "label": variant.label,
        "precision": float(metrics.box.mp),
        "recall": float(metrics.box.mr),
        "map50": float(metrics.box.map50),
        "mean_ms": mean,
        "p95_ms": statistics.quantiles(times_ms, n=20, method="inclusive")[18],
        "fps": 1000.0 / mean,
        "cpu_percent": cpu,
        "ram_mb": peak_rss / 1e6,
        "size_mb": _model_size_mb(Path(variant.model)),
        "frames": len(times_ms),
    }


def _measure_ticks(model: str, data: str, ticks: int) -> dict[str, Any]:
    """Time full POST /step updates with 3 drones through the real server. Own process."""
    os.environ["YOLO_MODEL"] = model
    with tempfile.TemporaryDirectory() as runs:
        os.environ["RUNS_DIR"] = runs
        from fastapi.testclient import TestClient

        import server

        folder = Path(data) / "test"
        frames = json.loads((folder / "meta.json").read_text())["frames"]
        jpegs = {
            f["name"]: base64.b64encode(
                (folder / "images" / f"{f['name']}.jpg").read_bytes()
            ).decode()
            for f in frames
        }
        client = TestClient(server.app)
        mission = client.post(
            "/mission",
            json={
                "description": DESCRIPTION,
                "area": FOREST_AREA,
                "drones": [
                    {"id": d, "position": frames[i]["drone_position"]} for i, d in enumerate(DRONES)
                ],
                "tick_interval": 0.5,
                "time_limit": 300,
            },
        ).json()

        times_ms: list[float] = []
        for tick in range(ticks + 1):  # tick 0 loads the model and is not counted
            drones = []
            for i, drone_id in enumerate(DRONES):
                frame = frames[(tick * len(DRONES) + i) % len(frames)]
                drones.append(
                    {
                        "id": drone_id,
                        "position": frame["drone_position"],
                        "velocity": [0.0, 0.0, 0.0],
                        "battery": 1.0,
                        "collided": False,
                        "camera": {
                            "width": 640,
                            "height": 480,
                            "fov_deg": frame["fov_deg"],
                            "position": frame["camera_position"],
                            "rotation": frame["camera_rotation"],
                            "image_jpeg_b64": jpegs[frame["name"]],
                        },
                    }
                )
            request = {
                "mission_id": mission["mission_id"],
                "tick": tick,
                "sim_time": tick * 0.5,
                "drones": drones,
            }
            start = time.perf_counter()
            response = client.post("/step", json=request)
            elapsed = (time.perf_counter() - start) * 1000.0
            response.raise_for_status()
            if tick:
                times_ms.append(elapsed)

    return {
        "model": model,
        "median_ms": statistics.median(times_ms),
        "p90_ms": statistics.quantiles(times_ms, n=10, method="inclusive")[8],
        "max_ms": max(times_ms),
        "over_budget": sum(t > TICK_BUDGET_MS for t in times_ms),
        "ticks": len(times_ms),
    }


def _in_fresh_process(function: Any, *args: Any) -> Any:
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        return pool.submit(function, *args).result()


def _hardware() -> dict[str, Any]:
    import openvino as ov
    import psutil
    import torch
    import ultralytics

    core = ov.Core()
    return {
        "devices": {d: core.get_property(d, "FULL_DEVICE_NAME") for d in core.available_devices},
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "logical_cpus": psutil.cpu_count(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "openvino": ov.__version__,
        "torch": torch.__version__,
        "ultralytics": ultralytics.__version__,
    }


def _variants(args: argparse.Namespace, devices: list[str]) -> tuple[list[Variant], list[str]]:
    variants: list[Variant] = []
    skipped: list[str] = []
    for name, model, ov_device in [
        ("PyTorch", args.pytorch, None),
        ("FP16", args.fp16, "CPU"),
        ("FP16", args.fp16, "GPU"),
        ("INT8", args.int8, "CPU"),
        ("INT8", args.int8, "GPU"),
    ]:
        device = "xpu" if ov_device == "GPU" else "cpu"
        variant = Variant(name, model, device)
        if not Path(model).exists():
            skipped.append(f"{variant.label}: model not found at {model}")
        elif ov_device is not None and not any(d.startswith(ov_device) for d in devices):
            skipped.append(f"{variant.label}: OpenVINO device {ov_device} not available")
        else:
            variants.append(variant)
    return variants, skipped


def _decision(rows: list[dict[str, Any]]) -> list[str]:
    """Speed-up of the fastest OpenVINO variant and the FP16 vs INT8 rule."""
    lines: list[str] = []
    base = next((r for r in rows if r["name"] == "PyTorch"), None)
    fastest = min(
        (r for r in rows if r["name"] != "PyTorch"), key=lambda r: r["mean_ms"], default=None
    )
    if base and fastest:
        speedup = base["mean_ms"] / fastest["mean_ms"]
        lines.append(
            f"Fastest OpenVINO: {fastest['label']}, {speedup:.2f}x the speed of PyTorch CPU "
            f"({fastest['mean_ms']:.1f} vs {base['mean_ms']:.1f} ms per frame)."
        )
    int8 = next((r for r in rows if r["name"] == "INT8"), None)
    if base and int8:
        drop = base["map50"] - int8["map50"]
        keep = "INT8" if drop <= INT8_MAX_MAP50_LOSS else "FP16"
        lines.append(
            f"INT8 mAP@50 is {abs(drop) * 100:.1f} points {'below' if drop > 0 else 'above'} "
            f"PyTorch -> use {keep} (rule: INT8 if it loses at most "
            f"{INT8_MAX_MAP50_LOSS * 100:.0f} points)."
        )
    return lines


def _markdown(report: dict[str, Any]) -> str:
    hardware = report["hardware"]
    lines = [
        "# Forest benchmark",
        "",
        f"Hardware: {', '.join(f'{d}: {n}' for d, n in hardware['devices'].items())}; "
        f"{hardware['ram_gb']} GB RAM; {hardware['os']}.",
        f"Test set: {report['test_frames']} frames, {report['test_boxes']} people. "
        f"Latency is model-only (pre-process + inference + post-process), imgsz {IMGSZ}, batch 1.",
        "",
        "| Setup | Avg ms | p95 ms | FPS | Precision | Recall | mAP@50 | Size MB | CPU % "
        "| RAM MB |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report["variants"]:
        lines.append(
            f"| {r['label']} | {r['mean_ms']:.1f} | {r['p95_ms']:.1f} | {r['fps']:.1f} | "
            f"{r['precision']:.3f} | {r['recall']:.3f} | {r['map50']:.3f} | {r['size_mb']:.1f} | "
            f"{r['cpu_percent']:.0f} | {r['ram_mb']:.0f} |"
        )
    if report["ticks"]:
        lines += [
            "",
            "Full update, 3 drones (`POST /step`: vision + agents + request handling), "
            f"budget {TICK_BUDGET_MS:.0f} ms:",
            "",
            "| Model | Median ms | p90 ms | Max ms | Over budget |",
            "|---|---|---|---|---|",
        ]
        for t in report["ticks"]:
            lines.append(
                f"| {t['name']} | {t['median_ms']:.0f} | {t['p90_ms']:.0f} | {t['max_ms']:.0f} | "
                f"{t['over_budget']}/{t['ticks']} |"
            )
    lines += ["", *report["decision"], *(f"Skipped: {s}" for s in report["skipped"])]
    return "\n".join(lines) + "\n"


def _chart(rows: list[dict[str, Any]], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(figsize=(7, 4), dpi=150)
    bars = axes.bar([r["label"] for r in rows], [r["mean_ms"] for r in rows], color="#05A8B0")
    axes.bar_label(bars, fmt="%.1f")
    axes.set_ylabel("Average time per frame (ms)")
    axes.set_title("YOLO11n on the forest test set (lower is better)")
    axes.spines[["top", "right"]].set_visible(False)
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--data", default="runs/forest_testset", help="forest test set folder")
    parser.add_argument("--pytorch", default="yolo11n.pt", help="PyTorch weights")
    parser.add_argument(
        "--fp16", default="yolo11n_openvino_model", help="OpenVINO FP16 export folder"
    )
    parser.add_argument(
        "--int8", default="yolo11n_int8_openvino_model", help="OpenVINO INT8 export folder"
    )
    parser.add_argument(
        "--repeats", type=int, default=3, help="passes over the test set for latency"
    )
    parser.add_argument(
        "--ticks", type=int, default=40, help="full /step updates per model (0 skips)"
    )
    parser.add_argument("--out", default="runs/benchmark", help="output folder")
    args = parser.parse_args()

    test = Path(args.data) / "test"
    if not (test / "meta.json").exists():
        raise SystemExit(
            f"ERROR: no forest test set at {args.data}. In Unity, open "
            "BosqueNocturno_Colisiones and run MAV Swarm > Capture forest test set."
        )
    meta = json.loads((test / "meta.json").read_text())
    hardware = _hardware()
    variants, skipped = _variants(args, list(hardware["devices"]))

    rows = []
    for variant in variants:
        print(f"Measuring {variant.label} ({variant.model}) ...", flush=True)
        rows.append(_in_fresh_process(_measure, variant, args.data, args.repeats))

    ticks = []
    if args.ticks:
        for name in dict.fromkeys(
            v.name for v in variants
        ):  # one per model; the server runs on CPU
            model = next(v.model for v in variants if v.name == name)
            print(f"Timing full updates with {name} ...", flush=True)
            ticks.append(
                {"name": name, **_in_fresh_process(_measure_ticks, model, args.data, args.ticks)}
            )

    report = {
        "hardware": hardware,
        "test_frames": len(meta["frames"]),
        "test_boxes": sum(len(f["people"]) for f in meta["frames"]),
        "variants": rows,
        "ticks": ticks,
        "decision": _decision(rows),
        "skipped": skipped,
    }
    out = Path(args.out) / f"{platform.node()}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(report, indent=2))
    markdown = _markdown(report)
    (out / "results.md").write_text(markdown)
    if rows:
        _chart(rows, out / "latency.png")
    print(markdown)
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
