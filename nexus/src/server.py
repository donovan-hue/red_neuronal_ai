"""API HTTP de NEXUS. Las operaciones administrativas requieren autenticación.

Incluye: SSE con streaming real, salud/readiness, métricas Prometheus, auditoría
con rotación, tareas cancelables y persistentes, subida de documentos para RAG,
gestión de memoria por identidad y administración de claves de usuario.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import auth
import config as config_module
import harness
import limits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from store import AuditLog, ConversationStore, Metrics, open_private_append  # noqa: E402

WEB = (ROOT / "web").resolve()
CFG_PATH = ROOT / "config.json"
MAX_BODY = 1_000_000
_STATE = {"cfg": None, "engine": None, "agent": None, "index": None, "err": None}
# El gestor MCP es compartido por el agente principal y por los clones de petición.
# ``override`` es temporal: no reescribe config.json ni activa MCP al consultar.
_MCP = {"manager": None, "override": None}
_MCP_LOCK = threading.RLock()
_BOOT_LOCK = threading.RLock()
_TASK_LOCK = threading.Lock()
_TASKS = {"eval": False, "train": False}
_TASK_RESULTS = {name: {"state": "idle"} for name in _TASKS}
_TASK_CANCEL = {name: False for name in _TASKS}
_PROC: dict[str, object] = {}
_RATE_LOCK = threading.Lock()
_RATE = {}
# Límites por proceso; para varios workers se necesita un limitador compartido.
_RATE_MAX_ADDRESSES = 10_000
_CHAT_SLOTS = threading.BoundedSemaphore(4)
_LOG = logging.getLogger("nexus.security")
METRICS = Metrics()
AUDIT = AuditLog(ROOT / "runs" / "audit.jsonl")
_CONVERSATIONS = {"store": None}
_LOG_CACHE = {"stamp": None, "records": []}
_TASK_LOADED = {"done": False}
# Son endpoints de sondeo/documentación declarados públicos en OpenAPI. No
# contienen conversaciones, claves ni configuración sensible.
_PUBLIC_API_PATHS = {"/api/health", "/api/ready", "/api/metrics", "/api/openapi.yaml"}


def _reply_error(handler, code, message, extra=None, error_code=None):
    """Envía un error usando el handler real o un doble de prueba con ``_send``."""
    method = getattr(handler, "_error", None)
    if callable(method):
        return method(code, message, extra=extra, error_code=error_code)
    payload = {"error": message}
    if error_code:
        payload["code"] = error_code
    return handler._send(code, payload, extra=extra)


def _estimate_tokens(text):
    """Aproximación de tokens (4 caracteres por token) para la respuesta OpenAI."""
    return max(1, len(text or "") // 4)


def _openai_request(req):
    """Valida /v1/chat/completions y lo traduce al formato interno de NEXUS."""
    messages = req.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > 32:
        raise ValueError("'messages' debe ser una lista de 1 a 32 mensajes")
    system, history, pending_user = [], [], None
    for item in messages:
        if not isinstance(item, dict):
            raise ValueError("cada mensaje debe ser un objeto")
        role, content = item.get("role"), item.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str):
            raise ValueError("cada mensaje requiere role system/user/assistant y content de texto")
        if len(content) > 8000:
            raise ValueError("cada mensaje admite hasta 8000 caracteres")
        text = content.strip()
        if role == "system":
            system.append(text)
        elif role == "user":
            if pending_user is not None:
                history.append({"role": "user", "content": pending_user})
            pending_user = text
        else:
            if pending_user is None:
                raise ValueError("el primer mensaje del historial debe ser del usuario")
            history.extend([{"role": "user", "content": pending_user},
                            {"role": "assistant", "content": text}])
            pending_user = None
    if pending_user is None:
        raise ValueError("falta un mensaje final del usuario")
    if system:
        pending_user = "Instrucciones del sistema: " + " ".join(system) + "\n\n" + pending_user
    model = req.get("model") or "sabado"
    if not isinstance(model, str) or not model.strip() or len(model) > 64:
        raise ValueError("'model' debe ser texto de hasta 64 caracteres")
    model = model.strip()
    # ``nexus`` sigue aceptado por compatibilidad, pero el nombre canónico es Sábado.
    if model == "nexus":
        model = "sabado"
    stream = req.get("stream", False)
    if not isinstance(stream, bool):
        raise ValueError("'stream' debe ser booleano")
    return pending_user[:8000], history[-12:], model, stream


def _safe_error(exc):
    import engine as engine_module
    """No expone mensajes de proveedores que podrían incluir URLs o credenciales."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status in (401, 403):
        return "el proveedor rechazó la credencial; revisa la API key configurada"
    if status == 429:
        return "el proveedor alcanzó su límite de peticiones; espera o cambia de clave"
    if status and 500 <= int(status) < 600:
        return "el proveedor está fallando; inténtalo más tarde"
    text = str(exc)
    if "fallo de red" in text or "Connect" in type(exc).__name__:
        return "no hay conexión con el proveedor; revisa internet o usa el modelo local"
    if isinstance(exc, engine_module.ProviderError):
        return "el proveedor no respondió; revisa la clave o usa el modelo local"
    return f"{type(exc).__name__}: error interno; revisa el log local"


def _engine_metadata(eng):
    if eng is None:
        return {}
    try:
        info = eng.info() if callable(getattr(eng, "info", None)) else {}
        return info if isinstance(info, dict) else {}
    except Exception:
        return {}


def _engine_info():
    """Devuelve metadatos seguros del motor activo, sin construir otro agente."""
    return _engine_metadata(_STATE.get("engine"))


def _local_engine_active():
    """Identifica un motor local, incluidos los routers completamente locales."""
    return bool(_engine_info().get("local"))


def _agent_has_mcp_tools(agent):
    """Indica si el agente tiene herramientas MCP que el modelo puede usar."""
    registry = getattr(agent, "registry", None)
    return isinstance(registry, dict) and any(
        isinstance(name, str) and name.startswith("mcp_") for name in registry)


def _should_use_agent(agent):
    """El chat local directo se conserva salvo que el admin conectó MCP."""
    return agent is not None and (not _local_engine_active() or _agent_has_mcp_tools(agent))


def _paid_engine(eng):
    """Detecta proveedores externos también dentro de un ``RouterEngine``."""
    if eng is None:
        return False
    children = getattr(eng, "engines", None)
    if isinstance(children, dict):
        return any(_paid_engine(child) for child in children.values())
    info = _engine_metadata(eng)
    if getattr(eng, "kind", "") == "router" or info.get("kind") == "router":
        nested = info.get("engines")
        if isinstance(nested, list):
            return any(bool(item.get("kind") == "api" and not item.get("local"))
                       for item in nested if isinstance(item, dict))
        return False
    # Algunos dobles de pruebas heredan ``kind`` pero devuelven metadatos
    # distintos; se conserva el kind del objeto como compatibilidad.
    return getattr(eng, "kind", "") == "api" and not bool(info.get("local"))


def _paid_provider_active():
    """Exige el token si cualquier motor externo puede usar el router público."""
    return bool(_STATE.get("public") and _paid_engine(_STATE.get("engine")))


