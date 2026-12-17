"""Sucursales de todas las tiendas para el mapa.

`sucursales.json` trae las del estado de Puebla (ver LEEME, "Mapa de tiendas"):
  - Comex y Costco: de su propio localizador de tiendas.
  - Construrama: de OpenStreetMap (su pagina no publica las direcciones).
  - Home Depot: copia de respaldo; la lista al dia se pide a su pagina cada vez.
Las que agrega el usuario en el mapa van en la tabla `sucursales_propias`.
"""
import json
from functools import lru_cache
from pathlib import Path

from . import db
from .tiendas import homedepot

ARCHIVO = Path(__file__).with_name("sucursales.json")


@lru_cache(maxsize=1)
def _guardadas() -> list[dict]:
    return json.loads(ARCHIVO.read_text(encoding="utf-8"))


async def todas(estado: str = "Puebla") -> list[dict]:
    """[{tienda, id, nombre, ciudad, direccion, telefono, lat, lon}]"""
    fijas = _guardadas()
    try:
        hd = [{"tienda": "homedepot", **s} for s in await homedepot.sucursales(estado)]
    except Exception as e:  # noqa: BLE001 - sin internet o la pagina cambio: sirve la copia
        print(f"sucursales de Home Depot: se usa la copia guardada ({e})")
        hd = []
    if hd:
        fijas = [s for s in fijas if s["tienda"] != "homedepot"]
    with db.conexion() as con:
        propias = db.filas_a_dicts(con.execute("SELECT * FROM sucursales_propias ORDER BY nombre").fetchall())
    return hd + fijas + [{**p, "id": f"propia{p['id']}", "ciudad": "", "propia": p["id"]} for p in propias]
