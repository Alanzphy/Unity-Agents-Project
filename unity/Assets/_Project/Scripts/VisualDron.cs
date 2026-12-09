using UnityEngine;

namespace MavSwarm.Drones
{
    public sealed class VisualDron : MonoBehaviour
    {
        [SerializeField] private Renderer[] senales;
        [SerializeField] private Light luz;
        [SerializeField] private Camera camara;
        [SerializeField] private Transform soporteCamara;
        [SerializeField] private Color patrullando = new Color(0.12f, 0.85f, 1f);
        [SerializeField] private Color duda = new Color(1f, 0.64f, 0.13f);
        [SerializeField] private Color confirmado = new Color(0.17f, 1f, 0.29f);

        private static readonly int BaseColor = Shader.PropertyToID("_BaseColor");
        private MaterialPropertyBlock propiedades;
        private Vector3 destino;
        private string estado;
        private Vector3? enfoque;
        private Quaternion rotacionBaseCamara;

        public Camera Camara => camara;
        public string Estado => estado;
        public Color ColorEstado { get; private set; }
        public bool VueloExterno { get; set; }
        /// <summary>Heading set by a pilot (horizontal direction). Null: face the destination.</summary>
        public Vector3? RumboManual { get; set; }

        public void Enfocar(Vector3? punto) => enfoque = punto;

        private void Awake()
        {
            destino = transform.position;
            propiedades = new MaterialPropertyBlock();
            rotacionBaseCamara = soporteCamara.localRotation;
            ActualizarDatos(destino, "patrullando");
        }

        public void ActualizarDatos(Vector3 posicion, string nuevoEstado)
        {
            destino = posicion;
            if (estado == nuevoEstado) return;

            estado = nuevoEstado;
            switch (estado)
            {
                case "duda": ColorEstado = duda; break;
                case "confirmado": ColorEstado = confirmado; break;
                default: ColorEstado = patrullando; break;
            }

            luz.color = ColorEstado;
            luz.intensity = estado == "confirmado" ? 4.2f : 2f;
            ActualizarBaliza(1f);
        }

        private void ActualizarBaliza(float brillo)
        {
            Color color = ColorEstado * brillo;
            color.a = 1f;
            propiedades.SetColor(BaseColor, color);
            foreach (Renderer senal in senales)
                senal.SetPropertyBlock(propiedades);
        }

        private void Update()
        {
            float frecuencia = estado == "confirmado" ? 3f : 1.35f;
            float fase = Mathf.Repeat(Time.time * frecuencia, 1f);
            float destello = Mathf.Pow(1f - Mathf.Abs(2f * fase - 1f), 3f);
            ActualizarBaliza(0.48f + 1.45f * destello);

            Vector3 direccion = RumboManual ?? destino - transform.position;
            direccion.y = 0f;
            if (direccion.sqrMagnitude > 0.0025f)
            {
                Quaternion rumbo = Quaternion.LookRotation(direccion);
                transform.rotation = Quaternion.Slerp(transform.rotation, rumbo, 1f - Mathf.Exp(-6f * Time.deltaTime));
            }

            if (!VueloExterno)
                transform.position = Vector3.Lerp(transform.position, destino, 1f - Mathf.Exp(-8f * Time.deltaTime));
        }

        private void LateUpdate()
        {
            float suavizado = 1f - Mathf.Exp(-9f * Time.deltaTime);
            if (!enfoque.HasValue)
            {
                soporteCamara.localRotation = Quaternion.Slerp(soporteCamara.localRotation, rotacionBaseCamara, suavizado);
                return;
            }
            Vector3 direccion = enfoque.Value - soporteCamara.position;
            if (direccion.sqrMagnitude < 0.0025f) return;
            soporteCamara.rotation = Quaternion.Slerp(soporteCamara.rotation, Quaternion.LookRotation(direccion), suavizado);
        }
    }
}
