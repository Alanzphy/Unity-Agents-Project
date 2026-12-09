# Architecture

> Status: **Current**: matches `main` as of 2026-12-09.

## Goal

A swarm of at least 3 MAVs patrols a 3D area, avoids collisions, detects a person matching a
text description (e.g. "person with an orange jacket in the north quadrant") with YOLO optimized
by OpenVINO, and confirms the finding by swarm consensus.

**The search ends when:** the target is confirmed by consensus, **or** all zones are covered
without a confirmed finding, **or** the time limit is reached. Success metrics: zone coverage,
registered findings, zero collisions.

## Components

```mermaid
flowchart LR
    subgraph Unity["Unity 6 (unity/)"]
        World[Environment + people]
        Drones[Drone controllers + physics]
        Cams[Drone cameras]
        Client[BridgeClient]
    end
    subgraph Python["Python 3.12 (server.py)"]
        API[HTTP API]
        Model["AgentPy model (agents/)"]
        Vision["VisionNodes + shared YOLO detector (vision/)"]
    end
    Cams --> Client
    Drones --> Client
    Client -- "POST /step (state + frames)" --> API
    API -- "commands, detections, events" --> Client
    API -- "frame + camera pose per drone" --> Vision
    Vision -- "detections per MAV" --> Model
    API --> Model
```

| Component | Responsibility | Does NOT do |
|---|---|---|
| Unity | World, people, physics, collisions, camera rendering, applying commands, visualization | Decide where drones go |
| AgentPy model | Mission, zone assignment, MAV decisions, termination, zone reassignment, consensus, separation between MAVs | Physics or rendering |
| Vision | Person detection + matching against the description + world position, per MAV | Movement decisions |
| `server.py` | Single entry point: FastAPI app (ADR 0007), decodes frames, runs each drone's VisionNode, calls `model.step()`, logs each tick to `runs/` | Business logic |

## Tick model (ADR 0003)

Unity owns time. Every tick (default **0.5 s** of simulation time) Unity sends the state of all
drones plus one camera frame per drone. Python runs exactly one `model.step()` (including
inference) and replies with commands. Unity keeps simulating with the last commands while it
waits, so the visualization stays fluid; the cost is a small, non-deterministic delay. Measured
with three drones and vision on CPU (Apple M3, PyTorch): a whole `/step` takes 147 ms median,
266 ms max, 2.5 s on the first tick (loads YOLO); see `vision/README.md`. With OpenVINO (ADR 0009) the
same `/step` takes about 78 ms with the FP16 IR on the Apple M3 and 106 ms median with the INT8
IR (server default) on the Intel i7-10750H.

```
Unity tick ──POST /step──▶ decode frames ─▶ VisionNode.infer (per MAV) ─▶ model.step() ──▶ reply
   ▲                                                                                        │
   └──────────────────────── apply commands, show detections/events ◀─────────────────────┘
```

## Testing each side alone

- **Unity:** `STUB_DEMO=1 uvicorn server:app` (scripted detections and protocol events) and the
  Unity EditMode tests (mock HTTP server, `Tests/Bridge`).
- **Vision:** `vision/tests` (fake detector, synthetic frames and camera poses).
- **Agents:** simulated detections through `SwarmModel.apply_detections` (`agents/tests`).

Integration = run `server.py`, press Play in Unity, then `python evaluate.py runs/<id>.jsonl`
to score the run against Unity's ground truth (see `setup.md`).

## Design questions

- Description matching (decided, `vision/node.py`): YOLO detects `person`; `match_score` is the
  share of torso pixels in the described color, weighted by the person confidence. Only color
  words are understood today.
- World position (decided, `docs/api.md`): ray through the bbox bottom-center at the distance
  given by the person's apparent size, so no terrain model is needed.
- Collision avoidance (split): Unity brakes a drone before solid obstacles (forest trunk sweep,
  `TreeFlightTrial`) and the MAV skips a waypoint after being held 2 s; drone-to-drone separation
  is an agent rule (decided, `protocol.md` P4): altitude layers between close neighbors.
- Zone reassignment (decided, `protocol.md` P5): CentralControl gives the uncovered part of a
  zone to a free MAV when its owner finishes with cells left or stops reporting for 5 s.
