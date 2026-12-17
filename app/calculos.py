"""Calculos de precios y totales de las cotizaciones."""


def _f(valor, defecto=0.0) -> float:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def precio_venta_sin_iva(costo_con_iva: float, margen_pct: float, iva_pct: float) -> float:
    """Precio de venta unitario SIN IVA a partir del costo de tienda (que ya trae IVA).

    costo 116 con IVA 16% -> 100 sin IVA -> +25% margen -> 125 sin IVA.
    """
    base = _f(costo_con_iva) / (1 + _f(iva_pct) / 100)
    return round(base * (1 + _f(margen_pct) / 100), 2)


def totales(partidas: list[dict], cfg: dict, descuento_pct=0, anticipo_pct=0) -> dict:
    iva_pct = _f(cfg.get("iva_pct"), 16)
    desglosar = str(cfg.get("desglosar_iva", "1")) == "1"

    redondear = str(cfg.get("importe_redondeado", "0")) == "1"

    filas = []
    for p in partidas:
        cant = _f(p.get("cantidad"), 0)
        pu = _f(p.get("precio_unitario"), 0)
        # Si no se desglosa el IVA, los precios que ve el cliente ya lo incluyen.
        pu_mostrado = pu if desglosar else pu * (1 + iva_pct / 100)
        if redondear and not desglosar:
            pu_mostrado = round(pu_mostrado, 2)
        filas.append({**p, "pu_mostrado": round(pu_mostrado, 2),
                      "importe": round(cant * pu_mostrado, 2)})

    subtotal = round(sum(f["importe"] for f in filas), 2)
    descuento = round(subtotal * _f(descuento_pct) / 100, 2)
    base = subtotal - descuento
    iva = round(base * iva_pct / 100, 2) if desglosar else 0.0
    total = round(base + iva, 2)
    anticipo = round(total * _f(anticipo_pct) / 100, 2)

    costo_total = sum(_f(p.get("costo")) * _f(p.get("cantidad")) for p in partidas)
    venta_sin_iva = base if desglosar else base / (1 + iva_pct / 100)
    costo_sin_iva = costo_total / (1 + iva_pct / 100)
    ganancia = round(venta_sin_iva - costo_sin_iva, 2)

    return {
        "filas": filas,
        "subtotal": subtotal,
        "descuento": descuento,
        "iva": iva,
        "iva_pct": iva_pct,
        "desglosar_iva": desglosar,
        "total": total,
        "anticipo": anticipo,
        "ganancia_estimada": ganancia,
    }
