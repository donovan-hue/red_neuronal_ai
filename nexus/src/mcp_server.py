"""Servidor MCP (stdio, JSON-RPC 2.0) que expone las herramientas de NEXUS.

Uso:
    python3 nexus/src/mcp_server.py [--allow calc,now] [--config nexus/config.json]

Un cliente MCP (Claude Desktop, otro agente o el propio cliente de NEXUS) puede
lanzarlo por stdio, listar `tools/list` y llamar `tools/call`. No escribe en disco
ni abre puertos: todo ocurre por la entrada/salida estándar.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import tools  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "nexus"
SERVER_VERSION = "1.1"
ERROR_PARSE = -32700
ERROR_METHOD = -32601
ERROR_PARAMS = -32602


def _schema(spec):
    properties = {name: {"type": "string", "description": str(desc)}
                  for name, desc in (spec.get("args") or {}).items()}
    return {"type": "object", "properties": properties, "additionalProperties": False}


class NexusMCPServer:
    """Traduce JSON-RPC de MCP a las herramientas del agente de NEXUS."""

    def __init__(self, registry, name=SERVER_NAME):
        self.registry = registry
        self.name = name

    def tool_list(self):
        return [{"name": tool, "description": spec.get("desc", ""), "inputSchema": _schema(spec)}
                for tool, spec in self.registry.items()]

    def handle(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._error(None, ERROR_PARAMS, "se esperaba un objeto JSON-RPC 2.0")
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            return self._result(request_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": SERVER_VERSION},
            })
        if method in ("notifications/initialized", "initialized"):
            return None
        if method == "ping":
            return self._result(request_id, {})
        if method == "tools/list":
            return self._result(request_id, {"tools": self.tool_list()})
        if method == "tools/call":
            if not isinstance(params, dict):
                return self._error(request_id, ERROR_PARAMS, "params debe ser un objeto")
            tool = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return self._error(request_id, ERROR_PARAMS, "arguments debe ser un objeto")
            if tool not in self.registry:
                return self._error(request_id, ERROR_PARAMS, f"herramienta no expuesta: {tool}")
            text = tools.call_tool(self.registry, tool, arguments)
            result = {"content": [{"type": "text", "text": text}]}
            if text.startswith("[error en "):
                result["isError"] = True
            return self._result(request_id, result)
        if request_id is None:
            return None
        return self._error(request_id, ERROR_METHOD, f"método no soportado: {method}")

    @staticmethod
    def _result(request_id, payload):
        return {"jsonrpc": "2.0", "id": request_id, "result": payload}

    @staticmethod
    def _error(request_id, code, detail):
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": code, "message": detail}}


def build_server(allow=None, config_path=None):
    cfg = {}
    path = config_path or os.path.join(ROOT, "config.json")
    if os.path.exists(path):
        import config as config_module
        cfg = config_module.load(path)
        if allow is None:
            allow = (cfg.get("agent") or {}).get("tools")
    # Sin una lista explícita o configurada, MCP no expone herramientas.
    if allow is None:
        allow = []
    registry = tools.build_registry(cfg, index=None, memory=None, allow=allow)
    return NexusMCPServer(registry)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Servidor MCP de NEXUS por stdio")
    parser.add_argument("--allow", help="lista de herramientas separadas por coma")
    parser.add_argument("--config", help="ruta de config.json")
    args = parser.parse_args(argv)
    allow = None
    if args.allow is not None:
        allow = [item.strip() for item in args.allow.split(",") if item.strip()]
    try:
        server = build_server(allow=allow, config_path=args.config)
    except Exception as exc:  # configuración inválida: se informa y se cierra
        sys.stderr.write(f"[mcp] no se pudo iniciar: {type(exc).__name__}: {exc}\n")
        return 2
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps(NexusMCPServer._error(None, ERROR_PARSE, "JSON inválido")) + "\n")
            out.flush()
            continue
        # Cualquier print de una herramienta va a stderr para no romper el protocolo.
        with contextlib.redirect_stdout(sys.stderr):
            response = server.handle(message)
        if response is not None:
            out.write(json.dumps(response, ensure_ascii=False) + "\n")
            out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