def load_env_file(path=None):
    """Carga claves desde nexus/.env sin sobrescribir el entorno real."""
    target = path or os.path.join(ROOT, ".env")
    try:
        with open(target, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        return


def load_cfg():
    return config_module.load(CFG_PATH)


class MCPAdminError(RuntimeError):
    """Error de conexión que la API puede traducir a 503 sin detalles sensibles."""


def _runtime_cfg(cfg):
    """Aplica el interruptor temporal sin modificar el archivo de configuración."""
    result = copy.deepcopy(cfg)
    override = _MCP.get("override")
    if override is not None:
        section = result.get("mcp")
        if not isinstance(section, dict):
            section = {}
            result["mcp"] = section
        section["enabled"] = override
    return result


def _get_mcp_manager(cfg=None):
    """Obtiene el gestor compartido; construirlo no inicia procesos MCP."""
    import mcp as mcp_module
    with _MCP_LOCK:
        source = cfg if cfg is not None else (_STATE.get("cfg") or load_cfg())
        runtime = _runtime_cfg(source)
        manager = _MCP.get("manager")
        if manager is None:
            manager = mcp_module.MCPManager(runtime, logger=logging.getLogger("nexus.mcp"))
            _MCP["manager"] = manager
        else:
            manager.configure(runtime)
        return manager


def _mcp_status():
    manager = _get_mcp_manager()
    result = manager.status()
    agent = _STATE.get("agent")
    result["agent_loaded"] = agent is not None
    result["runtime_only"] = _MCP.get("override") is not None
    result["error"] = _STATE.get("mcp_error")
    if result["error"] is None and agent is not None:
        result["error"] = getattr(agent, "mcp_error", None)
    result["tools"] = [
        {"server": item["name"], **tool}
        for item in result["servers"] for tool in item["tools"]
    ]
    return result


def _store_mcp_config(cfg):
    """Mantiene la sección MCP del estado y del agente en la misma versión."""
    section = copy.deepcopy(cfg.get("mcp") or {})
    if _STATE.get("cfg") is not None:
        _STATE["cfg"]["mcp"] = copy.deepcopy(section)
    agent = _STATE.get("agent")
    if agent is not None and hasattr(agent, "cfg"):
        agent.cfg["mcp"] = copy.deepcopy(section)


def set_mcp_enabled(enabled, handler=None):
    """Conecta o desconecta los servidores ya definidos, sin aceptar comandos web."""
    if not isinstance(enabled, bool):
        raise ValueError("enabled debe ser booleano")
    with _MCP_LOCK:
        previous = _MCP.get("override")
        source = load_cfg()
        servers = (source.get("mcp") or {}).get("servers") or {}
        if enabled and not servers:
            raise ValueError("no hay servidores MCP configurados en nexus/config.json")
        _MCP["override"] = enabled
        runtime = _runtime_cfg(source)
        try:
            manager = _get_mcp_manager(runtime)
            if enabled:
                manager.start()
            else:
                manager.stop()
            agent = _STATE.get("agent")
            reconfigure = getattr(agent, "reconfigure_mcp", None)
            if callable(reconfigure):
                reconfigure(manager)
            _store_mcp_config(runtime)
            _STATE["mcp_error"] = None
        except Exception as exc:
            # Si la conexión o la actualización del agente falla, se restaura el
            # estado anterior y se cierran las herramientas nuevas. Fallo cerrado.
            _MCP["override"] = previous
            restored_cfg = _runtime_cfg(source)
            try:
                restored = _get_mcp_manager(restored_cfg)
                if restored.enabled:
                    restored.start()
                else:
                    restored.stop()
                agent = _STATE.get("agent")
                reconfigure = getattr(agent, "reconfigure_mcp", None)
                if callable(reconfigure):
                    reconfigure(restored)
                _store_mcp_config(restored_cfg)
            except Exception as restore_exc:
                _LOG.error("mcp_restore_failed error=%s", type(restore_exc).__name__)
            _STATE["mcp_error"] = "no se pudo aplicar el cambio MCP"
            if isinstance(exc, ValueError):
                raise
            raise MCPAdminError("no se pudo conectar o desconectar MCP") from None
        result = _mcp_status()
        AUDIT.write("admin_mcp", enabled=enabled,
                    identity=_identity(handler) if handler is not None else "admin")
        return result


def _config_for_response(cfg):
    """Devuelve configuración útil sin copiar secretos a una respuesta HTTP."""
    public = copy.deepcopy(cfg)
    mcp = public.get("mcp")
    if isinstance(mcp, dict) and isinstance(mcp.get("servers"), dict):
        for spec in mcp["servers"].values():
            if not isinstance(spec, dict):
                continue
            # ``env``, ``command`` y ``cwd`` pueden contener credenciales o
            # rutas sensibles; los argumentos también pueden llevar tokens.
            spec.pop("env", None)
            for field in ("command", "cwd"):
                if field in spec:
                    spec[field] = "***"
            if isinstance(spec.get("args"), list):
                spec["args"] = ["***" for _ in spec["args"]]
    providers = public.get("providers")
    if isinstance(providers, dict):
        for spec in providers.values():
            if not isinstance(spec, dict):
                continue
            for key in ("key", "token", "secret", "password", "api_key", "authorization"):
                if key in spec:
                    spec[key] = "***"
    return public


def _refresh_rag_index(cfg, *, rebuild=True):
    """Actualiza RAG y todas las referencias activas."""
    import rag
    index = rag.invalidate(cfg) if rebuild else rag.get_index(cfg)
    _STATE["index"] = index
    if _STATE.get("agent") is not None:
        _STATE["agent"].index = index
    return index


def _isolated_agent(handler, agent):
    """Copia del agente con memoria efímera: nada se comparte entre clientes."""
    import agent as AG
    cfg = copy.deepcopy(agent.cfg)
    cfg["agent"]["memory_db"] = ""
    cfg["agent"]["trajectory_exemplars"] = 0
    memory = AG.T.Memory(":memory:", identity=_identity(handler))
    try:
        manager = _MCP.get("manager")
        if manager is None:
            manager = _get_mcp_manager(getattr(agent, "cfg", None))
        clone = AG.Agent(cfg, agent.engine, index=agent.index, memory=memory,
                         identity=_identity(handler), mcp_manager=manager)
    except Exception:
        memory.close()
        raise
    return clone, memory


def _close_request_resources(agent, memory):
    """Cierra sólo los recursos creados para una petición aislada."""
    if agent is not None:
        try:
            close = getattr(agent, "close", None)
            if callable(close):
                close()
        except Exception:
            _LOG.exception("request_agent_close_failed")
    if memory is not None:
        try:
            memory.c.close()
        except Exception:
            _LOG.exception("request_memory_close_failed")


LOCAL_SYSTEM_PROMPT = (
    "Tu nombre es Sábado. Ayudas al usuario desde su propio teléfono, sin internet.\n"
    "Reglas:\n"
    "1. Contesta en el idioma del usuario (español si escribe en español).\n"
    "2. Haz exactamente lo que pide. Si pide un guion, escribe un guion con escenas, "
    "personajes y diálogos; si pide un cuento, escribe el cuento; si pide un correo, "
    "escribe el correo.\n"
    "3. No describas lo que vas a hacer: hazlo.\n"
    "4. No repitas frases ni párrafos. No inventes pasos ni nombres de herramientas.\n"
    "5. Si no sabes algo, dilo en una frase."
)


_TOOL_WORDS = {"recall", "remember", "calc", "search", "now", "plan", "plan:", "acción", "accion"}


def _clean_local_line(line, action_braces=0):
    """Limpia una línea sin perder el estado de una acción multilínea."""
    line = line.strip()
    lower = line.lower()
    if action_braces:
        action_braces += line.count("{") - line.count("}")
        if action_braces <= 0:
            action_braces = 0
        return "", action_braces
    if lower.startswith(("accion:", "acción:")):
        action_braces = max(0, line.count("{") - line.count("}"))
        return "", action_braces
    if lower in _TOOL_WORDS or lower.startswith(("plan:", "observacion:", "observación:")):
        return "", 0
    if lower.startswith("respuesta final:"):
        line = line.split(":", 1)[1].strip()
    return line, 0


class _LocalStreamCleaner:
    """Convierte trozos del modelo en texto visible, línea por línea.

    Se retiene la última línea hasta ver un salto de línea o el final. Así una
    marca como ``Accion:`` no puede escapar por streaming antes de saber si es
    una acción o parte de una respuesta común.
    """

    def __init__(self):
        self.buffer = ""
        self.action_braces = 0
        self.visible_lines = 0

    def _clean_line(self, raw_line, output):
        cleaned, self.action_braces = _clean_local_line(raw_line, self.action_braces)
        if not cleaned:
            return
        if self.visible_lines:
            output.append("\n")
        output.append(cleaned)
        self.visible_lines += 1

    def push(self, piece):
        self.buffer += piece
        output = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self._clean_line(line, output)
        return "".join(output)

    def finish(self):
        output = []
        self._clean_line(self.buffer, output)
        self.buffer = ""
        return "".join(output)


def clean_local_answer(text):
    """Quita marcas del agente que los modelos chicos a veces incluyen en la respuesta."""
    cleaner = _LocalStreamCleaner()
    return cleaner.push(text or "") + cleaner.finish()


def local_chat_messages(question, history=None, limit=6):
    """Mensajes mínimos para un modelo chico: sin plan, sin verificador, sin herramientas."""
    messages = [{"role": "system", "content": LOCAL_SYSTEM_PROMPT}]
    for item in (history or [])[-limit:]:
        if not isinstance(item, dict):
            continue
        role, text = item.get("role"), item.get("content")
        if role in ("user", "assistant") and isinstance(text, str) and text.strip():
            messages.append({"role": role, "content": text.strip()[:2000]})
    messages.append({"role": "user", "content": (question or "").strip()})
    return messages


def tune_for_small_local(cfg, info):
    """Ajusta el agente cuando el motor es un modelo chico en el teléfono.

    Un 0.5B no puede sostener 3 muestras y una reflexión extra: se hace lento y
    el verificador rechaza todo. Se pide una sola respuesta, más sobria.
    """
    info = info or {}
    if not info.get("local"):
        return cfg
    agent = cfg.setdefault("agent", {})
    agent["self_consistency"] = 1
    agent["temperature"] = min(float(agent.get("temperature", 0.6)), 0.3)
    agent["reflect"] = False
    agent["max_tokens"] = min(int(agent.get("max_tokens", 320)), 256)
    return cfg


def boot(force=False):
    with _BOOT_LOCK:
        if _STATE["agent"] and not force:
            return _STATE["agent"]
        import agent as AG
        import engine as E
        import rag
        cfg = _runtime_cfg(load_cfg())
        manager = _get_mcp_manager(cfg)
        rag_error = None
        try:
            index = rag.get_index(cfg)
        except Exception as exc:
            index = None
            rag_error = _safe_error(exc)
            _LOG.exception("rag_boot_failed")
        try:
            eng = E.make_engine(cfg)
            error = rag_error
        except ImportError:
            eng = None
            error = ("sin modelo de lenguaje: ejecuta nexus/scripts/set_local_model.sh "
                     "(modelo en el teléfono) o set_provider.sh (clave de API). "
                     "Mientras tanto el arnés resuelve cálculo, fecha y corpus")
        except Exception as exc:
            eng = None
            error = _safe_error(exc)
        if eng is not None and hasattr(eng, "info"):
            try:
                tune_for_small_local(cfg, eng.info())
            except Exception:
                pass
        # La instancia de arranque no almacena conversaciones en el disco.
        mem = AG.T.Memory(":memory:") if eng else None
        agent = AG.Agent(cfg, eng, index=index, memory=mem,
                         mcp_manager=manager) if eng else None
        if eng is None and manager.enabled:
            # MCP también puede inspeccionarse/conectarse sin un motor LLM. Si no
            # hay agente, el gestor sigue siendo el único dueño de los procesos.
            try:
                manager.start()
            except Exception:
                _STATE["mcp_error"] = "MCPError"
        _STATE.update(cfg=cfg, engine=eng, agent=agent, index=index, err=error)
        if agent is not None and getattr(agent, "mcp_error", None):
            _STATE["mcp_error"] = agent.mcp_error
        return _STATE["agent"]


def _train_records(cfg):
    log_path = ROOT / cfg["train"]["log_file"]
    try:
        stat = log_path.stat()
    except OSError:
        return []
    stamp = (stat.st_mtime_ns, stat.st_size)
    if _LOG_CACHE["stamp"] == stamp:
        return _LOG_CACHE["records"]
    records = []
    if log_path.is_file():
        with log_path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
    _LOG_CACHE.update(stamp=stamp, records=records)
    return records


def status():
    cfg = _STATE["cfg"] or load_cfg()
    eng = _STATE["engine"]
    records = _train_records(cfg)
    steps = max((int(row.get("step", 0)) for row in records), default=0)
    train = {"steps_done": steps, "last": records[-1] if records else None,
             "curve": records[::max(1, len(records) // 60)]}
    report_path = ROOT / cfg["eval"]["report"]
    report = None
    if report_path.is_file():
        try:
            with report_path.open(encoding="utf-8") as f:
                report = json.load(f)
        except (OSError, json.JSONDecodeError):
            report = None
    checkpoint = ROOT / cfg["train"]["ckpt"]
    mini_info = None
    if eng is None:
        try:
            import mini as mini_module
            model = mini_module.load_default()
            mini_info = model.info() if model else None
        except Exception:
            mini_info = None
    local_url = os.environ.get("NEXUS_LOCAL_URL",
                               (cfg.get("providers") or {}).get("local_llm", {}).get("base_url", ""))
    try:
        import engine as engine_module
        local_up = engine_module.local_server_reachable(local_url) if local_url else False
    except Exception:
        local_up = False
    return {"provider": cfg.get("provider"), "engine": eng.info() if eng else None,
            "local_model": {"url": local_url, "reachable": local_up},
            "error": _STATE["err"], "harness_available": eng is None, "mini": mini_info,
            "docs_indexed": len(_STATE["index"]) if _STATE["index"] else 0,
            "config": {"model": cfg["model"], "agent": cfg["agent"], "rag": cfg["rag"]},
            "train": train, "eval": report,
            "checkpoint": {"present": checkpoint.is_file(),
                           "size": checkpoint.stat().st_size if checkpoint.is_file() else 0,
                           "notes": (records[-1].get("notes") if records else None)},
            "admin_enabled": bool(os.environ.get("NEXUS_ADMIN_TOKEN")),
            "api_token_configured": bool(os.environ.get("NEXUS_API_TOKEN")),
            "budget": {"daily_token_limit": os.environ.get("NEXUS_API_DAILY_TOKEN_LIMIT", ""),
                       "daily_call_limit": os.environ.get("NEXUS_API_DAILY_CALL_LIMIT", "")},
            "tasks": _task_snapshot(),
            "metrics": METRICS.snapshot()}


def _authorized(handler):
    if os.environ.get("NEXUS_AUTH_FILE"):
        return getattr(handler, "principal", {}).get("role") == "admin"
    expected = os.environ.get("NEXUS_ADMIN_TOKEN", "")
    supplied = handler.headers.get("X-Nexus-Admin-Token", "")
    return bool(expected) and hmac.compare_digest(supplied, expected)


def _admin_configured():
    return bool(os.environ.get("NEXUS_ADMIN_TOKEN") or os.environ.get("NEXUS_AUTH_FILE"))


def _identity(handler):
    principal = getattr(handler, "principal", None) or {}
    if principal.get("name"):
        return principal["name"]
    return "anon:" + str(getattr(handler, "client_address", ("?", 0))[0])


def _rate_allowed(address, limit):
    db_path = os.environ.get("NEXUS_RATE_DB", "")
    if db_path:
        try:
            return limits.allow_request(db_path, address, limit)
        except limits.LimitStoreError:
            _LOG.error("limit_store_unavailable")
            # Fallar cerrado; nunca permitir tráfico si no puede evaluarse el límite.
            return False
    now = time.monotonic()
    with _RATE_LOCK:
        # Elimina direcciones inactivas para evitar crecimiento indefinido.
        for key in list(_RATE):
            if not _RATE[key] or now - _RATE[key][-1] >= 60:
                del _RATE[key]
        if address not in _RATE and len(_RATE) >= _RATE_MAX_ADDRESSES:
            return False
        calls = [stamp for stamp in _RATE.get(address, []) if now - stamp < 60]
        if len(calls) >= limit:
            _RATE[address] = calls
            return False
        calls.append(now)
        _RATE[address] = calls
        return True


def _rate_bucket(handler, bucket, limit):
    return _rate_allowed((str(getattr(handler, "client_address", ("?", 0))[0]), _identity(handler), bucket), limit)


def _json_body(handler):
    raw_length = handler.headers.get("Content-Length", "0")
    try:
        length = int(raw_length)
    except ValueError:
        raise ValueError("Content-Length inválido") from None
    if length < 0 or length > MAX_BODY:
        raise ValueError("solicitud demasiado grande")
    try:
        value = json.loads(handler.rfile.read(length) or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("JSON inválido") from None
    if not isinstance(value, dict):
        raise ValueError("se esperaba un objeto JSON")
    handler._body_read = True
    return value


def _conversation_store():
    path = os.environ.get("NEXUS_CONVERSATION_DB", "")
    if not path:
        return None
    if _CONVERSATIONS["store"] is None:
        _CONVERSATIONS["store"] = ConversationStore(path)
    return _CONVERSATIONS["store"]


def _task_state_path():
    return ROOT / "runs" / "tasks.json"


def _load_task_state():
    path = _task_state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    for name in _TASKS:
        item = data.get(name)
        if isinstance(item, dict):
            if item.get("state") == "running":
                item.update(state="interrupted", finished_at=time.time())
            _TASK_RESULTS[name] = item


def _save_task_state():
    path = _task_state_path()
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".tasks-", dir=path.parent)
        os.close(fd)
        temporary = Path(name)
        temporary.write_text(json.dumps(_TASK_RESULTS, ensure_ascii=False), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        temporary = None
    except OSError:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
        return


def _task_snapshot():
    if not _TASK_LOADED["done"]:
        _load_task_state()
        _TASK_LOADED["done"] = True
    with _TASK_LOCK:
        return copy.deepcopy(_TASK_RESULTS)


def _security_headers(handler):
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
        "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                    "img-src 'self' data:; connect-src 'self'; "
                                    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    }
    if os.environ.get("NEXUS_HTTPS") == "1":
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


class Handler(BaseHTTPRequestHandler):
    server_version = "NEXUS/1.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        """En modo desarrollo, cada petición y su código quedan en la terminal."""
        if os.environ.get("NEXUS_LOG_CONSOLE") == "1":
            try:
                logging.getLogger("nexus.http").info(
                    "%s %s %s", getattr(self, "command", "-"), getattr(self, "path", "-"),
                    fmt % args)
            except Exception:
                pass
        return

    # ---------- utilidades de respuesta ----------
    def _send(self, code, body, content_type="application/json", extra=None, cache=None,
              compressible=False):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": cache or "no-store",
                   "X-Request-Id": getattr(self, "_request_id", "-")}
        headers.update(_security_headers(self))
        if compressible and len(data) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            data = gzip.compress(data, compresslevel=6)
            headers["Content-Encoding"] = "gzip"
        headers.update(extra or {})
        self.send_response(code)
        self.send_header("Content-Type", content_type + ("; charset=utf-8" if isinstance(content_type, str) and "charset" not in content_type else ""))
        self.send_header("Content-Length", str(len(data)))
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        METRICS.inc("nexus_http_requests_total", path=self.path.split("?")[0], code=str(code))

    def _error(self, code, message, extra=None, error_code=None):
        if self.command in ("POST", "PUT", "PATCH") and not getattr(self, "_body_read", False):
            # No se consumió el cuerpo: cerrar la conexión evita desincronizar keep-alive.
            self.close_connection = True
        payload = {"error": message}
        if error_code:
            payload["code"] = error_code
        self._send(code, payload, extra=extra)

    def _safe_file(self, base, relative):
        target = (base / relative).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return None
        return target

    def _authenticate_api(self, path):
        # Liveness/readiness, métricas y la especificación son sondeos públicos
        # según OpenAPI; así Docker puede comprobar salud sin leer una clave.
        if path in _PUBLIC_API_PATHS:
            return True
        auth_file = os.environ.get("NEXUS_AUTH_FILE", "")
        if not (path.startswith("/api/") or path.startswith("/v1/")) or not auth_file:
            return True
        try:
            self.principal = auth.authenticate(auth_file, self.headers.get("Authorization", ""))
        except auth.AuthConfigError:
            self._error(503, "configuración de autenticación no disponible")
            return False
        if self.principal is None:
            if not _rate_bucket(self, "auth", 30):
                AUDIT.write("auth_rate_limited", ip=self.client_address[0])
                self._error(429, "límite temporal de autenticación excedido", extra={"Retry-After": "60"})
                return False
            AUDIT.write("auth_denied", ip=self.client_address[0], path=path)
            self._error(401, "credencial de usuario inválida", extra={"WWW-Authenticate": "Bearer"},
                        error_code="NEXUS_USER_AUTH_REQUIRED")
            return False
        return True

    def _admin_guard(self, action):
        if not _rate_bucket(self, "admin", 10):
            self._error(429, "límite temporal de solicitudes excedido", extra={"Retry-After": "60"})
            return False
        if not _authorized(self):
            _LOG.warning("admin_denied action=%s", action)
            AUDIT.write("admin_denied", action=action, ip=self.client_address[0])
            self._error(403, "operación administrativa deshabilitada o token inválido")
            return False
        return True

    # ---------- GET ----------
    def do_GET(self):
        self._begin()
        path = self.path.split("?", 1)[0]
        if not self._authenticate_api(path):
            return
        try:
            self._route_get(path)
        except Exception as exc:
            _LOG.exception("error GET %s", path)
            self._error(500, _safe_error(exc))

    def _route_get(self, path):
        if path == "/api/status":
            try:
                result = status()
                if os.environ.get("NEXUS_AUTH_FILE"):
                    result["auth_role"] = self.principal["role"]
                    result["admin_enabled"] = self.principal["role"] == "admin"
                self._send(200, result)
            except Exception as exc:
                self._error(500, _safe_error(exc))
            return
        if path == "/api/health":
            eng = _STATE["engine"]
            self._send(200, {"status": "ok", "engine": bool(eng),
                             "docs": len(_STATE["index"]) if _STATE["index"] else 0,
                             "version": self.server_version})
            return
        if path == "/api/ready":
            eng = _STATE["engine"]
            ready = bool(eng) and _STATE["index"] is not None
            self._send(200 if ready else 503, {"ready": ready,
                                               "engine": bool(eng),
                                               "index": _STATE["index"] is not None,
                                               "error": _STATE["err"]})
            return
        if path == "/api/metrics":
            self._send(200, METRICS.render().encode("utf-8"), "text/plain; version=0.0.4")
            return
        if path == "/api/tasks":
            if not self._admin_guard("tasks"):
                return
            self._send(200, _task_snapshot())
            return
        if path == "/api/mcp":
            if not self._admin_guard("mcp_status"):
                return
            try:
                self._send(200, _mcp_status())
            except Exception:
                _LOG.exception("mcp_status_failed")
                self._error(503, "estado MCP no disponible")
            return
        if path == "/api/config":
            # Con archivo de usuarios, autenticar no basta: también se exige el
            # rol admin. Sin ese archivo, se conserva el token administrativo.
            if not os.environ.get("NEXUS_AUTH_FILE") and not os.environ.get("NEXUS_ADMIN_TOKEN"):
                self._error(403, "configuración administrativa no habilitada")
                return
            if not self._admin_guard("config"):
                return
            self._send(200, _config_for_response(_runtime_cfg(load_cfg())))
            return
        if path == "/api/users":
            if not self._admin_guard("users"):
                return
            self._users_list()
            return
        if path == "/api/docs":
            if not self._admin_guard("docs_list"):
                return
            self._docs_list()
            return
        if path == "/api/memory":
            self._memory_list()
            return
        if path.startswith("/api/conversations"):
            self._conversations_get(path)
            return
        if path == "/v1/models":
            self._send(200, {"object": "list",
                             "data": [{"id": "sabado", "object": "model", "created": 0,
                                       "owned_by": "sabado", "aliases": ["nexus"]}]})
            return
        if path == "/api/openapi.yaml":
            spec = ROOT / "docs" / "openapi.yaml"
            if not spec.is_file():
                self._error(404, "especificación no disponible")
                return
            self._send(200, spec.read_bytes(), "text/yaml")
            return
        if path in ("/", "/index.html"):
            target = WEB / "index.html"
        elif path.startswith("/api/download/") or path.startswith("/api/run/"):
            if not self._admin_guard("download"):
                return
            prefix = "/api/download/" if path.startswith("/api/download/") else "/api/run/"
            name = path[len(prefix):]
            if not name or Path(name).name != name:
                self._error(400, "ruta inválida")
                return
            target = self._safe_file(ROOT / "runs", name)
            if target is None:
                self._error(400, "ruta inválida")
                return
            if not target.is_file():
                self._error(404, "no existe")
                return
            content_type = "application/octet-stream" if prefix.endswith("download/") else "text/plain"
            extra = {"Content-Disposition": f'attachment; filename="{name}"'} if prefix.endswith("download/") else None
            _LOG.warning("admin_download name=%s", repr(name))
            AUDIT.write("admin_download", name=name, ip=self.client_address[0])
            self._send(200, target.read_bytes(), content_type, extra)
            return
        else:
            relative = path.lstrip("/")
            target = self._safe_file(WEB, relative)
            if target is None:
                self._error(404, "404")
                return
        if target.is_file():
            data = target.read_bytes()
            suffix = target.suffix.lower()
            content_type = {".css": "text/css", ".js": "application/javascript",
                            ".html": "text/html", ".svg": "image/svg+xml",
                            ".json": "application/json", ".ico": "image/x-icon",
                            ".webmanifest": "application/manifest+json",
                            ".png": "image/png", ".woff2": "font/woff2"}.get(suffix, "application/octet-stream")
            etag = '"' + hashlib.sha256(data).hexdigest()[:20] + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send(200, data, content_type,
                       extra={"ETag": etag, "Vary": "Accept-Encoding"},
                       cache=("no-cache" if suffix in (".html", ".css", ".js", ".svg", ".webmanifest")
                              else "public, max-age=86400"),
                       compressible=True)
        else:
            self._error(404, "404")

    # ---------- POST ----------
    def do_POST(self):
        self._begin()
        path = self.path.split("?", 1)[0]
        if not self._authenticate_api(path):
            return
        if path in ("/api/train", "/api/eval", "/api/tasks/cancel", "/api/docs",
                    "/api/docs/delete", "/api/rag/reindex", "/api/users", "/api/mcp"):
            if not self._admin_guard(path):
                return
        elif path in ("/api/chat", "/v1/chat/completions"):
            if not _rate_bucket(self, "chat", 10):
                self._error(429, "límite temporal de solicitudes excedido", extra={"Retry-After": "60"})
                return
        try:
            req = _json_body(self)
        except ValueError as exc:
            self._error(400, str(exc))
            return
        try:
            self._route_post(path, req)
        except ConnectionError:
            return
        except Exception as exc:
            _LOG.exception("error POST %s", path)
            self._error(500, _safe_error(exc))

    def _route_post(self, path, req):
        if path == "/api/mcp":
            if any(key in req for key in ("command", "args", "env", "cwd")):
                self._error(400, "los servidores MCP se configuran en config.json")
                return
            if set(req) - {"action", "enabled"}:
                self._error(400, "parámetros MCP no permitidos")
                return
            action = req.get("action")
            if "enabled" in req:
                enabled = req["enabled"]
                if not isinstance(enabled, bool):
                    self._error(400, "enabled debe ser booleano")
                    return
                if action is not None:
                    expected = {"connect": True, "enable": True,
                                "disconnect": False, "disable": False}.get(action)
                    if expected is None or expected != enabled:
                        self._error(400, "action y enabled no coinciden")
                        return
            elif action in ("connect", "enable"):
                enabled = True
            elif action in ("disconnect", "disable"):
                enabled = False
            else:
                self._error(400, "usa enabled o action=connect/disconnect")
                return
            try:
                result = set_mcp_enabled(enabled, self)
            except ValueError as exc:
                self._error(400, str(exc))
                return
            except MCPAdminError:
                self._error(503, "no se pudo conectar o desconectar MCP")
                return
            self._send(200, result)
        elif path == "/api/chat":
            self.chat(req)
        elif path == "/v1/chat/completions":
            self.openai_chat(req)
        elif path in ("/api/train", "/api/eval"):
            if path == "/api/train":
                additional = req.get("additional_steps", 300)
                if isinstance(additional, bool) or not isinstance(additional, int) or not 1 <= additional <= 100_000:
                    self._error(400, "additional_steps debe estar entre 1 y 100000")
                    return
                started = _start_task("train", additional)
            else:
                started = _start_task("eval", None)
            _LOG.warning("admin_task action=%s started=%s", path, started)
            AUDIT.write("admin_task", action=path, started=started, identity=_identity(self))
            self._send(202 if started else 409, {"started": started})
        elif path == "/api/tasks/cancel":
            name = req.get("task")
            if name not in _TASKS:
                self._error(400, "tarea desconocida")
                return
            cancelled = _cancel_task(name)
            AUDIT.write("admin_task_cancel", task=name, cancelled=cancelled, identity=_identity(self))
            self._send(200 if cancelled else 409, {"cancelled": cancelled})
        elif path == "/api/docs":
            self._doc_upload(req)
        elif path == "/api/docs/delete":
            self._doc_delete(req)
        elif path == "/api/rag/reindex":
            self._reindex()
        elif path == "/api/users":
            self._users_post(req)
        elif path == "/api/memory/forget":
            self._memory_forget(req)
        else:
            self._error(404, "404")

    # ---------- DELETE ----------
    def do_DELETE(self):
        self._begin()
        path = self.path.split("?", 1)[0]
        if not self._authenticate_api(path):
            return
        if path.startswith("/api/conversations/"):
            store = _conversation_store()
            if store is None:
                self._error(503, "historial persistente deshabilitado")
                return
            conversation_id = path.rsplit("/", 1)[-1]
            deleted = store.delete(_identity(self), conversation_id)
            self._send(200 if deleted else 404, {"deleted": deleted})
            return
        self._error(404, "404")

    def do_HEAD(self):
        self.do_GET()

    def _begin(self):
        self._request_id = uuid.uuid4().hex[:12]
        self.principal = getattr(self, "principal", None)
        self._client_gone = False
        self._body_read = False

    # ---------- chat ----------
    def chat(self, req):
        q = req.get("message")
        history = req.get("history", [])
        if not isinstance(q, str) or not q.strip() or len(q) > 8000:
            _reply_error(self, 400, "message debe ser texto de 1 a 8000 caracteres")
            return
        if not isinstance(history, list) or len(history) > 12:
            _reply_error(self, 400, "history debe ser una lista de hasta 12 mensajes")
            return
        requested_k = req.get("k")
        if requested_k is not None and (isinstance(requested_k, bool) or not isinstance(requested_k, int)
                                        or not 1 <= requested_k <= 10):
            _reply_error(self, 400, "k debe ser un entero entre 1 y 10")
            return
        clean_history = []
        for item in history:
            if not isinstance(item, dict) or item.get("role") not in ("user", "assistant") or not isinstance(item.get("content"), str):
                _reply_error(self, 400, "mensaje de historial inválido")
                return
            clean_history.append({"role": item["role"], "content": item["content"][:4000]})
        try:
            agent = boot()
        except Exception as exc:
            _reply_error(self, 503, "no se pudo iniciar Sábado", error_code="NEXUS_BOOT_FAILED")
            _LOG.exception("boot failed: %s", _safe_error(exc))
            return
        if _paid_provider_active():
            expected = os.environ.get("NEXUS_API_TOKEN", "")
            if not expected:
                _reply_error(self, 503, "para exponer un proveedor de pago configura NEXUS_API_TOKEN")
                return
            supplied = self.headers.get("X-Nexus-Api-Token", "")
            if not hmac.compare_digest(supplied, expected):
                _reply_error(self, 401, "token de API inválido")
                return
        if not _CHAT_SLOTS.acquire(blocking=False):
            _reply_error(self, 503, "servidor ocupado; intenta de nuevo", extra={"Retry-After": "5"})
            return
        request_memory = None
        request_agent = None
        METRICS.inc("nexus_chats_total")
        METRICS.gauge("active_chats", METRICS.gauges.get("active_chats", 0) + 1)
        try:
            if _should_use_agent(agent):
                # No existe identidad de usuario autenticada: no compartir memoria
                # ni trayectorias entre peticiones evita filtrar datos entre clientes.
                agent, request_memory = _isolated_agent(self, agent)
                request_agent = agent
            self._stream_chat(agent, q, clean_history, requested_k)
        finally:
            try:
                _close_request_resources(request_agent, request_memory)
            finally:
                _CHAT_SLOTS.release()
                METRICS.gauge("active_chats", max(0, METRICS.gauges.get("active_chats", 1) - 1))

    # ---------- API compatible con OpenAI ----------
    def _openai_error(self, code, message, kind="invalid_request_error"):
        self._send(code, {"error": {"message": message, "type": kind, "code": kind}})

    def openai_chat(self, req):
        try:
            q, history, model, stream = _openai_request(req)
        except ValueError as exc:
            return self._openai_error(400, str(exc))
        try:
            agent = boot()
        except Exception as exc:
            _LOG.exception("boot failed: %s", _safe_error(exc))
            return self._openai_error(503, "no se pudo iniciar Sábado", "service_unavailable")
        if _paid_provider_active():
            expected = os.environ.get("NEXUS_API_TOKEN", "")
            if not expected:
                return self._openai_error(503, "proveedor de pago sin NEXUS_API_TOKEN",
                                          "service_unavailable")
            if not hmac.compare_digest(self.headers.get("X-Nexus-Api-Token", ""), expected):
                return self._openai_error(401, "token de API inválido", "authentication_error")
        # Ambas API comparten el mismo slot antes de cualquier rama, incluida
        # la respuesta determinista del arnés. Así /v1 no bypasea la capacidad.
        if not _CHAT_SLOTS.acquire(blocking=False):
            return self._openai_error(503, "servidor ocupado; intenta de nuevo",
                                      "service_unavailable")
        memory = None
        cloned_agent = None
        METRICS.inc("nexus_openai_chats_total")
        try:
            if agent is None and not _local_engine_active():
                local = harness.answer(q, _STATE.get("index"))
                if local is None:
                    return self._openai_error(
                        503, "sin motor de lenguaje: ejecuta set_local_model (modelo en el "
                             "teléfono) o set_provider (clave), y vuelve a intentar",
                        "service_unavailable")
                if stream:
                    return self._openai_stream(None, q, [], model, harness_result=local)
                prompt_tokens = _estimate_tokens(q)
                completion_tokens = _estimate_tokens(local["answer"])
                return self._send(200, {
                    "id": "chatcmpl-" + uuid.uuid4().hex[:24],
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [{"index": 0,
                                 "message": {"role": "assistant", "content": local["answer"]},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": prompt_tokens,
                              "completion_tokens": completion_tokens,
                              "total_tokens": prompt_tokens + completion_tokens},
                    "nexus": {"engine": "harness", "via": local["via"]},
                })
            if _should_use_agent(agent):
                # Con MCP conectado, el motor local también usa el agente y sus
                # herramientas; sin MCP conserva la generación directa.
                agent, memory = _isolated_agent(self, agent)
                cloned_agent = agent
                if stream:
                    self._openai_stream(agent, q, history, model)
                else:
                    self._openai_complete(agent, q, history, model)
            else:
                # El arnés sin motor ya retornó arriba; aquí queda el chat local.
                if stream:
                    self._openai_stream(None, q, history, model)
                else:
                    self._openai_complete(None, q, history, model)
        except ConnectionError:
            return
        except Exception as exc:
            _LOG.exception("error en la API compatible OpenAI")
            METRICS.inc("nexus_chat_errors_total", error=type(exc).__name__)
            try:
                self._openai_error(500, _safe_error(exc), "server_error")
            except OSError:
                return
        finally:
            try:
                _close_request_resources(cloned_agent, memory)
            finally:
                _CHAT_SLOTS.release()

    def _openai_complete(self, agent, q, history, model):
        if _local_engine_active() and not _agent_has_mcp_tools(agent):
            answer = self._local_answer(q, history, use_stream=False)
        else:
            result = agent.solve(q, history=history)
            answer = result.get("answer") or ""
        prompt_tokens = _estimate_tokens(q + "".join(item["content"] for item in history))
        completion_tokens = _estimate_tokens(answer)
        payload = {
            "id": "chatcmpl-" + uuid.uuid4().hex[:24],
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens},
        }
        usage = getattr(_STATE["engine"], "last_usage", None)
        if isinstance(usage, dict):
            payload["usage"]["provider_tokens"] = {"in": usage.get("in", 0),
                                                   "out": usage.get("out", 0)}
        self._send(200, payload)

    def _openai_stream(self, agent, q, history, model, harness_result=None):
        chunk_id = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.close_connection = True
        for key, value in _security_headers(self).items():
            self.send_header(key, value)
        self.end_headers()

        def emit(delta, finish=None):
            payload = {"id": chunk_id, "object": "chat.completion.chunk", "created": created,
                       "model": model,
                       "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            try:
                self.wfile.write(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
            except OSError as exc:
                raise ConnectionResetError("cliente desconectado") from exc

        answer = ""
        try:
            emit({"role": "assistant", "content": ""})
            if harness_result is not None:
                answer = harness_result["answer"]
                for piece in harness.stream_pieces(answer):
                    emit({"content": piece})
            elif _local_engine_active() and not _agent_has_mcp_tools(agent):
                answer = self._local_answer(
                    q, history, on_token=lambda text: emit({"content": text}))
            else:
                result = agent.solve(q, history=history,
                                     on_token=lambda text: emit({"content": text}))
                answer = result.get("answer") or ""
            emit({}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            _LOG.exception("Error durante el streaming compatible OpenAI")
            METRICS.inc("nexus_chat_errors_total", error=type(exc).__name__)
            try:
                error = {"error": {"message": _safe_error(exc), "type": "server_error"}}
                self.wfile.write(("data: " + json.dumps(error, ensure_ascii=False) + "\n\n").encode())
                self.wfile.flush()
            except OSError:
                return
            return
        usage = getattr(_STATE["engine"], "last_usage", None)
        if isinstance(usage, dict):
            METRICS.inc("nexus_model_tokens_total", usage.get("in", 0), direction="in")
            METRICS.inc("nexus_model_tokens_total", usage.get("out", 0), direction="out")
        store = _conversation_store()
        if store is not None:
            try:
                conversation_id = uuid.uuid4().hex[:16]
                store.add(_identity(self), conversation_id, "user", q)
                store.add(_identity(self), conversation_id, "assistant", answer)
            except (ValueError, OSError):
                _LOG.warning("conversation_store_failed")

    def _local_answer(self, q, history, on_token=None, use_stream=True):
        """Genera una respuesta local limpia y opcionalmente emite solo texto visible."""
        eng = _STATE["engine"]
        messages = local_chat_messages(q, history)
        cleaner = _LocalStreamCleaner()
        visible = []

        def consume(piece):
            cleaned = cleaner.push(piece)
            if not cleaned:
                return
            visible.append(cleaned)
            if on_token is not None:
                on_token(cleaned)

        stream = getattr(eng, "stream", None) if use_stream else None
        if callable(stream):
            for piece in stream("", messages=messages, max_new=400, temperature=0.3):
                consume(piece)
        else:
            text = eng.complete("", messages=messages, max_new=400, temperature=0.3)
            if text:
                consume(text)
        cleaned = cleaner.finish()
        if cleaned:
            visible.append(cleaned)
            if on_token is not None:
                on_token(cleaned)
        return "".join(visible)

    def _local_direct(self, q, history, emit):
        """Charla directa con el modelo del teléfono: sin agente, plan ni votos."""
        emit({"type": "start", "engine": _engine_info()})
        try:
            answer = self._local_answer(
                q, history, on_token=lambda text: emit({"type": "token", "text": text}))
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            _LOG.exception("Error en la charla directa con el modelo local")
            METRICS.inc("nexus_chat_errors_total", error=type(exc).__name__)
            emit({"type": "error", "message": _safe_error(exc)})
            return
        usage = getattr(_STATE["engine"], "last_usage", None)
        if isinstance(usage, dict):
            METRICS.inc("nexus_model_tokens_total", usage.get("in", 0), direction="in")
            METRICS.inc("nexus_model_tokens_total", usage.get("out", 0), direction="out")
        conversation_id = None
        store = _conversation_store()
        if store is not None:
            conversation_id = getattr(self, "_conversation_id", None) or uuid.uuid4().hex[:16]
            try:
                store.add(_identity(self), conversation_id, "user", q)
                store.add(_identity(self), conversation_id, "assistant", answer)
            except (ValueError, OSError):
                _LOG.warning("conversation_store_failed")
        emit({"type": "done", "answer": answer, "trace": [], "sources": [], "guarded": False,
              "verify_ok": None,
              "verify_note": "modelo local directo del teléfono · una muestra, sin verificador",
              "votes": None, "k": 1, "candidates": [], "conversation_id": conversation_id,
              "usage": usage, "cost_usd": 0})

    def _stream_chat(self, agent, q, clean_history, requested_k):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Request-Id", getattr(self, "_request_id", "-"))
        self.send_header("Connection", "close")
        self.close_connection = True
        for key, value in _security_headers(self).items():
            self.send_header(key, value)
        self.end_headers()

        def emit(event):
            if self._client_gone:
                raise ConnectionResetError("cliente desconectado")
            data = f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
            try:
                self.wfile.write(data)
                self.wfile.flush()
            except OSError as exc:
                self._client_gone = True
                raise ConnectionResetError("cliente desconectado") from exc

        def on_token(text):
            emit({"type": "token", "text": text})

        try:
            if _local_engine_active() and not _agent_has_mcp_tools(agent):
                self._local_direct(q.strip(), clean_history, emit)
                return
            if agent is None:
                local = harness.answer(q, _STATE.get("index"))
                if local is None:
                    emit({"type": "error",
                          "message": "sin modelo de lenguaje: ejecuta 'set_local_model' para "
                                     "tener un modelo dentro del teléfono, o 'set_provider' con "
                                     "una clave. Mientras tanto el arnés resuelve cálculo, "
                                     "fecha y corpus."})
                    return
                emit({"type": "start", "engine": {"kind": "harness", "via": local["via"]}})
                for piece in harness.stream_pieces(local["answer"]):
                    emit({"type": "token", "text": piece})
                emit({"type": "done", "answer": local["answer"], "trace": [], "sources": [],
                      "guarded": False, "verify_ok": True,
                      "verify_note": "arnés determinista · " + local["via"],
                      "votes": None, "k": 0, "candidates": [], "conversation_id": None,
                      "usage": None, "cost_usd": 0})
                return
            info = _engine_info()
            emit({"type": "start", "engine": info})
            result = agent.solve(q.strip(), history=clean_history,
                                 k=requested_k, on_token=on_token,
                                 emit=lambda event: emit({
                                     "type": "tool" if event["type"] == "action" else event["type"],
                                     **{key: val for key, val in event.items() if key != "type"}}))
            answer = result["answer"]
            usage = getattr(_STATE["engine"], "last_usage", None)
            if isinstance(usage, dict):
                METRICS.inc("nexus_model_tokens_total", usage.get("in", 0), direction="in")
                METRICS.inc("nexus_model_tokens_total", usage.get("out", 0), direction="out")
            cost = getattr(_STATE["engine"], "last_cost", 0) or 0
            if cost:
                METRICS.inc("nexus_provider_cost_usd_total", cost)
            store = _conversation_store()
            conversation_id = getattr(self, "_conversation_id", None)
            if store is not None:
                conversation_id = conversation_id or uuid.uuid4().hex[:16]
                try:
                    store.add(_identity(self), conversation_id, "user", q.strip())
                    store.add(_identity(self), conversation_id, "assistant", answer)
                except (ValueError, OSError):
                    _LOG.warning("conversation_store_failed")
            emit({"type": "done", "answer": answer, "trace": result["trace"],
                  "sources": result.get("sources", []), "guarded": result.get("guarded", False),
                  "verify_ok": result["verify_ok"], "verify_note": result["verify_note"],
                  "votes": result.get("votes"), "k": result.get("k"),
                  "candidates": result.get("candidates", []),
                  "conversation_id": conversation_id,
                  "usage": usage, "cost_usd": round(float(cost), 6) if cost else 0})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            _LOG.exception("Error durante la conversación NEXUS")
            METRICS.inc("nexus_chat_errors_total", error=type(exc).__name__)
            try:
                emit({"type": "error", "message": _safe_error(exc)})
            except OSError:
                pass

    # ---------- documentos ----------
    def _docs_list(self):
        import ingest
        try:
            files = ingest.listing()
        except Exception as exc:
            self._error(500, _safe_error(exc))
            return
        self._send(200, {"uploads_dir": str(ingest.UPLOADS), "documents": files,
                         "docs_indexed": len(_STATE["index"]) if _STATE["index"] else 0})

    def _doc_upload(self, req):
        import ingest
        name = req.get("name")
        try:
            info = ingest.save(name, text=req.get("text"), content_base64=req.get("content_base64"))
        except ingest.IngestError as exc:
            self._error(400, str(exc))
            return
        cfg = _STATE["cfg"] or load_cfg()
        index = _refresh_rag_index(cfg, rebuild=False)
        METRICS.inc("nexus_docs_uploaded_total")
        AUDIT.write("doc_upload", name=info["name"], identity=_identity(self))
        self._send(201, {"document": info, "docs_indexed": len(index)})

    def _doc_delete(self, req):
        import ingest
        try:
            info = ingest.delete(req.get("name"))
        except ingest.IngestError as exc:
            self._error(400, str(exc))
            return
        cfg = _STATE["cfg"] or load_cfg()
        index = _refresh_rag_index(cfg)
        AUDIT.write("doc_delete", name=info["deleted"], identity=_identity(self))
        self._send(200, {"deleted": info["deleted"], "docs_indexed": len(index)})

    def _reindex(self):
        cfg = _STATE["cfg"] or load_cfg()
        index = _refresh_rag_index(cfg)
        AUDIT.write("rag_reindex", identity=_identity(self))
        self._send(200, {"docs_indexed": len(index)})

    # ---------- memoria ----------
    def _memory_target(self):
        cfg = _STATE["cfg"] or load_cfg()
        path = cfg["agent"].get("memory_db") or ""
        return path

    def _memory_list(self):
        path = self._memory_target()
        if not path:
            self._error(409, "memoria persistente deshabilitada")
            return
        import tools as T
        memory = T.Memory(str(ROOT / path), identity=_identity(self),
                          max_facts=int((_STATE["cfg"] or load_cfg())["agent"].get("max_facts", 1000)))
        try:
            self._send(200, {"identity": _identity(self), "facts": memory.facts()})
        finally:
            memory.close()

    def _memory_forget(self, req):
        path = self._memory_target()
        if not path:
            self._error(409, "memoria persistente deshabilitada")
            return
        import tools as T
        memory = T.Memory(str(ROOT / path), identity=_identity(self))
        try:
            removed = memory.forget(req.get("key"))
        finally:
            memory.close()
        AUDIT.write("memory_forget", removed=removed, identity=_identity(self))
        self._send(200, {"deleted": removed})

    # ---------- conversaciones ----------
    def _conversations_get(self, path):
        store = _conversation_store()
        if store is None:
            self._error(503, "historial persistente deshabilitado")
            return
        parts = path.strip("/").split("/")
        identity = _identity(self)
        if len(parts) == 2:
            self._send(200, {"conversations": store.conversations(identity)})
            return
        conversation_id = parts[2]
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        if "format=md" in query:
            body = store.export_markdown(identity, conversation_id).encode("utf-8")
            self._send(200, body, "text/markdown",
                       extra={"Content-Disposition": f'attachment; filename="{conversation_id}.md"'})
            return
        self._send(200, {"id": conversation_id, "messages": store.messages(identity, conversation_id)})

    # ---------- usuarios ----------
    def _users_list(self):
        path = os.environ.get("NEXUS_AUTH_FILE", "")
        if not path:
            self._error(409, "autenticación por archivo no configurada")
            return
        try:
            users = auth.load_users(path)
        except auth.AuthConfigError as exc:
            self._error(503, str(exc))
            return
        self._send(200, {"users": [{"name": user["name"], "role": user["role"],
                                    "expires_at": user.get("expires_at")} for user in users]})

    def _users_post(self, req):
        path = os.environ.get("NEXUS_AUTH_FILE", "")
        if not path:
            self._error(409, "autenticación por archivo no configurada")
            return
        action = req.get("action")
        name = req.get("name")
        try:
            if action == "add":
                role = req.get("role", "user")
                ttl = req.get("ttl_days", 90)
                token = auth.add_user(path, name, role, ttl)
            elif action == "rotate":
                token = auth.rotate_user(path, name, req.get("ttl_days", 90))
            elif action == "revoke":
                auth.revoke_user(path, name)
                token = None
            else:
                self._error(400, "action debe ser add, rotate o revoke")
                return
        except (ValueError, auth.AuthConfigError) as exc:
            self._error(400, str(exc))
            return
        AUDIT.write("user_" + str(action), name=name, identity=_identity(self))
        self._send(200, {"action": action, "name": name, "token": token})


def _terminate(proc):
    """Termina el grupo de proceso y confirma su salida antes de devolver."""
    if proc is None:
        return False
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            return False
    try:
        proc.wait(timeout=5)
        return True
    except Exception:
        pass
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            return False
    try:
        proc.wait(timeout=5)
        return True
    except Exception:
        return False


def _start_task(name, argument):
    with _TASK_LOCK:
        if any(_TASKS.values()):
            return False
        if name not in _TASKS:
            raise ValueError("tarea desconocida")
        _TASKS[name] = True
        _TASK_CANCEL[name] = False
        _TASK_RESULTS[name] = {"state": "running", "started_at": time.time(), "argument": argument}
    _save_task_state()
    try:
        threading.Thread(target=_run_task, args=(name, argument), daemon=True).start()
    except Exception:
        with _TASK_LOCK:
            _TASKS[name] = False
            _TASK_RESULTS[name].update(state="failed", finished_at=time.time())
        _save_task_state()
        raise
    return True


def _cancel_task(name):
    with _TASK_LOCK:
        if not _TASKS.get(name):
            return False
        _TASK_CANCEL[name] = True
        proc = _PROC.get(name)
    if proc is not None and not _terminate(proc):
        with _TASK_LOCK:
            _TASK_CANCEL[name] = False
        return False
    return True


def _run_task(name, argument):
    state = "failed"
    returncode = None
    proc = None
    try:
        (ROOT / "runs").mkdir(parents=True, exist_ok=True)
        command = [sys.executable, "-u", str(ROOT / "src" / ("eval.py" if name == "eval" else "train.py"))]
        if name == "train":
            command.extend(["--additional-steps", str(argument)])
        log_path = ROOT / "runs" / f"{name}.log"
        with open_private_append(log_path) as log:
            # Publicar el proceso y crearlo bajo el mismo lock evita la carrera
            # en la que cancelación ve una tarea running pero aún no un PID.
            with _TASK_LOCK:
                if _TASK_CANCEL.get(name):
                    state = "cancelled"
                else:
                    proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT,
                                            start_new_session=True)
                    _PROC[name] = proc
            if proc is not None:
                try:
                    returncode = proc.wait(timeout=1800 if name == "eval" else 86_400)
                except subprocess.TimeoutExpired:
                    _terminate(proc)
                    state = "timed_out"
                    returncode = getattr(proc, "returncode", None)
        if state != "timed_out":
            if _TASK_CANCEL.get(name):
                if proc is not None and getattr(proc, "returncode", None) is None:
                    _terminate(proc)
                    returncode = getattr(proc, "returncode", None)
                state = "cancelled" if proc is None or getattr(proc, "returncode", None) is not None else "failed"
            else:
                state = "succeeded" if returncode == 0 else "failed"
    except Exception:
        logging.exception("Error al ejecutar la tarea %s", name)
        if proc is not None and getattr(proc, "returncode", None) is None:
            _terminate(proc)
            returncode = getattr(proc, "returncode", None)
    finally:
        with _TASK_LOCK:
            _PROC.pop(name, None)
            _TASKS[name] = False
            _TASK_RESULTS[name].update(state=state, finished_at=time.time(), returncode=returncode)
        _save_task_state()


LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def is_loopback(host):
    return str(host).strip().lower() in LOOPBACK_HOSTS


def guard_bind(host):
    """Impide exponer el servidor fuera de la máquina sin permiso explícito."""
    if is_loopback(host):
        return host
    if os.environ.get("NEXUS_ALLOW_PUBLIC") != "1":
        raise RuntimeError(
            "NEXUS_HOST no es loopback: expone el servidor a la red. Si es intencional, "
            "define NEXUS_ALLOW_PUBLIC=1 y pon TLS más autenticación por delante.")
    return host


def server_address(cfg):
    port = int(os.environ.get("PORT", cfg["server"]["port"]))
    if os.environ.get("NEXUS_PRIVATE_MODE") == "1":
        path = os.environ.get("NEXUS_AUTH_FILE", "")
        if not path or not auth.load_users(path):
            raise RuntimeError("modo privado requiere NEXUS_AUTH_FILE con al menos un usuario")
        return "127.0.0.1", port
    host = os.environ.get("NEXUS_HOST") or cfg["server"].get("host", "127.0.0.1")
    return guard_bind(host), port


def setup_logging():
    (ROOT / "runs").mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(handler, logging.handlers.RotatingFileHandler) for handler in root.handlers):
        return
    handler = logging.handlers.RotatingFileHandler(
        ROOT / "runs" / "nexus.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        '{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)r}'))
    handlers = [handler]
    if os.environ.get("NEXUS_LOG_CONSOLE") == "1":
        # Modo desarrollo: todo lo que pasa se ve en la terminal del backend.
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                                               "%H:%M:%S"))
        handlers.append(console)
    logging.basicConfig(level=logging.INFO, handlers=handlers)


def main():
    load_env_file()
    setup_logging()
    (ROOT / "runs").mkdir(parents=True, exist_ok=True)
    cfg = load_cfg()
    host, port = server_address(cfg)
    _STATE["public"] = not is_loopback(host)
    threading.Thread(target=boot, daemon=True).start()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True

    def shutdown(signum, _frame):
        _LOG.info("shutdown signal=%s", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, shutdown)
        except (ValueError, OSError):
            pass
    scope = "solo local" if is_loopback(host) else "ACCESIBLE DESDE LA RED: usa TLS y autenticación"
    print(f"NEXUS escuchando en http://{host}:{port} ({scope})", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        agent = _STATE.get("agent")
        if agent is not None:
            try:
                agent.close()
            except Exception:
                _LOG.exception("no se pudieron cerrar los clientes MCP")
        manager = _MCP.get("manager")
        if manager is not None:
            try:
                manager.close()
            except Exception:
                _LOG.exception("no se pudieron cerrar los clientes MCP compartidos")
        for name in list(_PROC):
            proc = _PROC.get(name)
            if proc is not None:
                _terminate(proc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
