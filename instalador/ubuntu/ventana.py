#!/usr/bin/python3
"""Ventana propia del Cotizador en Ubuntu (GTK + WebKit, piezas del sistema; no usa ningun navegador).

La abre lanzador_ubuntu.py cuando el programa ya responde. Si no logra mostrar la pagina termina
con error y el lanzador abre el navegador. Los PDF se guardan en Documentos/Cotizaciones y se
abren con el visor de documentos; los enlaces a tiendas y mapas, en el navegador.
"""
import os
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlsplit

# Con el controlador de NVIDIA la ventana sale en blanco sin esto; en las demas la hace mas lenta.
# Va antes de cargar WebKit.
if os.path.exists("/proc/driver/nvidia/version"):
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

URL = sys.argv[1]                       # http://localhost:8765
DOCUMENTOS = Path(sys.argv[2])


def destino(uri: str) -> str:
    """Que hacer con una direccion: 'aqui' (la propia ventana), 'pdf', 'navegador' o 'nada'."""
    if not uri or uri == "about:blank":
        return "aqui"
    if uri == URL or uri.startswith(URL + "/"):
        return "pdf" if re.fullmatch(r"/api/cotizaciones/\d+/pdf", urlsplit(uri).path) else "aqui"
    return "navegador" if urlsplit(uri).scheme in ("http", "https", "mailto") else "nada"


def guardar_pdf(uri: str) -> Path:
    with urllib.request.urlopen(uri, timeout=60) as r:
        contenido = r.read()
        m = re.search(r"filename\*=UTF-8''([^;]+)", r.headers.get("Content-Disposition", ""))
    nombre = re.sub(r'[/\\\0]', "-", unquote(m.group(1))) if m else "cotizacion.pdf"
    carpeta = DOCUMENTOS / "Cotizaciones"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / nombre).write_bytes(contenido)
    return carpeta / nombre


def mostrar_en_carpeta(archivo: Path):
    """Abre la carpeta con el archivo seleccionado, listo para arrastrarlo al mensaje."""
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
            "ShowItems", GLib.Variant("(ass)", ([archivo.as_uri()], "")), None, Gio.DBusCallFlags.NONE, 10000, None)
    except GLib.Error:
        subprocess.Popen(["xdg-open", str(archivo.parent)], start_new_session=True)


class Ventana(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="mx.cotizador.Ventana")   # si ya esta abierta, solo la trae al frente
        self.ventana = None
        self.cargo = False
        self.fallo = False
        self.ocultas = set()            # pestañas que pide la pagina; nunca se muestran

    def do_activate(self):
        if self.ventana:
            self.ventana.present()
            return
        vista = WebKit2.WebView()
        ajustes = vista.get_settings()
        ajustes.set_javascript_can_open_windows_automatically(True)     # pestaña del PDF
        ajustes.set_enable_smooth_scrolling(False)                      # mas ligero en compus modestas
        self.conectar(vista)
        vista.connect("load-changed", self.al_cargar)
        vista.connect("load-failed", self.al_fallar)
        vista.connect("web-process-terminated", self.al_tronar)
        self.ventana = Gtk.ApplicationWindow(application=self, title="Cotizador")
        self.ventana.set_icon_name("cotizador")
        self.ventana.set_default_size(1280, 800)
        self.ventana.maximize()
        self.ventana.add(vista)
        self.ventana.show_all()
        vista.load_uri(URL + "/")

    def conectar(self, vista):
        vista.connect("decide-policy", self.al_navegar)
        vista.connect("create", self.al_pedir_pestana)

    def al_cargar(self, _vista, evento):
        if evento == WebKit2.LoadEvent.FINISHED:
            self.cargo = True

    def al_fallar(self, _vista, _evento, _uri, _error):
        if not self.cargo:
            self.terminar_con_error()
        return False

    def al_tronar(self, vista, _motivo):
        if self.cargo:
            self.cargo = False          # un intento; si vuelve a tronar sin cargar, al navegador
            vista.load_uri(URL + "/")
        else:
            self.terminar_con_error()

    def terminar_con_error(self):
        self.fallo = True
        self.quit()

    def al_pedir_pestana(self, vista, _accion):
        # La pagina abre una pestaña vacia y luego le pone la direccion del PDF.
        nueva = WebKit2.WebView.new_with_related_view(vista)
        self.conectar(nueva)
        nueva.connect("close", self.ocultas.discard)
        self.ocultas.add(nueva)
        return nueva

    def al_navegar(self, vista, decision, tipo):
        if tipo not in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        uri = decision.get_navigation_action().get_request().get_uri() or ""
        que = destino(uri)
        if que == "aqui":
            return False
        decision.ignore()
        if que == "pdf":
            threading.Thread(target=self.abrir_pdf, args=(uri,), daemon=True).start()
        elif que == "navegador":
            subprocess.Popen(["xdg-open", uri], start_new_session=True)
        GLib.idle_add(self.ocultas.discard, vista)
        return True

    def abrir_pdf(self, uri):
        try:
            pdf = guardar_pdf(uri)
            if "descargar=" in (urlsplit(uri).query or ""):     # para compartirlo: se muestra en su carpeta
                mostrar_en_carpeta(pdf)
            else:
                subprocess.Popen(["xdg-open", str(pdf)], start_new_session=True)
        except (OSError, ValueError) as e:
            GLib.idle_add(self.avisar, f"No se pudo abrir el PDF: {e}")

    def avisar(self, texto):
        d = Gtk.MessageDialog(transient_for=self.ventana, modal=True, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.CLOSE, text=texto)
        d.run()
        d.destroy()


if __name__ == "__main__":
    GLib.set_prgname("cotizador")       # para que el sistema le ponga su icono
    Gdk.set_program_class("cotizador")
    if not Gtk.init_check([])[0]:
        sys.exit("No hay pantalla")
    app = Ventana()
    app.run([])
    sys.exit(1 if app.fallo else 0)
