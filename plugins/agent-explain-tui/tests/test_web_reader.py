import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from web_app import LocalServer, Reader, conversation_key, existing_reader


def append(path, rows, mode="a"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False)+"\n")


def message(text, phase="commentary"):
    return {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": phase, "content": [{"type": "output_text", "text": text}]}}


class WebReaderTests(unittest.TestCase):
    def test_saved_function_overlap_reaches_candidates_and_file_responsibilities(self):
        storage = self.base / "saved-review"
        storage.mkdir()
        files = {f.path: f for f in self.reader.source.snapshot().files if f.kind == "source"}
        members = [{"path": name, "line": line, "quote": quote, "digest": files[name].digest[:16]} for name, line, quote in (
            ("main.py", 1, "from service import collect"), ("service.py", 2, "def collect():"),
        )]
        review = {"path": "service.py", "digest": files["service.py"].digest[:16], "role": "提供项目索引的数据收集入口。",
                  "flow": "入口调用收集函数。", "deployment": "由 main.py 引用。", "boundary": "返回值受调用方约定约束。",
                  "citations": [{"line": 2, "quote": "def collect():"}]}
        overlap = {"kind": "ai-feature-overlap", "confidence": "candidate", "relationship": "duplicate_candidate", "reason": "用于测试历史记录核验。", "members": members}
        stale = {**overlap, "members": [members[0], {**members[1], "digest": "stale"}]}
        (storage / "ai-ledger.json").write_text(json.dumps({"file_reviews": [review], "feature_overlaps": [overlap, stale]}), encoding="utf-8")
        reader = Reader(self.root, storage=storage, conversation_options={"include_defaults": False, "include_project": False})
        try:
            reader.start()
            self.wait(lambda: reader.source.snapshot().complete)
            result = reader.duplicate_groups(scope="ai")
            self.assertEqual(result["items"], [overlap])
            detail = reader.file("service.py")
            self.assertEqual(detail["responsibility"]["summary"], review["role"])
            self.assertEqual(detail["duplicate_total"], 1)
        finally:
            reader.close()

    def test_loopback_server_startup_does_not_require_reverse_dns(self):
        with patch("http.server.socket.getfqdn", side_effect=AssertionError("loopback startup must not depend on DNS")):
            server = LocalServer(self.reader)
        try:
            self.assertEqual(server.server_name, "127.0.0.1")
            self.assertGreater(server.server_port, 0)
        finally:
            server.server_close()

    def test_mindmap_expands_one_level_and_keeps_all_pages(self):
        folder = self.root / "scripts"
        folder.mkdir()
        for i in range(19):
            (folder / f"task_{i:02}.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.wait(lambda: self.reader.source.snapshot().complete and any(f.path == "scripts/task_18.py" for f in self.reader.source.snapshot().files))
        first = self.api("/api/tree?mode=files&directory=scripts&limit=8")
        second = self.api("/api/tree?mode=files&directory=scripts&limit=8&offset=8")
        third = self.api("/api/tree?mode=files&directory=scripts&limit=8&offset=16")
        self.assertEqual(first["total"], 19)
        self.assertTrue(first["has_more"])
        paths = [n["path"] for data in (first, second, third) for n in data["nodes"]]
        self.assertEqual(len(set(paths)), 19)
        self.assertTrue(all(path.startswith("scripts/") for path in paths))
        root = self.api("/api/tree?mode=structure")
        self.assertEqual(root["nodes"][0]["path"], "scripts")
        self.assertTrue(root["nodes"][0]["expandable"])
    def test_concurrent_cli_launches_reuse_one_local_project_server(self):
        script = Path(__file__).parents[1] / "web_app.py"
        root = self.base / "another project"
        root.mkdir()
        env = dict(os.environ, CODEX_FOLLOW_STATE_DIR=str(self.base / "registry"), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        command = [sys.executable, "-B", str(script), str(root), "--no-open", "--no-auto-discover", "--no-project-transcripts", "--storage", str(self.base / "storage-two")]
        processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env) for _ in range(2)]
        try:
            urls = []
            for process in processes:
                line = process.stdout.readline()
                error = process.stderr.read() if not line and process.poll() is not None else ""
                self.assertIn("http://127.0.0.1:", line, f"reader startup failed: {error}")
                urls.append("http://127.0.0.1:"+line.split("http://127.0.0.1:", 1)[1].strip())
            self.assertEqual(urls[0], urls[1])
            parsed = urllib.parse.urlsplit(urls[0])
            token = urllib.parse.parse_qs(parsed.fragment)["token"][0]
            request = urllib.request.Request(f"http://127.0.0.1:{parsed.port}/api/stop", data=b"{}", headers={"X-Agent-Token": token, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertTrue(json.load(response)["stopped"])
            for process in processes:
                _, error = process.communicate(timeout=8)
                self.assertEqual(process.returncode, 0, error)
            self.assertEqual(list(root.iterdir()), [])
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=4)

    def test_service_discovery_does_not_follow_redirects(self):
        target = self.server.origin+"/api/state"
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()
        redirect = HTTPServer(("127.0.0.1", 0), Redirect)
        thread = threading.Thread(target=redirect.serve_forever, daemon=True)
        thread.start()
        try:
            marker = self.base / "redirect.json"
            marker.write_text(json.dumps({"url": f"http://127.0.0.1:{redirect.server_port}/#token={self.server.token}"}), encoding="utf-8")
            self.assertIsNone(existing_reader(marker, self.root.resolve()))
        finally:
            redirect.shutdown()
            redirect.server_close()
            thread.join(2)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        (self.root / "main.py").write_text("from service import collect\nif __name__ == '__main__':\n    collect()\n", encoding="utf-8")
        (self.root / "service.py").write_text('"""收集文件信息。"""\ndef collect():\n    return []\n', encoding="utf-8")
        (self.root / "lapwing.local.env").write_text("PRIVATE_VALUE=DO_NOT_RETURN\n", encoding="utf-8")
        self.codex = self.base / "codex"
        self.log = self.codex / "sessions" / "active.jsonl"
        append(self.log, [{"type": "session_meta", "payload": {"id": "active", "cwd": str(self.root)}}, {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "one"}}, message("准备读取真实项目")], "w")
        self.reader = Reader(self.root, storage=self.base / "reader", conversation_options={"include_project": False, "codex_home": self.codex, "claude_home": self.base / "claude"}, source_options={"interval": .08})
        self.reader.start(.05)
        self.server = LocalServer(self.reader, token="test-local-session-token")
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self.thread.start()
        self.wait(lambda: self.reader.source.snapshot().complete and len(self.reader.conversations.snapshot()) == 1)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.reader.close()
        self.thread.join(2)
        self.temp.cleanup()

    def wait(self, predicate):
        end = time.monotonic()+4
        while not predicate() and time.monotonic() < end:
            time.sleep(.02)
        self.assertTrue(predicate())

    def api(self, path, data=None, headers=None):
        actual = {"X-Agent-Token": self.server.token, **(headers or {})}
        if data is not None:
            actual["Content-Type"] = "application/json"
        request = urllib.request.Request(self.server.origin+path, headers=actual, data=json.dumps(data).encode() if data is not None else None)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_local_auth_origin_and_host_guards(self):
        for headers, code in [({"X-Agent-Token": ""}, 401), ({"Origin": "https://unrelated.example"}, 403), ({"Host": "unrelated.example"}, 403)]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.api("/api/state", headers=headers)
            self.assertEqual(error.exception.code, code)
        state = self.api("/api/state")
        self.assertEqual(state["sessions"], 1)
        self.assertEqual(state["latest"]["saved_turn"], "working")

    def test_real_api_tracks_live_messages_and_file_dependencies(self):
        original = self.api("/api/state")
        (self.root / "service.py").write_text("def collect():\n    return ['updated']\n", encoding="utf-8")
        (self.root / "extra.py").write_text("import service\n", encoding="utf-8")
        append(self.log, [message("项目修改已保存", "final_answer"), {"type": "response_item", "payload": {"type": "function_call", "arguments": "HIDDEN_SHELL_COMMAND"}}, {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "one"}}])
        self.wait(lambda: self.reader.conversations.snapshot()[0].message_count == 2 and self.reader.source.version > original["source_version"] and any(f.path == "extra.py" for f in self.reader.source.snapshot().files))
        state = self.api("/api/state")
        self.assertEqual(state["messages"], 2)
        self.assertEqual(state["latest"]["saved_turn"], "completed")
        key = self.api("/api/conversations")["items"][0]["id"]
        messages = self.api("/api/messages?id="+key)
        self.assertEqual([row["text"] for row in messages["items"]], ["准备读取真实项目", "项目修改已保存"])
        self.assertNotIn("HIDDEN_SHELL_COMMAND", json.dumps(messages))
        self.wait(lambda: self.reader.source.snapshot().complete)
        detail = self.api("/api/file?path=extra.py")
        self.assertEqual(detail["outgoing"][0]["to"], "service.py")

    def test_paginated_files_source_evidence_and_sensitive_boundaries(self):
        files = self.api("/api/files?limit=1")
        self.assertEqual(files["total"], 2)
        self.assertEqual(len(files["items"]), 1)
        detail = self.api("/api/file?path=main.py&limit=1&start=2")
        self.assertEqual(detail["source"][0]["line"], 2)
        self.assertEqual(len(detail["source"]), 1)
        self.assertEqual(detail["outgoing"][0]["to"], "service.py")
        sensitive = self.api("/api/file?path=lapwing.local.env")
        self.assertEqual(sensitive["source"], [])
        self.assertNotIn("DO_NOT_RETURN", json.dumps(sensitive))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.api("/api/file?path=../../outside.txt")
        self.assertEqual(error.exception.code, 404)

    def test_independent_followup_uses_selected_old_message(self):
        append(self.log, [message("后来的其他步骤 "+str(i)) for i in range(20)])
        self.wait(lambda: self.reader.conversations.snapshot()[0].message_count == 21)
        original = hashlib.sha256(self.log.read_bytes()).hexdigest()
        self.api("/api/assistant", {"assistant": "codex"})
        with patch.object(self.reader.chat.runner, "ask", return_value="先读取项目，是为了依据实际文件判断架构。") as ask:
            key = conversation_key(self.log.resolve())
            self.api("/api/chat", {"question": "为什么先读取项目？", "conversation": key, "message_id": 0})
            self.wait(lambda: not self.reader.chat_busy)
            prompt = ask.call_args.args[0]
            self.assertIn("准备读取真实项目", prompt)
            self.assertNotIn("后来的其他步骤 19", prompt)
        history = self.api("/api/chat")
        self.assertEqual(len(history["items"]), 1)
        self.assertIn("独立 AI", history["items"][0]["status"])
        self.assertEqual(original, hashlib.sha256(self.log.read_bytes()).hexdigest())
        self.assertFalse((self.root / ".agent-explain-chat.jsonl").exists())
        self.assertTrue(self.reader.chat.path.exists())

    def test_existing_project_service_is_reused_and_other_projects_are_isolated(self):
        marker = self.base / "web.json"
        marker.write_text(json.dumps({"url": self.server.url}), encoding="utf-8")
        self.assertEqual(existing_reader(marker, self.root.resolve()), self.server.url)
        self.assertIsNone(existing_reader(marker, self.base.resolve()))
        marker.write_text(json.dumps({"url": "https://unrelated.example/#token=not-a-local-url"}), encoding="utf-8")
        with patch("web_app.urllib.request.urlopen", side_effect=AssertionError("must not contact a remote URL")):
            self.assertIsNone(existing_reader(marker, self.root.resolve()))

    def test_static_assets_are_local_and_no_raw_html_insertion(self):
        with urllib.request.urlopen(self.server.origin+"/", timeout=5) as response:
            html = response.read().decode()
            self.assertIn("项目阅读器", html)
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        with urllib.request.urlopen(self.server.origin+"/app.js", timeout=5) as response:
            js = response.read().decode()
            self.assertNotIn(".innerHTML", js)
            self.assertNotIn("eval(", js)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.server.origin+"/../../README.md", timeout=5)


if __name__ == "__main__":
    unittest.main()
