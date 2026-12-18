"""Clase base para los buscadores de precios."""
import asyncio
import contextlib
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

# Encabezados de un Chrome normal, para las tiendas que se leen sin abrir navegador.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-MX,es;q=0.9",
}


def a_float(valor) -> float | None:
    """'1,234.50' -> 1234.5; vacio, cero o texto -> None."""
    try:
        v = float(str(valor).replace(",", ""))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


@dataclass
class ResultadoProducto:
    tienda: str
    tienda_nombre: str
    nombre: str
    precio: float                 # precio de tienda (con IVA)
    sku: str = ""
    marca: str = ""
    url: str = ""
    imagen: str = ""
    precio_lista: float | None = None   # precio antes de promocion, si aplica
    presentacion: float | None = None   # p. ej. 25 (kg)
    unidad_presentacion: str | None = None
    precio_por_unidad: float | None = None  # p. ej. $/kg para comparar
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.presentacion is None:
            self.presentacion, self.unidad_presentacion = detectar_presentacion(self.nombre)
        if self.presentacion and self.precio:
            self.precio_por_unidad = round(self.precio / self.presentacion, 2)

    def a_dict(self) -> dict:
        return asdict(self)


class Tienda:
    clave = "base"
    nombre = "Tienda"
    usar_cache = True   # guardar resultados 6 h (ver buscar_en_todas)

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        raise NotImplementedError

    def clave_cache(self, cfg: dict) -> str:
        """Parte de la configuracion que cambia los precios (p. ej. la sucursal)."""
        return ""

    async def precio_actual(self, sku: str, nombre: str, cfg: dict) -> ResultadoProducto | None:
        """Precio actual de un producto ya guardado (para la actualizacion diaria)."""
        for consulta in (sku, nombre):
            if not consulta:
                continue
            for r in await self.buscar(consulta, cfg, limite=48):
                if sku and r.sku == sku:
                    return r
        return None


_PRESENTACION = re.compile(
    r"(?<![\d/.,])(\d+(?:[.,]\d+)?|\.\d+)\s*(kg|kgs|kilos?|g|gr|grs|l|lt|lts|litros?|ml|m2|m²|m|mts|metros?)\b",
    re.IGNORECASE,
)

_NORMALIZAR = {
    "kg": ("kg", 1), "kgs": ("kg", 1), "kilo": ("kg", 1), "kilos": ("kg", 1),
    "g": ("kg", 0.001), "gr": ("kg", 0.001), "grs": ("kg", 0.001),
    "l": ("L", 1), "lt": ("L", 1), "lts": ("L", 1), "litro": ("L", 1), "litros": ("L", 1),
    "ml": ("L", 0.001),
    "m2": ("m²", 1), "m²": ("m²", 1),
    "m": ("m", 1), "mts": ("m", 1), "metro": ("m", 1), "metros": ("m", 1),
}


# Hojas y rollos: "1.22 X 2.44 M", "122 X 244 CM", "1.22Mx2.44M", "244 X 115 X 5 CM"
_AREA = re.compile(
    r"(?<![\d/.,])(\d+(?:\.\d+)?)\s*(m|cm)?\s*x\s*(\d+(?:\.\d+)?)(?:\s*x\s*\d+(?:\.\d+)?)?\s*(mts?|m|cm)\b",
    re.IGNORECASE)
_PIEZAS = re.compile(r"\b(?:paquete|bolsa|caja)\b.*?\b(\d{2,5})\s*(?:piezas|pzas?)\b", re.IGNORECASE)
_PERFIL = re.compile(r"\b(?:perfil|poste|canal|canaleta|esquinero|angulo)\b", re.IGNORECASE)
_LARGO_CM = re.compile(r"((?:\d+(?:\.\d+)?\s*x\s*)+\d+(?:\.\d+)?)\s*cm\b", re.IGNORECASE)


def detectar_presentacion(nombre: str):
    """Saca la presentacion del nombre: 'CEMENTO GRIS 25 KG' -> (25.0, 'kg')."""
    nombre = nombre or ""
    # Hoja o rollo con sus dos lados (>= 90 cm cada uno): se compara por m2, no por metro.
    for m in () if _PERFIL.search(nombre) else _AREA.finditer(nombre):   # "POSTE CALIBRE 26 x 3.05 M" no es area
        fin = m.group(4).lower()
        f1, f2 = (0.01 if u == "cm" else 1 for u in ((m.group(2) or fin).lower(), fin))
        a, b = float(m.group(1)) * f1, float(m.group(3)) * f2   # "4.10 CM X 2.44 M" es un poste
        if a >= 0.9 and b >= 0.9:
            return round(a * b, 2), "m²"
    m = _PRESENTACION.search(nombre)
    if m:
        cantidad = float(m.group(1).replace(",", "."))
        unidad, factor = _NORMALIZAR.get(m.group(2).lower(), (None, None))
        if unidad and cantidad > 0:
            return round(cantidad * factor, 4), unidad
    # Perfiles con medidas en cm: "POSTE 6.35 X 2.85 X 305 CM" -> 3.05 m
    if _PERFIL.search(nombre) and (m := _LARGO_CM.search(nombre)):
        largo = max(float(x) for x in re.split(r"\s*x\s*", m.group(1), flags=re.IGNORECASE))
        if largo >= 200:
            return round(largo / 100, 2), "m"
    if m := _PIEZAS.search(nombre):     # "TORNILLOS ... PAQUETE DE 100 PIEZAS"
        return float(m.group(1)), "pza"
    return None, None


