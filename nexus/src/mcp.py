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

import copy
import json
import math
import os
import queue
import shutil
import signal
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
        # ``None`` permite discovery en un cliente MCP directo; una lista vacía
        # sí significa cero herramientas. ``attach`` siempre pasa una lista
        # explícita (incluida vacía) para que el agente falle cerrado.
        if allow_tools is not None and (isinstance(allow_tools, (str, bytes)) or
                                        not isinstance(allow_tools, (list, tuple, set, frozenset))):
            raise ValueError("allow_tools debe ser una lista de nombres")
        self.allow_tools = set(allow_tools) if allow_tools is not None else None
        self.max_message = max_message
        self.proc = None
        # El nombre es sólo metadato para el panel administrativo; nunca se
        # serializa el comando, los argumentos o el entorno del proceso.
        self.server_name = None
        self._queue: "queue.Queue" = queue.Queue()
        self._reader = None
        self._next_id = 0
        self._lock = threading.Lock()
        self.server_info = {}
        self.tools = []

    @property
    def running(self):
        """Indica si el proceso sigue vivo sin leer ni exponer su entorno."""
        return self.proc is not None and self.proc.poll() is None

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
        except OSError:
            # No incluir el comando en excepciones: puede contener un token.
            raise MCPError("no se pudo iniciar el servidor MCP") from None
        self._reader = threading.Thread(target=self._read_loop, name="mcp-reader", daemon=True)
        self._reader.start()
        try:
            self.initialize()
            self.tools = self.list_tools()
            return self
        except Exception:
            # Si handshake o descubrimiento fallan, no dejar el proceso hijo
            # huérfano ni clientes abiertos dentro del agente.
            self.close()
            raise

    def _read_loop(self):
        proc = self.proc
        stream = proc.stdout if proc is not None else None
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
        if proc is not None:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            try:
                proc.wait(timeout=3)
            except Exception:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=3)
                except Exception:
                    pass
            for stream in (proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except (OSError, ValueError):
                    pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=1)
        self._reader = None
        self.tools = []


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


def _register_client(registry, name, client):
    """Registra sólo las herramientas que el servidor ya autorizó."""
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


def _client_from_spec(name, spec):
    if not isinstance(spec, dict) or not isinstance(spec.get("command"), str) or not spec["command"]:
        raise ValueError(f"mcp.servers.{name}.command es obligatorio")
    args = spec.get("args", [])
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        raise ValueError(f"mcp.servers.{name}.args debe ser una lista de textos")
    extra_env = spec.get("env")
    if extra_env is not None and (not isinstance(extra_env, dict)
                                  or not all(isinstance(k, str) and isinstance(v, str)
                                             for k, v in extra_env.items())):
        raise ValueError(f"mcp.servers.{name}.env debe ser un objeto de textos")
    if spec.get("cwd") is not None and not isinstance(spec["cwd"], str):
        raise ValueError(f"mcp.servers.{name}.cwd debe ser texto")
    if not isinstance(spec.get("enabled", True), bool):
        raise ValueError(f"mcp.servers.{name}.enabled debe ser booleano")
    timeout = spec.get("timeout", 20)
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(f"mcp.servers.{name}.timeout debe ser positivo")
    allow_tools = spec.get("allow_tools")
    if allow_tools is None:
        # Una lista vacía significa explícitamente no exponer herramientas.
        allow_tools = []
    client = MCPClient(spec["command"], args, env=spec.get("env"), cwd=spec.get("cwd"),
                       timeout=timeout, allow_tools=allow_tools)
    client.server_name = str(name)
    return client


def _safe_connect_error(exc):
    """No devuelve comandos, rutas, argumentos ni variables al cliente HTTP."""
    return f"{type(exc).__name__}: conexión no disponible"


