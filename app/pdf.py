"""Genera el PDF de la cotizacion con reportlab."""
import re
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .calculos import totales
from .db import DATA_DIR

# Fuente incluida en el proyecto (Liberation Sans, licencia libre) para que
# acentos y simbolos como m² salgan bien en cualquier visor de PDF.
_FUENTES = Path(__file__).resolve().parent / "fuentes"
try:
    pdfmetrics.registerFont(TTFont("Sans", str(_FUENTES / "LiberationSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Sans-Bold", str(_FUENTES / "LiberationSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")
    F, FB = "Sans", "Sans-Bold"
except Exception:  # si faltan los archivos, usar Helvetica
    F, FB = "Helvetica", "Helvetica-Bold"

COLOR = colors.HexColor("#1f3a5f")
COLOR_SUAVE = colors.HexColor("#eef2f7")
GRIS = colors.HexColor("#5b6472")

_est = getSampleStyleSheet()
E_NORMAL = ParagraphStyle("n", parent=_est["Normal"], fontName=F, fontSize=9, leading=12)
E_PEQ = ParagraphStyle("p", parent=E_NORMAL, fontSize=8, leading=10, textColor=GRIS)
E_EMPRESA = ParagraphStyle("e", parent=E_NORMAL, fontName=FB, fontSize=15, leading=18, textColor=COLOR)
E_TITULO = ParagraphStyle("t", parent=E_NORMAL, fontName=FB, fontSize=18, leading=22,
                          textColor=COLOR, alignment=TA_RIGHT)
E_DER = ParagraphStyle("d", parent=E_NORMAL, alignment=TA_RIGHT)
E_SECCION = ParagraphStyle("s", parent=E_NORMAL, fontName=FB, fontSize=9, textColor=COLOR)
E_CELDA = ParagraphStyle("c", parent=E_NORMAL, fontSize=8.5, leading=11)
E_CELDA_DER = ParagraphStyle("cd", parent=E_CELDA, alignment=TA_RIGHT)
E_CAB = ParagraphStyle("h", parent=E_CELDA, fontName=FB, textColor=colors.white)
E_CAB_DER = ParagraphStyle("hd", parent=E_CAB, alignment=TA_RIGHT)
E_FIRMA = ParagraphStyle("f", parent=E_PEQ, alignment=1)


def _colores(hexa: str | None):
    """(color principal, fondo suave) del PDF. Un color muy claro se oscurece: encima va texto blanco."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", hexa or ""):
        return COLOR, COLOR_SUAVE

    def luz(c):
        r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c.rgb())
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    color = colors.HexColor(hexa)
    while 1.05 / (luz(color) + 0.05) < 4.5:
        color = colors.Color(*(v * 0.95 for v in color.rgb()))
    return color, colors.Color(*(1 - (1 - v) * 0.08 for v in color.rgb()))


def dinero(v: float) -> str:
    return f"${v:,.2f}"


def _num(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:,.0f}"


def _p(texto, estilo=E_NORMAL):
    return Paragraph(escape(str(texto or "")).replace("\n", "<br/>"), estilo)


def _fecha_larga(iso: str) -> str:
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre"]
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        d = date.today()
    return f"{d.day} de {meses[d.month - 1]} de {d.year}"


def generar_pdf(cot: dict, partidas: list[dict], cfg: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"Cotizacion {cot.get('folio', '')}",
                            author=cfg.get("empresa_nombre", ""))
    ancho = letter[0] - 32 * mm
    t = totales(partidas, cfg, cot.get("descuento_pct", 0), cot.get("anticipo_pct", 0))
    hist = []
    principal, suave = _colores(cfg.get("pdf_color"))
    e_empresa, e_titulo, e_seccion = (ParagraphStyle(e.name + "c", parent=e, textColor=principal)
                                      for e in (E_EMPRESA, E_TITULO, E_SECCION))

    # ---------- Encabezado ----------
    datos_emp = [_p(cfg.get("empresa_nombre"), e_empresa)]
    lineas = [cfg.get("empresa_responsable"), cfg.get("empresa_direccion"),
              " · ".join(x for x in [cfg.get("empresa_telefono"), cfg.get("empresa_correo")] if x),
              f"RFC: {cfg['empresa_rfc']}" if cfg.get("empresa_rfc") else ""]
    for l in lineas:
        if l:
            datos_emp.append(_p(l, E_PEQ))

    logo_cell = ""
    logo = cfg.get("logo")
    if logo and (DATA_DIR / logo).exists():
        try:
            img = Image(str(DATA_DIR / logo))
            escala = min(28 * mm / img.imageHeight, 45 * mm / img.imageWidth)
            img.drawHeight, img.drawWidth = img.imageHeight * escala, img.imageWidth * escala
            logo_cell = img
        except Exception:  # logo corrupto: seguimos sin el
            logo_cell = ""

    vigencia = int(float(cfg.get("vigencia_dias") or 15))
    try:
        f = datetime.strptime(cot.get("fecha", "")[:10], "%Y-%m-%d").date()
    except ValueError:
        f = date.today()
    vence = (f + timedelta(days=vigencia)).isoformat()

    datos_cot = [
        _p("COTIZACIÓN", e_titulo),
        Paragraph(f"<b>Folio:</b> {escape(cot.get('folio') or '')}", E_DER),
        Paragraph(f"<b>Fecha:</b> {_fecha_larga(cot.get('fecha'))}", E_DER),
        Paragraph(f"<b>Vigencia:</b> hasta el {_fecha_larga(vence)}", E_DER),
    ]

    if logo_cell:
        cab = Table([[logo_cell, datos_emp, datos_cot]],
                    colWidths=[48 * mm, ancho - 48 * mm - 70 * mm, 70 * mm])
    else:
        cab = Table([[datos_emp, datos_cot]], colWidths=[ancho - 70 * mm, 70 * mm])
    cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    hist.append(cab)
    hist.append(Spacer(1, 4 * mm))
    linea = Table([[""]], colWidths=[ancho], rowHeights=[1.2])
    linea.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), principal)]))
    hist.append(linea)
    hist.append(Spacer(1, 4 * mm))

    # ---------- Cliente ----------
    cli = [[_p("CLIENTE", e_seccion), _p("TRABAJO", e_seccion)]]
    cli_datos = [_p(cot.get("cliente_nombre") or "—", ParagraphStyle("cn", parent=E_NORMAL, fontName=FB))]
    for l in [cot.get("cliente_direccion"),
              " · ".join(x for x in [cot.get("cliente_telefono"), cot.get("cliente_correo")] if x)]:
        if l:
            cli_datos.append(_p(l, E_PEQ))
    cli.append([cli_datos, _p(cot.get("obra") or "—")])
    tcli = Table(cli, colWidths=[ancho / 2, ancho / 2])
    tcli.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), suave),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
    ]))
    hist.append(tcli)
    hist.append(Spacer(1, 5 * mm))

    # ---------- Partidas ----------
    leyenda_pu = "P. UNITARIO" if t["desglosar_iva"] else "P. UNIT. (IVA INC.)"
    filas = [[_p("#", E_CAB), _p("DESCRIPCIÓN", E_CAB), _p("UNIDAD", E_CAB),
              _p("CANT.", E_CAB_DER), _p(leyenda_pu, E_CAB_DER), _p("IMPORTE", E_CAB_DER)]]
    for i, f_ in enumerate(t["filas"], 1):
        filas.append([
            _p(i, E_CELDA), _p(f_.get("descripcion"), E_CELDA), _p(f_.get("unidad"), E_CELDA),
            _p(_num(float(f_.get("cantidad") or 0)), E_CELDA_DER),
            _p(dinero(f_["pu_mostrado"]), E_CELDA_DER), _p(dinero(f_["importe"]), E_CELDA_DER),
        ])
    if len(filas) == 1:
        filas.append(["", _p("Sin conceptos", E_PEQ), "", "", "", ""])

    anchos = [8 * mm, ancho - 8 * mm - 20 * mm - 18 * mm - 28 * mm - 28 * mm, 20 * mm, 18 * mm, 28 * mm, 28 * mm]
    tabla = Table(filas, colWidths=anchos, repeatRows=1)
    estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), principal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#d9dee6")),
    ]
    for r in range(2, len(filas), 2):
        estilo.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f8fafc")))
    tabla.setStyle(TableStyle(estilo))
    hist.append(tabla)
    hist.append(Spacer(1, 4 * mm))

    # ---------- Totales ----------
    tot = [["Subtotal", dinero(t["subtotal"])]]
    if t["descuento"]:
        tot.append([f"Descuento ({_num(float(cot.get('descuento_pct') or 0))}%)", f"-{dinero(t['descuento'])}"])
    if t["desglosar_iva"]:
        tot.append([f"IVA ({_num(t['iva_pct'])}%)", dinero(t["iva"])])
    tot.append(["TOTAL", dinero(t["total"])])
    if t["anticipo"]:
        tot.append([f"Anticipo ({_num(float(cot.get('anticipo_pct') or 0))}%)", dinero(t["anticipo"])])

    ttot = Table(tot, colWidths=[38 * mm, 32 * mm])
    i_total = next(i for i, r in enumerate(tot) if r[0] == "TOTAL")
    ttot.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), F), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BACKGROUND", (0, i_total), (-1, i_total), principal),
        ("TEXTCOLOR", (0, i_total), (-1, i_total), colors.white),
        ("FONTNAME", (0, i_total), (-1, i_total), FB),
        ("FONTSIZE", (0, i_total), (-1, i_total), 11),
    ]))
    envoltura = Table([["", ttot]], colWidths=[ancho - 70 * mm, 70 * mm])
    envoltura.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    hist.append(KeepTogether([envoltura]))
    hist.append(Spacer(1, 6 * mm))

    # ---------- Notas, condiciones y firma ----------
    bloque = []
    if cot.get("notas"):
        bloque += [_p("NOTAS", e_seccion), Spacer(1, 1.5 * mm), _p(cot["notas"], E_PEQ), Spacer(1, 4 * mm)]
    if cfg.get("condiciones"):
        bloque += [_p("CONDICIONES", e_seccion), Spacer(1, 1.5 * mm), _p(cfg["condiciones"], E_PEQ),
                   Spacer(1, 12 * mm)]
    ancho_firma = 70 * mm
    hueco = ancho - 2 * ancho_firma
    firma = Table([["", "", ""],
                   [_p(cfg.get("empresa_responsable") or cfg.get("empresa_nombre"), E_FIRMA), "",
                    _p("Acepto: " + (cot.get("cliente_nombre") or "Cliente"), E_FIRMA)]],
                  colWidths=[ancho_firma, hueco, ancho_firma], rowHeights=[12 * mm, None])
    firma.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (0, 0), 0.6, GRIS), ("LINEBELOW", (2, 0), (2, 0), 0.6, GRIS),
    ]))
    bloque.append(firma)
    hist.append(KeepTogether(bloque))

    def pie(canvas, doc_):
        canvas.saveState()
        canvas.setFont(F, 7.5)
        canvas.setFillColor(GRIS)
        canvas.drawString(16 * mm, 9 * mm, f"{cfg.get('empresa_nombre', '')} · Cotización {cot.get('folio', '')}")
        canvas.drawRightString(letter[0] - 16 * mm, 9 * mm, f"Página {doc_.page}")
        canvas.restoreState()

    doc.build(hist, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()


def nombre_archivo(cot: dict) -> str:
    cliente = "".join(c for c in (cot.get("cliente_nombre") or "") if c.isalnum() or c in " -_").strip()
    base = f"Cotizacion {cot.get('folio', '')}"
    return f"{base} {cliente}".strip()[:80] + ".pdf"
