#!/usr/bin/env bash
# Modelo de lenguaje real dentro del teléfono con llama.cpp (sin claves, sin nube).
# Uso: bash nexus/scripts/set_local_model.sh [--small|--large|--start|--status|--stop]
#   --start  arranca el modelo ya descargado (sin bajar nada)
#   (sin opción) Qwen2.5 1.5B ~1 GB · --small 0.5B ~0.4 GB · --large 3B ~1.9 GB
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/nexus/.env"
LLM_PORT="${NEXUS_LOCAL_PORT:-8081}"
MODEL_DIR="$HOME/models"
MODEL="$MODEL_DIR/qwen2.5-1.5b-instruct-q4_k_m.gguf"
URL="https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"
PIDFILE="$HOME/llama.pid"
LOG="$HOME/llama.log"
BASE="http://127.0.0.1:$LLM_PORT/v1"

alive() { curl -fsS -m 2 "$BASE/models" >/dev/null 2>&1; }

if [ "${1:-}" = "--status" ]; then
  if alive; then
    echo "modelo local: ARRIBA en $BASE"
    curl -fsS -m 3 "$BASE/models" | head -c 300; echo
  else
    echo "modelo local: apagado (arranca con: bash nexus/scripts/set_local_model.sh)"
  fi
  exit 0
fi

if [ "${1:-}" = "--stop" ]; then
  for pid in $(cat "$PIDFILE" 2>/dev/null) $(pgrep -f llama-server 2>/dev/null); do
    kill "$pid" 2>/dev/null && echo "cerrado $pid"
  done
  rm -f "$PIDFILE"
  exit 0
fi

NEED_MB=1300
START_ONLY=0
if [ "${1:-}" = "--start" ]; then
  START_ONLY=1
  # Reutiliza el modelo más reciente que ya esté descargado.
  newest="$(ls -t "$MODEL_DIR"/*.gguf 2>/dev/null | head -1)"
  if [ -z "$newest" ]; then
    echo "no hay ningún modelo descargado en $MODEL_DIR"
    echo "descarga uno con: bash nexus/scripts/set_local_model.sh [--small|--large]"
    exit 1
  fi
  MODEL="$newest"
  case "$(basename "$MODEL")" in
    *3b*) NEED_MB=2600 ;;
    *0.5b*) NEED_MB=800 ;;
  esac
fi
if [ "${1:-}" = "--small" ]; then
  MODEL="$MODEL_DIR/qwen2.5-0.5b-instruct-q4_k_m.gguf"
  URL="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf"
  NEED_MB=800
elif [ "${1:-}" = "--large" ]; then
  MODEL="$MODEL_DIR/qwen2.5-3b-instruct-q4_k_m.gguf"
  URL="https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
  NEED_MB=2600
fi

echo "== Modelo de lenguaje dentro del teléfono =="

if [ "$START_ONLY" = "1" ] && ! command -v llama-server >/dev/null 2>&1; then
  echo "FALLA: falta llama-server; instálalo con: pkg install llama-cpp"
  exit 2
fi

if ! command -v llama-server >/dev/null 2>&1; then
  echo "-- instalando llama.cpp"
  pkg install -y llama-cpp >/dev/null 2>&1 || true
  if ! command -v llama-server >/dev/null 2>&1; then
    pkg install -y tur-repo >/dev/null 2>&1 || true
    pkg install -y llama-cpp >/dev/null 2>&1 || true
  fi
fi
if ! command -v llama-server >/dev/null 2>&1; then
  echo "FALLA: no hay llama-server. Instala a mano:"
  echo "  pkg install llama-cpp    (si falla: pkg install tur-repo && pkg install llama-cpp)"
  echo "  o compila: pkg install git cmake && git clone https://github.com/ggml-org/llama.cpp"
  exit 2
fi

mkdir -p "$MODEL_DIR"
free_mb=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print int($4/1024)}')
[ -n "${free_mb:-}" ] && echo "   espacio libre en el teléfono: ${free_mb} MB"
if [ -n "${free_mb:-}" ] && [ "$free_mb" -lt 1500 ]; then
  echo "FALLA: menos de 1.5 GB libres; libera espacio o usa --small"
  exit 2
fi

if [ "$START_ONLY" = "0" ] && [ ! -s "$MODEL" ]; then
  echo "-- descargando $(basename "$MODEL") (puede tardar varios minutos)"
  if ! curl -L --fail --progress-bar -C - -o "$MODEL" "$URL"; then
    rm -f "$MODEL"
    echo "FALLA: no se pudo descargar el modelo; revisa la conexión y reintenta"
    exit 2
  fi
fi
echo "   modelo: $MODEL ($(du -h "$MODEL" | cut -f1))"
ram_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)
if [ "${ram_mb:-0}" -gt 0 ] && [ "$ram_mb" -lt "$NEED_MB" ]; then
  echo "   AVISO: el teléfono tiene ${ram_mb} MB de RAM y este modelo pide ~${NEED_MB} MB."
  echo "          Si va lento o Android lo cierra, usa --small (0.5B)."
fi

if alive; then
  echo "   ya estaba arriba en $BASE"
  exit 0
fi

echo "-- arrancando llama-server en $BASE"
(command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null) || true
nohup llama-server -m "$MODEL" --host 127.0.0.1 --port "$LLM_PORT" \
  -c 4096 --threads "$(nproc 2>/dev/null || echo 4)" >"$LOG" 2>&1 &
echo $! > "$PIDFILE"

for _ in $(seq 1 90); do
  alive && break
  sleep 1
done
if ! alive; then
  echo "FALLA: el modelo no respondió; revisa $LOG"
  exit 2
fi

umask 077
touch "$ENV_FILE"
for var in NEXUS_LOCAL_URL NEXUS_LOCAL_MODEL; do
  if grep -q "^${var}=" "$ENV_FILE" 2>/dev/null; then
    tmp="$(mktemp)"; grep -v "^${var}=" "$ENV_FILE" > "$tmp" || true; mv "$tmp" "$ENV_FILE"
  fi
done
printf 'NEXUS_LOCAL_URL=%s\nNEXUS_LOCAL_MODEL=local\n' "$BASE" >> "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "   listo: modelo local escuchando en $BASE"
echo "   reinicia Sábado:  bash nexus/scripts/serve_termux.sh"
echo "   el motor elegirá este modelo solo; no necesita internet ni claves."
