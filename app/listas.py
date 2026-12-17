"""Listas de precios de proveedores (Excel o CSV).

Para tiendas fisicas o distribuidores sin pagina web: el proveedor manda su lista
(Excel/CSV) y se importa. Luego sus productos salen en el buscador junto con las
tiendas en linea (tienda "proveedores", ver app/tiendas/proveedores.py).

Las columnas se detectan solas por el encabezado (Descripcion / Precio / Unidad /
Clave...). Si no hay encabezado, se toma como nombre la columna con mas texto y
como precio la ultima columna con numeros.
"""
import csv
import io
import re

from .sugerencias import normalizar

ENCABEZADOS = {
    "nombre": ("descripcion", "producto", "nombre", "articulo", "concepto", "material", "detalle"),
    "precio": ("precio", "costo", "importe", "p.u", "pu", "p/u", "tarifa", "valor"),
    "unidad": ("unidad", "u.m", "um", "u/m", "medida", "presentacion", "empaque", "uni"),
    "sku": ("clave", "codigo", "sku", "cve", "no. parte", "num. parte", "modelo", "id", "cod"),
}
_NUMERO = re.compile(r"^\$?\s*-?[\d,]*\.?\d+\s*$")


def a_numero(valor) -> float | None:
    """'$1,234.50' -> 1234.5; 120 -> 120.0; '' / 'N/D' -> None."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor) if valor > 0 else None
    t = str(valor).strip().replace("MXN", "").replace("mxn", "").strip()
    if not _NUMERO.match(t):
        return None
    try:
        v = float(t.replace("$", "").replace(",", "").strip())
    except ValueError:
        return None
    return v if v > 0 else None


def leer_filas(nombre_archivo: str, datos: bytes) -> list[list]:
    """Devuelve las filas del archivo como listas de celdas (todas las hojas de un Excel)."""
    ext = nombre_archivo.lower().rsplit(".", 1)[-1] if "." in nombre_archivo else ""
    if ext in ("xlsx", "xlsm"):
        try:
            import openpyxl
        except ImportError as e:
            raise ValueError("falta openpyxl para leer Excel (pip install openpyxl)") from e
        libro = openpyxl.load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
        filas = []
        for hoja in libro.worksheets:
            filas.extend(list(f) for f in hoja.iter_rows(values_only=True))
            filas.append([])  # separador entre hojas
        libro.close()
        return filas
    if ext == "xls":
        raise ValueError("Excel viejo (.xls): ábrelo en Excel y guárdalo como .xlsx o .csv")
    if ext not in ("csv", "txt", "tsv", ""):
        raise ValueError(f"formato .{ext} no soportado: usa Excel (.xlsx) o CSV")
    for cod in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = datos.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    muestra = texto[:5000]
    try:
        dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t|")
        sep = dialecto.delimiter
    except csv.Error:
        sep = max(",;\t|", key=muestra.count)
    return list(csv.reader(io.StringIO(texto), delimiter=sep))


def _tipo_encabezado(celda) -> str | None:
    t = normalizar(str(celda or "")).strip(" :.#")
    if not t or len(t) > 40:
        return None
    palabras = re.split(r"[\s/_\-()]+", t)
    for tipo, claves in ENCABEZADOS.items():
        for c in claves:
            if t == c or t.startswith(c + " ") or (len(c) > 3 and c in palabras) or (len(c) > 3 and t.startswith(c)):
                return tipo
    return None


def detectar_columnas(filas: list[list]) -> tuple[int, dict]:
    """Busca la fila de encabezado en las primeras 30. Devuelve (fila_inicio, {tipo: columna})."""
    for i, fila in enumerate(filas[:30]):
        cols: dict[str, int] = {}
        for j, celda in enumerate(fila):
            tipo = _tipo_encabezado(celda)
            if tipo and tipo not in cols:
                cols[tipo] = j
            elif tipo == "precio" and "precio" in cols:
                # Varias columnas de precio (p. ej. "Precio sin IVA" y "Precio con IVA"):
                # preferir la que dice "con iva" / "publico".
                t = normalizar(str(celda))
                if "con iva" in t or "c/iva" in t or "publico" in t or "neto" in t:
                    cols["precio"] = j
        if "nombre" in cols and "precio" in cols:
            return i + 1, cols
    # Sin encabezado: adivinar por contenido.
    ancho = max((len(f) for f in filas), default=0)
    texto = [0] * ancho
    numeros = [0] * ancho
    for fila in filas[:200]:
        for j, celda in enumerate(fila):
            if a_numero(celda) is not None:
                numeros[j] += 1
            elif isinstance(celda, str) and len(celda.strip()) > 6:
                texto[j] += 1
    if not ancho or max(texto) == 0 or max(numeros) == 0:
        raise ValueError("no encontré columnas de producto y precio (pon encabezados: Descripción, Precio)")
    col_nombre = texto.index(max(texto))
    col_precio = max(j for j in range(ancho) if numeros[j] and j != col_nombre)
    return 0, {"nombre": col_nombre, "precio": col_precio}


def extraer_productos(filas: list[list], iva_pct: float = 16, con_iva: bool = True) -> dict:
    """Convierte las filas en productos. Los precios se guardan CON IVA."""
    inicio, cols = detectar_columnas(filas)
    factor = 1 if con_iva else 1 + iva_pct / 100

    def celda(fila, tipo):
        j = cols.get(tipo)
        return fila[j] if j is not None and j < len(fila) else None

    productos, omitidos, vistos = [], 0, set()
    for fila in filas[inicio:]:
        if not fila or all(c in (None, "") for c in fila):
            continue
        nombre = " ".join(str(celda(fila, "nombre") or "").split())
        precio = a_numero(celda(fila, "precio"))
        if not nombre or precio is None or a_numero(nombre) is not None:
            omitidos += 1
            continue
        if _tipo_encabezado(nombre) == "nombre":  # encabezado repetido (otra hoja)
            continue
        sku = str(celda(fila, "sku") or "").strip()
        if sku.endswith(".0") and sku[:-2].isdigit():  # Excel guarda claves numericas como 123.0
            sku = sku[:-2]
        clave = (sku or nombre).lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        productos.append({
            "nombre": nombre[:200],
            "precio": round(precio * factor, 2),
            "unidad": str(celda(fila, "unidad") or "").strip()[:30],
            "sku": sku[:60],
        })
    if not productos:
        raise ValueError("no encontré renglones con producto y precio")
    return {"productos": productos, "omitidos": omitidos, "columnas": cols}
