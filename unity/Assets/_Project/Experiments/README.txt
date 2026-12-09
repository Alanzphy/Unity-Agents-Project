Night forest AgentPy scene

Open BosqueNocturno_Colisiones.unity. Set the server address and mission
description on Search Area Origin and the drone count on the swarm manager
before pressing Play. From the repository root, start `uvicorn server:app`
with the Python 3.12 environment active. The default address is
http://127.0.0.1:8000. This is the forest build entry point. The local demo
is available in Assets/_Project/Scenes/BosqueNocturno.unity.

The mission's XZ bounds start at Search Area Origin, which is at (0, 0, 0)
in this scene. The area spans 41.32 by 41.62 m. The floor and patrol ceiling
are offsets from that origin (-5 m and +37 m). The server uses the ceiling
to clamp its world patrol altitude in this scene. Display 1 is the overview,
Displays 2–4 are the drone cameras, and Display 5 is the fixed view of Andrew
with the default three drones.

Search scenario

The mission description is "Person with an orange jacket in the north
quadrant" (north = +z): the control center puts two of the three drones on
the north half, so it is covered sooner. Four people stand
under the forest spotlights, where drones can see them through the canopy:
person-1 (target, orange jacket) on Sendero noroeste, person-2 (blue jacket)
on Paso este, person-3 (white jacket) under Foco del claro and person-4 (olive
jacket, the original scan) on Sendero sur. Each one has a SearchPerson
component (id, target flag, appearance). The jacket colors are recolored
copies of the scan texture in Materials/People. GroundTruthRecorder on Search
Area Origin writes runs/<mission_id>_truth.json at the repository root when
the server accepts the mission; it is never sent to Python. Drone cameras use
a 40 degree vertical field of view tilted 50 degrees down: from the 37 m
ceiling a person is about 12-25 px tall, which YOLO11n still detects at
640x480, while the previous 67 degree view rarely did.

MAV Swarm > Capture forest test set (Editor/ForestTestSetCapture.cs) renders
seeded drone-camera poses of this scene with the drone prefab's camera and
writes runs/forest_testset at the repository root: test/ and calib/ frames
with YOLO labels for vision/forest_benchmark.py. A person is labeled with the
pixels that change when Unity hides it, so canopy-hidden people are skipped.

ForestTeleop (added by AgentPyFlightClient) lets a person fly one drone with
the keyboard or a gamepad; see "Fly a drone yourself" in docs/demo.md. A
piloted drone ignores server commands (TreeFlightTrial keeps the last one and
resumes it on release) and keeps the collision brake.

Tree Trunk Colliders contains solid capsules based on the pack's trunk
footprints, covering the search area plus a four-meter margin. Unity sweeps the
drone's flight volume ahead along the current command against solid colliders,
including the ground and any rocks or walls with colliders. If blocked, the
drone holds position until a clear movement command arrives. Branches without
colliders and drone-to-drone separation are outside this trial.

The forest adapter uses the team's BridgeClient for POST /mission and POST /step
and BridgeDrone for 640x480 JPEG frames and telemetry. TreeFlightTrial remains
the movement controller and applies goto, hover and return_home. Each drone
saves its own starting pose when the mission begins. On return_home it flies
toward that position with the same collision checks. The terminal reply is
applied before the bridge stops sending ticks, so the return keeps running.
The server is responsible for sending return_home on not_found; the current
real model sends hover. The drones start stationary while waiting for orders.

AgentPy handoff

TreeFlightTrial.TryGetCollisionRisk(droneId, out hit) exposes the active
forecast. The hit gives the point and surface normal in world space and the
sweep distance in meters. The proposal is to add an optional `collision_risk`
object to each drone in POST /step with `point`, `normal` and `distance_m`,
and omit it when there is no active risk. AgentPy can respond with an existing
goto command for a clear waypoint, then resume the interrupted leg. Unity's
collided field describes overlap with a solid collider and stays false when
the drone stops in time. The risk object is a proposal for docs/api.md and
both implementations once the team agrees on the contract.
