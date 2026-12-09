using System.Collections.Generic;
using MavSwarm.Drones;
using UnityEngine;

namespace MavSwarm.Experiments
{
    [DefaultExecutionOrder(-100)]
    public sealed class TreeFlightTrial : MonoBehaviour
    {
        [SerializeField] private ManagerEnjambre swarm;
        [SerializeField] private Vector2 searchArea;
        [SerializeField, Min(0.1f)] private float droneRadius = 1.45f;
        [SerializeField, Min(0.1f)] private float spawnHeight = 12f;
        [SerializeField, Min(0.1f)] private float lookaheadSeconds = 0.75f;

        private const float Clearance = 0.15f;
        private const float SteerHorizon = 0.5f; // a pilot's velocity becomes a goto this many seconds ahead
        private readonly Dictionary<string, Flight> flights = new();
        private readonly HashSet<string> manual = new();
        private readonly RaycastHit[] hits = new RaycastHit[32];
        private readonly Collider[] contacts = new Collider[32];

        private sealed class Flight
        {
            public VisualDron drone;
            public Vector3 home;
            public Vector3 target;
            public Vector3 velocity;
            public float speed;
            public RaycastHit? risk;
            public bool collided;
            public (string type, Vector3? target, float speed)? lastOrder; // from the server, resumed after a pilot
        }

        public IReadOnlyList<VisualDron> Drones => swarm.Drones;
        public Vector2 SearchArea => searchArea;

        public bool Prepare()
        {
            if (!swarm.PrepararDronesExternos(spawnHeight)) return false;
            flights.Clear();
            manual.Clear();
            foreach (VisualDron drone in Drones)
            {
                Vector3 home = drone.transform.position;
                flights.Add(drone.name, new Flight { drone = drone, home = home, target = home });
            }
            return true;
        }

        public bool ApplyCommand(string id, string type, Vector3? target, float speed)
        {
            if (string.IsNullOrEmpty(id) || !flights.TryGetValue(id, out Flight flight)) return false;
            flight.lastOrder = (type, target, speed);
            if (manual.Contains(id)) return true; // a pilot has this drone: resume the order on release
            switch (type)
            {
                case "goto" when target.HasValue && float.IsFinite(speed) && speed > 0f:
                    flight.target = target.Value;
                    flight.speed = speed;
                    break;
                case "hover":
                    flight.target = flight.drone.transform.position;
                    flight.speed = 0f;
                    break;
                case "return_home":
                    flight.target = flight.home;
                    flight.speed = 4f;
                    break;
                default:
                    return false;
            }

            flight.drone.ActualizarDatos(flight.target, flight.drone.Estado);
            return true;
        }

        public void SetBeacon(string id, string state, Vector3? person)
        {
            if (string.IsNullOrEmpty(id) || !flights.TryGetValue(id, out Flight flight)) return;
            flight.drone.ActualizarDatos(flight.target, state);
            flight.drone.Enfocar(person);
        }

        public Vector3 Velocity(string id) => flights[id].velocity;
        public bool Collided(string id) => flights[id].collided;

        public void BeginMission(string id)
        {
            Flight flight = flights[id];
            flight.home = flight.target = flight.drone.transform.position;
            flight.velocity = Vector3.zero;
            flight.speed = 0f;
            flight.risk = null;
            flight.collided = false;
            flight.lastOrder = null;
            SetBeacon(id, "patrullando", null);
        }

        public bool TryGetCollisionRisk(string id, out RaycastHit obstacle)
        {
            obstacle = default;
            if (string.IsNullOrEmpty(id) || !flights.TryGetValue(id, out Flight flight) || !flight.risk.HasValue) return false;
            obstacle = flight.risk.Value;
            return true;
        }

        /// <summary>
        /// Gives a drone to a pilot, who steers it with <see cref="Steer"/>, or back to the server: the drone
        /// resumes the server's last order (holds position if there was none).
        /// </summary>
        public void SetManual(string id, bool on)
        {
            if (string.IsNullOrEmpty(id) || !flights.TryGetValue(id, out Flight flight)) return;
            flight.target = flight.drone.transform.position;
            flight.speed = 0f;
            flight.drone.ActualizarDatos(flight.target, flight.drone.Estado);
            if (on)
            {
                manual.Add(id);
                return;
            }

            manual.Remove(id);
            flight.drone.RumboManual = null;
            if (flight.lastOrder is { } order) ApplyCommand(id, order.type, order.target, order.speed);
        }

        /// <summary>Pilot input: world velocity (m/s) and heading. Same collision brake as server commands.</summary>
        public void Steer(string id, Vector3 velocity, Vector3 heading)
        {
            if (!manual.Contains(id) || !flights.TryGetValue(id, out Flight flight)) return;
            flight.target = flight.drone.transform.position + velocity * SteerHorizon;
            flight.speed = velocity.magnitude;
            flight.drone.ActualizarDatos(flight.target, flight.drone.Estado);
            flight.drone.RumboManual = heading;
        }

        private void LateUpdate()
        {
            if (Time.deltaTime <= 0f) return;
            foreach (Flight flight in flights.Values) Move(flight, Time.deltaTime);
        }

        private void Move(Flight flight, float seconds)
        {
            Transform pilot = flight.drone.transform;
            Vector3 start = pilot.position;
            Vector3 displacement = flight.target - start;
            float remaining = displacement.magnitude;
            float step = Mathf.Min(remaining, flight.speed * seconds);
            flight.collided = HasContact(pilot);
            flight.velocity = Vector3.zero;
            RaycastHit? previous = flight.risk;
            flight.risk = null;
            if (step <= 0f) return;

            Vector3 direction = displacement / remaining;
            float lookahead = Mathf.Min(remaining, flight.speed * Mathf.Max(seconds, lookaheadSeconds)) + Clearance;
            if (FindObstacle(pilot, direction, lookahead, out RaycastHit obstacle))
            {
                flight.risk = obstacle;
                if (!previous.HasValue || previous.Value.collider != obstacle.collider)
                    Debug.Log($"{flight.drone.name} blocked by {obstacle.collider.name} at {obstacle.distance:F2} m; waiting for a command.", this);
                return;
            }

            if (flight.collided) return;
            pilot.position = start + direction * step;
            flight.velocity = (pilot.position - start) / seconds;
        }

        private bool HasContact(Transform pilot)
        {
            int count = Physics.OverlapSphereNonAlloc(pilot.position, droneRadius, contacts, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore);
            Collider[] results = count == contacts.Length
                ? Physics.OverlapSphere(pilot.position, droneRadius, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore)
                : contacts;
            if (results != contacts) count = results.Length;
            for (int i = 0; i < count; i++)
                if (!results[i].transform.IsChildOf(pilot)) return true;
            return false;
        }

        private bool FindObstacle(Transform pilot, Vector3 direction, float distance, out RaycastHit obstacle)
        {
            int count = Physics.SphereCastNonAlloc(pilot.position, droneRadius, direction, hits, distance, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore);
            RaycastHit[] results = count == hits.Length
                ? Physics.SphereCastAll(pilot.position, droneRadius, direction, distance, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore)
                : hits;
            if (results != hits) count = results.Length;
            obstacle = default;
            float closest = float.PositiveInfinity;
            for (int i = 0; i < count; i++)
            {
                RaycastHit hit = results[i];
                if (hit.distance >= closest || hit.collider.transform.IsChildOf(pilot)) continue;
                closest = hit.distance;
                obstacle = hit;
            }
            return obstacle.collider != null;
        }
    }
}
