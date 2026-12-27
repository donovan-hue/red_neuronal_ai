"""Carga y validacion de ``config.json`` con anulaciones por entorno.

El objetivo es fallar al arrancar con un mensaje concreto, en lugar de descubrir
valores invalidos a mitad de una conversacion o de un entrenamiento.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path


class ConfigError(ValueError):
    """Configuración inválida."""


def _number(value, name, minimum=None, maximum=None, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{name} debe ser numérico")
    if integer and int(value) != value:
        raise ConfigError(f"{name} debe ser entero")
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} debe ser >= {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} debe ser <= {maximum}")
    return int(value) if integer else float(value)


def _mapping(cfg, key):
    value = cfg.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"falta la sección '{key}' o no es un objeto")
    return value


def validate(cfg, *, env=None):
    if not isinstance(cfg, dict):
        raise ConfigError("la configuración debe ser un objeto JSON")
    env = os.environ if env is None else env
    providers = _mapping(cfg, "providers")
    if not providers:
        raise ConfigError("providers no puede estar vacío")
    for name, spec in providers.items():
        if not re.fullmatch(r"[a-z0-9_-]{1,32}", str(name)):
            raise ConfigError(f"proveedor con nombre inválido: {name}")
        if not isinstance(spec, dict):
            raise ConfigError(f"providers.{name} debe ser un objeto")
        for field in ("base_url", "model", "key_env", "kind"):
            if not isinstance(spec.get(field), str) or not spec[field]:
                raise ConfigError(f"providers.{name}.{field} es obligatorio")
        if spec["kind"] not in ("openai", "anthropic", "gemini"):
            raise ConfigError(f"providers.{name}.kind no soportado: {spec['kind']}")
        if spec.get("local"):
            # Un modelo en el propio dispositivo habla HTTP en loopback; nada sale de aquí.
            if not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?(/|$)", spec["base_url"]):
                raise ConfigError(f"providers.{name}.base_url local debe apuntar a 127.0.0.1")
        elif not spec["base_url"].startswith("https://"):
            raise ConfigError(f"providers.{name}.base_url debe usar https")
        cost = spec.get("cost_per_1k")
        if cost is not None:
            if not isinstance(cost, dict):
                raise ConfigError(f"providers.{name}.cost_per_1k debe ser un objeto")
            for key in ("in", "out"):
                if key in cost:
                    _number(cost[key], f"providers.{name}.cost_per_1k.{key}", 0)
    provider = cfg.get("provider", "auto")
    if provider not in ("auto", "local", *providers):
        raise ConfigError(f"provider desconocido: {provider}")

    model = _mapping(cfg, "model")
    vocab = _number(model.get("vocab_size"), "model.vocab_size", 256, 131072, integer=True)
    _number(model.get("block_size"), "model.block_size", 8, 16384, integer=True)
    d_model = _number(model.get("d_model"), "model.d_model", 8, 8192, integer=True)
    heads = _number(model.get("n_heads"), "model.n_heads", 1, 128, integer=True)
    kv = _number(model.get("n_kv", heads), "model.n_kv", 1, 128, integer=True)
    _number(model.get("n_layers"), "model.n_layers", 1, 128, integer=True)
    _number(model.get("ff_mult"), "model.ff_mult", 0.5, 16)
    _number(model.get("dropout", 0), "model.dropout", 0, 1)
    if d_model % heads:
        raise ConfigError("model.d_model debe ser divisible por model.n_heads")
    if heads % kv:
        raise ConfigError("model.n_heads debe ser divisible por model.n_kv")
    if not isinstance(model.get("params_dir"), str) or not model["params_dir"]:
        raise ConfigError("model.params_dir es obligatorio")
    _ = vocab

    train = _mapping(cfg, "train")
    _number(train.get("batch_size"), "train.batch_size", 1, 4096, integer=True)
    _number(train.get("steps"), "train.steps", 1, 10_000_000, integer=True)
    _number(train.get("lr"), "train.lr", 0, 10)
    _number(train.get("min_lr"), "train.min_lr", 0, 10)
    _number(train.get("warmup"), "train.warmup", 0, 10_000_000, integer=True)
    _number(train.get("grad_clip"), "train.grad_clip", 0.1, 1000)
    _number(train.get("eval_every"), "train.eval_every", 1, 10_000_000, integer=True)
    _number(train.get("eval_batches"), "train.eval_batches", 1, 10_000, integer=True)
    _number(train.get("log_every"), "train.log_every", 1, 10_000_000, integer=True)
    for field in ("log_file", "ckpt"):
        if not isinstance(train.get(field), str) or not train[field]:
            raise ConfigError(f"train.{field} es obligatorio")
    if train["min_lr"] > train["lr"]:
        raise ConfigError("train.min_lr no puede superar train.lr")

    data = _mapping(cfg, "data")
    for field in ("dir", "out"):
        if not isinstance(data.get(field), str) or not data[field]:
            raise ConfigError(f"data.{field} es obligatorio")
    _number(data.get("min_doc_chars", 0), "data.min_doc_chars", 0, 1_000_000, integer=True)
    _number(data.get("synth_share"), "data.synth_share", 0, 0.999)
    _number(data.get("synth_samples", 0), "data.synth_samples", 0, 10_000_000, integer=True)
    _number(data.get("val_books", 0), "data.val_books", 0, 10_000, integer=True)
    _number(data.get("val_ratio", 0.02), "data.val_ratio", 0.001, 0.5)

    agent = _mapping(cfg, "agent")
    _number(agent.get("max_steps"), "agent.max_steps", 1, 50, integer=True)
    _number(agent.get("temperature"), "agent.temperature", 0, 2)
    _number(agent.get("top_p"), "agent.top_p", 0.01, 1)
    _number(agent.get("max_tokens"), "agent.max_tokens", 16, 8192, integer=True)
    _number(agent.get("self_consistency", 1), "agent.self_consistency", 1, 10, integer=True)
    _number(agent.get("max_seconds", 120), "agent.max_seconds", 1, 3600)
    _number(agent.get("max_facts", 1000), "agent.max_facts", 1, 100_000, integer=True)
    if agent.get("memory_ttl_days") is not None:
        _number(agent["memory_ttl_days"], "agent.memory_ttl_days", 1, 3650)
    tools = agent.get("tools")
    if tools is not None:
        if not isinstance(tools, list) or not all(isinstance(item, str) for item in tools):
            raise ConfigError("agent.tools debe ser una lista de nombres")
        unknown = set(tools) - {"calc", "python", "search", "remember", "recall", "now"}
        if unknown:
            raise ConfigError(f"agent.tools contiene herramientas desconocidas: {sorted(unknown)}")
    if agent.get("compact_prompt", "auto") not in ("auto", True, False):
        raise ConfigError("agent.compact_prompt debe ser auto, true o false")

    rag = _mapping(cfg, "rag")
    _number(rag.get("chunk_chars"), "rag.chunk_chars", 100, 100_000, integer=True)
    _number(rag.get("overlap", 0), "rag.overlap", 0, 100_000, integer=True)
    if rag["overlap"] >= rag["chunk_chars"]:
        raise ConfigError("rag.overlap debe ser menor que rag.chunk_chars")
    _number(rag.get("top_k"), "rag.top_k", 1, 50, integer=True)
    if rag.get("mode", "hybrid") not in ("bm25", "hybrid"):
        raise ConfigError("rag.mode debe ser bm25 o hybrid")
    if not isinstance(rag.get("index"), str) or not rag["index"]:
        raise ConfigError("rag.index es obligatorio")

    evaluation = _mapping(cfg, "eval")
    _number(evaluation.get("items_per_task", 8), "eval.items_per_task", 1, 1000, integer=True)
    for field in ("suite", "report"):
        if not isinstance(evaluation.get(field), str) or not evaluation[field]:
            raise ConfigError(f"eval.{field} es obligatorio")

    server = _mapping(cfg, "server")
    host = env.get("NEXUS_HOST") or server.get("host")
    if not isinstance(host, str) or not host:
        raise ConfigError("server.host es obligatorio")
    port = env.get("PORT") or server.get("port")
    _number(int(port) if isinstance(port, str) and port.isdigit() else port, "server.port", 1, 65535, integer=True)

    mcp = cfg.get("mcp") or {}
    if mcp:
        if not isinstance(mcp, dict):
            raise ConfigError("mcp debe ser un objeto")
        if not isinstance(mcp.get("enabled", False), bool):
            raise ConfigError("mcp.enabled debe ser booleano")
        servers = mcp.get("servers") or {}
        if not isinstance(servers, dict):
            raise ConfigError("mcp.servers debe ser un objeto")
        for name, spec in servers.items():
            if not isinstance(spec, dict) or not isinstance(spec.get("command"), str) or not spec["command"]:
                raise ConfigError(f"mcp.servers.{name}.command es obligatorio")
            if not isinstance(spec.get("enabled", True), bool):
                raise ConfigError(f"mcp.servers.{name}.enabled debe ser booleano")
            timeout = spec.get("timeout", 20)
            if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                    or not math.isfinite(timeout) or timeout <= 0):
                raise ConfigError(f"mcp.servers.{name}.timeout debe ser positivo")
            args = spec.get("args", [])
            if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
                raise ConfigError(f"mcp.servers.{name}.args debe ser una lista de textos")
            allow = spec.get("allow_tools")
            if allow is not None and (not isinstance(allow, list)
                                      or not all(isinstance(item, str) for item in allow)):
                raise ConfigError(f"mcp.servers.{name}.allow_tools debe ser una lista de nombres")
            env = spec.get("env")
            if env is not None and (not isinstance(env, dict)
                                    or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
                raise ConfigError(f"mcp.servers.{name}.env debe ser un objeto de textos")

    routing = cfg.get("routing")
    if routing is not None:
        if not isinstance(routing, dict):
            raise ConfigError("routing debe ser un objeto")
        if routing.get("mode", "single") not in ("single", "auto"):
            raise ConfigError("routing.mode debe ser single o auto")
        for task, target in (routing.get("tasks") or {}).items():
            if target not in ("local", *providers):
                raise ConfigError(f"routing.tasks.{task} apunta a un motor desconocido: {target}")
        default = routing.get("default")
        if default is not None and default not in ("local", *providers):
            raise ConfigError("routing.default apunta a un motor desconocido")

    return cfg


def load(path):
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as stream:
            cfg = json.load(stream)
    except FileNotFoundError:
        raise ConfigError(f"no existe el archivo de configuración: {path}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"configuración con JSON inválido: {exc}") from None
    cfg = validate(cfg)
    # Anulaciones de despliegue: permiten montar el estado fuera del árbol de código.
    if os.environ.get("NEXUS_MEMORY_DB"):
        cfg["agent"]["memory_db"] = os.environ["NEXUS_MEMORY_DB"]
    if os.environ.get("NEXUS_RAG_INDEX"):
        cfg["rag"]["index"] = os.environ["NEXUS_RAG_INDEX"]
    if os.environ.get("NEXUS_HOST"):
        cfg["server"]["host"] = os.environ["NEXUS_HOST"]
    if os.environ.get("PORT", "").isdigit():
        cfg["server"]["port"] = int(os.environ["PORT"])
    return cfg
