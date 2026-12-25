#!/usr/bin/env bash
# Deja Sábado como una app del teléfono: atajo de un toque y arranque al encender.
# Uso: bash nexus/scripts/install_home.sh
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SHORTCUTS="$HOME/.shortcuts"
BOOT="$HOME/.termux/boot"

echo "== Sábado · icono y arranque automático =="
mkdir -p "$SHORTCUTS" "$BOOT"

cat > "$SHORTCUTS/Sabado.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$ROOT" && bash nexus/scripts/serve_termux.sh --open-only
EOF

cat > "$BOOT/sabado.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock 2>/dev/null
cd "$ROOT" && bash nexus/scripts/serve_termux.sh --no-open
EOF

chmod +x "$SHORTCUTS/Sabado.sh" "$BOOT/sabado.sh"

echo "   atajo creado:   $SHORTCUTS/Sabado.sh"
echo "   arranque boot:  $BOOT/sabado.sh"
echo
echo "Falta activarlos en Android (una sola vez):"
echo " 1. Instala desde F-Droid: Termux:Widget y Termux:Boot."
echo " 2. Mantén pulsado el escritorio > Widgets > Termux:Widget > Sabado."
echo " 3. Abre Termux:Boot una vez para que registre el arranque."
echo " 4. En Chrome, abre http://127.0.0.1:8080 y usa 'Instalar aplicación'"
echo "    (menú de tres puntos) para tener el icono de Sábado."
echo
echo "Desde ese momento: tocas el icono y se abre; al encender el teléfono"
echo "el servidor arranca solo con wakelock."
