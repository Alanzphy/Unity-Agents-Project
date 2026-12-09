using System;
using System.Collections.Generic;
using UnityEngine;

namespace MavSwarm.Bridge
{
    [RequireComponent(typeof(BridgeClient))]
    public sealed class BridgeVisualization : MonoBehaviour
    {
        [SerializeField] private Camera overview;
        [SerializeField, Min(0.5f)] private float displaySeconds = 4f;
        [SerializeField] private TextAsset previewReply;
        private BridgeClient bridge;
        private BridgeWire.MissionState mission;
        private readonly List<Notice> notices = new List<Notice>();
        private readonly List<Marker> markers = new List<Marker>();
        private readonly List<Link> links = new List<Link>();
        private Material lineMaterial;
        private string detector;
        private Vector3? pendingPosition;
        private Texture2D frame; // the JPEG one drone sent for the last replied tick
        private string frameDrone;
        private readonly List<BridgeWire.Detection> frameDetections = new List<BridgeWire.Detection>();

        /// <summary>Size of the camera panel on screen relative to the 640x480 frame.</summary>
        public const float FrameScale = 0.75f;
        private const float MatchThreshold = 0.5f; // same as evaluate.py

        private sealed class Notice { internal string text; internal Color color; internal float until; }
        private sealed class Marker { internal string text; internal Vector3 position; internal Color color; internal float until; }
        private sealed class Link { internal LineRenderer line; internal Transform from, to; internal float until; }

        public void Configure(Camera camera, TextAsset fixture = null)
        {
            overview = camera;
            previewReply = fixture;
        }

        [ContextMenu("Preview protocol fixture (Play Mode, visuals only)")]
        private void PreviewFixture()
        {
            if (!Application.isPlaying || previewReply == null) return;
            var reply = JsonUtility.FromJson<BridgeWire.StepReply>(previewReply.text);
            if (reply != null && BridgeWire.ValidReply(reply, reply.tick)) Present(reply);
        }

        private void OnEnable()
        {
            bridge = GetComponent<BridgeClient>();
            bridge.MissionStarted += Clear;
            bridge.ReplyReceived += Present;
        }

        private void OnDisable()
        {
            if (bridge != null)
            {
                bridge.MissionStarted -= Clear;
                bridge.ReplyReceived -= Present;
            }
            Clear();
        }

        private void OnDestroy()
        {
            if (lineMaterial != null) Destroy(lineMaterial);
            if (frame != null) Destroy(frame);
        }

        private void Clear()
        {
            mission = null;
            detector = null;
            pendingPosition = null;
            frameDrone = null;
            frameDetections.Clear();
            notices.Clear();
            markers.Clear();
            foreach (var link in links) if (link.line != null) Destroy(link.line.gameObject);
            links.Clear();
        }

        internal void Present(BridgeWire.StepReply reply)
        {
            if (bridge == null) bridge = GetComponent<BridgeClient>();
            mission = reply.mission;
            ShowFrame(reply);
            foreach (var detection in reply.detections)
            {
                if (detection == null || !BridgeWire.TryVector(detection.world_position, out var position)) continue;
                AddMarker(position, $"{detection.drone_id}: {detection.confidence:P0} / match {detection.match_score:P0}", Color.yellow);
            }
            foreach (var message in reply.events)
            {
                if (message == null) continue;
                Color color = EventColor(message.type);
                string detail = message.type == "vote" ? $" ({(message.yes ? "yes" : "no")}, {message.confidence:P0})" :
                    message.type == "target_confirmed" ? $" ({message.votes} votes)" : "";
                notices.Add(new Notice
                {
                    text = $"{message.type} {message.from}{detail}", color = color, until = Time.time + displaySeconds
                });
                if (notices.Count > 8) notices.RemoveAt(0);
                if (message.type == "confirm_request")
                {
                    detector = message.from;
                    if (BridgeWire.TryVector(message.position, out var target)) pendingPosition = target;
                    foreach (var peer in bridge.Drones)
                        if (peer.Id != detector) AddLink(detector, peer.Id, color);
                }
                else if (message.type is "propose" or "refuse" or "vote") AddLink(message.from, detector, color);

                if (BridgeWire.TryVector(message.position, out var eventPosition)) AddMarker(eventPosition, message.type, color);
                else if (message.type is "target_confirmed" or "false_positive" && pendingPosition.HasValue)
                    AddMarker(pendingPosition.Value, message.type, color);
                if (message.type is "false_positive" or "mission_end")
                {
                    detector = null;
                    pendingPosition = null;
                }
            }
        }

