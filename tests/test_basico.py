"""Pruebas rapidas: python -m pytest tests  (o python tests/test_basico.py)"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Base de datos temporal para no ensuciar la real
_tmp = tempfile.mkdtemp()
import app.db as db  # noqa: E402

db.DATA_DIR = Path(_tmp)
db.DB_PATH = Path(_tmp) / "prueba.db"

from app.tiendas.homedepot import cookies_tienda, parsear_html  # noqa: E402
from app.tiendas.base import detectar_presentacion  # noqa: E402
from app.tiendas import comex, construrama, costco  # noqa: E402
from app.calculos import precio_venta_sin_iva, totales  # noqa: E402

# Estructura real observada en homedepot.com.mx/s/cemento%20gris (dic 2026), recortada
NEXT_DATA = {"props": {"pageProps": {"fallback": {
    '@#stLocId:"12605",searchTerm:"cemento gris",limit:28,_y:"HCL_V2_findProductsBySearchTermWithPrice"': {
        "total": 2,
        "contents": [
            {"partNumber": "457420", "name": "CEMENTO EXTRA GRIS CEMEX 25 KG", "manufacturer": "CEMEX",
             "buyable": "true", "seo": {"href": "/p/cemex-cemento-extra-gris-cemex-25-kg-cpc-30r-rs-457420"},
             "thumbnailRaw": "productos/457420/457420.jpg", "x_prices.8702.mxn": "142.0",
             "attributes": [{"identifier": "COLOR", "values": [{"value": "Gris"}]}],
             "price": [{"usage": "Offer", "value": "142.0"}, {"usage": "Display", "value": "142.0"}]},
            {"partNumber": "226188", "name": "CEMENTO GRIS CPC 30R ANTIHUMEDAD 25KG", "manufacturer": "CEMEX",
             "buyable": "true", "seo": {"href": "/p/x-226188"}, "x_prices.8702.mxn": "157.0",
             "price": [{"usage": "Offer", "value": "150.0"}, {"usage": "Display", "value": "170.0"}]},
            {"partNumber": "999", "name": "SIN PRECIO", "price": []},
        ],
    }}}}}
HTML = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(NEXT_DATA)}</script></html>'


def test_parser_homedepot():
    r = parsear_html(HTML, "8702")
    assert [p.sku for p in r] == ["457420", "226188"]
    assert r[0].precio == 142.0 and r[0].presentacion == 25 and r[0].precio_por_unidad == 5.68
    assert r[0].url.startswith("https://www.homedepot.com.mx/p/")
    assert r[1].precio == 157.0 and r[1].precio_lista == 170.0
    assert r[0].extra["color"] == "Gris" and "color" not in r[1].extra


def test_cookies_tienda():
    c = cookies_tienda("8735")
    assert c["WC_DefaultStore_10351"] == "8735"
    assert json.loads(c["geoLocationHDP"])["stLocId"] == "8735"
    assert cookies_tienda("") == {}


# Recortado de construrama.com/puebla-oriente/search/?text=cemento+gris (dic 2026)
HTML_CONSTRURAMA = """
<cma-card productlink="/puebla-oriente/catalogo/cemento/cemento-gris/cemento-gris/cemex-cemento-gris-tolteca-cpc-30-25kg-saco/p/0103000001"
  imgalt="" imgurl="/medias/?context=abc" productCode="0103000001" details="true" availability=""
  currentprice="$131.25" originalprice="" variant="grid" productPosition="1">
    <span slot="brand">CEMEX</span>
    <span slot="title">Cemex, Cemento Gris Tolteca CPC 30 25Kg, Saco</span>
    <span slot="rating"><div class="rating"></div></span>
</cma-card>
<cma-card productlink="/puebla-oriente/catalogo/x/p/0103000026" imgurl="/medias/?context=def"
  productCode="0103000026" currentprice="$5,250.00" originalprice="$5,500.00">
    <span slot="brand">CEMEX</span>
    <span slot="title">Cemex, Cemento Gris Tolteca CPC 30 Saco 50Kg, Tonelada</span>
</cma-card>
<cma-card productlink="/puebla-oriente/catalogo/y/p/1" productCode="1" currentprice="" originalprice="">
    <span slot="title">Sin precio</span>
