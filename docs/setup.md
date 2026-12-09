# Setup

> Status: **Agreed**

## Versions (everyone uses exactly these)

| Tool | Version | Why |
|---|---|---|
| Unity | **6.3 LTS — `6000.3.29f1`** (source of truth: `unity/ProjectSettings/ProjectVersion.txt`) | ADR 0002 |
| Python | **3.12** (`.python-version`) | ADR 0005 |
| Python deps | exact pins in `requirements.txt` | ADR 0005 |
| Git LFS | any recent | binaries (ADR 0006) |

## 1. Clone (everyone)

```bash
git lfs install            # once per machine (install Git LFS first: https://git-lfs.com)
git clone https://github.com/Alanzphy/Unity-Agents-Project.git
cd Unity-Agents-Project
```

## 2. Python environment (agents, vision, and whoever runs integration)

With [uv](https://docs.astral.sh/uv/) (recommended, installs Python 3.12 for you):

```bash
uv venv --python 3.12 .venv
uv pip install -r requirements.txt
```

Or with plain Python 3.12:

```bash
python3.12 -m venv .venv                 # Windows: py -3.12 -m venv .venv
source .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

`ultralytics` pulls `torch`, which is a large download (GBs on Linux with CUDA wheels).

## 3. Git hooks (everyone, once per clone)

```bash
uv tool install pre-commit     # or: pip install pre-commit
pre-commit install             # installs pre-commit + commit-msg hooks
pre-commit run --all-files     # optional: check everything now
```

## 4. Unity (unity team, and whoever runs integration)

1. Install Unity Hub and the exact Unity version above (Hub shows a warning if a project uses a
   different one).
2. Unity Hub -> **Add project from disk** -> select the `unity/` folder (not the repo root).
3. **First time only (Eliab):** create the project with Unity Hub somewhere else, then copy its
   `Assets/`, `Packages/` and `ProjectSettings/` into `unity/`. Do not copy `Library/`.
4. Check *Project Settings -> Editor*: **Asset Serialization = Force Text**, **Version Control =
   Visible Meta Files** (Unity 6 defaults).

### Smart merge for scenes and prefabs (unity team, once per machine)

Add to your global git config (`git config --global --edit`), with your Unity version in the path:

```ini
[merge]
    tool = unityyamlmerge
[mergetool "unityyamlmerge"]
    trustExitCode = false
    cmd = '<UnityYAMLMerge path>' merge -p "$BASE" "$REMOTE" "$LOCAL" "$MERGED"
```

| OS | `UnityYAMLMerge` path |
|---|---|
| Windows | `C:\Program Files\Unity\Hub\Editor\<version>\Editor\Data\Tools\UnityYAMLMerge.exe` |
| macOS | `/Applications/Unity/Hub/Editor/<version>/Unity.app/Contents/Tools/UnityYAMLMerge` |
| Linux | `~/Unity/Hub/Editor/<version>/Editor/Data/Tools/UnityYAMLMerge` |

On a scene/prefab conflict run `git mergetool`.

## 5. Run the full simulation (integration)

> Status: `POST /mission` creates the AgentPy model (zones) and `POST /step` runs one model step
> per tick: drones patrol their zone (lawnmower at `PATROL_ALTITUDE`, clamped to the mission
> area's y range) and report coverage, `timeout` and `not_found`. Each drone's frame goes through
> its `VisionNode` (YOLO, loaded on the first frame) and the reply carries `detections`; the
> consensus (`docs/protocol.md` P3) turns a confirmed target into `found`. Each tick is logged to `runs/<mission_id>.jsonl`.
> Unity sends each drone's pose and a 640x480 JPEG frame every tick through the shared bridge,
> in the forest scene and in `Integration.unity`.

1. Terminal: activate `.venv`, run `uvicorn server:app --reload` (listens on `127.0.0.1:8000`;
   try the API without Unity at `http://127.0.0.1:8000/docs`).
2. Unity: open `unity/`, open `Assets/_Project/Experiments/BosqueNocturno_Colisiones.unity`
   (forest search, build entry point) or `Assets/_Project/Scenes/Integration.unity` (flat test
   scene, see its [acceptance checklist](../unity/Assets/_Project/Scenes/Integration-README.md)),
   press Play. On macOS keep the Unity window in front: a background editor pauses Play Mode
   and no ticks reach the server.
3. After the run: `python evaluate.py runs/m-001.jsonl` scores it against Unity's ground truth
   (`runs/m-001_truth.json`): final status, coverage, collisions, whether the confirmed person is
   the target and how far off, and how often vision matched each person. `--json` for raw numbers.
   Mission ids restart at `m-001` with every server start, so each start overwrites the last run.

**Demo mode** (scripted stub instead of the model, to test the Unity side with detections and events
before vision and consensus exist): each drone flies to its zone center and hovers.
`STUB_DEMO=1 uvicorn server:app --reload`. Every 20 ticks one drone, in turn, reports a
detection at its zone center (tick 5 of the cycle, `confirm_request`), the others vote (tick 6)
and the target is confirmed (tick 7, `status: found`). `coverage` grows with `sim_time`, and at
`time_limit` every drone gets `return_home`. On Windows PowerShell: `$env:STUB_DEMO=1` first.

Server tests: `python -m pytest tests` (uses FastAPI's `TestClient`, no Unity needed).
