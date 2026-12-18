"""Buscadores de precios por tienda.

Cada tienda es un modulo con una clase que hereda de `Tienda`.
Para agregar otra tienda (p. ej. Mercado Libre) se crea un archivo
nuevo en esta carpeta y se registra en TIENDAS.
"""
import asyncio
import os
import time

from ..consultas import traducir
from .base import Tienda
from .comex import Comex
from .construrama import Construrama
from .costco import Costco
from .homedepot import HomeDepot
from .proveedores import Proveedores

TIENDAS: dict[str, Tienda] = {
    HomeDepot.clave: HomeDepot(),
    Construrama.clave: Construrama(),
    Comex.clave: Comex(),
    Costco.clave: Costco(),
    Proveedores.clave: Proveedores(),
}

# Servidor con poca memoria: COTIZADOR_SIN_TIENDAS=comex,costco las quita del buscador (abren un navegador).
APAGADAS = {c.strip() for c in os.environ.get("COTIZADOR_SIN_TIENDAS", "").split(",") if c.strip()}


# Resultados guardados por (tienda, consulta, sucursal): repetir una busqueda es instantaneo.
# La actualizacion diaria NO usa este cache (llama a precio_actual directo).
CACHE_SEGUNDOS = 6 * 3600
_CACHE: dict[tuple, tuple[float, list]] = {}


def limpiar_cache():
    _CACHE.clear()


def listar_tiendas() -> list[dict]:
    return [{"clave": t.clave, "nombre": t.nombre} for t in TIENDAS.values() if t.clave not in APAGADAS]


def _clave_cache(t: Tienda, consulta: str, cfg: dict, limite: int) -> tuple:
    return (t.clave, " ".join(traducir(t.clave, consulta).lower().split()), t.clave_cache(cfg), limite)


async def precalentar(consultas: list[str], cfg: dict, claves=("comex", "costco"),
                      vigencia: float = CACHE_SEGUNDOS - 3600):
    """Deja buscadas de antemano las busquedas frecuentes en las tiendas lentas (abren navegador).

    Asi, en el servidor gratis (poca CPU), lo que Freddy busca seguido sale al instante.
    Solo vuelve a buscar lo que no esta en cache o esta por vencer. De una en una."""
    hechas = 0
    for consulta in consultas:
        for clave in claves:
            t = TIENDAS.get(clave)
            if not t or clave in APAGADAS or not t.usar_cache:
                continue
            guardado = _CACHE.get(_clave_cache(t, consulta, cfg, 24))
            if guardado and time.time() - guardado[0] < vigencia:
                continue
            await buscar_en_todas(consulta, cfg, [clave])
            hechas += 1
    return hechas


async def buscar_en_todas(consulta: str, cfg: dict, claves: list[str] | None = None,
                          limite: int = 24) -> dict:
    """Busca en varias tiendas al mismo tiempo. Si una falla, las demas siguen."""
    seleccion = [TIENDAS[c] for c in (claves or TIENDAS.keys()) if c in TIENDAS and c not in APAGADAS]

    async def una(t: Tienda):
        pedido = traducir(t.clave, consulta)     # "tabla roca" y "hojas de tablaroca" piden lo mismo
        clave_cache = _clave_cache(t, consulta, cfg, limite)
        guardado = _CACHE.get(clave_cache) if t.usar_cache else None
        if guardado and time.time() - guardado[0] < CACHE_SEGUNDOS:
            return t.clave, guardado[1], None
        try:
            lista = await t.buscar(pedido, cfg, limite)
        except Exception as e:  # noqa: BLE001 - queremos seguir con las demas tiendas
            return t.clave, [], f"{t.nombre}: {str(e) or type(e).__name__}"
        if not t.usar_cache:
            return t.clave, lista, None
        _CACHE[clave_cache] = (time.time(), lista)
        if len(_CACHE) > 500:  # no crecer sin limite: tirar las mas viejas
            for k in sorted(_CACHE, key=lambda k: _CACHE[k][0])[:100]:
                _CACHE.pop(k, None)
        return t.clave, lista, None

    resultados = await asyncio.gather(*(una(t) for t in seleccion))
    productos: list[dict] = []
    errores: list[str] = []
    for _clave, lista, error in resultados:
        productos.extend(p.a_dict() for p in lista)
        if error:
            errores.append(error)
    productos.sort(key=lambda p: (p["precio_por_unidad"] is None, p["precio_por_unidad"] or p["precio"]))
    return {"productos": productos, "errores": errores}
