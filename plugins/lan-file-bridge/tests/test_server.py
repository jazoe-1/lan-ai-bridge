import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from server import BridgeHandler, RootRegistry  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        (root / "src").mkdir()
        (root / "src" / "main.py").write_text("print('hello')\n", encoding="utf-8")
        (root / ".env").write_text("TOKEN=secret", encoding="utf-8")
        registry = RootRegistry({"project": root})
        handler = type("TestHandler", (BridgeHandler,), {"registry": registry, "token": "test-token"})
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.temp.cleanup()

    def get(self, path, token="test-token"):
        req = urllib.request.Request(self.base + path, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req) as response:
            return response.status, json.loads(response.read().decode())

    def test_list_and_read(self):
        status, payload = self.get("/api/v1/list?root=project&path=src")
        self.assertEqual(status, 200)
        self.assertEqual(payload["entries"][0]["path"], "src/main.py")
        _, read = self.get("/api/v1/read?root=project&path=src/main.py")
        self.assertIn("hello", read["content"])

    def test_auth_and_sensitive_file(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/v1/roots", token="wrong")
        self.assertEqual(ctx.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/v1/read?root=project&path=.env")
        self.assertEqual(ctx.exception.code, 403)

    def test_traversal_is_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/v1/list?root=project&path=../")
        self.assertIn(ctx.exception.code, (400, 403))


if __name__ == "__main__":
    unittest.main()
