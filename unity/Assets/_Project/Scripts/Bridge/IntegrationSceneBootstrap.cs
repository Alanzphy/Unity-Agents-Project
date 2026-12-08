using UnityEngine;

namespace MavSwarm.Bridge
{
    // A self-contained test rig; it never discovers or changes the forest scene.
    public sealed class IntegrationSceneBootstrap : MonoBehaviour
    {
        [SerializeField] private TextAsset protocolFixture;
        private Material groundMaterial;
        private Material droneMaterial;

        private void Awake()
        {
            groundMaterial = MakeMaterial(new Color(0.16f, 0.24f, 0.18f));
            droneMaterial = MakeMaterial(new Color(0.15f, 0.7f, 0.95f));
            var ground = GameObject.CreatePrimitive(PrimitiveType.Plane);
            ground.name = "Integration ground";
            ground.transform.SetParent(transform, false);
            ground.transform.localScale = new Vector3(6f, 1f, 6f);
            ground.GetComponent<Renderer>().sharedMaterial = groundMaterial;

            var sun = Child("Integration light").AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.intensity = 1.5f;
            sun.transform.rotation = Quaternion.Euler(50f, -30f, 0f);

            Camera overview = Child("Overview").AddComponent<Camera>();
            overview.tag = "MainCamera";
            overview.transform.position = new Vector3(55f, 55f, -65f);
            overview.transform.LookAt(new Vector3(0f, 12f, 0f));
            overview.clearFlags = CameraClearFlags.SolidColor;
            overview.backgroundColor = new Color(0.06f, 0.09f, 0.14f);
            overview.farClipPlane = 300f;

            var fleet = new BridgeDrone[3];
            for (int i = 0; i < fleet.Length; i++)
            {
                var drone = GameObject.CreatePrimitive(PrimitiveType.Cube);
                drone.SetActive(false);
                drone.name = $"mav-{i + 1}";
                drone.transform.SetParent(transform, false);
                drone.transform.position = new Vector3(-20f + i * 20f, 5f, -20f);
                drone.GetComponent<Renderer>().sharedMaterial = droneMaterial;
                var cameraRoot = new GameObject("Drone camera");
                cameraRoot.transform.SetParent(drone.transform, false);
                cameraRoot.transform.localPosition = new Vector3(0f, -0.6f, 0f);
                cameraRoot.transform.localRotation = Quaternion.Euler(70f, 0f, 0f);
                Camera camera = cameraRoot.AddComponent<Camera>();
                camera.enabled = false; // Explicit capture does not need a display camera.
                camera.fieldOfView = 60f;
                camera.farClipPlane = 200f;
                camera.clearFlags = CameraClearFlags.SolidColor;
                camera.backgroundColor = Color.black;
                fleet[i] = drone.AddComponent<BridgeDrone>();
                fleet[i].Configure(drone.name, camera);
                var body = drone.GetComponent<Rigidbody>();
                body.collisionDetectionMode = CollisionDetectionMode.ContinuousDynamic;
                drone.SetActive(true);
            }

            GameObject service = Child("HTTP bridge");
            service.SetActive(false);
            var client = service.AddComponent<BridgeClient>();
            client.Configure(fleet, new Vector3(-30f, 0f, -30f), new Vector3(30f, 30f, 30f));
            service.AddComponent<BridgeVisualization>().Configure(overview, protocolFixture);
            service.SetActive(true);
        }

        private GameObject Child(string childName)
        {
            var child = new GameObject(childName);
            child.transform.SetParent(transform, false);
            return child;
        }

        private static Material MakeMaterial(Color color)
        {
            Shader shader = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
            var material = new Material(shader);
            material.color = color;
            return material;
        }

        private void OnDestroy()
        {
            if (groundMaterial != null) Destroy(groundMaterial);
            if (droneMaterial != null) Destroy(droneMaterial);
        }
    }
}
