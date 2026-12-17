"""Base de datos del cotizador.

En la compu: SQLite (sqlite3 directo, sin instalar nada extra).
En el servidor (Render): Postgres de Supabase si existe DATABASE_URL. El resto del programa escribe
SQL de SQLite y `_traducir` lo pasa a Postgres; si agregas SQL nuevo, pruebalo con los dos
(tests/test_postgres.py).
"""
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# Instalado en la compu del cliente, los datos van aparte del programa (ver lanzador.py).
DATA_DIR = Path(os.environ.get("COTIZADOR_DATOS") or BASE_DIR / "datos")
DB_PATH = DATA_DIR / "cotizador.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
PG = bool(DATABASE_URL)
# Tablas con id automatico: en Postgres el INSERT lleva "RETURNING id" para que funcione cur.lastrowid.
CON_ID = {"productos", "historial_precios", "cotizaciones", "partidas", "precios_proveedor",
          "cambios_precio", "sucursales_propias"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS config (
    clave TEXT PRIMARY KEY,
    valor TEXT
);

CREATE TABLE IF NOT EXISTS productos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'material',      -- material | mano_obra | servicio
    unidad TEXT NOT NULL DEFAULT 'pza',
    categoria TEXT DEFAULT '',
    costo REAL NOT NULL DEFAULT 0,              -- precio de compra (como lo da la tienda, con IVA)
    margen REAL,                                -- % de ganancia; NULL = usar el margen general
    tienda TEXT DEFAULT '',                     -- homedepot, manual, ...
    sku TEXT DEFAULT '',
    url TEXT DEFAULT '',
    imagen TEXT DEFAULT '',
    actualizado TEXT DEFAULT (datetime('now','localtime')),
    precio_anterior REAL
);

CREATE TABLE IF NOT EXISTS historial_precios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    producto_id INTEGER NOT NULL REFERENCES productos(id) ON DELETE CASCADE,
    precio REAL NOT NULL,
    tienda TEXT,
    fecha TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS cotizaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folio TEXT,
    fecha TEXT DEFAULT (date('now','localtime')),
    cliente_nombre TEXT DEFAULT '',
    cliente_telefono TEXT DEFAULT '',
    cliente_correo TEXT DEFAULT '',
    cliente_direccion TEXT DEFAULT '',
    obra TEXT DEFAULT '',                       -- descripcion del trabajo
    notas TEXT DEFAULT '',
    descuento_pct REAL DEFAULT 0,
    anticipo_pct REAL DEFAULT 50,
    estado TEXT DEFAULT 'borrador',             -- borrador | enviada | aceptada | rechazada
    creada TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS partidas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cotizacion_id INTEGER NOT NULL REFERENCES cotizaciones(id) ON DELETE CASCADE,
    orden INTEGER DEFAULT 0,
    producto_id INTEGER REFERENCES productos(id) ON DELETE SET NULL,
    descripcion TEXT NOT NULL,
    unidad TEXT DEFAULT 'pza',
    cantidad REAL NOT NULL DEFAULT 1,
    costo REAL DEFAULT 0,                       -- costo unitario (con IVA, como en tienda)
    precio_unitario REAL NOT NULL DEFAULT 0     -- precio de venta unitario SIN IVA
);

