import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "scripts"))
import backup
import loadtest
import restore


class ProviderConfigTests(unittest.TestCase):
    def test_env_file_loader_parses_without_overriding(self):
        sys.path.insert(0, str(ROOT / "nexus" / "src"))
        import server
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("# comentario\nGEMINI_API_KEY=\"clave-de-prueba\"\n\nSIN_VALOR\n",
                            encoding="utf-8")
            os.environ.pop("GEMINI_API_KEY", None)
            server.load_env_file(str(path))
            self.assertEqual(os.environ.get("GEMINI_API_KEY"), "clave-de-prueba")
            os.environ["GEMINI_API_KEY"] = "otra"
            server.load_env_file(str(path))
            self.assertEqual(os.environ.get("GEMINI_API_KEY"), "otra")
            os.environ.pop("GEMINI_API_KEY", None)

    def test_missing_env_file_is_ignored(self):
        import server
        with TemporaryDirectory() as tmp:
            server.load_env_file(str(Path(tmp) / "no-existe.env"))

    def test_provider_script_is_valid_and_writes_env(self):
        path = ROOT / "nexus" / "scripts" / "set_provider.sh"
        result = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = path.read_text(encoding="utf-8")
        for marker in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                       "chmod 600", "nexus/.env"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


class IntegrationAssetsTests(unittest.TestCase):
    def test_example_client_exists_and_streams(self):
        path = ROOT / "nexus" / "examples" / "cliente_sabado.py"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        for marker in ("/v1/chat/completions", "stream", "X-Nexus-Api-Token", "[DONE]",
                       'model="sabado"'):
            self.assertIn(marker, text)

    def test_integration_docs_cover_the_three_paths(self):
        text = (ROOT / "nexus" / "docs" / "INTEGRACION.md").read_text(encoding="utf-8")
        for marker in ("/v1/chat/completions", "mcp_server.py", "allow_tools",
                       "NEXUS_API_TOKEN", "KRONOS_MCP", "No verificado", "alias",
                       "motores simulados"):
            self.assertIn(marker, text)

class CiDockerTests(unittest.TestCase):
    def test_container_binds_publicly_but_publishes_on_loopback(self):
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("NEXUS_HOST=0.0.0.0", workflow)
        self.assertIn("NEXUS_ALLOW_PUBLIC=1", workflow)
        self.assertIn("-p 127.0.0.1:8080:8080", workflow)

    def test_no_conditionally_skipped_jobs_in_ci(self):
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("Modelo PyTorch", workflow)
        self.assertNotIn("if: github.event_name", workflow)
        nightly = (ROOT / ".github" / "workflows" / "nightly.yml").read_text(encoding="utf-8")
        self.assertIn("schedule", nightly)
        self.assertIn("bench.py", nightly)

