#!/usr/bin/env bash
# Arranca el Cotizador en Ubuntu/Linux:  bash iniciar.sh
# La primera vez prepara todo (puede pedir la contraseña de sudo).
# Otro puerto: PUERTO=8080 bash iniciar.sh     Desarrollo: COTIZADOR_DEV=1 bash iniciar.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PUERTO="${PUERTO:-8000}"
export TZ="${TZ:-America/Mexico_City}"    # los servidores suelen venir en UTC y cambiarían las fechas

if [ ! -f .venv/.listo ]; then
  echo "Preparando el programa por primera vez..."
  if ! python3 -c 'import sys, ensurepip; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv
  fi
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
    || { echo "Se necesita Python 3.10 o más nuevo (Ubuntu 22.04 en adelante)."; exit 1; }
  python3 -m venv --clear .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
  # Comex y Costco se leen con un navegador invisible; con Chrome instalado no hace falta otro.
  if ! command -v google-chrome >/dev/null; then
    .venv/bin/python -m playwright install --with-deps chromium \
      || echo "Aviso: no se pudo instalar el navegador. Comex y Costco no van a responder."
  fi
  touch .venv/.listo
fi

echo
echo " Cotizador: http://localhost:$PUERTO"
echo " No cierres esta terminal mientras lo uses (Ctrl+C para apagarlo)."
echo
if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null; then
  (sleep 3; xdg-open "http://localhost:$PUERTO" >/dev/null 2>&1) &
fi
extra=()
[ "${COTIZADOR_DEV:-}" = 1 ] && extra=(--reload)
# Solo en esta compu: el programa no tiene contraseña, no abrirlo a la red con 0.0.0.0.
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$PUERTO" "${extra[@]}"
