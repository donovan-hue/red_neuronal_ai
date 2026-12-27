import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
sys.path.insert(0, str(ROOT / "nexus" / "scripts"))

import agent as agent_module
import auth
import backup
import engine
import limits
import mcp
import rag
import server
import tools
from store import AuditLog, ConversationStore


def agent_cfg(tools_allowed=None):
    return {
        "agent": {
            "memory_db": "",
            "max_steps": 2,
            "temperature": 0.2,
            "max_tokens": 80,
            "compact_prompt": True,
            "trajectory_exemplars": 0,
            "verify": False,
            "reflect": False,
            "guard": False,
            "self_consistency": 1,
            "max_seconds": 5,
            "tools": tools_allowed,
        },
        "rag": {"top_k": 4},
    }


class FakeStreamEngine:
    kind = "api"

    def __init__(self, chunks=(), error=None):
        self.chunks = list(chunks)
        self.error = error
        self.complete = Mock(return_value="FALLBACK")

    def stream(self, *_args, **_kwargs):
        for chunk in self.chunks:
            yield chunk
        if self.error is not None:
            raise self.error

    def choice(self, *_args):
        return []

    def info(self):
        return {"kind": "fake"}


class StreamingRegressionTests(unittest.TestCase):
    def make_agent(self, engine):
        return agent_module.Agent(agent_cfg(), engine, memory=tools.Memory(":memory:"))

    def test_final_answer_can_arrive_in_multiple_chunks(self):
        engine = FakeStreamEngine(["Respuesta final: H", "ola"])
        agent = self.make_agent(engine)
        emitted = []
        try:
            result = agent.solve("Hola", k=1, on_token=emitted.append)
        finally:
            agent.memory.close()
        self.assertEqual("".join(emitted), "Hola")
        self.assertEqual(result["answer"], "Hola")

    def test_stream_error_never_appends_a_fallback_answer(self):
        engine = FakeStreamEngine(["Respuesta final: A"], RuntimeError("stream failed"))
        agent = self.make_agent(engine)
        emitted = []
        try:
            with self.assertRaises(agent_module.StreamGenerationError):
                agent.solve("Hola", k=1, on_token=emitted.append)
        finally:
            agent.memory.close()
        self.assertEqual("".join(emitted), "A")
        engine.complete.assert_not_called()


class AllowlistRegressionTests(unittest.TestCase):
    def test_empty_and_invalid_agent_allowlists_expose_nothing(self):
        for allowed in ([], ["not-a-tool"]):
            with self.subTest(allowed=allowed):
                agent = agent_module.Agent(
                    agent_cfg(allowed), FakeStreamEngine(), memory=tools.Memory(":memory:"))
                try:
                    self.assertEqual(agent.registry, {})
                finally:
                    agent.memory.close()
        self.assertEqual(tools.build_registry({}, allow=[]), {})

    def test_attach_without_allowlist_does_not_register_mcp_tools(self):
        fixture = ROOT / "tests" / "fixtures" / "mcp_echo.py"
        registry = tools.build_registry({}, allow=[])
        cfg = {"mcp": {"enabled": True, "servers": {"test": {
            "command": sys.executable, "args": [str(fixture)], "timeout": 15,
        }}}}
        clients = mcp.attach(registry, cfg)
        try:
            self.assertEqual(clients[0].tools, [])
            self.assertEqual(registry, {})
        finally:
            for client in clients:
                client.close()

    def test_allowlist_rejects_a_string_instead_of_iterating_characters(self):
        with self.assertRaises(ValueError):
            mcp.MCPClient("unused", allow_tools="calc")


