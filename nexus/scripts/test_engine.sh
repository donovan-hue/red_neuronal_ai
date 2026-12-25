#!/usr/bin/env bash
# Comprueba de verdad si Sábado responde y con qué motor. Uso:
#   bash nexus/scripts/test_engine.sh            # pregunta de prueba
#   bash nexus/scripts/test_engine.sh "texto"    # tu propia pregunta
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PORT="${PORT:-8080}"
BASE="http://127.0.0.1:$PORT"
Q="${1:-Di en una sola frase corta quién eres y qué modelo te responde.}"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

echo "== ¿Está Sábado respondiendo? =="

code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$BASE/api/health" 2>/dev/null || echo 000)"
if [ "$code" != "200" ]; then
  echo "[NO] el servidor no responde en $BASE (¿lo arrancaste?)"
  echo "     arranque: bash nexus/scripts/serve_termux.sh"
  exit 1
fi
echo "[SÍ] servidor arriba en $BASE"

"$PY" - "$BASE" "$Q" <<'PYEOF'
import json
import sys
import urllib.request

base, question = sys.argv[1], sys.argv[2]

def get(path):
    with urllib.request.urlopen(base + path, timeout=10) as resp:
        return json.load(resp)

status = get("/api/status")
engine = status.get("engine") or {}
provider = engine.get("provider") or "arnés (sin modelo de lenguaje)"
local = status.get("local_model") or {}
print(f"[{'SÍ' if engine else 'NO'}] motor activo: {provider}")
print(f"[{'SÍ' if local.get('reachable') else 'NO'}] modelo local en el teléfono: "
      f"{local.get('url')} -> {'responde' if local.get('reachable') else 'no responde'}")

body = json.dumps({"message": question}).encode()
req = urllib.request.Request(base + "/api/chat", data=body,
                             headers={"Content-Type": "application/json"})
text, error = [], None
try:
    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            if event.get("type") == "token":
                text.append(event.get("text") or "")
            elif event.get("type") == "error":
                error = event.get("message") or "error sin detalle"
            elif event.get("type") == "done" and not text:
                text.append(event.get("answer") or "")
except Exception as exc:  # red, timeout, cierre inesperado
    error = f"{type(exc).__name__}: {exc}"

answer = "".join(text).strip()
print("\n-- pregunta --\n" + question)
if answer:
    print("-- respuesta --\n" + answer[:600])
if error:
    print("-- error --\n" + str(error)[:300])

real = bool(engine) and answer and not error
print("\nVEREDICTO:", "el modelo real respondió" if real else
      "NO respondió un modelo: revisa el mensaje de arriba")
raise SystemExit(0 if real else 1)
PYEOF
