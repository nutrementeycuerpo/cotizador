"""Pasar los datos de la compu (respaldo SQLite) al servidor (Postgres).

Necesita un Postgres vacio:  DATABASE_URL=postgresql://... python tests/test_postgres.py
(las demas pruebas tambien corren con DATABASE_URL puesto).
"""
import io
import os
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if not os.environ.get("DATABASE_URL"):
    sys.exit("Falta DATABASE_URL (un Postgres vacio de prueba)")

_tmp = tempfile.mkdtemp()
os.environ["COTIZADOR_DATOS"] = _tmp

from app import db, respaldo  # noqa: E402


def _respaldo_de_la_compu() -> bytes:
    """Un .zip como el que hace el programa instalado: base SQLite + logo."""
    ruta = Path(_tmp) / "compu.db"
    with sqlite3.connect(ruta) as con:
        con.executescript(db.ESQUEMA)
        con.execute("INSERT INTO config (clave, valor) VALUES ('empresa_nombre', 'Remodelaciones de prueba')")
        con.execute("INSERT INTO config (clave, valor) VALUES ('logo', 'logo.png')")
        con.execute("INSERT INTO productos (id, nombre, costo, tienda) VALUES (7, 'Tablaroca 1.22x2.44', 189.5, 'homedepot')")
        con.execute("INSERT INTO cotizaciones (id, folio, cliente_nombre) VALUES (3, 'COT-2026-0003', 'Cliente')")
        con.execute("INSERT INTO partidas (cotizacion_id, producto_id, descripcion, cantidad, precio_unitario) "
                    "VALUES (3, 7, 'Tablaroca', 10, 200)")
        con.execute("INSERT INTO acceso_telefono (id, sal, hash) VALUES (1, 'x', 'y')")   # no debe pasar
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(ruta, "cotizador.db")
        z.writestr("logo.png", b"\x89PNG prueba")
    return buf.getvalue()


def test_de_la_compu_al_servidor():
    assert db.PG
    db.inicializar()
    respaldo.restaurar(_respaldo_de_la_compu())
    cfg = db.leer_config()
    assert cfg["empresa_nombre"] == "Remodelaciones de prueba" and cfg["margen_pct"] == "25"
    with db.conexion() as con:
        assert con.execute("SELECT costo FROM productos WHERE id = 7").fetchone()["costo"] == 189.5
        assert con.execute("SELECT COUNT(*) AS n FROM partidas").fetchone()[0] == 1
        assert con.execute("SELECT 1 FROM acceso_telefono").fetchone() is None
        # los id nuevos siguen despues de los que vinieron
        assert con.execute("INSERT INTO productos (nombre) VALUES (?)", ("Nuevo",)).lastrowid == 8
        assert con.execute("INSERT INTO cotizaciones (folio) VALUES (?)", ("COT-2026-0004",)).lastrowid == 4
    # el logo vive en la base: un servidor recien arrancado (disco vacio) lo recupera
    (Path(_tmp) / "logo.png").unlink()
    db.inicializar()
    assert (Path(_tmp) / "logo.png").read_bytes() == b"\x89PNG prueba"
    # y de regreso: el respaldo del servidor se abre como SQLite
    nombre = respaldo.respaldar(forzar=True).name
    with zipfile.ZipFile(io.BytesIO(respaldo.leer(nombre))) as z:
        (Path(_tmp) / "de_vuelta.db").write_bytes(z.read("cotizador.db"))
    with sqlite3.connect(Path(_tmp) / "de_vuelta.db") as con:
        assert con.execute("SELECT nombre FROM productos WHERE id = 8").fetchone()[0] == "Nuevo"


if __name__ == "__main__":
    test_de_la_compu_al_servidor()
    print("OK test_de_la_compu_al_servidor")