class PersistenceRegressionTests(unittest.TestCase):
    def test_same_conversation_id_cannot_prune_another_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = ConversationStore(str(Path(tmp) / "conversations.sqlite"))
            try:
                db.add("ana", "shared", "user", "privado de Ana")
                db.add("beto", "shared", "user", "privado de Beto")
                db.add("ana", "shared", "assistant", "respuesta de Ana")
                self.assertEqual(db.messages("beto", "shared")[0]["content"], "privado de Beto")
                self.assertEqual(db.delete("ana", "shared"), 2)
                self.assertEqual(len(db.messages("beto", "shared")), 1)
                self.assertEqual((Path(tmp) / "conversations.sqlite").stat().st_mode & 0o777, 0o600)
            finally:
                db.close()

    def test_memory_prune_and_file_mode_are_identity_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            ana = tools.Memory(str(path), identity="ana", ttl_days=-1)
            beto = tools.Memory(str(path), identity="beto")
            try:
                ana.remember("privado", "Ana")
                beto.remember("compartido", "Beto")
                self.assertIn("Beto", beto.recall("compartido"))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            finally:
                ana.close()
                beto.close()

    def test_audit_rotation_and_rate_database_are_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audit_path = root / "audit.jsonl"
            audit = AuditLog(audit_path, max_bytes=1)
            self.assertTrue(audit.write("first", value="privado"))
            self.assertTrue(audit.write("second", value="privado"))
            self.assertEqual(audit_path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(audit_path) + ".1").stat().st_mode & 0o777, 0o600)
            rate_path = root / "rate.sqlite"
            self.assertTrue(limits.allow_request(rate_path, "ana", 2, now=100))
            self.assertEqual(rate_path.stat().st_mode & 0o777, 0o600)

    def test_cloned_agent_and_memory_are_closed_together(self):
        handler = SimpleNamespace(client_address=("test", 1), principal={})
        shared = SimpleNamespace(cfg=agent_cfg(), engine=FakeStreamEngine(), index=None)
        clone = Mock()
        memory = Mock()
        with patch.object(agent_module, "Agent", return_value=clone), \
             patch.object(agent_module.T, "Memory", return_value=memory):
            cloned, cloned_memory = server._isolated_agent(handler, shared)
        self.assertIs(cloned, clone)
        self.assertIs(cloned_memory, memory)
        server._close_request_resources(cloned, cloned_memory)
        clone.close.assert_called_once_with()
        memory.c.close.assert_called_once_with()

    def test_failed_clone_closes_the_new_memory(self):
        handler = SimpleNamespace(client_address=("test", 1), principal={})
        shared = SimpleNamespace(cfg=agent_cfg(), engine=FakeStreamEngine(), index=None)
        memory = Mock()
        with patch.object(agent_module, "Agent", side_effect=RuntimeError("boom")), \
             patch.object(agent_module.T, "Memory", return_value=memory):
            with self.assertRaises(RuntimeError):
                server._isolated_agent(handler, shared)
        memory.close.assert_called_once_with()


