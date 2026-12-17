"""Buscador de precios de Costco México (pintura, impermeabilizante, baños, calentadores).

La busqueda (https://www.costco.com.mx/search?text=<texto>) se arma con JavaScript
(Angular), asi que se abre con el Chrome/Edge instalado (Playwright, invisible) y se
leen las tarjetas <sip-product-list-item>.

Detalles verificados el 10-dic-2026:
- Costco no tiene cemento ni materiales de obra negra; sirve para pintura,
  impermeabilizante, inodoros, lavabos, calentadores, minisplits.
- Si no encuentra la palabra busca otra parecida ("tinaco" -> "tint") y lo avisa con
  'No encontramos resultados para "..."'; si no hay ni parecidas dice 'No se encontraron
  resultados'. Las dos se toman como sin resultados (ver base.leer_tarjetas).
- Mucho se vende por tarima: "Pallet de Impermeabilizante ..., 36 piezas". La
  presentacion se multiplica por las piezas (o queda en pza si no trae medida).
- Los precios incluyen envio y se necesita membresia para comprar.
"""
import re
from urllib.parse import quote

from .base import ResultadoProducto, Tienda, a_float, detectar_presentacion, en_hilo_navegador, leer_tarjetas

BASE_URL = "https://www.costco.com.mx"
SELECTOR_TARJETA = "sip-product-list-item"
_PRECIO = re.compile(r"^\$\s?([\d,]+(?:\.\d{1,2})?)$")
_PIEZAS = re.compile(r"\b(\d{1,4})\s*(?:piezas|pzas?|unidades)\b", re.IGNORECASE)
_RUIDO = {"incluye envío", "incluye envio", "agregar", "comparar", "cantidad", "1cantidad"}

_JS_TARJETAS = """
(sel) => [...document.querySelectorAll(sel)].map(c => {
  const enlaces = [...c.querySelectorAll('a[href*="/p/"]')];
  const conTexto = enlaces.find(a => a.innerText.trim().length > 5);
  return {
    texto: c.innerText,
    nombre: conTexto ? conTexto.innerText.trim() : '',
    href: enlaces.length ? enlaces[0].getAttribute('href') : '',
    imagen: c.querySelector('img')?.currentSrc || c.querySelector('img')?.getAttribute('src') || '',
  };
})
"""


def presentacion_costco(nombre: str):
    """'Pallet de Pintura 19 L, 36 piezas' -> (684, 'L'); '..., 36 piezas' -> (36, 'pza')."""
    cantidad, unidad = detectar_presentacion(nombre)
    m = _PIEZAS.search(nombre or "")
    piezas = int(m.group(1)) if m else 0
    if piezas > 1:
        if cantidad:
            return round(cantidad * piezas, 4), unidad
        return float(piezas), "pza"
    return cantidad, unidad


def _nombre_de_lineas(lineas: list[str]) -> str:
    candidatos = [x for x in lineas
                  if not _PRECIO.match(x) and x.lower() not in _RUIDO
                  and "★" not in x and not re.fullmatch(r"[\d.() ]+", x)]
    return max(candidatos, key=len) if candidatos else ""


def parsear_tarjetas(tarjetas: list[dict]) -> list[ResultadoProducto]:
    resultados, vistos = [], set()
    for t in tarjetas:
        lineas = [x.strip() for x in str(t.get("texto", "")).split("\n") if x.strip()]
        precios = [v for x in lineas if (m := _PRECIO.match(x)) and (v := a_float(m.group(1)))]
        nombre = (t.get("nombre") or "").strip() or _nombre_de_lineas(lineas)
        href = (t.get("href") or "").split("?")[0]
        if not precios or not nombre or not href or href in vistos:
            continue
        vistos.add(href)
        precio = min(precios)                   # con descuento aparecen los dos: gana el menor
        lista = max(precios) if max(precios) > precio else None
        presentacion, unidad = presentacion_costco(nombre)
        img = t.get("imagen") or ""
        resultados.append(ResultadoProducto(
            tienda=Costco.clave,
            tienda_nombre=Costco.nombre,
            nombre=nombre,
            precio=precio,
            precio_lista=lista,
            sku=href.rstrip("/").split("/")[-1],
            marca=nombre.split(",")[0].strip() if "," in nombre else "",
            url=BASE_URL + href if href.startswith("/") else href,
            imagen=BASE_URL + img if img.startswith("/") else img,
            presentacion=presentacion,
            unidad_presentacion=unidad,
        ))
    return resultados


class Costco(Tienda):
    clave = "costco"
    nombre = "Costco"

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        consulta = (consulta or "").strip()
        if not consulta:
            return []
        tarjetas = await en_hilo_navegador(
            leer_tarjetas, Costco.nombre, f"{BASE_URL}/search?text={quote(consulta)}", SELECTOR_TARJETA, _JS_TARJETAS)
        return parsear_tarjetas(tarjetas)[:limite]
