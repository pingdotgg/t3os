"""Tests for the desktop MCP server's stdio protocol. They need no screen.
Run: python3 -m unittest discover tests"""

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SERVER = Path(__file__).resolve().parent.parent / "stick/root/usr/local/lib/t3os/desktop_mcp.py"


def talk(*messages: dict) -> dict:
    """Sends messages to a fresh server and returns its replies by id."""
    lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    out = subprocess.run([sys.executable, str(SERVER)], input=lines, capture_output=True, text=True,
                         timeout=10).stdout
    return {r["id"]: r for r in map(json.loads, out.splitlines())}


@unittest.skipIf(sys.version_info < (3, 10), "the server runs only on the box, which has Python 3.14")
class DesktopMcpTests(unittest.TestCase):
    def test_tools_have_schemas_from_their_signatures(self):
        replies = talk({"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                       {"method": "notifications/initialized"},
                       {"id": 1, "method": "tools/list"})
        self.assertIn("instructions", replies[0]["result"])
        tools = {t["name"]: t for t in replies[1]["result"]["tools"]}
        click = tools["click"]["inputSchema"]
        self.assertEqual(click["required"], ["x", "y"])
        self.assertEqual(click["properties"]["count"], {"type": "integer"})
        self.assertEqual(tools["wait"]["inputSchema"]["properties"]["seconds"], {"type": "number"})

    def test_tool_errors_are_results_and_unknown_methods_are_errors(self):
        replies = talk({"id": 1, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
                       {"id": 2, "method": "resources/list"})
        self.assertTrue(replies[1]["result"]["isError"])
        self.assertEqual(replies[2]["error"]["code"], -32601)

    def test_the_socket_file_of_a_killed_x_server_is_not_a_screen(self):
        spec = importlib.util.spec_from_file_location("desktop_mcp", SERVER)
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "X101")
            with socket.socket(socket.AF_UNIX) as x:
                x.bind(str(path))
                x.listen()
                self.assertTrue(server.answers(str(path)))
            self.assertTrue(path.exists())
            self.assertFalse(server.answers(str(path)))

    def test_a_folder_in_tmp_from_another_account_is_refused(self):
        spec = importlib.util.spec_from_file_location("desktop_mcp", SERVER)
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as tmp:
            server.SPACES = tmp
            with self.assertRaisesRegex(RuntimeError, "does not answer"):  # this user's, no service
                server.daemon({"op": "list"})
            with mock.patch("os.getuid", return_value=os.getuid() + 1), \
                    self.assertRaisesRegex(RuntimeError, "does not belong"):
                server.daemon({"op": "list"})


if __name__ == "__main__":
    unittest.main()
