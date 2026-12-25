#!/usr/bin/env python3
"""Cliente mínimo para usar a Sábado desde otro proyecto (API compatible OpenAI).

Ejemplos:
    python3 nexus/examples/cliente_sabado.py "escribe un guion de 30 segundos"
    python3 nexus/examples/cliente_sabado.py --url http://127.0.0.1:8080 --token XXX "..."
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def stream_chat(base_url, question, token="", model="sabado", timeout=300):
    """Itera los trozos de respuesta según llegan (SSE del endpoint /v1)."""
    body = json.dumps({"model": model, "stream": True,
                       "messages": [{"role": "user", "content": question}]}).encode()
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if token:
        headers["X-Nexus-Api-Token"] = token
    request = urllib.request.Request(f"{base_url.rstrip('/')}/v1/chat/completions",
                                     data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload in ("", "[DONE]"):
                if payload == "[DONE]":
                    return
                continue
            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue
            choices = event.get("choices") or []
            if choices:
                piece = (choices[0].get("delta") or {}).get("content")
                if piece:
                    yield piece
            elif event.get("error"):
                raise RuntimeError(event["error"].get("message") or "error del servidor")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prueba la API de Sábado")
    parser.add_argument("question", nargs="?", default="Hola, ¿quién eres?")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--token", default="")
    args = parser.parse_args(argv)
    try:
        for piece in stream_chat(args.url, args.question, args.token):
            sys.stdout.write(piece)
            sys.stdout.flush()
    except urllib.error.HTTPError as exc:
        print(f"\nFALLA: HTTP {exc.code}")
        return 1
    except Exception as exc:
        print(f"\nFALLA: {type(exc).__name__}: {exc}")
        return 1
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
