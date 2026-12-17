#!/usr/bin/python3
"""Abre el Cotizador instalado en Ubuntu (el .deb lo pone en /opt/cotizador, comando `cotizador`).

Usa lanzador.py (el de Windows) y solo cambia lo que depende del sistema.
Datos y registro.txt en ~/.local/share/Cotizador; respaldos en Documentos/Respaldos Cotizador.
"""
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

AQUI = Path(__file__).resolve().parent
# Librerias incluidas: las que sirven para cualquier Python y las de la version de este Ubuntu.
sys.path[:0] = [str(AQUI), str(AQUI / "librerias" / "comun"),
                str(AQUI / "librerias" / f"py{sys.version_info.major}{sys.version_info.minor}")]
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(AQUI / "navegador")
os.environ["LOCALAPPDATA"] = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")

import lanzador  # noqa: E402 - necesita LOCALAPPDATA


def documentos() -> Path:
    try:
        ruta = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True).stdout.strip()
    except OSError:
        ruta = ""
    return Path(ruta) if ruta else Path.home() / "Documentos"


def abrir_ventana():
    """Ventana propia (ventana.py); si no se puede, Chrome/Edge/Chromium o el navegador normal."""
    inicio = time.monotonic()
    with open(lanzador.CASA / "registro.txt", "a", encoding="utf-8") as registro:
        codigo = subprocess.run(["/usr/bin/python3", str(AQUI / "ventana.py"), lanzador.URL, str(documentos())],
                                stdout=registro, stderr=registro).returncode
    # -15: la cerro el sistema (actualizacion). Si trono despues de un rato, ya la estaban usando.
    if codigo in (0, -15) or time.monotonic() - inicio > 30:
        return
    for nombre in ("google-chrome", "microsoft-edge", "chromium"):
        if exe := shutil.which(nombre):
            subprocess.Popen([exe, f"--app={lanzador.URL}"], start_new_session=True)
            return
    webbrowser.open(lanzador.URL)


def avisar_error(texto: str):
    if shutil.which("zenity"):
        subprocess.run(["zenity", "--error", "--no-markup", "--title=Cotizador", f"--text={texto}"])
    else:
        print(texto, file=sys.__stderr__)


lanzador.documentos = documentos
lanzador.abrir_ventana = abrir_ventana
lanzador.avisar_error = avisar_error

if __name__ == "__main__":
    lanzador.main()
