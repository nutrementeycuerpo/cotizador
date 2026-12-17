"""Arma "Instalar Cotizador.exe" para la compu del cliente.

    .venv\\Scripts\\python instalador\\crear_instalador.py

Incluye el programa, las librerias y Python (el de esta compu), asi que el cliente no instala
nada mas; solo necesita Chrome o Edge. Usa iexpress, que ya viene con Windows.
Nunca incluye la carpeta datos/. Para sacar una version nueva: subir VERSION en app/__init__.py,
correr esto y mandar el .exe; al instalar encima se conservan los datos del cliente.
"""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
TRABAJO = AQUI / "trabajo"
SALIDA = AQUI / "salida"
PROGRAMA = TRABAJO / "programa"
PYTHON = Path(sys.base_prefix)

NO_STDLIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "__pycache__", "venv", "pydoc_data"}
NO_LIBRERIAS = ("pip", "__pycache__")
NO_DLLS = ("tcl", "tk", "_tkinter", "_test")


def armar_programa():
    py = PROGRAMA / "python"
    py.mkdir(parents=True)
    for patron in ("python*.exe", "*.dll", "LICENSE.txt"):
        for f in PYTHON.glob(patron):
            shutil.copy2(f, py)
    shutil.copytree(PYTHON / "DLLs", py / "DLLs",
                    ignore=lambda _d, ns: [n for n in ns if n.lower().startswith(NO_DLLS) or n == "__pycache__"])
    shutil.copytree(PYTHON / "Lib", py / "Lib", ignore=lambda _d, ns: [n for n in ns if n in NO_STDLIB])
    shutil.copytree(RAIZ / ".venv" / "Lib" / "site-packages", py / "Lib" / "site-packages",
                    ignore=lambda _d, ns: [n for n in ns if n.startswith(NO_LIBRERIAS)])
    # Con este archivo Python usa solo lo de su carpeta, aunque la compu tenga otro instalado.
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    (py / f"{version}._pth").write_text("Lib\nDLLs\nLib\\site-packages\n..\n", encoding="utf-8")

    sin_cache = shutil.ignore_patterns("__pycache__")
    shutil.copytree(RAIZ / "app", PROGRAMA / "app", ignore=sin_cache)
    shutil.copytree(RAIZ / "static", PROGRAMA / "static", ignore=sin_cache)
    shutil.copy2(RAIZ / "lanzador.py", PROGRAMA)
    shutil.copy2(AQUI / "logo-inicial.png", PROGRAMA)
    shutil.copy2(AQUI / "desinstalar.ps1", PROGRAMA)
    icono = Image.open(RAIZ / "static" / "favicon.png").convert("RGBA")
    lado = max(icono.size)
    cuadro = Image.new("RGBA", (lado, lado))
    cuadro.paste(icono, ((lado - icono.width) // 2, (lado - icono.height) // 2))
    cuadro.resize((256, 256), Image.LANCZOS).save(
        PROGRAMA / "cotizador.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


def comprimir():
    with zipfile.ZipFile(TRABAJO / "programa.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(PROGRAMA.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(PROGRAMA))


def empaquetar() -> Path:
    sys.path.insert(0, str(RAIZ))
    from app import VERSION
    shutil.copy2(AQUI / "instalar.ps1", TRABAJO)
    (TRABAJO / "version.txt").write_text(VERSION, encoding="ascii")
    SALIDA.mkdir(exist_ok=True)
    exe = SALIDA / "Instalar Cotizador.exe"
    exe.unlink(missing_ok=True)
    archivos = ["programa.zip", "instalar.ps1", "version.txt"]
    sed = TRABAJO / "cotizador.sed"
    sed.write_text("\r\n".join([
        "[Version]", "Class=IEXPRESS", "SEDVersion=3",
        "[Options]", "PackagePurpose=InstallApp", "ShowInstallProgramWindow=1", "HideExtractAnimation=0",
        "UseLongFileName=1", "InsideCompressed=0", "CAB_FixedSize=0", "CAB_ResvCodeSigning=0",
        "RebootMode=N", "InstallPrompt=", "DisplayLicense=", "FinishMessage=",
        f"TargetName={exe}", "FriendlyName=Cotizador",
        "AppLaunched=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File instalar.ps1",
        "PostInstallCmd=<None>", "AdminQuietInstCmd=", "UserQuietInstCmd=", "SourceFiles=SourceFiles",
        "[SourceFiles]", f"SourceFiles0={TRABAJO}\\",
        "[SourceFiles0]", *(f"{a}=" for a in archivos), ""]), encoding="mbcs", newline="")
    subprocess.run(["iexpress.exe", "/N", "/Q", str(sed)], check=True)
    if not exe.exists():
        raise SystemExit("iexpress no creó el instalador")
    return exe


def main():
    if TRABAJO.exists():
        shutil.rmtree(TRABAJO)
    print("Copiando el programa y Python…")
    armar_programa()
    print("Comprimiendo (tarda un par de minutos)…")
    comprimir()
    exe = empaquetar()
    shutil.rmtree(TRABAJO)
    print(f"Listo: {exe} ({exe.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
