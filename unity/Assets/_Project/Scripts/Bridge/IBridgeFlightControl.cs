using UnityEngine;

namespace MavSwarm.Bridge
{
    public interface IBridgeFlightControl
    {
        Vector3 Velocity { get; }
        bool Collided { get; }
        void BeginMission();
        bool Apply(string type, Vector3? target, float speed);
    }
}
