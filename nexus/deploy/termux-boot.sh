#!/data/data/com.termux/files/usr/bin/bash
# Arranque con Termux:Boot. Copia este archivo en ~/.termux/boot/ y dale permisos.
set -euo pipefail
termux-wake-lock || true
export NEXUS_AUTH_FILE="${NEXUS_AUTH_FILE:-$HOME/.nexus-private/users.json}"
export NEXUS_PRIVATE_MODE=1
cd "$HOME/red_neuronal_ai/nexus"
exec ./run.sh serve >> "$HOME/nexus-boot.log" 2>&1
