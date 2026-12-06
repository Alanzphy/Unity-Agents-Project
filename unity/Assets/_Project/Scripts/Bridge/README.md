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
2 Hz in the exact editor before changing quality or frequency. Movement and
visualization are added by issues #17 and #18. The integration scene is #19.
Battery defaults to the Inspector value (1.0), with no invented depletion model.
`collided` is latched from actual collision callbacks until the next mission.

Tests: Unity Test Runner, EditMode, `MavSwarm.Bridge.Tests`. Use the exact editor in
`ProjectSettings/ProjectVersion.txt`. Python tests/CI alone do not execute C# tests.
