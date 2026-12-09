# Agents and relationships

> Status: **Current** (deliverable: "Identificación de los agentes involucrados"): matches `main`
> as of 2026-12-09. Behaviors marked _(pending #N)_ are designed but not implemented yet.

## Agents

| Agent | Kind | Lives in | Perceives | Decides | Acts / communicates |
|---|---|---|---|---|---|
| **CentralControl** | Deliberative coordinator (1) | `agents/central_control.py` | Mission description, area bounds, MAV status (coverage, path done, uncovered box), opened and closed confirmations | Zone partition (priority half first when the description names a direction), zone assignment, end of mission; reassignment of a leftover area when a MAV finishes with cells left or stops reporting for 5 s | Assigns zones and leftovers, broadcasts mission end; registers findings (confirmed and false positives) |
| **MAV** | Hybrid: reactive (hold/skip when blocked, separation from neighbors) + deliberative (patrol, verification) (≥3) | `agents/mav.py` | Own pose, velocity, collisions, its VisionNode's detections, peer positions and messages, messages from CentralControl | Vertical climb then lawnmower lanes, when to skip and retry a waypoint; when to ask for confirmation, whether to verify and how to vote; separation layer | `goto`/`hover` commands to Unity, status reports to CentralControl; position to peers; confirmation requests, proposals and votes |
| **VisionNode** | Reactive perception agent (1 per MAV) | `vision/node.py`, created per drone by `server.py` | Camera frame + camera pose of its MAV, target description | Whether a person is present (YOLO `confidence`), how well they match the description (`match_score`: torso color) and where their feet are (`world_position`) | Detections to its MAV only |

### Non-agent participants

| Participant | Role |
|---|---|
| **Intel operator** (external actor) | Provides the textual description of the person of interest and starts the mission |
| **Visualizer / Unity** (environment) | Simulates world, physics, collisions and cameras; renders everything; executes commands. It is the environment of the agents, not a decision maker |
| **Person** (environment entity) | Passive, standing still. Forest scene: `person-1` is the target (orange jacket), three distractors (blue, white, olive jackets), all under spotlights where the canopy lets drones see them |
| **Zone** (environment entity) | Sub-area of the map assigned to one MAV |
| **Shared detector** | One `YoloDetector` used by all VisionNodes (ADR 0004). Ultralytics + PyTorch today (ADR 0008); OpenVINO _(pending #46)_ |

## Relationships

```mermaid
flowchart TB
    Op([Intel operator]) -- "mission description" --> CC[CentralControl]
    CC -- "assigns zone (1..*)" --> M1[MAV 1]
    CC -- "assigns zone" --> M2[MAV 2]
    CC -- "assigns zone" --> M3[MAV 3]
    M1 -- "status (coverage, path done)" --> CC
    M1 <-- "confirm request / vote, position" --> M2
    M2 <-- "confirm request / vote, position" --> M3
    M1 <-- "confirm request / vote, position" --> M3
    V1[VisionNode 1] -- "detections (1:1)" --> M1
    V2[VisionNode 2] -- "detections (1:1)" --> M2
    V3[VisionNode 3] -- "detections (1:1)" --> M3
    V1 & V2 & V3 -- "use" --> SM[(Shared detector YOLO11n)]
    U[Unity / Visualizer] -- "pose, collisions (each tick)" --> M1 & M2 & M3
    U -- "camera frame + pose (each tick)" --> V1 & V2 & V3
    M1 & M2 & M3 -- "movement commands" --> U
```

| From | To | Relationship | Content |
|---|---|---|---|
| Operator | CentralControl | Mission request | Description, area, number of MAVs |
| CentralControl | MAV | Coordination (1 to many) | Zone assignment, mission end; reassignment of leftover areas |
| MAV | CentralControl | Report | Status (coverage, path done, uncovered box); confirmation opened / closed (confirmed with votes, false positive) |
| MAV | MAV | Peer cooperation (many to many) | Confirmation request, proposal to verify, vote, confirmation closed; position for separation |
| VisionNode | MAV | Perception (1 to 1) | Detections of that MAV's camera only. `server.py` pairs them by drone id each tick |
| VisionNode | Shared detector | Usage (many to 1) | Person detection on the frame |
| Unity | MAV / VisionNode | Perception (environment) | Pose and collisions to the MAV; camera frame and pose to its VisionNode |
| MAV | Unity | Action (environment) | `goto` / `hover` commands |

## Scenario walk-through

"Person with an orange jacket", 3 MAVs, forest scene. Steps 5-10 are the consensus
(`protocol.md` P3).

| # | Agent | Receives | Decides | Communicates |
|---|---|---|---|---|
| 1 | CentralControl | Description + area from the operator | Split the area into 3 zones (a direction such as "north quadrant" in the description would get priority) | `assign_zone` to each MAV |
| 2 | MAV 1..3 | Its zone | Lawnmower patrol path inside the zone | `goto` commands to Unity |
| 3 | Unity | Commands | — (environment) | Every tick: poses + frames via `POST /step` |
| 4 | VisionNode 2 | Frame from MAV 2 | Person found (confidence 0.53), orange torso (`match_score` 1.0), feet about 2 m from the real position | Detection to MAV 2 |
| 5 | MAV 2 | Detection with `match_score` >= T_low | Needs confirmation from peers | `cfp(verify, position)` to MAV 1 and MAV 3 (`confirm_request` event) |
| 6 | MAV 1, MAV 3 | Confirm request | Both answer: free MAVs propose, busy ones refuse | `propose(eta)` or `refuse` |
| 7 | MAV 2 | All answers in | Accept the lowest eta (MAV 3) | `accept-proposal` to MAV 3, `reject-proposal` to the others |
| 8 | MAV 3 / VisionNode 3 | New view of the position, approaching it | Orange person within 5 m, `match_score` 0.81 | `vote(yes, 0.81)` to MAV 2 |
| 9 | MAV 2 | Votes: own yes + MAV 3 yes | Quorum reached (2) | `confirmation_closed(confirmed, votes)` to CentralControl and peers (`target_confirmed` event) |
| 10 | CentralControl | Confirmed finding | Mission `found`, finding registered | `mission_end` to all MAVs |
| 11 | MAV 1..3 | Mission end | Hover | Final commands to Unity |

Thresholds and quorum: see `protocol.md` "Parameters".
