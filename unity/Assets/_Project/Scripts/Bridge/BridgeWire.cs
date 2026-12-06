using System;
using UnityEngine;

namespace MavSwarm.Bridge
{
    // Wire fields deliberately match docs/api.md, including snake_case.
    internal static class BridgeWire
    {
        [Serializable] internal sealed class Area { public float[] min, max; }
        [Serializable] internal sealed class DroneStart { public string id; public float[] position; }
        [Serializable] internal sealed class MissionRequest
        {
            public string description;
            public Area area;
            public DroneStart[] drones;
            public float tick_interval, time_limit;
        }
        [Serializable] internal sealed class Zone { public string id, drone_id; public float[] min, max; }
        [Serializable] internal sealed class MissionReply { public string mission_id; public Zone[] zones; }
        [Serializable] internal sealed class CameraState
        {
            public int width = 640, height = 480;
            public float fov_deg;
            public float[] position, rotation;
            public string image_jpeg_b64 = "";
        }
        [Serializable] internal sealed class DroneState
        {
            public string id;
            public float[] position, velocity;
            public float battery;
            public bool collided;
            public CameraState camera;
        }
        [Serializable] internal sealed class StepRequest
        {
            public string mission_id;
            public int tick;
            public float sim_time;
            public DroneState[] drones;
        }
        [Serializable] internal sealed class Command
        {
            public string drone_id, type;
            public float[] target;
            public float speed;
        }
        [Serializable] internal sealed class Detection
        {
            public string drone_id;
            public int[] bbox;
            public float confidence, match_score;
            public float[] world_position;
        }
        [Serializable] internal sealed class ProtocolEvent
        {
            public string type, @from;
            public float[] position;
            public bool yes;
            public float confidence;
            public int votes;
        }
        [Serializable] internal sealed class MissionState
        {
            public string status;
            public float coverage;
            public int collisions;
        }
        [Serializable] internal sealed class StepReply
        {
            public int tick;
            public Command[] commands;
            public Detection[] detections;
            public ProtocolEvent[] events;
            public MissionState mission;
        }

        internal static bool Finite(float value) => !float.IsNaN(value) && !float.IsInfinity(value);

        internal static float[] Values(Vector3 value) => new[] { value.x, value.y, value.z };

        internal static bool TryVector(float[] value, out Vector3 vector)
        {
            vector = default;
            if (value == null || value.Length != 3 ||
                !BridgeWire.Finite(value[0]) || !BridgeWire.Finite(value[1]) || !BridgeWire.Finite(value[2])) return false;
            vector = new Vector3(value[0], value[1], value[2]);
            return true;
        }

        internal static bool ValidReply(StepReply reply, int expectedTick) =>
            reply != null && reply.tick == expectedTick && reply.commands != null &&
            reply.detections != null && reply.events != null && reply.mission != null &&
            reply.mission.status is "searching" or "confirming" or "found" or "not_found" or "timeout" &&
            BridgeWire.Finite(reply.mission.coverage) && reply.mission.coverage >= 0f &&
            reply.mission.coverage <= 1f && reply.mission.collisions >= 0;

        internal static bool MustStop(long responseCode) => responseCode is 409 or 422;
    }
}