# Solo se leen textos y precios: sin tarjeta de video y sin un proceso aparte por cada anuncio o marco.
_LIGERO = ["--disable-gpu", "--disable-extensions", "--disable-site-isolation-trials", "--renderer-process-limit=1",
           "--blink-settings=imagesEnabled=false", "--mute-audio"]
_NO_BAJAR = {"image", "media", "font"}


async def _filtrar(ruta):
    """Deja pasar solo lo que hace falta para ver los precios."""
    if ruta.request.resource_type in _NO_BAJAR or _RASTREO.search(ruta.request.url):
        await ruta.abort()
    else:
        await ruta.continue_()


_RASTREO = re.compile(
    r"//[^/]*(?:google-analytics|googletagmanager|doubleclick|facebook|hotjar|clarity\.ms|tiktok|criteo|"
    r"bing\.com|newrelic|nr-data|dynatrace|qualtrics|pinterest)", re.IGNORECASE)


async def lanzar_navegador(p, tienda: str = "la tienda"):
    """Abre el Chrome o Edge instalado (invisible); si no hay, el Chromium de Playwright."""
    canales = ("chrome", "msedge", None)
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):      # instalado en Ubuntu: el incluido es mas ligero
        canales = (None, "chrome", "msedge")
    for canal in canales:
        try:
            return await p.chromium.launch(headless=True, channel=canal, args=_LIGERO)
        except Exception:  # noqa: BLE001 - probar el siguiente navegador
            continue
    raise RuntimeError(f"no se encontró Chrome ni Edge para abrir {tienda}")


# Costco usa las dos formas; Comex, la primera.
_SIN_RESULTADOS = re.compile(r"no (?:encontramos|se encontraron) resultados", re.IGNORECASE)


async def leer_tarjetas(tienda: str, url: str, selector: str, js: str) -> list[dict]:
    """Abre la busqueda en un navegador invisible y devuelve lo que `js` saca de cada tarjeta.

    Lista vacia = la tienda dijo que no encontro resultados (aunque muestre otros productos).
    Si no carga a tiempo se lanza un error, para no guardarlo en cache como "no hay".
    """
    try:
        from playwright.async_api import TimeoutError as PWTimeout
        from playwright.async_api import async_playwright
    except ImportError as e:
        raise RuntimeError("falta Playwright (pip install playwright)") from e

    async with async_playwright() as p:
        nav = await lanzar_navegador(p, tienda)
        try:
            pagina = await nav.new_page(locale="es-MX", service_workers="block")
            await pagina.route("**/*", _filtrar)
            await pagina.goto(url, wait_until="domcontentloaded", timeout=45000)
            await pagina.wait_for_function(
                """(sel) => document.querySelector(sel)
                    || /no (encontramos|se encontraron) resultados/i.test(document.body.innerText)""",
                arg=selector, timeout=20000)
            await pagina.wait_for_timeout(800)  # que terminen de pintarse los precios
            with contextlib.suppress(PWTimeout):   # a veces la tarjeta aparece antes que su precio
                await pagina.wait_for_function(
                    "(sel) => [...document.querySelectorAll(sel)].some(c => c.innerText.includes('$'))",
                    arg=selector, timeout=8000)
            if _SIN_RESULTADOS.search(await pagina.inner_text("body")):
                return []
            return await pagina.evaluate(js, selector)
        except PWTimeout:
            raise RuntimeError("la página tardó demasiado en responder") from None
        finally:
            await nav.close()


def _prioridad_baja():
    """En Linux el navegador hereda la prioridad de este hilo: que la ventana siempre vaya primero."""
    if sys.platform == "linux":
        with contextlib.suppress(OSError):
            os.setpriority(os.PRIO_PROCESS, 0, 10)      # 0 = solo este hilo


_HILO = ThreadPoolExecutor(1, thread_name_prefix="navegador", initializer=_prioridad_baja)


async def en_hilo_navegador(funcion, *args):
    """Corre una funcion async de Playwright en un hilo con su propio event loop.

    En Windows, Playwright necesita un ProactorEventLoop, pero uvicorn --reload usa
    SelectorEventLoop (y ahi Playwright falla con NotImplementedError). Abrir el
    navegador en un hilo aparte con el loop correcto funciona en ambos modos.

    Es un solo hilo: las busquedas hacen fila y nunca hay dos navegadores abiertos a la vez
    (cada uno ocupa cientos de MB y trababa las computadoras modestas).
    """
    def correr():
        loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        try:
            return loop.run_until_complete(funcion(*args))
        finally:
            loop.close()
    return await asyncio.get_running_loop().run_in_executor(_HILO, correr)
