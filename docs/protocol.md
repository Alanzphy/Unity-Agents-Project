# Interaction protocols

> Status: **Current** (deliverable: "Diagrama de protocolos de interacción"): P1-P5 are
> implemented on `main` as of 2026-12-09 (consensus #34 in PR #58, separation and reassignment
> #45 in PR #61).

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
    M->>M: inform(position) to peers, verify / vote (P3), avoid neighbors (P4)
    M->>CC: inform(status, coverage, done, uncovered box)
    CC->>CC: reassign leftover areas, mission status (searching / confirming / found / not_found / timeout)
    S-->>U: commands, detections, events, mission status
    S->>S: append the tick to runs/mission_id.jsonl
    U->>U: apply commands, render
```

## P3. Detection confirmation (swarm consensus)

Contract-Net style: the detecting MAV calls for proposals, the best candidate verifies, and the
finding is confirmed by vote. Thresholds apply to `match_score` (how well the person matches the
description, already weighted by the person confidence). Every step is also emitted as an
`events[]` entry so Unity can draw it (`docs/api.md`). One confirmation is open at a time;
detections within `vote_radius` of an open one or of a known false positive are ignored.

A MAV is free when it has no confirmation or verification of its own, is not in its first
vertical climb and the mission is not over; a busy MAV refuses. The detector waits for every
peer's answer and accepts the lowest `eta` (time to the viewpoint at patrol speed). If nobody is
free the confirmation closes as `no_verifier` (not a false positive) and a later detection
retries it. The verifier votes yes as soon as its own detection with `match_score >= T_low` falls
within `vote_radius` of the position, on the way or at the viewpoint.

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
    A->>CC: inform(confirmation_open, position)
    A->>B: cfp(verify, position)
    A->>C: cfp(verify, position)
    B-->>A: propose(eta = 4 s)
    C-->>A: refuse(busy)
    A->>B: accept-proposal(verify, position)
    B->>B: fly to viewpoint, then slowly (1.5 m/s) toward the position, VisionNode B inspects
    B-->>A: inform(vote yes|no, confidence): yes if B sees match_score >= T_low within vote_radius, no after 10 s at the viewpoint
    alt yes votes >= quorum (2 incl. A)
        A->>CC: inform(confirmation_closed, confirmed, votes)
        A->>C: inform(confirmation_closed, confirmed)
        CC->>CC: register Finding, status found
        CC->>A: inform(mission_end, found)
        CC->>B: inform(mission_end, found)
        CC->>C: inform(mission_end, found)
    else vote no, or no vote by eta + 10 s + 1 s
        A->>A: mark position as false positive
        A->>CC: inform(confirmation_closed, false_positive, votes)
        Note over A,B: both resume patrol, the position is never asked again
    end
```

## P4. Collision avoidance (local, between neighbors)

Obstacles: the forest scene sweeps each drone's flight volume ahead against solid colliders
(trunks, ground) and holds the drone if blocked; the MAV skips a waypoint after being held 2 s
and retries it once at the end of its path. Drone-to-drone separation below is the agent-side
rule (`MAV.avoid_neighbors`): every tick each MAV sends `inform(position, moving)` to its peers,
and a position older than one tick is ignored.

Close neighbors (horizontal distance < `separation_range`, 8 m) are sorted hovering first, then
by id; the MAV takes the altitude layer of its place in that order (layer 0 keeps its altitude,
each next one `separation_altitude_step` higher, or lower when the mission area's top leaves no
room). Until every close neighbor is at least `safe_radius` above or below, the MAV only climbs
or descends; closer than `safe_radius` it also moves `safe_radius` away horizontally.

```mermaid
sequenceDiagram
    participant A as MAV A
    participant B as MAV B
    Note over A,B: every tick, positions come from Unity
    A->>B: inform(position, moving)
    B->>A: inform(position, moving)
    A->>A: B within 8 m horizontally?
    alt close
        A->>A: altitude layer by order (hovering first, then id), 3.5 m per layer
        A->>A: only change altitude until layered; push 3 m away if closer than 3 m
        B->>B: same rule (symmetric, no negotiation)
    end
    Note over A,B: Unity reports any real collision in /step for metrics
```

## P5. Mission end

| Trigger | Who detects | Message | State |
|---|---|---|---|
| Target confirmed | CentralControl (from P3) | `inform(mission_end, found)` to all MAVs | implemented |
| All zones covered, or every MAV finished its path or was lost and no leftover area can go to another MAV | CentralControl (from MAV status) | `inform(mission_end, not_found)` | implemented |
| Time limit | CentralControl | `inform(mission_end, timeout)` | implemented |

After `mission_end` every MAV hovers.

### Zone reassignment

A MAV that finishes its path with cells left (held waypoints) reports the box around its
uncovered cells; CentralControl gives that leftover, as a new zone `zone-N-left-K`, to the
nearest free MAV (finished, not lost, not the zone's own). A MAV that sends no status for
`lost_seconds` (5 s) is lost: its zone (or the leftover it was covering) goes to a free MAV the
same way. A leftover is not handed on again when its helper also leaves cells.

## Parameters (initial values, to tune)

`agents/params.py` holds the values in use.

| Name | Value | Meaning | State |
|---|---|---|---|
| `T_low` | 0.5 | Minimum `match_score` to start a confirmation or vote yes | implemented |
| `T_high` | 0.9 | High score: report a candidate early | defined, not used |
| `quorum` | 2 | Yes votes needed (detector included) | implemented |
| `verify_timeout` | 10 s | Verifier inspects this long at the viewpoint before voting no; the detector waits `eta` + 10 s + 1 s | implemented |
| `vote_radius` | 5 m | A detection within this horizontal distance is the same person (measured position error 0.1-3.4 m) | implemented |
| `verify_speed` | 1.5 m/s | Verifier speed from the viewpoint toward the person | implemented |
| `safe_radius` | 3 m | Minimum separation between MAVs | implemented |
| `separation_range` | 8 m | Horizontal distance at which a MAV starts separating | implemented |
| `separation_altitude_step` | 3.5 m | Altitude between separation layers | implemented |
| `lost_seconds` | 5 s | Without status this long, a MAV's area goes to another | implemented |
| `patrol_altitude` | 145 m, clamped to the mission area's y range (37 in the forest) | Lawnmower altitude | implemented |
| `sweep_spacing` | 10 m | Distance between lawnmower lanes | implemented |
| `stuck_seconds` | 2 s | Held this long: skip the waypoint, retry it once at the end | implemented |
