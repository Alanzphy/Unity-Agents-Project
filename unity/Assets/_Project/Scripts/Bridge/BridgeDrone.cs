using UnityEngine;

namespace MavSwarm.Bridge
{
    public sealed class BridgeDrone : MonoBehaviour
    {
        [SerializeField] private string droneId = "mav-1";
        [SerializeField] private Camera droneCamera;
        [SerializeField, Range(0f, 1f)] private float battery = 1f;
        private Vector3 previousPosition;
        private Vector3 velocity;
        private bool collided;

        public string Id => droneId;
        public Camera DroneCamera => droneCamera;
        public Vector3 Velocity => velocity;
        public bool Collided => collided;

        public void Configure(string id, Camera camera)
        {
            droneId = id;
            droneCamera = camera;
        }

        internal void BeginMission()
        {
            previousPosition = transform.position;
            velocity = Vector3.zero;
            collided = false;
        }

        private void FixedUpdate()
        {
            Vector3 position = transform.position;
            velocity = (position - previousPosition) / Time.fixedDeltaTime;
            previousPosition = position;
        }

        private void OnCollisionEnter(Collision collision) => collided = true;

        internal BridgeWire.DroneState CaptureState()
        {
            Transform pose = droneCamera.transform;
            Quaternion rotation = pose.rotation;
            return new BridgeWire.DroneState
            {
                id = droneId,
                position = BridgeWire.Values(transform.position),
                velocity = BridgeWire.Values(velocity),
                battery = battery,
                collided = collided,
                camera = new BridgeWire.CameraState
                {
                    fov_deg = droneCamera.fieldOfView,
                    position = BridgeWire.Values(pose.position),
                    rotation = new[] { rotation.x, rotation.y, rotation.z, rotation.w }
                }
            };
        }
    }
}