</cma-card>
"""


def test_parser_construrama():
    r = construrama.parsear_html(HTML_CONSTRURAMA)
    assert len(r) == 2
    assert r[0].precio == 131.25 and r[0].sku == "0103000001" and r[0].marca == "CEMEX"
    assert r[0].url.startswith("https://www.construrama.com/puebla-oriente/catalogo/")
    assert r[0].precio_por_unidad == 5.25
    # por tonelada: 1000 kg aunque el nombre diga 50Kg
    assert r[1].precio == 5250 and r[1].precio_lista == 5500 and r[1].presentacion == 1000
    assert r[1].precio_por_unidad == 5.25


def test_parser_comex():
    tarjetas = [  # como las devuelve la pagina de busqueda de Comex (dic 2026)
        {"texto": "Vinimex® 3 en 1 - 19 Litros\nAhorras $741.45\n$4,943.00\n$4,201.55\nVer detalles",
         "href": "/vinilicas/vinimex-3-en-1-19-litros",
         "imagenes": ["https://www.comex.com.mx/images/15-off.png", "https://dam-cdn.ppg.com/x?id=1"]},
        {"texto": "Vinimex® Clásica 19 Litros\n$4,066.00\nVer detalles",
         "href": "/vinilicas/vinimex-clasica-19-litros?color=L-010", "imagenes": []},
        {"texto": "Vinimex® Clásica 19 Litros\n$4,066.00", "href": "/vinilicas/vinimex-clasica-19-litros"},
        {"texto": "Sin precio\nVer detalles", "href": "/otro"},
    ]
    r = comex.parsear_tarjetas(tarjetas)
    assert len(r) == 2  # sin duplicados ni productos sin precio
    assert r[0].precio == 4201.55 and r[0].precio_lista == 4943.0
    assert r[0].imagen == "https://dam-cdn.ppg.com/x?id=1"
    assert r[0].presentacion == 19 and r[0].unidad_presentacion == "L"
    assert r[1].precio == 4066.0 and r[1].precio_lista is None
    assert r[1].url == "https://www.comex.com.mx/vinilicas/vinimex-clasica-19-litros"


def test_parser_costco():
    tarjetas = [  # como las devuelve la busqueda de Costco (dic 2026)
        {"texto": "$34,999.00\nIncluye envío\nCover Home, Pallet de Impermeabilizante Acrílico Blanco, 36 piezas\n★★★★★\n5.0 (1)\n1Cantidad\nAgregar\nComparar",
         "nombre": "", "href": "/Ferreteria/Pinturas/Cover-Home-Pallet/p/661184",
         "imagen": "https://www.costco.com.mx/medias/x.jpg"},
        {"texto": "$4,999.00\n$4,399.00\nMoorefield, Inodoro Modelo Acadia\nAgregar",
         "nombre": "Moorefield, Inodoro Modelo Acadia", "href": "/c/Inodoro-Acadia/p/688547", "imagen": ""},
        {"texto": "$4,399.00\nMoorefield, Inodoro Modelo Acadia", "nombre": "", "href": "/c/Inodoro-Acadia/p/688547"},
        {"texto": "Sin precio", "nombre": "Algo", "href": "/c/x/p/1"},
    ]
    r = costco.parsear_tarjetas(tarjetas)
    assert len(r) == 2  # sin duplicados ni productos sin precio
    assert r[0].nombre.startswith("Cover Home, Pallet") and r[0].sku == "661184"
    assert r[0].presentacion == 36 and r[0].unidad_presentacion == "pza"
    assert r[0].precio_por_unidad == round(34999 / 36, 2)
    assert r[0].url == "https://www.costco.com.mx/Ferreteria/Pinturas/Cover-Home-Pallet/p/661184"
    assert r[1].precio == 4399.0 and r[1].precio_lista == 4999.0 and r[1].marca == "Moorefield"
    assert costco.presentacion_costco("Pintura 19 L, 4 piezas") == (76, "L")
    assert costco.presentacion_costco("Limpiador 4 pzas de 750 ml") == (3.0, "L")


def test_presentacion():
    assert detectar_presentacion("PINTURA VINILICA 19 L BLANCO") == (19, "L")
    assert detectar_presentacion("PEGAZULEJO 20KG") == (20, "kg")
    assert detectar_presentacion("Sellador 600 ml") == (0.6, "L")
    assert detectar_presentacion("BLOCK 12 X 20 X 40") == (None, None)
    # Hojas por m2 (no por metro lineal), perfiles por metro, tornillos por pieza
    assert detectar_presentacion('PANEL DE YESO INTERIOR 1.22 X 2.44 M 3/8"') == (2.98, "m²")
    assert detectar_presentacion('PANEL DE YESO ANTI MOHO 1/2 X 1.22 X 2.44 M') == (2.98, "m²")
    assert detectar_presentacion('PANEL ULTRALIGHT 122 X 244 CM 1/2"') == (2.98, "m²")
    assert detectar_presentacion("POSTE LÁMINA GALVANIZADA 4.10 CM X 2.44 M") == (2.44, "m")
    assert detectar_presentacion("PERFIL LIGERO POSTE METÁLICO 6.35 X 2.85 X 305 CM") == (3.05, "m")
    assert detectar_presentacion("POSTE USG CALIBRE 26 x 3.05 MTS") == (3.05, "m")
    assert detectar_presentacion("TORNILLOS 6 X 1 TABLAROCA PAQUETE DE 100 PIEZAS") == (100, "pza")
    assert detectar_presentacion("AZULEJO 26 X 26 CM .97 M2 15 PIEZAS") == (0.97, "m²")
    assert detectar_presentacion("1/2 Metro De Arena") == (None, None)


def test_traducir_consulta():
    from app.consultas import traducir
    assert traducir("homedepot", "tabla roca") == "panel de yeso"
    assert traducir("homedepot", "hojas de tablaroca") == "panel de yeso"
    assert traducir("homedepot", "tornillo para tabla roca") == "tornillo para tablaroca"
    assert traducir("homedepot", "postes para tablaroca") == "postes panel de yeso"
    assert traducir("homedepot", "Redimix") == "compuesto para panel de yeso"
    assert traducir("homedepot", "boquilla blanca para azulejo") == "boquilla blanca"
    assert traducir("homedepot", "pintura esmalte 4 L") == "esmalte"
    assert traducir("comex", "pintura vinílica blanca 19 L") == "vinilica"
    assert traducir("comex", "pintura esmalte 4 L") == "esmalte 4 l"
    assert traducir("comex", "esmalte 4 L negro") == "esmalte 4 l"
    assert traducir("homedepot", "esmalte 4 L negro") == "esmalte negro"
    assert traducir("comex", "pintura para pizarrón") == "pintura para pizarrón"
    assert traducir("costco", "pintura vinílica blanca 19 L") == "pintura vinilica"
    assert traducir("construrama", "cemento gris 50 kg") == "cemento gris 50 kg"


def test_precio_venta():
    assert precio_venta_sin_iva(116, 25, 16) == 125.0


def test_importe_redondeado():
    partidas = [{"cantidad": 100, "precio_unitario": 99.99}]      # con IVA: 115.9884
    incluido = {"iva_pct": "16", "desglosar_iva": "0"}
    assert totales(partidas, incluido)["total"] == 11598.84       # de fabrica: exacto
    t = totales(partidas, {**incluido, "importe_redondeado": "1"})
    assert t["filas"][0]["pu_mostrado"] == 115.99 and t["total"] == 11599.0
    # con IVA desglosado la opcion no cambia nada
    des = {"iva_pct": "16", "desglosar_iva": "1"}
    assert totales(partidas, des) == totales(partidas, {**des, "importe_redondeado": "1"})


def test_color_pdf():
    from app.pdf import COLOR, COLOR_SUAVE, _colores
    for malo in (None, "", "azul", "#12", "#1f3a5f;"):
        assert _colores(malo) == (COLOR, COLOR_SUAVE)                 # de fabrica: el azul de siempre
    assert _colores("#7a1f3d")[0].hexval() == "0x7a1f3d"
    claro = _colores("#f2b705")[0]
    assert claro.red < 0.8 and claro.red > claro.green > claro.blue   # amarillo: se oscurece, mismo tono


def test_flujo_completo():
    db.inicializar()
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)

    c.put("/api/config", json={"empresa_nombre": "Remodelaciones Prueba", "margen_pct": "25"})
    p = c.post("/api/productos", json={"nombre": "CEMENTO EXTRA GRIS CEMEX 25 KG", "unidad": "bulto",
                                       "costo": 142, "tienda": "homedepot", "sku": "457420"}).json()
    assert p["precio_venta"] == round(142 / 1.16 * 1.25, 2)
    mo = c.post("/api/productos", json={"nombre": "Mano de obra colocación piso", "tipo": "mano_obra",
                                        "unidad": "m²", "costo": 0, "margen": 0}).json()

    # Mismo sku y tienda -> no duplica, actualiza precio
    p2 = c.post("/api/productos", json={"nombre": "x", "costo": 150, "tienda": "homedepot", "sku": "457420"}).json()
    assert p2["id"] == p["id"] and p2["costo"] == 150 and p2["precio_anterior"] == 142
    assert len(c.get(f"/api/productos/{p['id']}/historial").json()) == 2

    cot = c.post("/api/cotizaciones", json={
        "cliente_nombre": "José Pérez", "obra": "Remodelación de baño 2x3 m",
        "partidas": [
            {"producto_id": p["id"], "descripcion": "Cemento gris 25 kg", "unidad": "bulto",
             "cantidad": 10, "costo": 150, "precio_unitario": 161.64},
            {"producto_id": mo["id"], "descripcion": "Colocación de piso", "unidad": "m²",
             "cantidad": 6, "costo": 0, "precio_unitario": 180},
        ]}).json()
    assert cot["folio"].startswith("COT-")
    t = cot["totales"]
    assert t["subtotal"] == round(1616.4 + 1080, 2)
    assert t["total"] == round(t["subtotal"] * 1.16, 2)

    r = c.get(f"/api/cotizaciones/{cot['id']}/pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    Path(_tmp, "muestra.pdf").write_bytes(r.content)

    dup = c.post(f"/api/cotizaciones/{cot['id']}/duplicar").json()
    assert dup["folio"] != cot["folio"] and len(dup["partidas"]) == 2
    assert len(c.get("/api/cotizaciones").json()) == 2
    # borrar una cotizacion no hace que se repita un folio
    c.delete(f"/api/cotizaciones/{cot['id']}")
    otra = c.post(f"/api/cotizaciones/{dup['id']}/duplicar").json()
    assert otra["folio"] not in (cot["folio"], dup["folio"])
    assert c.get("/").status_code == 200


def test_sugerencias():
    db.inicializar()
    from app import sugerencias as sg
    assert sg.coincide(sg.normalizar("pint vin"), "Pintura Vinílica 19 L")
    assert not sg.coincide(sg.normalizar("pint vin"), "Pintura esmalte")
    with db.conexion() as con:
        con.execute("INSERT INTO productos (nombre, costo) VALUES ('Cemento Fortaleza 50 kg', 260)")
        sg.registrar_busqueda(con, "cemento   gris CPC")
        sg.registrar_busqueda(con, "Cemento gris cpc")
        r = sg.sugerencias_locales(con, "cemen")
    textos = [x["texto"] for x in r]
    # historial primero (sin duplicar por mayusculas/espacios), luego catalogo, luego lista base
    assert r[0] == {"texto": "cemento gris cpc", "fuente": "historial"}
    assert textos.count("cemento gris cpc") == 1
    assert "Cemento Fortaleza 50 kg" in textos and "cemento blanco" in textos
    assert textos.index("Cemento Fortaleza 50 kg") < textos.index("cemento blanco")
    with db.conexion() as con:
        assert [x["texto"] for x in sg.sugerencias_locales(con, "ceme")][0] == "cemento gris cpc"
        assert sg.sugerencias_locales(con, "") == []



def test_existencias_y_sucursales_homedepot():
    from app.tiendas.homedepot import _arreglar_texto, _existencias, parsear_sucursales
    ex = _existencias({"inventories.M170.quantity": "1400.0", "inventories.12504.quantity": "402.0"})
    assert ex == {"existencias_zona": 1400, "existencias": 402}
    ex = _existencias({"inventories.M170.quantity": "2147483600.0", "inventories.12611.quantity": "2147483600.0"})
    assert ex == {"existencias_zona_ilimitadas": True, "existencias_ilimitadas": True}
    # el localizador mezcla codificaciones, a veces doble, dentro del mismo texto
    assert _arreglar_texto("Av. 9 SUR esq. Perif\u00e9rico Ecol\u00c3\u0192\u00b3gico") == "Av. 9 SUR esq. Periférico Ecológico"
    assert _arreglar_texto("Angel\u00f3polis") == "Angelópolis"
    crudo = json.dumps({"formstatesObject": [{"stores": [
        {"stLocId": "8639", "stLocName": "Puebla", "storeName": "Puebla Perif\u00e9rico", "city": "Puebla",
         "address1": "Av. 9 SUR", "latitude": "18.98881", "longitude": "-98.24064"},
        {"stLocId": "8639", "stLocName": "Puebla", "storeName": "repetida", "latitude": "1", "longitude": "1"},
        {"stLocId": "9999", "storeName": "Sin coordenadas", "latitude": "", "longitude": ""},
    ]}]}, ensure_ascii=False).encode("cp1252")
    suc = parsear_sucursales(crudo)
    assert len(suc) == 1 and suc[0]["id"] == "8639" and suc[0]["nombre"] == "Puebla Periférico"
    assert suc[0]["lat"] == 18.98881


def test_mapa_todas_las_tiendas():
    from fastapi.testclient import TestClient
    from app import sucursales
    from app.main import app
    db.inicializar()
    original = sucursales.homedepot.sucursales

    async def sin_internet(_estado):
        raise OSError("sin internet")
    sucursales.homedepot.sucursales = sin_internet       # debe servir la copia guardada
    try:
        with TestClient(app) as c:
            r = c.get("/api/sucursales").json()
            por = {t: [s for s in r if s["tienda"] == t] for t in ("homedepot", "construrama", "comex", "costco")}
            assert len(por["homedepot"]) >= 5 and por["construrama"] and len(por["comex"]) > 150 and por["costco"]
            assert all(17.8 < s["lat"] < 20.9 and -99.1 < s["lon"] < -96.7 and s["nombre"] for s in r)
            assert len({(s["tienda"], s["id"]) for s in r}) == len(r)
            nueva = {"tienda": "construrama", "nombre": "Construrama prueba", "lat": 19.05, "lon": -98.2}
            sid = c.post("/api/sucursales", json=nueva).json()["id"]
            assert any(s.get("propia") == sid for s in c.get("/api/sucursales").json())
            assert c.post("/api/sucursales", json={**nueva, "nombre": " "}).status_code == 400
            c.delete(f"/api/sucursales/{sid}")
            assert len(c.get("/api/sucursales").json()) == len(r)
    finally:
        sucursales.homedepot.sucursales = original


def test_cache_busqueda():
    import asyncio
    from app.tiendas import TIENDAS, buscar_en_todas, limpiar_cache
    from app.tiendas.base import ResultadoProducto, Tienda

    class Falsa(Tienda):
        clave, nombre, llamadas = "falsa", "Falsa", 0

        def clave_cache(self, cfg):
            return cfg.get("sucursal", "")

        async def buscar(self, consulta, cfg, limite=24):
            Falsa.llamadas += 1
            return [ResultadoProducto("falsa", "Falsa", "Cemento 50 kg", 100.0 + Falsa.llamadas)]

    TIENDAS["falsa"] = Falsa()
    try:
        limpiar_cache()
        a = asyncio.run(buscar_en_todas("Cemento", {"sucursal": "1"}, ["falsa"]))
        b = asyncio.run(buscar_en_todas("  cemento ", {"sucursal": "1"}, ["falsa"]))
        assert Falsa.llamadas == 1 and a == b            # repetida: sale del cache
        asyncio.run(buscar_en_todas("cemento", {"sucursal": "2"}, ["falsa"]))
        assert Falsa.llamadas == 2                        # otra sucursal: consulta de nuevo
    finally:
        TIENDAS.pop("falsa", None)
        limpiar_cache()



def test_listas_proveedor():
    import io
    import openpyxl
    from fastapi.testclient import TestClient
    from app import listas
    from app.main import app
    db.inicializar()
    c = TestClient(app)

    # CSV con titulo arriba, ";" y precios con $ y comas (como los mandan las ferreterias)
    csv_txt = ("LISTA DE PRECIOS MATERIALES EL AGUILA;;;\n;;;\n"
               "Clave;Descripción;Unidad;Precio Público\n"
               "C-01;Cemento gris Tolteca 50 kg;Bulto;$268.00\n"
               "V-10;Varilla corrugada 3/8;Pza;\"$1,105.50\"\n"
               ";Sin precio;;\n"
               "C-01;Cemento gris Tolteca 50 kg;Bulto;$268.00\n")
    filas = listas.leer_filas("lista.csv", csv_txt.encode("cp1252"))
    res = listas.extraer_productos(filas)
    assert res["columnas"] == {"sku": 0, "nombre": 1, "unidad": 2, "precio": 3}
    assert [p["precio"] for p in res["productos"]] == [268.0, 1105.5] and res["omitidos"] == 1

    r = c.post("/api/proveedores/importar", data={"proveedor": "El Águila", "con_iva": "1"},
               files={"archivo": ("lista.csv", csv_txt.encode("cp1252"), "text/csv")}).json()
    assert r["importados"] == 2

    # Excel sin encabezado de IVA: precios sin IVA -> se guardan con IVA
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.append(["Producto", "Costo"])
    hoja.append(["Cemento gris Moctezuma 50 kg", 220])
    hoja.append(["Tubo PVC sanitario 4 pulg", 150.5])
    buf = io.BytesIO()
    libro.save(buf)
    r = c.post("/api/proveedores/importar", data={"proveedor": "Distribuidora Sur", "con_iva": "0"},
               files={"archivo": ("lista.xlsx", buf.getvalue(), "application/octet-stream")}).json()
    assert r["importados"] == 2 and r["ejemplos"][0]["precio"] == round(220 * 1.16, 2)
    assert {p["proveedor"] for p in c.get("/api/proveedores").json()} == {"El Águila", "Distribuidora Sur"}

    # Sale en el buscador (plurales y sin acentos) con el nombre del proveedor
    b = c.get("/api/buscar", params={"q": "cementos", "tiendas": "proveedores"}).json()
    assert [p["tienda_nombre"] for p in b["productos"]] == ["Distribuidora Sur", "El Águila"]
    assert b["productos"][1]["unidad_presentacion"] == "kg" and b["productos"][1]["sku"] == "El Águila|C-01"
    assert len(c.get("/api/buscar", params={"q": "tubos pvc", "tiendas": "proveedores"}).json()["productos"]) == 1

    # Guardado en catalogo + lista nueva del mismo proveedor -> la actualizacion toma el precio nuevo
    p = b["productos"][1]
    c.post("/api/productos", json={"nombre": p["nombre"], "costo": p["precio"], "tienda": "proveedores", "sku": p["sku"]})
    nueva = csv_txt.replace("$268.00", "$275.00")
    c.post("/api/proveedores/importar", data={"proveedor": "El Águila"},
           files={"archivo": ("lista.csv", nueva.encode("cp1252"), "text/csv")})
    act = c.post("/api/productos/actualizar-precios").json()
    assert any(x["antes"] == 268 and x["ahora"] == 275 for x in act["cambios"])

    assert c.post("/api/proveedores/importar", data={"proveedor": "X"},
                  files={"archivo": ("a.pdf", b"%PDF", "application/pdf")}).status_code == 400
    assert c.delete("/api/proveedores/Distribuidora Sur").json()["borrados"] == 2


def test_revision_diaria():
    import asyncio
    from fastapi.testclient import TestClient
    from app import actualizacion as ac
    from app.main import app
    from app.tiendas import TIENDAS
    from app.tiendas.base import ResultadoProducto, Tienda
    db.inicializar()
    c = TestClient(app)

    class Falsa(Tienda):
        clave, nombre, precio, caida, llamadas = "falsa", "Falsa", 110.0, True, 0

        async def precio_actual(self, sku, nombre, cfg):
            Falsa.llamadas += 1
            if Falsa.caida:
                raise RuntimeError("sin internet")
            return ResultadoProducto("falsa", "Falsa", nombre, Falsa.precio, sku=sku) if sku != "ido" else None

    otras = dict(TIENDAS)
    TIENDAS.clear()
    TIENDAS["falsa"] = Falsa()
    hora, ac.HORA_INICIO = ac.HORA_INICIO, 0
    try:
        for sku in ("a", "b", "c", "d", "ido"):
            c.post("/api/productos", json={"nombre": f"Prod {sku}", "costo": 100, "tienda": "falsa", "sku": sku})
        db.guardar_config({"intentos_hoy": ""})
        asyncio.run(ac.revision_diaria())
        assert Falsa.llamadas == 0                              # recien guardados: ya estan al dia
        with db.conexion() as con:
            con.execute("UPDATE productos SET actualizado = '2020-01-01 08:00:00' WHERE tienda = 'falsa'")
        asyncio.run(ac.revision_diaria())
        assert Falsa.llamadas == ac.FALLAS_SEGUIDAS             # tienda caida: no insistir con los 5
        assert db.leer_config()["intentos_hoy"] == ""           # y no gasta intentos
        assert c.get("/api/cambios").json()["cambios"] == []

        Falsa.caida = False                                     # regresa: se revisan todos
        asyncio.run(ac.revision_diaria())
        r = c.get("/api/cambios").json()
        assert len(r["cambios"]) == 4 and r["cambios"][0]["antes"] == 100 and r["cambios"][0]["ahora"] == 110
        n = Falsa.llamadas
        asyncio.run(ac.revision_diaria())
        assert Falsa.llamadas == n                              # ya no hay pendientes hoy
        c.post("/api/cambios/vistos", params={"hasta": r["hasta"]})
        assert c.get("/api/cambios").json()["cambios"] == []
    finally:
        ac.HORA_INICIO = hora
        TIENDAS.clear()
        TIENDAS.update(otras)


def test_respaldo():
    from fastapi.testclient import TestClient
    from app import respaldo
    from app.main import app
    db.inicializar()
    c = TestClient(app)
    partida = {"partidas": [{"descripcion": "Pintar sala", "precio_unitario": 500}]}
    cot = c.post("/api/cotizaciones", json={"cliente_nombre": "Respaldo", **partida}).json()
    assert respaldo.respaldar() and respaldo.respaldar() is None      # sin cambios no repite
    nombre = c.get("/api/respaldos").json()["respaldos"][0]["nombre"]
    contenido = respaldo.leer(nombre)

    c.delete(f"/api/cotizaciones/{cot['id']}")
    r = c.post("/api/respaldos/restaurar", data={"nombre": nombre})
    assert r.status_code == 200 and c.get(f"/api/cotizaciones/{cot['id']}").json()["cliente_nombre"] == "Respaldo"
    # lo que habia antes tambien quedo guardado (ahi la cotizacion estaba borrada)
    c.post("/api/respaldos/restaurar", data={"nombre": r.json()["previo"]})
    assert c.get(f"/api/cotizaciones/{cot['id']}").status_code == 404
    # desde un archivo traido de otra compu
    assert c.post("/api/respaldos/restaurar", files={"archivo": ("r.zip", contenido)}).status_code == 200
    assert c.get(f"/api/cotizaciones/{cot['id']}").status_code == 200
    assert c.post("/api/respaldos/restaurar", files={"archivo": ("r.zip", b"nada")}).status_code == 400
    assert c.post("/api/respaldos/restaurar", data={"nombre": "../cotizador.db"}).status_code == 400


def test_precio_propio():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    # material: el precio que escribe Freddy se guarda como su margen
    prod = c.post("/api/productos", json={"nombre": "Panel prueba precio", "unidad": "hoja", "costo": 232.0, "tienda": "homedepot"}).json()
    r = c.post(f"/api/productos/{prod['id']}/precio", json={"precio_venta": 250.0}).json()
    assert r["precio_venta"] == 250.0, r
    # mano de obra: el costo es el precio con IVA
    mo = c.post("/api/productos", json={"nombre": "Colocación prueba", "unidad": "m²", "costo": 116.0, "tipo": "mano_obra", "margen": 0}).json()
    r = c.post(f"/api/productos/{mo['id']}/precio", json={"precio_venta": 150.0}).json()
    assert r["precio_venta"] == 150.0 and r["costo"] == 174.0, r
    assert c.post(f"/api/productos/{mo['id']}/precio", json={"precio_venta": 0}).status_code == 400


def test_costco_api():
    from app.tiendas.costco import parsear_api
    datos = {"freeTextSearch": "inodoro", "products": [
        {"name": "Inodoro Uno, 2 piezas", "code": "123", "url": "/p/123",
         "price": {"value": 319.2}, "basePrice": {"value": 399.0}, "images": [{"url": "/img/1.jpg"}]},
        {"name": "Oculto", "code": "9", "price": {"value": 10}, "hidePriceValue": True},
        {"name": "Inodoro Uno, 2 piezas", "code": "123", "price": {"value": 319.2}},
    ]}
    r = parsear_api(datos, "Inodoro")
    assert len(r) == 1 and r[0].precio == 319.2 and r[0].precio_lista == 399.0 and r[0].sku == "123"
    assert r[0].url.startswith("https://")
    # Costco cambio la palabra ("tinaco" -> "tint"): eso no es lo que se pidio
    assert parsear_api({"freeTextSearch": "tint", "products": datos["products"]}, "tinaco") == []


if __name__ == "__main__":
    for nombre, f in list(globals().items()):
        if nombre.startswith("test_"):
            f()
            print("OK", nombre)
    print("PDF de muestra en", os.path.join(_tmp, "muestra.pdf"))
