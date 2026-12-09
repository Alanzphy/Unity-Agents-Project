using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

namespace MavSwarm.Bridge
{
    public sealed class BridgeClient : MonoBehaviour
    {
        [SerializeField] private string serverUrl = "http://127.0.0.1:8000";
        [SerializeField] private string description = "Person with an orange jacket";
        [SerializeField] private Vector3 areaMin = new Vector3(-30f, 0f, -30f);
        [SerializeField] private Vector3 areaMax = new Vector3(30f, 30f, 30f);
        [SerializeField, Min(0.01f)] private float tickInterval = 0.5f;
        [SerializeField, Min(1f)] private float timeLimit = 300f;
        [SerializeField] private BridgeDrone[] drones = Array.Empty<BridgeDrone>();
        private UnityWebRequest activeRequest;
        private string lastError;
        private string responseJson;
        private bool fatalError;

        public string MissionId { get; private set; }
        public IReadOnlyList<BridgeDrone> Drones => drones;
        public event Action<string, string, Vector3?> ProtocolEventReceived;
        internal BridgeWire.Zone[] Zones { get; private set; } = Array.Empty<BridgeWire.Zone>();
        internal event Action MissionStarted;
        internal event Action<BridgeWire.StepReply> ReplyReceived;
        /// <summary>Drone states (frames included) of the tick whose reply was received last.</summary>
        internal BridgeWire.DroneState[] SentStates { get; private set; }

        public void Configure(BridgeDrone[] fleet, Vector3 min, Vector3 max)
        {
            drones = fleet;
            areaMin = min;
            areaMax = max;
        }

        public void ConfigureConnection(string url, string missionDescription, float interval, float limit)
        {
            serverUrl = url;
            description = missionDescription;
            tickInterval = interval;
            timeLimit = limit;
        }

        private void OnEnable() => StartCoroutine(RunMission());

        private void OnDisable()
        {
            StopAllCoroutines();
            if (activeRequest != null)
            {
                activeRequest.Abort();
                activeRequest.Dispose();
                activeRequest = null;
            }
            MissionId = null;
        }

        private IEnumerator RunMission()
        {
            // Allows a bootstrap to configure components before the first request.
            yield return null;
            if (!ValidConfiguration()) yield break;
            MissionId = null;
            Zones = Array.Empty<BridgeWire.Zone>();
            fatalError = false;
            lastError = null;
            var starts = new BridgeWire.DroneStart[drones.Length];
            for (int i = 0; i < drones.Length; i++)
            {
                drones[i].BeginMission();
                starts[i] = new BridgeWire.DroneStart
                {
                    id = drones[i].Id, position = BridgeWire.Values(drones[i].transform.position)
                };
            }
            string missionJson = JsonUtility.ToJson(new BridgeWire.MissionRequest
            {
                description = description,
                area = new BridgeWire.Area { min = BridgeWire.Values(areaMin), max = BridgeWire.Values(areaMax) },
                drones = starts, tick_interval = tickInterval, time_limit = timeLimit
            });
            while (MissionId == null && !fatalError)
            {
                yield return Post("/mission", missionJson);
                if (responseJson != null)
                {
                    var reply = Parse<BridgeWire.MissionReply>(responseJson);
                    if (!string.IsNullOrWhiteSpace(reply?.mission_id) && reply.zones != null)
                    {
                        MissionId = reply.mission_id;
                        Zones = reply.zones;
                    }
                    else Warn("Invalid /mission reply: expected mission_id and zones.");
                }
                if (MissionId == null && !fatalError) yield return new WaitForSeconds(tickInterval);
            }
            if (fatalError) yield break;
            MissionStarted?.Invoke();
            float startedAt = Time.time;
            float nextTick = startedAt;
            for (int tick = 0; !fatalError; tick++)
            {
                while (Time.time < nextTick) yield return null;
                float now = Time.time;
                // One in-flight request; slow replies do not produce overlapping or catch-up bursts.
                nextTick = now + tickInterval;
                if (!TryCaptureFleet(out var states)) yield break;
                string json = JsonUtility.ToJson(new BridgeWire.StepRequest
                {
                    mission_id = MissionId, tick = tick, sim_time = now - startedAt, drones = states
                });
                yield return Post("/step", json);
                if (responseJson == null) continue;
                var reply = Parse<BridgeWire.StepReply>(responseJson);
                if (!BridgeWire.ValidReply(reply, tick))
                {
                    Warn($"Invalid /step reply or mismatched tick (expected {tick}).");
                    continue;
                }
                foreach (var message in reply.commands)
                {
                    BridgeDrone recipient = message == null ? null : Array.Find(drones, drone => drone.Id == message.drone_id);
                    if (recipient == null || !recipient.Apply(message))
                        Warn($"Ignoring invalid command or unknown drone: {message?.drone_id} / {message?.type}.");
                }
                SentStates = states;
                ReplyReceived?.Invoke(reply);
                if (ProtocolEventReceived != null)
                    foreach (var message in reply.events)
                        if (message != null)
                            ProtocolEventReceived(message.type, message.from,
                                BridgeWire.TryVector(message.position, out var position) ? position : null);
                // Keep ticking after found: the demo server deliberately runs repeated cycles.
                if (reply.mission.status is "timeout" or "not_found") yield break;
            }
        }

