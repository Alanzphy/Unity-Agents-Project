using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using MavSwarm.Bridge;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;
using Random = System.Random;

namespace MavSwarm.Experiments.Editor
{
    /// <summary>
    /// Builds the labeled forest test set used by vision/forest_benchmark.py: drone-camera frames of the
    /// open forest scene with one YOLO box per visible <see cref="SearchPerson"/>. Writes to
    /// runs/forest_testset (repo root, git-ignored): test/ for metrics and calib/ for INT8 calibration,
    /// drawn with different seeds so they never share a pose.
    /// </summary>
    public static class ForestTestSetCapture
    {
        private const string PrefabPath = "Assets/_Project/Prefabs/DronMechadroid.prefab";
        private const int Width = CameraJpegCapture.Width;
        private const int Height = CameraJpegCapture.Height;
        private const int JpegQuality = 75; // CameraJpegCapture default, what the server receives
        private const int PosesPerPerson = 12;
        private const int EmptyFrames = 12;
        private const float MinAltitude = 24f; // verifier viewpoints fly lower than the patrol
        private const float MaxAltitude = 37f; // patrol ceiling of the forest scene
        private const float MinDepression = 34f; // the 40 deg view tilted 50 deg spans 30..70 deg
        private const float MaxDepression = 66f;
        private const float MaxLateral = 22f; // horizontal half view is about 26 deg at 4:3
        private const int ChannelThreshold = 12; // per-channel change that marks a person pixel
        private const int MinVisiblePixels = 20;
        private const int MinBoxHeight = 6;

        [MenuItem("MAV Swarm/Capture forest test set")]
        public static void CaptureMenu() => Capture();

        public static string Capture()
        {
            SearchPerson[] people = Object.FindObjectsByType<SearchPerson>(FindObjectsInactive.Exclude, FindObjectsSortMode.None);
            if (people.Length == 0) throw new InvalidOperationException("Open the forest scene: no SearchPerson found.");
            Array.Sort(people, (a, b) => string.CompareOrdinal(a.Id, b.Id));
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(PrefabPath);
            if (prefab == null) throw new InvalidOperationException($"Drone prefab not found at {PrefabPath}.");

            string root = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", "runs", "forest_testset"));
            GameObject drone = Object.Instantiate(prefab);
            drone.hideFlags = HideFlags.HideAndDontSave;
            var target = new RenderTexture(Width, Height, 24) { name = "Test set target" };
            var pixels = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            try
            {
                Camera camera = drone.GetComponentInChildren<Camera>(true);
                camera.aspect = (float)Width / Height;
                camera.targetTexture = target;
                var rig = new Rig(drone.transform, camera, target, pixels);
                int test = CaptureSplit(rig, people, Path.Combine(root, "test"), 1);
                int calib = CaptureSplit(rig, people, Path.Combine(root, "calib"), 2);
                File.WriteAllText(Path.Combine(root, "forest_test.yaml"), Yaml("test/images"));
                File.WriteAllText(Path.Combine(root, "forest_calib.yaml"), Yaml("calib/images"));
                string summary = $"Forest test set: test {test} boxes, calib {calib} boxes -> {root}";
                Debug.Log(summary);
                return summary;
            }
            finally
            {
                target.Release();
                Object.DestroyImmediate(target);
                Object.DestroyImmediate(pixels);
                Object.DestroyImmediate(drone);
            }
        }

        private static int CaptureSplit(Rig rig, SearchPerson[] people, string folder, int seed)
        {
            string images = Path.Combine(folder, "images");
            string labels = Path.Combine(folder, "labels");
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
            Directory.CreateDirectory(images);
            Directory.CreateDirectory(labels);

            var random = new Random(seed);
            var meta = new Meta { seed = seed, frames = new List<FrameEntry>() };
            int boxes = 0;
            foreach (SearchPerson person in people)
            {
                Vector3 center = Bounds(person).center;
                for (int i = 0; i < PosesPerPerson; i++)
                {
                    float altitude = Range(random, MinAltitude, MaxAltitude);
                    float depression = Range(random, MinDepression, MaxDepression) * Mathf.Deg2Rad;
                    float yaw = Range(random, 0f, 360f);
                    float lateral = Range(random, -MaxLateral, MaxLateral);
                    float distance = (altitude - center.y) / Mathf.Tan(depression);
                    Vector3 toPerson = Quaternion.Euler(0f, yaw + lateral, 0f) * Vector3.forward;
                    Vector3 cameraAt = new Vector3(center.x, altitude, center.z) - toPerson * distance;
                    boxes += Shoot(rig, people, cameraAt, yaw, $"{person.Id}-{i:00}", images, labels, meta);
                }
            }
            Rect area = SearchArea(people);
            for (int i = 0; i < EmptyFrames;)
            {
                var cameraAt = new Vector3(Range(random, area.xMin, area.xMax), Range(random, MinAltitude, MaxAltitude), Range(random, area.yMin, area.yMax));
                float yaw = Range(random, 0f, 360f);
                rig.Place(cameraAt, yaw);
                if (Array.Exists(people, p => InView(rig.Camera, Bounds(p).center))) continue;
                boxes += Shoot(rig, people, cameraAt, yaw, $"empty-{i:00}", images, labels, meta);
                i++;
            }
            File.WriteAllText(Path.Combine(folder, "meta.json"), JsonUtility.ToJson(meta, true));
            return boxes;
        }

