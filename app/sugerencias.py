"""Sugerencias para el buscador mientras se escribe.

Orden de prioridad:
1. Busquedas que ya hizo el cliente (tabla `busquedas`, las mas usadas primero).
2. Nombres de productos guardados en su catalogo.
3. Lista base de materiales de remodelacion (abajo).
4. Home Depot (keywordSuggestionsByTerm) solo si no hay ninguna de las anteriores: responde
   rapido pero para materiales casi no sirve ("cemento" -> nada,
   "ceme" -> "cementerio halloween"), por eso va al final.

La comparacion ignora mayusculas y acentos, y cada palabra escrita debe ser
el inicio de alguna palabra de la sugerencia ("pint vin" -> "pintura vinilica").
"""
import time
import unicodedata
from urllib.parse import quote

import httpx

LISTA_BASE = [
    # Obra negra
    "cemento gris", "cemento blanco", "mortero", "cal hidratada", "arena", "grava",
    "block de concreto", "tabique rojo", "varilla corrugada", "alambre recocido",
    "malla electrosoldada", "armex", "castillo armado", "concreto premezclado",
    # Muros y plafones (lo que mas se cotiza)
    "tablaroca", "tablaroca resistente a humedad", "poste para tablaroca", "canal para tablaroca",
    "canal listón", "esquinero para tablaroca", "tornillo para tablaroca", "cinta para juntas",
    "redimix", "compuesto para juntas", "panel de yeso", "perfil galvanizado", "canal galvanizado",
    "pasta para muros", "yeso", "durock", "plafón reticular",
    # Pisos y recubrimientos
    "piso cerámico", "porcelanato", "azulejo", "adhesivo para piso",
    "pegazulejo", "boquilla", "boquilla blanca", "boquilla gris", "zoclo", "piso laminado", "piso vinílico",
    "nivelador de piso", "cuñas niveladoras",
    # Pintura e impermeabilizantes
    "pintura vinílica", "pintura vinílica blanca 19 L", "pintura vinílica 4 L", "pintura esmalte", "sellador", "primer", "thinner",
    "impermeabilizante acrílico", "impermeabilizante fibratado", "membrana de refuerzo",
    "rodillo", "brocha", "charola para pintura", "cinta masking",
    # Plomeria
    "tubo PVC", "tubo CPVC", "tubo de cobre", "codo PVC", "cople", "llave de paso",
    "tinaco", "cisterna", "calentador de agua", "boiler", "bomba de agua",
    "WC", "lavabo", "llave mezcladora", "regadera", "coladera", "céspol",
    "manguera para lavabo", "cinta teflón", "pegamento PVC",
    # Electrico
    "cable calibre 12", "cable calibre 14", "poliducto", "tubo conduit",
    "centro de carga", "pastilla termomagnética", "contacto", "apagador",
    "chalupa", "foco LED", "lámpara LED", "luminario", "extensión eléctrica",
    # Herreria, carpinteria, acabados
    "puerta de tambor", "chapa", "bisagra", "triplay", "MDF", "silicón",
    "sellador acrílico", "espuma de poliuretano", "taquete", "pija", "clavo",
    "ancla", "lija", "disco de corte",
    # Herramienta
    "nivel", "flexómetro", "llana", "cuchara de albañil", "carretilla",
    "taladro", "rotomartillo", "esmeriladora", "cortadora de azulejo",
]


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def coincide(consulta_norm: str, candidato: str) -> bool:
    """Cada palabra escrita debe ser inicio de alguna palabra del candidato."""
    palabras = normalizar(candidato).split()
    return all(any(p.startswith(q) for p in palabras) for q in consulta_norm.split())


def registrar_busqueda(con, termino: str):
    termino = " ".join(str(termino or "").split())
    if len(termino) < 2:
        return
    con.execute(
        "INSERT INTO busquedas (termino, veces) VALUES (?, 1) "
        "ON CONFLICT(termino) DO UPDATE SET veces = busquedas.veces + 1, "
        "ultima = datetime('now','localtime')",
        (termino.lower(),),
    )


def sugerencias_locales(con, consulta: str, limite: int = 8) -> list[dict]:
    q = normalizar(consulta)
    if not q:
        return []
    salida, vistos = [], set()

    def agregar(texto, fuente):
        n = normalizar(texto)
        if n and n != q and n not in vistos and coincide(q, texto):
            vistos.add(n)
            salida.append({"texto": texto, "fuente": fuente})

    for f in con.execute("SELECT termino FROM busquedas ORDER BY veces DESC, ultima DESC LIMIT 500"):
        agregar(f["termino"], "historial")
    for f in con.execute("SELECT nombre FROM productos ORDER BY actualizado DESC LIMIT 1000"):
        agregar(f["nombre"], "catalogo")
    for t in LISTA_BASE:
        agregar(t, "base")
    return salida[:limite]


_CACHE_HD: dict[str, tuple[float, list[str]]] = {}


async def sugerencias_homedepot(consulta: str) -> list[str]:
    """Pide sugerencias a Home Depot; si tarda o falla, regresa lista vacia."""
    clave = normalizar(consulta)
    if len(clave) < 3:
        return []
    ahora = time.time()
    if clave in _CACHE_HD and ahora - _CACHE_HD[clave][0] < 3600:
        return _CACHE_HD[clave][1]
    url = ("https://www.homedepot.com.mx/search/resources/store/10351/sitecontent/"
           "keywordSuggestionsByTerm/" + quote(clave))
    try:
        async with httpx.AsyncClient(timeout=1.5) as cliente:
            r = await cliente.get(url, params={"langId": "-5", "limit": "8"},
                                  headers={"Accept": "application/json",
                                           "User-Agent": "Mozilla/5.0"})
        datos = r.json() if r.status_code == 200 else {}
        terminos = [e["term"] for v in datos.get("suggestionView", [])
                    for e in v.get("entry", []) if e.get("term")]
    except Exception:  # noqa: BLE001 - las sugerencias nunca deben romper la busqueda
        terminos = []
    _CACHE_HD[clave] = (ahora, terminos)
    return terminos
