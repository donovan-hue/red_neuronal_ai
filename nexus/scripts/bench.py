#!/usr/bin/env python3
"""Microbanco del motor local: tokens/s y memoria residente.

Sin `torch` o sin checkpoint informa `unavailable` y sale con 0: sirve para CI y
para Termux, donde el modelo no está instalado.

Uso:
    python3 nexus/scripts/bench.py [--tokens 32] [--prompt "hola"] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "nexus" / "src"


def config_path() -> Path:
    """`config.json` del despliegue; `NEXUS_CONFIG` permite apuntar a otro."""
    override = os.environ.get("NEXUS_CONFIG", "")
    if override:
        return Path(override)
    candidate = ROOT / "nexus" / "config.json"
    return candidate


def rss_kb() -> int:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Banco del motor local de NEXUS")
    parser.add_argument("--tokens", type=int, default=32)
    parser.add_argument("--prompt", default="Resume en una frase que es NEXUS.")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--require-model", action="store_true",
                        help="devuelve error si el motor local no está disponible")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(SRC))
    result = {"status": "unavailable", "tokens": args.tokens, "tokens_per_second": None,
              "rss_kb": rss_kb()}
    try:
        import config
        import engine
    except Exception as exc:  # pragma: no cover - depende del entorno
        result["reason"] = f"import: {exc}"
    else:
        try:
            cfg = config.load(config_path())
            eng = engine.make_engine(cfg)
            if eng.kind != "local":
                result["reason"] = f"motor no local: {eng.kind}"
            else:
                start = time.perf_counter()
                messages = [{"role": "user", "content": args.prompt}]
                text = eng.complete(engine.render_prompt(messages), messages=messages,
                                    max_new=args.tokens)
                elapsed = max(time.perf_counter() - start, 1e-6)
                result.update(status="ok", seconds=round(elapsed, 3),
                              tokens_per_second=round(args.tokens / elapsed, 2),
                              chars=len(text or ""), rss_kb=rss_kb())
        except Exception as exc:
            result["reason"] = f"ejecución: {exc}"

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif result["status"] == "ok":
        print(f"[bench] {result['tokens_per_second']} tok/s ({result['seconds']}s, "
              f"RSS {result['rss_kb'] // 1024} MB)")
    else:
        print(f"[bench] no disponible: {result.get('reason', 'sin checkpoint')}")
    return 1 if args.require_model and result["status"] != "ok" else 0


if __name__ == "__main__":
    raise SystemExit(main())
