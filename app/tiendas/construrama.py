"""Buscador de precios de Construrama (red de distribuidores de Cemex).

Cada distribuidor tiene su propia seccion del sitio, por ejemplo
https://www.construrama.com/puebla-oriente/ . Sin elegir distribuidor la pagina
no muestra precios ("Elige una tienda para ver el precio del producto"), por
eso el distribuidor es configurable (`construrama_tienda`).

La busqueda (<seccion>/search/?text=...) trae cada producto en una etiqueta
<cma-card ... currentprice="$131.25" originalprice="" productCode="..."> con
la marca y el nombre en <span slot="brand"> y <span slot="title">.

robots.txt de Construrama pide 10 s entre paginas: se respeta con una pausa
minima entre consultas (importa sobre todo en la actualizacion diaria).
Verificado el 10-dic-2026 con puebla-oriente.
"""
import asyncio
import html as html_lib
import re
import time
from urllib.parse import quote_plus

import httpx

from .base import HEADERS, ResultadoProducto, Tienda

BASE_URL = "https://www.construrama.com"
TIENDA_DEFAULT = "puebla-oriente"
PAUSA_MIN = 10.0  # segundos entre consultas (Crawl-delay de su robots.txt)

_CARD = re.compile(r"<cma-card\b([^>]*)>(.*?)</cma-card>", re.DOTALL | re.IGNORECASE)
_ATTR = re.compile(r'([a-zA-Z_-]+)="([^"]*)"')
_SLOT = re.compile(r'<span[^>]*slot="(brand|title)"[^>]*>(.*?)</span>', re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")
_TONELADA = re.compile(r",\s*tonelada\s*$", re.IGNORECASE)

_candado = asyncio.Lock()
_ultima_consulta = 0.0


def _dinero(texto: str):
    try:
        v = float(re.sub(r"[^\d.]", "", texto or ""))
        return v if v > 0 else None
    except ValueError:
        return None


def _texto(fragmento: str) -> str:
    return " ".join(html_lib.unescape(_TAGS.sub(" ", fragmento)).split())


def parsear_html(html: str) -> list[ResultadoProducto]:
    resultados = []
    for attrs_txt, cuerpo in _CARD.findall(html):
        attrs = {k.lower(): html_lib.unescape(v) for k, v in _ATTR.findall(attrs_txt)}
        precio = _dinero(attrs.get("currentprice", ""))
        if not precio:
            continue
        lista = _dinero(attrs.get("originalprice", ""))
        slots = {k: _texto(v) for k, v in _SLOT.findall(cuerpo)}
        nombre = slots.get("title", "")
        if not nombre:
            continue
        # "..., Tonelada": el precio es por tonelada aunque el nombre diga "Saco 50Kg"
        por_tonelada = bool(_TONELADA.search(nombre))
        link = attrs.get("productlink", "")
        img = attrs.get("imgurl", "")
        resultados.append(ResultadoProducto(
            tienda=Construrama.clave,
            tienda_nombre=Construrama.nombre,
            nombre=nombre,
            precio=precio,
            precio_lista=lista if lista and lista > precio else None,
            sku=attrs.get("productcode", ""),
            marca=slots.get("brand", ""),
            url=(BASE_URL + link) if link.startswith("/") else link,
            imagen=(BASE_URL + img) if img.startswith("/") else img,
            **({"presentacion": 1000.0, "unidad_presentacion": "kg"} if por_tonelada else {}),
        ))
    return resultados


async def _descargar(url: str) -> str:
    global _ultima_consulta
    async with _candado:
        espera = PAUSA_MIN - (time.monotonic() - _ultima_consulta)
        if espera > 0:
            await asyncio.sleep(espera)
        try:
            async with httpx.AsyncClient(headers=HEADERS, timeout=30,
                                         follow_redirects=True) as cliente:
                r = await cliente.get(url)
        finally:
            _ultima_consulta = time.monotonic()
    if r.status_code == 404:
        raise TiendaNoEncontrada()
    r.raise_for_status()
    return r.text


class TiendaNoEncontrada(Exception):
    pass


class Construrama(Tienda):
    clave = "construrama"
    nombre = "Construrama"

    def clave_cache(self, cfg: dict) -> str:
        return str(cfg.get("construrama_tienda") or TIENDA_DEFAULT)

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        consulta = (consulta or "").strip()
        if not consulta:
            return []
        tienda = str(cfg.get("construrama_tienda") or TIENDA_DEFAULT).strip().strip("/")
        url = f"{BASE_URL}/{tienda}/search/?text={quote_plus(consulta)}"
        try:
            html = await _descargar(url)
        except TiendaNoEncontrada:
            raise RuntimeError(f"no existe la tienda '{tienda}' (revisa Configuración)") from None
        return parsear_html(html)[:limite]
