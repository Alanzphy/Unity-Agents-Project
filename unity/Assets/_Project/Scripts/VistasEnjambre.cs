using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

namespace MavSwarm.Drones
{
    [RequireComponent(typeof(ManagerEnjambre))]
    public sealed class VistasEnjambre : MonoBehaviour
    {
        private const int MaximoDisplays = 8;
        private static readonly Color TextoSecundario = new Color(0.77f, 0.83f, 0.89f);
        [SerializeField] private Camera vistaGeneral;

        private readonly (Canvas lienzo, Text titulo, Text estado)[] rotulos = new (Canvas, Text, Text)[MaximoDisplays];
        private ManagerEnjambre enjambre;
        private Font fuente;
        private int cantidadDisplays;
        private int seleccionado = -1;

        private void OnEnable()
        {
            enjambre = GetComponent<ManagerEnjambre>();
            cantidadDisplays = Application.isEditor ? MaximoDisplays : Mathf.Clamp(Display.displays.Length, 1, MaximoDisplays);
        }

        private void LateUpdate()
        {
            int total = enjambre.Drones.Count;
            // El último display permite recorrer las cámaras que no tengan un display propio.
            int primerAlternativo = Mathf.Max(0, cantidadDisplays - 2);
            LeerTeclado(primerAlternativo, total);

            bool mostrarGeneral = cantidadDisplays > 1 || seleccionado < 0;
            ConfigurarCamara(vistaGeneral, 0, mostrarGeneral);
            if (mostrarGeneral)
            {
                string estado = total > 0 ? $"{total} {(total == 1 ? "dron activo" : "drones activos")}" :
                    enjambre.UsaWebSocket && !enjambre.Conectado ? "Esperando a AgentPy" : "Sin drones activos";
                if (total > 0 && cantidadDisplays == 1) estado += " · Tab para ver drones";
                MostrarRotulo(0, "Vista general", estado, TextoSecundario);
            }

            for (int i = 0; i < total; i++)
            {
                VisualDron dron = enjambre.Drones[i];
                bool alternativo = i >= primerAlternativo;
                int display = alternativo ? cantidadDisplays - 1 : i + 1;
                bool visible = !alternativo || i == seleccionado;
                ConfigurarCamara(dron.Camara, display, visible);
                if (!visible) continue;

                string estado = EtiquetaEstado(dron.Estado);
                if (cantidadDisplays == 1) estado += " · Tab para cambiar · 0 para volver";
                else if (alternativo && total > primerAlternativo + 1) estado += " · Tab para cambiar";
                MostrarRotulo(display, dron.name, estado, dron.ColorEstado);
            }

            for (int display = total + 1; display < cantidadDisplays; display++)
                if (rotulos[display].lienzo != null) rotulos[display].lienzo.enabled = false;
        }

        private void LeerTeclado(int primero, int total)
        {
            int cantidad = total - primero;
            if (cantidad <= 0)
            {
                seleccionado = -1;
                return;
            }

            int predeterminado = cantidadDisplays == 1 ? -1 : primero;
            if (seleccionado >= total || seleccionado < primero) seleccionado = predeterminado;
            Keyboard teclado = Keyboard.current;
            if (teclado == null) return;
            if (teclado.digit0Key.wasPressedThisFrame) seleccionado = predeterminado;
            else if (teclado.tabKey.wasPressedThisFrame)
            {
                int paso = teclado.shiftKey.isPressed ? -1 : 1;
                seleccionado = seleccionado < primero ? (paso < 0 ? total - 1 : primero) :
                    primero + (seleccionado - primero + paso + cantidad) % cantidad;
            }
        }

        private static void ConfigurarCamara(Camera camara, int display, bool visible)
        {
            if (visible && !Application.isEditor && display > 0 && !Display.displays[display].active)
                Display.displays[display].Activate();

            if (camara.targetDisplay != display) camara.targetDisplay = display;
            if (camara.enabled != visible) camara.enabled = visible;
        }

        private void OnDisable()
        {
            seleccionado = -1;
            if (enjambre != null)
                foreach (VisualDron dron in enjambre.Drones) dron.Camara.enabled = false;
            if (vistaGeneral != null) vistaGeneral.enabled = true;
            foreach (var rotulo in rotulos)
                if (rotulo.lienzo != null) rotulo.lienzo.enabled = false;
        }

        private void OnDestroy()
        {
            foreach (var rotulo in rotulos)
                if (rotulo.lienzo != null) Destroy(rotulo.lienzo.gameObject);
        }

        private void MostrarRotulo(int display, string nombre, string mensaje, Color color)
        {
            if (rotulos[display].lienzo == null) rotulos[display] = CrearRotulo(display);
            var (lienzo, titulo, estado) = rotulos[display];
            lienzo.enabled = true;
            titulo.text = nombre;
            estado.text = mensaje;
            estado.color = color;
        }

        private (Canvas, Text, Text) CrearRotulo(int display)
        {
            fuente ??= Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            var raiz = new GameObject($"Rótulo Display {display + 1}", typeof(Canvas), typeof(CanvasScaler));
            SceneManager.MoveGameObjectToScene(raiz, gameObject.scene);
            var lienzo = raiz.GetComponent<Canvas>();
            lienzo.renderMode = RenderMode.ScreenSpaceOverlay;
            lienzo.targetDisplay = display;
            var escala = raiz.GetComponent<CanvasScaler>();
            escala.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            escala.referenceResolution = new Vector2(1280f, 720f);

            var panel = new GameObject("Fondo", typeof(Image)).GetComponent<Image>();
            panel.rectTransform.SetParent(raiz.transform, false);
            Posicionar(panel.rectTransform, new Vector2(16f, 16f), new Vector2(300f, 54f));
            panel.color = new Color(0.035f, 0.055f, 0.082f, 0.92f);
            panel.raycastTarget = false;

            Text titulo = CrearTexto(panel.transform, "Vista", 16, 26f);
            titulo.fontStyle = FontStyle.Bold;
            Text estado = CrearTexto(panel.transform, "Estado", 13, 7f);
            return (lienzo, titulo, estado);
        }

        private Text CrearTexto(Transform padre, string nombre, int tamano, float altura)
        {
            var texto = new GameObject(nombre, typeof(Text)).GetComponent<Text>();
            texto.rectTransform.SetParent(padre, false);
            Posicionar(texto.rectTransform, new Vector2(11f, altura), new Vector2(278f, 22f));
            texto.font = fuente;
            texto.fontSize = tamano;
            texto.alignment = TextAnchor.MiddleLeft;
            texto.raycastTarget = false;
            return texto;
        }

        private static void Posicionar(RectTransform rect, Vector2 posicion, Vector2 tamano)
        {
            rect.anchorMin = rect.anchorMax = rect.pivot = Vector2.zero;
            rect.anchoredPosition = posicion;
            rect.sizeDelta = tamano;
        }

        private static string EtiquetaEstado(string estado)
        {
            switch (estado)
            {
                case "duda": return "Revisando indicio";
                case "confirmado": return "Persona confirmada";
                default: return "Patrullando";
            }
        }
    }
}
