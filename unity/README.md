# Night forest Unity project

Add `unity/` to Unity Hub and use the editor recorded in
`ProjectSettings/ProjectVersion.txt`. See the [team setup](../docs/setup.md).

Open `Assets/_Project/Scenes/BosqueNocturno.unity` and press **Play**. The overview
is on **Game → Display 1**. The first three drones are on Displays 2 through 4.
The default source is the local demo. Set the drone count on the swarm manager
on the Enjambre de drones GameObject. The beacon turns green on confirmation.

The optional WebSocket source is an Activity 6 prototype. The team integration
uses HTTP `POST /mission` and `POST /step` as defined in the [API contract](../docs/api.md). This delivery
provides the Unity scene and visuals. The HTTP client remains integration work.

`Assets/_Project` contains the scene, scripts, prefabs, terrain and settings.
`Assets/ThirdParty` contains imported dependencies. The art credits include
Essential Nature Pack by Polyeler, the Andrew Sink full-color selfie scan
and the Vilgax Drone FBX model. See the included Polyeler README for its terms.

The binary TerrainData file has a path-specific LFS rule in `unity/.gitattributes`.
Other model and texture LFS rules come from the team repository's root file.
