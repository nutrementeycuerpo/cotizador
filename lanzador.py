"""Abre el Cotizador como programa de escritorio (lo usa el instalador; ver instalador/).

    pythonw lanzador.py                    abre la ventana (y el programa, si no estaba prendido)
    pythonw lanzador.py --segundo-plano    solo lo deja prendido, sin ventana (al iniciar Windows)

Los datos viven en %LOCALAPPDATA%\\Cotizador\\datos, aparte del programa: instalar una version
nueva o desinstalar no los toca. Los respaldos van a Documentos\\Respaldos Cotizador.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

PUERTO = 8765             # distinto al de desarrollo (8000)
URL = f"http://localhost:{PUERTO}"
AQUI = Path(__file__).resolve().parent
CASA = Path(os.environ["LOCALAPPDATA"]) / "Cotizador"
DATOS = CASA / "datos"


def prendido() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/api/salud", timeout=2) as r:
            return json.load(r).get("app") == "cotizador"
    except (OSError, ValueError):
        return False


def documentos() -> Path:
    """La carpeta Documentos real (puede estar en OneDrive o en otro disco)."""
    ruta = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, ruta) == 0:
        return Path(ruta.value)
    return Path.home() / "Documents"


def abrir_ventana():
    """Ventana propia de Chrome o Edge, sin barra de direcciones; si no hay, el navegador normal."""
    bases = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    for relativa in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for base in filter(None, bases):
            exe = Path(base) / relativa
            if exe.exists():
                subprocess.Popen([str(exe), f"--app={URL}"])
                return
    webbrowser.open(URL)


def avisar_error(texto: str):
    ctypes.windll.user32.MessageBoxW(None, texto, "Cotizador", 0x10)


def preparar():
    """Carpetas, registro de errores y logo inicial. Va antes de importar `app`."""
    DATOS.mkdir(parents=True, exist_ok=True)
    registro = CASA / "registro.txt"
    if registro.exists() and registro.stat().st_size > 1_000_000:
        registro.replace(CASA / "registro-anterior.txt")
    # pythonw no tiene consola: lo que se imprima va al registro
    sys.stdout = sys.stderr = open(registro, "a", encoding="utf-8", buffering=1)
    os.environ.update(COTIZADOR_ESCRITORIO="1", COTIZADOR_DATOS=str(DATOS),
                      COTIZADOR_RESPALDOS=os.environ.get("COTIZADOR_RESPALDOS")
                      or str(documentos() / "Respaldos Cotizador"))
    logo = AQUI / "logo-inicial.png"
    if logo.exists() and not (DATOS / "cotizador.db").exists():
        shutil.copyfile(logo, DATOS / "logo.png")
        from app import db
        db.inicializar()
        db.guardar_config({"logo": "logo.png"})


def abrir_cuando_responda():
    for _ in range(120):
        if prendido():
            abrir_ventana()
            return
        time.sleep(0.5)


def main():
    con_ventana = "--segundo-plano" not in sys.argv
    if prendido():
        if con_ventana:
            abrir_ventana()
        return
    try:
        preparar()
        import uvicorn
        from app.main import app
        if con_ventana:
            threading.Thread(target=abrir_cuando_responda, daemon=True).start()
        uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning")
    except SystemExit:            # uvicorn: puerto ocupado
        time.sleep(1)
        if not prendido() and con_ventana:
            avisar_error(f"No se pudo abrir: otro programa está usando el puerto {PUERTO}.\n"
                         "Reinicia la computadora y vuelve a intentar.")
    except Exception as e:  # noqa: BLE001 - sin consola, es la unica forma de que se vea
        import traceback
        traceback.print_exc()
        if con_ventana:
            avisar_error(f"No se pudo abrir el Cotizador:\n{e}\n\nDetalles en {CASA / 'registro.txt'}")


if __name__ == "__main__":
    main()
