"""Acceso desde el telefono: python tests/test_telefono.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["COTIZADOR_ESCRITORIO"] = "1"        # activa el control de acceso
os.environ["COTIZADOR_DATOS"] = tempfile.mkdtemp()

from fastapi.testclient import TestClient  # noqa: E402

from app import telefono  # noqa: E402
from app.main import app  # noqa: E402

AFUERA = "https://compu.red-prueba.ts.net"
PROXY = {"x-forwarded-for": "100.64.0.2", "x-forwarded-proto": "https", "tailscale-user-login": "x@y"}


def cliente(url, **h):
    return TestClient(app, base_url=url, headers=h, follow_redirects=False)


def test_acceso():
    pc, tel = cliente("http://localhost:8765"), cliente(AFUERA, **PROXY)
    assert pc.get("/api/config").status_code == 200
    assert pc.get("/api/config", headers={"origin": "https://otra.com"}).status_code == 403
    # sin contraseña puesta, nadie entra desde afuera
    assert tel.get("/").status_code == 403 and tel.post("/entrar", data={"clave": ""}).status_code == 403
    assert pc.put("/api/telefono/clave", json={"clave": "corta"}).status_code == 400
    assert pc.put("/api/telefono/clave", json={"clave": "tablaroca9"}).status_code == 200
    assert "hash" not in pc.get("/api/config").text

    assert tel.get("/").headers["location"] == "/entrar"
    for ruta in ("/api/config", "/api/cotizaciones", "/api/respaldos", "/docs", "/openapi.json", "/index.html"):
        assert tel.get(ruta).status_code in (303, 401), ruta
    assert tel.get("/api/cotizaciones/1/pdf").status_code == 303
    assert tel.get("/manifest.webmanifest").status_code == 200
    # fingir que se esta en la compu, otro dominio, o publicado a internet
    for h in ({"host": "localhost:8765"}, {"host": "malo.com"}, {"host": "x.ts.net.malo.com"},
              {"tailscale-funnel-request": "?1"}):
        assert tel.get("/api/config", headers=h).status_code == 403, h
    assert cliente("http://192.168.1.5:8765").get("/api/config").status_code == 403

    assert tel.post("/entrar", data={"clave": "mala"}).status_code == 401
    r = tel.post("/entrar", data={"clave": "tablaroca9"}, headers={"origin": AFUERA})
    galleta = r.headers["set-cookie"].lower()
    assert r.status_code == 303 and all(x in galleta for x in ("httponly", "secure", "samesite=lax"))
    assert tel.get("/api/config").status_code == 200 and tel.get("/").status_code == 200
    assert tel.post("/api/cotizaciones", json={}, headers={"origin": "https://otra.ts.net"}).status_code == 403
    # la contraseña solo se cambia en la compu, y cambiarla saca a todos
    assert tel.put("/api/telefono/clave", json={"clave": "otraclave"}).status_code == 403
    pc.put("/api/telefono/clave", json={"clave": "otraclave"})
    assert tel.get("/api/config").status_code == 401


def test_limite_de_intentos():
    tel = cliente(AFUERA, **PROXY)
    telefono.poner_clave("tablaroca9")
    codigos = [tel.post("/entrar", data={"clave": f"mala{i}"}).status_code for i in range(6)]
    assert codigos == [401] * 5 + [429]
    assert tel.post("/entrar", data={"clave": "tablaroca9"}).status_code == 429     # ni la buena, hasta esperar
    otro = TestClient(app, base_url=AFUERA, headers=PROXY, follow_redirects=False, client=("100.64.0.9", 5000))
    assert otro.post("/entrar", data={"clave": "tablaroca9"}).status_code == 303   # los demás no quedan fuera
    telefono._intentos.clear()
    assert tel.post("/entrar", data={"clave": "tablaroca9"}).status_code == 303
    telefono.quitar()
    assert tel.get("/api/config").status_code == 403


def test_estado_tailscale():
    real = telefono._tailscale
    red = {"BackendState": "Running", "Self": {"DNSName": "compu.red.ts.net."}}
    web = {"Web": {"compu.red.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}}
    try:
        for respuestas, esperado in (((None, None), "sin_tailscale"), (({}, {}), "desconectado"),
                                     ((red, {}), "sin_publicar"), ((red, web), "listo")):
            telefono._tailscale = lambda *a, r=respuestas: r[1] if a[0] == "serve" else r[0]
            assert telefono.estado()["estado"] == esperado
        assert telefono.estado()["direccion"] == "https://compu.red.ts.net"
        assert telefono.qr_svg("https://compu.red.ts.net").startswith("<svg")
    finally:
        telefono._tailscale = real


def test_servidor():
    """En el servidor solo vale su dominio, y nunca hay entrada sin contraseña."""
    import importlib
    try:
        os.environ.update(COTIZADOR_SERVIDOR="1", COTIZADOR_DOMINIO="1-2-3-4.sslip.io")
        importlib.reload(telefono)
        assert telefono.MINIMO == 10
        caddy = {"host": "1-2-3-4.sslip.io", "x-forwarded-for": "8.8.8.8", "x-forwarded-proto": "https"}
        assert telefono.host_permitido(caddy) and not telefono.host_permitido({**caddy, "host": "x.ts.net"})
        assert not telefono.es_local(caddy) and telefono.estado()["estado"] == "servidor"
    finally:
        for k in ("COTIZADOR_SERVIDOR", "COTIZADOR_DOMINIO"):
            os.environ.pop(k)
        importlib.reload(telefono)


if __name__ == "__main__":
    for nombre, f in list(globals().items()):
        if nombre.startswith("test_"):
            f()
            print("OK", nombre)
