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
        private IBridgeFlightControl flightControl;

        public string Id => droneId;
        public Camera DroneCamera => droneCamera;
        public Vector3 Velocity => flightControl?.Velocity ?? (body == null ? Vector3.zero : body.linearVelocity);
        public bool Collided => flightControl?.Collided ?? collided;

        public void Configure(string id, Camera camera)
        {
            droneId = id;
            droneCamera = camera;
        }

        public void UseExternalFlightControl(IBridgeFlightControl controller)
        {
            flightControl = controller ?? throw new System.ArgumentNullException(nameof(controller));
            Rigidbody rigidbody = GetComponent<Rigidbody>();
            rigidbody.isKinematic = true;
            rigidbody.interpolation = RigidbodyInterpolation.None;
        }

        private void Awake()
        {
            body = GetComponent<Rigidbody>();
            body.useGravity = false;
            body.constraints |= RigidbodyConstraints.FreezeRotation;
            body.interpolation = flightControl == null ? RigidbodyInterpolation.Interpolate : RigidbodyInterpolation.None;
        }

        internal bool Apply(BridgeWire.Command message)
        {
            Vector3? target = BridgeWire.TryVector(message.target, out var value) ? value : (Vector3?)null;
            if (flightControl != null) return flightControl.Apply(message.type, target, message.speed);
            if (command == null || body.isKinematic) return false;
            return command.Apply(message.type, body.position, target, message.speed);
        }

        internal void BeginMission()
        {
            if (flightControl != null)
            {
                flightControl.BeginMission();
                return;
            }
            command = new BridgeCommandState(body.position, returnHomeSpeed);
            body.linearVelocity = Vector3.zero;
            collided = false;
        }

        private void FixedUpdate()
        {
            if (flightControl == null && command != null && !body.isKinematic)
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
                collided = Collided,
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
