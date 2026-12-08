using NUnit.Framework;
using UnityEngine;

namespace MavSwarm.Bridge.Tests
{
    public sealed class BridgeCommandTests
    {
        [Test]
        public void GotoUsesWorldTargetAndSpeedWithoutOvershoot()
        {
            var state = new BridgeCommandState(new Vector3(20f, 120f, 180f), 4f);
            Assert.That(state.Apply("goto", state.Home, new Vector3(20f, 145f, 180f), 5f), Is.True);
            Assert.That(state.DesiredVelocity(state.Home, 0.5f).y, Is.EqualTo(5f));
            Assert.That(state.DesiredVelocity(new Vector3(20f, 144f, 180f), 0.5f).y, Is.EqualTo(2f));
            Assert.That(state.DesiredVelocity(state.Target, 0.5f), Is.EqualTo(Vector3.zero));
        }

        [Test]
        public void HoverStopsAndReturnHomeUsesMissionStart()
        {
            var state = new BridgeCommandState(new Vector3(20f, 120f, 180f), 4f);
            var current = new Vector3(30f, 145f, 180f);
            Assert.That(state.Apply("hover", current, null, 0f), Is.True);
            Assert.That(state.Target, Is.EqualTo(current));
            Assert.That(state.DesiredVelocity(current, 0.5f), Is.EqualTo(Vector3.zero));
            Assert.That(state.Apply("return_home", current, null, 0f), Is.True);
            Assert.That(state.Target, Is.EqualTo(state.Home));
            Assert.That(state.Speed, Is.EqualTo(4f));
        }

        [Test]
        public void InvalidCommandsKeepTheLastValidCommand()
        {
            var state = new BridgeCommandState(Vector3.zero, 4f);
            var target = new Vector3(10f, 10f, 10f);
            state.Apply("goto", Vector3.zero, target, 4f);
            Assert.That(state.Apply("goto", Vector3.zero, null, 4f), Is.False);
            Assert.That(state.Apply("goto", Vector3.zero, target, float.NaN), Is.False);
            Assert.That(state.Apply("goto", Vector3.zero, target, -1f), Is.False);
            Assert.That(state.Apply("future", Vector3.zero, null, 0f), Is.False);
            Assert.That(state.Target, Is.EqualTo(target));
            Assert.That(state.Speed, Is.EqualTo(4f));
            Assert.That(state.DesiredVelocity(Vector3.zero, 0f), Is.EqualTo(Vector3.zero));
        }
    }
}
