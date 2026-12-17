"""Buscador de precios de Comex (pinturas e impermeabilizantes).

La pagina de busqueda (https://www.comex.com.mx/productos?buscar=<texto>)
arma los resultados con JavaScript, asi que se abre con un navegador real
invisible (Playwright con el Chrome o Edge que ya tiene la compu) y se leen
las tarjetas de producto tal como se ven en pantalla.

Cada tarjeta (div class="ProductCard_productCard__...") trae, en texto:
    nombre | [Ahorras $X] | [$precio_lista] | $precio | Ver detalles
Si hay dos precios, el primero es el de lista y el ultimo el de oferta.
Verificado el 10-dic-2026 (Vinimex Clasica 19 L = $4,066.00).
Tarda unos segundos por busqueda (abre un navegador).
"""
import re
from urllib.parse import quote

from .base import ResultadoProducto, Tienda, a_float, en_hilo_navegador, leer_tarjetas

BASE_URL = "https://www.comex.com.mx"
SELECTOR_TARJETA = '[class*="ProductCard_productCard"]'
_PRECIO = re.compile(r"^\$\s?([\d,]+(?:\.\d{1,2})?)$")

# Se ejecuta dentro de la pagina: devuelve el texto, enlace e imagen de cada tarjeta.
_JS_TARJETAS = """
(sel) => [...document.querySelectorAll(sel)].map(c => ({
  texto: c.innerText,
  href: c.querySelector('a[href]')?.getAttribute('href') || '',
  imagenes: [...c.querySelectorAll('img')].map(i => i.currentSrc || i.getAttribute('src') || ''),
}))
"""


def parsear_tarjetas(tarjetas: list[dict]) -> list[ResultadoProducto]:
    resultados, vistos = [], set()
    for t in tarjetas:
        lineas = [x.strip() for x in str(t.get("texto", "")).split("\n") if x.strip()]
        precios = [a_float(m.group(1)) for x in lineas if (m := _PRECIO.match(x))]
        precios = [p for p in precios if p]
        if not lineas or not precios:
            continue
        nombre = lineas[0]
        precio = precios[-1]
        lista = precios[0] if len(precios) > 1 and precios[0] > precio else None
        href = (t.get("href") or "").split("?")[0]
        if not href or href in vistos:
            continue
        vistos.add(href)
        # la primera imagen suele ser la etiqueta de promocion (/images/15-off.png)
        imgs = [i for i in t.get("imagenes") or []
                if i and not i.startswith("/images/") and "comex.com.mx/images/" not in i]
        img = imgs[0] if imgs else ""
        resultados.append(ResultadoProducto(
            tienda=Comex.clave,
            tienda_nombre=Comex.nombre,
            nombre=nombre,
            precio=precio,
            precio_lista=lista,
            sku=href.rstrip("/").split("/")[-1],
            marca="Comex",
            url=BASE_URL + href if href.startswith("/") else href,
            imagen=BASE_URL + img if img.startswith("/") else img,
        ))
    return resultados


class Comex(Tienda):
    clave = "comex"
    nombre = "Comex"

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        consulta = (consulta or "").strip()
        if not consulta:
            return []
        tarjetas = await en_hilo_navegador(
            leer_tarjetas, Comex.nombre, f"{BASE_URL}/productos?buscar={quote(consulta)}", SELECTOR_TARJETA, _JS_TARJETAS)
        return parsear_tarjetas(tarjetas)[:limite]
