#!/usr/bin/env bash
# Instalación de Sábado (NEXUS) en Termux / Android.
# Uso: bash nexus/scripts/install_termux.sh
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 2
PY="$ROOT/.venv/bin/python"

echo "== Sábado · instalación =="
echo "directorio: $ROOT"

if command -v pkg >/dev/null 2>&1; then
  echo "-- paquetes de Termux (python, nodejs, curl, ruff)"
  pkg install -y python nodejs curl ruff termux-api >/dev/null 2>&1 ||
    echo "   aviso: instala a mano 'pkg install python nodejs curl ruff termux-api'"
else
  echo "-- sin 'pkg': se asume Linux con python3"
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "FALLA: falta python3"; exit 1
fi
python3 -c 'import sys; print("   python", sys.version.split()[0])'

if [ ! -x "$PY" ]; then
  echo "-- creando .venv con numpy del sistema"
  python3 -m venv --system-site-packages .venv || { echo "FALLA: no se pudo crear .venv"; exit 1; }
fi

echo "-- dependencias de Python (NumPy, HTTPX y Flask; sin torch)"
"$PY" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
if ! "$PY" -m pip install --quiet -r nexus/requirements-termux.txt; then
  echo "   aviso: pip falló; revisa la conexión"
fi

echo "-- checkpoint íntegro"
if sha256sum -c modelo.npz.sha256 >/dev/null 2>&1; then
  echo "   modelo.npz: OK"
else
  echo "   FALLA: el hash de modelo.npz no coincide"; exit 1
fi

echo "-- pruebas (puede tardar un minuto)"
if "$PY" -m unittest discover -s tests >"$HOME/install-tests.log" 2>&1; then
  echo "   $(grep -E '^Ran ' "$HOME/install-tests.log" | tail -1) — OK"
else
  echo "   FALLA: revisa $HOME/install-tests.log"; exit 1
fi

echo "-- modelo pequeño entrenado en el corpus"
if bash nexus/run.sh mini-train --steps 240 2>/dev/null | tail -1; then
  :
else
  echo "   aviso: sin corpus todavía; sube documentos en la interfaz y repite"
fi

echo
echo "Listo. Para arrancar:   bash nexus/scripts/serve_termux.sh"
echo "Para detener:           bash nexus/scripts/serve_termux.sh --stop"
echo "Abre en el navegador:   http://127.0.0.1:8080"
