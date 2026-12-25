"""Entrena el buscador neuronal (NumPy) sobre el corpus indexado.

Uso:
    python3 nexus/scripts/mini_train.py --steps 240 --docs 300

Guarda `nexus/models/mini.npz` y `nexus/models/mini.json`. No requiere `torch`,
así que funciona en Android/Termux.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import config  # noqa: E402
import mini  # noqa: E402
import rag  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Entrena el buscador neuronal de NEXUS")
    parser.add_argument("--steps", type=int, default=240, help="pasos de descenso de gradiente")
    parser.add_argument("--docs", type=int, default=300, help="máximo de pasajes del corpus")
    parser.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    args = parser.parse_args(argv)

    cfg = config.load(args.config)
    index = rag.get_index(cfg)
    docs = [item["text"] for item in getattr(index, "docs", []) if item.get("text")]
    docs = docs[:args.docs]
    if not docs:
        print(json.dumps({"error": "corpus vacío: indexa documentos antes de entrenar"},
                         ensure_ascii=False))
        return 2
    model = mini.MiniRetriever(docs)
    stats = model.train(steps=max(1, args.steps))
    saved = model.save()
    print(json.dumps({"docs": len(docs), "steps": stats["steps"], "loss": stats["loss"],
                      "archivos": [saved["npz"], saved["meta"]]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
