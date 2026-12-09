# Final presentation plan

> Status: **Plan** (2026-12-09). Slide-by-slide content agreed by the team, built from the course
> guide ("Guía de Presentación Final: Proyecto para Socio Formador") and Intel's kickoff deck
> ("Edge AI & Swarm Robotics", Dr. Leo Campos, Intel Labs). Numbers marked _TBD_ come from runs
> that are still pending (see "What we still need").

**Format (course guide):** 11 slides, 10-15 min talk + 5 min technical questions from Intel. Live
demo **plus** an embedded backup video (30-45 s). Engineering review, not a school report: no code
screenshots (diagrams or at most 3 lines of pseudocode), charts with labeled axes and values on the
bars, diagrams readable in under 10 s (max 6 states, font 14 pt or larger). Slides in **English**.

## Team and timing

| Presenter | Slides | Time |
|---|---|---|
| Fabian Zahir Fuentes Gonzalez | 1 Cover, 2 Context | 1:30 |
| Alan Ruiz Silva | 3 Architecture, 4 Multi-agent design, 5 Unity, 9 Live demo | 5:30 |
| Mariana Aguilar Requena (Ari) | 6 Vision model, 7 OpenVINO pipeline, 8 Results | 3:30 |
| Mirka Giselle Gutierrez Uriarte | 10 Challenges, 11 Conclusions | 2:00 |
| Eliab Salvador Sagarnaga Rivera | Not attending: records the backup video and runs the benchmark on his Intel PC | |

Planned total: about 12.5 min (1 0:30, 2 1:00, 3 1:00, 4 2:00, 5 1:00, 6 1:00, 7 1:00, 8 1:30,
9 1:30, 10 1:00, 11 1:00), timed from the speaker notes.

## Slides

### 1. Cover and value proposition (Fabian, 0:30)

- **Title:** Edge AI & Swarm Robotics: Photorealistic digital twins for autonomous drones
- **Team:** Alan Ruiz Silva · Eliab Salvador Sagarnaga Rivera · Mirka Giselle Gutierrez Uriarte ·
  Fabian Zahir Fuentes Gonzalez · Mariana Aguilar Requena
- **Partner:** Intel (Dr. Leo Campos, Intel Labs)
- **One sentence:** "A swarm of 3 drones finds a described person in a night forest and confirms it
  by consensus, with YOLO optimized by OpenVINO, all inside a digital twin."
- **Visual:** new high-resolution aerial capture of the forest with the 3 drones patrolling
  (_TBD_, see "What we still need").

### 2. Context, challenge and scope (Fabian, 1:00)

- **Problem (Intel Labs):** testing autonomy on real drones is slow (batteries, permits, weather),
  costly (one crash, one broken drone), risky (people, property, airspace) and hard to repeat. A
  photorealistic digital twin lets the algorithms be tested before they fly.
- **Mission:** Intel sends a description ("Person with an orange jacket in the north quadrant");
  3+ drones split the area, fly without collisions, run YOLO on every camera and confirm by
  consensus.
- **Constraints:** real time (one tick every 0.5 s); no dedicated GPU (Intel CPU/iGPU with
  OpenVINO); stability (a bad frame or a server error never stops the simulation).
- **Measurable goals:** 100% area coverage; 0 collisions; the confirmed person is the target, not
  a distractor; time to find; every tick (`/step`) under 500 ms.
