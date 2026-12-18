"""API del cotizador de remodelaciones.

Correr con:  uvicorn app.main:app --reload
y abrir http://localhost:8000
"""
import asyncio
import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import VERSION, actualizacion, db, listas, respaldo, sucursales, sugerencias, telefono
from .actualizacion import registrar_precio
from .calculos import precio_venta_sin_iva, totales
from .pdf import generar_pdf, nombre_archivo
from .tiendas import TIENDAS, buscar_en_todas, listar_tiendas, precalentar

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

db.inicializar()
telefono.clave_de_entorno()


async def _tareas_de_fondo():
    """Mientras el programa este abierto: respaldo y revision diaria de precios, cada 30 minutos."""
    await asyncio.sleep(90)                 # que haya internet y no estorbar a quien acaba de abrirlo
    while True:
        try:
            await asyncio.to_thread(respaldo.respaldar)
        except Exception as e:  # noqa: BLE001 - nunca tumbar el servidor por esto
            print("Respaldo fallo:", e)
        try:
            await actualizacion.revision_diaria()
        except Exception as e:  # noqa: BLE001
            print("Actualizacion diaria fallo:", e)
        if telefono.SERVIDOR:
            try:   # servidor con poca CPU: lo que se busca seguido queda listo en Comex y Costco
                await precalentar(busquedas_frecuentes(6) or ["pintura"], db.leer_config())
            except Exception as e:  # noqa: BLE001
                print("Precalentar busquedas fallo:", e)
        await asyncio.sleep(30 * 60)


@asynccontextmanager
async def ciclo_vida(_app):
    tarea = asyncio.create_task(_tareas_de_fondo())
    yield
    tarea.cancel()


app = FastAPI(title="Cotizador de remodelaciones", lifespan=ciclo_vida)

if os.environ.get("COTIZADOR_ESCRITORIO") == "1" or telefono.SERVIDOR:
    @app.middleware("http")
    async def cuidar_acceso(request: Request, siguiente):
        """Desde esta compu se entra directo; desde el telefono (Tailscale), con contraseña; nadie mas.

        El programa queda prendido todo el dia: otras paginas web abiertas tampoco deben poder usarlo.
        """
        host, ruta = request.headers.get("host", ""), request.url.path
        origen = request.headers.get("origin")
        if ruta == "/api/salud" and request.method == "GET":
            return await siguiente(request)     # Render y el aviso cada 10 min la revisan por otra direccion
        if telefono.es_local(request.headers):
            if origen and origen != f"http://{host}":
                return Response("No permitido", status_code=403)
        else:
            if not telefono.host_permitido(request.headers) or (origen and origen != f"https://{host}"):
                return Response("No permitido", status_code=403)
            if ruta.startswith("/api/telefono"):
                return JSONResponse({"detail": "Esto se cambia en la computadora"}, status_code=403)
            if not telefono.hay_clave():
                return HTMLResponse(telefono.pagina(
                    "Falta la contraseña: ponla en COTIZADOR_CLAVE (Render) o con el comando cotizador-clave." if telefono.SERVIDOR else
                    "Primero pon una contraseña en la computadora: Configuración, Usar en el teléfono.",
                    con_formulario=False), status_code=403)
            if ruta not in telefono.PUBLICAS and not telefono.sesion_valida(request.cookies.get(telefono.COOKIE)):
                if ruta.startswith("/api/") and not ruta.endswith("/pdf"):
                    return JSONResponse({"detail": "Vuelve a entrar con tu contraseña"}, status_code=401)
                return RedirectResponse("/entrar", status_code=303)
        resp = await siguiente(request)
        resp.headers.setdefault("Cache-Control", "no-cache")   # que una version nueva se vea luego luego
        return resp


@app.get("/api/salud")
def salud():
    """Para que el lanzador sepa si el programa ya esta abierto."""
    return {"app": "cotizador", "version": VERSION}


# ---------------------------------------------------------------- telefono
@app.get("/entrar", response_class=HTMLResponse)
def ver_entrada():
    return telefono.pagina()


@app.post("/entrar")
def entrar(request: Request, clave: str = Form("")):
    try:
        token = telefono.entrar(clave, telefono.ip_cliente(request))
    except PermissionError as e:
        return HTMLResponse(telefono.pagina(str(e)), status_code=429)
    if not token:
        return HTMLResponse(telefono.pagina("Contraseña incorrecta."), status_code=401)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(telefono.COOKIE, token, max_age=telefono.DIAS_SESION * 86400,
                    httponly=True, secure=True, samesite="lax")
    return resp


