using System;
using System.Collections;
using System.Text;
using MavSwarm.Drones;
using UnityEngine;
using UnityEngine.Networking;

namespace MavSwarm.Experiments
{
    public sealed class AgentPyFlightClient : MonoBehaviour
    {
        [SerializeField] private TreeFlightTrial flight;
        [SerializeField] private string server = "http://127.0.0.1:8000";
        [SerializeField] private string description = "Person in the forest";
        [SerializeField, Min(0.1f)] private float tickInterval = 0.5f;
        [SerializeField, Min(1f)] private float timeLimit = 300f;
        [SerializeField, Min(1f)] private float ceiling = 30f;

        private const int Width = 640;
        private const int Height = 480;
        private RenderTexture renderTarget;
        private Texture2D snapshot;
        private string confirmingDrone;
        private string lastError;

        private IEnumerator Start()
        {
            if (!flight.Prepare())
            {
                Debug.LogError("The collision trial requires the External flight source on the swarm manager.", this);
                yield break;
            }

            var homes = new DroneStart[flight.Drones.Count];
            for (int i = 0; i < homes.Length; i++)
            {
                VisualDron drone = flight.Drones[i];
                homes[i] = new DroneStart { id = drone.name, position = Values(drone.transform.position) };
            }

            string mission = JsonUtility.ToJson(new MissionRequest
            {
                description = description,
                area = new BoundsPayload { min = Values(Vector3.zero), max = new[] { flight.SearchArea.x, ceiling, flight.SearchArea.y } },
                drones = homes,
                tick_interval = tickInterval,
                time_limit = timeLimit
            });
            MissionReply started = null;
            while (string.IsNullOrEmpty(started?.mission_id))
            {
                using (UnityWebRequest request = Post("/mission", mission))
                {
                    yield return request.SendWebRequest();
                    started = ReadReply<MissionReply>(request);
                }
                if (started != null && string.IsNullOrEmpty(started.mission_id)) Warn("Missing mission_id in /mission reply.");
                if (string.IsNullOrEmpty(started?.mission_id)) yield return new WaitForSecondsRealtime(1f);
            }

            float startedAt = Time.time;
            float nextTick = startedAt;
            for (int tick = 0; ; tick++)
            {
                while (Time.time < nextTick) yield return null;
                float now = Time.time;
                float elapsed = now - startedAt;
                nextTick = now + tickInterval;
                if (elapsed >= timeLimit) break;

                string step = JsonUtility.ToJson(new StepRequest
                {
                    mission_id = started.mission_id,
                    tick = tick,
                    sim_time = elapsed,
                    drones = CaptureFleet()
                });

                using UnityWebRequest request = Post("/step", step);
                yield return request.SendWebRequest();
                if (request.responseCode == 409)
                {
                    Warn("The server no longer recognizes the mission. Stop and restart Play to register again.");
                    break;
                }
                StepReply reply = ReadReply<StepReply>(request);
                if (reply == null) continue;
                if (reply.tick != tick)
                {
                    Warn($"Ignoring reply for tick {reply.tick}; expected {tick}.");
                    continue;
                }
                lastError = null;
                ApplyReply(reply);
                if (reply.mission?.status is "found" or "not_found" or "timeout") yield break;
            }

            foreach (VisualDron drone in flight.Drones) flight.ApplyCommand(drone.name, "hover", null, 0f);
        }

        private void ApplyReply(StepReply reply)
        {
            if (reply.commands != null)
                foreach (Command command in reply.commands)
                    if (command != null && !flight.ApplyCommand(command.drone_id, command.type, ToVector(command.target), command.speed))
                        Warn($"Invalid command for drone {command.drone_id}.");

            if (reply.events == null) return;
            foreach (MissionEvent message in reply.events)
            {
                if (message?.type == "confirm_request")
                {
                    confirmingDrone = message.from;
                    flight.SetBeacon(confirmingDrone, "duda", ToVector(message.position));
                }
                else if (message?.type == "target_confirmed")
                    flight.SetBeacon(confirmingDrone, "confirmado", ToVector(message.position));
                else if (message?.type == "false_positive")
                {
                    flight.SetBeacon(confirmingDrone, "patrullando", null);
                    confirmingDrone = null;
                }
            }
        }

