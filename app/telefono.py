"""Entrar al Cotizador desde otro equipo: el telefono por Tailscale, o el servidor en internet.

Servidor (COTIZADOR_SERVIDOR=1, ver servidor/): todo llega por Caddy desde internet, siempre con contraseña,
y solo para el dominio de COTIZADOR_DOMINIO. La contraseña se pone ahi con el comando `cotizador-clave`.
En Render no hay terminal: el dominio sale de RENDER_EXTERNAL_HOSTNAME y la contraseña de la variable
COTIZADOR_CLAVE, que se escribe en el panel de Render (`clave_de_entorno`).

El programa solo escucha en la propia compu. Tailscale (`tailscale serve`) le pasa las peticiones de los
equipos de la misma cuenta, con https y la direccion <compu>.<red>.ts.net. Todo lo que llega por ahi pide
contraseña; en la compu se entra sin ella. La contraseña se pone en Configuracion, solo desde la compu.
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time

from . import db

PUERTO = 8765
COOKIE = "cotizador_sesion"
DIAS_SESION = 90
SERVIDOR = os.environ.get("COTIZADOR_SERVIDOR") == "1"
DOMINIO = (os.environ.get("COTIZADOR_DOMINIO") or os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "").lower()
RENDER = bool(os.environ.get("RENDER"))
MINIMO = 10 if SERVIDOR else 6     # en internet cualquiera puede intentar
FALLAS_MAX = 5              # tras estas, ese equipo tiene que esperar
ESPERA = 60                 # segundos; se duplica con cada tanda de fallas
PUBLICAS = {"/entrar", "/api/salud", "/manifest.webmanifest", "/favicon.png", "/icono-192.png", "/icono-512.png", "/logo.png"}

_candado = threading.Lock()
_intentos: dict[str, list] = {}       # direccion -> [fallas, bloqueado hasta]: un extraño no deja fuera al dueño


def es_local(headers) -> bool:
    """True si la peticion salio de esta compu. Tailscale siempre agrega x-forwarded-*, aunque falseen Host."""
    if SERVIDOR:
        return False            # en el servidor todo llega de internet, siempre con contraseña
    host = headers.get("host", "").split(":")[0]
    return host in ("localhost", "127.0.0.1") and not any(
        k.lower().startswith(("x-forwarded", "tailscale-")) or k.lower() == "forwarded" for k in headers.keys())


def host_permitido(headers) -> bool:
    """La red privada de Tailscale (nunca lo publicado a todo internet con Funnel) o el dominio del servidor."""
    host = headers.get("host", "").split(":")[0].lower()
    if SERVIDOR:
        return bool(DOMINIO) and host == DOMINIO
    return host.endswith(".ts.net") and "tailscale-funnel-request" not in headers


# ---------------------------------------------------------------- contraseña y sesiones
def _hash(clave: str, sal: str) -> str:
    return hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1).hex()


def _huella(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hay_clave() -> bool:
    with db.conexion() as con:
        return con.execute("SELECT 1 FROM acceso_telefono").fetchone() is not None


def poner_clave(clave: str):
    """Guarda la contraseña (solo su hash) y saca a los telefonos que estaban dentro."""
    if len(clave) < MINIMO:
        raise ValueError(f"La contraseña debe tener al menos {MINIMO} caracteres")
    sal = secrets.token_hex(16)
    resumen = _hash(clave, sal)
    with db.conexion() as con:
        con.execute("DELETE FROM sesiones_telefono")
        con.execute("INSERT INTO acceso_telefono (id, sal, hash) VALUES (1, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET sal = excluded.sal, hash = excluded.hash", (sal, resumen))
    with _candado:
        _intentos.clear()


def quitar():
    with db.conexion() as con:
        con.execute("DELETE FROM sesiones_telefono")
        con.execute("DELETE FROM acceso_telefono")


def _coincide(clave: str) -> bool:
    with db.conexion() as con:
        fila = con.execute("SELECT sal, hash FROM acceso_telefono").fetchone()
    return bool(fila) and hmac.compare_digest(_hash(clave[:200], fila["sal"]), fila["hash"])


def clave_de_entorno():
    """Servidor sin terminal (Render): COTIZADOR_CLAVE pone la contraseña. Si no cambio, no cierra las sesiones."""
    clave = os.environ.get("COTIZADOR_CLAVE", "")
    if SERVIDOR and clave and not _coincide(clave):
        try:
            poner_clave(clave)
        except ValueError as e:   # clave corta: el programa arranca y sigue la contraseña de antes
            print(f"COTIZADOR_CLAVE no se usó: {e}. Sigue la contraseña anterior.", flush=True)


def ip_cliente(request) -> str:
    """En Render el proxy agrega la direccion real al final de X-Forwarded-For (lo de antes lo manda quien sea)."""
    if RENDER:
        reenviado = request.headers.get("x-forwarded-for", "")
        if reenviado:
            return reenviado.split(",")[-1].strip()
    return request.client.host if request.client else ""


def entrar(clave: str, desde: str = "") -> str | None:
    """Devuelve el token de la sesion nueva, o None si la contraseña no es. PermissionError si hay que esperar."""
    with _candado:              # de uno en uno: probar muchas a la vez no brinca el limite
        cuenta = _intentos.setdefault(desde, [0, 0.0])
        falta = cuenta[1] - time.time()
        if falta > 0:
            raise PermissionError(f"Demasiados intentos. Espera {int(falta) + 1} segundos.")
        with db.conexion() as con:
            fila = con.execute("SELECT sal, hash FROM acceso_telefono").fetchone()
        if not fila or not hmac.compare_digest(_hash(clave[:200], fila["sal"]), fila["hash"]):
            cuenta[0] += 1
            if cuenta[0] % FALLAS_MAX == 0:
                cuenta[1] = time.time() + min(3600, ESPERA * 2 ** (cuenta[0] // FALLAS_MAX - 1))
            if len(_intentos) > 5000:           # que no crezca sin fin con direcciones al azar
                for k in [k for k, v in _intentos.items() if v[1] < time.time()][:2500]:
                    _intentos.pop(k, None)
            return None
        _intentos.pop(desde, None)
    token = secrets.token_urlsafe(32)
    with db.conexion() as con:
        con.execute("DELETE FROM sesiones_telefono WHERE vence < ?", (time.time(),))
        con.execute("INSERT INTO sesiones_telefono (huella, vence) VALUES (?, ?)",
                    (_huella(token), time.time() + DIAS_SESION * 86400))
    return token


def sesion_valida(token: str | None) -> bool:
    if not token:
        return False
    with db.conexion() as con:
        return con.execute("SELECT 1 FROM sesiones_telefono WHERE huella = ? AND vence > ?",
                           (_huella(token), time.time())).fetchone() is not None


# ---------------------------------------------------------------- Tailscale
def _tailscale(*args) -> dict | None:
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", timeout=8,
                           creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        return json.loads(r.stdout) or {}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def estado() -> dict:
    """{clave, estado: sin_tailscale | desconectado | sin_publicar | listo, direccion, linux}"""
    if SERVIDOR:
        return {"clave": hay_clave(), "estado": "servidor", "direccion": f"https://{DOMINIO}", "linux": True}
    r = {"clave": hay_clave(), "estado": "sin_tailscale", "direccion": "", "linux": sys.platform == "linux"}
    red = _tailscale("status", "--json")
    if red is None:
        return r
    nombre = ((red.get("Self") or {}).get("DNSName") or "").rstrip(".")
    if red.get("BackendState") != "Running" or not nombre:
        return {**r, "estado": "desconectado"}
    web = (_tailscale("serve", "status", "--json") or {}).get("Web") or {}
    raiz = ((web.get(f"{nombre}:443") or {}).get("Handlers") or {}).get("/") or {}
    if str(raiz.get("Proxy", "")).rstrip("/").endswith(f":{PUERTO}"):
        return {**r, "estado": "listo", "direccion": f"https://{nombre}"}
    return {**r, "estado": "sin_publicar"}


def qr_svg(texto: str) -> str:
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(texto)
    qr.make()
    n = qr.getModuleCount()
    cuadros = "".join(f"M{x + 4} {y + 4}h1v1h-1z" for y in range(n) for x in range(n) if qr.isDark(y, x))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 8} {n + 8}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="#fff"/><path d="{cuadros}" fill="#000"/></svg>')


def main():
    """`cotizador-clave` en el servidor: pone la contraseña sin que pase por la red."""
    import getpass
    db.inicializar()
    clave = getpass.getpass(f"Contraseña nueva (mínimo {MINIMO} caracteres): ")
    if clave != getpass.getpass("Repítela: "):
        sys.exit("No coinciden. No se cambió nada.")
    try:
        poner_clave(clave)
    except ValueError as e:
        sys.exit(str(e))
    print("Listo. Los equipos que estaban dentro tienen que volver a entrar.")


# ---------------------------------------------------------------- pagina para entrar
def pagina(mensaje: str = "", con_formulario: bool = True) -> str:
    """`mensaje` es siempre texto nuestro, nunca lo que escribio quien entra."""
    formulario = """<form method="post" action="/entrar"><label>Contraseña
<input type="password" name="clave" autocomplete="current-password" required autofocus></label>
<button>Entrar</button></form>""" if con_formulario else ""
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Cotizador</title>
<link rel="manifest" href="/manifest.webmanifest"><link rel="icon" href="/favicon.png">
<link rel="apple-touch-icon" href="/icono-192.png"><meta name="theme-color" content="#1f3a5f"><style>
:root{{color-scheme:light dark}}body{{font:16px system-ui,sans-serif;margin:0;min-height:90vh;display:grid;place-items:center}}
main{{width:min(320px,88vw)}}h1{{font-size:20px}}label{{display:grid;gap:6px;font-size:14px}}
input,button{{font:inherit;padding:12px;border-radius:4px;border:1px solid #98a2b3;width:100%;box-sizing:border-box}}
button{{margin-top:12px;background:#1f3a5f;border-color:#1f3a5f;color:#fff}}</style></head>
<body><main><h1>Cotizador</h1>{f'<p role="alert">{mensaje}</p>' if mensaje else ''}{formulario}</main></body></html>"""


if __name__ == "__main__":
    main()
