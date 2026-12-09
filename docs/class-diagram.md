# Class diagram

> Status: **Current** (deliverable): matches `main` as of 2026-12-09. Each MAV has **its own VisionNode**
> (1:1) and all nodes **share one detector** (one loaded model, ADR 0004).

## Python side (agents/ + vision/ + server.py)

```mermaid
classDiagram
    direction LR

    class SwarmModel {
        +CentralControl control
        +AgentList~MAV~ mavs
        +int tick
        +float sim_time
        +list~dict~ events
        +start_mission(m: MissionDescription) list~Zone~
        +apply_unity_state(state: dict)
        +apply_detections(by_drone: dict)
        +emit(event: dict)
        +step()
        +collect_reply() dict
    }

    class CentralControl {
        +MissionDescription mission
        +list~Zone~ zones
        +list~Finding~ findings
        +MissionStatus status
        +set~str~ finished
        +set~str~ lost
        +dict~str,Zone~ tasks
        +float coverage
        +start_mission(m: MissionDescription) list~Zone~
        +partition_area(n: int) list~Bounds~
        +step(sim_time: float)
        -_confirmation_closed(content: dict)
        -_find_lost(sim_time: float)
        -_reassign()
    }

    class MAV {
        +str drone_id
        +Vec3 position
        +Vec3 velocity
        +float battery
        +bool collided
        +MAVState state
        +Zone zone
        +list~Vec3~ waypoints
        +list~Detection~ detections
        +list~Message~ inbox
        +list~Message~ outbox
        +list~str~ peers
        +dict~str,Vec3~ neighbors
        +list~Vec3~ false_positives
        +update_from_unity(pos, vel, battery, collided)
        +receive_detections(d: list~Detection~)
        +assign_zone(z: Zone)
        +handle_message(msg: Message)
        +step()
        +next_command() Command
        +avoid_neighbors(target: Vec3) Vec3
        +uncovered_bounds() Bounds
        -_check_confirmation()
        -_handle_verify(msg: Message)
        -_vote(yes: bool, confidence: float)
        -_handle_vote(msg: Message)
    }

    class VisionNode {
        +str drone_id
        +PersonDetector detector
        +str color
        +float conf_min
        +deque~Detection~ history
        +infer(frame, camera: CameraPose, tick: int) list~Detection~
        +match_score(frame, bbox, confidence) float
    }

    class CameraPose {
        +Vec3 position
        +tuple rotation
        +float fov_deg
        +int width
        +int height
        +from_api(camera: dict) CameraPose
        +ray(u, v) Vec3
    }

    class YoloDetector {
        <<shared, one instance>>
        +str device
        +int imgsz
        +detect(frame, mav_id, conf_min) list
        +detect_batch(frames_by_mav, conf_min) dict
    }

    class Message {
        +str performative
        +str sender
        +str receiver
        +dict content
    }

    class Zone {
        +str id
        +str drone_id
        +Bounds bounds
        +float coverage
    }

    class Detection {
        +str drone_id
        +int tick
        +tuple bbox
        +float confidence
        +float match_score
        +Vec3 world_position
    }

    class Vote {
        +str voter_id
        +bool yes
        +float confidence
        +int tick
    }

    class Finding {
        +Vec3 position
        +list~Vote~ votes
        +int tick
        +str status
    }

    SwarmModel "1" *-- "1" CentralControl : coordinates with
    SwarmModel "1" *-- "3..*" MAV : contains
    CentralControl "1" --> "3..*" MAV : assign_zone (zones and leftovers), mission_end
    CentralControl "1" *-- "3..*" Zone : partitions
    CentralControl "1" o-- "*" Finding : registers
    MAV "1" -- "1" VisionNode : its own perception
    VisionNode "3..*" --> "1" YoloDetector : share
    VisionNode ..> CameraPose : uses
    VisionNode ..> Detection : produces
    MAV "1" --> "1" Zone : patrols
    MAV ..> Message : sends / receives
    MAV "*" -- "*" MAV : consensus cfp, propose, vote; position
    MAV ..> Vote : casts
    Finding "1" o-- "2..*" Vote : confirmed by
```

How the MAV-VisionNode pair is wired: `server.py` keeps one `VisionNode` per drone id (created
on that drone's first frame, all with the same `YoloDetector`). Each `POST /step` it runs every
drone's frame through that drone's node and hands the result to the matching MAV with
`SwarmModel.apply_detections`, before `step()`. A MAV only ever sees its own node's detections.
The node lives outside `agents/` so the agent model stays testable without OpenCV or YOLO.

`YoloDetector` runs the OpenVINO IR, loaded and compiled once (ADR 0009), behind the same
`detect()` / `detect_batch()` interface; Ultralytics + PyTorch remains only for exports and the
benchmark comparison.

## Unity side (unity/)

```mermaid
classDiagram
    direction LR

    class BridgeClient {
        +string serverUrl
        +string description
        +Vector3 areaMin, areaMax
        +float tickInterval
        +string MissionId
        +Configure(fleet, min, max)
        +ConfigureConnection(url, description, interval, limit)
        +event ProtocolEventReceived
    }

    class BridgeDrone {
        +string Id
        +Vector3 Velocity
        +Configure(id, camera)
        +UseExternalFlightControl(c: IBridgeFlightControl)
    }

    class IBridgeFlightControl {
        <<interface>>
        +Vector3 Velocity
        +bool Collided
        +BeginMission()
        +Apply(type, target, speed) bool
    }

    class CameraJpegCapture {
        +Capture(camera) JPEG 640x480
    }

    class BridgeCommandState {
        +goto / hover / return_home state
    }

    class BridgeWire {
        <<DTOs of docs/api.md>>
    }

    class BridgeVisualization {
        +HUD, detection markers, protocol links
    }

    class AgentPyFlightClient {
        +forest adapter
    }

    class TreeFlightTrial {
        +ApplyCommand(id, type, target, speed)
        +collision sweep against trunks
    }

    class ManagerEnjambre
    class VisualDron {
        +Camera Camara
    }

    class SearchPerson {
        +string Id
        +bool IsTarget
        +string Appearance
    }

    class GroundTruthRecorder {
        +writes runs/id_truth.json
    }

    BridgeClient "1" --> "3..*" BridgeDrone : state + frame each tick
    BridgeClient ..> BridgeWire : JSON
    BridgeDrone "1" *-- "1" CameraJpegCapture : frame
    BridgeDrone "1" *-- "1" BridgeCommandState : default physics flight
    BridgeDrone "1" --> "0..1" IBridgeFlightControl : external flight
    BridgeVisualization --> BridgeClient : listens (Integration.unity)
    AgentPyFlightClient --> BridgeClient : configures (forest)
    AgentPyFlightClient ..|> IBridgeFlightControl : ForestFlight
    AgentPyFlightClient --> TreeFlightTrial : commands
    TreeFlightTrial --> ManagerEnjambre : drones
    ManagerEnjambre "1" *-- "3..*" VisualDron : spawns
    GroundTruthRecorder --> BridgeClient : MissionId
    GroundTruthRecorder ..> SearchPerson : reads all
```

Scenes: `Experiments/BosqueNocturno_Colisiones.unity` (forest search, build entry point) uses
`AgentPyFlightClient` + `TreeFlightTrial`; `Scenes/Integration.unity` (flat test scene) uses
`IntegrationSceneBootstrap` + `BridgeVisualization` with simple physics drones.

The two diagrams meet only through `docs/api.md` (`BridgeClient` <-> `server.py`).
