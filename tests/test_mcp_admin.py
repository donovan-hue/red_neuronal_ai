import copy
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

import agent as agent_module
import mcp
import server
import tools

FIXTURE = ROOT / "tests" / "fixtures" / "mcp_echo.py"
SECRET = "valor-secreto-no-exponer"


def config(enabled=False, servers=True):
    return {
        "agent": {"memory_db": ":memory:", "max_facts": 10, "tools": []},
        "mcp": {
            "enabled": enabled,
            "servers": ({"test": {
                "command": sys.executable,
                "args": [str(FIXTURE)],
                "allow_tools": ["echo"],
                "timeout": 15,
                "env": {"API_KEY": SECRET},
            }} if servers else {}),
        },
    }


class FakeEngine:
    kind = "api"

    def info(self):
        return {"kind": "api", "local": False}


class MCPManagerTests(unittest.TestCase):
    def setUp(self):
        self.manager = None

    def tearDown(self):
        if self.manager is not None:
            self.manager.close()

    def test_status_does_not_start_and_never_serializes_secrets(self):
        self.manager = mcp.MCPManager(config(enabled=True))
        initial = self.manager.status()
        self.assertEqual(initial["connected"], 0)
        self.assertEqual(initial["servers"][0]["state"], "disconnected")
        self.assertEqual(self.manager.clients, {})
        serialized = json.dumps(initial)
        self.assertNotIn(SECRET, serialized)
        self.assertNotIn("command", serialized)
        self.assertNotIn("args", serialized)
        self.assertNotIn("env", serialized)

        registry = {}
        clients = self.manager.attach(registry)
        self.assertEqual(len(clients), 1)
        self.assertIn("mcp_test_echo", registry)
        self.assertEqual(registry["mcp_test_echo"]["fn"](text="hola"), "eco:hola")
        connected = self.manager.status()
        self.assertEqual(connected["connected"], 1)
        self.assertEqual(connected["servers"][0]["tools"][0]["name"], "echo")
        self.assertNotIn(SECRET, json.dumps(connected))
        process = clients[0].proc
        self.manager.stop()
        self.assertIsNotNone(process.poll())
        self.assertEqual(self.manager.status()["connected"], 0)

    def test_clones_share_clients_but_do_not_own_them(self):
        self.manager = mcp.MCPManager(config(enabled=True))
        first = agent_module.Agent(config(), FakeEngine(), memory=tools.Memory(":memory:"),
                                   mcp_manager=self.manager)
        second = agent_module.Agent(config(), FakeEngine(), memory=tools.Memory(":memory:"),
                                    mcp_manager=self.manager)
        try:
            self.assertEqual(len(first.mcp_clients), 1)
            self.assertIs(first.mcp_clients[0], second.mcp_clients[0])
            second.close()
            self.assertTrue(first.mcp_clients[0].running)
            self.manager.configure(config(enabled=False))
            first.reconfigure_mcp(self.manager)
            self.assertNotIn("mcp_test_echo", first.registry)
        finally:
            first.close()
            second.close()
            first.memory.close()
            second.memory.close()

    def test_local_agent_prompt_lists_connected_mcp_tools(self):
        self.manager = mcp.MCPManager(config(enabled=True))
        cfg = config()
        cfg["agent"].update({
            "max_steps": 2, "temperature": 0.2, "max_tokens": 80,
            "compact_prompt": True, "trajectory_exemplars": 0,
        })
        engine = PromptEngine()
        agent = agent_module.Agent(cfg, engine, memory=tools.Memory(":memory:"),
                                   mcp_manager=self.manager)
        try:
            agent.roll("hola", [], exemplars=False)
            self.assertIsNotNone(engine.messages)
            self.assertIn("mcp_test_echo", engine.messages[0]["content"])
        finally:
            agent.close()
            agent.memory.close()

    def test_agent_executes_nested_mcp_action(self):
        self.manager = mcp.MCPManager(config(enabled=True))
        cfg = config()
        cfg["agent"].update({
            "memory_db": "", "max_steps": 2, "temperature": 0.2, "max_tokens": 80,
            "compact_prompt": True, "trajectory_exemplars": 0, "verify": False,
            "reflect": False, "guard": False, "self_consistency": 1, "max_seconds": 5,
        })

        class Engine:
            kind = "local"
            stream = None

            def __init__(self):
                self.calls = 0

            def choice(self, *_args):
                return []

            def complete(self, *_args, **_kwargs):
                self.calls += 1
                if self.calls == 1:
                    return 'Accion: {"tool":"mcp_test_echo","args":{"text":"hola"}}'
                return "Respuesta final: eco:hola"

            def info(self):
                return {"kind": "local", "local": True}

        agent = agent_module.Agent(cfg, Engine(), memory=tools.Memory(":memory:"),
                                   mcp_manager=self.manager)
        try:
            result = agent.solve("hola", k=1)
            self.assertEqual(result["answer"], "eco:hola")
            self.assertTrue(any(item.get("tool") == "mcp_test_echo"
                                for item in result["trace"]))
        finally:
            agent.close()
            agent.memory.close()


class ActionParserTests(unittest.TestCase):
    def test_nested_mcp_arguments_and_truncated_json_are_preserved(self):
        parsed = agent_module.parse_action(
            'Accion: {"tool":"mcp_test_echo","args":{"text":"hola {mundo}"}}')
        self.assertEqual(parsed["tool"], "mcp_test_echo")
        self.assertEqual(parsed["args"], {"text": "hola {mundo}"})
        repaired = agent_module.parse_action(
            'Accion: {"tool":"calc","args":{"expr":"3*4"}')
        self.assertEqual(repaired["tool"], "calc")
        self.assertEqual(repaired["args"], {"expr": "3*4"})


