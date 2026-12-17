"""Respaldo automatico de la base de datos y el logo.

Un .zip por dia (el de hoy se va renovando mientras haya cambios) y se guardan los ultimos 30.
En la compu del cliente van a Documentos\\Respaldos Cotizador (ver lanzador.py).
En el servidor (Postgres) el disco se borra: el .zip se guarda en la tabla `archivos` y lleva
la base copiada a un archivo SQLite, el mismo formato que el de la compu (se pueden pasar de uno a otro).
"""
import hashlib
import io
import os
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from . import db

CONSERVAR = 30
CONSERVAR_PREVIOS = 5
_DIARIO = re.compile(r"cotizador-\d{4}-\d{2}-\d{2}\.zip$")
_PREVIO = re.compile(r"antes-de-restaurar-[\d-]+\.zip$")
_LOGO = re.compile(r"logo\.(?:png|jpg|jpeg)$")
# En orden: primero las que otras referencian. Las del telefono no se pasan al servidor (alla la
# contraseña es la suya) y las sesiones nunca se respaldan.
TABLAS = ["config", "productos", "historial_precios", "cotizaciones", "partidas", "busquedas",
          "precios_proveedor", "cambios_precio", "sucursales_propias", "acceso_telefono"]
SOLO_COMPU = {"acceso_telefono"}


def carpeta() -> Path:
    return Path(os.environ.get("COTIZADOR_RESPALDOS") or db.DATA_DIR / "respaldos")


def _exportar(copia: Path) -> str:
    """Postgres -> archivo SQLite con las mismas tablas. Regresa una huella del contenido."""
    h = hashlib.sha256()
    with closing(sqlite3.connect(copia)) as d:
        d.executescript(db.ESQUEMA)
        with db.conexion() as con:
            for t in TABLAS:
                filas = con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                if not filas:
                    continue
                cols = list(filas[0].keys())
                valores = [tuple(f.values()) for f in filas]
                h.update(repr((t, valores)).encode())
                d.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", valores)
        d.commit()
    return h.hexdigest()


def _huella_guardada(nombre: str) -> str | None:
    with db.conexion() as con:
        f = con.execute("SELECT huella FROM archivos WHERE nombre = ?", (nombre,)).fetchone()
    return f["huella"] if f else None


def _crear(nombre: str, si_cambio: bool = False) -> Path | None:
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "cotizador.db"
        huella = ""
        if db.PG:
            huella = _exportar(copia)
            if si_cambio and _huella_guardada(nombre) == huella:
                return None
        else:
            # API de respaldo de SQLite: copia bien aunque el programa este escribiendo.
            with closing(sqlite3.connect(db.DB_PATH)) as origen, closing(sqlite3.connect(copia)) as d:
                origen.backup(d)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copia, "cotizador.db")
            for logo in db.DATA_DIR.glob("logo.*"):
                if _LOGO.fullmatch(logo.name):
                    z.write(logo, logo.name)
    if db.PG:
        db.guardar_archivo(nombre, buf.getvalue(), huella)
        return Path(nombre)
    destino = carpeta() / nombre
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_suffix(".parcial")
    parcial.write_bytes(buf.getvalue())
    os.replace(parcial, destino)      # si se va la luz a medias, el respaldo anterior sigue completo
    return destino


def _podar(patron: re.Pattern, conservar: int):
    if db.PG:
        with db.conexion() as con:
            nombres = [f["nombre"] for f in con.execute("SELECT nombre FROM archivos").fetchall()]
            for n in sorted((n for n in nombres if patron.fullmatch(n)), reverse=True)[conservar:]:
                con.execute("DELETE FROM archivos WHERE nombre = ?", (n,))
        return
    viejos = sorted((f for f in carpeta().glob("*.zip") if patron.fullmatch(f.name)), reverse=True)
    for f in viejos[conservar:]:
        f.unlink(missing_ok=True)


def _hay_datos() -> bool:
    with db.conexion() as con:
        return any(con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                   for t in ("cotizaciones", "productos", "precios_proveedor"))


