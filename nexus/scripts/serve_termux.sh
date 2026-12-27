#!/usr/bin/env bash
# Arranca, detiene o consulta Sábado (NEXUS) en Termux, solo en 127.0.0.1.
# Uso: bash nexus/scripts/serve_termux.sh [--stop|--status|--fg|--no-open|--open-only]
#   --open-only  si ya está arriba, solo abre el navegador (atajo del teléfono)
#   --fg  ejecuta en primer plano (no lo mata Android al salir de Termux)
#   --dev igual que --fg pero mostrando en pantalla los registros del backend
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 2
PY="$ROOT/.venv/bin/python"
PORT="${PORT:-8080}"
LOG="${HOME:-$ROOT}/server.log"
PIDFILE="${HOME:-$ROOT}/server.pid"

stop_servers() {
  if [ -x "$PY" ]; then
    ROOT="$ROOT" "$PY" - <<'PYEOF'
import glob, os, signal, time
root = os.path.realpath(os.environ['ROOT'])
target = os.path.realpath(os.path.join(root, 'nexus', 'src', 'server.py'))
killed = []
for path in glob.glob('/proc/[0-9]*/cmdline'):
    pid = int(path.split('/')[2])
    if pid == os.getpid():
        continue
    try:
        with open(path, 'rb') as stream:
            raw = stream.read()
        args = [part.decode('utf-8', 'replace') for part in raw.split(b'\0') if part]
        cwd = os.readlink('/proc/%d/cwd' % pid)
    except OSError:
        continue
    for arg in args:
        candidate = arg if os.path.isabs(arg) else os.path.join(cwd, arg)
        if os.path.realpath(candidate) == target:
            try:
                os.kill(pid, signal.SIGTERM)
                killed.append(pid)
            except OSError:
                pass
            break
print('   cerrados:', killed or 'ninguno')
time.sleep(1)
PYEOF
  else
    pkill -f "src/server.py" 2>/dev/null || true
  fi
}

open_browser() {
  [ "${NO_OPEN:-0}" = "1" ] && { echo "   abre a mano: http://127.0.0.1:$PORT"; return 0; }
  if command -v termux-open-url >/dev/null 2>&1; then
    termux-open-url "http://127.0.0.1:$PORT" >/dev/null 2>&1 && { echo "   navegador abierto"; return 0; }
  fi
  if command -v am >/dev/null 2>&1; then
    am start -a android.intent.action.VIEW -d "http://127.0.0.1:$PORT" >/dev/null 2>&1 &&
      { echo "   navegador abierto"; return 0; }
  fi
  echo "   abre a mano: http://127.0.0.1:$PORT"
}

health_code() {
  curl -s -o /dev/null -m 2 -w '%{http_code}' "http://127.0.0.1:$PORT/api/health" 2>/dev/null || echo "000"
}

NO_OPEN=0
for arg in "$@"; do
  [ "$arg" = "--no-open" ] && NO_OPEN=1
done

if [ "${1:-}" = "--dev" ]; then
  echo "-- modo desarrollo: los errores se ven aquí y quedan en runs/nexus.log"
  echo "   frontend: navegador en http://127.0.0.1:$PORT (se abre solo)"
  echo "   backend : esta terminal · Ctrl+C para detener"
  echo
  stop_servers
  (command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null) || true
  ( sleep 2; open_browser ) &
  NEXUS_LOG_CONSOLE=1 PORT="$PORT" exec "$PY" -u nexus/src/server.py
fi

if [ "${1:-}" = "--open-only" ]; then
  if [ "$(health_code)" = "200" ]; then
    echo "-- ya está arriba en el puerto $PORT"
    open_browser
    exit 0
  fi
  set -- ""   # sigue al arranque normal
fi

if [ "${1:-}" = "--status" ]; then
  code="$(health_code)"
  echo "puerto $PORT: http=$code"
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/api/status" >/dev/null 2>&1; then
    PORT="$PORT" "$PY" - <<'PYEOF'
import json, os, urllib.request
try:
    url = 'http://127.0.0.1:%s/api/status' % os.environ['PORT']
    data = json.load(urllib.request.urlopen(url, timeout=5))
    print('  motor:', data.get('engine') or 'arnés determinista')
    print('  mini :', data.get('mini'))
except Exception as exc:
    print('  estado no disponible:', type(exc).__name__)
PYEOF
  fi
  if [ -f "$PIDFILE" ]; then echo "  pid guardado: $(cat "$PIDFILE")"; fi
  [ "$code" = "200" ] && exit 0 || exit 1
fi

if [ "${1:-}" = "--stop" ]; then
  echo "-- deteniendo Sábado"
  stop_servers
  rm -f "$PIDFILE"
  command -v termux-wake-unlock >/dev/null 2>&1 && termux-wake-unlock 2>/dev/null
  exit 0
fi

if [ ! -x "$PY" ]; then
  echo "FALLA: no existe .venv. Ejecuta: bash nexus/scripts/install_termux.sh"
  exit 1
fi

echo "-- deteniendo instancias previas"
stop_servers

# El modelo del teléfono es otro servicio (:8081): se levanta aquí si hace falta,
# para que un solo comando deje todo funcionando.
MODELS_DIR="$HOME/models"
if ! curl -fsS -m 1 http://127.0.0.1:8081/v1/models >/dev/null 2>&1; then
  if command -v llama-server >/dev/null 2>&1 && ls "$MODELS_DIR"/*.gguf >/dev/null 2>&1; then
    echo "-- levantando el modelo del teléfono (puerto 8081)"
    bash "$ROOT/nexus/scripts/set_local_model.sh" --start | sed 's/^/   /'
  fi
fi

# Android mata los procesos en segundo plano si no hay wakelock.
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock 2>/dev/null && echo "   wakelock activo (evita que Android lo cierre)"
else
  echo "   aviso: instala termux-api para que Android no cierre el servidor"
fi

if [ "${1:-}" = "--fg" ]; then
  echo "-- ejecutando en primer plano; Ctrl+C para detener"
  PORT="$PORT" exec "$PY" -u nexus/src/server.py
fi

echo "-- arrancando en el puerto $PORT (solo local)"
(
  PORT="$PORT" nohup "$PY" -u nexus/src/server.py >"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  disown 2>/dev/null || true
)

for _ in $(seq 1 20); do
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    echo "   Sábado escuchando en http://127.0.0.1:$PORT"
    open_browser
    echo "   estado:  bash nexus/scripts/serve_termux.sh --status"
    echo "   detener: bash nexus/scripts/serve_termux.sh --stop"
    exit 0
  fi
  sleep 1
done

echo "FALLA: no respondió. Últimas líneas del log:"
tail -n 8 "$LOG" 2>/dev/null
exit 1
