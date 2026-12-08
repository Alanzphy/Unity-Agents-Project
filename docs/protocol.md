# Interaction protocols

> Status: **Current** (deliverable: "Diagrama de protocolos de interacción"): P1, P2 and P5
> (coverage and time limit) are implemented on `main` as of 2026-12-08. P3 is **pending #34** and
> P4 is **pending #45**; their diagrams are the agreed design.

An interaction protocol diagram shows **who sends which message to whom, in which order, and
which alternatives exist** (accept/refuse, timeouts). Messages use FIPA-ACL performatives
(`request`, `inform`, `cfp`, `propose`, `accept-proposal`, `reject-proposal`, `refuse`), the usual
vocabulary for multi-agent protocols. Diagrams are Mermaid sequence diagrams (render on GitHub).

## P1. Mission start and zone assignment

```mermaid
sequenceDiagram
    actor Op as Intel operator
    participant U as Unity
    participant CC as CentralControl
    participant M as MAV i (x N)
    Op->>U: description + area + N drones
    U->>CC: request(start_mission) [POST /mission]
    CC->>CC: partition area into N zones (priority half first if the description names a direction)
    CC->>CC: assign zones minimizing drone-to-zone distance
    loop each MAV
        CC->>M: inform(assign_zone, zone_i)
    end
    CC-->>U: inform(mission_id, zones) [200 response]
    Note over M: on its first step: climb straight up to patrol altitude, then lawnmower lanes
```

## P2. Simulation tick (every 0.5 s, ADR 0003)

```mermaid
sequenceDiagram
    participant U as Unity
    participant S as server.py
    participant V as VisionNode i
    participant M as MAV i
    participant CC as CentralControl
    U->>S: POST /step (pose, velocity, collided, camera pose + JPEG per drone)
    S->>M: apply_unity_state (pose, velocity, collided)
    loop each drone with a frame
        S->>V: infer(frame, camera pose, tick)
        V-->>M: inform(detections) [apply_detections]
    end
    S->>S: model.step()
    M->>M: patrol (next waypoint, skip if held 2 s, retry once at the end)
    Note over M: verify / vote [pending #34], avoid neighbors [pending #45]
    M->>CC: inform(status, coverage, done)
    CC->>CC: mission status (searching / not_found / timeout)
    S-->>U: commands, detections, events, mission status
    S->>S: append the tick to runs/mission_id.jsonl
    U->>U: apply commands, render
```

## P3. Detection confirmation (swarm consensus) [pending #34]

Contract-Net style: the detecting MAV calls for proposals, the best candidate verifies, and the
finding is confirmed by vote. Thresholds apply to `match_score` (how well the person matches the
description, already weighted by the person confidence). Every step is also emitted as an
`events[]` entry so Unity can draw it (`docs/api.md`). One confirmation is open at a time;
detections within `vote_radius` of an open one or of a known false positive are ignored.

The verifier's camera faces its flight direction, tilted 50 deg down (40 deg vertical field of
view), so it cannot see a person right below it: it flies to a viewpoint about
`0.85 * (altitude - person's ground y)` meters before the person and then slowly toward it.

```mermaid
sequenceDiagram
    participant A as MAV A (detector)
    participant B as MAV B
    participant C as MAV C
    participant CC as CentralControl
    A->>A: detection with match_score >= T_low (0.5)
    alt match_score >= T_high (0.9)
        A->>CC: inform(candidate, high confidence)
        Note over A,CC: still needs one peer vote
    end
    A->>B: cfp(verify, position)
    A->>C: cfp(verify, position)
    B-->>A: propose(eta = 4 s)
    C-->>A: refuse(busy verifying)
    A->>B: accept-proposal(verify)
    B->>B: fly to viewpoint, then slowly toward the position, VisionNode B inspects
    B-->>A: inform(vote yes|no, confidence): yes if B sees match_score >= T_low within vote_radius
    alt yes votes >= quorum (2 incl. A)
        A->>CC: inform(target_confirmed, position, votes)
        CC->>A: inform(mission_end)
        CC->>B: inform(mission_end)
        CC->>C: inform(mission_end)
    else rejected or timeout (10 s)
        A->>A: mark position as false positive
        Note over A,B: both resume patrol
    end
```

## P4. Collision avoidance (local, between neighbors) [pending #45]

Implemented today in Unity only: the forest scene sweeps each drone's flight volume ahead
against solid colliders (trunks, ground) and holds the drone if blocked; the MAV skips a
waypoint after being held 2 s and retries it once at the end of its path. Drone-to-drone
separation below is the agent-side rule (#45).

```mermaid
sequenceDiagram
    participant A as MAV A
    participant B as MAV B
    Note over A,B: every tick, positions come from Unity
    A->>A: distance to B < safe radius (3 m)?
    alt too close
        A->>A: apply separation vector + altitude offset by id
        B->>B: same rule (symmetric, no negotiation)
    end
    Note over A,B: Unity reports any real collision in /step for metrics
```

## P5. Mission end

| Trigger | Who detects | Message | State |
|---|---|---|---|
| Target confirmed | CentralControl (from P3) | `inform(mission_end, found)` to all MAVs | pending #34 |
| All zones covered, or every MAV finished its path (blocked cells left) | CentralControl (from MAV status) | `inform(mission_end, not_found)` | implemented |
| Time limit | CentralControl | `inform(mission_end, timeout)` | implemented |

After `mission_end` every MAV hovers.

## Parameters (initial values, to tune)

`agents/params.py` holds the values in use.

| Name | Value | Meaning | State |
|---|---|---|---|
| `T_low` | 0.5 | Minimum `match_score` to start a confirmation or vote yes | used by #34 |
| `T_high` | 0.9 | High score: report a candidate early | used by #34 |
| `quorum` | 2 | Yes votes needed (detector included) | used by #34 |
| `verify_timeout` | 10 s | Max wait for a vote | used by #34 |
| `vote_radius` | 5 m | A detection within this horizontal distance is the same person (measured position error 0.1-3.4 m) | proposed in #34 |
| `safe_radius` | 3 m | Separation distance between MAVs | used by #45 |
| `patrol_altitude` | 145 m, clamped to the mission area's y range (37 in the forest) | Lawnmower altitude | implemented |
| `sweep_spacing` | 10 m | Distance between lawnmower lanes | implemented |
| `stuck_seconds` | 2 s | Held this long: skip the waypoint, retry it once at the end | implemented |
