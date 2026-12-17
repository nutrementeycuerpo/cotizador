"""Vuelve a armar app/sucursales.json (las tiendas del mapa). Tarda unos 4 minutos.

    .venv\\Scripts\\python herramientas\\actualizar_sucursales.py [tienda ...]

Comex y Costco: su localizador de tiendas. Home Depot: su lista publica. Construrama: OpenStreetMap,
porque su pagina no publica direcciones y al navegador automatico le pone captcha (no brincarlo).
Solo estado de Puebla. Si una tienda no responde se conserva lo que ya habia de ella.
"""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.sucursales import ARCHIVO  # noqa: E402
from app.tiendas import homedepot  # noqa: E402

# Comex solo da las 20 mas cercanas a un codigo postal: se recorre el estado.
CODIGOS = ("72000 72014 72100 72130 72160 72190 72210 72230 72310 72340 72410 72490 72530 72550 72570 72590 72700 72710 "
           "72730 72760 72810 72830 72960 72990 74000 74160 74180 74200 74360 74400 74570 75000 75200 75400 75480 75700 "
           "75790 73080 73160 73310 73800 73900").split()
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter")
AGENTE = {"User-Agent": "cotizador-remodelaciones/1.0"}
MENORES = {"De", "Del", "La", "Las", "Los", "Y", "El"}


def titulo(t) -> str:
    """'SAN PEDRO CHOLULA' -> 'San Pedro Cholula'."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    if not t.isupper():
        return t
    return " ".join(p.lower() if i and p.capitalize() in MENORES else p.capitalize() for i, p in enumerate(t.split(" ")))


def unir(*partes) -> str:
    return ", ".join(p for p in (titulo(x) for x in partes) if p and p != "None")


def telefono(t) -> str:
    n = re.sub(r"\D", "", str(t or ""))
    return f"({n[:3]}) {n[3:6]} {n[6:]}" if len(n) == 10 else ""


def comex(nav) -> list[dict]:
    pag = nav.new_page(locale="es-MX", viewport={"width": 1300, "height": 900})
    pag.set_default_timeout(12000)
    pag.goto("https://www.comex.com.mx/encuentra-tu-tienda", wait_until="domcontentloaded", timeout=45000)
    pag.wait_for_timeout(8000)
    vistas = {}

    def respuesta(texto):
        return lambda r: "graphql" in r.url and texto in (r.request.post_data or "")
    for cp in CODIGOS:
        try:
            pag.fill("#postalCode", "")
            with pag.expect_response(respuesta("getColonias")):
                pag.fill("#postalCode", cp)
            pag.wait_for_timeout(1200)
            pag.select_option("#colonia", index=1)
            with pag.expect_response(respuesta("query Search(")) as r:
                pag.locator("button", has_text="Buscar tiendas").last.click()
            for t in r.value.json()["data"]["search"]["searchStore"]:
                vistas[t["numeroUbicacion"]] = t
        except Exception as e:  # noqa: BLE001
            print(f"  Comex {cp}: {str(e).splitlines()[0][:80]}")
        pag.wait_for_timeout(2000)
    return [{"tienda": "comex", "id": str(k), "nombre": "Comex " + titulo(t["nombreUbicacion"]), "ciudad": titulo(t["delMun"]),
             "direccion": unir(f"{t['calle'] or ''} {t['numExt'] or ''}".strip(), t["colonia"]),
             "telefono": telefono(t["numeroTelefonico1"]), "lat": t["geoloc"]["lat"], "lon": t["geoloc"]["lng"]}
            for k, t in vistas.items() if t["estado"] == "PUEBLA" and t.get("geoloc")]


def costco(nav) -> list[dict]:
    pag = nav.new_page(locale="es-MX")
    with pag.expect_response(lambda r: "/mexico/stores?" in r.url, timeout=45000) as r:
        pag.goto("https://www.costco.com.mx/store-finder", wait_until="domcontentloaded", timeout=45000)
    return [{"tienda": "costco", "id": s["name"], "nombre": "Costco " + s["displayName"], "ciudad": s["address"].get("town") or s["displayName"],
             "direccion": unir(s["address"].get("line1"), s["address"].get("line3")), "telefono": s["address"].get("phone", ""),
             "lat": s["geoPoint"]["latitude"], "lon": s["geoPoint"]["longitude"]}
            for s in r.value.json()["stores"] if (s["address"].get("region") or {}).get("isocodeShort") == "PUE"]


def construrama() -> list[dict]:
    zona = "(17.8,-99.1,20.9,-96.7)"
    consulta = (f'[out:json][timeout:60];(nwr["name"~"construrama",i]{zona};nwr["brand"~"construrama",i]{zona};);out center tags;')
    for url in OVERPASS:
        try:
            r = httpx.post(url, data={"data": consulta}, headers=AGENTE, timeout=90)
            elementos = r.json()["elements"]
            if elementos:
                break
            print(f"  {url}: sin resultados")
        except Exception as e:  # noqa: BLE001
            print(f"  {url}: {str(e)[:80]}")
    else:
        raise RuntimeError("OpenStreetMap no respondio")
    salida = []
    for e in elementos:
        c = e.get("center") or e
        time.sleep(1.2)       # Nominatim: maximo una consulta por segundo
        d = httpx.get("https://nominatim.openstreetmap.org/reverse", headers=AGENTE, timeout=30,
                      params={"lat": c["lat"], "lon": c["lon"], "format": "jsonv2", "accept-language": "es"}).json().get("address", {})
        if d.get("state") != "Puebla":
            continue
        g = e["tags"]
        salida.append({"tienda": "construrama", "id": f"osm{e['id']}", "nombre": g.get("name") or "Construrama",
                       "ciudad": d.get("city") or d.get("town") or d.get("village") or d.get("county") or "",
                       "direccion": unir(f"{g.get('addr:street') or d.get('road') or ''} {g.get('addr:housenumber') or ''}".strip(),
                                         d.get("neighbourhood") or d.get("suburb")),
                       "telefono": telefono(g.get("phone")), "lat": c["lat"], "lon": c["lon"]})
    return salida


def main():
    antes = json.loads(ARCHIVO.read_text(encoding="utf-8")) if ARCHIVO.exists() else []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="chrome", headless=True)
        fuentes = {"homedepot": lambda: [{"tienda": "homedepot", **s} for s in HD], "construrama": construrama,
                   "comex": lambda: comex(nav), "costco": lambda: costco(nav)}
        todas = []
        for clave, leer in fuentes.items():
            viejas = [s for s in antes if s["tienda"] == clave]
            if len(sys.argv) > 1 and clave not in sys.argv[1:]:
                todas += viejas
                continue
            try:
                nuevas = leer()
            except Exception as e:  # noqa: BLE001
                print(f"{clave}: {str(e).splitlines()[0]}")
                nuevas = []
            # Menos de la mitad que antes = algo fallo: no perder las que ya estaban.
            buenas = nuevas if nuevas and len(nuevas) * 2 >= len(viejas) else viejas
            print(f"{clave}: {len(buenas)}" + ("" if buenas is nuevas else " (se conserva la lista anterior)"))
            todas += sorted(buenas, key=lambda s: (s["ciudad"], s["nombre"]))
    if todas:
        ARCHIVO.write_text("[\n" + ",\n".join(json.dumps(s, ensure_ascii=False) for s in todas) + "\n]\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        HD = asyncio.run(homedepot.sucursales("Puebla"))
    except Exception:  # noqa: BLE001
        HD = []
    main()
