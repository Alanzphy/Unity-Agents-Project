using System;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

namespace MavSwarm.Drones
{
    public sealed class ManagerEnjambre : MonoBehaviour
    {
        public enum Fuente { PresentacionLocal, WebSocket, Externa }

        [Serializable]
        public sealed class Punto
        {
            public float x;
            public float y;
            public float z;
        }

        [Serializable]
        public sealed class DatosDron
        {
            public string id;
            public float x;
            public float y;
            public float z;
            public string estado;
            public Punto mirar;
        }

        [Serializable]
        public sealed class EstadoEnjambre
        {
            public string espacio;
            public DatosDron[] drones;
            public EnlaceComunicacion[] enlaces;
        }

        [Serializable]
        public sealed class EnlaceComunicacion
        {
            public string origen;
            public string destino;
        }

        [Header("Origen de los datos")]
        [SerializeField] private Fuente fuente;
        [SerializeField] private string urlServidor = "ws://localhost:8767";
        [Header("Escena")]
        [SerializeField] private VisualDron prefabDron;
        [SerializeField] private Material materialEnlace;
        [SerializeField] private Terrain terreno;
        [SerializeField] private Vector2 minimoXZ;
        [SerializeField] private Vector2 maximoXZ;
        [SerializeField] private Transform objetivo;
        [Header("Presentación local")]
        [Range(1, 24)] [SerializeField] private int cantidadDrones = 3;
        [SerializeField] private Vector2 desfaseAvistamiento = new Vector2(3.15f, -1.8f);

        private const float InicioAcercamiento = 12f;
        private const float RevisarIndicio = 18f;
        private const float ConfirmarPersona = 24f;

        private readonly Dictionary<string, VisualDron> dronesActivos = new Dictionary<string, VisualDron>();
        private readonly List<VisualDron> ordenDrones = new List<VisualDron>();
        private readonly HashSet<string> idsRecibidos = new HashSet<string>();
        private readonly List<string> idsAusentes = new List<string>();
        private readonly List<(LineRenderer linea, Transform origen, Transform destino)> lineas = new();
        private CancellationTokenSource cancelacion;
        private bool presentacionLocal;
        private float inicio;

        public int DronesActivos => dronesActivos.Count;
        public IReadOnlyList<VisualDron> Drones => ordenDrones;
        public bool UsaWebSocket => fuente == Fuente.WebSocket;
        public bool Conectado { get; private set; }
        public int CantidadDrones
        {
            get => cantidadDrones;
            set
            {
                cantidadDrones = Mathf.Clamp(value, 1, 24);
                if (presentacionLocal) AjustarCantidadLocal();
            }
        }

        private void OnEnable()
        {
            if (fuente == Fuente.Externa) return;
            if (UsaWebSocket)
            {
                cancelacion = new CancellationTokenSource();
                _ = MantenerConexion(cancelacion.Token);
                return;
            }

            presentacionLocal = true;
            inicio = Time.time;
            AjustarCantidadLocal();
        }

        public bool PrepararDronesExternos(float altura)
        {
            if (fuente != Fuente.Externa || !isActiveAndEnabled) return false;
            if (DronesActivos > 0) return true;

            int cantidad = Mathf.Clamp(cantidadDrones, 1, 24);
            for (int i = 0; i < cantidad; i++)
            {
                Vector3 posicion = PosicionPresentacion(i, cantidad, 0f);
                posicion.y = AlturaSuelo(posicion.x, posicion.z) + altura;
                CrearDron($"mav-{i + 1}", posicion).VueloExterno = true;
            }
            return true;
        }

        private void AjustarCantidadLocal()
        {
            int cantidad = cantidadDrones = Mathf.Clamp(cantidadDrones, 1, 24);
            while (DronesActivos > cantidad) RetirarDron(ordenDrones[ordenDrones.Count - 1].name);
            for (int i = DronesActivos; i < cantidad; i++)
            {
                Vector3 posicion = PosicionPresentacion(i, cantidad, Time.time - inicio);
                CrearDron($"Dron {i + 1:00}", posicion);
            }
        }

        private void Update()
        {
            if (!presentacionLocal) return;
            if (DronesActivos != cantidadDrones) AjustarCantidadLocal();
            float tiempo = Time.time - inicio;
            for (int i = 0; i < ordenDrones.Count; i++)
            {
                string estado = i != 0 || tiempo < RevisarIndicio ? "patrullando" : tiempo < ConfirmarPersona ? "duda" : "confirmado";
                VisualDron dron = ordenDrones[i];
                dron.ActualizarDatos(PosicionPresentacion(i, ordenDrones.Count, tiempo), estado);
                if (i == 0 && tiempo >= RevisarIndicio) dron.Enfocar(objetivo.position + Vector3.up * 0.9f);
            }
        }

