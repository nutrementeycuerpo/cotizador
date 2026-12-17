# Cotizador en Render (plan gratis) con la base en Supabase. Ver servidor/RENDER.md.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=America/Mexico_City \
    PLAYWRIGHT_BROWSERS_PATH=/opt/navegador \
    COTIZADOR_SERVIDOR=1 \
    COTIZADOR_DATOS=/tmp/cotizador \
    COTIZADOR_RESPALDOS=/tmp/cotizador/respaldos

WORKDIR /app
COPY requirements.txt ./
COPY servidor/requirements-servidor.txt servidor/
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata fonts-liberation libatomic1 \
 && pip install --no-cache-dir -r servidor/requirements-servidor.txt \
 && python -m playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /root/.cache

COPY app app
COPY static static
RUN useradd --create-home cotizador && mkdir -p /tmp/cotizador && chown cotizador /tmp/cotizador
USER cotizador

# Render da el puerto en $PORT. --proxy-headers: la peticion llega por su proxy con https.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*'"]