class RagRegressionTests(unittest.TestCase):
    def cfg(self):
        return {"data": {"dir": "data"}, "rag": {
            "index": "models/index.gz", "chunk_chars": 100, "overlap": 0,
            "top_k": 4, "mode": "hybrid",
        }}

    def test_pdf_is_extracted_and_part_of_the_fingerprint(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(rag, "ROOT", tmp):
            uploads = Path(tmp) / "docs" / "uploads"
            uploads.mkdir(parents=True)
            pdf = uploads / "doc.pdf"
            pdf.write_bytes(b"%PDF-fake-one")
            rag._CACHE.clear()
            with patch("ingest.extract_text", return_value="texto extraído del PDF con suficiente longitud"):
                first = rag.Index(self.cfg(), rebuild=True)
                self.assertTrue(any("extraído" in doc["text"] for doc in first.docs))
                fingerprint = first.fingerprint
                pdf.write_bytes(b"%PDF-fake-two")
                second = rag.get_index(self.cfg())
            self.assertEqual(first.fingerprint, fingerprint)
            self.assertNotEqual(second.fingerprint, fingerprint)
            rag._CACHE.clear()

    def test_index_save_permission_error_keeps_in_memory_index(self):
        index = object.__new__(rag.Index)
        index.path = "/tmp/index.gz"
        index.fingerprint = "fingerprint"
        index.bm = rag.BM25([])
        with patch("rag.tempfile.mkstemp", side_effect=PermissionError("read only")):
            self.assertFalse(index.save())


class TaskRegressionTests(unittest.TestCase):
    def setUp(self):
        with server._TASK_LOCK:
            self.saved_tasks = dict(server._TASKS)
            self.saved_cancel = dict(server._TASK_CANCEL)
            self.saved_results = {k: dict(v) for k, v in server._TASK_RESULTS.items()}
        self.saved_proc = dict(server._PROC)
        server._PROC.clear()
        with server._TASK_LOCK:
            for name in server._TASKS:
                server._TASKS[name] = False
                server._TASK_CANCEL[name] = False
                server._TASK_RESULTS[name] = {"state": "idle"}

    def tearDown(self):
        with server._TASK_LOCK:
            server._TASKS.update(self.saved_tasks)
            server._TASK_CANCEL.update(self.saved_cancel)
            server._TASK_RESULTS.clear()
            server._TASK_RESULTS.update(self.saved_results)
        server._PROC.clear()
        server._PROC.update(self.saved_proc)

    def test_cancel_before_process_creation_does_not_spawn(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ROOT", Path(tmp)):
            with server._TASK_LOCK:
                server._TASKS["eval"] = True
                server._TASK_CANCEL["eval"] = True
                server._TASK_RESULTS["eval"] = {"state": "running"}
            with patch.object(server.subprocess, "Popen") as popen:
                server._run_task("eval", None)
            popen.assert_not_called()
        self.assertEqual(server._TASK_RESULTS["eval"]["state"], "cancelled")

    def test_failed_termination_is_not_reported_as_cancelled(self):
        with server._TASK_LOCK:
            server._TASKS["eval"] = True
            server._TASK_CANCEL["eval"] = False
            server._TASK_RESULTS["eval"] = {"state": "running"}
        process = Mock()
        server._PROC["eval"] = process
        with patch.object(server, "_terminate", return_value=False):
            self.assertFalse(server._cancel_task("eval"))
        self.assertFalse(server._TASK_CANCEL["eval"])
        self.assertEqual(server._TASK_RESULTS["eval"]["state"], "running")

    def test_task_state_uses_private_unique_atomic_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ROOT", Path(tmp)), \
             patch.object(server, "_TASK_RESULTS", {"eval": {"state": "running"}}):
            server._save_task_state()
            first = server._task_state_path()
            server._save_task_state()
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(first.read_text(encoding="utf-8"))["eval"]["state"], "running")
            self.assertEqual(list(first.parent.glob(".tasks-*")), [])


class BackupRegressionTests(unittest.TestCase):
    def test_active_state_files_are_collected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = [
                "nexus/models/memory.sqlite",
                "nexus/data/tokens/manifest.json",
                "nexus/runs/audit.jsonl",
                "nexus/runs/tasks.json",
            ]
            for relative in expected:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"state")
            names = {str(path.relative_to(root)) for path in backup.collect(root, False)}
            self.assertTrue(set(expected).issubset(names))

    def test_collect_includes_custom_state_path_inside_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            custom = root / "state" / "custom.sqlite"
            custom.parent.mkdir()
            custom.write_bytes(b"private")
            env = {name: "" for name in backup.STATE_ENV_VARS}
            env["NEXUS_MEMORY_DB"] = str(custom)
            with patch.dict(os.environ, env, clear=False):
                names = {str(path.relative_to(root)) for path in backup.collect(root, False)}
            self.assertIn("state/custom.sqlite", names)

    def test_collect_rejects_external_state_path_instead_of_omitting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            external = Path(tmp) / "external.sqlite"
            external.write_bytes(b"private")
            env = {name: "" for name in backup.STATE_ENV_VARS}
            env["NEXUS_MEMORY_DB"] = str(external)
            with patch.dict(os.environ, env, clear=False):
                with self.assertRaises(backup.BackupError):
                    backup.collect(root, False)