@app.get("/api/telefono")
def estado_telefono():
    return telefono.estado()


@app.put("/api/telefono/clave")
def clave_telefono(valores: dict):
    try:
        telefono.poner_clave(str(valores.get("clave") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"ok": True}


@app.delete("/api/telefono/clave")
def quitar_telefono():
    telefono.quitar()
    return {"ok": True}


@app.get("/api/telefono/qr.svg")
def qr_telefono():
    direccion = telefono.estado()["direccion"]
    if not direccion:
        raise HTTPException(404)
    return Response(telefono.qr_svg(direccion), media_type="image/svg+xml")


# ---------------------------------------------------------------- modelos
class Producto(BaseModel):
    nombre: str
    tipo: str = "material"
    unidad: str = "pza"
    categoria: str = ""
    costo: float = 0
    margen: float | None = None
    tienda: str = "manual"
    sku: str = ""
    url: str = ""
    imagen: str = ""


class Partida(BaseModel):
    producto_id: int | None = None
    descripcion: str
    unidad: str = "pza"
    cantidad: float = 1
    costo: float = 0
    precio_unitario: float = 0


class Cotizacion(BaseModel):
    fecha: str | None = None
    cliente_nombre: str = ""
    cliente_telefono: str = ""
    cliente_correo: str = ""
    cliente_direccion: str = ""
    obra: str = ""
    notas: str = ""
    descuento_pct: float = 0
    anticipo_pct: float = 50
    estado: str = "borrador"
    partidas: list[Partida] = []


# ---------------------------------------------------------------- config
@app.get("/api/config")
def get_config():
    return db.leer_config()


@app.put("/api/config")
def put_config(valores: dict):
    db.guardar_config(valores)
    return db.leer_config()


@app.post("/api/config/logo")
async def subir_logo(archivo: UploadFile = File(...)):
    ext = Path(archivo.filename or "").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg"}:
        raise HTTPException(400, "El logo debe ser PNG o JPG")
    nombre = f"logo{ext}"
    datos = await archivo.read()
    db.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (db.DATA_DIR / nombre).write_bytes(datos)
    if db.PG:
        db.guardar_archivo(nombre, datos)
    db.guardar_config({"logo": nombre})
    return {"logo": nombre}


@app.get("/api/config/logo")
def ver_logo():
    logo = db.leer_config().get("logo")
    ruta = db.DATA_DIR / logo if logo else None
    if not ruta or not ruta.exists():
        raise HTTPException(404)
    return FileResponse(ruta)


# ---------------------------------------------------------------- listas de proveedores
@app.get("/api/proveedores")
def listar_proveedores():
    with db.conexion() as con:
        filas = con.execute(
            "SELECT proveedor, COUNT(*) AS productos, MAX(importado) AS importado "
            "FROM precios_proveedor GROUP BY proveedor ORDER BY lower(proveedor)").fetchall()
    return db.filas_a_dicts(filas)


@app.post("/api/proveedores/importar")
async def importar_lista(archivo: UploadFile = File(...), proveedor: str = Form(...),
                         con_iva: str = Form("1")):
    """Reemplaza la lista de ese proveedor con la del archivo (Excel .xlsx o CSV)."""
    proveedor = " ".join(proveedor.split())[:80]
    if not proveedor:
        raise HTTPException(400, "Escribe el nombre del proveedor")
    if "|" in proveedor:
        raise HTTPException(400, "El nombre del proveedor no puede llevar '|'")
    datos = await archivo.read()
    if len(datos) > 20 * 1024 * 1024:
        raise HTTPException(400, "El archivo pesa más de 20 MB")
    iva = float(db.leer_config().get("iva_pct") or 16)
    try:
        filas = listas.leer_filas(archivo.filename or "", datos)
        res = listas.extraer_productos(filas, iva, con_iva not in ("0", "false", "no"))
    except ValueError as e:
        raise HTTPException(400, f"No se pudo leer la lista: {e}") from e
    except Exception as e:  # noqa: BLE001 - archivo dañado o con formato raro
        raise HTTPException(400, f"No se pudo abrir el archivo: {type(e).__name__}: {e}") from e
    with db.conexion() as con:
        con.execute("DELETE FROM precios_proveedor WHERE proveedor = ?", (proveedor,))
        con.executemany(
            "INSERT INTO precios_proveedor (proveedor, nombre, unidad, precio, sku) VALUES (?,?,?,?,?)",
            [(proveedor, p["nombre"], p["unidad"], p["precio"], p["sku"]) for p in res["productos"]])
    return {"proveedor": proveedor, "importados": len(res["productos"]), "omitidos": res["omitidos"],
            "columnas": res["columnas"], "ejemplos": res["productos"][:5]}


@app.delete("/api/proveedores/{proveedor}")
def borrar_lista(proveedor: str):
    with db.conexion() as con:
        n = con.execute("DELETE FROM precios_proveedor WHERE proveedor = ?", (proveedor,)).rowcount
    return {"borrados": n}


# ---------------------------------------------------------------- busqueda
@app.get("/api/tiendas")
def tiendas():
    return listar_tiendas()


@app.get("/api/buscar")
async def buscar(q: str, tiendas: str = "", tienda_hd: str = ""):
    cfg = db.leer_config()
    # El mapa puede pedir precios de una sucursal distinta sin cambiar la configuracion.
    if tienda_hd:
        cfg["homedepot_tienda_id"] = tienda_hd
    claves = [t for t in tiendas.split(",") if t] or None
    res = await buscar_en_todas(q, cfg, claves)
    if res["productos"]:
        with db.conexion() as con:
            sugerencias.registrar_busqueda(con, q)
    return res


class SucursalPropia(BaseModel):
    tienda: str = "proveedores"
    nombre: str
    direccion: str = ""
    telefono: str = ""
    lat: float
    lon: float


@app.get("/api/sucursales")
async def listar_sucursales():
    return await sucursales.todas("Puebla")


@app.post("/api/sucursales")
def agregar_sucursal(s: SucursalPropia):
    if not s.nombre.strip() or s.tienda not in TIENDAS:
        raise HTTPException(400, "Escribe el nombre de la tienda")
    with db.conexion() as con:
        cur = con.execute("INSERT INTO sucursales_propias (tienda, nombre, direccion, telefono, lat, lon) VALUES (?,?,?,?,?,?)",
                          (s.tienda, s.nombre.strip()[:80], s.direccion.strip()[:160], s.telefono.strip()[:40], s.lat, s.lon))
    return {"id": cur.lastrowid}


@app.delete("/api/sucursales/{sid}")
def borrar_sucursal(sid: int):
    with db.conexion() as con:
        con.execute("DELETE FROM sucursales_propias WHERE id = ?", (sid,))
    print(f"{datetime.now():%Y-%m-%d %H:%M} borrada del mapa la tienda {sid}")
    return {"ok": True}


@app.get("/api/busquedas/frecuentes")
def busquedas_frecuentes(limite: int = 8):
    with db.conexion() as con:
        filas = con.execute("SELECT termino FROM busquedas ORDER BY veces DESC, ultima DESC LIMIT ?",
                            (limite,)).fetchall()
    return [f["termino"] for f in filas]


@app.get("/api/sugerencias")
async def sugerir(q: str = "", limite: int = 8):
    with db.conexion() as con:
        sug = sugerencias.sugerencias_locales(con, q, limite)
    if not sug:  # Home Depot solo como ultimo recurso (sus sugerencias suelen ser ruido)
        vistos = {sugerencias.normalizar(q)}
        for t in await sugerencias.sugerencias_homedepot(q):
            if sugerencias.normalizar(t) not in vistos and len(sug) < limite:
                vistos.add(sugerencias.normalizar(t))
                sug.append({"texto": t, "fuente": "homedepot"})
    return sug


# ---------------------------------------------------------------- productos
def _producto(pid: int) -> dict:
    with db.conexion() as con:
        fila = con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
    if not fila:
        raise HTTPException(404, "Producto no encontrado")
    return dict(fila)


def _con_precio_venta(prods: list[dict], cfg: dict) -> list[dict]:
    margen_def = float(cfg.get("margen_pct") or 0)
    iva = float(cfg.get("iva_pct") or 16)
    for p in prods:
        m = p["margen"] if p["margen"] is not None else margen_def
        p["precio_venta"] = precio_venta_sin_iva(p["costo"], m, iva)
    return prods


@app.get("/api/productos/populares")
def productos_populares(limite: int = 8):
    """Lo que mas se ha puesto en cotizaciones: para agregarlo con un toque."""
    with db.conexion() as con:
        filas = db.filas_a_dicts(con.execute(
            "SELECT p.*, COUNT(*) AS usos, MAX(pa.cotizacion_id) AS ultima FROM partidas pa "
            "JOIN productos p ON p.id = pa.producto_id GROUP BY p.id ORDER BY usos DESC, ultima DESC LIMIT ?",
            (limite,)).fetchall())
    return _con_precio_venta(filas, db.leer_config())


@app.get("/api/productos")
def listar_productos(q: str = ""):
    with db.conexion() as con:
        filas = db.filas_a_dicts(con.execute("SELECT * FROM productos ORDER BY tipo, nombre").fetchall())
    q = q.strip()
    if q:
        # Coincide si el texto aparece tal cual o si cada palabra es inicio de alguna palabra
        # del nombre/categoria ("cem gris" encuentra "Cemento Extra Gris").
        qn = sugerencias.normalizar(q)
        filas = [f for f in filas
                 if qn in sugerencias.normalizar(f"{f['nombre']} {f['categoria'] or ''}")
                 or sugerencias.coincide(qn, f"{f['nombre']} {f['categoria'] or ''}")]
    return _con_precio_venta(filas, db.leer_config())


@app.post("/api/productos")
def crear_producto(p: Producto):
    with db.conexion() as con:
        # Si ya existe el mismo producto de la misma tienda, solo se actualiza el precio.
        if p.sku and p.tienda:
            ya = con.execute("SELECT id FROM productos WHERE sku = ? AND tienda = ?",
                             (p.sku, p.tienda)).fetchone()
            if ya:
                registrar_precio(con, ya["id"], p.costo, p.tienda)
                return _con_precio_venta([_producto_con(con, ya["id"])], db.leer_config())[0]
        # Conceptos manuales (mano de obra) con el mismo nombre: actualizar en vez de duplicar.
        if p.tienda == "manual":
            ya = con.execute("SELECT id FROM productos WHERE tienda = 'manual' AND lower(nombre) = lower(?)",
                             (p.nombre.strip(),)).fetchone()
            if ya:
                registrar_precio(con, ya["id"], p.costo, p.tienda)
                con.execute("UPDATE productos SET unidad = ?, margen = ? WHERE id = ?", (p.unidad, p.margen, ya["id"]))
                return _con_precio_venta([_producto_con(con, ya["id"])], db.leer_config())[0]
        cur = con.execute(
            "INSERT INTO productos (nombre, tipo, unidad, categoria, costo, margen, tienda, sku, url, imagen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (p.nombre, p.tipo, p.unidad, p.categoria, p.costo, p.margen, p.tienda, p.sku, p.url, p.imagen),
        )
        pid = cur.lastrowid
        con.execute("INSERT INTO historial_precios (producto_id, precio, tienda) VALUES (?,?,?)",
                    (pid, p.costo, p.tienda))
        nuevo = _producto_con(con, pid)
    return _con_precio_venta([nuevo], db.leer_config())[0]


def _producto_con(con, pid):
    return dict(con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone())


@app.put("/api/productos/{pid}")
def editar_producto(pid: int, p: Producto):
    antes = _producto(pid)
    with db.conexion() as con:
        if abs(antes["costo"] - p.costo) >= 0.005:   # cambiar solo la unidad no cuenta como revisar el precio
            registrar_precio(con, pid, p.costo, p.tienda)
        con.execute(
            "UPDATE productos SET nombre=?, tipo=?, unidad=?, categoria=?, margen=?, tienda=?, sku=?, url=?, imagen=? "
            "WHERE id=?",
            (p.nombre, p.tipo, p.unidad, p.categoria, p.margen, p.tienda, p.sku, p.url, p.imagen, pid),
        )
    return _con_precio_venta([_producto(pid)], db.leer_config())[0]


class PrecioPropio(BaseModel):
    precio_venta: float          # sin IVA, como precio_unitario de las partidas


@app.post("/api/productos/{pid}/precio")
def fijar_precio(pid: int, p: PrecioPropio):
    """El precio que quiere cobrar Freddy. Material: se guarda como su margen (si la tienda sube el costo, su precio
    sube igual). Mano de obra: el costo ES el precio de venta con IVA."""
    if p.precio_venta <= 0:
        raise HTTPException(400, "El precio debe ser mayor que cero")
    prod = _producto(pid)
    iva = float(db.leer_config().get("iva_pct") or 16)
    with db.conexion() as con:
        if prod["tipo"] == "mano_obra" or not prod["costo"]:
            con.execute("UPDATE productos SET costo=?, margen=0 WHERE id=?", (round(p.precio_venta * (1 + iva / 100), 2), pid))
        else:
            margen = (p.precio_venta * (1 + iva / 100) / prod["costo"] - 1) * 100
            con.execute("UPDATE productos SET margen=? WHERE id=?", (round(margen, 4), pid))
    return _con_precio_venta([_producto(pid)], db.leer_config())[0]


@app.delete("/api/productos/{pid}")
def borrar_producto(pid: int):
    print(f"{datetime.now():%Y-%m-%d %H:%M} borrado del catalogo: {_producto(pid)['nombre']}")
    with db.conexion() as con:
        con.execute("DELETE FROM productos WHERE id = ?", (pid,))
    return {"ok": True}


@app.get("/api/productos/{pid}/historial")
def historial(pid: int):
    with db.conexion() as con:
        filas = con.execute(
            "SELECT precio, tienda, fecha FROM historial_precios WHERE producto_id = ? ORDER BY fecha DESC LIMIT 60",
            (pid,),
        ).fetchall()
    return db.filas_a_dicts(filas)


@app.post("/api/productos/actualizar-precios")
async def actualizar_precios():
    """Revisa en las tiendas el precio actual de cada producto guardado que venga de una tienda."""
    res = await actualizacion.actualizar(actualizacion.productos_de_tienda())
    actualizacion.guardar_resultado(res)
    return res


@app.get("/api/cambios")
def cambios_de_precio():
    """Lo que cambio en la revision diaria y todavia no se ha visto."""
    return actualizacion.cambios_sin_ver()


@app.post("/api/cambios/vistos")
def cambios_vistos(hasta: int):
    actualizacion.marcar_vistos(hasta)
    return {"ok": True}


# ---------------------------------------------------------------- respaldos
@app.get("/api/respaldos")
def listar_respaldos():
    return {"carpeta": "la base de datos del servidor" if db.PG else str(respaldo.carpeta()), "respaldos": respaldo.listar()}


@app.post("/api/respaldos")
def respaldar_ahora():
    return {"nombre": respaldo.respaldar(forzar=True).name}


@app.post("/api/respaldos/restaurar")
def restaurar_respaldo(nombre: str = Form(""), archivo: UploadFile | None = File(None)):
    """Restaura uno de la carpeta (nombre) o uno traido de otra compu (archivo)."""
    try:
        return respaldo.restaurar(archivo.file.read() if archivo else respaldo.leer(nombre))
    except ValueError as e:
        raise HTTPException(400, f"No se pudo restaurar: {e}") from e


# ---------------------------------------------------------------- cotizaciones
def _siguiente_folio(con) -> str:
    anio = date.today().year
    # El mayor + 1 (contar repetiria folios despues de borrar una cotizacion)
    n = con.execute("SELECT MAX(CAST(substr(folio, 10) AS INTEGER)) AS n FROM cotizaciones WHERE folio LIKE ?",
                    (f"COT-{anio}-%",)).fetchone()["n"] or 0
    return f"COT-{anio}-{n + 1:04d}"


def _guardar_partidas(con, cid: int, partidas: list[Partida]):
    con.execute("DELETE FROM partidas WHERE cotizacion_id = ?", (cid,))
    for i, p in enumerate(partidas):
        con.execute(
            "INSERT INTO partidas (cotizacion_id, orden, producto_id, descripcion, unidad, cantidad, costo, precio_unitario) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (cid, i, p.producto_id, p.descripcion, p.unidad, p.cantidad, p.costo, p.precio_unitario),
        )


def _leer_cotizacion(cid: int) -> tuple[dict, list[dict]]:
    with db.conexion() as con:
        cot = con.execute("SELECT * FROM cotizaciones WHERE id = ?", (cid,)).fetchone()
        if not cot:
            raise HTTPException(404, "Cotización no encontrada")
        partidas = db.filas_a_dicts(con.execute(
            "SELECT * FROM partidas WHERE cotizacion_id = ? ORDER BY orden", (cid,)).fetchall())
    return dict(cot), partidas


@app.get("/api/cotizaciones")
def listar_cotizaciones():
    cfg = db.leer_config()
    with db.conexion() as con:
        cots = db.filas_a_dicts(con.execute("SELECT * FROM cotizaciones ORDER BY id DESC").fetchall())
        for c in cots:
            partidas = db.filas_a_dicts(con.execute(
                "SELECT cantidad, precio_unitario, costo FROM partidas WHERE cotizacion_id = ?", (c["id"],)).fetchall())
            c["total"] = totales(partidas, cfg, c["descuento_pct"], c["anticipo_pct"])["total"]
    return cots


@app.get("/api/cotizaciones/{cid}")
def ver_cotizacion(cid: int):
    cot, partidas = _leer_cotizacion(cid)
    ids = {p["producto_id"] for p in partidas if p.get("producto_id")}
    if ids:   # de qué tienda viene cada material (la pantalla del teléfono lo muestra)
        with db.conexion() as con:
            tiendas = {r["id"]: r["tienda"] for r in con.execute(
                f"SELECT id, tienda FROM productos WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)).fetchall()}
        for p in partidas:
            p["tienda"] = tiendas.get(p.get("producto_id")) or ""
    cot["partidas"] = partidas
    cot["totales"] = totales(partidas, db.leer_config(), cot["descuento_pct"], cot["anticipo_pct"])
    return cot


@app.post("/api/cotizaciones")
def crear_cotizacion(c: Cotizacion):
    with db.conexion() as con:
        folio = _siguiente_folio(con)
        cur = con.execute(
            "INSERT INTO cotizaciones (folio, fecha, cliente_nombre, cliente_telefono, cliente_correo, "
            "cliente_direccion, obra, notas, descuento_pct, anticipo_pct, estado) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (folio, c.fecha or date.today().isoformat(), c.cliente_nombre, c.cliente_telefono,
             c.cliente_correo, c.cliente_direccion, c.obra, c.notas, c.descuento_pct, c.anticipo_pct, c.estado),
        )
        cid = cur.lastrowid
        _guardar_partidas(con, cid, c.partidas)
    return ver_cotizacion(cid)


@app.put("/api/cotizaciones/{cid}")
def editar_cotizacion(cid: int, c: Cotizacion):
    _leer_cotizacion(cid)
    with db.conexion() as con:
        con.execute(
            "UPDATE cotizaciones SET fecha=?, cliente_nombre=?, cliente_telefono=?, cliente_correo=?, "
            "cliente_direccion=?, obra=?, notas=?, descuento_pct=?, anticipo_pct=?, estado=? WHERE id=?",
            (c.fecha or date.today().isoformat(), c.cliente_nombre, c.cliente_telefono, c.cliente_correo,
             c.cliente_direccion, c.obra, c.notas, c.descuento_pct, c.anticipo_pct, c.estado, cid),
        )
        _guardar_partidas(con, cid, c.partidas)
    return ver_cotizacion(cid)


@app.post("/api/cotizaciones/{cid}/duplicar")
def duplicar_cotizacion(cid: int):
    cot, partidas = _leer_cotizacion(cid)
    nueva = Cotizacion(**{k: cot[k] for k in Cotizacion.model_fields if k in cot and k != "fecha"},
                       partidas=[Partida(**{k: p[k] for k in Partida.model_fields}) for p in partidas])
    nueva.estado = "borrador"
    return crear_cotizacion(nueva)


@app.delete("/api/cotizaciones/{cid}")
def borrar_cotizacion(cid: int):
    print(f"{datetime.now():%Y-%m-%d %H:%M} borrada la cotizacion {_leer_cotizacion(cid)[0]['folio']}")
    with db.conexion() as con:
        con.execute("DELETE FROM cotizaciones WHERE id = ?", (cid,))
    return {"ok": True}


@app.get("/api/cotizaciones/{cid}/pdf")
def pdf_cotizacion(cid: int, descargar: bool = False):
    cot, partidas = _leer_cotizacion(cid)
    contenido = generar_pdf(cot, partidas, db.leer_config())
    modo = "attachment" if descargar else "inline"
    nombre = nombre_archivo(cot)
    ascii_ = nombre.encode("ascii", "ignore").decode() or "cotizacion.pdf"
    return Response(contenido, media_type="application/pdf",
                    headers={"Content-Disposition":
                             f"{modo}; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre)}"})


# ------------------------------------------- recarga en vivo (solo desarrollo)
# Con COTIZADOR_DEV=1 la pagina se recarga sola cuando cambia algo en static/
# o cuando el servidor se reinicia (uvicorn --reload al cambiar el Python).
if os.environ.get("COTIZADOR_DEV") == "1":
    _ARRANQUE = str(time.time())

    @app.get("/api/dev/version")
    def dev_version():
        ultimo = max((f.stat().st_mtime for f in STATIC_DIR.rglob("*") if f.is_file()),
                     default=0)
        return {"version": f"{_ARRANQUE}-{ultimo}"}


# ---------------------------------------------------------------- frontend
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
