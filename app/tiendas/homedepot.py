"""Buscador de precios de The Home Depot Mexico.

La pagina de busqueda (https://www.homedepot.com.mx/s/<texto>) es una app
Next.js: los productos y sus precios vienen en un JSON dentro de
<script id="__NEXT_DATA__">. Lo leemos de ahi, que es mucho mas estable
que leer el HTML visual.

El precio depende de la tienda fisica seleccionada (cookie
WC_DefaultStore_10351 + geoLocationHDP). Por eso se configura el id de la
tienda de Puebla.
"""
import json
import re
import time
from urllib.parse import quote

import httpx

from .base import HEADERS, ResultadoProducto, Tienda, a_float, en_hilo_navegador, lanzar_navegador

BASE_URL = "https://www.homedepot.com.mx"
CDN_IMG = "https://cdn.homedepot.com.mx/"

_NEXT_DATA = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL
)


def cookies_tienda(tienda_id: str) -> dict:
    """Cookies que eligen la tienda fisica.

    Verificado el 10-dic-2026: Home Depot ignora WC_DefaultStore_10351 si no
    viene tambien geoLocationHDP con el mismo stLocId (sin ella devuelve los
    precios de la tienda por defecto, 8702 Coapa CDMX).
    """
    if not tienda_id:
        return {}
    geo = json.dumps({"stLocId": tienda_id, "hasPreviousAnswer": True},
                     separators=(",", ":"))
    return {"WC_DefaultStore_10351": tienda_id, "geoLocationHDP": geo}


class BloqueoTienda(Exception):
    """La tienda no devolvio datos (bloqueo, cambio de pagina, etc.)."""


def _precio_de(p: dict, tienda_id: str):
    """Devuelve (precio_actual, precio_lista) de un producto del JSON."""
    oferta = lista = None
    for pr in p.get("price") or []:
        if not isinstance(pr, dict):
            continue
        if pr.get("usage") == "Offer":
            oferta = a_float(pr.get("value"))
        elif pr.get("usage") == "Display":
            lista = a_float(pr.get("value"))

    # Precio especifico de la tienda fisica, si viene.
    por_tienda = a_float(p.get(f"x_prices.{tienda_id}.mxn"))
    if por_tienda is None:
        for k, v in p.items():
            if k.startswith("x_prices.") and k.endswith(".mxn"):
                por_tienda = a_float(v)
                break

    actual = por_tienda or oferta or lista
    if lista and actual and lista > actual:
        return actual, lista
    return actual, None


def _existencias(p: dict) -> dict:
    """Existencias de la tienda elegida y de toda la zona.

    Home Depot manda `inventories.<id interno de tienda>.quantity` (solo de la
    tienda elegida) e `inventories.M<mercado>.quantity` (todas las de la zona,
    p. ej. M170 = Puebla). Verificado el 10-dic-2026.
    """
    extra = {}
    for k, v in p.items():
        if k.startswith("inventories.") and k.endswith(".quantity"):
            ident = k.split(".")[1]
            try:
                n = int(float(v))
            except (TypeError, ValueError):
                continue
            clave = "existencias_zona" if ident.startswith("M") else "existencias"
            if n >= 1_000_000:
                # Home Depot usa ~2147483600 para "surtido sin limite" (p. ej. cemento a granel)
                extra[clave + "_ilimitadas"] = True
            else:
                extra[clave] = n
    return extra


def _color(p: dict) -> str:
    """Color que publica la ficha: "Blanco mate", "Negro", "Entintable en colores oscuros"...
    Muchos esmaltes no lo dicen en el nombre (verificado el 10-dic-2026)."""
    for a in p.get("attributes") or []:
        if isinstance(a, dict) and a.get("identifier") == "COLOR":
            for v in a.get("values") or []:
                valor = v.get("value") if isinstance(v, dict) else None
                if isinstance(valor, list):
                    valor = valor[0] if valor else None
                if valor:
                    return str(valor).strip()
    return ""


