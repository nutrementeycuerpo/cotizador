#!/bin/sh
# Conecta esta compu con el telefono usando Tailscale (lo abre "Conectar teléfono" del menu).
terminar() { echo; printf 'Presiona Enter para cerrar.'; read -r _; exit "$1"; }
falla() { echo; echo "No se pudo: $1"; terminar 1; }

echo "Conectar el Cotizador con el teléfono"
echo "Ubuntu va a pedir tu contraseña. No se ve nada mientras la escribes."
echo
if ! command -v tailscale >/dev/null; then
  echo "Instalando Tailscale..."
  sudo apt-get install -y curl || falla "no se pudo instalar curl. Revisa tu internet."
  guion=$(mktemp) || falla "no hay espacio."
  curl -fsSL https://tailscale.com/install.sh -o "$guion" || falla "no se pudo descargar Tailscale. Revisa tu internet."
  sh "$guion" || falla "no se pudo instalar Tailscale."
  rm -f "$guion"
fi
echo
echo "Si aparece una dirección https://login.tailscale.com, ábrela (Ctrl + clic) y entra con tu cuenta."
sudo tailscale up || falla "no se conectó la cuenta."
echo
echo "Si aparece otra dirección, ábrela y presiona Enable para permitir la conexión segura."
sudo tailscale serve --bg 8765 || falla "no se pudo publicar el Cotizador en tu red."
echo
echo "Listo. Abre el Cotizador, Configuración, Usar en el teléfono."
terminar 0
