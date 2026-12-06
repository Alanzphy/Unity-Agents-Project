using NUnit.Framework;
using UnityEngine;

namespace MavSwarm.Bridge.Tests
{
    public sealed class BridgeVisualizationTests
    {
        [TestCase("confirm_request")]
        [TestCase("propose")]
        [TestCase("refuse")]
        [TestCase("vote")]
        [TestCase("target_confirmed")]
        [TestCase("false_positive")]
        [TestCase("mission_end")]
        public void EveryContractEventHasAnExplicitVisibleStyle(string type) =>
            Assert.That(BridgeVisualization.EventColor(type), Is.Not.EqualTo(Color.gray));
    }
}
