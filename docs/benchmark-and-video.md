# Benchmark and backup video (Eliab, Intel PC)

Two jobs for the final presentation, both on the Intel PC (i7-10750H, UHD 630, Windows 11). Setup of
Python and Unity is in [setup.md](setup.md). Send both results to Alan.

| Job | For | Can start when |
|---|---|---|
| A. Benchmark | Slides 8 and 11 (numbers) | #46 (OpenVINO export) is on `main` |
| B. Backup video | Slide 9 (shown if the live demo fails) | Now (#34 is on `main`) |

## A. Benchmark (about 15 min)

It runs the person detector four ways on the same 60 forest frames and measures speed and accuracy:
PyTorch on the CPU, and the OpenVINO FP16 and INT8 models on the CPU and on the integrated GPU.

1. Update and install:

   ```bash
   git pull
   git lfs pull
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. Make the test set: in Unity open `Assets/_Project/Experiments/BosqueNocturno_Colisiones.unity`
   (do not press Play) and run the menu **MAV Swarm > Capture forest test set**. It takes about
   1 min and writes `runs/forest_testset/`. It is the same set on every machine.
3. Close Unity, plug the laptop into power, close other apps (they change the timings).
4. Put the two OpenVINO model folders from #46 in the repo root (`yolo11n_openvino_model` and
   `yolo11n_int8_openvino_model`), or pass their paths with `--fp16` and `--int8`.
5. Run, from the repo root:

   ```bash
   .venv\Scripts\python -m vision.forest_benchmark
   ```

6. Check the printed table has 5 rows (PyTorch CPU, FP16 CPU, FP16 GPU, INT8 CPU, INT8 GPU) and no
   `Skipped:` line. A skipped GPU row means OpenVINO does not see the GPU: update the Intel graphics
   driver and run again.
7. Zip the folder it prints at the end (`runs/benchmark/<pc>-<date>/`: `results.md`,
   `results.json`, `latency.png`) and send it to Alan.

## B. Backup video (30-45 s)

The same run as the live demo, recorded once in case the live one fails.

1. `git pull`, then start the server and leave it running:

   ```bash
   .venv\Scripts\uvicorn server:app
   ```

2. Unity: open `BosqueNocturno_Colisiones`, Game view on **Display 1**, resolution **1920x1080**,
   **Maximize On Play** on.
3. Start recording the screen (Windows Game Bar: Win+Alt+R, or OBS), then press **Play**.
4. Do not touch anything while it runs. What should appear, in order:

   | Seconds | On screen |
   |---|---|
   | 0-3 | The forest and the four people (the first tick loads YOLO) |
   | 3-8 | The three drones climb and split the zones; bottom-right panel with an orange box on the target |
   | about 8 | A drone asks to verify (`confirm_request`), the others propose |
   | 8-17 | The verifier flies over the person and votes; HUD status `found` |
   | after | The drones hover; wait 3 s before you switch to the terminal |

5. When the HUD says `found`, switch to a terminal and run (stay recording):

   ```bash
   .venv\Scripts\python evaluate.py runs\m-001.jsonl
   ```

6. Stop recording. Cut it to 30-45 s (Clipchamp or any editor), export MP4 1080p, send it to Alan.

If the run ends `not_found` or something looks wrong, restart the server (so the mission is
`m-001` again), stop Play and record again.