class InstallScriptsTests(unittest.TestCase):
    def test_install_and_serve_scripts_are_valid_bash(self):
        for name in ("install_termux.sh", "install_home.sh", "serve_termux.sh",
                     "test_engine.sh",
                     "set_provider.sh", "verify_termux.sh"):
            with self.subTest(script=name):
                path = ROOT / "nexus" / "scripts" / name
                self.assertTrue(path.is_file())
                result = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_install_script_covers_the_device_steps(self):
        text = (ROOT / "nexus" / "scripts" / "install_termux.sh").read_text(encoding="utf-8")
        for marker in ("pkg install", "termux-api", "--system-site-packages", "sha256sum -c modelo.npz.sha256",
                       "unittest discover", "mini-train"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_termux_server_uses_the_lightweight_root_venv(self):
        requirements = (ROOT / "nexus" / "requirements-termux.txt").read_text(encoding="utf-8")
        self.assertIn("Flask==", requirements)
        install = (ROOT / "nexus" / "scripts" / "install_termux.sh").read_text(encoding="utf-8")
        self.assertIn("pip install --quiet -r nexus/requirements-termux.txt", install)
        run = (ROOT / "nexus" / "run.sh").read_text(encoding="utf-8")
        self.assertIn('VENV="$REPO_ROOT/.venv"', run)
        serve = run.split("  serve)\n", 1)[1].split("  eval)\n", 1)[0]
        self.assertIn("need_base_deps", serve)
        self.assertNotIn("need_all", serve)
        result = subprocess.run(["bash", "-n", str(ROOT / "nexus" / "run.sh")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_serve_script_stops_previous_and_waits_for_health(self):
        text = (ROOT / "nexus" / "scripts" / "serve_termux.sh").read_text(encoding="utf-8")
        for marker in ("--stop", "--status", "--fg", "--no-open", "--open-only", "--dev", "NEXUS_LOG_CONSOLE",
                       "set_local_model.sh", "8081", "termux-open-url",
                       "termux-wake-lock", "disown",
                       "/api/health", "server.pid", "127.0.0.1:$PORT"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_dev_mode_shows_backend_logs(self):
        text = (ROOT / "nexus" / "scripts" / "serve_termux.sh").read_text(encoding="utf-8")
        self.assertIn('"--dev"', text)
        self.assertIn("NEXUS_LOG_CONSOLE=1", text)

    def test_local_model_start_mode_never_downloads(self):
        text = (ROOT / "nexus" / "scripts" / "set_local_model.sh").read_text(encoding="utf-8")
        self.assertIn('"--start"', text)
        self.assertIn('START_ONLY', text)
        self.assertIn('if [ "$START_ONLY" = "0" ]', text)

    def test_engine_checker_gives_a_verdict(self):
        text = (ROOT / "nexus" / "scripts" / "test_engine.sh").read_text(encoding="utf-8")
        for marker in ("/api/status", "/api/chat", "VEREDICTO", "local_model",
                       "serve_termux.sh", "reachable"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_home_installer_creates_shortcut_and_boot(self):
        text = (ROOT / "nexus" / "scripts" / "install_home.sh").read_text(encoding="utf-8")
        for marker in (".shortcuts", ".termux/boot", "--open-only", "--no-open",
                       "termux-wake-lock", "Termux:Widget", "Termux:Boot", "Instalar aplicación"):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_install_docs_exist_for_three_paths(self):
        doc = (ROOT / "nexus" / "docs" / "INSTALL.md").read_text(encoding="utf-8")
        for marker in ("Termux", "Linux", "Docker", "verify_termux.sh"):
            with self.subTest(marker=marker):
                self.assertIn(marker, doc)


class OpsScriptsTests(unittest.TestCase):
    def make_state(self, root: Path):
        (root / "nexus" / "docs" / "uploads").mkdir(parents=True)
        (root / "nexus" / "models").mkdir(parents=True)
        (root / "nexus" / "config.json").write_text('{"server": {}}', encoding="utf-8")
        (root / "nexus" / "docs" / "uploads" / "nota.txt").write_text("hola", encoding="utf-8")
        (root / ".nexus_memory.sqlite").write_bytes(b"SQLite format 3\x00")
        (root / "nexus" / "models" / "manifest.json").write_text('{"weights": "x"}', encoding="utf-8")
        (root / "nexus" / "models" / "nexus-1.pt").write_bytes(b"PESOS")

    def test_backup_and_restore_roundtrip(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp) / "repo"
            work.mkdir()
            self.make_state(work)
            out = Path(tmp) / "backups"
            with redirect_stdout(io.StringIO()) as log:
                self.assertEqual(backup.main(["--root", str(work), "--out", str(out)]), 0)
            self.assertIn("backup", log.getvalue())
            archives = list(out.glob("nexus-backup-*.tar.gz"))
            self.assertEqual(len(archives), 1)
            with tarfile.open(archives[0], "r:gz") as tar:
                names = tar.getnames()
            self.assertIn("nexus/config.json", names)
            self.assertIn("backup.json", names)
            self.assertNotIn("nexus/models/nexus-1.pt", names)

            destination = Path(tmp) / "restored"
            destination.mkdir()
            self.assertEqual(restore.main([str(archives[0]), "--into", str(destination)]), 0)
            self.assertEqual((destination / "nexus" / "config.json").read_text(encoding="utf-8"),
                             '{"server": {}}')
            self.assertEqual((destination / ".nexus_memory.sqlite").read_bytes(),
                             b"SQLite format 3\x00")
            self.assertEqual(restore.main([str(archives[0]), "--into", str(destination)]), 2)

    def test_backup_includes_weights_on_request(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp) / "repo"
            work.mkdir()
            self.make_state(work)
            with redirect_stdout(io.StringIO()):
                backup.main(["--root", str(work), "--out", str(Path(tmp) / "b"), "--with-models"])
            archive = next((Path(tmp) / "b").glob("nexus-backup-*.tar.gz"))
            with tarfile.open(archive, "r:gz") as tar:
                self.assertIn("nexus/models/nexus-1.pt", tar.getnames())

    def test_backup_prunes_old_archives(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "b"
            out.mkdir()
            for index in range(4):
                old = out / f"nexus-backup-2026010{index}-000000.tar.gz"
                old.write_bytes(b"x")
            import os
            import time
            for index in range(4):
                stamp = time.time() - (10 - index)
                os.utime(out / f"nexus-backup-2026010{index}-000000.tar.gz", (stamp, stamp))
            removed = backup.prune(out, 2)
            self.assertEqual(len(removed), 2)
            self.assertEqual(len(list(out.glob("nexus-backup-*.tar.gz"))), 2)

    def test_restore_rejects_path_traversal(self):
        with TemporaryDirectory() as tmp:
            evil = Path(tmp) / "evil.tar.gz"
            with tarfile.open(evil, "w:gz") as tar:
                info = tarfile.TarInfo("../escape.txt")
                info.size = 3
                tar.addfile(info, io.BytesIO(b"bad"))
            destination = Path(tmp) / "dest"
            destination.mkdir()
            self.assertEqual(restore.main([str(evil), "--into", str(destination)]), 1)
            self.assertFalse((Path(tmp) / "escape.txt").exists())

    def test_dry_runs_do_not_write(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp) / "repo"
            work.mkdir()
            self.make_state(work)
            out = Path(tmp) / "b"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(backup.main(["--root", str(work), "--out", str(out), "--dry-run"]), 0)
            self.assertFalse(out.exists())

    def test_loadtest_reports_latencies(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                payload = json.dumps({"status": "ok"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with redirect_stdout(io.StringIO()) as log:
                code = loadtest.main(["--url", f"http://127.0.0.1:{server.server_port}",
                                      "--requests", "6", "--concurrency", "3"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
        summary = json.loads(log.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(summary["ok"], 6)
        self.assertEqual(summary["errors"], 0)
        self.assertIsNotNone(summary["p95"])

    def test_bench_never_fails_without_model(self):
        import bench
        with redirect_stdout(io.StringIO()) as log:
            code = bench.main(["--json"])
        payload = json.loads(log.getvalue())
        if payload["status"] == "unavailable":
            # Un fallo de programa (API mal usada) no debe disfrazarse de "sin torch".
            with redirect_stdout(io.StringIO()) as retry:
                code = bench.main(["--json"])
            payload = json.loads(retry.getvalue())
        self.assertEqual(code, 0)
        self.assertIn(payload["status"], {"ok", "unavailable"})
        self.assertIn("rss_kb", payload)
        reason = payload.get("reason", "")
        for bug in ("load()", "not defined", "unexpected keyword", "takes"):
            self.assertNotIn(bug, reason)

    def test_bench_resolves_the_deployment_config(self):
        import bench
        path = bench.config_path()
        self.assertTrue(path.is_file(), path)
        self.assertEqual(path.name, "config.json")


if __name__ == "__main__":
    unittest.main()
