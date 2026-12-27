#!/usr/bin/env bash
# Punto de entrada NEXUS; aísla dependencias en .venv para no modificar Python del sistema.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-help}" == "help" || "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "uso: ./run.sh {setup|data|train [pasos]|serve|mcp [flags]|eval [flags]|ask 'pregunta'|all [pasos]}"
  echo "     ./run.sh {test|lint|bench|loadtest|backup|restore|help}"
  echo "  setup descarga corpus y prepara tokenizer/dataset"
  echo "  all prepara el corpus, entrena en segundo plano y levanta la UI en :8080"
  echo "  test ejecuta la suite unittest; lint pasa ruff y node --check"
  echo "  bench mide tokens/s; loadtest mide latencia p50/p95 contra el servidor"
  echo "  backup/restore copian y restauran memoria, documentos y configuración"
  exit 0
fi
case "${1:-}" in setup|data|train|serve|mcp|mini-train|eval|ask|all|test|lint|bench|loadtest|backup|restore) ;; *)
  echo "uso: ./run.sh {setup|data|train [pasos]|serve|mcp [flags]|eval [flags]|ask 'pregunta'|all [pasos]}"
  echo "     ./run.sh {test|lint|bench|loadtest|backup|restore|help}"
  exit 2;; esac
mkdir -p runs models data/tokens
REPO_ROOT="$(cd "$PWD/.." && pwd)"
if [[ -x "$REPO_ROOT/.venv/bin/python" || ! -x "$PWD/.venv/bin/python" ]]; then
  VENV="$REPO_ROOT/.venv"
else
  # Compatibilidad con instalaciones que ya tenían el entorno dentro de nexus/.
  VENV="$PWD/.venv"
fi
if [[ ! -x "$VENV/bin/python" ]]; then
  echo "[deps] creando entorno virtual local en $VENV"
  python3 -m venv "$VENV"
fi
PYTHON="$VENV/bin/python"

need_torch() {
  "$PYTHON" -c "import torch" 2>/dev/null || {
    echo "[deps] instalando PyTorch en .venv…"
    "$PYTHON" -m pip install -q 'torch>=2.2'
  }
}
need_python_deps() {
  "$PYTHON" -c "import numpy, tokenizers, httpx" 2>/dev/null || {
    echo "[deps] instalando numpy, tokenizers y httpx en .venv…"
    "$PYTHON" -m pip install -q 'numpy==2.2.6' 'tokenizers==0.21.1' 'httpx==0.29.0'
  }
}
need_base_deps() {
  "$PYTHON" -c "import numpy, httpx, flask" 2>/dev/null || {
    echo "[deps] instalando numpy, httpx y flask en .venv…"
    "$PYTHON" -m pip install -q 'numpy==2.2.6' 'httpx==0.29.0' 'Flask==3.1.3'
  }
}
need_mcp_deps() {
  "$PYTHON" -c "import numpy" 2>/dev/null || {
    echo "[deps] instalando NumPy para las herramientas MCP…"
    "$PYTHON" -m pip install -q 'numpy==2.2.6'
  }
}
need_all() { need_torch; need_python_deps; }
have_corpus() { find data -maxdepth 1 -type f -name '*.txt' -print -quit | grep -q .; }
ensure_corpus() {
  if ! have_corpus; then bash src/fetch_corpus.sh; fi
  if ! have_corpus; then echo "[error] no se pudo descargar ningún documento" >&2; exit 1; fi
}
prepare_dataset() {
  ensure_corpus
  "$PYTHON" src/corpus.py "$@"
}
have_dataset() {
  [[ -f data/tokens/train.bin && -f data/tokens/val.bin && -f data/tokens/vocab.json && -f models/tokenizer.json ]]
}
have_checkpoint() { [[ -f "$("$PYTHON" -c 'import json; print(json.load(open("config.json"))["train"]["ckpt"])')" ]]; }
is_release_dataset() {
  "$PYTHON" -c 'import json; m=json.load(open("data/tokens/manifest.json")); raise SystemExit(0 if str(m.get("source", "")).startswith("release ") else 1)' 2>/dev/null
}

case "${1:-help}" in
  setup)
    need_all
    ensure_corpus
    if is_release_dataset && have_dataset; then
      echo "[data] preservando tokenizer/dataset asociados al checkpoint publicado"
    elif ! have_dataset || ! is_release_dataset; then
      prepare_dataset
    fi
    ;;
  data)
    need_python_deps
    ensure_corpus
    if have_checkpoint; then
      if ! have_dataset; then
        echo "[error] checkpoint existente sin datos/tokenizer completos; ejecuta ./get_model.sh o restaura los artefactos" >&2
        exit 1
      fi
      echo "[data] checkpoint existente: conservo train.bin/tokenizer para evitar incompatibilidad; corpus listo para RAG"
    else
      "$PYTHON" src/corpus.py --force
    fi
    ;;
  train)
    need_all
    if [[ -n "${2:-}" ]]; then "$PYTHON" -u src/train.py --steps "$2"; else "$PYTHON" -u src/train.py; fi
    ;;
  mini-train)
    need_base_deps
    shift
    "$PYTHON" -u scripts/mini_train.py "$@"
    ;;
  mcp)
    # MCP stdio no necesita torch, tokenizers ni Flask; sólo NumPy si se usa RAG.
    need_mcp_deps
    shift
    "$PYTHON" -u src/mcp_server.py "$@"
    ;;
  serve)
    # El servidor y el arnés no necesitan torch ni tokenizers en Termux.
    need_base_deps
    "$PYTHON" -u src/server.py
    ;;
  eval)
    need_all
    shift
    "$PYTHON" -u src/eval.py "$@"
    ;;
  ask)
    need_all
    shift
    "$PYTHON" src/ask.py "$@"
    ;;
  test)
    need_base_deps
    shift
    ( cd .. && "$PYTHON" -m unittest discover -s tests "$@" )
    ;;
  lint)
    need_base_deps
    "$PYTHON" -m pip show ruff >/dev/null 2>&1 || "$PYTHON" -m pip install -q 'ruff==0.17.8'
    ( cd .. && "$PYTHON" -m ruff check . )
    if "$PYTHON" -c "import mypy" 2>/dev/null; then
      ( cd .. && "$PYTHON" -m mypy )
    else
      echo "[lint] mypy no instalado: se omite (pip install -r requirements-dev.txt)"
    fi
    if command -v node >/dev/null 2>&1; then
      for js in web/*.js; do node --check "$js"; done
    else
      echo "[lint] node no disponible: se omite la comprobación de JavaScript"
    fi
    ;;
  bench)
    need_python_deps
    shift
    "$PYTHON" scripts/bench.py "$@"
    ;;
  loadtest)
    need_python_deps
    shift
    "$PYTHON" scripts/loadtest.py "$@"
    ;;
  backup)
    shift
    "$PYTHON" scripts/backup.py "$@"
    ;;
  restore)
    shift
    "$PYTHON" scripts/restore.py "$@"
    ;;
  all)
    need_all
    if ! have_dataset; then
      if have_checkpoint; then
        echo "[error] hay checkpoint pero faltan tokenizer/datos compatibles; ejecuta ./get_model.sh" >&2
        exit 1
      fi
      prepare_dataset
    elif ! have_corpus; then
      echo "[warn] datos de entrenamiento existen, pero el corpus de búsqueda está vacío"
    fi
    nohup "$PYTHON" -u src/train.py --steps "${2:-3500}" >> runs/train.log 2>&1 &
    echo "[train] proceso iniciado (PID $!)"
    "$PYTHON" -u src/server.py
    ;;
esac
