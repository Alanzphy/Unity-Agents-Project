using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using NUnit.Framework;
using UnityEditor.TestTools;
using UnityEngine;
using UnityEngine.TestTools;

namespace MavSwarm.Bridge.Tests
{
    public sealed class BridgeHttpTests
    {
        [UnityTest]
        public IEnumerator RetryAndStaleReplyKeepFlightAndTimeoutAppliesHover()
        {
            yield return new EnterPlayMode();
            // Entering Play Mode reloads the domain. Closure objects created before that yield are
            // not serialized and come back null, so the scenario starts in its own enumerator.
            yield return Scenario();
        }

        private static IEnumerator Scenario()
        {
            using var server = new ReplyServer();
            var root = new GameObject("HTTP test");
            root.SetActive(false);
            var droneRoot = new GameObject("mav-1");
            droneRoot.transform.position = new Vector3(0f, 5f, 0f);
            var camera = droneRoot.AddComponent<Camera>();
            camera.enabled = false;
            var drone = droneRoot.AddComponent<BridgeDrone>();
            drone.Configure("mav-1", camera);
            var client = root.AddComponent<BridgeClient>();
            client.Configure(new[] { drone }, new Vector3(-30f, 0f, -30f), new Vector3(30f, 30f, 30f));
            var urlField = typeof(BridgeClient).GetField("serverUrl", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
            urlField.SetValue(client, server.Url);
            var ticks = new List<int>();
            client.ReplyReceived += reply => ticks.Add(reply.tick);
            // Faults are expected warnings from the real UnityWebRequest path.
            LogAssert.Expect(LogType.Warning, new Regex("/step: HTTP 500"));
            LogAssert.Expect(LogType.Warning, new Regex("mismatched tick"));
            try
            {
                root.SetActive(true);
                float deadline = Time.realtimeSinceStartup + 15f;
                while (!ticks.Contains(4) && Time.realtimeSinceStartup < deadline) yield return null;
                Assert.That(ticks, Is.EqualTo(new[] { 0, 3, 4 }));
                Assert.That(server.MissionCount, Is.EqualTo(1));
                var requests = server.Requests.ToArray();
                Assert.That(requests.Length, Is.EqualTo(5));
                var first = JsonUtility.FromJson<BridgeWire.StepRequest>(requests[0]);
                var afterFailure = JsonUtility.FromJson<BridgeWire.StepRequest>(requests[3]);
                Assert.That(first.tick, Is.EqualTo(0));
                Assert.That(afterFailure.tick, Is.EqualTo(3));
                Assert.That(afterFailure.sim_time, Is.GreaterThan(first.sim_time));
                Assert.That(afterFailure.drones[0].position[0], Is.GreaterThan(first.drones[0].position[0]));
                Assert.That(first.drones[0].camera.image_jpeg_b64, Is.Not.Empty);
                var stoppedAt = drone.transform.position;
                yield return new WaitForSeconds(0.7f);
                Assert.That(server.Requests.Count, Is.EqualTo(5));
                Assert.That(Vector3.Distance(drone.transform.position, stoppedAt), Is.LessThan(0.15f));
            }
            finally
            {
                UnityEngine.Object.Destroy(root);
                UnityEngine.Object.Destroy(droneRoot);
            }
        }

        [UnityTearDown]
        public IEnumerator LeavePlayMode()
        {
            if (Application.isPlaying) yield return new ExitPlayMode();
        }

        private sealed class ReplyServer : IDisposable
        {
            private readonly HttpListener listener = new HttpListener();
            internal readonly ConcurrentQueue<string> Requests = new ConcurrentQueue<string>();
            internal int MissionCount;
            internal string Url { get; }

            internal ReplyServer()
            {
                var portProbe = new TcpListener(IPAddress.Loopback, 0);
                portProbe.Start();
                int port = ((IPEndPoint)portProbe.LocalEndpoint).Port;
                portProbe.Stop();
                Url = $"http://127.0.0.1:{port}";
                listener.Prefixes.Add(Url + "/");
                listener.Start();
                _ = Task.Run(Serve);
            }

            private void Serve()
            {
                try
                {
                    while (listener.IsListening)
                    {
                        var context = listener.GetContext();
                        string body;
                        using (var reader = new StreamReader(context.Request.InputStream)) body = reader.ReadToEnd();
                        string reply;
                        if (context.Request.Url.AbsolutePath == "/mission")
                        {
                            MissionCount++;
                            reply = "{\"mission_id\":\"m-http-test\",\"zones\":[]}";
                        }
                        else
                        {
                            Requests.Enqueue(body);
                            int tick = int.Parse(Regex.Match(body, "\\\"tick\\\"\\s*:\\s*(\\d+)").Groups[1].Value);
                            if (tick == 1)
                            {
                                context.Response.StatusCode = 500;
                                reply = "{\"detail\":\"scripted server failure\"}";
                            }
                            else
                            {
                                int replyTick = tick == 2 ? 999 : tick;
                                string commands = tick == 0 ? "[{\"drone_id\":\"mav-1\",\"type\":\"goto\",\"target\":[10,5,0],\"speed\":4}]" :
                                    tick == 2 || tick == 4 ? "[{\"drone_id\":\"mav-1\",\"type\":\"hover\"}]" : "[]";
                                string status = tick >= 4 ? "timeout" : "searching";
                                reply = $"{{\"tick\":{replyTick},\"commands\":{commands},\"detections\":[],\"events\":[],\"mission\":{{\"status\":\"{status}\",\"coverage\":0,\"collisions\":0}}}}";
                            }
                        }
                        byte[] bytes = Encoding.UTF8.GetBytes(reply);
                        context.Response.ContentType = "application/json";
                        context.Response.ContentLength64 = bytes.Length;
                        context.Response.OutputStream.Write(bytes, 0, bytes.Length);
                        context.Response.Close();
                    }
                }
                catch (HttpListenerException) { }
                catch (ObjectDisposedException) { }
            }

            public void Dispose() => listener.Close();
        }
    }
}