        private bool TryCaptureFleet(out BridgeWire.DroneState[] states)
        {
            states = new BridgeWire.DroneState[drones.Length];
            try
            {
                for (int i = 0; i < drones.Length; i++) states[i] = drones[i].CaptureState();
                return true;
            }
            catch (Exception exception)
            {
                Debug.LogError($"Camera/state capture failed: {exception.Message}", this);
                return false;
            }
        }

        private IEnumerator Post(string path, string json)
        {
            responseJson = null;
            using var request = new UnityWebRequest(serverUrl.TrimEnd('/') + path, UnityWebRequest.kHttpVerbPOST);
            request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
            request.downloadHandler = new DownloadHandlerBuffer();
            request.timeout = 10;
            request.SetRequestHeader("Content-Type", "application/json");
            activeRequest = request;
            yield return request.SendWebRequest();
            activeRequest = null;
            if (request.result == UnityWebRequest.Result.Success)
            {
                responseJson = request.downloadHandler.text;
                lastError = null;
            }
            else
            {
                fatalError = BridgeWire.MustStop(request.responseCode);
                Warn($"{path}: HTTP {request.responseCode} {request.error}\n{request.downloadHandler.text}" +
                    (fatalError ? "\nDisable and re-enable BridgeClient to start a new mission." : "\nRetrying next tick; keeping the last commands."));
            }
        }

        private bool ValidConfiguration()
        {
            bool valid = Uri.TryCreate(serverUrl, UriKind.Absolute, out Uri uri) &&
                (uri.Scheme == "http" || uri.Scheme == "https") &&
                BridgeWire.Finite(tickInterval) && tickInterval > 0f &&
                BridgeWire.Finite(timeLimit) && timeLimit > 0f && drones != null && drones.Length > 0;
            valid &= BridgeWire.TryVector(BridgeWire.Values(areaMin), out _) &&
                BridgeWire.TryVector(BridgeWire.Values(areaMax), out _) &&
                areaMin.x <= areaMax.x && areaMin.y <= areaMax.y && areaMin.z <= areaMax.z;
            var ids = new HashSet<string>();
            if (drones != null)
                foreach (BridgeDrone drone in drones)
                    valid &= drone != null && drone.DroneCamera != null && !drone.DroneCamera.orthographic && !string.IsNullOrWhiteSpace(drone.Id) &&
                        drone.Id != "control" && ids.Add(drone.Id);
            if (!valid) Debug.LogError("BridgeClient requires HTTP(S), finite bounds/timing, and unique drone ids with cameras.", this);
            return valid;
        }

        private T Parse<T>(string json) where T : class
        {
            try { return JsonUtility.FromJson<T>(json); }
            catch (ArgumentException exception) { Warn($"Invalid JSON: {exception.Message}"); return null; }
        }

        private void Warn(string message)
        {
            if (lastError == message) return;
            lastError = message;
            Debug.LogWarning(message, this);
        }
    }
}