def respaldar(forzar: bool = False) -> Path | None:
    """Respaldo de hoy. Sin cambios desde el ultimo, o sin nada que guardar, no hace nada."""
    destino = carpeta() / f"cotizador-{date.today().isoformat()}.zip"
    if not forzar:
        # Recien instalado y vacio: no pisar un respaldo bueno que ya estuviera en la carpeta.
        if not _hay_datos():
            return None
        if not db.PG and destino.exists() and destino.stat().st_mtime >= db.DB_PATH.stat().st_mtime:
            return None
    if _crear(destino.name, si_cambio=not forzar) is None:
        return None
    _podar(_DIARIO, CONSERVAR)
    return destino


def listar() -> list[dict]:
    if db.PG:
        with db.conexion() as con:
            filas = con.execute("SELECT nombre, length(datos) AS n, fecha FROM archivos ORDER BY fecha DESC").fetchall()
        return [{"nombre": f["nombre"], "kb": round(f["n"] / 1024), "fecha": (f["fecha"] or "")[:16]}
                for f in filas if _DIARIO.fullmatch(f["nombre"]) or _PREVIO.fullmatch(f["nombre"])]
    if not carpeta().exists():
        return []
    archivos = [f for f in carpeta().glob("*.zip") if _DIARIO.fullmatch(f.name) or _PREVIO.fullmatch(f.name)]
    archivos.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [{"nombre": f.name, "kb": round(f.stat().st_size / 1024),
             "fecha": datetime.fromtimestamp(f.stat().st_mtime).isoformat(sep=" ", timespec="minutes")}
            for f in archivos]


def leer(nombre: str) -> bytes:
    if nombre not in {r["nombre"] for r in listar()}:
        raise ValueError("ese respaldo ya no está en la carpeta")
    if db.PG:
        with db.conexion() as con:
            return bytes(con.execute("SELECT datos FROM archivos WHERE nombre = ?", (nombre,)).fetchone()["datos"])
    return (carpeta() / nombre).read_bytes()


def _importar(origen: sqlite3.Connection, tablas_origen: set):
    """Archivo SQLite (respaldo de la compu o del servidor) -> Postgres, todo en una transaccion."""
    tablas = [t for t in TABLAS if t not in SOLO_COMPU]
    with db.conexion() as con:
        con.execute(f"TRUNCATE {', '.join(tablas)} RESTART IDENTITY CASCADE")
        for t in tablas:
            if t in tablas_origen:
                en_pg = {f["column_name"] for f in con.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = ?", (t,)).fetchall()}
                cur = origen.execute(f"SELECT * FROM {t}")
                cols = [c[0] for c in cur.description]
                usar = [i for i, c in enumerate(cols) if c in en_pg]   # un respaldo viejo puede tener menos columnas
                filas = [tuple(f[i] for i in usar) for f in cur]
                if filas:
                    nombres = [cols[i] for i in usar]
                    con.executemany(f"INSERT INTO {t} ({', '.join(nombres)}) VALUES ({', '.join('?' * len(nombres))})",
                                    filas)
            if t in db.CON_ID:
                con.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {t}), 0) + 1, false)")


def restaurar(datos: bytes) -> dict:
    """Regresa todo al estado del respaldo. Antes guarda lo actual, por si fue un error."""
    try:
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            base = z.read("cotizador.db")
            logos = {n: z.read(n) for n in z.namelist() if _LOGO.fullmatch(n)}
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError("el archivo no es un respaldo del cotizador") from e
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "r.db"
        copia.write_bytes(base)
        with closing(sqlite3.connect(copia)) as origen:
            try:
                sano = origen.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                tablas = {f[0] for f in origen.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            except sqlite3.DatabaseError:
                sano, tablas = False, set()
            if not sano or not {"config", "productos", "cotizaciones", "partidas"} <= tablas:
                raise ValueError("el respaldo está dañado")
            previo = _crear(f"antes-de-restaurar-{datetime.now():%Y-%m-%d-%H%M%S}.zip")
            _podar(_PREVIO, CONSERVAR_PREVIOS)
            if db.PG:
                _importar(origen, tablas)
            else:
                with closing(sqlite3.connect(db.DB_PATH)) as destino:
                    origen.backup(destino)
    for nombre, contenido in logos.items():
        db.DATA_DIR.mkdir(parents=True, exist_ok=True)
        (db.DATA_DIR / nombre).write_bytes(contenido)
        if db.PG:
            db.guardar_archivo(nombre, contenido)
    db.inicializar()                  # un respaldo viejo puede no tener las tablas nuevas
    return {"previo": previo.name}
