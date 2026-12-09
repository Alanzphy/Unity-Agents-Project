# Run the demo

> Status: **Current** (`main`, 2026-12-09). A mission ends `found` once two drones agree on the
> target (consensus, `protocol.md` P3).

Three drones search a night forest for "a person with an orange jacket". Unity renders the world
and the drone cameras; Python (`server.py`) runs the swarm agents (AgentPy) and person detection
(YOLO) once per 0.5 s tick.

![The four people in the forest scene: the target in the orange jacket (far left) and three distractors](images/forest-overview.jpg)

## What you need

| | Version |
|---|---|
| Unity | **6000.3.29f1** exactly (Unity Hub) |
| Python | 3.12 ([uv](https://docs.astral.sh/uv/) installs it for you) |
| Git LFS | any recent ([git-lfs.com](https://git-lfs.com)): terrain, textures and models are LFS files |
| Internet | first run only: Python packages and the YOLO weights (`yolo11n.pt`, 5.4 MB) download automatically |

## 1. Get the code

```bash
git lfs install
git clone https://github.com/Alanzphy/Unity-Agents-Project.git
cd Unity-Agents-Project
git lfs pull          # in case the clone ran before Git LFS was installed
```

## 2. Start the Python side

```bash
uv venv --python 3.12 .venv
uv pip install -r requirements.txt     # large: includes PyTorch
.venv/bin/uvicorn server:app           # Windows: .venv\Scripts\uvicorn server:app
```

It listens on `http://127.0.0.1:8000`. Leave it running.

## 3. Start Unity

1. Unity Hub -> **Add project from disk** -> the `unity/` folder (not the repo root). The first
   import takes a few minutes.
2. Open `Assets/_Project/Experiments/BosqueNocturno_Colisiones.unity` (also the build's first
   scene).
3. Press **Play**. On macOS keep the Unity window in front: a background editor pauses Play Mode
   and no ticks reach the server.

## 4. What you should see

| Time | What happens |
|---|---|
| 0 s | Unity sends `POST /mission`; the server splits the forest into 3 zones. The first tick loads the OpenVINO model (about 2 s); the drones wait in place |
| 0-6 s | Each drone climbs straight up to the patrol altitude (y 37, above the canopy) |
| 6-20 s | Each drone sweeps its zone in lanes 10 m apart. Their cameras detect the people under the forest spotlights; the target gets `match_score` about 1.0, the distractors 0 |
| about 7-20 s | A drone that matches the target asks another to verify (`confirm_request`, 7.3 s in the run below); the verifier flies to a viewpoint, votes yes and the target is confirmed (19.6 s); the mission ends `found` (20.1 s) and the drones keep hovering. Drones that pass close to each other separate in altitude layers 3.5 m apart, going down from the 37 m ceiling (smallest distance between drones in that run: 6.9 m) |

Unity displays (Game view -> **Display** menu):

| Display | Shows |
|---|---|
| Display 1 | Ground view of the search area, with the HUD: mission, status, coverage, collisions, a yellow marker per detection, the protocol events, and in the bottom-right corner the frame one drone sent with its boxes (orange = matches the description) |
| Displays 2-4 | The camera of each drone (the frames that go to YOLO) |
| Display 5 | Fixed view of the target, for the confirmation |

What one drone sends and what vision makes of it (boxes and scores drawn from the server's reply
for that tick):

![Drone camera frame: the target is matched (orange box, match 1.00) and a distractor is not (match 0.00)](images/drone-view.jpg)

## 5. Score the run

After the drones stop, from the repo root:

```bash
.venv/bin/python evaluate.py runs/m-001.jsonl
```

It compares the server's log with where Unity placed each person (`runs/m-001_truth.json`).
Example on `main` today (server on the OpenVINO FP16 model, Apple M3):

```
status      found (SUCCESS)
duration    30.4 s, 57 ticks
coverage    57%  zone-1 78%  zone-2 78%  zone-3 36%
collisions  0 ticks (max 0 at once)
target      first matched at 3.2 s
confirmed   person-1 at 19.7 s, 0.25 m off, 2 votes
sightings (matched = match_score >= 0.5):
  person-1  TARGET orange jacket       seen  42, matched  39, median error 0.24 m
  person-2  blue jacket                seen   5, matched   0, median error 2.58 m
  person-3  white jacket               seen  39, matched   0, median error 3.84 m
  person-4  olive jacket               seen  71, matched   0, median error 1.67 m
  none      no person (trees, drones)  seen  11, matched   0
```

Mission ids restart at `m-001` every time the server starts, so each server start overwrites the
previous run.

## Fly a drone yourself

During the mission you can take one drone and fly it. The box in the top-right corner of Display 1
always shows the keys; press **H** (or **-** on the gamepad) for the full list. While you pilot a
drone, Unity ignores the server's orders for it. It still sends its frames, so vision keeps
detecting, and it still brakes before trunks and the ground. The view follows it from behind, with
its camera in the bottom-right corner. When you release it, it goes back to the server's last
order.

| Action | Keyboard | Gamepad (mode 2) |
|---|---|---|
| Take / release the selected drone | T | A (east button) |
| Next / previous drone | N | R / L |
| Forward / back, sideways | W / S, A / D | Right stick |
| Up / down | R / F | Left stick up / down |
| Turn | Q / E | Left stick left / right |
| Show / hide controls | H | - (select) |

The gamepad sticks steer only after you take the drone with the gamepad's own button, so a
connected pad you are not using cannot move a drone you fly with the keyboard.

## Scripted demo (no vision)

`STUB_DEMO=1 .venv/bin/uvicorn server:app` replaces the agents and vision with a scripted reply:
drones fly to their zone centers and every 10 s one of them "detects" someone, the others vote and
the target is confirmed. Useful to see the protocol events without waiting for a real search.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Console: `Failed to load 'Assets/_Project/Terrain/TerrenoBosque.asset'`, grey ground, pink or missing textures | Git LFS files are still pointers | `git lfs install && git lfs pull`, then click Unity's window to reimport |
| Drones never move | Server not running, or Unity is in the background (macOS) | Start `uvicorn server:app`; bring Unity to the front |
| Console: server no longer recognizes the mission (409) | The server restarted during Play | Stop and press Play again |
| First tick is slow | YOLO loads on the first frame (about 2.5 s; on the very first run it also downloads) | Wait; later ticks take about 150 ms |

More detail for the team: [setup.md](setup.md). How it works: [architecture.md](architecture.md).
