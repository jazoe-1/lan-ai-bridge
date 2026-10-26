import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).parents[1]))
from server import BridgeError, BridgeHandler, RootRegistry
from mcp_remote import RemoteClient, RemoteError


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "shared"
        self.root.mkdir()
        self.registry = RootRegistry({"project": self.root})
        handler = type("TransferHandler", (BridgeHandler,), {"registry": self.registry, "token": "test-token"})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = RemoteClient(f"http://127.0.0.1:{self.server.server_port}", "test-token")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_absolute_unc_drive_stream_and_nul_paths_are_rejected(self):
        for path in ("/etc/passwd", "C:/Windows/win.ini", "C:file", "\\\\server\\share\\file", "a.txt:stream", "a\x00b", "../shared/file", "..\\file"):
            with self.subTest(path=path), self.assertRaises(BridgeError):
                self.registry.resolve("project", path)

    def test_sensitive_names_are_case_insensitive_for_read_list_and_search(self):
        for name in (".ENV", "PRIVATE.KEY", "Credentials.json"):
            (self.root / name).write_text("SECRET_MARKER", encoding="utf-8")
            with self.assertRaises(BridgeError):
                self.registry.read("project", name, 0, 100, "text")
        self.assertEqual(self.registry.list_dir("project", "", True, True), [])
        self.assertEqual(self.registry.search("project", "", "SECRET_MARKER", ""), [])

    def test_outside_directory_link_cannot_leak_through_list_or_search(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "leak.txt").write_text("OUTSIDE_CONTENT")
        link = self.root / "external"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            result = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        with self.assertRaises(BridgeError):
            self.registry.read("project", "external/leak.txt", 0, 100, "text")
        self.assertEqual(self.registry.list_dir("project", "", True, True), [])
        self.assertEqual(self.registry.search("project", "", "OUTSIDE_CONTENT", ""), [])

    def test_sensitive_alias_is_blocked_on_both_original_and_resolved_path(self):
        (self.root / ".env").write_text("PRIVATE")
        alias = self.root / "public.txt"
        try:
            alias.symlink_to(self.root / ".env")
        except OSError:
            self.skipTest("file symlinks require Developer Mode or privilege on Windows")
        with self.assertRaises(BridgeError):
            self.registry.read("project", "public.txt", 0, 100, "text")

    def test_chinese_download_header_and_full_large_transfer(self):
        raw = ("中文文件\n".encode("utf-8") * 800000) + bytes(range(256))
        (self.root / "项目资料.bin").write_bytes(raw)
        result = self.client.download_to("project", "项目资料.bin", self.base / "copy.bin")
        self.assertEqual((self.base / "copy.bin").read_bytes(), raw)
        self.assertEqual(result["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result["bytes"], len(raw))
        self.assertFalse(list(self.base.glob(".lfb-*")))
        with self.assertRaisesRegex(RemoteError, "8 MiB"):
            self.client.call("download_file", {"root": "project", "path": "项目资料.bin"})

    def test_transfer_refuses_overwrite_unless_explicit(self):
        (self.root / "a.txt").write_text("new")
        destination = self.base / "saved.txt"
        destination.write_text("keep")
        with self.assertRaises(RemoteError):
            self.client.download_to("project", "a.txt", destination)
        self.assertEqual(destination.read_text(), "keep")
        self.client.download_to("project", "a.txt", destination, overwrite=True)
        self.assertEqual(destination.read_text(), "new")

    def test_failed_auth_does_not_leave_partial_destination(self):
        bad = RemoteClient(self.client.url, "wrong")
        with self.assertRaises(RemoteError):
            bad.download_to("project", "a.txt", self.base / "saved.txt")
        self.assertFalse((self.base / "saved.txt").exists())
        self.assertFalse(list(self.base.glob(".lfb-*")))

    def test_cli_streamed_fetch_round_trip(self):
        (self.root / "readme.md").write_text("可读项目文档", encoding="utf-8")
        command = [sys.executable, "-B", str(Path(__file__).parents[1] / "client.py"), "--url", self.client.url, "--token", "test-token", "fetch", "project", "readme.md", "--output", str(self.base / "readme.md")]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["bytes"], len("可读项目文档".encode("utf-8")))
        self.assertEqual((self.base / "readme.md").read_text(encoding="utf-8"), "可读项目文档")

    def test_directory_pages_can_reach_files_after_the_old_cap(self):
        for index in range(2003):
            (self.root / f"f{index:04d}.txt").touch()
        first = self.client.get("/api/v1/list", {"root": "project", "limit": 2000})
        self.assertEqual(len(first["entries"]), 2000)
        self.assertTrue(first["truncated"])
        second = self.client.get("/api/v1/list", {"root": "project", "offset": first["next_offset"]})
        self.assertEqual(len(second["entries"]), 3)
        self.assertFalse(second["truncated"])
        self.assertEqual(len({e["path"] for e in first["entries"] + second["entries"]}), 2003)

    def test_stdio_mcp_reads_chinese_path_with_utf8_bytes(self):
        (self.root / "项目说明.txt").write_text("完整中文内容", encoding="utf-8")
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_text_file", "arguments": {"root": "project", "path": "项目说明.txt"}}}
        argv = [sys.executable, "-B", str(Path(__file__).parents[1] / "mcp_remote.py"), "--url", self.client.url, "--token", "test-token"]
        result = subprocess.run(argv, input=(json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"), capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        response = json.loads(result.stdout.decode("utf-8"))
        self.assertFalse(response["result"]["isError"])
        self.assertEqual(response["result"]["content"][0]["text"], "完整中文内容")


if __name__ == "__main__":
    unittest.main()
