"""Cliente MCP (Model Context Protocol) sobre stdio para herramientas locales.

Características de seguridad:
- Entorno mínimo y explícito para el proceso hijo (no hereda claves de API).
- Límite de tamaño por mensaje, tiempo de espera por petición y cierre ordenado.
- Lista explícita de herramientas autorizadas (``allow_tools``); el resto no se expone.
- La salida del servidor MCP se etiqueta como dato no confiable antes de usarla.

Solo se implementa el transporte stdio con JSON-RPC 2.0 (el que usa un MCP
local como KRONOS). No se exponen recursos ni prompts: únicamente herramientas.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time

PROTOCOL_VERSION = "2024-11-05"
MAX_MESSAGE = 1_000_000


class MCPError(RuntimeError):
    pass


class MCPClient:
    def __init__(self, command, args=None, *, env=None, cwd=None, timeout=20,
                 allow_tools=None, max_message=MAX_MESSAGE):
        self.command = command
        self.args = list(args or [])
        self.extra_env = dict(env or {})
        self.cwd = cwd
        self.timeout = float(timeout)
        self.allow_tools = set(allow_tools) if allow_tools else None
        self.max_message = max_message
        self.proc = None
        self._queue: "queue.Queue" = queue.Queue()
        self._reader = None
        self._next_id = 0
        self._lock = threading.Lock()
        self.server_info = {}
        self.tools = []

    # ---------- ciclo de vida ----------
    def _environment(self):
        keep = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")
        env = {key: os.environ[key] for key in keep if key in os.environ}
        env.setdefault("PATH", os.defpath)
        env.update(self.extra_env)
        return env

    def start(self):
        if self.proc is not None:
            return self
        executable = shutil.which(self.command) or self.command
        try:
            self.proc = subprocess.Popen(
                [executable, *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=self._environment(), cwd=self.cwd,
                text=True, encoding="utf-8", bufsize=1, start_new_session=True)
        except OSError as exc:
            raise MCPError(f"no se pudo iniciar el servidor MCP {self.command!r}") from exc
        self._reader = threading.Thread(target=self._read_loop, name="mcp-reader", daemon=True)
        self._reader.start()
        self.initialize()
        self.tools = self.list_tools()
        return self

    def _read_loop(self):
        stream = self.proc.stdout if self.proc is not None else None
        if stream is None:
            return
        try:
            for line in stream:
                if len(line) > self.max_message:
                    self._queue.put(MCPError("mensaje MCP demasiado grande"))
                    continue
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    # Salida no JSON por stdout: se ignora, no se interpreta.
                    continue
                if isinstance(message, dict):
                    self._queue.put(message)
        except (OSError, ValueError):
            pass
        finally:
            self._queue.put(None)

    def _request(self, method, params=None):
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                raise MCPError("servidor MCP no está en ejecución")
            self._next_id += 1
            request_id = self._next_id
            payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
            if params is not None:
                payload["params"] = params
            try:
                self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise MCPError("no se pudo escribir al servidor MCP") from exc
            deadline = time.monotonic() + self.timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise MCPError(f"tiempo de espera agotado en {method}")
                try:
                    message = self._queue.get(timeout=remaining)
                except queue.Empty:
                    raise MCPError(f"tiempo de espera agotado en {method}") from None
                if message is None:
                    raise MCPError("el servidor MCP cerró la conexión")
                if isinstance(message, Exception):
                    raise message
                if message.get("id") != request_id:
                    continue
                if "error" in message:
                    error = message["error"] or {}
                    raise MCPError(f"error MCP: {str(error.get('message', 'desconocido'))[:200]}")
                return message.get("result")

    def initialize(self):
        result = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "nexus", "version": "1.1"},
        })
        self.server_info = result if isinstance(result, dict) else {}
        stdin = self.proc.stdin if self.proc is not None else None
        if stdin is None:
            return self.server_info
        try:
            stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            stdin.flush()
        except (OSError, ValueError):
            pass
        return self.server_info

    def list_tools(self):
        result = self._request("tools/list", {}) or {}
        tools = result.get("tools") if isinstance(result, dict) else None
        clean = []
        for tool in tools or []:
            if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
                continue
            if self.allow_tools is not None and tool["name"] not in self.allow_tools:
                continue
            clean.append({"name": tool["name"],
                          "description": str(tool.get("description", ""))[:300],
                          "inputSchema": tool.get("inputSchema") if isinstance(tool.get("inputSchema"), dict) else {}})
        return clean

    def call_tool(self, name, arguments=None):
        if self.allow_tools is not None and name not in self.allow_tools:
            raise MCPError(f"herramienta MCP no autorizada: {name}")
        result = self._request("tools/call", {"name": name, "arguments": arguments or {}}) or {}
        return _extract_text(result)

    def close(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass


def _extract_text(result):
    """Convierte la respuesta MCP en texto plano acotado."""
    if not isinstance(result, dict):
        return str(result)[:4000]
    parts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
            parts.append(item["text"])
    text = "\n".join(parts) if parts else json.dumps(result, ensure_ascii=False)[:2000]
    if result.get("isError"):
        text = "error: " + text
    return text[:4000]


def attach(registry, cfg, logger=None):
    """Registra las herramientas MCP autorizadas en el registro del agente.

    Devuelve la lista de clientes abiertos para poder cerrarlos al terminar.
    """
    section = (cfg or {}).get("mcp") or {}
    clients: list[MCPClient] = []
    if not section.get("enabled"):
        return clients
    servers = section.get("servers") or {}
    if not isinstance(servers, dict):
        raise ValueError("mcp.servers debe ser un objeto")
    for name, spec in servers.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("command"), str):
            raise ValueError(f"mcp.servers.{name}.command es obligatorio")
        client = MCPClient(spec["command"], spec.get("args"), env=spec.get("env"),
                           cwd=spec.get("cwd"), timeout=spec.get("timeout", 20),
                           allow_tools=spec.get("allow_tools"))
        client.start()
        clients.append(client)
        for tool in client.tools:
            key = f"mcp_{name}_{tool['name']}"[:64].replace("-", "_").replace(".", "_")
            schema = tool.get("inputSchema") or {}
            raw_properties = schema.get("properties")
            properties = raw_properties if isinstance(raw_properties, dict) else {}
            registry[key] = {
                "fn": (lambda c=client, t=tool, **kwargs: c.call_tool(t["name"], kwargs)),
                "args": {field: str(meta.get("description", field))[:120]
                         for field, meta in properties.items() if isinstance(meta, dict)},
                "desc": ("[MCP no confiable] " + tool["description"]).strip(),
            }
        if logger:
            logger.info("mcp_attached server=%s tools=%s", name, [tool["name"] for tool in client.tools])
    return clients
