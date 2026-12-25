#!/usr/bin/env bash
# Configura una clave de proveedor para que Sábado use un modelo de lenguaje real.
# Uso: bash nexus/scripts/set_provider.sh
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/nexus/.env"

echo "== Conectar un modelo de lenguaje real =="
echo "1) Gemini  · capa gratis      https://aistudio.google.com/apikey"
echo "2) OpenAI  · de pago          https://platform.openai.com/api-keys"
echo "3) Anthropic · de pago        https://console.anthropic.com/settings/keys"
printf 'Elige 1-3 [1]: '
read -r choice
case "${choice:-1}" in
  1) VAR=GEMINI_API_KEY ;;
  2) VAR=OPENAI_API_KEY ;;
  3) VAR=ANTHROPIC_API_KEY ;;
  *) echo "opción no válida"; exit 2 ;;
esac

printf 'Pega la clave de %s (no se mostrará): ' "$VAR"
read -r secret
if [ -z "${secret:-}" ]; then
  echo "FALLA: clave vacía"; exit 2
fi

umask 077
touch "$ENV_FILE"
# Reemplaza la línea si ya existía
if grep -q "^${VAR}=" "$ENV_FILE" 2>/dev/null; then
  tmp="$(mktemp)"
  grep -v "^${VAR}=" "$ENV_FILE" > "$tmp" || true
  mv "$tmp" "$ENV_FILE"
fi
printf '%s=%s\n' "$VAR" "$secret" >> "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "clave guardada en $ENV_FILE (permisos 600)"
echo "reinicia para aplicarla:  bash nexus/scripts/serve_termux.sh"