        private static int Shoot(Rig rig, SearchPerson[] people, Vector3 cameraAt, float yaw, string name, string images, string labels, Meta meta)
        {
            rig.Place(cameraAt, yaw);
            Color32[] frame = rig.Render();
            File.WriteAllBytes(Path.Combine(images, name + ".jpg"), rig.Pixels.EncodeToJPG(JpegQuality));

            Transform pose = rig.Camera.transform;
            var entry = new FrameEntry
            {
                name = name,
                drone_position = Values(rig.Drone.position),
                camera_position = Values(pose.position),
                camera_rotation = new[] { pose.rotation.x, pose.rotation.y, pose.rotation.z, pose.rotation.w },
                fov_deg = rig.Camera.fieldOfView,
                people = new List<PersonBox>()
            };
            var lines = new StringBuilder();
            foreach (SearchPerson person in people)
            {
                if (!Projected(rig.Camera, person, out RectInt box)) continue;
                Renderer[] renderers = person.GetComponentsInChildren<Renderer>();
                foreach (Renderer r in renderers) r.enabled = false;
                Color32[] without = rig.Render();
                foreach (Renderer r in renderers) r.enabled = true;
                if (!VisiblePart(frame, without, box, out RectInt visible, out int count)) continue;

                entry.people.Add(new PersonBox
                {
                    id = person.Id,
                    is_target = person.IsTarget,
                    bbox = new[] { visible.xMin, visible.yMin, visible.xMax, visible.yMax },
                    visible_px = count
                });
                lines.AppendLine(string.Format(CultureInfo.InvariantCulture, "0 {0:F6} {1:F6} {2:F6} {3:F6}",
                    visible.center.x / Width, visible.center.y / Height, (float)visible.width / Width, (float)visible.height / Height));
            }
            File.WriteAllText(Path.Combine(labels, name + ".txt"), lines.ToString());
            meta.frames.Add(entry);
            return entry.people.Count;
        }

        /// <summary>Image-space box (top-left origin) of the person's mesh, clipped to the frame.</summary>
        private static bool Projected(Camera camera, SearchPerson person, out RectInt box)
        {
            float xMin = float.MaxValue, yMin = float.MaxValue, xMax = float.MinValue, yMax = float.MinValue;
            bool any = false;
            foreach (MeshFilter filter in person.GetComponentsInChildren<MeshFilter>())
            {
                Matrix4x4 toWorld = filter.transform.localToWorldMatrix;
                foreach (Vector3 vertex in filter.sharedMesh.vertices)
                {
                    Vector3 view = camera.WorldToViewportPoint(toWorld.MultiplyPoint3x4(vertex));
                    if (view.z <= camera.nearClipPlane || view.z >= camera.farClipPlane) continue;
                    float x = view.x * Width, y = (1f - view.y) * Height;
                    xMin = Mathf.Min(xMin, x); xMax = Mathf.Max(xMax, x);
                    yMin = Mathf.Min(yMin, y); yMax = Mathf.Max(yMax, y);
                    any = true;
                }
            }
            int left = Mathf.Clamp(Mathf.FloorToInt(xMin) - 1, 0, Width), right = Mathf.Clamp(Mathf.CeilToInt(xMax) + 1, 0, Width);
            int top = Mathf.Clamp(Mathf.FloorToInt(yMin) - 1, 0, Height), bottom = Mathf.Clamp(Mathf.CeilToInt(yMax) + 1, 0, Height);
            box = new RectInt(left, top, right - left, bottom - top);
            return any && box.width > 0 && box.height > 0;
        }

