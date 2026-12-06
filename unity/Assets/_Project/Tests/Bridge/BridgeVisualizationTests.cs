using System.Collections;
using System.Reflection;
using NUnit.Framework;
using UnityEngine;

namespace MavSwarm.Bridge.Tests
{
    public sealed class BridgeVisualizationTests
    {
        [Test]
        public void EventPresentationDoesNotExecuteCommandsAndBoundsItsHistory()
        {
            var root = new GameObject("Visualization test");
            root.SetActive(false);
            var droneRoot = new GameObject("mav-1");
            droneRoot.SetActive(false);
            droneRoot.transform.position = new Vector3(20f, 120f, 180f);
            var camera = droneRoot.AddComponent<Camera>();
            var drone = droneRoot.AddComponent<BridgeDrone>();
            drone.Configure("mav-1", camera);
            try
            {
                var client = root.AddComponent<BridgeClient>();
                client.Configure(new[] { drone }, Vector3.zero, Vector3.one * 200f);
                var view = root.AddComponent<BridgeVisualization>();
                var reply = new BridgeWire.StepReply
                {
                    commands = new[] { new BridgeWire.Command { drone_id = "mav-1", type = "goto", target = new[] { 0f, 0f, 0f }, speed = 4f } },
                    detections = new[] { new BridgeWire.Detection { drone_id = "mav-1", world_position = new[] { 0f, 0f, 0f } } },
                    events = new[]
                    {
                        new BridgeWire.ProtocolEvent { type = "confirm_request", from = "mav-1" },
                        new BridgeWire.ProtocolEvent { type = "propose", from = "mav-1" },
                        new BridgeWire.ProtocolEvent { type = "refuse", from = "mav-1" },
                        new BridgeWire.ProtocolEvent { type = "vote", from = "mav-1", yes = true },
                        new BridgeWire.ProtocolEvent { type = "target_confirmed", votes = 2 },
                        new BridgeWire.ProtocolEvent { type = "false_positive" },
                        new BridgeWire.ProtocolEvent { type = "mission_end" }
                    },
                    mission = new BridgeWire.MissionState { status = "confirming", coverage = 0.42f }
                };
                view.Present(reply);
                var notices = (ICollection)typeof(BridgeVisualization).GetField("notices", BindingFlags.NonPublic | BindingFlags.Instance).GetValue(view);
                Assert.That(notices.Count, Is.EqualTo(7));
                for (int i = 0; i < 50; i++) view.Present(reply);
                Assert.That(notices.Count, Is.EqualTo(8));
                Assert.That(drone.transform.position, Is.EqualTo(new Vector3(20f, 120f, 180f)));
            }
            finally
            {
                Object.DestroyImmediate(root);
                Object.DestroyImmediate(droneRoot);
            }
        }
    }
}
