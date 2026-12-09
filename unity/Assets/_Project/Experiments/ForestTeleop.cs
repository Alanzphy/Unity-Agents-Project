using System.Text;
using MavSwarm.Bridge;
using MavSwarm.Drones;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.Controls;
using UnityEngine.Rendering;

namespace MavSwarm.Experiments
{
    /// <summary>
    /// Manual control of one forest drone with a gamepad (mode 2) or the keyboard. While a drone is piloted,
    /// its server commands are ignored; it keeps sending frames and telemetry, and the collision brake stays on.
    /// The overview follows it from behind with its onboard camera in a corner.
    /// </summary>
    public sealed class ForestTeleop : MonoBehaviour
    {
        private const float MaxSpeed = 6f;
        private const float ClimbSpeed = 3f;
        private const float TurnSpeed = 90f;
        private const float ChaseSharpness = 5f;
        private const int PipWidth = 384;
        private const int PipHeight = 288;
        private static readonly Vector3 ChaseOffset = new Vector3(0f, 6f, -9f);
        private static readonly Vector3 ChaseAim = new Vector3(0f, -6f, 8f); // about 35 degrees down, ahead of the drone

        private TreeFlightTrial flight;
        private Camera overview;
        private VisualDron piloted;
        private int selected;
        private float heading;
        private bool showHelp;
        private bool usePad; // the pad took control, so its sticks steer
        private Vector3 savedPosition;
        private Quaternion savedRotation;
        private RenderTexture pip;
        private GUIStyle text;

        public void Configure(TreeFlightTrial trial, Camera overviewCamera)
        {
            flight = trial;
            overview = overviewCamera;
        }

        private void Update()
        {
            if (flight == null || flight.Drones.Count == 0) return;
            Gamepad pad = Gamepad.current;
            Keyboard keys = Keyboard.current;
            if (Pressed(pad?.selectButton, keys?.hKey)) showHelp = !showHelp;
            if (Pressed(pad?.rightShoulder, keys?.nKey)) Select(selected + 1);
            if (Pressed(pad?.leftShoulder, null)) Select(selected - 1);
            bool padTake = pad != null && pad.buttonEast.wasPressedThisFrame;
            if (padTake || (keys != null && keys.tKey.wasPressedThisFrame))
            {
                if (piloted == null)
                {
                    // Sticks steer only when the pad took control, so an idle or drifting pad cannot turn a
                    // keyboard-piloted drone (seen in testing: a connected pad turned it with no key pressed).
                    usePad = padTake;
                    Take();
                }
                else Release();
            }
            if (piloted == null) return;

            // Mode 2: left stick climbs and turns, right stick moves forward/back and sideways.
            Vector2 move = usePad && pad != null ? pad.rightStick.ReadValue() : Vector2.zero;
            Vector2 throttle = usePad && pad != null ? pad.leftStick.ReadValue() : Vector2.zero;
            if (keys != null)
            {
                move += new Vector2(Axis(keys.dKey, keys.aKey), Axis(keys.wKey, keys.sKey));
                throttle += new Vector2(Axis(keys.eKey, keys.qKey), Axis(keys.rKey, keys.fKey));
            }
            move = Vector2.ClampMagnitude(move, 1f);
            heading += Mathf.Clamp(throttle.x, -1f, 1f) * TurnSpeed * Time.deltaTime;
            Quaternion yaw = Quaternion.Euler(0f, heading, 0f);
            Vector3 velocity = yaw * new Vector3(move.x, 0f, move.y) * MaxSpeed +
                Vector3.up * (Mathf.Clamp(throttle.y, -1f, 1f) * ClimbSpeed);
            flight.Steer(piloted.name, velocity, yaw * Vector3.forward);
        }

        private void LateUpdate()
        {
            if (piloted == null) return;
            Quaternion yaw = Quaternion.Euler(0f, heading, 0f);
            Vector3 drone = piloted.transform.position;
            float blend = 1f - Mathf.Exp(-ChaseSharpness * Time.deltaTime);
            Transform view = overview.transform;
            view.position = Vector3.Lerp(view.position, drone + yaw * ChaseOffset, blend);
            view.rotation = Quaternion.Slerp(view.rotation,
                Quaternion.LookRotation(drone + yaw * ChaseAim - view.position), blend);
            RenderOnboard(piloted.Camara);
        }