        private DroneState[] CaptureFleet()
        {
            var states = new DroneState[flight.Drones.Count];
            for (int i = 0; i < states.Length; i++)
            {
                VisualDron drone = flight.Drones[i];
                Camera camera = drone.Camara;
                Quaternion rotation = camera.transform.rotation;
                states[i] = new DroneState
                {
                    id = drone.name,
                    position = Values(drone.transform.position),
                    velocity = Values(flight.Velocity(drone.name)),
                    battery = 1f,
                    collided = flight.Collided(drone.name),
                    camera = new CameraPayload
                    {
                        width = Width,
                        height = Height,
                        fov_deg = camera.fieldOfView,
                        position = Values(camera.transform.position),
                        rotation = new[] { rotation.x, rotation.y, rotation.z, rotation.w },
                        image_jpeg_b64 = CaptureJpeg(camera)
                    }
                };
            }
            return states;
        }

        private string CaptureJpeg(Camera camera)
        {
            if (renderTarget == null) renderTarget = new RenderTexture(Width, Height, 24);
            if (snapshot == null) snapshot = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            RenderTexture oldTarget = camera.targetTexture;
            RenderTexture active = RenderTexture.active;
            try
            {
                camera.targetTexture = renderTarget;
                camera.Render();
                RenderTexture.active = renderTarget;
                snapshot.ReadPixels(new Rect(0, 0, Width, Height), 0, 0, false);
                return Convert.ToBase64String(snapshot.EncodeToJPG(75));
            }
            finally
            {
                camera.targetTexture = oldTarget;
                RenderTexture.active = active;
            }
        }

        private UnityWebRequest Post(string path, string payload)
        {
            var request = new UnityWebRequest(server.TrimEnd('/') + path, UnityWebRequest.kHttpVerbPOST);
            request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(payload));
            request.downloadHandler = new DownloadHandlerBuffer();
            request.timeout = 10;
            request.SetRequestHeader("Content-Type", "application/json");
            return request;
        }

        private T ReadReply<T>(UnityWebRequest request) where T : class
        {
            if (request.result == UnityWebRequest.Result.Success)
            {
                try { return JsonUtility.FromJson<T>(request.downloadHandler.text); }
                catch (ArgumentException) { Warn($"Invalid JSON from {request.url}."); }
            }
            else Warn($"{request.url}: {request.error}");
            return null;
        }

        private void Warn(string message)
        {
            if (lastError == message) return;
            lastError = message;
            Debug.LogWarning(message, this);
        }

        private void OnDestroy()
        {
            if (renderTarget != null) Destroy(renderTarget);
            if (snapshot != null) Destroy(snapshot);
        }

        private static float[] Values(Vector3 vector) => new[] { vector.x, vector.y, vector.z };

        private static Vector3? ToVector(float[] value) =>
            value?.Length == 3 && float.IsFinite(value[0]) && float.IsFinite(value[1]) && float.IsFinite(value[2])
                ? new Vector3(value[0], value[1], value[2]) : null;

        [Serializable] private sealed class BoundsPayload { public float[] min, max; }
        [Serializable] private sealed class DroneStart { public string id; public float[] position; }
        [Serializable] private sealed class MissionRequest
        {
            public string description;
            public BoundsPayload area;
            public DroneStart[] drones;
            public float tick_interval, time_limit;
        }
        [Serializable] private sealed class MissionReply { public string mission_id; }
        [Serializable] private sealed class CameraPayload
        {
            public int width, height;
            public float fov_deg;
            public float[] position, rotation;
            public string image_jpeg_b64;
        }
        [Serializable] private sealed class DroneState
        {
            public string id;
            public float[] position, velocity;
            public float battery;
            public bool collided;
            public CameraPayload camera;
        }
        [Serializable] private sealed class StepRequest
        {
            public string mission_id;
            public int tick;
            public float sim_time;
            public DroneState[] drones;
        }
        [Serializable] private sealed class Command
        {
            public string drone_id, type;
            public float[] target;
            public float speed;
        }
        [Serializable] private sealed class MissionEvent { public string type, from; public float[] position; }
        [Serializable] private sealed class MissionState { public string status; }
        [Serializable] private sealed class StepReply
        {
            public int tick;
            public Command[] commands;
            public MissionEvent[] events;
            public MissionState mission;
        }
    }
}
