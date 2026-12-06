using System;
using NUnit.Framework;
using UnityEngine;

namespace MavSwarm.Bridge.Tests
{
    public sealed class CameraJpegTests
    {
        [Test]
        public void CaptureProduces640By480JpegAndRestoresCameraState()
        {
            var root = new GameObject("Capture test");
            var camera = root.AddComponent<Camera>();
            camera.enabled = false;
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = Color.red;
            camera.cullingMask = 0;
            camera.aspect = 2f;
            var original = new RenderTexture(16, 16, 0);
            camera.targetTexture = original;
            var active = RenderTexture.active;
            var decoded = new Texture2D(2, 2);
            try
            {
                var capture = root.AddComponent<CameraJpegCapture>();
                byte[] bytes = Convert.FromBase64String(capture.Capture(camera));
                Assert.That(bytes[0], Is.EqualTo(0xff));
                Assert.That(bytes[1], Is.EqualTo(0xd8));
                Assert.That(decoded.LoadImage(bytes), Is.True);
                Assert.That(decoded.width, Is.EqualTo(640));
                Assert.That(decoded.height, Is.EqualTo(480));
                Color pixel = decoded.GetPixel(320, 240);
                Assert.That(pixel.r, Is.GreaterThan(pixel.g + 0.5f));
                Assert.That(camera.targetTexture, Is.SameAs(original));
                Assert.That(RenderTexture.active, Is.SameAs(active));
                Assert.That(camera.aspect, Is.EqualTo(2f));
                Assert.That(capture.Capture(camera), Is.Not.Empty);
            }
            finally
            {
                camera.targetTexture = null;
                UnityEngine.Object.DestroyImmediate(root);
                UnityEngine.Object.DestroyImmediate(original);
                UnityEngine.Object.DestroyImmediate(decoded);
            }
        }
    }
}