class PromptEngine:
    kind = "local"

    def __init__(self):
        self.messages = None
        self.stream = None

    def complete(self, _prompt, messages=None, **_kwargs):
        self.messages = messages
        return "Respuesta final: ok"


class MCPAdminAPITests(unittest.TestCase):
    def setUp(self):
        with server._RATE_LOCK:
            server._RATE.clear()
        self.old_state = dict(server._STATE)
        self.old_manager = server._MCP.get("manager")
        self.old_override = server._MCP.get("override")
        server._MCP.update(manager=None, override=None)
        self.cfg = config()
        server._STATE.clear()
        server._STATE.update(cfg=copy.deepcopy(self.cfg), engine=None, agent=None,
                             index=None, err=None)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.env = patch.dict(os.environ, {"NEXUS_ADMIN_TOKEN": "secreto",
                                           "NEXUS_AUTH_FILE": ""}, clear=False)
        self.load = patch.object(server, "load_cfg", side_effect=lambda: copy.deepcopy(self.cfg))
        self.audit = patch.object(server.AUDIT, "write")
        self.env.start()
        self.load.start()
        self.audit.start()

    def tearDown(self):
        self.audit.stop()
        self.load.stop()
        self.env.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        manager = server._MCP.get("manager")
        if manager is not None:
            manager.close()
        server._MCP.update(manager=self.old_manager, override=self.old_override)
        server._STATE.clear()
        server._STATE.update(self.old_state)
        with server._RATE_LOCK:
            server._RATE.clear()

    def request(self, method, path, body=None, admin=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=30)
        payload = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if admin:
            headers["X-Nexus-Admin-Token"] = "secreto"
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        data = response.read()
        result = response.status, data
        conn.close()
        return result

    def test_get_requires_admin_and_consulting_does_not_connect(self):
        status, _ = self.request("GET", "/api/mcp", admin=False)
        self.assertEqual(status, 403)
        status, body = self.request("GET", "/api/mcp")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertFalse(payload["enabled"])
        self.assertEqual(payload["connected"], 0)
        self.assertEqual(payload["servers"][0]["state"], "disconnected")
        self.assertEqual(server._MCP["manager"].clients, {})
        serialized = body.decode()
        for forbidden in (SECRET, "command", "args", "env"):
            self.assertNotIn(forbidden, serialized)
        status, config_body = self.request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET, config_body.decode())
        self.assertNotIn('"env"', config_body.decode())

    def test_connect_lists_tools_and_disconnect_closes_process(self):
        status, body = self.request("POST", "/api/mcp", {"action": "connect"})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["connected"], 1)
        self.assertEqual(payload["tools"][0]["name"], "echo")
        self.assertNotIn(SECRET, body.decode())
        client = server._MCP["manager"].clients["test"]
        process = client.proc
        self.assertIsNone(process.poll())

        status, body = self.request("POST", "/api/mcp", {"action": "disconnect"})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertFalse(payload["enabled"])
        self.assertEqual(payload["connected"], 0)
        self.assertIsNotNone(process.poll())
        self.assertEqual(payload["tools"], [])

    def test_connection_errors_do_not_leak_configured_secrets(self):
        self.cfg["mcp"]["servers"]["test"]["command"] = "no-existe-" + SECRET
        with self.assertLogs("nexus.mcp", level="ERROR") as captured:
            status, body = self.request("POST", "/api/mcp", {"action": "connect"})
        self.assertEqual(status, 503)
        self.assertNotIn(SECRET, body.decode())
        self.assertNotIn(SECRET, "\n".join(captured.output))
        status, body = self.request("GET", "/api/mcp")
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET, body.decode())
        status, body = self.request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET, body.decode())

    def test_web_cannot_supply_a_command_or_enable_without_servers(self):
        status, _ = self.request("POST", "/api/mcp", {
            "action": "connect", "command": sys.executable, "args": [str(FIXTURE)],
        })
        self.assertEqual(status, 400)
        manager = server._MCP.get("manager")
        self.assertTrue(manager is None or not manager.clients)
        status, _ = self.request("POST", "/api/mcp", {"enabled": "yes"})
        self.assertEqual(status, 400)
        status, _ = self.request("POST", "/api/mcp", {"action": "connect", "server": "otro"})
        self.assertEqual(status, 400)

        self.cfg["mcp"]["servers"] = {}
        status, _ = self.request("POST", "/api/mcp", {"action": "connect"})
        self.assertEqual(status, 400)


class MCPWebContractTests(unittest.TestCase):
    def test_panel_is_admin_only_and_uses_safe_dom_rendering(self):
        html = (ROOT / "nexus" / "web" / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "nexus" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertRegex(html, r'id="b-mcp"[^>]*data-admin[^>]*hidden')
        self.assertRegex(html, r'id="mcp-panel"[^>]*data-admin-panel[^>]*hidden')
        for element_id in ("mcp-status", "mcp-connect", "mcp-disconnect", "mcp-refresh"):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("'/api/mcp'", app)
        self.assertIn("renderMcp", app)
        self.assertNotIn("innerHTML", app)

    def test_openapi_contains_the_mcp_administration_contract(self):
        spec = (ROOT / "nexus" / "docs" / "openapi.yaml").read_text(encoding="utf-8")
        self.assertIn("  /api/mcp:", spec)
        self.assertIn("Conecta o desconecta los servidores MCP", spec)
        self.assertIn("No acepta comandos, argumentos", spec)


if __name__ == "__main__":
    unittest.main()