def _buscar_productos(obj, encontrados: dict):
    """Recorre el JSON y junta todo lo que parezca producto con precio."""
    if isinstance(obj, list):
        for v in obj:
            _buscar_productos(v, encontrados)
    elif isinstance(obj, dict):
        if obj.get("partNumber") and obj.get("name") and (
            "price" in obj or any(k.startswith("x_prices.") for k in obj)
        ):
            encontrados.setdefault(str(obj["partNumber"]), obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _buscar_productos(v, encontrados)


def parsear_html(html: str, tienda_id: str) -> list[ResultadoProducto]:
    m = _NEXT_DATA.search(html)
    if not m:
        raise BloqueoTienda("la pagina no trae datos de productos (posible bloqueo)")
    datos = json.loads(m.group(1))

    encontrados: dict[str, dict] = {}
    _buscar_productos(datos, encontrados)

    resultados = []
    for p in encontrados.values():
        precio, precio_lista = _precio_de(p, tienda_id)
        if not precio:
            continue
        if str(p.get("buyable", "true")).lower() == "false":
            continue
        href = (p.get("seo") or {}).get("href") or ""
        extra = _existencias(p)
        color = _color(p)
        if color:
            extra["color"] = color
        img = p.get("thumbnailRaw") or ""
        resultados.append(ResultadoProducto(
            tienda=HomeDepot.clave,
            tienda_nombre=HomeDepot.nombre,
            nombre=str(p.get("name", "")).strip(),
            precio=precio,
            precio_lista=precio_lista,
            sku=str(p.get("partNumber")),
            marca=str(p.get("manufacturer") or ""),
            url=(BASE_URL + href) if href.startswith("/") else href,
            imagen=(CDN_IMG + img) if img and not img.startswith("http") else img,
            extra=extra,
        ))
    for r in resultados:
        # Las hojas de tablaroca que no dicen medida son de la estandar 1.22 x 2.44 m
        # (confirmado en la ficha de las dos que hay, 10-dic-2026).
        if r.presentacion is None and r.nombre.upper().startswith("PANEL DE YESO"):
            r.presentacion, r.unidad_presentacion = 2.98, "m²"
            r.precio_por_unidad = round(r.precio / 2.98, 2)
            r.extra["medida_supuesta"] = "1.22 × 2.44 m"
    return resultados


async def _descargar_httpx(url: str, tienda_id: str) -> str:
    cookies = cookies_tienda(tienda_id)
    async with httpx.AsyncClient(headers=HEADERS, cookies=cookies, timeout=25,
                                 follow_redirects=True) as cliente:
        r = await cliente.get(url)
    if r.status_code in (403, 429):
        raise BloqueoTienda(f"Home Depot respondio {r.status_code}")
    r.raise_for_status()
    return r.text


async def _descargar_navegador(url: str, tienda_id: str) -> str:
    """Plan B: abrir la pagina con un navegador real (Playwright), si esta instalado."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        raise BloqueoTienda(
            "Home Depot bloqueo la consulta directa. Instala Playwright "
            "(pip install playwright) para usar el modo navegador."
        ) from e
    async with async_playwright() as p:
        nav = await lanzar_navegador(p, "Home Depot")
        try:
            ctx = await nav.new_context(user_agent=HEADERS["User-Agent"], locale="es-MX")
            await ctx.add_cookies([
                {"name": k, "value": v, "domain": ".homedepot.com.mx", "path": "/"}
                for k, v in cookies_tienda(tienda_id).items()
            ])
            pagina = await ctx.new_page()
            await pagina.goto(url, wait_until="domcontentloaded", timeout=45000)
            return await pagina.content()
        finally:
            await nav.close()


class HomeDepot(Tienda):
    clave = "homedepot"
    nombre = "Home Depot"

    def clave_cache(self, cfg: dict) -> str:
        return str(cfg.get("homedepot_tienda_id") or "")

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        consulta = (consulta or "").strip()
        if not consulta:
            return []
        tienda_id = str(cfg.get("homedepot_tienda_id") or "").strip()
        url = f"{BASE_URL}/s/{quote(consulta)}"

        try:
            html = await _descargar_httpx(url, tienda_id)
            resultados = parsear_html(html, tienda_id)
        except BloqueoTienda:
            html = await en_hilo_navegador(_descargar_navegador, url, tienda_id)
            resultados = parsear_html(html, tienda_id)

        return resultados[:limite]


# ---------------------------------------------------------------- sucursales (mapa)
URL_SUCURSALES = BASE_URL + "/StoreLocatorStateCitiesList.json"
_CACHE_SUC: dict = {"t": 0.0, "datos": []}


_MOJIBAKE = re.compile("[\u00c2-\u00f4][\u0080-\u00bf\u2018-\u203a\u0152-\u0178\u0192\u02c6\u02dc\u20ac\u2122]+")


def _arreglar_texto(t) -> str:
    """El JSON del localizador mezcla Latin-1 y UTF-8: 'PerifÃ©rico' -> 'Periférico'."""
    def arreglar(m):
        try:
            crudo = m.group(0).encode("cp1252")
        except UnicodeEncodeError:
            return m.group(0)
        # Decodifica lo que sea UTF-8 valido; los bytes sueltos regresan como estaban.
        texto = crudo.decode("utf-8", errors="surrogateescape")
        return "".join(bytes([ord(c) - 0xDC00]).decode("cp1252", errors="replace")
                       if "\udc80" <= c <= "\udcff" else c for c in texto)
    # Un mismo texto puede traer las dos codificaciones (y hasta doble): se corrige cada
    # pedazo "Ã³" por separado, repitiendo mientras siga cambiando ("Ãƒ³" -> "Ã³" -> "ó").
    t = str(t or "").strip()
    for _ in range(3):
        nuevo = _MOJIBAKE.sub(arreglar, t)
        if nuevo == t:
            break
        t = nuevo
    return t


def parsear_sucursales(crudo: bytes) -> list[dict]:
    datos = json.loads(crudo.decode("cp1252", errors="replace"), strict=False)
    salida, vistos = [], set()

    def rec(o):
        if isinstance(o, dict):
            if o.get("stLocId") and o.get("latitude") and o.get("storeName"):
                sid = str(o["stLocId"])
                if sid not in vistos:
                    vistos.add(sid)
                    try:
                        lat, lon = float(o["latitude"]), float(o["longitude"])
                    except (TypeError, ValueError):
                        return
                    salida.append({
                        "id": sid,
                        "nombre": _arreglar_texto(o["storeName"]),
                        "estado": _arreglar_texto(o.get("stLocName")),
                        "ciudad": _arreglar_texto(o.get("city")),
                        "direccion": ", ".join(x for x in (_arreglar_texto(o.get("address1")),
                                                           _arreglar_texto(o.get("address2"))) if x),
                        "cp": _arreglar_texto(o.get("zipcode")),
                        "telefono": _arreglar_texto(o.get("phone")),
                        "lat": lat, "lon": lon,
                    })
                return
            for v in o.values():
                rec(v)
        elif isinstance(o, list):
            for v in o:
                rec(v)

    rec(datos)
    return salida


async def sucursales(estado: str = "") -> list[dict]:
    """Tiendas fisicas de Home Depot con coordenadas (se descarga 1 vez al dia)."""
    if time.time() - _CACHE_SUC["t"] > 24 * 3600 or not _CACHE_SUC["datos"]:
        async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as c:
            r = await c.get(URL_SUCURSALES)
        r.raise_for_status()
        _CACHE_SUC.update(t=time.time(), datos=parsear_sucursales(r.content))
    datos = _CACHE_SUC["datos"]
    if estado:
        e = estado.lower()
        datos = [d for d in datos if d["estado"].lower() == e]
    return datos
