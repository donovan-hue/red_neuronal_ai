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
echo "4) Sin nube: modelo dentro del teléfono (llama.cpp)"
printf 'Elige 1-4 [1]: '
read -r choice
case "${choice:-1}" in
  1) VAR=GEMINI_API_KEY ; NAME=gemini ;;
  2) VAR=OPENAI_API_KEY ; NAME=openai ;;
  3) VAR=ANTHROPIC_API_KEY ; NAME=anthropic ;;
  4) exec bash "$ROOT/nexus/scripts/set_local_model.sh" ;;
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

echo "-- probando la clave con una pregunta real"
NEXUS_ROOT="$ROOT" VALIDATE_PROVIDER="$NAME" "$ROOT/.venv/bin/python" - <<'PYEOF'
import os
import sys

root = os.environ.get("NEXUS_ROOT") or os.getcwd()
sys.path.insert(0, os.path.join(root, "nexus", "src"))
import config
import engine

name = os.environ["VALIDATE_PROVIDER"]
cfg = config.load(os.path.join(root, "nexus", "config.json"))
env_file = os.path.join(root, "nexus", ".env")
with open(env_file, encoding="utf-8") as handle:
    for line in handle:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip().strip('"').strip("'")

key = os.environ.get(cfg["providers"][name]["key_env"], "")
if name == "gemini" and not key.startswith("AIza"):
    print("   aviso: las claves de Gemini empiezan por 'AIza'")

try:
    eng = engine.APIEngine(cfg, name)
    reply = eng.complete("Responde solo con la palabra: hola", max_new=24, temperature=0.2)
except engine.ProviderError as exc:
    text = str(exc)
    print("FALLA: el proveedor rechazó la petición ->", text[:160])
    print("   revisa que la clave sea correcta, que la API esté habilitada y que haya internet")
    raise SystemExit(2)
except Exception as exc:
    print("FALLA:", type(exc).__name__, exc)
    raise SystemExit(2)

print("OK: el modelo contestó ->", (reply or "").strip()[:80])
print("   proveedor:", name, "· modelo:", cfg["providers"][name]["model"])
PYEOF
status=$?
if [ "$status" -ne 0 ]; then
  echo "la clave quedó guardada, pero no funcionó: corrige y vuelve a ejecutar este script"
  exit "$status"
fi
echo "reinicia para aplicarla:  bash nexus/scripts/serve_termux.sh"