        private void LateUpdate()
        {
            foreach (var enlace in lineas)
            {
                if (!enlace.linea.enabled) break;
                enlace.linea.SetPosition(0, enlace.origen.position);
                enlace.linea.SetPosition(1, enlace.destino.position);
            }
        }

        private void OnDisable()
        {
            cancelacion?.Cancel();
            cancelacion?.Dispose();
            cancelacion = null;
            presentacionLocal = false;
            Conectado = false;
            LimpiarEnjambre();
        }

        private void LimpiarEnjambre()
        {
            foreach (VisualDron dron in dronesActivos.Values) Destroy(dron.gameObject);
            dronesActivos.Clear();
            ordenDrones.Clear();
            foreach (var enlace in lineas) Destroy(enlace.linea.gameObject);
            lineas.Clear();
        }

        // x, y, z son coordenadas del mundo Unity. Cada mensaje representa el enjambre completo.
        // Invocar en el hilo principal, igual que cualquier otra operación sobre la escena.
        public bool AplicarEstadoJson(string json)
        {
            if (string.IsNullOrWhiteSpace(json)) return false;
            EstadoEnjambre estado;
            try { estado = JsonUtility.FromJson<EstadoEnjambre>(json); }
            catch (ArgumentException) { return false; }
            if (estado?.drones == null || fuente == Fuente.Externa || presentacionLocal) return false;
            bool local = estado.espacio == "local";
            if (!local && !string.IsNullOrEmpty(estado.espacio) && estado.espacio != "mundo") return false;

            idsRecibidos.Clear();
            foreach (DatosDron dato in estado.drones)
            {
                if (dato == null || string.IsNullOrWhiteSpace(dato.id) ||
                    !EsFinito(dato.x, dato.y, dato.z) ||
                    (dato.mirar != null && !EsFinito(dato.mirar.x, dato.mirar.y, dato.mirar.z)) ||
                    !idsRecibidos.Add(dato.id)) return false;
            }

            foreach (DatosDron dato in estado.drones)
            {
                Vector3 posicion = ConvertirPosicion(dato.x, dato.y, dato.z, local);
                if (!dronesActivos.TryGetValue(dato.id, out VisualDron dron)) dron = CrearDron(dato.id, posicion);
                string nombreEstado = (dato.estado ?? "").Trim().ToLowerInvariant();
                dron.ActualizarDatos(posicion, nombreEstado == "encontrado" ? "confirmado" : nombreEstado);
                dron.Enfocar(dato.mirar == null ? null : ConvertirPosicion(dato.mirar.x, dato.mirar.y, dato.mirar.z, local));
            }

            idsAusentes.Clear();
            foreach (string id in dronesActivos.Keys)
                if (!idsRecibidos.Contains(id)) idsAusentes.Add(id);
            foreach (string id in idsAusentes) RetirarDron(id);

            ActualizarEnlaces(estado.enlaces);
            return true;
        }

        private static bool EsFinito(float x, float y, float z) =>
            float.IsFinite(x) && float.IsFinite(y) && float.IsFinite(z);

        public float AlturaSuelo(float x, float z) =>
            terreno.transform.position.y + terreno.SampleHeight(new Vector3(x, 0f, z));

        private Vector3 ConvertirPosicion(float x, float y, float z, bool local)
        {
            if (!local) return new Vector3(x, y, z);
            x += minimoXZ.x;
            z += minimoXZ.y;
            return new Vector3(x, AlturaSuelo(x, z) + y, z);
        }

        private void RetirarDron(string id)
        {
            VisualDron dron = dronesActivos[id];
            ordenDrones.Remove(dron);
            dronesActivos.Remove(id);
            dron.gameObject.SetActive(false);
            Destroy(dron.gameObject);
        }

        private VisualDron CrearDron(string id, Vector3 posicion)
        {
            VisualDron dron = Instantiate(prefabDron, posicion, Quaternion.identity, transform);
            dron.name = id;
            dronesActivos.Add(id, dron);
            ordenDrones.Add(dron);
            return dron;
        }