class MCPManager:
    """Gestiona los clientes MCP compartidos por el agente y sus clones.

    La configuración contiene comandos y, posiblemente, credenciales; este objeto
    los conserva únicamente en memoria. ``status`` deliberadamente sólo expone
    nombres, estado y herramientas permitidas. ``start`` se invoca al arrancar un
    agente con MCP habilitado o al pulsar «Conectar» en la administración; crear
    el gestor o consultar su estado no abre procesos.
    """

    def __init__(self, cfg, logger=None):
        self.logger = logger
        self._lock = threading.RLock()
        self.clients: dict[str, MCPClient] = {}
        self.errors: dict[str, str] = {}
        self.servers: dict = {}
        self.enabled = False
        self.configure(cfg)

    def configure(self, cfg):
        section = (cfg or {}).get("mcp") or {}
        if not isinstance(section, dict):
            raise ValueError("mcp debe ser un objeto")
        enabled = section.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("mcp.enabled debe ser booleano")
        servers = section.get("servers") or {}
        if not isinstance(servers, dict):
            raise ValueError("mcp.servers debe ser un objeto")
        # Validar antes de cambiar el estado activo evita dejar una configuración
        # parcial si el archivo se editó mientras el servidor está en ejecución.
        for name, spec in servers.items():
            _client_from_spec(name, spec)
        with self._lock:
            changed = servers != self.servers
            if changed and self.clients:
                self._close_clients()
            if changed:
                self.errors.clear()
            self.servers = copy.deepcopy(servers)
            self.enabled = enabled
            if not enabled and self.clients:
                self._close_clients()
            if not enabled:
                self.errors.clear()
            for name in list(self.errors):
                if name not in servers:
                    self.errors.pop(name, None)

    def _close_clients(self):
        clients = list(self.clients.values())
        self.clients.clear()
        for client in clients:
            try:
                client.close()
            except Exception as exc:
                if self.logger:
                    self.logger.error("mcp_client_close_failed error=%s", type(exc).__name__)

    def start(self):
        """Conecta todos los servidores habilitados; falla cerrado si uno falla."""
        with self._lock:
            if not self.enabled:
                return []
            self.errors.clear()
            for name, spec in self.servers.items():
                if spec.get("enabled", True) is False:
                    continue
                current = self.clients.get(name)
                if current is not None and current.running:
                    continue
                if current is not None:
                    try:
                        current.close()
                    except Exception:
                        pass
                    self.clients.pop(name, None)
                client = None
                try:
                    client = _client_from_spec(name, spec)
                    client.start()
                    self.clients[name] = client
                    if self.logger:
                        self.logger.info("mcp_connected server=%s tools=%s", name,
                                         [tool["name"] for tool in client.tools])
                except Exception as exc:
                    if client is not None:
                        try:
                            client.close()
                        except Exception:
                            pass
                    self._close_clients()
                    self.errors[str(name)] = _safe_connect_error(exc)
                    if self.logger:
                        self.logger.error("mcp_connect_failed server=%s error=%s",
                                          name, type(exc).__name__)
                    raise MCPError("no se pudo conectar el servidor MCP") from None
            return list(self.clients.values())

    def stop(self):
        with self._lock:
            self._close_clients()
            self.errors.clear()

    def attach(self, registry):
        """Añade las herramientas de los clientes compartidos a un registro."""
        with self._lock:
            if not self.enabled:
                return []
            self.start()
            before = set(registry)
            try:
                for name, client in self.clients.items():
                    if client.running:
                        _register_client(registry, name, client)
                return list(self.clients.values())
            except Exception:
                for key in set(registry) - before:
                    registry.pop(key, None)
                raise

    def status(self):
        """Devuelve una vista sanitizada, sin arrancar ningún proceso."""
        with self._lock:
            result = []
            for name, spec in self.servers.items():
                client = self.clients.get(name)
                connected = client is not None and client.running
                if spec.get("enabled", True) is False:
                    state = "disabled"
                elif connected:
                    state = "connected"
                elif name in self.errors:
                    state = "error"
                else:
                    state = "disconnected"
                tools = []
                if client is not None and client.running:
                    tools = [{"name": tool["name"],
                              "description": str(tool.get("description", ""))[:300]}
                             for tool in client.tools]
                result.append({"name": str(name), "state": state, "tools": tools,
                               "error": self.errors.get(str(name))})
            return {"enabled": self.enabled, "configured": bool(self.servers),
                    "connected": sum(item["state"] == "connected" for item in result),
                    "servers": result}

    def close(self):
        self.stop()


def attach(registry, cfg, logger=None):
    """Compatibilidad: cliente MCP propio de un agente independiente."""
    section = (cfg or {}).get("mcp") or {}
    clients: list[MCPClient] = []
    if not section.get("enabled"):
        return clients
    servers = section.get("servers") or {}
    if not isinstance(servers, dict):
        raise ValueError("mcp.servers debe ser un objeto")
    before = set(registry)
    try:
        for name, spec in servers.items():
            if isinstance(spec, dict) and spec.get("enabled", True) is False:
                continue
            client = _client_from_spec(name, spec)
            client.start()
            clients.append(client)
            _register_client(registry, name, client)
            if logger:
                logger.info("mcp_attached server=%s tools=%s", name,
                            [tool["name"] for tool in client.tools])
        return clients
    except Exception:
        for client in clients:
            try:
                client.close()
            except Exception:
                pass
        for key in set(registry) - before:
            registry.pop(key, None)
        raise
