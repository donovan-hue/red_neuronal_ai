import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import ingest
import store
import tools


class ConversationStoreTests(unittest.TestCase):
    def test_round_trip_export_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = store.ConversationStore(str(Path(tmp) / "c.sqlite"))
            try:
                db.add("ana", "c1", "user", "hola")
                db.add("ana", "c1", "assistant", "buenas")
                db.add("beto", "c2", "user", "privado")
                self.assertEqual([c["id"] for c in db.conversations("ana")], ["c1"])
                self.assertEqual(len(db.messages("ana", "c1")), 2)
                markdown = db.export_markdown("ana", "c1")
                self.assertIn("**Usuario**", markdown)
                self.assertIn("**Sábado**", markdown)
                self.assertIn("buenas", markdown)
                self.assertNotIn("privado", markdown)
                self.assertEqual(db.delete("ana", "c1"), 2)
                self.assertEqual(db.messages("ana", "c1"), [])
            finally:
                db.close()

    def test_rejects_invalid_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = store.ConversationStore(str(Path(tmp) / "c.sqlite"))
            try:
                with self.assertRaises(ValueError):
                    db.add("ana", "c1", "system", "x")
            finally:
                db.close()


class AuditAndMetricsTests(unittest.TestCase):
    def test_audit_rotates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            log = store.AuditLog(path, max_bytes=200)
            for index in range(20):
                log.write("event", index=index)
            self.assertTrue(path.is_file())
            self.assertTrue(Path(str(path) + ".1").is_file())

    def test_metrics_render_prometheus(self):
        metrics = store.Metrics()
        metrics.inc("nexus_requests_total", 2, code="200")
        metrics.gauge("active_chats", 1)
        text = metrics.render()
        self.assertIn('nexus_requests_total{code="200"} 2', text)
        self.assertIn("active_chats 1", text)


class MemoryIsolationTests(unittest.TestCase):
    def test_identity_ttl_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "memory.sqlite")
            ana = tools.Memory(path, identity="ana", max_facts=2)
            beto = tools.Memory(path, identity="beto")
            try:
                ana.remember("color", "azul")
                ana.remember("ciudad", "Tlaquepaque")
                ana.remember("extra", "tercero")
                self.assertEqual(len(ana.facts()), 2)          # límite por identidad
                self.assertIn("(sin hechos", beto.recall("color"))
                self.assertEqual(ana.forget("extra"), 1)
                self.assertNotIn("tercero", ana.recall("extra"))
            finally:
                ana.close()
                beto.close()

    def test_ttl_expires_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = tools.Memory(str(Path(tmp) / "m.sqlite"), identity="ana", ttl_days=-1)
            try:
                memory.remember("clave", "valor")
                self.assertNotIn("valor", memory.recall("clave"))
                self.assertEqual(memory.facts(), [])
            finally:
                memory.close()

    def test_tool_errors_hide_paths(self):
        registry = {"boom": {"fn": lambda **_: (_ for _ in ()).throw(
            OSError("fallo en /home/usuario/privado/archivo.txt")),
            "args": {}, "desc": "x"}}
        message = tools.call_tool(registry, "boom", {})
        self.assertIn("OSError", message)
        self.assertNotIn("/home/usuario/privado", message)


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.uploads = Path(self.tmp.name) / "uploads"
        self.patch = patch.object(ingest, "UPLOADS", self.uploads)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_saves_text_and_html(self):
        info = ingest.save("nota.txt", text="contenido de prueba suficientemente largo")
        self.assertEqual(info["name"], "nota.txt")
        self.assertTrue((self.uploads / "nota.txt").is_file())
        html = ingest.save("pagina.html", text="<p>Hola <b>mundo</b></p> texto largo")
        self.assertEqual(html["chars"], len("Hola mundo texto largo"))

    def test_rejects_traversal_and_bad_extensions(self):
        for name in ("../evil.txt", "a/b.txt", ".hidden.txt", "script.exe"):
            with self.subTest(name=name):
                with self.assertRaises(ingest.IngestError):
                    ingest.save(name, text="x" * 50)

    def test_limits_size(self):
        with self.assertRaises(ingest.IngestError):
            ingest.save("grande.txt", text="x" * (ingest.MAX_BYTES + 10))

    def test_delete(self):
        ingest.save("borrar.txt", text="contenido suficientemente largo para indexar")
        self.assertEqual(ingest.delete("borrar.txt")["deleted"], "borrar.txt")
        with self.assertRaises(ingest.IngestError):
            ingest.delete("borrar.txt")


if __name__ == "__main__":
    unittest.main()