        private void Select(int index)
        {
            int count = flight.Drones.Count;
            selected = (index % count + count) % count;
            if (piloted == null) return;
            Release();
            Take();
        }

        private void Take()
        {
            piloted = flight.Drones[selected];
            heading = piloted.transform.eulerAngles.y;
            flight.SetManual(piloted.name, true);
            savedPosition = overview.transform.position;
            savedRotation = overview.transform.rotation;
        }

        private void Release()
        {
            flight.SetManual(piloted.name, false); // the next server command takes it back
            piloted = null;
            overview.transform.SetPositionAndRotation(savedPosition, savedRotation);
        }

        private void RenderOnboard(Camera onboard)
        {
            if (pip == null)
            {
                pip = new RenderTexture(PipWidth, PipHeight, 24, RenderTextureFormat.Default, RenderTextureReadWrite.sRGB)
                {
                    name = "Teleop onboard view"
                };
                pip.Create();
            }
            float aspect = onboard.aspect;
            onboard.aspect = (float)PipWidth / PipHeight;
            if (GraphicsSettings.currentRenderPipeline == null)
            {
                RenderTexture target = onboard.targetTexture;
                onboard.targetTexture = pip;
                onboard.Render();
                onboard.targetTexture = target;
            }
            else RenderPipeline.SubmitRenderRequest(onboard, new RenderPipeline.StandardRequest { destination = pip });
            onboard.aspect = aspect;
        }

        private void OnGUI()
        {
            if (flight == null || flight.Drones.Count == 0) return;
            text ??= new GUIStyle(GUI.skin.label) { fontSize = 16, richText = true };
            Gamepad pad = Gamepad.current; // names follow the pad, e.g. A / R / L / - on a Switch Pro Controller
            string east = pad?.buttonEast.displayName ?? "A";
            string right = pad?.rightShoulder.displayName ?? "R";
            string left = pad?.leftShoulder.displayName ?? "L";
            string select = pad?.selectButton.displayName ?? "-";

            string status = piloted != null
                ? $"<b>Piloting {piloted.name}</b> (server orders ignored) · {east} / T: release · {select} / H: controls"
                : $"{east} / T: pilot {flight.Drones[selected].name} · {right} / N: next drone · {select} / H: controls";
            var lines = new StringBuilder(status);
            if (showHelp)
            {
                lines.Append("\n\n<b>Gamepad (mode 2)</b>")
                    .Append("\nLeft stick: up / down and turn")
                    .Append("\nRight stick: forward / back and sideways")
                    .Append($"\n{east}: take / release · {right} / {left}: next / previous drone")
                    .Append("\n\n<b>Keyboard</b>")
                    .Append("\nW / S: forward / back · A / D: sideways")
                    .Append("\nQ / E: turn · R / F: up / down")
                    .Append("\nT: take / release · N: next drone · H: controls");
            }
            GUIContent content = new GUIContent(lines.ToString());
            float width = 470f;
            float height = text.CalcHeight(content, width - 24f) + 16f;
            var box = new Rect(Screen.width - width - 12f, 12f, width, height);
            GUI.Box(box, GUIContent.none);
            GUI.Label(new Rect(box.x + 12f, box.y + 8f, width - 24f, height - 16f), content, text);

            if (piloted != null && pip != null)
            {
                // Above the HUD's vision panel (BridgeVisualization), which takes the bottom-right corner.
                float above = CameraJpegCapture.Height * BridgeVisualization.FrameScale + 24f;
                var corner = new Rect(Screen.width - PipWidth - 12f, Screen.height - PipHeight - above, PipWidth, PipHeight);
                GUI.DrawTexture(corner, pip, ScaleMode.StretchToFill, false);
                GUI.Label(new Rect(corner.x + 8f, corner.y + 4f, PipWidth, 24f), $"{piloted.name} camera", text);
            }
        }

        private void OnDisable()
        {
            if (piloted != null) Release();
            if (pip != null)
            {
                pip.Release();
                Destroy(pip);
                pip = null;
            }
        }

        private static bool Pressed(ButtonControl button, ButtonControl key) =>
            (button != null && button.wasPressedThisFrame) || (key != null && key.wasPressedThisFrame);

        private static float Axis(ButtonControl positive, ButtonControl negative) =>
            (positive.isPressed ? 1f : 0f) - (negative.isPressed ? 1f : 0f);
    }
}
