# Demo day: live demo (slide 9)

For whoever runs the live demo on their own laptop (Alan). How to install and run everything is in
[demo.md](demo.md); this page is only what to do on the day, in order. The speaker notes in Canva
(slide 9) have what to say.

## What the audience sees

One mission of about 20 s in Unity, then one command in a terminal:

1. Three drones climb above the forest and split it into zones.
2. They patrol. The HUD shows every detection: a yellow marker on the ground view and, in the
   bottom-right panel, the frame one drone sent with its boxes (orange box = matches "orange
   jacket").
3. A drone that sees the target asks another to check, they vote and the mission ends `found`.
4. `evaluate.py` compares the run with where Unity really put each person and prints the score.

`evaluate.py` is the proof. The HUD shows what the swarm *believes*; `evaluate.py` checks it against
the ground truth Unity saved at the start (`runs/m-001_truth.json`), which the drones never see:
right person or not, how far off the position was, coverage and collisions.

## 30 minutes before

1. `git pull` on `main`, then in Unity let it import.
2. Laptop on power; close other apps; turn on Do Not Disturb.
3. Terminal 1, from the repo root (restart it right before you present, so the mission is `m-001`):

   ```bash
   .venv/bin/uvicorn server:app
   ```

4. Terminal 2, from the repo root, with this already typed (do not press Enter yet):

   ```bash
   .venv/bin/python evaluate.py runs/m-001.jsonl
   ```

5. Unity: open `Assets/_Project/Experiments/BosqueNocturno_Colisiones.unity`, Game view on
   **Display 1**, **Maximize On Play** on. Do one full test run, stop it, restart the server
   (step 3).
6. Have the backup video (from Eliab) downloaded and open in a player, paused at 0:00.

## During slide 9

| Step | You do | On screen |
|---|---|---|
| 1 | Switch from Canva to Unity, press **Play** | The forest and the four people |
| 2 | Wait (first tick loads YOLO, about 2.5 s) | Drones climb, HUD shows `searching` and coverage |
| 3 | Point at the bottom-right panel | Orange box on the target, white boxes on the others |
| 4 | Wait for the confirmation (about 15-20 s): a drone asks, another flies over and votes | HUD events `confirm_request`, `vote`, then status `found` |
| 5 | Switch to terminal 2, press Enter | The `evaluate.py` summary |
| 6 | Read 3 lines out loud | `status ... found (SUCCESS)`, `confirmed person-1 at ... s, ... m off, 2 votes`, `collisions 0` |
| 7 | Switch back to Canva, next slide | |

Keep Unity in front while it runs: on macOS a background editor pauses Play mode.

## If something fails

Do not debug in front of the audience: switch to the video and narrate the same steps.

| What you see | Cause | Do |
|---|---|---|
| HUD says `waiting for server` | Server not running | Video |
| Drones never move | Unity paused in background, or server error in terminal 1 | Click Unity once; if not moving in 5 s, video |
| `evaluate.py` says file not found | Server restarted during the run (mission is `m-002`) | `ls runs` and use the newest `m-*.jsonl` |
| Unity freezes | | Video |

## If someone asks to fly a drone

Not part of the slides. During a run press **T** to take the selected drone, **N** for the next one;
the box in the top-right corner shows the keys and **H** shows all of them
([demo.md, "Fly a drone yourself"](demo.md#fly-a-drone-yourself)).
