using MavSwarm.Bridge;
using MavSwarm.Drones;
using UnityEngine;

namespace MavSwarm.Experiments
{
    public sealed class AgentPyFlightClient : MonoBehaviour
    {
        [SerializeField] private TreeFlightTrial flight;
        [SerializeField] private string server = "http://127.0.0.1:8000";
        [SerializeField] private string description = "Person in the forest";
        [SerializeField, Min(0.1f)] private float tickInterval = 0.5f;
        [SerializeField, Min(1f)] private float timeLimit = 300f;
        [SerializeField] private float floorOffset = -5f;
        [SerializeField, Min(1f)] private float ceiling = 37f;

        private BridgeClient bridge;
        private string confirmingDrone;
        private bool started;

        private void Start()
        {
            started = true;
            Connect();
        }

        private void OnEnable()
        {
            if (started) Connect();
        }

        private void Connect()
        {
            if (flight == null || !flight.Prepare())
            {
                Debug.LogError("The forest scene requires the External flight source on the swarm manager.", this);
                return;
            }

            var fleet = new BridgeDrone[flight.Drones.Count];
            for (int i = 0; i < fleet.Length; i++)
            {
                VisualDron drone = flight.Drones[i];
                if (!drone.TryGetComponent(out BridgeDrone endpoint)) endpoint = drone.gameObject.AddComponent<BridgeDrone>();
                endpoint.Configure(drone.name, drone.Camara);
                endpoint.UseExternalFlightControl(new ForestFlight(flight, drone.name));
                fleet[i] = endpoint;
            }

            if (!TryGetComponent(out ForestTeleop teleop)) teleop = gameObject.AddComponent<ForestTeleop>();
            teleop.Configure(flight, Camera.main);

            if (bridge == null)
            {
                bridge = gameObject.AddComponent<BridgeClient>();
                gameObject.AddComponent<BridgeVisualization>(); // HUD on the overview (Display 1)
            }
            Vector3 origin = flight.transform.position;
            bridge.Configure(fleet, origin + Vector3.up * floorOffset,
                origin + new Vector3(flight.SearchArea.x, ceiling, flight.SearchArea.y));
            bridge.ConfigureConnection(server, description, tickInterval, timeLimit);
            bridge.ProtocolEventReceived += OnProtocolEvent;
            bridge.enabled = true;
        }

        private void OnDisable()
        {
            if (bridge == null) return;
            bridge.ProtocolEventReceived -= OnProtocolEvent;
            bridge.enabled = false;
            confirmingDrone = null;
            foreach (VisualDron drone in flight.Drones) flight.ApplyCommand(drone.name, "hover", null, 0f);
        }

        private void OnProtocolEvent(string type, string from, Vector3? position)
        {
            switch (type)
            {
                case "confirm_request":
                    confirmingDrone = from;
                    flight.SetBeacon(confirmingDrone, "duda", position);
                    break;
                case "target_confirmed":
                    flight.SetBeacon(confirmingDrone, "confirmado", position);
                    break;
                case "false_positive":
                    flight.SetBeacon(confirmingDrone, "patrullando", null);
                    confirmingDrone = null;
                    break;
            }
        }

        private sealed class ForestFlight : IBridgeFlightControl
        {
            private readonly TreeFlightTrial flight;
            private readonly string id;

            internal ForestFlight(TreeFlightTrial flight, string id)
            {
                this.flight = flight;
                this.id = id;
            }

            public Vector3 Velocity => flight.Velocity(id);
            public bool Collided => flight.Collided(id);
            public void BeginMission() => flight.BeginMission(id);
            public bool Apply(string type, Vector3? target, float speed) => flight.ApplyCommand(id, type, target, speed);
        }
    }
}
