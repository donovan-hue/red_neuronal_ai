import http.client
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import server  # noqa: E402


class FakeEngine:
    kind = "local"
    last_usage = {"in": 3, "out": 4}
    last_cost = 0.0

    def info(self):
        return {"kind": "local"}


class FakeAgent:
    cfg = {"agent": {}}
    engine = FakeEngine()
    index = None

    def solve(self, q, history=None, k=None, on_token=None, emit=None):
        if on_token is not None:
            on_token("Hola ")
            on_token("mundo")
        return {"answer": "Hola mundo", "trace": [], "sources": [], "guarded": False,
                "verify_ok": True, "verify_note": ""}


class McpAgent(FakeAgent):
    def __init__(self):
        self.registry = {"mcp_test_echo": {}}
        self.calls = []

    def solve(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return super().solve(*args, **kwargs)


class LocalEngine(FakeEngine):
    """Motor local simulado; no representa un modelo real de Termux."""

    kind = "api"

    def __init__(self):
        self.calls = []
        self.last_usage = {"in": 3, "out": 4}

    def info(self):
        return {"kind": "api", "provider": "local_llm", "local": True}

    def complete(self, prompt, **kwargs):
        self.calls.append(("complete", prompt, kwargs))
        return "Respuesta final: Hola mundo"

    def stream(self, prompt, **kwargs):
        self.calls.append(("stream", prompt, kwargs))
        for piece in ('Accion: {"tool": "calc"}\n', "Respuesta final: ", "Hola", " mundo"):
            yield piece


class OpenAICompatTests(unittest.TestCase):
    def setUp(self):
        with server._RATE_LOCK:
            server._RATE.clear()
        self.saved_state = dict(server._STATE)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        server._STATE.update(self.saved_state)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=30)
        payload = None if body is None else json.dumps(body).encode()
        all_headers = {"Content-Type": "application/json"} if body is not None else {}
        all_headers.update(headers or {})
        conn.request(method, path, body=payload, headers=all_headers)
        response = conn.getresponse()
        data = response.read()
        result = (response.status, dict(response.getheaders()), data)
        conn.close()
        return result

    def with_agent(self, engine=None):
        server._STATE["engine"] = engine or FakeEngine()
        server._STATE["err"] = None
        return patch.object(server, "boot", return_value=FakeAgent()), \
            patch.object(server, "_isolated_agent",
                         lambda handler, agent: (FakeAgent(), None))

    def test_models_endpoint(self):
        status, _, body = self.request("GET", "/v1/models")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["object"], "list")
        self.assertEqual(payload["data"][0]["id"], "sabado")
        self.assertEqual(payload["data"][0]["owned_by"], "sabado")
        self.assertEqual(payload["data"][0]["aliases"], ["nexus"])

    def test_completion_returns_openai_shape(self):
        boot_patch, agent_patch = self.with_agent()
        with boot_patch, agent_patch:
            status, headers, body = self.request(
                "POST", "/v1/chat/completions",
                {"model": "nexus", "messages": [{"role": "user", "content": "¿hola?"}]})
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        payload = json.loads(body)
        self.assertEqual(payload["object"], "chat.completion")
        self.assertEqual(payload["model"], "sabado")
        self.assertEqual(payload["choices"][0]["message"], {"role": "assistant", "content": "Hola mundo"})
        self.assertEqual(payload["choices"][0]["finish_reason"], "stop")
        self.assertGreaterEqual(payload["usage"]["total_tokens"], 2)
        self.assertEqual(payload["usage"]["provider_tokens"], {"in": 3, "out": 4})

    def test_stream_sends_chunks_and_done(self):
        boot_patch, agent_patch = self.with_agent()
        with boot_patch, agent_patch:
            status, headers, body = self.request(
                "POST", "/v1/chat/completions",
                {"model": "nexus", "stream": True,
                 "messages": [{"role": "user", "content": "hola"}]})
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers["Content-Type"])
        lines = [line[len("data: "):] for line in body.decode().splitlines()
                 if line.startswith("data: ")]
        self.assertEqual(lines[-1], "[DONE]")
        chunks = [json.loads(line) for line in lines[:-1]]
        self.assertTrue(all(chunk["object"] == "chat.completion.chunk" for chunk in chunks))
        text = "".join(chunk["choices"][0]["delta"].get("content", "") for chunk in chunks)
        self.assertEqual(text, "Hola mundo")
        self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")

    def test_local_stream_uses_direct_engine_without_agent(self):
        engine = LocalEngine()
        server._STATE["engine"] = engine
        with patch.object(server, "boot", return_value=FakeAgent()), \
             patch.object(server, "_isolated_agent",
                          side_effect=AssertionError("el agente no debe clonarse")):
            status, _, body = self.request(
                "POST", "/v1/chat/completions",
                {"model": "nexus", "stream": True,
                 "messages": [{"role": "user", "content": "hola"}]})
        self.assertEqual(status, 200)
        self.assertEqual(engine.calls[0][0], "stream")
        self.assertNotIn("Accion", body.decode())
        lines = [line[6:] for line in body.decode().splitlines()
                 if line.startswith("data: ")]
        self.assertEqual(lines[-1], "[DONE]")
        chunks = [json.loads(line) for line in lines[:-1]]
        text = "".join(chunk["choices"][0]["delta"].get("content", "")
                       for chunk in chunks)
        self.assertEqual(text, "Hola mundo")
        self.assertTrue(all(chunk["model"] == "sabado" for chunk in chunks))

    def test_local_non_stream_uses_complete(self):
        engine = LocalEngine()
        server._STATE["engine"] = engine
        with patch.object(server, "boot", return_value=FakeAgent()), \
             patch.object(server, "_isolated_agent",
                          side_effect=AssertionError("el agente no debe clonarse")):
            status, _, body = self.request(
                "POST", "/v1/chat/completions",
                {"messages": [{"role": "user", "content": "hola"}]})
        self.assertEqual(status, 200)
        self.assertEqual(engine.calls[0][0], "complete")
        self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], "Hola mundo")

    def test_api_chat_local_emits_start_tokens_and_done_with_one_sample(self):
        engine = LocalEngine()
        server._STATE["engine"] = engine
        with patch.object(server, "boot", return_value=FakeAgent()), \
             patch.object(server, "_isolated_agent",
                          side_effect=AssertionError("el agente no debe clonarse")):
            status, _, body = self.request("POST", "/api/chat", {"message": "hola"})
        self.assertEqual(status, 200)
        events = [json.loads(line[6:]) for line in body.decode().splitlines()
                  if line.startswith("data: ")]
        self.assertEqual(events[0]["type"], "start")
        self.assertTrue(events[0]["engine"]["local"])
        self.assertIn("token", [event["type"] for event in events])
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["answer"], "Hola mundo")
        self.assertEqual(events[-1]["k"], 1)
        self.assertIsNone(events[-1]["votes"])
        self.assertIsNone(events[-1]["verify_ok"])

    def test_local_chat_uses_agent_only_when_mcp_tools_are_connected(self):
        engine = LocalEngine()
        agent = McpAgent()
        server._STATE["engine"] = engine
        with patch.object(server, "boot", return_value=agent), \
             patch.object(server, "_isolated_agent", return_value=(agent, None)):
            status, _, body = self.request(
                "POST", "/v1/chat/completions",
                {"messages": [{"role": "user", "content": "hola"}]})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], "Hola mundo")
            self.assertEqual(len(agent.calls), 1)
            self.assertEqual(engine.calls, [])

            status, _, body = self.request("POST", "/api/chat", {"message": "hola"})
            self.assertEqual(status, 200)
            self.assertIn('"type": "done"', body.decode())
            self.assertEqual(len(agent.calls), 2)
            self.assertEqual(engine.calls, [])

    def test_invalid_bodies_are_rejected(self):
        cases = [
            {},
            {"messages": []},
            {"messages": [{"role": "system", "content": "solo sistema"}]},
            {"messages": [{"role": "user", "content": ""}], "stream": "sí"},
            {"messages": [{"role": "tool", "content": "x"}]},
            {"messages": [{"role": "user", "content": "x"}], "model": "m" * 80},
            {"messages": [{"role": "assistant", "content": "primero"}]},
            {"messages": [{"role": "user", "content": "x" * 8001}]},
        ]
        for body in cases:
            with self.subTest(body=str(body)[:40]):
                status, _, raw = self.request("POST", "/v1/chat/completions", body)
                self.assertEqual(status, 400)
                self.assertEqual(json.loads(raw)["error"]["type"], "invalid_request_error")

    def test_without_engine_returns_service_unavailable(self):
        server._STATE["engine"] = None
        server._STATE["err"] = "sin torch"
        with patch.object(server, "boot", return_value=None):
            status, _, raw = self.request("POST", "/v1/chat/completions",
                                          {"messages": [{"role": "user", "content": "hola"}]})
        self.assertEqual(status, 503)
        payload = json.loads(raw)
        self.assertEqual(payload["error"]["type"], "service_unavailable")
        self.assertNotIn("/", payload["error"]["message"])

    def test_paid_provider_requires_token(self):
        class ApiEngine(FakeEngine):
            kind = "api"
        boot_patch, agent_patch = self.with_agent(ApiEngine())
        server._STATE["public"] = True
        try:
            with boot_patch, agent_patch, patch.dict(os.environ, {"NEXUS_API_TOKEN": "secreto"}):
                denied = self.request("POST", "/v1/chat/completions",
                                      {"messages": [{"role": "user", "content": "hola"}]})
                self.assertEqual(denied[0], 401)
                self.assertEqual(json.loads(denied[2])["error"]["type"], "authentication_error")
                allowed = self.request("POST", "/v1/chat/completions",
                                       {"messages": [{"role": "user", "content": "hola"}]},
                                       {"X-Nexus-Api-Token": "secreto"})
                self.assertEqual(allowed[0], 200)
        finally:
            os.environ.pop("NEXUS_API_TOKEN", None)
            server._STATE.pop("public", None)


    def test_local_provider_does_not_need_extra_token(self):
        class ApiEngine(FakeEngine):
            kind = "api"
        boot_patch, agent_patch = self.with_agent(ApiEngine())
        os.environ.pop("NEXUS_API_TOKEN", None)
        server._STATE["public"] = False
        with boot_patch, agent_patch:
            status, _, body = self.request("POST", "/v1/chat/completions",
                                           {"messages": [{"role": "user", "content": "hola"}]})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], "Hola mundo")


if __name__ == "__main__":
    unittest.main()
