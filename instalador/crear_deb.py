"""Arma el instalador para Ubuntu (.deb) desde Windows.

    .venv\\Scripts\\python instalador\\crear_deb.py

Incluye el programa, las librerias para cada Python de Ubuntu y un navegador invisible para
Comex y Costco. El Python y las librerias del sistema los pone Ubuntu al instalar (DEPENDE).
Nunca incluye la carpeta datos/. Solo para compus de 64 bits (amd64).
"""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import time
from importlib.metadata import version
from pathlib import Path

from PIL import Image

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
TRABAJO = AQUI / "trabajo" / "ubuntu"
PROGRAMA = TRABAJO / "opt" / "cotizador"
PYTHONS = ("3.10", "3.12", "3.13", "3.14")      # Ubuntu 22.04, 24.04, 25.x, 26.04

# Los nombres con "t64" son los de Ubuntu 24.04 en adelante.
DEPENDE = ("python3 (>= 3.10), python3 (<< 3.15), python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1, "
           "libatomic1, libstdc++6, libudev1, xdg-utils, xdg-user-dirs, procps, fonts-liberation, "
           "libasound2t64 | libasound2, libatk-bridge2.0-0t64 | libatk-bridge2.0-0, libatk1.0-0t64 | libatk1.0-0, "
           "libatspi2.0-0t64 | libatspi2.0-0, libglib2.0-0t64 | libglib2.0-0, libdbus-1-3, libexpat1, libgbm1, "
           "libnspr4, libnss3, libx11-6, libxcb1, libxcomposite1, libxdamage1, libxext6, libxfixes3, "
           "libxkbcommon0, libxrandr2")

ACCESO = """[Desktop Entry]
Type=Application
Name=Cotizador
Comment=Cotizaciones de remodelación con precios de tiendas
Exec=/usr/bin/cotizador
Icon=cotizador
Terminal=false
StartupWMClass=cotizador
Categories=Office;
"""

CONECTAR = """[Desktop Entry]
Type=Application
Name=Conectar teléfono
Comment=Usar el Cotizador desde el teléfono
Exec=/opt/cotizador/conectar-telefono.sh
Icon=cotizador
Terminal=true
Categories=Office;
"""

# Prendido desde que inicia la sesion: para el telefono y para la revision diaria de precios.
INICIO = ACCESO.replace("Exec=/usr/bin/cotizador", "Exec=/usr/bin/cotizador --segundo-plano")

# Antes de actualizar o quitar: apaga el programa (los datos de cada usuario no se tocan).
PRERM = """#!/bin/sh
pkill -f '^/usr/bin/python3 /usr/bin/cotizador' || true
pkill -f '^/usr/bin/python3 /opt/cotizador/ventana.py' || true
exit 0
"""


def librerias():
    uv_env = TRABAJO / "uv"
    subprocess.run([sys.executable, "-m", "venv", str(uv_env)], check=True)
    py = uv_env / "Scripts" / "python.exe"
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "uv"], check=True)
    uv = [str(py), "-m", "uv", "pip", "install", "-q", "--only-binary", ":all:", "--link-mode", "copy",
          "--python-platform", "x86_64-manylinux_2_28"]
    destino = PROGRAMA / "librerias"
    # Playwright trae su propio node (pesado) y es igual para todos: va una sola vez.
    # Misma version que aqui, para que coincida con el navegador que se descarga.
    subprocess.run([*uv, "--python-version", PYTHONS[0], "--no-deps", "--target", str(destino / "comun"),
                    f"playwright=={version('playwright')}"], check=True)
    shutil.rmtree(destino / "comun" / "bin", ignore_errors=True)
    for v in PYTHONS:
        carpeta = destino / f"py{v.replace('.', '')}"
        subprocess.run([*uv, "--python-version", v, "--target", str(carpeta), "-r", str(RAIZ / "requirements.txt")],
                       check=True)
        shutil.rmtree(carpeta / "playwright")
        shutil.rmtree(carpeta / "bin", ignore_errors=True)
        shutil.rmtree(carpeta / "Scripts", ignore_errors=True)


def navegador():
    destino = PROGRAMA / "navegador"
    subprocess.run([sys.executable, "-m", "playwright", "install", "--only-shell", "chromium"],
                   env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(destino),
                        "PLAYWRIGHT_HOST_PLATFORM_OVERRIDE": "ubuntu22.04-x64"})
    # Desde Windows siempre termina en error (busca "winldd", que no hay para Linux): se revisa lo que bajo.
    if not (list(destino.glob("chromium_headless_shell-*/INSTALLATION_COMPLETE"))
            and list(destino.glob("chromium_headless_shell-*/*/chrome-headless-shell"))):
        raise SystemExit("No se pudo bajar el navegador")
    for sobra in (".links", *(d.name for d in destino.glob("ffmpeg*")), *(d.name for d in destino.glob("winldd*"))):
        shutil.rmtree(destino / sobra, ignore_errors=True)