        /// <summary>
        /// Keeps the frame and boxes of one drone for the camera panel. It stays on the same drone while that drone
        /// detects someone, otherwise it moves to the drone with the best match this tick.
        /// </summary>
        private void ShowFrame(BridgeWire.StepReply reply)
        {
            BridgeWire.DroneState[] sent = bridge.SentStates;
            if (sent == null || sent.Length == 0) return;
            string best = null;
            float bestMatch = -1f;
            bool currentSees = false;
            foreach (var detection in reply.detections)
            {
                if (detection == null) continue;
                currentSees |= detection.drone_id == frameDrone;
                if (detection.match_score > bestMatch)
                {
                    bestMatch = detection.match_score;
                    best = detection.drone_id;
                }
            }
            if (frameDrone == null || (!currentSees && best != null)) frameDrone = best ?? sent[0].id;

            BridgeWire.DroneState state = Array.Find(sent, s => s?.id == frameDrone);
            if (string.IsNullOrEmpty(state?.camera?.image_jpeg_b64)) return;
            if (frame == null) frame = new Texture2D(2, 2, TextureFormat.RGB24, false);
            if (!frame.LoadImage(Convert.FromBase64String(state.camera.image_jpeg_b64))) return;
            frameDetections.Clear();
            foreach (var detection in reply.detections)
                if (detection?.drone_id == frameDrone && detection.bbox != null && detection.bbox.Length == 4)
                    frameDetections.Add(detection);
        }

        internal static Color EventColor(string type)
        {
            switch (type)
            {
                case "confirm_request": return Color.yellow;
                case "propose": return Color.cyan;
                case "refuse": return new Color(1f, 0.5f, 0f);
                case "vote": return Color.magenta;
                case "target_confirmed": return Color.green;
                case "false_positive": return Color.red;
                case "mission_end": return Color.white;
                default: return Color.gray;
            }
        }

        private void AddMarker(Vector3 position, string text, Color color)
        {
            if (markers.Count >= 32) markers.RemoveAt(0);
            markers.Add(new Marker { position = position, text = text, color = color, until = Time.time + displaySeconds });
        }

        private void AddLink(string fromId, string toId, Color color)
        {
            Transform from = FindDrone(fromId), to = FindDrone(toId);
            if (from == null || to == null || from == to) return;
            if (lineMaterial == null)
            {
                Shader shader = Shader.Find("Universal Render Pipeline/Unlit") ?? Shader.Find("Sprites/Default");
                if (shader == null) return;
                lineMaterial = new Material(shader);
            }
            if (links.Count >= 32)
            {
                Destroy(links[0].line.gameObject);
                links.RemoveAt(0);
            }
            var line = new GameObject("Protocol link").AddComponent<LineRenderer>();
            line.transform.SetParent(transform, false);
            line.useWorldSpace = true;
            line.positionCount = 2;
            line.widthMultiplier = 0.1f;
            line.sharedMaterial = lineMaterial;
            line.startColor = line.endColor = color;
            var properties = new MaterialPropertyBlock();
            properties.SetColor("_BaseColor", color);
            properties.SetColor("_Color", color);
            line.SetPropertyBlock(properties);
            line.SetPosition(0, from.position);
            line.SetPosition(1, to.position);
            links.Add(new Link { line = line, from = from, to = to, until = Time.time + displaySeconds });
        }