class EngineRegressionTests(unittest.TestCase):
    def make_api(self, stream_context):
        api = object.__new__(engine.APIEngine)
        api.name = "openai"
        api.p = {"kind": "openai", "model": "test", "base_url": "https://example.invalid"}
        api.key = ""
        api.timeout = 1
        api.httpx = SimpleNamespace(HTTPError=__import__("httpx").HTTPError,
                                    stream=lambda *args, **kwargs: stream_context)
        api.complete = Mock(return_value="FALLBACK")
        return api

    def test_provider_stream_does_not_fallback_after_partial_output(self):
        class Response:
            status_code = 200

            def iter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"A"}}]}'
                raise engine.ProviderError("stream failed")

        class Context:
            def __enter__(self):
                return Response()

            def __exit__(self, *_args):
                return False

        api = self.make_api(Context())
        with patch.object(api, "_reserve_budget") as reserve:
            chunks = []
            with self.assertRaises(engine.ProviderError):
                for chunk in api.stream("hola", messages=[{"role": "user", "content": "hola"}]):
                    chunks.append(chunk)
        self.assertEqual(chunks, ["A"])
        api.complete.assert_not_called()
        reserve.assert_called_once()

    def test_strict_router_does_not_silently_choose_local(self):
        local = SimpleNamespace(kind="local", complete=lambda *_a, **_k: "local")
        router = engine.RouterEngine({"routing": {"default": "openai"}}, {"local": local}, strict=True)
        with self.assertRaises(RuntimeError):
            router.complete("hola")


class ServerRegressionTests(unittest.TestCase):
    def test_openai_chat_uses_the_same_busy_slot(self):
        class Handler:
            headers = {}
            client_address = ("test", 1)

            def _openai_error(self, code, message, kind):
                self.status = code
                self.kind = kind

        handler = Handler()
        semaphore = __import__("threading").BoundedSemaphore(1)
        semaphore.acquire()
        old_engine = server._STATE.get("engine")
        try:
            server._STATE["engine"] = None
            with patch.object(server, "boot", return_value=None), \
                 patch.object(server, "_CHAT_SLOTS", semaphore), \
                 patch.object(server.harness, "answer") as answer:
                server.Handler.openai_chat(handler, {"messages": [{"role": "user", "content": "hola"}]})
            self.assertEqual(handler.status, 503)
            answer.assert_not_called()
        finally:
            server._STATE["engine"] = old_engine
            semaphore.release()

    def test_config_requires_admin_role_with_user_auth_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            users = Path(tmp) / "users.json"
            user_token = auth.add_user(users, "usuario", "user")
            admin_token = auth.add_user(users, "administrador", "admin")
            httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            old_state = dict(server._STATE)
            thread.start()
            try:
                with patch.dict(os.environ, {"NEXUS_AUTH_FILE": str(users)}):
                    for token, expected in ((user_token, 403), (admin_token, 200)):
                        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
                        conn.request("GET", "/api/config", headers={"Authorization": "Bearer " + token})
                        response = conn.getresponse()
                        response.read()
                        self.assertEqual(response.status, expected)
                        conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join()
                server._STATE.clear()
                server._STATE.update(old_state)

    def test_config_response_removes_mcp_secrets(self):
        cfg = {"mcp": {"servers": {"k": {
            "command": "python", "args": ["--token", "valor-secreto"],
            "env": {"API_KEY": "valor-secreto"},
        }}}}
        public = server._config_for_response(cfg)
        serialized = json.dumps(public)
        self.assertNotIn("valor-secreto", serialized)
        self.assertNotIn("env", public["mcp"]["servers"]["k"])

    def test_public_probes_and_private_status_with_auth_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            users = Path(tmp) / "users.json"
            auth.add_user(users, "owner", "admin")
            httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            old_state = dict(server._STATE)
            server._STATE.update(engine=None, index=None, err=None)
            thread.start()
            try:
                with patch.dict(os.environ, {"NEXUS_AUTH_FILE": str(users)}):
                    for path, expected in (("/api/health", 200), ("/api/ready", 503),
                                           ("/api/metrics", 200), ("/api/openapi.yaml", 200),
                                           ("/api/status", 401)):
                        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
                        conn.request("GET", path)
                        response = conn.getresponse()
                        response.read()
                        self.assertEqual(response.status, expected, path)
                        conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join()
                server._STATE.update(old_state)


if __name__ == "__main__":
    unittest.main()