def programa():
    sin_cache = shutil.ignore_patterns("__pycache__")
    for carpeta in ("app", "static"):
        shutil.copytree(RAIZ / carpeta, PROGRAMA / carpeta, ignore=sin_cache)
    for f in (RAIZ / "lanzador.py", AQUI / "logo-inicial.png", AQUI / "ubuntu" / "lanzador_ubuntu.py",
              AQUI / "ubuntu" / "ventana.py", AQUI / "ubuntu" / "conectar-telefono.sh"):
        shutil.copy2(f, PROGRAMA)
    for ruta, texto in (("usr/share/applications/cotizador.desktop", ACCESO),
                        ("usr/share/applications/cotizador-telefono.desktop", CONECTAR),
                        ("etc/xdg/autostart/cotizador.desktop", INICIO)):
        acceso = TRABAJO / ruta
        acceso.parent.mkdir(parents=True, exist_ok=True)
        acceso.write_text(texto, encoding="utf-8", newline="\n")
    icono = TRABAJO / "usr/share/icons/hicolor/256x256/apps/cotizador.png"
    icono.parent.mkdir(parents=True)
    Image.open(RAIZ / "static" / "icono-512.png").resize((256, 256), Image.LANCZOS).save(icono)


def _info(nombre: str, modo: int, tamano: int = 0) -> tarfile.TarInfo:
    t = tarfile.TarInfo(nombre)
    t.mode, t.size, t.mtime = modo, tamano, int(time.time())
    t.uname = t.gname = "root"
    return t


def _datos() -> tuple[bytes, int]:
    """data.tar.xz y los KB instalados. Los permisos se ponen aqui porque Windows no los guarda."""
    salida, total = io.BytesIO(), 0
    with tarfile.open(fileobj=salida, mode="w:xz", format=tarfile.GNU_FORMAT) as tar:
        for raiz in (TRABAJO / "opt", TRABAJO / "usr", TRABAJO / "etc"):
            for f in [raiz, *sorted(raiz.rglob("*"))]:
                if "__pycache__" in f.parts or f.name == ".lock":
                    continue
                nombre = "./" + f.relative_to(TRABAJO).as_posix()
                if f.is_dir():
                    t = _info(nombre, 0o755)
                    t.type = tarfile.DIRTYPE
                    tar.addfile(t)
                    continue
                datos = f.read_bytes()
                if f.name in ("lanzador_ubuntu.py", "ventana.py", "conectar-telefono.sh"):
                    datos = datos.replace(b"\r\n", b"\n")
                total += len(datos)
                ejecutable = datos.startswith((b"\x7fELF", b"#!"))
                tar.addfile(_info(nombre, 0o755 if ejecutable else 0o644, len(datos)), io.BytesIO(datos))
        t = _info("./usr/bin", 0o755)
        t.type = tarfile.DIRTYPE
        tar.addfile(t)
        t = _info("./usr/bin/cotizador", 0o777)
        t.type, t.linkname = tarfile.SYMTYPE, "/opt/cotizador/lanzador_ubuntu.py"
        tar.addfile(t)
    return salida.getvalue(), total // 1024


def empaquetar() -> Path:
    sys.path.insert(0, str(RAIZ))
    from app import VERSION
    datos, kb = _datos()
    control = (f"Package: cotizador\nVersion: {VERSION}\nArchitecture: amd64\nSection: misc\nPriority: optional\n"
               f"Maintainer: Cotizador <cotizador@localhost>\nInstalled-Size: {kb}\nDepends: {DEPENDE}\n"
               "Recommends: zenity\nDescription: Cotizador de remodelaciones\n"
               " Busca precios en tiendas, arma cotizaciones y las exporta en PDF.\n")
    meta = io.BytesIO()
    with tarfile.open(fileobj=meta, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        for nombre, texto, modo in (("./control", control, 0o644), ("./prerm", PRERM, 0o755)):
            b = texto.encode()
            tar.addfile(_info(nombre, modo, len(b)), io.BytesIO(b))
    deb = AQUI / "salida" / f"cotizador_{VERSION}_amd64.deb"
    deb.parent.mkdir(exist_ok=True)
    with open(deb, "wb") as f:                   # un .deb es un archivo "ar" con estas tres partes
        f.write(b"!<arch>\n")
        for nombre, b in (("debian-binary", b"2.0\n"), ("control.tar.gz", meta.getvalue()), ("data.tar.xz", datos)):
            f.write(f"{nombre:<16}{int(time.time()):<12}{0:<6}{0:<6}{'100644':<8}{len(b):<10}`\n".encode())
            f.write(b + (b"\n" if len(b) % 2 else b""))
    return deb


def main():
    if TRABAJO.exists():
        shutil.rmtree(TRABAJO)
    PROGRAMA.mkdir(parents=True)
    print("Copiando el programa…", flush=True)
    programa()
    print("Bajando las librerías para Ubuntu…", flush=True)
    librerias()
    print("Bajando el navegador…", flush=True)
    navegador()
    print("Comprimiendo (tarda unos minutos)…", flush=True)
    deb = empaquetar()
    shutil.rmtree(TRABAJO)
    print(f"Listo: {deb} ({deb.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
