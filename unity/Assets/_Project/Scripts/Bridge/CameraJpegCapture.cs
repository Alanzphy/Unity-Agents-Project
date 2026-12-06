using System;
using UnityEngine;
using UnityEngine.Rendering;

namespace MavSwarm.Bridge
{
    public sealed class CameraJpegCapture : MonoBehaviour
    {
        public const int Width = 640;
        public const int Height = 480;
        [SerializeField, Range(1, 100)] private int jpegQuality = 75;
        private RenderTexture renderTarget;
        private Texture2D snapshot;

        public string Capture(Camera camera)
        {
            if (camera == null || camera.orthographic)
                throw new ArgumentException("JPEG capture requires a perspective drone camera.");
            if (renderTarget == null)
            {
                renderTarget = new RenderTexture(Width, Height, 24) { name = "Drone JPEG target" };
                renderTarget.Create();
                snapshot = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            }
            RenderTexture previousTarget = camera.targetTexture;
            RenderTexture previousActive = RenderTexture.active;
            float previousAspect = camera.aspect;
            try
            {
                camera.aspect = (float)Width / Height;
                camera.targetTexture = renderTarget;
                if (GraphicsSettings.currentRenderPipeline == null) camera.Render();
                else
                {
                    var request = new RenderPipeline.StandardRequest { destination = renderTarget };
                    if (!RenderPipeline.SupportsRenderRequest(camera, request))
                        throw new InvalidOperationException("The render pipeline does not support standard camera capture.");
                    RenderPipeline.SubmitRenderRequest(camera, request);
                }
                RenderTexture.active = renderTarget;
                snapshot.ReadPixels(new Rect(0, 0, Width, Height), 0, 0, false);
                return Convert.ToBase64String(snapshot.EncodeToJPG(jpegQuality));
            }
            finally
            {
                camera.targetTexture = previousTarget;
                camera.aspect = previousAspect;
                RenderTexture.active = previousActive;
            }
        }

        private void OnDisable()
        {
            if (renderTarget != null)
            {
                renderTarget.Release();
                if (Application.isPlaying) Destroy(renderTarget);
                else DestroyImmediate(renderTarget);
                renderTarget = null;
            }
            if (snapshot != null)
            {
                if (Application.isPlaying) Destroy(snapshot);
                else DestroyImmediate(snapshot);
                snapshot = null;
            }
        }
    }
}
