"""Tunable parameters of the swarm (initial values from docs/protocol.md)."""

T_LOW = 0.5
"""Minimum detection confidence to start a confirmation."""

T_HIGH = 0.9
"""High confidence: report a candidate to CentralControl early."""

QUORUM = 2
"""Yes votes needed to confirm a finding (detector included)."""

VERIFY_TIMEOUT = 10.0
"""Seconds to wait for a vote before marking a false positive."""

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

STUCK_TICKS = 4
"""Ticks without moving while patrolling before skipping to the next waypoint (2 s at 0.5 s).
Unity holds a drone in place when it predicts a collision (collision trial scene)."""

STUCK_DISTANCE = 0.05
"""Movement (m) per tick below which a patrolling drone counts as not moving."""
