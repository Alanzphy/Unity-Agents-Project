# Bridge integration scene (Fabián)

Use Unity **6000.3.29f1**, the version in `ProjectVersion.txt`. Open
`Assets/_Project/Scenes/Integration.unity`. The thin scene creates a ground plane,
an overview camera, three physics drones with downward cameras, the HTTP client
and reply visualization on Play. It requires no terrain, textures or model downloads.
The rig uses an intentionally flat world area `[-30, 0, -30]` to `[30, 30, 30]`.
These are not the bounds for the forest; that adapter belongs to #35.

## Real model

1. From the repo root, activate the Python 3.12 environment and run
   `uvicorn server:app --reload`.
2. Press Play in this scene. Exactly one `/mission` should be followed by `/step`
   ticks starting at 0, by default every 0.5 simulation seconds.
3. Three drones climb to y=30 (the area's ceiling, below the model's default patrol
   altitude), patrol their zones and eventually report `not_found` and return home.
4. Confirm there are no Console exceptions and the HUD shows coverage/collisions.

## Scripted demo and all event types

1. Stop Play. Run `STUB_DEMO=1 uvicorn server:app --reload` instead (PowerShell:
   `$env:STUB_DEMO=1` before starting uvicorn).
2. Press Play. Drones fly to their zone centers at their initial altitude and hover.
   The server cycles through detection/confirmation/votes every 20 ticks. At the
   configured time limit, `return_home` is applied before HTTP stops.
3. While playing, select **HTTP bridge** under the rig. Use the `BridgeVisualization`
   component context menu **Preview protocol fixture (Play Mode, visuals only)**.
   All seven event names appear with distinct colors, detection/target markers and
   peer links. This uses `Tests/Bridge/Fixtures/ProtocolEvents.json` and never applies
   its commands or sends it to Python.

## Camera acceptance

Run the EditMode tests in Unity Test Runner (`MavSwarm.Bridge.Tests`). The capture
check decodes a frame, verifies JPEG, dimensions, camera state restoration and a
known red view. The HTTP test enters Play Mode with a local mock server and checks
500 recovery, stale reply rejection, command persistence and terminal hover. The
visualization test checks that events do not execute commands and history is bounded. For Python-side acceptance, pause in `BridgeDrone.CaptureState`,
copy `image_jpeg_b64` from a captured request into a local JSON file, then use:

```python
import base64, json, cv2, numpy as np
request = json.load(open("step.json", encoding="utf-8"))
for drone in request["drones"]:
    jpeg = base64.b64decode(drone["camera"]["image_jpeg_b64"])
    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert frame is not None and frame.shape == (480, 640, 3)
    cv2.imshow(drone["id"], frame)
cv2.waitKey(0)
```

Compare the decoded image with that drone camera's view. Profile capture + encoding
for 3 cameras at 2 Hz. The exact editor, native renderer, HTTP timing and frame
content must be validated together; a C# compile or Python CI cannot establish this.

## Safety and ownership

Only Fabián's new integration scene is owned by this work. The forest scene,
collision experiment, existing controllers, build entry point, packages, Python and
message contract are unchanged. Eliab confirms ownership/adaptation of the forest
in #35. Do not run two scenes against the single-mission server simultaneously.
