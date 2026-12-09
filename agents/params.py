"""Tunable parameters of the swarm (initial values from docs/protocol.md)."""

T_LOW = 0.5
"""Minimum match_score to start a confirmation or to vote yes."""

T_HIGH = 0.9
"""High confidence: report a candidate to CentralControl early."""

QUORUM = 2
"""Yes votes needed to confirm a finding (detector included)."""

VERIFY_TIMEOUT = 10.0
"""Seconds the verifier inspects from its viewpoint before it votes no. The detector waits the
verifier's eta plus this (plus one second of margin) before marking a false positive."""

SAFE_RADIUS = 3.0
"""Minimum separation between MAVs, in meters."""

PATROL_ALTITUDE = 145.0
"""World y (m) for patrol, clamped to the mission area's y range. Night forest: ground
y 104.5-118.9 in the search area, trees up to ~20 m tall, so the canopy tops out around y 139."""

PATROL_SPEED = 4.0
"""Cruise speed (m/s) sent in goto commands."""

SWEEP_SPACING = 10.0
"""Maximum distance (m) between lawnmower lanes. Conservative: from y 145 the 60 deg camera
sees a strip of 30 m or more, so neighbor lanes overlap (more views under the canopy)."""

ARRIVAL_RADIUS = 1.5
"""Distance (m) at which a waypoint counts as reached."""

COVERAGE_CELL = 2.5
"""Side (m) of the cells used to measure zone coverage."""

STUCK_SECONDS = 2.0
"""Seconds of sim time without moving while patrolling before a waypoint is skipped. Unity holds
a drone in place when it predicts a collision (collision trial scene). Skipped waypoints are
retried once at the end of the path."""

STUCK_DISTANCE = 0.2
"""Distance (m) a drone must move from where it last moved to count as moving."""

VOTE_RADIUS = 5.0
"""Horizontal distance (m, XZ) within which two detections are the same person. Measured
world_position error in the forest is 0.1-3.4 m. Also used to ignore detections near an open
confirmation or a known false positive."""

VIEW_DISTANCE_FACTOR = 0.85
"""The verifier looks from 0.85 * (altitude - person y) meters before the person: the camera is
tilted 50 deg down with a 40 deg vertical FOV, so it cannot see straight down."""

VERIFY_SPEED = 1.5
"""Speed (m/s) of the verifier while it flies from the viewpoint toward the person."""

SEPARATION_RANGE = 8.0
"""Horizontal distance (m) at which a MAV starts separating from a neighbor (protocol P4): more
than SAFE_RADIUS plus what two drones close in one 0.5 s tick at PATROL_SPEED (4 m)."""

SEPARATION_ALTITUDE_STEP = 3.5
"""Altitude (m) between separation layers. More than SAFE_RADIUS, so two MAVs in different
layers can pass over each other. Layers go up from the patrol altitude, or down when the
mission area's top does not leave room."""

LOST_SECONDS = 5.0
"""Sim seconds without a status report before CentralControl gives a MAV's area to another."""
