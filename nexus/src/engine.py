"""Motor de inferencia. Contrato unico para local y API frontier.

Medidas de robustez incluidas aqui:
- El contenido de los mensajes se neutraliza antes de entrar en la plantilla de
  chat: un usuario no puede inyectar ``<|system|>``/``<|end|>`` en el prompt.
- Las llamadas a proveedores reintentan 429/5xx con retroceso exponencial y
  limitan el tamano de la respuesta.
- El motor local y el de API exponen streaming incremental real.
- ``make_engine`` puede construir un router que elige motor por tarea segun
  ``routing`` de la configuracion (coste/capacidad).
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

LOG = logging.getLogger("nexus.engine")
MAX_PROVIDER_BYTES = 2_000_000


def neutralize(text):
    """Escapa marcadores estructurales para que el contenido no cree roles."""
    return str(text).replace("<|", "\u2039|").replace("|>", "|\u203a")


def render_prompt(messages, add_generation=True):
    """Plantilla de chat. Los tokens <|...|> son ids reales del vocabulario BPE."""
    s = []
    for m in messages:
        r = m.get("role", "user")
        tag = {"system": "system", "user": "user", "assistant": "assistant"}.get(r, "user")
        s.append(f"<|{tag}|>\n{neutralize(m.get('content', ''))}<|end|>\n")
    if add_generation:
        s.append("<|assistant|>\n")
    return "".join(s)


def stop_at(text):
    for t in ("<|end|>", "<|user|>", "<|system|>", "<|assistant|>", "Observacion:"):
        i = text.find(t)
        if i >= 0:
            text = text[:i]
    return text


class LocalEngine:
    kind = "local"
    def __init__(self, cfg, device="cpu"):
        import torch
        from tokenizer_ext import Tok

        from model import load_model
        self.torch = torch
        self.cfg = cfg
        tk_path = os.path.join(ROOT, cfg["model"]["params_dir"], "tokenizer.json")
        self.tok = Tok(tk_path)
        ck = os.path.join(ROOT, cfg["train"]["ckpt"])
        if not os.path.exists(ck):
            raise RuntimeError(f"falta checkpoint {ck}; ejecuta: python3 src/train.py o ./get_model.sh")
        self.model, meta = load_model(ck, self.tok.vocab, device)
        self.step = meta.get("step")
        self.val = meta.get("losses", {}).get("val")
        self.block = self.model.cfg["block"]
        self.lock = threading.Lock()
        self.last_usage = {"in": 0, "out": 0}

    def _ids(self, text):
        return self.tok.encode(text)

    def _prepare(self, prompt):
        ids = self._ids(prompt)
        limit = self.block * 3
        if len(ids) > limit:
            LOG.warning("prompt_truncated", extra={"tokens": len(ids), "limit": limit})
            ids = ids[-limit:]
        return ids

    def complete(self, prompt, max_new=320, temperature=0.6, top_k=200, top_p=0.92,
                 stop=None, messages=None, stream_cb=None):
        torch = self.torch
        if messages is not None:
            prompt = render_prompt(messages)
        ids = self._prepare(prompt)
        self.last_usage = {"in": len(ids), "out": 0}
        tensor = torch.tensor([ids], dtype=torch.long)
        with self.lock, torch.no_grad():
            out = self.model.generate(tensor, max_new, temperature=temperature, top_k=top_k,
                                      top_p=top_p, eos=self.tok.eos_id, stream=stream_cb)
        gen = out[0][tensor.shape[1]:].tolist()
        self.last_usage["out"] = len(gen)
        txt = stop_at(self.tok.decode(gen))
        if stop:
            for s in stop:
                i = txt.find(s)
                if i >= 0:
                    txt = txt[:i]
        return txt.strip()

    def choice(self, prompt, options):
        """Compara log-probabilidad de la secuencia completa de cada continuación."""
        import torch
        context = self._ids(prompt)[-self.block + 1:]
        if not context:
            return []
        out = []
        with self.lock, torch.no_grad():
            for option in options:
                continuation = self._ids(option)
                if not continuation:
                    out.append((option, float("-inf")))
                    continue
                combined = (context + continuation)[:self.block]
                if len(combined) <= len(context):
                    out.append((option, float("-inf")))
                    continue
                x = torch.tensor([combined], dtype=torch.long)
                logits, _ = self.model(x)
                log_probs = torch.log_softmax(logits[0].float(), dim=-1)
                score = 0.0
                for i, token_id in enumerate(continuation[:len(combined) - len(context)]):
                    score += float(log_probs[len(context) - 1 + i, token_id])
                out.append((option, score))
        return sorted(out, key=lambda item: -item[1])

    def stream(self, prompt, **kw):
        """Genera token a token en un hilo y entrega texto conforme se produce."""
        q: "queue.Queue" = queue.Queue()
        done = object()
        kw.pop("stream_cb", None)

        def run():
            try:
                self.complete(prompt, stream_cb=q.put, **kw)
            except Exception as exc:  # se propaga al consumidor
                q.put(exc)
            finally:
                q.put(done)

        threading.Thread(target=run, daemon=True).start()
        pending = []
        emitted = 0
        while True:
            item = q.get()
            if item is done:
                break
            if isinstance(item, Exception):
                raise item
            pending.append(item)
            if len(pending) >= 4:
                text = self.tok.decode(pending)
                pending = []
                visible = stop_at(text)
                if visible:
                    yield visible
                if len(visible) < len(text):
                    return
                emitted += 1
        if pending:
            text = stop_at(self.tok.decode(pending))
            if text:
                yield text

    def info(self):
        return {"kind": "local", "local": True, "step": self.step, "val_loss": self.val,
                "params_M": round(self.model.n_params / 1e6, 2)}


class ProviderError(RuntimeError):
    pass


def chatml(messages):
    """Plantilla ChatML explícita (Qwen y otros instruct). Evita depender del servidor."""
    parts = []
    for message in messages:
        role = {"system": "system", "assistant": "assistant"}.get(message.get("role"), "user")
        parts.append(f"<|im_start|>{role}\n{neutralize(message.get('content', ''))}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


class LocalHTTPEngine:
    """Modelo en el propio dispositivo vía llama.cpp, hablando su API nativa.

    Se arma la plantilla ChatML aquí a propósito: si se deja al servidor, algunos
    builds ignoran la plantilla del modelo y devuelven la continuación del prompt.
    """
    kind = "api"

    def __init__(self, cfg, base_url=None):
        import httpx
        self.httpx = httpx
        self.cfg = cfg
        raw = base_url or os.environ.get("NEXUS_LOCAL_URL") or \
            cfg["providers"]["local_llm"]["base_url"]
        root = str(raw).rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        self.root = root
        self.model = os.environ.get("NEXUS_LOCAL_MODEL", "local")
        self.timeout = float(os.environ.get("NEXUS_PROVIDER_TIMEOUT", "300"))
        self.last_usage = {"in": 0, "out": 0}
        self.last_cost = 0.0

    # ---------- utilidades ----------
    @staticmethod
    def _payload(prompt, max_new, temperature, stream):
        return {"prompt": prompt, "n_predict": int(max_new),
                "temperature": float(temperature), "top_p": 0.9, "top_k": 40,
                "repeat_penalty": 1.2, "repeat_last_n": 256,
                "stream": bool(stream),
                "stop": ["<|im_end|>", "<|im_start|>", "<|endoftext|>"]}

    @staticmethod
    def looped(text, window=48, repeats=3):
        """Detecta al modelo repitiendo el mismo bloque (típico de modelos chicos)."""
        if len(text) < window * repeats:
            return False
        tail = text[-window:]
        return text.count(tail) >= repeats

    def _check(self, response):
        code = int(getattr(response, "status_code", 200) or 200)
        if code >= 400:
            raise ProviderError(f"el modelo local devolvió HTTP {code}")

    def available(self):
        return local_server_reachable(self.root + "/v1")

    # ---------- contrato del motor ----------
    def complete(self, prompt, max_new=600, temperature=0.4, top_k=None, top_p=None,
                 stop=None, messages=None, stream_cb=None):
        msgs = messages or [{"role": "user", "content": prompt}]
        body = self._payload(chatml(msgs), max_new, temperature, stream=False)
        try:
            response = self.httpx.post(self.root + "/completion", json=body, timeout=self.timeout)
        except self.httpx.HTTPError as exc:
            raise ProviderError("fallo de red con el modelo local") from exc
        self._check(response)
        data = response.json()
        text = (data.get("content") or "").strip()
        tokens = data.get("usage") or {}
        timings = data.get("timings") or {}
        self.last_usage = {
            "in": int(tokens.get("prompt_tokens") or timings.get("prompt_n") or 0),
            "out": int(tokens.get("completion_tokens") or timings.get("predicted_n") or 0)}
        if self.looped(text):
            half = len(text) // 2
            text = text[:half].strip()
        return text

    def stream(self, prompt, **kw):
        msgs = kw.pop("messages", None) or [{"role": "user", "content": prompt}]
        max_new = int(kw.pop("max_new", 400))
        temperature = float(kw.pop("temperature", 0.3))
        kw.pop("stream_cb", None)
        body = self._payload(chatml(msgs), max_new, temperature, stream=True)
        produced = ""
        try:
            with self.httpx.stream("POST", self.root + "/completion", json=body,
                                   timeout=self.timeout) as response:
                self._check(response)
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload in ("", "[DONE]"):
                        continue
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    timings = event.get("timings") or {}
                    if timings:
                        self.last_usage = {
                            "in": int(timings.get("prompt_n") or self.last_usage["in"]),
                            "out": int(timings.get("predicted_n") or self.last_usage["out"])}
                    piece = event.get("content") or ""
                    if piece:
                        produced += piece
                        yield piece
                        if self.looped(produced):
                            break
                    if event.get("stop"):
                        break
        except ProviderError:
            raise
        except self.httpx.HTTPError as exc:
            raise ProviderError("fallo de red con el modelo local") from exc

    def choice(self, prompt, options):
        return []

    def info(self):
        return {"kind": "api", "provider": "local_llm", "model": self.model,
                "local": True, "base_url": self.root, "tokens": dict(self.last_usage),
                "last_cost_usd": 0.0}


def local_server_reachable(base_url, timeout=1.5):
    """¿Hay un servidor OpenAI-compatible escuchando? (llama.cpp en el teléfono)."""
    try:
        import httpx
        url = str(base_url).rstrip("/") + "/models"
        response = httpx.get(url, timeout=timeout)
        return response.status_code < 500
    except Exception:
        return False


class APIEngine:
    kind = "api"
    def __init__(self, cfg, name=None):
        import httpx
        self.httpx = httpx
        self.cfg = cfg
        self.providers = cfg["providers"]
        order = os.environ.get("NEXUS_PROVIDER_ORDER", "").split(",")
        order = [item.strip() for item in order if item.strip() in self.providers]
        self.priority = order + [k for k in self.providers if k not in order]
        if name:
            if name not in self.providers:
                raise RuntimeError(f"proveedor desconocido: {name}")
            self.name = name
        else:
            # Primero el modelo del propio dispositivo (gratis, privado y sin clave);
            # una clave inválida nunca debe tapar un motor que sí funciona.
            candidates = [k for k in self.priority
                          if self.providers[k].get("key_optional") and self._is_up(k)]
            candidates += [k for k in self.priority
                           if k not in candidates and os.environ.get(self.providers[k]["key_env"])]
            self.name = candidates[0] if candidates else None
        if not self.name:
            raise RuntimeError("no hay clave de API ni servidor local en el entorno")
        self.p = dict(self.providers[self.name])
        if self.p.get("local"):
            self.p["base_url"] = os.environ.get("NEXUS_LOCAL_URL", self.p["base_url"]).rstrip("/")
            self.p["model"] = os.environ.get("NEXUS_LOCAL_MODEL", self.p["model"])
            if name and not self._is_up(self.name):
                raise RuntimeError(f"el servidor local {self.p['base_url']} no responde")
        self.key = os.environ.get(self.p["key_env"], "") or ""
        if not self.key and not self.p.get("key_optional"):
            raise RuntimeError(f"falta {self.p['key_env']}")
        self.is_local = bool(self.p.get("local"))
        self.timeout = float(os.environ.get("NEXUS_PROVIDER_TIMEOUT", "120"))
        self.retries = int(os.environ.get("NEXUS_PROVIDER_RETRIES", "2"))
        self.last_usage = {"in": 0, "out": 0}
        self.totals = {"in": 0, "out": 0, "calls": 0}
        self.last_cost = 0.0

    def _is_up(self, name):
        provider = self.providers[name]
        base = os.environ.get("NEXUS_LOCAL_URL", provider["base_url"])
        return local_server_reachable(base)

    def _private_blocked(self):
        """El modo privado prohíbe proveedores externos, no un modelo en el teléfono."""
        return os.environ.get("NEXUS_PRIVATE_MODE") == "1" and not self.is_local

    # ---------- payloads ----------
    def _payload(self, messages, max_new, temperature, stop=None, stream=False):
        k = self.p["kind"]
        if k == "openai":
            body = {"model": self.p["model"], "messages": messages,
                    "max_tokens": max_new, "temperature": temperature}
            if stop:
                body["stop"] = stop
            if stream:
                body["stream"] = True
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
            return f"{self.p['base_url']}/chat/completions", body, headers
        if k == "anthropic":
            sysmsg = " ".join(m["content"] for m in messages if m["role"] == "system")
            rest = [m for m in messages if m["role"] != "system"]
            body = {"model": self.p["model"], "system": sysmsg or None,
                    "messages": rest, "max_tokens": max_new, "temperature": temperature}
            if stop:
                body["stop_sequences"] = stop
            if stream:
                body["stream"] = True
            return f"{self.p['base_url']}/messages", body, {"x-api-key": self.key,
                                                           "anthropic-version": "2023-06-01"}
        sysmsg = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [{"role": "user" if m["role"] != "assistant" else "model",
                     "parts": [{"text": m["content"]}]}
                    for m in messages if m["role"] != "system"]
        generation = {"maxOutputTokens": max_new, "temperature": temperature}
        if stop:
            generation["stopSequences"] = stop
        body = {"contents": contents, "generationConfig": generation}
        if sysmsg:
            body["systemInstruction"] = {"parts": [{"text": sysmsg}]}
        verb = "streamGenerateContent?alt=sse" if stream else "generateContent"
        return (f"{self.p['base_url']}/models/{self.p['model']}:{verb}", body,
                {"x-goog-api-key": self.key})

    @staticmethod
    def _messages_from_prompt(prompt):
        pattern = re.compile(r"<\|(system|user|assistant)\|>\n(.*?)<\|end\|>\n?", re.S)
        messages = [{"role": role, "content": content}
                    for role, content in pattern.findall(prompt or "")]
        if not messages:
            return [{"role": "user", "content": prompt or ""}]
        tail = pattern.sub("", prompt or "").strip()
        if tail and tail not in ("<|assistant|>", "<|assistant|>\\n"):
            messages.append({"role": "assistant", "content": tail.removeprefix("<|assistant|>").strip()})
        return messages

    # ---------- transporte ----------
    @staticmethod
    def _status(response):
        try:
            return int(getattr(response, "status_code", 200) or 200)
        except (TypeError, ValueError):
            return 200

    def _check(self, response):
        code = self._status(response)
        if code < 400:
            return
        detail = ""
        try:
            detail = str(getattr(response, "text", ""))[:200]
        except Exception:
            pass
        raise ProviderError(f"proveedor {self.name}: HTTP {code} {detail}")

    def _post_json(self, url, body, headers):
        body = {k: v for k, v in body.items() if v is not None}
        attempt = 0
        while True:
            try:
                r = self.httpx.post(url, json=body, headers=headers, timeout=self.timeout)
            except self.httpx.HTTPError as exc:
                if attempt >= self.retries:
                    raise ProviderError(f"fallo de red con {self.name}") from exc
                time.sleep(min(8, 2 ** attempt))
                attempt += 1
                continue
            code = self._status(r)
            if code in (408, 409, 429) or code >= 500:
                if attempt >= self.retries:
                    self._check(r)
                time.sleep(min(8, 2 ** attempt))
                attempt += 1
                continue
            self._check(r)
            if len(getattr(r, "content", b"") or b"") > MAX_PROVIDER_BYTES:
                raise ProviderError("respuesta del proveedor demasiado grande")
            return r.json()

    def _usage(self, data):
        usage = data.get("usage") or {}
        prompt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        completion = usage.get("completion_tokens") or usage.get("output_tokens") or 0
        meta = (data.get("usageMetadata") or {})
        prompt = prompt or meta.get("promptTokenCount", 0)
        completion = completion or meta.get("candidatesTokenCount", 0)
        self.last_usage = {"in": int(prompt or 0), "out": int(completion or 0)}
        self.totals["in"] += self.last_usage["in"]
        self.totals["out"] += self.last_usage["out"]
        self.totals["calls"] += 1
        price = self.p.get("cost_per_1k") or {}
        self.last_cost = (self.last_usage["in"] / 1000 * float(price.get("in", 0))
                          + self.last_usage["out"] / 1000 * float(price.get("out", 0)))

    def _daily_budget(self, estimated_tokens):
        limit = os.environ.get("NEXUS_API_DAILY_TOKEN_LIMIT", "")
        if not limit:
            return
        import limits
        db = os.environ.get("NEXUS_RATE_DB", "")
        try:
            limit = int(limit)
            if not db or not 1 <= limit <= 100_000_000:
                raise ValueError("configuración inválida")
            permitted = limits.reserve_daily_tokens(db, limit, max(1, int(estimated_tokens)))
        except (ValueError, limits.LimitStoreError):
            raise RuntimeError("presupuesto diario no disponible; solicitud bloqueada") from None
        if not permitted:
            raise RuntimeError("presupuesto diario de tokens agotado")

    def _reserve_budget(self, prompt, max_new):
        """Reserva llamada y tokens antes de cualquier intento de red."""
        daily_limit = os.environ.get("NEXUS_API_DAILY_CALL_LIMIT", "")
        if daily_limit:
            import limits
            db = os.environ.get("NEXUS_RATE_DB", "")
            try:
                limit = int(daily_limit)
                if not db or not 1 <= limit <= 1_000_000:
                    raise ValueError("configuración inválida")
                permitted = limits.reserve_daily_call(db, limit)
            except (ValueError, limits.LimitStoreError):
                raise RuntimeError("cuota diaria no disponible; solicitud bloqueada") from None
            if not permitted:
                raise RuntimeError("cuota diaria de llamadas al proveedor agotada")
        self._daily_budget(len(prompt) // 3 + max_new)

    def complete(self, prompt, max_new=600, temperature=0.4, top_k=None, top_p=None,
                 stop=None, messages=None, stream_cb=None, _budget_reserved=False):
        if self._private_blocked():
            raise RuntimeError("proveedores externos deshabilitados en modo privado")
        msgs = messages or self._messages_from_prompt(prompt)
        url, body, hdr = self._payload(msgs, max_new, temperature, stop=stop)
        if not _budget_reserved:
            self._reserve_budget(prompt, max_new)
        d = self._post_json(url, body, hdr)
        k = self.p["kind"]
        if k == "openai":
            text = d["choices"][0]["message"].get("content") or ""
        elif k == "anthropic":
            text = "".join(b.get("text", "") for b in d.get("content", []))
        else:
            text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
        self._usage(d)
        for marker in stop or []:
            if marker in text:
                text = text.split(marker, 1)[0]
        return text

    def choice(self, prompt, options):
        # Estos endpoints no exponen log-probabilidades comparables de continuaciones.
        return []

    def stream(self, prompt, **kw):
        """Streaming SSE; el fallback sólo es válido antes de emitir texto."""
        if self._private_blocked():
            raise RuntimeError("proveedores externos deshabilitados en modo privado")
        msgs = kw.pop("messages", None) or self._messages_from_prompt(prompt)
        max_new = kw.pop("max_new", 600)
        temperature = kw.pop("temperature", 0.4)
        stop = kw.pop("stop", None)
        kw.pop("stream_cb", None)
        # Streaming también consume la cuota de llamadas, no sólo tokens.
        self._reserve_budget(prompt, max_new)
        url, body, hdr = self._payload(msgs, max_new, temperature, stop=stop, stream=True)
        body = {k: v for k, v in body.items() if v is not None}
        emitted = False
        try:
            with self.httpx.stream("POST", url, json=body, headers=hdr, timeout=self.timeout) as r:
                self._check(r)
                total = 0
                for line in r.iter_lines():
                    total += len(line)
                    if total > MAX_PROVIDER_BYTES:
                        raise ProviderError("respuesta del proveedor demasiado grande")
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload in ("", "[DONE]"):
                        continue
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    chunk = self._delta(event)
                    if chunk:
                        emitted = True
                        yield chunk
        except (self.httpx.HTTPError, ProviderError) as exc:
            if emitted:
                # No mezclar A + FALLBACK en una misma respuesta streaming.
                raise
            LOG.warning("stream_unavailable error=%s", type(exc).__name__)
            text = self.complete(prompt, messages=msgs, max_new=max_new,
                                 temperature=temperature, stop=stop, _budget_reserved=True)
            for i in range(0, len(text), 24):
                yield text[i:i + 24]

    def _delta(self, event):
        k = self.p["kind"]
        if k == "openai":
            choices = event.get("choices") or []
            return (choices[0].get("delta") or {}).get("content") or ""
        if k == "anthropic":
            if event.get("type") == "content_block_delta":
                return (event.get("delta") or {}).get("text") or ""
            return ""
        parts = ((event.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts)

    def info(self):
        return {"kind": "api", "provider": self.name, "model": self.p["model"],
                "local": bool(self.p.get("local")),
                "base_url": self.p["base_url"] if self.p.get("local") else None,
                "tokens": dict(self.totals), "last_cost_usd": round(self.last_cost, 6)}


class RouterEngine:
    """Elige motor por tarea segun la tabla de coste/capacidad de la configuracion."""
    kind = "router"

    def __init__(self, cfg, engines, *, strict=False):
        self.cfg = cfg
        self.engines = engines
        self.routing = cfg.get("routing") or {}
        self.strict = bool(strict)
        self.last_kind = None
        self.last_engine = None

    def _pick(self, task):
        table = self.routing.get("tasks") or {}
        name = table.get(task or "") or self.routing.get("default") or "local"
        engine = self.engines.get(name)
        if engine is None:
            if self.strict:
                raise RuntimeError(f"motor de ruta no disponible: {name}")
            # Compatibilidad para routers construidos manualmente: el fallback
            # explícito sólo se usa cuando el motor no fue registrado.
            engine = self.engines.get("local")
            if engine is None and self.engines:
                engine = next(iter(self.engines.values()))
        if engine is None:
            raise RuntimeError("no hay motores disponibles para enrutar")
        self.last_engine = engine
        self.last_kind = engine.kind
        return engine

    @property
    def last_usage(self):
        return getattr(self.last_engine, "last_usage", {"in": 0, "out": 0})

    @property
    def last_cost(self):
        return getattr(self.last_engine, "last_cost", 0.0)

    def complete(self, prompt, task=None, **kw):
        return self._pick(task).complete(prompt, **kw)

    def stream(self, prompt, task=None, **kw):
        return self._pick(task).stream(prompt, **kw)

    def choice(self, prompt, options):
        local = self.engines.get("local")
        return local.choice(prompt, options) if local is not None else []

    def info(self):
        infos = [e.info() for e in self.engines.values()]
        return {"kind": "router", "last": self.last_kind,
                "local": bool(infos) and all(bool(item.get("local")) for item in infos),
                "engines": infos, "routing": self.routing, "strict": self.strict}


def _build_engines(cfg, force=None):
    engines = {}
    routing = cfg.get("routing") or {}
    if force in (None, "local", "auto") or routing.get("mode") == "auto":
        try:
            engines["local"] = LocalEngine(cfg)
        except Exception as exc:
            LOG.info("local_engine_unavailable reason=%s", type(exc).__name__)
    try:
        api = APIEngine(cfg, None if force in (None, "auto") else (force if force != "local" else None))
        engines["api"] = api
        # El alias ``api`` no debe ocultar el nombre real del proveedor: las
        # rutas configuradas usan nombres como ``openai`` o ``local_llm``.
        provider_name = getattr(api, "name", None)
        if provider_name:
            engines.setdefault(provider_name, api)
    except Exception as exc:
        LOG.info("api_engine_unavailable reason=%s", type(exc).__name__)
    # Registrar cada destino explícito permite que el router elija el proveedor
    # configurado, en lugar de caer a ``local`` por una diferencia de claves.
    targets = {routing.get("default")}
    targets.update((routing.get("tasks") or {}).values())
    for name in targets:
        if not name or name == "local" or name in engines:
            continue
        try:
            engines[name] = APIEngine(cfg, name)
        except Exception as exc:
            LOG.info("route_engine_unavailable engine=%s reason=%s", name, type(exc).__name__)
    return engines


def make_engine(cfg, force=None):
    """Devuelve el motor configurado. ``routing.mode=auto`` construye un router."""
    if force in (None, "auto", "local_llm"):
        # El modelo del dispositivo manda: es gratis, privado y no depende de claves.
        try:
            local_http = LocalHTTPEngine(cfg)
            if local_http.available():
                return local_http
        except Exception as exc:
            LOG.info("local_http_unavailable reason=%s", type(exc).__name__)
    which = "local" if os.environ.get("NEXUS_PRIVATE_MODE") == "1" else (force or cfg.get("provider", "auto"))
    if which == "local":
        try:
            return LocalEngine(cfg)
        except Exception:
            return APIEngine(cfg, "local_llm")
    routing = cfg.get("routing") or {}
    if routing.get("mode") == "auto":
        engines = _build_engines(cfg, which)
        if not engines:
            raise RuntimeError("no hay motor disponible: falta checkpoint local y clave de API")
        if len(engines) == 1:
            # Un motor único sólo es suficiente si resuelve todas las rutas
            # configuradas. Si falta uno, el router estricto debe señalarlo en
            # lugar de sustituirlo silenciosamente por ``local``.
            targets = {routing.get("default") or "local"}
            targets.update((routing.get("tasks") or {}).values())
            if all(target in engines for target in targets if target):
                return next(iter(engines.values()))
        return RouterEngine(cfg, engines, strict=True)
    if which != "local":
        try:
            return APIEngine(cfg, None if which == "auto" else which)
        except Exception:
            if which != "auto":
                raise
            return LocalEngine(cfg)
    return LocalEngine(cfg)
