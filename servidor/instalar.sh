#!/bin/bash
# Instala o actualiza el Cotizador en un servidor Ubuntu 24.04 (Oracle Cloud u otro). Se puede volver a correr:
# los datos de /var/lib/cotizador no se tocan.
#
#   curl -fsSLO https://github.com/cesarinfc2006/cotizador-instalador/releases/latest/download/instalar.sh
#   sudo bash instalar.sh                  (la direccion sale de la IP: 1-2-3-4.sslip.io)
#   sudo bash instalar.sh midominio.com    (si ya tienes dominio apuntando a este servidor)
set -euo pipefail
[ "$(id -u)" = 0 ] || exec sudo bash "$0" "$@"
export DEBIAN_FRONTEND=noninteractive

DESCARGA=https://github.com/cesarinfc2006/cotizador-instalador/releases/latest/download/cotizador-servidor.tar.gz
PROGRAMA=/opt/cotizador-servidor
CASA=/var/lib/cotizador
NAVEGADOR=$PROGRAMA/navegador
IP=$(curl -fsS4 https://api.ipify.org)
DOMINIO=${1:-${IP//./-}.sslip.io}

echo "== Paquetes del sistema"
apt-get update -q
apt-get install -y -q python3 python3-venv curl caddy

if [ "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -lt 1900000 ] && ! swapon --show | grep -q .; then
  echo "== Poca memoria: agregando 2 GB de intercambio"
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== Programa"
id cotizador >/dev/null 2>&1 || useradd --system --home "$CASA" --shell /usr/sbin/nologin cotizador
install -d -o cotizador -g cotizador "$CASA" "$CASA/datos" "$CASA/respaldos"
nuevo=$(mktemp -d)
curl -fsSL "$DESCARGA" | tar -xz -C "$nuevo"
install -d "$PROGRAMA"
rm -rf "$PROGRAMA/app" "$PROGRAMA/static"
cp -r "$nuevo"/cotizador/app "$nuevo"/cotizador/static "$nuevo"/cotizador/requirements.txt "$PROGRAMA"/
rm -rf "$nuevo"
[ -x "$PROGRAMA/venv/bin/python" ] || python3 -m venv "$PROGRAMA/venv"
"$PROGRAMA/venv/bin/pip" install -q --upgrade pip
"$PROGRAMA/venv/bin/pip" install -q -r "$PROGRAMA/requirements.txt"

echo "== Navegador invisible (Comex y Costco)"
PLAYWRIGHT_BROWSERS_PATH=$NAVEGADOR "$PROGRAMA/venv/bin/python" -m playwright install --with-deps --only-shell chromium
chmod -R a+rX "$PROGRAMA"

cat > /etc/systemd/system/cotizador.service <<UNIDAD
[Unit]
Description=Cotizador de remodelaciones
After=network-online.target
Wants=network-online.target

[Service]
User=cotizador
WorkingDirectory=$PROGRAMA
Environment=COTIZADOR_SERVIDOR=1 COTIZADOR_DOMINIO=$DOMINIO COTIZADOR_DATOS=$CASA/datos
Environment=COTIZADOR_RESPALDOS=$CASA/respaldos PLAYWRIGHT_BROWSERS_PATH=$NAVEGADOR TZ=America/Mexico_City
ExecStart=$PROGRAMA/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --proxy-headers
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$CASA /tmp
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIDAD

cat > /usr/local/bin/cotizador-clave <<CLAVE
#!/bin/sh
# Pone o cambia la contraseña para entrar al Cotizador.
cd $PROGRAMA && exec sudo -u cotizador env COTIZADOR_SERVIDOR=1 COTIZADOR_DOMINIO=$DOMINIO COTIZADOR_DATOS=$CASA/datos \\
  TZ=America/Mexico_City $PROGRAMA/venv/bin/python -m app.telefono
CLAVE
chmod 755 /usr/local/bin/cotizador-clave

echo "== Dirección segura (https) para $DOMINIO"
cat > /etc/caddy/Caddyfile <<CADDY
$DOMINIO {
	encode gzip
	reverse_proxy 127.0.0.1:8765
}
CADDY

echo "== Abrir los puertos 80 y 443"
if command -v iptables >/dev/null && ! iptables -C INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT 2>/dev/null; then
  iptables -I INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT      # las imagenes de Oracle traen todo cerrado
  command -v netfilter-persistent >/dev/null && netfilter-persistent save
fi
command -v ufw >/dev/null && ufw status | grep -q "Status: active" && ufw allow 80,443/tcp

systemctl daemon-reload
systemctl enable --now cotizador
systemctl restart cotizador caddy

echo
for i in $(seq 30); do curl -fsS http://127.0.0.1:8765/api/salud >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:8765/api/salud >/dev/null && echo "El programa responde." || echo "OJO: el programa no responde. Revisa: journalctl -u cotizador -n 50"
echo
echo "Dirección: https://$DOMINIO"
echo "Si es la primera vez, pon la contraseña con:  sudo cotizador-clave"
echo "Si la dirección no abre, revisa en Oracle que la red permita los puertos 80 y 443 (ver instrucciones)."