        /// <summary>Tight box of the pixels that change when the person is hidden, inside its projected box.</summary>
        private static bool VisiblePart(Color32[] with, Color32[] without, RectInt box, out RectInt visible, out int count)
        {
            int xMin = int.MaxValue, yMin = int.MaxValue, xMax = int.MinValue, yMax = int.MinValue;
            count = 0;
            for (int y = box.yMin; y < box.yMax; y++)
            {
                int row = (Height - 1 - y) * Width; // texture rows start at the bottom
                for (int x = box.xMin; x < box.xMax; x++)
                {
                    Color32 a = with[row + x], b = without[row + x];
                    if (Math.Abs(a.r - b.r) <= ChannelThreshold && Math.Abs(a.g - b.g) <= ChannelThreshold && Math.Abs(a.b - b.b) <= ChannelThreshold) continue;
                    count++;
                    xMin = Math.Min(xMin, x); xMax = Math.Max(xMax, x);
                    yMin = Math.Min(yMin, y); yMax = Math.Max(yMax, y);
                }
            }
            visible = count > 0 ? new RectInt(xMin, yMin, xMax - xMin + 1, yMax - yMin + 1) : default;
            return count >= MinVisiblePixels && visible.height >= MinBoxHeight;
        }

        private static bool InView(Camera camera, Vector3 point)
        {
            Vector3 view = camera.WorldToViewportPoint(point);
            return view.z > camera.nearClipPlane && view.z < camera.farClipPlane && view.x > -0.05f && view.x < 1.05f && view.y > -0.05f && view.y < 1.05f;
        }

        private static Rect SearchArea(SearchPerson[] people)
        {
            Bounds all = Bounds(people[0]);
            foreach (SearchPerson person in people) all.Encapsulate(Bounds(person));
            all.Expand(new Vector3(20f, 0f, 20f)); // 10 m around the people keeps the frames over the forest
            return Rect.MinMaxRect(all.min.x, all.min.z, all.max.x, all.max.z);
        }

        private static Bounds Bounds(SearchPerson person)
        {
            Renderer[] renderers = person.GetComponentsInChildren<Renderer>();
            Bounds bounds = renderers[0].bounds;
            foreach (Renderer r in renderers) bounds.Encapsulate(r.bounds);
            return bounds;
        }

        private static float Range(Random random, float min, float max) => min + (float)random.NextDouble() * (max - min);

        private static float[] Values(Vector3 v) => new[] { v.x, v.y, v.z };

        private static string Yaml(string images) =>
            "# Forest test set (ForestTestSetCapture). One class: COCO class 0 is \"person\".\n" +
            $"train: {images}\nval: {images}\nnames:\n  0: person\n";

        private sealed class Rig
        {
            public readonly Transform Drone;
            public readonly Camera Camera;
            public readonly Texture2D Pixels;
            private readonly RenderTexture target;

            public Rig(Transform drone, Camera camera, RenderTexture target, Texture2D pixels)
            {
                Drone = drone;
                Camera = camera;
                this.target = target;
                Pixels = pixels;
            }

            /// <summary>Moves the drone so its camera sits at <paramref name="cameraAt"/> facing <paramref name="yaw"/>.</summary>
            public void Place(Vector3 cameraAt, float yaw)
            {
                Drone.SetPositionAndRotation(Vector3.zero, Quaternion.Euler(0f, yaw, 0f));
                Drone.position = cameraAt - Camera.transform.position;
            }

            public Color32[] Render()
            {
                RenderTexture previous = RenderTexture.active;
                try
                {
                    if (GraphicsSettings.currentRenderPipeline == null) Camera.Render();
                    else RenderPipeline.SubmitRenderRequest(Camera, new RenderPipeline.StandardRequest { destination = target });
                    RenderTexture.active = target;
                    Pixels.ReadPixels(new Rect(0, 0, Width, Height), 0, 0, false);
                    Pixels.Apply(false);
                    return Pixels.GetPixels32();
                }
                finally
                {
                    RenderTexture.active = previous;
                }
            }
        }

        [Serializable] private sealed class Meta { public int seed; public List<FrameEntry> frames; }

        [Serializable]
        private sealed class FrameEntry
        {
            public string name;
            public float[] drone_position;
            public float[] camera_position;
            public float[] camera_rotation;
            public float fov_deg;
            public List<PersonBox> people;
        }

        [Serializable] private sealed class PersonBox { public string id; public bool is_target; public int[] bbox; public int visible_px; }
    }
}