        private Transform FindDrone(string id)
        {
            foreach (var drone in bridge.Drones) if (drone.Id == id) return drone.transform;
            return null;
        }

        private void LateUpdate()
        {
            notices.RemoveAll(notice => notice.until < Time.time);
            markers.RemoveAll(marker => marker.until < Time.time);
            for (int i = links.Count - 1; i >= 0; i--)
            {
                Link link = links[i];
                if (link.until < Time.time || link.from == null || link.to == null)
                {
                    Destroy(link.line.gameObject);
                    links.RemoveAt(i);
                    continue;
                }
                link.line.SetPosition(0, link.from.position);
                link.line.SetPosition(1, link.to.position);
            }
        }

        private void OnGUI()
        {
            GUI.Box(new Rect(12f, 12f, 560f, 62f + notices.Count * 24f), GUIContent.none);
            GUI.Label(new Rect(24f, 20f, 540f, 24f), $"Mission {bridge.MissionId ?? "waiting for server"}");
            GUI.Label(new Rect(24f, 44f, 540f, 24f), mission == null ? "No /step reply yet" :
                $"{mission.status} | Coverage {mission.coverage:P1} | Collisions {mission.collisions}");
            Color previous = GUI.color;
            for (int i = 0; i < notices.Count; i++)
            {
                GUI.color = notices[i].color;
                GUI.Label(new Rect(24f, 74f + i * 24f, 540f, 24f), notices[i].text);
            }
            Camera camera = overview != null ? overview : Camera.main;
            if (camera != null)
                foreach (var marker in markers)
                {
                    Vector3 point = camera.WorldToScreenPoint(marker.position);
                    if (point.z <= 0f) continue;
                    GUI.color = marker.color;
                    float y = Screen.height - point.y;
                    GUI.DrawTexture(new Rect(point.x - 5f, y - 5f, 10f, 10f), Texture2D.whiteTexture);
                    GUI.Label(new Rect(point.x + 8f, y - 12f, 390f, 30f), marker.text);
                }
            DrawFrame();
            GUI.color = previous;
        }

        /// <summary>Bottom-right panel: the frame vision got and its boxes (orange: matches the description).</summary>
        private void DrawFrame()
        {
            if (frame == null || frameDrone == null) return;
            float width = frame.width * FrameScale, height = frame.height * FrameScale;
            var panel = new Rect(Screen.width - width - 12f, Screen.height - height - 12f, width, height);
            GUI.color = Color.white;
            GUI.DrawTexture(panel, frame, ScaleMode.StretchToFill, false);
            GUI.Label(new Rect(panel.x + 8f, panel.y + 4f, width - 16f, 24f), $"{frameDrone} camera: what vision sees");
            foreach (var detection in frameDetections)
            {
                GUI.color = detection.match_score >= MatchThreshold ? new Color(1f, 0.55f, 0f) : Color.white;
                var box = Rect.MinMaxRect(panel.x + detection.bbox[0] * FrameScale, panel.y + detection.bbox[1] * FrameScale,
                    panel.x + detection.bbox[2] * FrameScale, panel.y + detection.bbox[3] * FrameScale);
                GUI.DrawTexture(new Rect(box.x, box.y, box.width, 2f), Texture2D.whiteTexture);
                GUI.DrawTexture(new Rect(box.x, box.yMax - 2f, box.width, 2f), Texture2D.whiteTexture);
                GUI.DrawTexture(new Rect(box.x, box.y, 2f, box.height), Texture2D.whiteTexture);
                GUI.DrawTexture(new Rect(box.xMax - 2f, box.y, 2f, box.height), Texture2D.whiteTexture);
                float labelY = box.y - 22f < panel.y ? box.yMax + 2f : box.y - 22f;
                GUI.Label(new Rect(box.x, labelY, 260f, 22f), $"person {detection.confidence:F2} | match {detection.match_score:F2}");
            }
        }
    }
}