CREATE TABLE IF NOT EXISTS busquedas (          -- para sugerir mientras se escribe
    termino TEXT PRIMARY KEY,
    veces INTEGER NOT NULL DEFAULT 1,
    ultima TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS precios_proveedor (   -- listas de precios importadas (Excel/CSV)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proveedor TEXT NOT NULL,
    nombre TEXT NOT NULL,
    unidad TEXT DEFAULT '',
    precio REAL NOT NULL,                       -- con IVA
    sku TEXT DEFAULT '',
    importado TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS cambios_precio (      -- cambios de la revision diaria que faltan de avisar
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    producto_id INTEGER NOT NULL REFERENCES productos(id) ON DELETE CASCADE,
    antes REAL NOT NULL,
    ahora REAL NOT NULL,
    fecha TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS sucursales_propias (   -- tiendas que el usuario agrega en el mapa
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tienda TEXT NOT NULL,
    nombre TEXT NOT NULL,
    direccion TEXT DEFAULT '',
    telefono TEXT DEFAULT '',
    lat REAL NOT NULL,
    lon REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS acceso_telefono (      -- contraseña para entrar desde el telefono (ver telefono.py)
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sal TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sesiones_telefono (
    huella TEXT PRIMARY KEY,
    vence REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS archivos (            -- solo servidor: logo y respaldos (su disco se borra)
    nombre TEXT PRIMARY KEY,
    datos BLOB NOT NULL,
    huella TEXT DEFAULT '',
    fecha TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_precios_proveedor ON precios_proveedor(proveedor);
"""

CONFIG_DEFAULT = {
    "empresa_nombre": "Mi Empresa de Remodelaciones",
    "empresa_responsable": "",
    "empresa_telefono": "",
    "empresa_correo": "",
    "empresa_direccion": "Puebla, Pue.",
    "empresa_rfc": "",
    "logo": "",
    "iva_pct": "16",
    "desglosar_iva": "1",
    "importe_redondeado": "0",     # con IVA incluido: 1 = cantidad x precio ya redondeado (cuadra a mano)
    "margen_pct": "25",
    "vigencia_dias": "15",
    "anticipo_pct": "50",
    "condiciones": (
        "Precios sujetos a cambio sin previo aviso una vez vencida la vigencia.\n"
        "Se requiere anticipo para iniciar los trabajos; el resto al finalizar.\n"
        "Cualquier trabajo adicional se cotiza por separado."
    ),
    # Tienda fisica de Home Depot de donde se toman los precios.
    # Se puede cambiar desde Configuracion (ver LEEME).
    # Puebla (mercado 170, mismos precios en las 4): 8735 Angelopolis,
    # 8768 Blvd. Norte, 8635 Villa Verde, 8639 Periferico. Tehuacan: 8698.
    "homedepot_tienda_id": "8735",
    "homedepot_tienda_nombre": "Angelópolis, Puebla",
    # Construrama: seccion del distribuidor en construrama.com/<seccion>/ (precios por distribuidor).
    "construrama_tienda": "puebla-oriente",
    "auto_actualizar": "1",
    "ultima_actualizacion": "",
    "ultimo_resultado": "",
    "apariencia": "",            # JSON de Configuracion > Apariencia (vacio = original)
    "pdf_color": "",             # "#rrggbb" (vacio = azul original)
    "intentos_hoy": "",          # "2026-12-10|2": vueltas de la revision diaria
}


def _conectar() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


# ---------------------------------------------------------------- Postgres
# Hora de Puebla: UTC-6 fijo (Mexico quito el horario de verano en 2022). No depende de que
# el servidor tenga la base de zonas horarias.
_LOCAL = "((now() AT TIME ZONE 'UTC') - INTERVAL '6 hours')"
_AHORA = f"to_char({_LOCAL}, 'YYYY-MM-DD HH24:MI:SS')"
_HOY = f"to_char({_LOCAL}, 'YYYY-MM-DD')"


def _traducir(sql: str, con_parametros: bool) -> str:
    """SQL de SQLite -> Postgres (solo lo que usa este programa)."""
    sql = sql.replace("datetime('now','localtime')", _AHORA).replace("date('now','localtime')", _HOY)
    if con_parametros:
        sql = sql.replace("%", "%%").replace("?", "%s")
    if re.match(r"\s*INSERT OR IGNORE", sql, re.I):
        sql = re.sub(r"OR IGNORE ", "", sql, count=1, flags=re.I) + " ON CONFLICT DO NOTHING"
    m = re.match(r"\s*INSERT INTO (\w+)", sql, re.I)
    if m and m.group(1).lower() in CON_ID and "RETURNING" not in sql.upper():
        sql += " RETURNING id"
    return sql


def _esquema_pg() -> str:
    e = ESQUEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
    e = re.sub(r"\bREAL\b", "DOUBLE PRECISION", e).replace(" BLOB ", " BYTEA ")
    return _traducir(e, False)


class Fila(dict):
    """Como sqlite3.Row: fila["columna"] y fila[0]."""
    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


def _fila(cursor):
    nombres = [c.name for c in cursor.description or []]
    return lambda valores: Fila(zip(nombres, valores))


class _Cursor:
    def __init__(self, cur, sql: str):
        self._cur = cur
        self.rowcount = cur.rowcount
        self.lastrowid = None
        if sql.rstrip().upper().endswith("RETURNING ID") and cur.description:
            fila = cur.fetchone()
            self.lastrowid = fila["id"] if fila else None

    def fetchone(self):
        return self._cur.fetchone() if self._cur.description else None

    def fetchall(self):
        return self._cur.fetchall() if self._cur.description else []

    def __iter__(self):
        return iter(self.fetchall())


class _ConPG:
    def __init__(self, con):
        self._con = con

    def execute(self, sql: str, parametros=()):
        sql = _traducir(sql, bool(parametros))
        cur = self._con.cursor(row_factory=_fila)
        cur.execute(sql, tuple(parametros) if parametros else None)
        return _Cursor(cur, sql)

    def executemany(self, sql: str, filas):
        cur = self._con.cursor()
        cur.executemany(_traducir(sql, True), [tuple(f) for f in filas])
        return cur

    def executescript(self, sql: str):
        self._con.execute(sql)

    def commit(self):
        self._con.commit()


_POOL = None
_POOL_CANDADO = threading.Lock()


def _pool():
    global _POOL
    with _POOL_CANDADO:
        if _POOL is None:
            from psycopg_pool import ConnectionPool
            # prepare_threshold=None: el pooler de Supabase no admite sentencias preparadas.
            _POOL = ConnectionPool(DATABASE_URL, min_size=1, max_size=4, open=True, timeout=30,
                                   kwargs={"prepare_threshold": None, "connect_timeout": 15},
                                   check=ConnectionPool.check_connection)
        return _POOL


@contextmanager
def conexion():
    if PG:
        with _pool().connection() as con:      # commit al salir bien, rollback si hubo error
            yield _ConPG(con)
        return
    con = _conectar()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def guardar_archivo(nombre: str, datos: bytes, huella: str = ""):
    with conexion() as con:
        con.execute("INSERT INTO archivos (nombre, datos, huella) VALUES (?, ?, ?) "
                    "ON CONFLICT(nombre) DO UPDATE SET datos = excluded.datos, huella = excluded.huella, "
                    "fecha = datetime('now','localtime')", (nombre, datos, huella))


def inicializar():
    with conexion() as con:
        con.executescript(_esquema_pg() if PG else ESQUEMA)
        for clave, valor in CONFIG_DEFAULT.items():
            con.execute(
                "INSERT OR IGNORE INTO config (clave, valor) VALUES (?, ?)",
                (clave, valor),
            )
    if PG:
        # El disco del servidor se borra en cada arranque: el logo vive en la base.
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with conexion() as con:
            for f in con.execute("SELECT nombre, datos FROM archivos WHERE nombre LIKE 'logo.%'").fetchall():
                (DATA_DIR / f["nombre"]).write_bytes(bytes(f["datos"]))


def leer_config() -> dict:
    with conexion() as con:
        filas = con.execute("SELECT clave, valor FROM config").fetchall()
    cfg = dict(CONFIG_DEFAULT)
    cfg.update({f["clave"]: f["valor"] for f in filas})
    return cfg


def guardar_config(valores: dict):
    with conexion() as con:
        for clave, valor in valores.items():
            if clave in CONFIG_DEFAULT:
                con.execute(
                    "INSERT INTO config (clave, valor) VALUES (?, ?) "
                    "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                    (clave, "" if valor is None else str(valor)),
                )


def filas_a_dicts(filas) -> list[dict]:
    return [dict(f) for f in filas]
