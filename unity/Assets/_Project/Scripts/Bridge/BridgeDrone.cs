using UnityEngine;

namespace MavSwarm.Bridge
{
    [RequireComponent(typeof(Rigidbody))]
    public sealed class BridgeDrone : MonoBehaviour
    {
        [SerializeField] private string droneId = "mav-1";
        [SerializeField] private Camera droneCamera;
        [SerializeField, Range(0f, 1f)] private float battery = 1f;
        [SerializeField, Min(0.01f)] private float returnHomeSpeed = 4f;
        private Rigidbody body;
        private BridgeCommandState command;
        private bool collided;
        private CameraJpegCapture capture;

        public string Id => droneId;
        public Camera DroneCamera => droneCamera;
        public Vector3 Velocity => body == null ? Vector3.zero : body.linearVelocity;
        public bool Collided => collided;

        public void Configure(string id, Camera camera)
        {
            droneId = id;
            droneCamera = camera;
        }

        private void Awake()
        {
            body = GetComponent<Rigidbody>();
            body.useGravity = false;
            body.constraints |= RigidbodyConstraints.FreezeRotation;
            body.interpolation = RigidbodyInterpolation.Interpolate;
        }

        internal bool Apply(BridgeWire.Command message)
        {
            if (command == null || body.isKinematic) return false;
            Vector3? target = BridgeWire.TryVector(message.target, out var value) ? value : (Vector3?)null;
            return command.Apply(message.type, body.position, target, message.speed);
        }

        internal void BeginMission()
        {
            command = new BridgeCommandState(body.position, returnHomeSpeed);
            body.linearVelocity = Vector3.zero;
            collided = false;
        }

        private void FixedUpdate()
        {
            if (command != null && !body.isKinematic)
                body.linearVelocity = command.DesiredVelocity(body.position, Time.fixedDeltaTime);
        }

        private void OnCollisionEnter(Collision collision) => collided = true;

        internal BridgeWire.DroneState CaptureState()
        {
            if (capture == null) capture = GetComponent<CameraJpegCapture>();
            if (capture == null) capture = gameObject.AddComponent<CameraJpegCapture>();
            string jpeg = capture.Capture(droneCamera);
            Transform pose = droneCamera.transform;
            Quaternion rotation = pose.rotation;
            return new BridgeWire.DroneState
            {
                id = droneId,
                position = BridgeWire.Values(transform.position),
                velocity = BridgeWire.Values(Velocity),
                battery = battery,
                collided = collided,
                camera = new BridgeWire.CameraState
                {
                    image_jpeg_b64 = jpeg,
                    fov_deg = droneCamera.fieldOfView,
                    position = BridgeWire.Values(pose.position),
                    rotation = new[] { rotation.x, rotation.y, rotation.z, rotation.w }
                }
            };
        }
    }
}
