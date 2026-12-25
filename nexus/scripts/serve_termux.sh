#!/usr/bin/env bash
# Arranca o detiene Sábado (NEXUS) en Termux, solo en 127.0.0.1.
# Uso: bash nexus/scripts/serve_termux.sh [--stop]
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 2
PY="$ROOT/.venv/bin/python"
PORT="${PORT:-8080}"
LOG="${HOME:-$ROOT}/server.log"
PIDFILE="${HOME:-$ROOT}/server.pid"

stop_servers() {
  if [ -x "$PY" ]; then
    "$PY" - <<'PYEOF'
import glob, os, signal, time
killed = []
for path in glob.glob('/proc/[0-9]*/cmdline'):
    try:
        cmd = open(path, 'rb').read().decode('utf-8', 'replace')
    except OSError:
        continue
    if 'server.py' in cmd:
        pid = int(path.split('/')[2])
        if pid != os.getpid():
            try:
                os.kill(pid, signal.SIGTERM)
                killed.append(pid)
            except OSError:
                pass
print('   cerrados:', killed or 'ninguno')
time.sleep(1)
PYEOF
  else
    pkill -f "src/server.py" 2>/dev/null || true
  fi
}

if [ "${1:-}" = "--stop" ]; then
  echo "-- deteniendo Sábado"
  stop_servers
  rm -f "$PIDFILE"
  exit 0
fi

if [ ! -x "$PY" ]; then
  echo "FALLA: no existe .venv. Ejecuta: bash nexus/scripts/install_termux.sh"
  exit 1
fi

echo "-- deteniendo instancias previas"
stop_servers

echo "-- arrancando en el puerto $PORT (solo local)"
(PORT="$PORT" nohup "$PY" -u nexus/src/server.py >"$LOG" 2>&1 & echo $! >"$PIDFILE")

for _ in $(seq 1 20); do
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    echo "   Sábado escuchando en http://127.0.0.1:$PORT"
    echo "   detener: bash nexus/scripts/serve_termux.sh --stop"
    exit 0
  fi
  sleep 1
done

echo "FALLA: no respondió. Últimas líneas del log:"
tail -n 8 "$LOG" 2>/dev/null
exit 1
