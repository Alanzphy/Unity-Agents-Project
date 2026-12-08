using NUnit.Framework;
using UnityEngine;

namespace MavSwarm.Bridge.Tests
{
    public sealed class BridgeProtocolTests
    {
        [TestCase(409, true)]
        [TestCase(422, true)]
        [TestCase(500, false)]
        [TestCase(0, false)]
        public void ErrorPolicyPreservesRetryableFailures(long code, bool stop) =>
            Assert.That(BridgeWire.MustStop(code), Is.EqualTo(stop));

        [Test]
        public void ParsesTheDocumentedReplyAndIgnoresUnknownFields()
        {
            const string json = "{\"tick\":42,\"commands\":[{\"drone_id\":\"mav-1\",\"type\":\"hover\"}]," +
                "\"detections\":[{\"drone_id\":\"mav-2\",\"bbox\":[312,140,380,300],\"confidence\":0.62," +
                "\"match_score\":0.71,\"world_position\":[14.1,0,41.7]}]," +
                "\"events\":[{\"type\":\"vote\",\"from\":\"mav-3\",\"yes\":true,\"confidence\":0.81}]," +
                "\"mission\":{\"status\":\"confirming\",\"coverage\":0.42,\"collisions\":0},\"future\":true}";
            var reply = JsonUtility.FromJson<BridgeWire.StepReply>(json);
            Assert.That(BridgeWire.ValidReply(reply, 42), Is.True);
            Assert.That(BridgeWire.ValidReply(reply, 41), Is.False);
            Assert.That(reply.events[0].from, Is.EqualTo("mav-3"));
            Assert.That(reply.detections[0].bbox, Is.EqualTo(new[] { 312, 140, 380, 300 }));
        }

        [Test]
        public void RejectsMissingCollectionsAndInvalidMissionState()
        {
            Assert.That(BridgeWire.ValidReply(new BridgeWire.StepReply(), 0), Is.False);
            var reply = new BridgeWire.StepReply
            {
                commands = new BridgeWire.Command[0], detections = new BridgeWire.Detection[0],
                events = new BridgeWire.ProtocolEvent[0],
                mission = new BridgeWire.MissionState { status = "searching", coverage = float.NaN }
            };
            Assert.That(BridgeWire.ValidReply(reply, 0), Is.False);
            reply.mission.coverage = 0.5f;
            Assert.That(BridgeWire.ValidReply(reply, 0), Is.True);
        }

        [Test]
        public void VectorsRequireThreeFiniteWorldCoordinates()
        {
            Assert.That(BridgeWire.TryVector(new[] { 20f, 145f, 180f }, out var position), Is.True);
            Assert.That(position.y, Is.EqualTo(145f));
            Assert.That(BridgeWire.TryVector(new[] { 1f, 2f }, out _), Is.False);
            Assert.That(BridgeWire.TryVector(new[] { float.NaN, 0f, 0f }, out _), Is.False);
        }
    }
}
