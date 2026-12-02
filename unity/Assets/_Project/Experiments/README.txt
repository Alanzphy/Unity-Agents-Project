Night forest collision trial

Open BosqueNocturno_Colisiones.unity. Set the server address and mission
description on Search Area Origin and the drone count on the swarm manager
before pressing Play. The default server is http://127.0.0.1:8000. The
minimum search-area corner is at world (0, 0, 0). The overview and drone
displays work as in the local presentation.

Tree Trunk Colliders contains solid capsules based on the pack's trunk
footprints, covering the search area plus a four-meter margin. Unity sweeps the
drone's flight volume ahead along the current command against solid colliders,
including the ground and any rocks or walls with colliders. If blocked, the
drone holds position until a clear movement command arrives. Branches without
colliders and drone-to-drone separation are outside this trial.

AgentPyFlightClient uses POST /mission and POST /step from docs/api.md. It
sends world-space pose, velocity, contact status and 640x480 JPEG frames, and
executes goto, hover and return_home. Battery stays at 1.0 for this scene.
The drones hold position while waiting for the first server command.

AgentPy handoff

TreeFlightTrial.TryGetCollisionRisk(droneId, out hit) exposes the active
forecast. The hit gives the point and surface normal in world space and the
sweep distance in meters. The proposal is to add an optional `collision_risk`
object to each drone in POST /step with `point`, `normal` and `distance_m`,
and omit it when there is no active risk. AgentPy can respond with an existing
goto command for a clear waypoint, then resume the interrupted leg. Unity's
collided field describes overlap with a solid collider and stays false when
the drone stops in time. The risk object is a proposal for docs/api.md and
both implementations when the Python server is ready.

The original scene remains the build entry point.
