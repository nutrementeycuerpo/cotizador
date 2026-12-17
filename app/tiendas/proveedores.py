"""Proveedores locales: busca en las listas de precios importadas (Excel/CSV).

No consulta internet: lee la tabla precios_proveedor (ver app/listas.py). Cada
resultado lleva el nombre del proveedor como tienda_nombre. El sku guardado es
"<proveedor>|<clave o nombre>" para que la actualizacion diaria tome el precio de
la lista mas reciente de ese mismo proveedor.
"""
from .. import db
from ..sugerencias import normalizar
from .base import ResultadoProducto, Tienda, detectar_presentacion


def _raices(palabra: str) -> set[str]:
    """'tubos' -> {'tubos','tubo'}; 'tableros' -> {'tableros','tablero','tabler'}."""
    r = {palabra}
    if len(palabra) > 3 and palabra.endswith("s"):
        r.add(palabra[:-1])
    if len(palabra) > 4 and palabra.endswith("es"):
        r.add(palabra[:-2])
    return r


def coincide_lista(consulta: str, texto: str) -> bool:
    """Cada palabra buscada (o su singular) debe ser inicio de alguna palabra del texto."""
    palabras = normalizar(texto).replace("-", " ").split()
    return all(any(p.startswith(r) for p in palabras for r in _raices(q))
               for q in normalizar(consulta).split())


def _resultado(fila) -> ResultadoProducto:
    cantidad, unidad = detectar_presentacion(fila["nombre"])
    if not cantidad and fila["unidad"]:
        cantidad, unidad = detectar_presentacion(fila["unidad"])
    return ResultadoProducto(
        tienda=Proveedores.clave,
        tienda_nombre=fila["proveedor"],
        nombre=fila["nombre"] + (f" ({fila['unidad']})" if fila["unidad"] else ""),
        precio=float(fila["precio"]),
        sku=f"{fila['proveedor']}|{fila['sku'] or fila['nombre']}",
        presentacion=cantidad,
        unidad_presentacion=unidad,
        extra={"proveedor": fila["proveedor"], "lista_del": fila["importado"], "unidad": fila["unidad"]},
    )


class Proveedores(Tienda):
    clave = "proveedores"
    nombre = "Proveedores locales"

    usar_cache = False  # es local e instantaneo, y una lista nueva debe verse al momento

    async def buscar(self, consulta: str, cfg: dict, limite: int = 24) -> list[ResultadoProducto]:
        consulta = (consulta or "").strip()
        if not consulta:
            return []
        with db.conexion() as con:
            filas = con.execute("SELECT * FROM precios_proveedor").fetchall()
        hallados = [f for f in filas
                    if coincide_lista(consulta, f"{f['nombre']} {f['unidad'] or ''} {f['sku'] or ''}")]
        hallados.sort(key=lambda f: float(f["precio"]))
        return [_resultado(f) for f in hallados[:max(limite, 48)]]

    async def precio_actual(self, sku: str, nombre: str, cfg: dict) -> ResultadoProducto | None:
        proveedor, _, clave = (sku or "").partition("|")
        if not proveedor or not clave:
            return None
        with db.conexion() as con:
            fila = con.execute(
                "SELECT * FROM precios_proveedor WHERE proveedor = ? AND (sku = ? OR (sku = '' AND nombre = ?)) "
                "ORDER BY id DESC LIMIT 1", (proveedor, clave, clave)).fetchone()
        return _resultado(fila) if fila else None
