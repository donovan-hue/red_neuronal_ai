"""Motor con modelo de lenguaje dentro del dispositivo (llama.cpp, OpenAI-compatible)."""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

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
        raw = self.rfile.read(length)
        if self.headers.get("Authorization"):
            self.send_error(401)
            return
        if self.path.startswith("/completion"):
            body = json.loads(raw or b"{}")
            prompt = body.get("prompt", "")
            if "<|im_start|>assistant\n" not in prompt:
                self._json({"content": "PLANTILLA AUSENTE"})
                return
            if not body.get("stream"):
                self._json({"content": "Hola, soy Sábado.",
                            "usage": {"prompt_tokens": 7, "completion_tokens": 4}})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ("Hola", ", soy ", "Sábado."):
                chunk = json.dumps({"content": piece}, ensure_ascii=False)
                self.wfile.write(f"data: {chunk}\n\n".encode())
            self.wfile.write(f"data: {json.dumps({'content': '', 'stop': True})}\n\n".encode())
            self.wfile.flush()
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

    def test_multiline_action_is_not_part_of_the_visible_answer(self):
        import server
        raw = ('Accion: {\n  "tool": "calc",\n  "args": {"expr": "2+2"}\n}\n'
               'Respuesta final: 4')
        self.assertEqual(server.clean_local_answer(raw), "4")
        cleaner = server._LocalStreamCleaner()
        visible = "".join(cleaner.push(piece) for piece in (raw[:12], raw[12:35], raw[35:]))
        visible += cleaner.finish()
        self.assertEqual(visible, "4")

    def test_prompt_demands_the_actual_task_and_no_repetition(self):
        import server
        prompt = server.LOCAL_SYSTEM_PROMPT
        self.assertIn("Tu nombre es Sábado", prompt)
        self.assertIn("guion", prompt)
        self.assertIn("No repitas", prompt)
        self.assertNotIn("Eres Sábado", prompt)

    def test_loop_detection_stops_repeated_blocks(self):
        block = "El genio de la ciencia ficción: el futuro del universo. "
        text = block * 4
        self.assertTrue(engine.LocalHTTPEngine.looped(text))
        self.assertFalse(engine.LocalHTTPEngine.looped("Una respuesta corta y distinta."))

    def test_agent_prompt_uses_sabado_name(self):
        import agent
        self.assertIn("Sábado", agent.SYS_TMPL)
        self.assertNotIn("Eres NEXUS", agent.SYS_TMPL)

    def test_native_local_engine_uses_chatml(self):
        eng = engine.LocalHTTPEngine(self.cfg, f"http://127.0.0.1:{self.port}/v1")
        self.assertTrue(eng.available())
        self.assertEqual(eng.complete("hola", max_new=8), "Hola, soy Sábado.")
        self.assertEqual(eng.info()["provider"], "local_llm")

    def test_native_local_engine_info_marks_it_local(self):
        native = object.__new__(engine.LocalEngine)
        native.step = 12
        native.val = 0.25
        native.model = SimpleNamespace(n_params=1_000_000)
        info = native.info()
        self.assertTrue(info["local"])
        self.assertEqual(info["kind"], "local")

    def test_native_local_engine_uses_messages_for_direct_generation(self):
        native = object.__new__(engine.LocalEngine)
        native.torch = None
        seen = []

        def stop_after_prompt(prompt):
            seen.append(prompt)
            raise RuntimeError("fin de la prueba")

        native._prepare = stop_after_prompt
        messages = [{"role": "user", "content": "hola"}]
        with self.assertRaisesRegex(RuntimeError, "fin de la prueba"):
            native.complete("", messages=messages)
        self.assertEqual(seen, [engine.render_prompt(messages)])

    def test_native_local_engine_streams(self):
        eng = engine.LocalHTTPEngine(self.cfg, f"http://127.0.0.1:{self.port}")
        pieces = list(eng.stream("", messages=[{"role": "user", "content": "hola"}], max_new=16))
        self.assertEqual("".join(pieces), "Hola, soy Sábado.")

    def test_chatml_markers(self):
        prompt = engine.chatml([{"role": "system", "content": "eres sábado"},
                                {"role": "user", "content": "hola"}])
        self.assertTrue(prompt.startswith("<|im_start|>system\n"))
        self.assertIn("<|im_start|>user\nhola<|im_end|>", prompt)
        self.assertTrue(prompt.endswith("<|im_start|>assistant\n"))

    def test_make_engine_prefers_the_phone_model(self):
        eng = engine.make_engine(self.cfg)
        self.assertIsInstance(eng, engine.LocalHTTPEngine)

    def test_scripts_document_local_model(self):
        text = (ROOT / "nexus" / "scripts" / "set_local_model.sh").read_text(encoding="utf-8")
        for marker in ("llama-server", "NEXUS_LOCAL_URL", "--small", "--large", "--status",
                       "--stop", "/proc/meminfo",
                       "127.0.0.1", "termux-wake-lock"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