- **Scope:**

  | Covered | Not covered |
  |---|---|
  | Night forest, 3 drones, 4 people (1 target) | Physical drones |
  | Description by clothing color + direction (priority quadrant) | Other attributes (height, accessories) |
  | People standing still | Moving people |
  | Detection + consensus in simulation | |

  Teleoperation (item 02 of Intel's "What I expect") is not mentioned in any slide (team decision).

### 3. Integration architecture, macro (Alan, 1:00)

- **Visual:** block diagram with labeled arrows (protocol, data, rate):

  ```mermaid
  flowchart LR
    subgraph U["Unity 6 (C#)"]
      S[Forest scene + 4 people] --> C[3 drone cameras 640x480]
      C --> B[BridgeClient]
      B --> F[Drone flight + collision braking]
    end
    subgraph P["server.py (Python 3.12, FastAPI)"]
      V[VisionNode per drone: YOLO11n on OpenVINO]
      A[AgentPy swarm: CentralControl + 3 MAVs]
      L[(runs/ log)]
    end
    B -- "HTTP POST /step every 0.5 s, JSON: pose, velocity, collided + JPEG base64" --> V
    V -- detections --> A
    A -- "JSON reply: goto/hover, detections, protocol events, status" --> B
    A --> L
  ```

- **Facts under the diagram:** HTTP/REST + JSON at 2 Hz; three 640x480 JPEG frames per tick
  (about 15-25 KB each); round trip about 150 ms median with PyTorch on CPU (update with
  OpenVINO).
- **Why REST, not WebSockets (one line):** Unity owns the clock and sends one request per tick; at
  2 Hz the HTTP overhead does not matter (ADR 0003, ADR 0007).

### 4. Multi-agent design, micro (Alan, 2:00)

The guide requires four elements, readable in under 10 s.

1. **State machine of a MAV** (5 states; Climb, Patrol and Hover exist today, Verify and
   AwaitVotes are the consensus; in code Climb and Patrol are `patrolling`, Verify is `verifying`,
   Hover is `idle`, and AwaitVotes is the detector's open confirmation, while it keeps patrolling):

   ```mermaid
   stateDiagram-v2
     [*] --> Climb: zone assigned
     Climb --> Patrol: reached patrol altitude
     Patrol --> Verify: peer asks to verify and this MAV is chosen
     Patrol --> AwaitVotes: own detection with match_score >= 0.5
     AwaitVotes --> Patrol: false positive or no vote in 10 s
     Verify --> Patrol: vote sent
     AwaitVotes --> Hover: 2 yes votes (found)
     Patrol --> Hover: all zones covered or time limit
   ```

2. **Perception -> decision -> action per role:**

   | Role | Perceives | Decides | Acts |
   |---|---|---|---|
   | CentralControl (1) | Mission description, area, MAV status | Zone split (priority quadrant first), zone assignment, end of mission | `assign_zone`, `mission_end` |
   | MAV (3) | Own pose, collisions, its VisionNode's detections, peer messages | Next waypoint, skip/retry when blocked, ask to verify, vote | `goto`/`hover` to Unity, `confirm_request`, `vote` |
   | VisionNode (1 per MAV) | Camera frame + pose, description | Person? (YOLO), matches the description? (torso color), where are the feet? | Detections to its MAV |

3. **Coordination: hybrid.** Centralized zone assignment by CentralControl (no duplicated patrol:
   zones do not overlap and each drone covers only its own); decentralized confirmation between
   peers by Contract-Net and voting (one confirmation open at a time, known false positives are
   not asked again).

4. **Critical cases:**

   | Case | Trigger | System response | State |
   |---|---|---|---|
   | Ambiguous detection | `match_score` >= 0.5 (person with the described clothes) | Asks another drone to verify; confirmed with 2 votes | Done |
   | Obstacle (trunk, ground) | Flight sweep hits within 0.75 s | Unity brakes; after 2 s held the MAV skips that waypoint and retries it at the end | Done |
   | Two drones too close | Neighbor within 8 m horizontally | Altitude layers 3.5 m apart by order (hovering first, then id); pushed apart under 3 m | Done |
   | False positive | The verifier does not see the person | Position marked, never asked again | Done |

### 5. Simulation and graphics in Unity (Alan, 1:00)

- Night forest: custom terrain, 6,744 trees (Essential Nature Pack), spotlights on clearings and
  trails, URP rendering.
- People: a real 3D scan; target with an orange jacket, 3 distractors (blue, white, olive).
- Drones: 3 Mechadroid; each brakes before trunks or the ground (0.75 s collision sweep ahead).
- Camera: RenderTexture 640x480 -> JPEG quality 75, 2 Hz per drone.
- Measured decision: camera FOV 67 -> 40 deg and tilted 50 deg down. With 67 deg YOLO almost never
  detected a person from 37 m; with 40 deg it detects at all 5 clearings.
- **Visuals:** the two captures in `docs/images/` (`forest-overview.jpg`: the four people;
  `drone-view.jpg`: a drone frame with the vision result).

### 6. Vision model and baseline (Ari, 1:00)

- **Model:** YOLO11n pretrained on COCO (80 classes; we use only `person`), input 640 px.
  Official (Ultralytics): mAP50-95 39.5 on COCO val, 2.6 M parameters, 6.5 GFLOPs.
- **No training of our own** (team decision): the pretrained model plus our own evaluation on
  forest frames.
- **Own evaluation:** labeled test set of about 60 real frames from the forest scene (synthetic
  Unity captures, ground truth from Unity) -> Precision, Recall and mAP@50 for `person`, plus
  target vs distractor matching. Result on the Intel i7: Precision 0.84, Recall 0.64, mAP@50 0.75; in the final
  run the target matched 39 of 42 sightings, the distractors 0 of 115.
- **Visual:** the 2-3 metrics + `drone-view.jpg` as a real detection example.

### 7. OpenVINO optimization pipeline (Ari, 1:00)

- **Visual:** 3 horizontal steps, with measured size and time under each:
  1. **Base model:** YOLO11n (PyTorch)
  2. **Export / quantization:** OpenVINO IR (`.xml` + `.bin`), FP16 and INT8 (INT8 calibrated with
     NNCF on forest frames)
  3. **Optimized inference:** OpenVINO Runtime on Eliab's Intel PC (i7-10750H): CPU and iGPU
     (UHD 630)
- **Rule to choose what the system runs:** if INT8 loses at most 2 points of mAP@50 against
  PyTorch on our test set, the demo uses INT8; otherwise FP16.

### 8. Results: normal vs OpenVINO, mandatory (Ari, 1:30)

- One run of the benchmark script on Eliab's PC, all variants on the same ~60 forest frames.
- **Table** (rows from the guide's template):

  | Metric | PyTorch CPU (base) | OpenVINO FP16 CPU | OpenVINO FP16 iGPU | OpenVINO INT8 CPU | OpenVINO INT8 iGPU |
  |---|---|---|---|---|---|
  | Mean latency per frame (ms) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
  | p95 latency (ms) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
  | FPS (and speedup vs base) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
  | mAP@50 on our set (and change vs base) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
  | CPU % / RAM MB | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
  | Model size on disk (MB) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

  "Latency per frame" is the model alone (preprocess + inference + postprocess). One extra line
  gives the full system tick (3 drones) to show it fits in 0.5 s.
- **Bar chart:** FPS and latency per variant, labeled axes with units, values on the bars
  (generated from the same results).
- **Hardware footnote:** "Intel Core i7-10750H, Intel UHD 630, 16 GB RAM, Windows 11, input
  640x480 (model at 640), OpenVINO FP16/INT8 on CPU and iGPU."

### 9. Functional demo (Alan live on his Mac + Eliab's video, 1:30)

- Live: Alan runs the server and the forest scene on his Mac. Backup: Eliab's 30-45 s video,
  embedded in the slide; switch to it at the first error.
- **On-screen metrics:** the HUD from the integration scene (`BridgeVisualization`: mission
  status, coverage, collisions, detection boxes, protocol event feed) added to the forest scene.
- **Script (video and live demo):**

  | Seconds | What is shown |
  |---|---|
  | 0-3 | The forest and the four people (Display 1); mission text |
  | 3-8 | The 3 drones climb straight up and split the zones; one drone's camera with boxes: target with a high match, the others 0 |
  | 8-20 | Consensus: a drone asks to verify, another flies over, they vote -> `found` (20.1 s in the reference run) |
  | then | `evaluate.py` result: SUCCESS, time to confirm, 0 collisions, 2 votes |

### 10. Technical challenges and engineering decisions (Mirka, 1:00)

Three cards, Problem -> Root cause -> Solution:

| Problem | Root cause | Solution |
|---|---|---|
| The drones could not see anyone | With FOV 67 deg from 37 m a person is about 8 px, and nobody is visible under the canopy | Measured 5 clearings x 4 angles with YOLO: FOV 40 deg, tilted 50 deg, people in clearings -> detected at all 5 |
| Person position estimated badly | Uneven terrain (y -3.7 to 10.2 m) and, seen from above, a person spans about 30% more pixels because of body depth -> distance underestimated (x0.75) | Height x cos + depth x sin model, no terrain map -> median error from 3.7 m to 1.7 m |
| False matches by color at night | Night light tints everything blue; orange looks rust-brown | HSV ranges calibrated on real forest frames, torso only -> target 39 of 42, distractors 0 matches (final run) |

### 11. Conclusions, impact and scalability (Mirka, 1:00)

- **Three cards** (OpenVINO numbers _TBD_ until the Intel benchmark):
  1. "N x more FPS with OpenVINO on Intel CPU/iGPU, losing X points of mAP" (slide 8)
  2. "Found in 20 s, 2 drones agreed, 0 collisions" (final run: confirmed at 19.7 s)
  3. "0 false matches, 3 other people never confused, target located within 0.3 m"
- **Roadmap to real hardware:**
  - Vision on the NPU of Intel Core Ultra, on board each drone
  - Agents on real drones with ROS 2 (same logic, a different "Unity")
  - More attributes in the description (vision-language models instead of color only)

## What we still need

| Item | For slides | Owner | Depends on | Status |
|---|---|---|---|---|
| Consensus (P3) | 4, 9, 11 | Mirka (#34) | | Done (#58) |
| Separation + reassignment | 4 | Mirka (#45) | | Done (#61) |
| OpenVINO export + loader + ADR | 7, 8 | Ari (#46) | | Done (#63: FP16 runtime; INT8 IR calibrated on the forest) |
| Mission description "Person with an orange jacket in the north quadrant" in the forest scene | 2, 9 | Alan | | Done (#55) |
| HUD (`BridgeVisualization`) in the forest scene | 9 | Alan | | Done (#55) |
| Labeled forest test set (~60 frames) | 6, 8 | Alan | | Done (#54) |
| One-command benchmark script (all variants, table, bar chart, hardware) | 8 | Alan | test set | Done (#54) |
| Benchmark run on the Intel PC | 7, 8, 11 | Eliab | script, #46 | Ready (guide: benchmark-and-video.md) |
| High-resolution aerial cover capture | 1 | Alan | HUD, north description | Done |
| Backup video 30-45 s | 9 | Eliab | #34, HUD | Ready to record (guide: benchmark-and-video.md) |
| Final run + `evaluate.py` numbers | 9, 11 | Alan | #34 | Ready |
| Slides in Canva | all | Alan | everything above | Done with speaker notes; benchmark numbers (8, 11) and time to confirm (11) pending |