        private void ActualizarEnlaces(EnlaceComunicacion[] enlaces)
        {
            int cantidad = 0;
            if (enlaces != null)
            {
                foreach (EnlaceComunicacion enlace in enlaces)
                {
                    if (enlace == null || enlace.origen == null || enlace.destino == null || enlace.origen == enlace.destino ||
                        !dronesActivos.TryGetValue(enlace.origen, out VisualDron origen) ||
                        !dronesActivos.TryGetValue(enlace.destino, out VisualDron destino)) continue;

                    LineRenderer linea;
                    if (cantidad < lineas.Count) linea = lineas[cantidad].linea;
                    else
                    {
                        linea = new GameObject("Enlace entre drones").AddComponent<LineRenderer>();
                        linea.transform.SetParent(transform, false);
                        linea.sharedMaterial = materialEnlace;
                        linea.widthMultiplier = 0.045f;
                        linea.positionCount = 2;
                        lineas.Add(default);
                    }
                    linea.enabled = true;
                    lineas[cantidad++] = (linea, origen.transform, destino.transform);
                }
            }

            for (int i = cantidad; i < lineas.Count; i++) lineas[i].linea.enabled = false;
        }

        private Vector3 PosicionPresentacion(int indice, int total, float tiempo)
        {
            Vector2 objetivoXZ = new Vector2(objetivo.position.x, objetivo.position.z);
            Vector2 centro = (minimoXZ + maximoXZ) * 0.5f;
            Vector2 radio = (maximoXZ - minimoXZ) * 0.20f;
            float fase = 4.1f + 2f * Mathf.PI * indice / total + tiempo * (0.20f + indice % 3 * 0.02f);
            Vector2 planta = centro + Vector2.Scale(radio, new Vector2(Mathf.Cos(fase), Mathf.Sin(fase)));
            float altura = 4f + (indice % 3) * 0.75f + Mathf.Sin(tiempo * 1.6f + indice) * 0.18f;

            if (indice == 0)
            {
                Vector2 llegada = objetivoXZ + desfaseAvistamiento;
                float acercamiento = Mathf.SmoothStep(0f, 1f, (tiempo - InicioAcercamiento) / (ConfirmarPersona - InicioAcercamiento));
                planta = Vector2.Lerp(planta, llegada, acercamiento);
                altura = Mathf.Lerp(altura, 3f + Mathf.Sin(tiempo * 1.6f) * 0.13f, acercamiento);
            }

            Vector3 posicion = new Vector3(planta.x, 0f, planta.y);
            posicion.y = AlturaSuelo(planta.x, planta.y) + altura;
            return posicion;
        }

        private async Task MantenerConexion(CancellationToken token)
        {
            if (!Uri.TryCreate(urlServidor, UriKind.Absolute, out Uri uri) ||
                (uri.Scheme != "ws" && uri.Scheme != "wss"))
            {
                Debug.LogWarning("Enjambre WebSocket: la URL debe empezar por ws:// o wss://.", this);
                return;
            }

            bool avisado = false;
            while (!token.IsCancellationRequested)
            {
                using var conexion = new ClientWebSocket();
                try
                {
                    await conexion.ConnectAsync(uri, token);
                    if (token.IsCancellationRequested) break;
                    Conectado = true;
                    avisado = false;
                    await EscucharServidor(conexion, token);
                }
                catch (Exception ex) when (ex is OperationCanceledException || ex is ObjectDisposedException ||
                                           ex is WebSocketException || ex is ArgumentException || ex is IOException ||
                                           ex is InvalidDataException)
                {
                    if (!token.IsCancellationRequested && !avisado)
                    {
                        Debug.LogWarning($"Enjambre WebSocket: {ex.Message}. Reintentando conexión.", this);
                        avisado = true;
                    }
                }

                if (token.IsCancellationRequested) break;
                Conectado = false;
                LimpiarEnjambre();
                try { await Task.Delay(1500, token); }
                catch (OperationCanceledException) { break; }
            }
        }

        private async Task EscucharServidor(ClientWebSocket conexion, CancellationToken token)
        {
            byte[] buffer = new byte[8192];
            using var mensaje = new MemoryStream();
            while (!token.IsCancellationRequested && conexion.State == WebSocketState.Open)
            {
                WebSocketReceiveResult parte = await conexion.ReceiveAsync(new ArraySegment<byte>(buffer), token);
                if (parte.MessageType == WebSocketMessageType.Close)
                {
                    await conexion.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", token);
                    break;
                }
                if (parte.MessageType == WebSocketMessageType.Text) mensaje.Write(buffer, 0, parte.Count);
                if (mensaje.Length > 1024 * 1024) throw new InvalidDataException("Mensaje superior a 1 MiB.");
                if (!parte.EndOfMessage) continue;
                if (mensaje.Length > 0 && !token.IsCancellationRequested)
                    AplicarEstadoJson(Encoding.UTF8.GetString(mensaje.GetBuffer(), 0, (int)mensaje.Length));
                mensaje.SetLength(0);
            }
        }
    }
}
