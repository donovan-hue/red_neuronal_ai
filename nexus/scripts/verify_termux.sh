#!/usr/bin/env bash
# Verificación única de NEXUS en Termux (o Linux): repo, checkpoint, pruebas, lint,
# checklist, servidor HTTP y cliente MCP. Resumen con [ok]/[FALLA]/[salta] y código
# de salida 1 si algo falla. Uso: bash nexus/scripts/verify_termux.sh [--quick]
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 2
PY="${PYTHON:-$ROOT/.venv/bin/python}"
PORT="${VERIFY_PORT:-}"
if [ -z "$PORT" ] && [ -x "$PY" ]; then
  PORT=$("$PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
fi
PORT="${PORT:-8099}"
QUICK=0
[ "${1:-}" = "--quick" ] && QUICK=1
LOGDIR="${HOME:-$ROOT}"
ok=0; fail=0; skip=0
pass() { printf '[ok]    %s\n' "$1"; ok=$((ok + 1)); }
bad()  { printf '[FALLA] %s\n' "$1"; fail=$((fail + 1)); }
skp()  { printf '[salta] %s\n' "$1"; skip=$((skip + 1)); }

echo "== 1. repositorio =="
printf 'rama: %s\n' "$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
printf 'commit: %s\n' "$(git rev-parse --short HEAD 2>/dev/null || echo '?')"
if [ -z "$(git status --porcelain 2>/dev/null)" ]; then
  pass "árbol de trabajo limpio"
else
  bad "hay cambios sin confirmar (git status --short)"
  git status --short | head -5
fi

echo "== 2. checkpoint =="
if [ -f modelo.npz ] && sha256sum -c modelo.npz.sha256 >/dev/null 2>&1; then
  pass "hash de modelo.npz"
else
  bad "hash de modelo.npz (ver tabla de TERMUX.md)"
fi

echo "== 3. pruebas =="
if [ -x "$PY" ]; then
  log="$LOGDIR/verify-tests.log"
  if "$PY" -m unittest discover -s tests >"$log" 2>&1; then
    pass "unittest: $(grep -E '^Ran ' "$log" | tail -1)"
  else
    bad "unittest: ver $log"
  fi
  if sha256sum -c modelo.npz.sha256 >/dev/null 2>&1; then
    pass "checkpoint intacto tras las pruebas"
  else
    bad "las pruebas reescribieron modelo.npz"
  fi
else
  bad "no existe $PY (¿creaste el .venv?)"
fi

echo "== 4. lint =="
RUFF="$(command -v ruff 2>/dev/null || true)"
[ -z "$RUFF" ] && [ -x "$ROOT/.venv/bin/ruff" ] && RUFF="$ROOT/.venv/bin/ruff"
if [ -n "$RUFF" ]; then
  if "$RUFF" check . >/dev/null 2>&1; then pass "ruff"; else bad "ruff check . (ver salida)"; fi
else
  skp "ruff no instalado (pkg install ruff)"
fi

echo "== 5. checklist =="
if [ -f checklist_local/server.py ] && [ -x "$PY" ]; then
  clog="$LOGDIR/verify-checklist.log"
  if "$PY" checklist_local/server.py --run >"$clog" 2>&1; then
    pass "checklist: $(tail -1 "$clog")"
  else
    bad "checklist: ver $clog"
  fi
else
  skp "checklist_local no disponible"
fi

if [ "$QUICK" = "0" ]; then
  echo "== 6. servidor HTTP =="
  if [ -x "$PY" ] && command -v curl >/dev/null 2>&1; then
    slog="$LOGDIR/verify-server.log"
    ( cd nexus && PORT="$PORT" "$PY" -u src/server.py >"$slog" 2>&1 & echo $! >"$LOGDIR/verify-server.pid" )
    up=0
    for _ in $(seq 1 30); do
      if curl -fsS -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then up=1; break; fi
      sleep 1
    done
    if [ "$up" = "1" ]; then
      h=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/health")
      i=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")
      r=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/ready")
      n=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/no-existe")
      m=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/v1/models")
      a=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/app.js")
      c=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/style.css")
      if [ "$h" = "200" ] && [ "$i" = "200" ] && { [ "$r" = "200" ] || [ "$r" = "503" ]; } \
         && [ "$n" = "404" ] && [ "$m" = "200" ] && [ "$a" = "200" ] && [ "$c" = "200" ]; then
        pass "servidor: health=$h index=$i app.js=$a css=$c ready=$r v1/models=$m 404=$n"
      else
        bad "servidor: health=$h index=$i app.js=$a css=$c ready=$r v1/models=$m 404=$n"
      fi
    else
      bad "el servidor no respondió en el puerto $PORT (ver $slog)"
    fi
    kill "$(cat "$LOGDIR/verify-server.pid" 2>/dev/null)" 2>/dev/null
    rm -f "$LOGDIR/verify-server.pid"
  else
    skp "servidor: falta curl o el intérprete"
  fi

  echo "== 7. exposición a la red =="
  if [ -x "$PY" ]; then
    if NEXUS_ALLOW_PUBLIC= "$PY" -c "import sys; sys.path.insert(0, 'nexus/src'); import server; \
server.server_address({'server': {'host': '0.0.0.0', 'port': 1}})" >/dev/null 2>&1; then
      bad "acepta escuchar en 0.0.0.0 sin permiso"
    else
      pass "bind público bloqueado por defecto"
    fi
  else
    skp "exposición: falta el intérprete"
  fi

  echo "== 8. servidor MCP propio =="
  if [ -x "$PY" ] && [ -f nexus/src/mcp_server.py ]; then
    mout=$(printf '%s\n%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
      '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' |
      "$PY" nexus/src/mcp_server.py --allow calc 2>/dev/null)
    if printf '%s' "$mout" | grep -q '"nexus"' && printf '%s' "$mout" | grep -q '"calc"'; then
      pass "servidor MCP propio: initialize + tools/list"
    else
      bad "servidor MCP propio no respondió"
    fi
  else
    skp "servidor MCP propio no disponible"
  fi

  echo "== 9. cliente MCP KRONOS (opcional) =="
  kmcp="$HOME/PROYECTOS/KRONOS/kronos-mcp"
  if [ -f "$kmcp/dist/index.js" ] && command -v node >/dev/null 2>&1 && [ -x "$PY" ]; then
    if "$PY" - "$kmcp" >"$LOGDIR/verify-mcp.log" 2>&1 <<'PYEOF'
import os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "nexus", "src"))
import mcp
c = mcp.MCPClient("node", ["dist/index.js"], cwd=sys.argv[1], timeout=30)
try:
    c.start()
    print(len(c.tools))
finally:
    c.close()
PYEOF
    then
      pass "MCP KRONOS: $(tail -1 "$LOGDIR/verify-mcp.log") herramientas"
    else
      bad "MCP KRONOS: ver $LOGDIR/verify-mcp.log"
    fi
  else
    skp "MCP KRONOS no disponible en esta máquina"
  fi
fi

echo "== resumen =="
printf 'ok=%d falla=%d salta=%d\n' "$ok" "$fail" "$skip"
[ "$fail" -eq 0 ]
