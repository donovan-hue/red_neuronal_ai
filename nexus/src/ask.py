"""Cliente CLI del servidor NEXUS (util para pruebas y para el usuario).

Usa la misma configuracion que el servidor (``nexus/config.json``), respeta
``PORT`` y envia ``X-Nexus-Api-Token`` cuando se configura un proveedor.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def default_url():
    port = os.environ.get("PORT")
    if not port:
        try:
            with (ROOT / "config.json").open(encoding="utf-8") as stream:
                port = json.load(stream)["server"]["port"]
        except (OSError, KeyError, ValueError):
            port = 8080
    return f"http://127.0.0.1:{int(port)}/api/chat"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pregunta a un servidor NEXUS en marcha.")
    parser.add_argument("question", nargs="+", help="pregunta a enviar")
    parser.add_argument("--k", type=int, default=3, help="muestras de autoconsistencia (1-10)")
    parser.add_argument("--url", default=os.environ.get("NEXUS_URL") or default_url())
    parser.add_argument("--token", default=os.environ.get("NEXUS_API_TOKEN", ""))
    args = parser.parse_args(argv)
    if not 1 <= args.k <= 10:
        parser.error("--k debe estar entre 1 y 10")

    payload = json.dumps({"message": " ".join(args.question), "k": args.k}).encode()
    headers = {"Content-Type": "application/json"}
    if args.token:
        headers["X-Nexus-Api-Token"] = args.token
    request = urllib.request.Request(args.url, data=payload, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:])
                except json.JSONDecodeError:
                    continue
                kind = event.get("type")
                if kind == "route":
                    print(f"  [ruta] el modelo prefiere '{event['prefers']}' "
                          f"(margen {event['margin']})")
                elif kind == "token":
                    sys.stdout.write(event.get("text", ""))
                    sys.stdout.flush()
                elif kind in ("action", "tool"):
                    print(f"\n  [herramienta] {event['tool']} "
                          f"{json.dumps(event.get('args', {}), ensure_ascii=False)[:90]}"
                          f"\n     -> {str(event.get('obs', ''))[:220]}")
                elif kind == "done":
                    print(f"\n  ANSWER: {event['answer']!r}\n"
                          f"  verify_ok={event.get('verify_ok')} votes={event.get('votes')}/"
                          f"{event.get('k')} nota={str(event.get('verify_note'))[:120]}")
                elif kind == "error":
                    print("  ERROR:", event.get("message"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        print(f"Error HTTP {exc.code}: {detail}", file=sys.stderr)
        if exc.code == 401:
            print("Configura NEXUS_API_TOKEN y pasalo con --token.", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"No se pudo conectar con {args.url}: {exc.reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
