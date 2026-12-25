"""Motor con modelo de lenguaje dentro del dispositivo (llama.cpp, OpenAI-compatible)."""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
import engine  # noqa: E402


class StubLocalModel(BaseHTTPRequestHandler):
    """Imita a llama-server: /v1/models y /v1/chat/completions (con streaming)."""

    def log_message(self, *args):
        pass

    def _json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._json({"data": [{"id": "local"}]})
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.headers.get("Authorization"):
            self.send_error(401)
            return
        self._json({"choices": [{"message": {"content": "Hola, soy Sábado."}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4}})


class LocalModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), StubLocalModel)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.cfg = config.load(ROOT / "nexus" / "config.json")
        self.previous = {k: os.environ.get(k) for k in
                         ("NEXUS_LOCAL_URL", "NEXUS_LOCAL_MODEL", "NEXUS_PRIVATE_MODE",
                          "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")}
        for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            os.environ.pop(key, None)
        os.environ["NEXUS_LOCAL_URL"] = f"http://127.0.0.1:{self.port}/v1"
        os.environ.pop("NEXUS_PRIVATE_MODE", None)

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_auto_prefers_local_model_without_keys(self):
        eng = engine.APIEngine(self.cfg)
        self.assertEqual(eng.name, "local_llm")
        self.assertTrue(eng.info()["local"])
        self.assertEqual(eng.complete("hola", max_new=8), "Hola, soy Sábado.")
        self.assertEqual(eng.totals["out"], 4)

    def test_local_model_wins_over_broken_cloud_key(self):
        os.environ["GEMINI_API_KEY"] = "AIzaCLAVEINVALIDA"
        eng = engine.APIEngine(self.cfg)
        self.assertEqual(eng.name, "local_llm")
        self.assertEqual(eng.complete("hola", max_new=8), "Hola, soy Sábado.")

    def test_explicit_cloud_provider_is_still_honoured(self):
        os.environ["GEMINI_API_KEY"] = "clave-de-prueba"
        self.assertEqual(engine.APIEngine(self.cfg, "gemini").name, "gemini")

    def test_local_provider_works_in_private_mode(self):
        os.environ["NEXUS_PRIVATE_MODE"] = "1"
        eng = engine.APIEngine(self.cfg, "local_llm")
        self.assertEqual(eng.complete("hola", max_new=8), "Hola, soy Sábado.")

    def test_unreachable_local_server_is_reported(self):
        os.environ["NEXUS_LOCAL_URL"] = "http://127.0.0.1:9/v1"
        with self.assertRaises(RuntimeError):
            engine.APIEngine(self.cfg, "local_llm")

    def test_cloud_provider_still_requires_key(self):
        os.environ["NEXUS_PROVIDER_ORDER"] = "gemini,local_llm"
        with self.assertRaises(RuntimeError):
            engine.APIEngine(self.cfg, "gemini")

    def test_local_provider_rejects_public_host(self):
        cfg = json.loads(json.dumps(self.cfg))
        cfg["providers"]["local_llm"]["base_url"] = "http://192.168.1.7:8081/v1"
        with self.assertRaises(config.ConfigError):
            config.validate(cfg)

    def test_local_prompt_is_short_spanish_and_has_no_tools(self):
        import server
        prompt = server.LOCAL_SYSTEM_PROMPT
        self.assertIn("Sábado", prompt)
        self.assertIn("español", prompt)
        self.assertNotIn("NEXUS", prompt)
        self.assertNotIn("Accion:", prompt)
        self.assertLess(len(prompt), 500)

    def test_local_messages_keep_order_and_limit_history(self):
        import server
        history = [{"role": "user", "content": f"pregunta {i}"} for i in range(10)]
        messages = server.local_chat_messages("¿qué hora es?", history)
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[-1], {"role": "user", "content": "¿qué hora es?"})
        self.assertEqual(sum(1 for m in messages if m["role"] == "user"), 7)
        self.assertEqual(len(messages), 1 + 6 + 1)

    def test_tool_name_noise_is_removed_from_local_answers(self):
        import server
        self.assertEqual(server.clean_local_answer("recall"), "")
        self.assertEqual(server.clean_local_answer("Hola\nrecall\n¿Cómo estás?"), "Hola\n¿Cómo estás?")

    def test_agent_prompt_uses_sabado_name(self):
        import agent
        self.assertIn("Sábado", agent.SYS_TMPL)
        self.assertNotIn("Eres NEXUS", agent.SYS_TMPL)

    def test_scripts_document_local_model(self):
        text = (ROOT / "nexus" / "scripts" / "set_local_model.sh").read_text(encoding="utf-8")
        for marker in ("llama-server", "NEXUS_LOCAL_URL", "--small", "--large", "--status",
                       "--stop", "/proc/meminfo",
                       "127.0.0.1", "termux-wake-lock"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
