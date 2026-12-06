# HTTP bridge

`BridgeClient` implements `docs/api.md`. Add it to an otherwise inactive GameObject,
assign a `BridgeDrone` with a perspective camera for every drone, set world-space
`areaMin`/`areaMax`, then enable it. `Configure` supports runtime scene bootstraps.
No component discovers or takes control of the existing forest scene automatically.

Unity sends tick 0 immediately after `/mission`, then samples simulation time every
`tickInterval` seconds (0.5 by default). HTTP is asynchronous, with at most one request
in flight. A slow response delays the next sample without a catch-up burst. Pausing
simulation time pauses new ticks. Zones and all reply collections are retained or
published to bridge components. Unknown JSON fields are ignored.

Transport/500 errors keep the last commands and retry on the next tick. HTTP 409/422
logs the full server response and stops; disable/re-enable the client to start a new
mission. Disabling aborts any outstanding request. The client applies the terminal
reply before stopping on `timeout`/`not_found`; it keeps ticking after `found` because
the scripted demo repeats its confirmation cycle. Motion continues after HTTP stops.
Run only one bridge scene against the single-mission server at a time.

Each tick captures one 640x480 RGB JPEG per drone (quality 75). The reusable camera
component supports the built-in pipeline and SRP standard render requests (URP). It
restores the camera target, aspect and active render texture even if capture fails.
Textures are reused between ticks and released on disable. Capture and JPEG encoding
run on the Unity thread, separately from asynchronous HTTP. Profile three drones at
2 Hz in the exact editor before changing quality or frequency. Visualization is added by issue #18. The integration scene is #19.
Battery defaults to the Inspector value (1.0), with no invented depletion model.
`collided` is latched from actual collision callbacks until the next mission.

Tests: Unity Test Runner, EditMode, `MavSwarm.Bridge.Tests`. Use the exact editor in
`ProjectSettings/ProjectVersion.txt`. Python tests/CI alone do not execute C# tests.

## Flight ownership

`BridgeDrone` owns a dynamic, gravity-free Rigidbody and freezes its rotation. Attach
it only to a drone whose other movement scripts have been disabled. This controller
is owned by Fabián for the bridge/integration scene. Eliab retains the existing forest
flight controller and scene, pending integration in #35. No existing controller or
scene is modified here. When adapting `VisualDron`, its `VueloExterno` flag must be
set so it does not move the same transform.

`goto` uses the server's world target and speed (m/s). `hover` stops immediately at
the current physics position. `return_home` uses the position saved at mission start
and Inspector `returnHomeSpeed` (4 m/s by default; the wire command has no speed).
Missing or invalid commands preserve the previous command. Motion uses FixedUpdate,
limits velocity to avoid overshooting a target, and leaves contact resolution to
Unity physics. This is command execution, without local path planning/avoidance.
Use a non-trigger collider on the drone to obtain actual `collided` telemetry.

## Reply visualization

Add `BridgeVisualization` to the same GameObject as `BridgeClient` and assign the
overview camera. It displays world-position detection markers (confidence/match),
mission status, coverage and collision count. A bounded four-second feed represents
all seven event types: `confirm_request` (yellow), `propose` (cyan), `refuse` (orange),
`vote` (magenta, yes/no/confidence), `target_confirmed` (green, vote count),
`false_positive` (red), `mission_end` (white). Protocol links join the detector and
peers. Optional event fields without a documented schema are not guessed. Events
without positions still appear in the feed. Visualization never issues a command.
The demo server exercises three types; use the integration fixture for all seven.
