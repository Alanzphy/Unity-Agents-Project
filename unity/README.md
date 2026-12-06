# Night forest Unity project

Add `unity/` to Unity Hub and use the editor recorded in
`ProjectSettings/ProjectVersion.txt`. See the [team setup](../docs/setup.md).

Open `Assets/_Project/Scenes/BosqueNocturno.unity` and press **Play**. The overview
is on **Game → Display 1**. The first three drones are on Displays 2 through 4.
With the default three drones, **Display 5** is the fixed confirmation camera.
It frames the target area and the approaching drone so the beacon color is visible.
With a different drone count, the confirmation camera uses the next display, up
to Display 8. When there are more than six drones, use Tab to cycle the shared
drone display. In a desktop player with only one or two monitors, V toggles the
confirmation camera on the primary monitor and 0 returns to the overview.
The default source is the local demo. Set the drone count on the swarm manager
on the Enjambre de drones GameObject. The beacon turns green on confirmation.

The optional WebSocket source is an Activity 6 prototype.

## HTTP bridge integration

Open `Assets/_Project/Scenes/Integration.unity` for the reusable HTTP bridge with
three simple drones. See [acceptance steps](Assets/_Project/Scenes/Integration-README.md)
for the real model, demo mode, protocol fixture and camera checks. This scene is
separate from the forest and does not change the build entry point.

## AgentPy collision trial

Open the [collision trial scene](Assets/_Project/Experiments/BosqueNocturno_Colisiones.unity)
and press **Play**. The drones start stationary and move when the AgentPy server
sends a `goto` command. Unity renders the flight and holds a drone in place if
it predicts a collision. AgentPy chooses the next waypoint and sends it in a
new `goto` command.

Unity registers the mission with HTTP `POST /mission` and exchanges drone
state and movement commands through `POST /step`. See the [API contract](../docs/api.md).

The predicted collision is already available in Unity. Sending the warning
in `/step` still requires agreeing on a field and updating the Unity client
and the Python server together. The existing `collided` field reports actual
contact. Braking and resuming flight on a new command were verified in
Play Mode with a mock HTTP server. See the [integration notes](Assets/_Project/Experiments/README.txt).

## Project files

`Assets/_Project` contains the scene, scripts, prefabs, terrain and settings.
`Assets/ThirdParty` contains imported dependencies. The art credits include
Essential Nature Pack by Polyeler, the Andrew Sink full-color selfie scan
and the Vilgax Drone FBX model. See the included Polyeler README for its terms.

The binary TerrainData file has a path-specific LFS rule in `unity/.gitattributes`.
Other model and texture LFS rules come from the team repository's root file.
