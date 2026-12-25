import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import auth
import ingest
import server


class FakeIndex:
    def __init__(self, count=3):
        self.count = count

    def __len__(self):
        return self.count


class FakeEngine:
    kind = "local"
    last_usage = {"in": 1, "out": 2}
    last_cost = 0.0

    def info(self):
        return {"kind": "local", "params_M": 1.0, "step": 10}

    def complete(self, *_args, **_kwargs):
        return "Respuesta final: 1"


class ServerApiTests(unittest.TestCase):
    def setUp(self):
        with server._RATE_LOCK:
            server._RATE.clear()
        server._CONVERSATIONS["store"] = None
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
        server._CONVERSATIONS["store"] = None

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

    def test_health_ready_and_metrics(self):
        status, headers, body = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn("Content-Security-Policy", headers)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        payload = json.loads(body)
        self.assertEqual(payload["status"], "ok")

        status, _, body = self.request("GET", "/api/ready")
        self.assertEqual(status, 503)
        self.assertFalse(json.loads(body)["ready"])

        server._STATE["engine"] = FakeEngine()
        server._STATE["index"] = FakeIndex()
        status, _, body = self.request("GET", "/api/ready")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ready"])

        status, headers, body = self.request("GET", "/api/metrics")
        self.assertEqual(status, 200)
        self.assertIn("nexus_http_requests_total", body.decode())
        self.assertIn("text/plain", headers["Content-Type"])

    def test_static_cache_and_gzip(self):
        status, headers, body = self.request("GET", "/app.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        etag = headers["ETag"]
        self.assertIn("Accept-Encoding", headers.get("Vary", ""))
        self.assertIn("javascript", headers["Content-Type"])
        status, headers, _ = self.request("GET", "/app.js", headers={"If-None-Match": etag})
        self.assertEqual(status, 304)
        status, headers, body = self.request("GET", "/favicon.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg", headers["Content-Type"])

    def test_status_reports_local_model_probe(self):
        status, _, body = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        payload = json.loads(body) if isinstance(body, (bytes, str)) else body
        self.assertIn("local_model", payload)
        self.assertIn("reachable", payload["local_model"])

    def test_service_worker_and_manifest_are_served(self):
        status, headers, _ = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("manifest+json", headers["Content-Type"])
        status, headers, body = self.request("GET", "/sw.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertIn("Cache-Control", headers)
        status, headers, _ = self.request("GET", "/icon-192.png")
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])

    def test_unknown_path_is_404(self):
        status, _, body = self.request("GET", "/no-existe")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_chat_validation(self):
        for payload in ({"message": ""}, {"message": "x" * 9000}, {"message": "hola", "k": 99},
                        {"message": "hola", "history": [{"role": "system", "content": "x"}]}):
            with self.subTest(payload=str(payload)[:60]):
                status, _, body = self.request("POST", "/api/chat", payload)
                self.assertEqual(status, 400)

    def test_api_engine_requires_token(self):
        class ApiEngine(FakeEngine):
            kind = "api"
        original_engine = server._STATE["engine"]
        original_boot = server.boot
        try:
            server._STATE["engine"] = ApiEngine()
            server._STATE["public"] = True
            server.boot = lambda *a, **k: None
            with patch.dict(os.environ, {"NEXUS_API_TOKEN": ""}, clear=False):
                status, _, body = self.request("POST", "/api/chat", {"message": "hola"})
                self.assertEqual(status, 503)
            with patch.dict(os.environ, {"NEXUS_API_TOKEN": "secreto"}):
                status, _, body = self.request("POST", "/api/chat", {"message": "hola"})
                self.assertEqual(status, 401)
        finally:
            server._STATE["engine"] = original_engine
            server.boot = original_boot

    def test_config_requires_admin_when_token_configured(self):
        with patch.dict(os.environ, {"NEXUS_ADMIN_TOKEN": "secreto"}):
            status, _, _ = self.request("GET", "/api/config")
            self.assertEqual(status, 403)
            status, _, body = self.request("GET", "/api/config",
                                           headers={"X-Nexus-Admin-Token": "secreto"})
            self.assertEqual(status, 200)
            self.assertIn("providers", json.loads(body))

    def test_documents_upload_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"NEXUS_ADMIN_TOKEN": "secreto"}), \
             patch.object(ingest, "UPLOADS", Path(tmp)), \
             patch("rag.get_index", return_value=FakeIndex(7)), \
             patch("rag.invalidate", return_value=FakeIndex(9)):
            status, _, body = self.request("POST", "/api/docs",
                                           {"name": "nota.txt", "text": "contenido de prueba suficientemente largo"},
                                           {"X-Nexus-Admin-Token": "secreto"})
            self.assertEqual(status, 201)
            self.assertEqual(json.loads(body)["docs_indexed"], 7)
            status, _, body = self.request("POST", "/api/docs/delete", {"name": "nota.txt"},
                                           {"X-Nexus-Admin-Token": "secreto"})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["docs_indexed"], 9)
            status, _, body = self.request("POST", "/api/docs/delete", {"name": "no-existe.txt"},
                                           {"X-Nexus-Admin-Token": "secreto"})
            self.assertEqual(status, 400)

    def test_documents_require_admin(self):
        status, _, _ = self.request("POST", "/api/docs",
                                    {"name": "a.txt", "text": "contenido suficientemente largo"})
        self.assertEqual(status, 403)

    def test_memory_api_isolated_by_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {"agent": {"memory_db": str(Path(tmp) / "memory.sqlite"), "max_facts": 10}}
            server._STATE["cfg"] = cfg
            status, _, body = self.request("POST", "/api/memory/forget", {"key": None})
            self.assertEqual(status, 200)
            status, _, body = self.request("GET", "/api/memory")
            self.assertEqual(status, 200)
            payload = json.loads(body)
            self.assertEqual(payload["facts"], [])
            self.assertIn("identity", payload)

    def test_users_api_never_returns_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "users.json"
            owner_token = auth.add_user(path, "owner", "admin")
            owner = {"Authorization": "Bearer " + owner_token}
            with patch.dict(os.environ, {"NEXUS_AUTH_FILE": str(path)}):
                status, _, body = self.request(
                    "POST", "/api/users", {"action": "add", "name": "ana", "role": "user"}, owner)
                self.assertEqual(status, 200)
                token = json.loads(body)["token"]
                self.assertTrue(token)
                status, _, body = self.request("GET", "/api/users", headers=owner)
                payload = json.loads(body)
                self.assertEqual(sorted(user["name"] for user in payload["users"]),
                                 ["ana", "owner"])
                self.assertNotIn(token, body.decode())
                self.assertNotIn("sha256", body.decode())
                status, _, _ = self.request(
                    "POST", "/api/users", {"action": "revoke", "name": "ana"}, owner)
                self.assertEqual(status, 200)
                self.assertEqual([user["name"] for user in auth.load_users(path)], ["owner"])

    def test_conversations_are_optional_and_scoped(self):
        status, _, body = self.request("GET", "/api/conversations")
        self.assertEqual(status, 503)
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "conv.sqlite")
            with patch.dict(os.environ, {"NEXUS_CONVERSATION_DB": db}):
                server._CONVERSATIONS["store"] = None
                store_obj = server._conversation_store()
                store_obj.add("anon:127.0.0.1", "c1", "user", "hola")
                store_obj.add("anon:127.0.0.1", "c1", "assistant", "buenas")
                status, _, body = self.request("GET", "/api/conversations")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["conversations"][0]["id"], "c1")
                status, _, body = self.request("GET", "/api/conversations/c1")
                self.assertEqual(len(json.loads(body)["messages"]), 2)
                status, headers, body = self.request("GET", "/api/conversations/c1?format=md")
                self.assertEqual(status, 200)
                self.assertIn("text/markdown", headers["Content-Type"])
                self.assertIn(b"**Usuario**", body)
                status, _, _ = self.request("DELETE", "/api/conversations/c1")
                self.assertEqual(status, 200)

    def test_task_cancel_requires_admin(self):
        status, _, _ = self.request("POST", "/api/tasks/cancel", {"task": "eval"})
        self.assertEqual(status, 403)
        with patch.dict(os.environ, {"NEXUS_ADMIN_TOKEN": "secreto"}):
            status, _, body = self.request("POST", "/api/tasks/cancel", {"task": "nada"},
                                           {"X-Nexus-Admin-Token": "secreto"})
            self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
