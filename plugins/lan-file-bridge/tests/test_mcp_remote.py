import json
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from mcp_remote import RemoteClient, TOOLS  # noqa: E402
from server import BridgeHandler, RootRegistry  # noqa: E402


class McpRemoteTests(unittest.TestCase):
    def test_remote_tools_call_http_server(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.txt").write_text("hello MCP", encoding="utf-8")
            handler = type("TestHandler", (BridgeHandler,), {"registry": RootRegistry({"project": root}), "token": "abc"})
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                client = RemoteClient(f"http://127.0.0.1:{httpd.server_port}", "abc")
                self.assertEqual(len(TOOLS), 6)
                content = client.call("read_text_file", {"root": "project", "path": "a.txt"})
                self.assertIn("hello MCP", content[0]["text"])
                listed = client.call("list_directory", {"root": "project", "recursive": True})
                self.assertIn("a.txt", listed[0]["text"])
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_stdio_protocol_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "readme.md").write_text("remote project", encoding="utf-8")
            handler = type("TestHandler", (BridgeHandler,), {"registry": RootRegistry({"project": root}), "token": "abc"})
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                request_lines = "\n".join([
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read_text_file", "arguments": {"root": "project", "path": "readme.md"}}}),
                ]) + "\n"
                proc = subprocess.run([
                    sys.executable,
                    str(Path(__file__).parents[1] / "mcp_remote.py"),
                    "--url", f"http://127.0.0.1:{httpd.server_port}",
                    "--token", "abc",
                ], input=request_lines, text=True, capture_output=True, timeout=10, check=True)
                replies = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual(replies[0]["id"], 1)
                self.assertEqual(len(replies[1]["result"]["tools"]), 6)
                self.assertIn("remote project", replies[2]["result"]["content"][0]["text"])
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
