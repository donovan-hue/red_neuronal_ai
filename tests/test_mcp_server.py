import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))

import mcp  # noqa: E402
import mcp_server  # noqa: E402
import tools  # noqa: E402

SERVER = str(ROOT / "nexus" / "src" / "mcp_server.py")


class MCPServerProtocolTests(unittest.TestCase):
    def setUp(self):
        self.server = mcp_server.NexusMCPServer(
            tools.build_registry({}, index=None, memory=None, allow=["calc", "now"]))

    def test_initialize_announces_protocol_and_name(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                       "params": {}})
        self.assertEqual(response["result"]["protocolVersion"], mcp_server.PROTOCOL_VERSION)
        self.assertEqual(response["result"]["serverInfo"]["name"], "nexus")
        self.assertIn("tools", response["result"]["capabilities"])

    def test_tools_list_exposes_only_allowed_tools_with_schema(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in response["result"]["tools"]]
        self.assertEqual(sorted(names), ["calc", "now"])
        calc = next(tool for tool in response["result"]["tools"] if tool["name"] == "calc")
        self.assertEqual(calc["inputSchema"]["type"], "object")
        self.assertIn("expr", calc["inputSchema"]["properties"])

    def test_tools_call_returns_text_content(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                       "params": {"name": "calc", "arguments": {"expr": "(12+7)*3"}}})
        self.assertEqual(response["result"]["content"][0]["text"], "57")
        self.assertNotIn("isError", response["result"])

    def test_unknown_tool_and_method_are_structured_errors(self):
        hidden = self.server.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                     "params": {"name": "search", "arguments": {}}})
        self.assertEqual(hidden["error"]["code"], mcp_server.ERROR_PARAMS)
        self.assertIn("no expuesta", hidden["error"]["message"])
        unknown = self.server.handle({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
        self.assertEqual(unknown["error"]["code"], mcp_server.ERROR_METHOD)

    def test_notifications_get_no_response(self):
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0",
                                              "method": "notifications/initialized"}))

    def test_tool_failure_is_marked_as_error_content(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                       "params": {"name": "calc", "arguments": {"expr": "___"}}})
        self.assertTrue(response["result"]["isError"])
        self.assertNotIn("/", response["result"]["content"][0]["text"])


class MCPServerStdioTests(unittest.TestCase):
    def test_client_round_trip_over_stdio(self):
        client = mcp.MCPClient(sys.executable, [SERVER, "--allow", "calc,now"],
                               cwd=str(ROOT), timeout=30)
        try:
            client.start()
            names = sorted(tool["name"] for tool in client.tools)
            self.assertEqual(names, ["calc", "now"])
            self.assertEqual(client.call_tool("calc", {"expr": "6*7"}), "42")
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
