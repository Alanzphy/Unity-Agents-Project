"""Score one mission run against Unity's ground truth (docs/data-model.md "Mission log").

    python evaluate.py runs/m-001.jsonl          # reads runs/m-001_truth.json next to it

Reports the challenge's success metrics: how the mission ended, zone coverage, collisions,
whether the confirmed finding is the target (and how far from it), and how well vision told the
target apart from the distractors. A detection belongs to the nearest person within
``MATCH_RADIUS`` meters on the ground (XZ); farther ones count as "no person" (trees, drones).
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from agents.params import T_LOW

MATCH_RADIUS = 5.0
"""Horizontal distance (m) within which a detection or finding counts as a given person."""


def _ground_distance(a: list[float], b: list[float]) -> float:
    return math.hypot(a[0] - b[0], a[2] - b[2])


def _nearest(
    position: list[float], people: list[Mapping[str, Any]]
) -> tuple[Mapping[str, Any] | None, float]:
    if not people:
        return None, math.inf
    person = min(people, key=lambda p: _ground_distance(position, p["position"]))
    distance = _ground_distance(position, person["position"])
    return (person, distance) if distance <= MATCH_RADIUS else (None, distance)


def evaluate(ticks: Iterable[Mapping[str, Any]], truth: Mapping[str, Any]) -> dict[str, Any]:
    """Metrics of one run. ``ticks``: lines of runs/<id>.jsonl; ``truth``: runs/<id>_truth.json."""
    people = list(truth["people"])
    target = next((p for p in people if p["is_target"]), None)
    ticks = list(ticks)
    if not ticks:
        raise ValueError("empty mission log")
    last = ticks[-1]

    sightings: dict[str, dict[str, Any]] = {
        p["id"]: {"seen": 0, "matched": 0, "errors": []} for p in [*people, {"id": "none"}]
    }
    first_target_match: float | None = None
    findings = []
    for tick in ticks:
        for d in tick["detections"]:
            person, distance = _nearest(d["world_position"], people)
            row = sightings[person["id"] if person else "none"]
            row["seen"] += 1
            row["matched"] += d["match_score"] >= T_LOW
            if person:
                row["errors"].append(distance)
            if person is target and d["match_score"] >= T_LOW and first_target_match is None:
                first_target_match = tick["sim_time"]
        for event in tick["events"]:
            if event["type"] == "target_confirmed":
                person, distance = _nearest(event["position"], people)
                findings.append(
                    {
                        "sim_time": tick["sim_time"],
                        "person": person["id"] if person else None,
                        "is_target": person is not None and person is target,
                        "error_m": round(distance, 2),
                        "votes": event.get("votes"),
                    }
                )

    return {
        "status": last["status"],
        "success": last["status"] == "found" and any(f["is_target"] for f in findings),
        "duration_s": round(last["sim_time"], 1),
        "ticks": len(ticks),
        "coverage": round(last["coverage"], 3),
        "zones": last["zones"],
        "ticks_with_collisions": sum(t["collisions"] > 0 for t in ticks),
        "max_collisions": max(t["collisions"] for t in ticks),
        "first_target_match_s": None
        if first_target_match is None
        else round(first_target_match, 1),
        "findings": findings,
        "sightings": {
            pid: {
                "seen": row["seen"],
                "matched": row["matched"],
                "median_error_m": round(sorted(row["errors"])[len(row["errors"]) // 2], 2)
                if row["errors"]
                else None,
            }
            for pid, row in sightings.items()
        },
        "target": target["id"] if target else None,
    }


def report(metrics: Mapping[str, Any], truth: Mapping[str, Any]) -> str:
    looks = {
        p["id"]: ("TARGET " if p["is_target"] else "") + p["appearance"] for p in truth["people"]
    }
    m = metrics
    first = m["first_target_match_s"]
    lines = [
        f"status      {m['status']} ({'SUCCESS' if m['success'] else 'no confirmed target'})",
        f"duration    {m['duration_s']} s, {m['ticks']} ticks",
        f"coverage    {m['coverage']:.0%}  "
        + "  ".join(f"{z} {c:.0%}" for z, c in m["zones"].items()),
        f"collisions  {m['ticks_with_collisions']} ticks (max {m['max_collisions']} at once)",
        f"target      first matched at {first} s"
        if first is not None
        else "target      never matched",
    ]
    for f in m["findings"]:
        wrong = "" if f["is_target"] else "  <-- WRONG PERSON"
        lines.append(
            f"confirmed   {f['person'] or 'nobody'} at {f['sim_time']:.1f} s, "
            f"{f['error_m']} m off, {f['votes']} votes{wrong}"
        )
    if not m["findings"]:
        lines.append("confirmed   none")
    lines.append(f"sightings (matched = match_score >= {T_LOW}):")
    for pid, s in m["sightings"].items():
        err = f", median error {s['median_error_m']} m" if s["median_error_m"] is not None else ""
        who = looks.get(pid, "no person (trees, drones)")
        lines.append(f"  {pid:9s} {who:26s} seen {s['seen']:3d}, matched {s['matched']:3d}{err}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log", type=Path, help="runs/<mission_id>.jsonl")
    parser.add_argument("--truth", type=Path, help="default: <log>_truth.json next to the log")
    parser.add_argument("--json", action="store_true", help="print the metrics as JSON")
    args = parser.parse_args(argv)
    truth_path = args.truth or args.log.with_name(args.log.stem + "_truth.json")
    truth = json.loads(truth_path.read_text())
    ticks = [json.loads(line) for line in args.log.read_text().splitlines() if line.strip()]
    metrics = evaluate(ticks, truth)
    print(json.dumps(metrics, indent=2) if args.json else report(metrics, truth))


if __name__ == "__main__":
    main()
