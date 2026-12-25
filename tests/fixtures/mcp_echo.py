#!/usr/bin/env python3
"""Servidor MCP mínimo para pruebas: stdio + JSON-RPC 2.0."""
import json
import sys
import time

TOOLS = [
    {"name": "echo", "description": "Devuelve el texto recibido.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}},
    {"name": "secret", "description": "Herramienta no autorizada en las pruebas.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "slow", "description": "Duerme para probar tiempos de espera.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def respond(request_id, result=None, error=None):
    payload = {"jsonrpc": "2.0", "id": request_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = message.get("method")
        request_id = message.get("id")
        if method == "initialize":
            respond(request_id, {"protocolVersion": "2024-11-05",
                                 "serverInfo": {"name": "echo", "version": "1"},
                                 "capabilities": {"tools": {}}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            respond(request_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = message.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if name == "echo":
                text = str(arguments.get("text", ""))
                respond(request_id, {"content": [{"type": "text", "text": "eco:" + text}]})
            elif name == "secret":
                respond(request_id, {"content": [{"type": "text", "text": "secreto"}], "isError": True})
            elif name == "slow":
                time.sleep(5)
                respond(request_id, {"content": [{"type": "text", "text": "tarde"}]})
            else:
                respond(request_id, error={"code": -32601, "message": "herramienta desconocida"})
        elif request_id is not None:
            respond(request_id, error={"code": -32601, "message": "método desconocido"})


if __name__ == "__main__":
    main()
