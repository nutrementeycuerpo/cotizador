"""Actualizacion de los precios guardados en el catalogo.

Una vez al dia (despues de las 6 am) se revisa en su tienda cada producto guardado. Lo que
no se pudo revisar (tienda caida, sin internet) se reintenta cada 30 minutos; lo ya revisado
no se vuelve a consultar. Los cambios quedan en `cambios_precio` para avisar al abrir.
"""
import asyncio
from datetime import date, datetime

from . import db
from .tiendas import TIENDAS

HORA_INICIO = 6
MAX_INTENTOS = 6          # vueltas por dia en las que alguna tienda si respondio
FALLAS_SEGUIDAS = 3       # tras estas, se deja en paz a esa tienda hasta la siguiente vuelta

_candado = asyncio.Lock()
_no_estan: dict[int, str] = {}    # producto -> dia en que la tienda dijo que ya no lo tiene


def registrar_precio(con, pid: int, precio: float, tienda: str) -> bool:
    """Guarda el precio nuevo. Devuelve True si cambio."""
    actual = con.execute("SELECT costo FROM productos WHERE id = ?", (pid,)).fetchone()
    if actual and abs(float(actual["costo"]) - float(precio)) < 0.005:
        con.execute("UPDATE productos SET actualizado = datetime('now','localtime') WHERE id = ?", (pid,))
        return False
    con.execute(
        "UPDATE productos SET precio_anterior = costo, costo = ?, "
        "actualizado = datetime('now','localtime') WHERE id = ?",
        (precio, pid),
    )
    con.execute("INSERT INTO historial_precios (producto_id, precio, tienda) VALUES (?,?,?)",
                (pid, precio, tienda))
    return True


def productos_de_tienda(solo_pendientes: bool = False) -> list[dict]:
    """Productos guardados que vienen de una tienda (o solo los que faltan de revisar hoy)."""
    with db.conexion() as con:
        prods = db.filas_a_dicts(con.execute(
            "SELECT * FROM productos WHERE sku != '' AND tienda IN (%s)" % ",".join("?" * len(TIENDAS)),
            tuple(TIENDAS)).fetchall())
    if not solo_pendientes:
        return prods
    hoy = date.today().isoformat()
    return [p for p in prods if (p["actualizado"] or "")[:10] < hoy and _no_estan.get(p["id"]) != hoy]


async def actualizar(prods: list[dict], avisar: bool = False) -> dict:
    """Revisa el precio de esos productos. Con `avisar`, los cambios se muestran al abrir el programa."""
    cfg = db.leer_config()
    cambios, sin_cambio, errores, sin_respuesta = [], 0, [], 0
    fallas: dict[str, int] = {}
    async with _candado:
        for p in prods:
            tienda = TIENDAS[p["tienda"]]
            if fallas.get(p["tienda"], 0) >= FALLAS_SEGUIDAS:
                sin_respuesta += 1
                continue
            try:
                r = await tienda.precio_actual(p["sku"], p["nombre"], cfg)
            except Exception as e:  # noqa: BLE001 - seguir con los demas productos
                fallas[p["tienda"]] = fallas.get(p["tienda"], 0) + 1
                sin_respuesta += 1
                errores.append(f"{p['nombre']}: {e}")
                if fallas[p["tienda"]] == FALLAS_SEGUIDAS:
                    errores.append(f"{tienda.nombre} no está respondiendo: se dejó de intentar por ahora")
                continue
            fallas[p["tienda"]] = 0
            if not r:
                _no_estan[p["id"]] = date.today().isoformat()
                errores.append(f"{p['nombre']}: ya no aparece en {tienda.nombre}")
                continue
            with db.conexion() as con:
                fila = con.execute("SELECT costo FROM productos WHERE id = ?", (p["id"],)).fetchone()
                if not fila:
                    continue               # lo borraron mientras se revisaba
                if registrar_precio(con, p["id"], r.precio, p["tienda"]):
                    cambios.append({"id": p["id"], "nombre": p["nombre"], "antes": fila["costo"], "ahora": r.precio})
                    if avisar:
                        con.execute("INSERT INTO cambios_precio (producto_id, antes, ahora) VALUES (?,?,?)",
                                    (p["id"], fila["costo"], r.precio))
                else:
                    sin_cambio += 1
    return {"revisados": len(prods), "cambios": cambios, "sin_cambio": sin_cambio,
            "errores": errores, "sin_respuesta": sin_respuesta}


def guardar_resultado(res: dict):
    texto = f"{len(res['cambios'])} cambios de {res['revisados']}"
    if res["sin_respuesta"]:
        texto += f", {res['sin_respuesta']} sin respuesta de la tienda"
    db.guardar_config({"ultima_actualizacion": datetime.now().isoformat(timespec="minutes"),
                       "ultimo_resultado": texto})


async def revision_diaria():
    """Se llama cada 30 minutos: revisa lo que falte de hoy, si toca."""
    cfg = db.leer_config()
    if cfg.get("auto_actualizar") != "1" or datetime.now().hour < HORA_INICIO:
        return
    hoy = date.today().isoformat()
    dia, _, n = (cfg.get("intentos_hoy") or "").partition("|")
    intentos = int(n or 0) if dia == hoy else 0
    prods = productos_de_tienda(solo_pendientes=True)
    if not prods or intentos >= MAX_INTENTOS:
        return
    res = await actualizar(prods, avisar=True)
    guardar_resultado(res)
    # Sin internet no contesta nadie: eso no gasta intentos.
    if res["sin_respuesta"] < res["revisados"]:
        db.guardar_config({"intentos_hoy": f"{hoy}|{intentos + 1}"})


def cambios_sin_ver() -> dict:
    """Cambios de precio desde la ultima vez que se vio el aviso (uno por producto)."""
    with db.conexion() as con:
        filas = con.execute(
            "SELECT c.id, c.producto_id, c.antes, c.ahora, p.nombre, p.tienda FROM cambios_precio c "
            "JOIN productos p ON p.id = c.producto_id ORDER BY c.id").fetchall()
    por_producto: dict[int, dict] = {}
    for f in filas:
        previo = por_producto.get(f["producto_id"])
        por_producto[f["producto_id"]] = {**dict(f), "antes": previo["antes"] if previo else f["antes"]}
    cambios = [c for c in por_producto.values() if abs(c["ahora"] - c["antes"]) >= 0.005]
    cambios.sort(key=lambda c: abs(c["ahora"] / c["antes"] - 1) if c["antes"] else 1, reverse=True)
    return {"cambios": cambios, "hasta": max((f["id"] for f in filas), default=0)}


def marcar_vistos(hasta: int):
    with db.conexion() as con:
        con.execute("DELETE FROM cambios_precio WHERE id <= ?", (hasta,))
