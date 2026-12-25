import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import mcp
import tools

FIXTURE = ROOT / "tests" / "fixtures" / "mcp_echo.py"


def client(**kwargs):
    return mcp.MCPClient(sys.executable, [str(FIXTURE)], **kwargs)


class MCPTests(unittest.TestCase):
    def test_discovers_only_allowed_tools(self):
        c = client(allow_tools=["echo"], timeout=15)
        try:
            c.start()
            self.assertEqual([tool["name"] for tool in c.tools], ["echo"])
        finally:
            c.close()

    def test_calls_tool_and_returns_text(self):
        c = client(allow_tools=["echo"], timeout=15)
        try:
            c.start()
            self.assertEqual(c.call_tool("echo", {"text": "hola"}), "eco:hola")
        finally:
            c.close()

    def test_unauthorized_tool_is_rejected_locally(self):
        c = client(allow_tools=["echo"], timeout=15)
        try:
            c.start()
            with self.assertRaises(mcp.MCPError):
                c.call_tool("secret", {})
        finally:
            c.close()

    def test_timeout_is_enforced(self):
        c = client(allow_tools=["slow"], timeout=0.5)
        try:
            c.start()
            with self.assertRaises(mcp.MCPError):
                c.call_tool("slow", {})
        finally:
            c.close()

    def test_environment_does_not_inherit_secrets(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-secreto"}):
            c = client(allow_tools=["echo"], timeout=15)
            try:
                c.start()
                self.assertNotIn("OPENAI_API_KEY", c._environment())
            finally:
                c.close()

    def test_attach_registers_prefixed_tools(self):
        registry = tools.build_registry({}, index=None, memory=None)
        cfg = {"mcp": {"enabled": True, "servers": {"test": {
            "command": sys.executable, "args": [str(FIXTURE)],
            "allow_tools": ["echo"], "timeout": 15}}}}
        clients = mcp.attach(registry, cfg)
        try:
            self.assertIn("mcp_test_echo", registry)
            self.assertNotIn("mcp_test_secret", registry)
            self.assertTrue(registry["mcp_test_echo"]["desc"].startswith("[MCP no confiable]"))
            self.assertEqual(tools.call_tool(registry, "mcp_test_echo", {"text": "x"}), "eco:x")
        finally:
            for item in clients:
                item.close()

    def test_attach_is_disabled_by_default(self):
        registry = {}
        self.assertEqual(mcp.attach(registry, {"mcp": {"enabled": False}}), [])
        self.assertEqual(registry, {})


if __name__ == "__main__":
    unittest.main()
