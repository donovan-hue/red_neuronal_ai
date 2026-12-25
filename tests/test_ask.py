import io
import json
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import ask


class FakeNexus(BaseHTTPRequestHandler):
    events = []
    status = 200
    received = {}

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        FakeNexus.received = json.loads(self.rfile.read(length) or b"{}")
        FakeNexus.received["headers"] = dict(self.headers)
        if FakeNexus.status != 200:
            body = b'{"error": "no autorizado"}'
            self.send_response(FakeNexus.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in FakeNexus.events:
            self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
        self.wfile.write(b": fin\n\n")

    def log_message(self, *_args):
        return


class AskCliTests(unittest.TestCase):
    def setUp(self):
        FakeNexus.events = [
            {"type": "route", "prefers": "local", "margin": 0.4},
            {"type": "token", "text": "42"},
            {"type": "tool", "tool": "calc", "args": {"expr": "6*7"}, "obs": "42"},
            {"type": "done", "answer": "42", "verify_ok": True, "votes": 2, "k": 3,
             "verify_note": "PASS"},
        ]
        FakeNexus.status = 200
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeNexus)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/chat"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = ask.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_streams_events_and_sends_token(self):
        code, out, _ = self.run_cli(["cuanto", "es", "6*7", "--url", self.url, "--k", "3",
                                     "--token", "secreto"])
        self.assertEqual(code, 0)
        self.assertIn("[ruta]", out)
        self.assertIn("[herramienta] calc", out)
        self.assertIn("ANSWER: '42'", out)
        self.assertIn("votes=2/3", out)
        self.assertEqual(FakeNexus.received["message"], "cuanto es 6*7")
        self.assertEqual(FakeNexus.received["k"], 3)
        self.assertEqual(FakeNexus.received["headers"].get("X-Nexus-Api-Token"), "secreto")

    def test_reports_http_error_with_hint(self):
        FakeNexus.status = 401
        code, _, err = self.run_cli(["hola", "--url", self.url])
        self.assertEqual(code, 1)
        self.assertIn("401", err)
        self.assertIn("NEXUS_API_TOKEN", err)

    def test_reports_unreachable_server(self):
        code, _, err = self.run_cli(["hola", "--url", "http://127.0.0.1:9/api/chat"])
        self.assertEqual(code, 1)
        self.assertIn("No se pudo conectar", err)

    def test_rejects_invalid_k(self):
        code, _, err = self.run_cli(["hola", "--k", "99", "--url", self.url])
        self.assertNotEqual(code, 0)
        self.assertIn("--k", err)

    def test_default_url_uses_port_env(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {"PORT": "9123"}):
            self.assertEqual(ask.default_url(), "http://127.0.0.1:9123/api/chat")

    def test_error_event_is_printed(self):
        FakeNexus.events = [{"type": "error", "message": "fallo controlado"}]
        code, out, _ = self.run_cli(["hola", "--url", self.url])
        self.assertEqual(code, 0)
        self.assertIn("ERROR: fallo controlado", out)


if __name__ == "__main__":
    unittest.main()
