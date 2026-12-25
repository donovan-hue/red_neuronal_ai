import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
sys.path.insert(0, str(ROOT))
import auth  # noqa: E402
import server  # noqa: E402

import api  # noqa: E402
import nexus_single  # noqa: E402


class PublicExposureTests(unittest.TestCase):
    def test_server_defaults_to_loopback(self):
        host, port = server.server_address({"server": {"host": "127.0.0.1", "port": 8080}})
        self.assertEqual(host, "127.0.0.1")
        self.assertEqual(port, 8080)

    def test_server_refuses_public_bind_without_opt_in(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEXUS_ALLOW_PUBLIC", None)
            os.environ.pop("NEXUS_HOST", None)
            os.environ.pop("NEXUS_PRIVATE_MODE", None)
            with self.assertRaises(RuntimeError):
                server.server_address({"server": {"host": "0.0.0.0", "port": 8080}})
            with patch.dict(os.environ, {"NEXUS_ALLOW_PUBLIC": "1"}):
                host, _ = server.server_address({"server": {"host": "0.0.0.0", "port": 8080}})
                self.assertEqual(host, "0.0.0.0")

    def test_private_mode_forces_loopback(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "users.json"
            auth.add_user(path, "duena", "admin")
            env = {"NEXUS_PRIVATE_MODE": "1", "NEXUS_AUTH_FILE": str(path),
                   "NEXUS_HOST": "0.0.0.0", "NEXUS_ALLOW_PUBLIC": "1"}
            with patch.dict(os.environ, env):
                host, _ = server.server_address({"server": {"host": "0.0.0.0", "port": 8080}})
        self.assertEqual(host, "127.0.0.1")

    def test_single_file_refuses_public_bind(self):
        with patch.dict(os.environ, {"NEXUS_HOST": "0.0.0.0"}, clear=False):
            os.environ.pop("NEXUS_ALLOW_PUBLIC", None)
            with self.assertRaises(SystemExit):
                nexus_single.bind_host()
            with patch.dict(os.environ, {"NEXUS_ALLOW_PUBLIC": "1"}):
                self.assertEqual(nexus_single.bind_host(), "0.0.0.0")
        with patch.dict(os.environ, {"NEXUS_HOST": "127.0.0.1"}, clear=False):
            self.assertEqual(nexus_single.bind_host(), "127.0.0.1")

    def test_classic_api_refuses_public_bind(self):
        with patch.dict(os.environ, {"NEXUS_HOST": "0.0.0.0"}, clear=False):
            os.environ.pop("NEXUS_ALLOW_PUBLIC", None)
            with self.assertRaises(SystemExit):
                api.dev_host()
        with patch.dict(os.environ, {"NEXUS_HOST": "127.0.0.1"}, clear=False):
            self.assertEqual(api.dev_host(), "127.0.0.1")

    def test_compose_publishes_only_loopback(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn('"127.0.0.1:8080:8080"', compose)
        self.assertIn('NEXUS_ALLOW_PUBLIC: "1"', compose)
        security = (ROOT / "nexus" / "docs" / "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("NEXUS_ALLOW_PUBLIC", security)


if __name__ == "__main__":
    unittest.main()
