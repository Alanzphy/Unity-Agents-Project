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
