using UnityEngine;

namespace MavSwarm.Bridge
{
    // Command execution only: destinations and mission decisions always come from Python.
    internal sealed class BridgeCommandState
    {
        internal Vector3 Home { get; }
        internal Vector3 Target { get; private set; }
        internal float Speed { get; private set; }
        private readonly float returnSpeed;

        internal BridgeCommandState(Vector3 home, float returnSpeed)
        {
            Home = Target = home;
            this.returnSpeed = returnSpeed;
        }

        internal bool Apply(string type, Vector3 current, Vector3? target, float speed)
        {
            switch (type)
            {
                case "goto":
                    if (!target.HasValue || !BridgeWire.TryVector(BridgeWire.Values(target.Value), out _) ||
                        !BridgeWire.Finite(speed) || speed <= 0f) return false;
                    Target = target.Value;
                    Speed = speed;
                    return true;
                case "hover":
                    Target = current;
                    Speed = 0f;
                    return true;
                case "return_home":
                    Target = Home;
                    Speed = returnSpeed;
                    return true;
                default: return false;
            }
        }

        internal Vector3 DesiredVelocity(Vector3 position, float seconds)
        {
            if (seconds <= 0f) return Vector3.zero;
            Vector3 delta = Target - position;
            float distance = delta.magnitude;
            if (distance <= 0.0001f || Speed <= 0f) return Vector3.zero;
            return delta / distance * Mathf.Min(Speed, distance / seconds);
        }
    }
}
