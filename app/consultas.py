"""Traduce lo que escribe el usuario a como le dice cada tienda.

Cada tienda nombra distinto lo mismo: la hoja de tablaroca en Home Depot es "panel de
yeso"; Comex no dice "pintura" en sus productos sino la linea (vinilicas, esmaltes);
Costco mezcla cualquier cosa si la busqueda es larga. La pantalla ordena despues por lo
que el usuario escribio (relevancia() en static/index.html), asi que aqui solo importa
traer buenos candidatos. Verificado en vivo el 10-dic-2026.
"""
import re

from .sugerencias import normalizar

_TABLAROCA = re.compile(r"\b(?:tabla[\s-]?rr?oca|drywall|(?:panel|placa|hoja)s? de yeso)s?\b")
_HOJA = {"hoja", "hojas", "placa", "placas", "panel", "paneles", "de", "para", "tablaroca"}
_PERFIL = re.compile(r"(?:poste|canal|canaleta|esquinero|perfil)(?:e?s)?$")
_JUNTAS = re.compile(r"\b(?:redimix|redi mix|ready mix|(?:pasta|compuesto) para (?:juntas|tablaroca))\b")
_MEDIDA = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:kgs?|kilos?|g|grs?|lts?|l|litros?|ml|m2|m|mts?|metros?|galon(?:es)?)\b")
_BOQUILLA_USO = re.compile(r"\b(?:para|de)\s+(?:piso|azulejo|porcelanato|ceramica|loseta|bano)s?\b")
# Palabras que acompañan a "pintura" sin cambiar de producto (color, lugar, envase)
_PINTURA_COMUN = {"pintura", "pinturas", "vinilica", "vinilicas", "vinil", "acrilica", "blanca", "blanco", "para",
                  "de", "interior", "interiores", "exterior", "exteriores", "muro", "muros", "pared", "paredes",
                  "casa", "cubeta", "cubetas", "galon", "bote", "color", "lavable", "mate", "satinada"}
_VACIAS = {"de", "del", "para", "con", "y", "el", "la", "en"}


def traducir(tienda: str, consulta: str) -> str:
    """Devuelve el texto que conviene mandar a esa tienda (o el mismo si no hay regla)."""
    original = " ".join((consulta or "").split())
    q = _TABLAROCA.sub("tablaroca", normalizar(original))
    palabras = q.split()

    if _JUNTAS.search(q):
        return {"homedepot": "compuesto para panel de yeso", "construrama": "compuesto"}.get(tienda, original)

    if "tablaroca" in palabras:
        if set(palabras) <= _HOJA and tienda in ("homedepot", "construrama"):
            return "panel de yeso"       # quiere la hoja, no pijas ni espatulas
        perfil = next((w for w in palabras if _PERFIL.match(w)), None)
        if perfil and tienda == "homedepot":
            return f"{perfil} panel de yeso"
        return q

    if "boquilla" in palabras or "boquillas" in palabras:
        q = " ".join(_BOQUILLA_USO.sub(" ", q).split())   # la misma sirve para piso y azulejo
        return q if tienda != "costco" else _corta(q)

    if tienda == "homedepot" and "esmalte" in palabras:
        return " ".join(w for w in _MEDIDA.sub(" ", q).split() if w not in ("pintura", "pinturas", "de"))
    if tienda == "homedepot" and "vinilica" in palabras:
        return q.replace("vinilica", "vinil acrilica")

    if tienda == "comex" and palabras and palabras[0] in ("pintura", "pinturas"):
        resto = _MEDIDA.sub(" ", q).split()
        if "esmalte" in resto:
            return _esmalte_comex(q)
        if set(resto) <= _PINTURA_COMUN:
            return "vinilica"

    if tienda == "comex" and "esmalte" in palabras and {"blanco", "blanca", "negro", "negra"} & set(palabras):
        return _esmalte_comex(q)         # cada esmalte de Comex se pide en el color que sea

    if tienda == "costco":
        return _corta(q)
    return original


def _esmalte_comex(q: str) -> str:
    """Con la medida, Comex si incluye sus esmaltes Velmar (los mas baratos); con "esmalte" solo, no."""
    medida = _MEDIDA.search(q)
    return f"esmalte {medida.group(0).strip()}" if medida else "esmalte"


def _corta(q: str) -> str:
    """Sin medidas y con dos palabras cuando mucho."""
    utiles = [w for w in _MEDIDA.sub(" ", q).split() if w not in _VACIAS]
    return " ".join(utiles[:2]) or q
