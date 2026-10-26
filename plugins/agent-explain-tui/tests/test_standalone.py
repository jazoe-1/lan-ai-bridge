import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import ConversationMonitor, TranscriptDecoder
from tui import main, render as real_render


def meta(root, session="existing"):
    return {"type": "session_meta", "payload": {"id": session, "cwd": str(root)}}


def event(kind, turn="turn-1"):
    return {"type": "event_msg", "payload": {"type": kind, "turn_id": turn}}


def message(text):
    return {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": text}]}}


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class StandaloneTests(unittest.TestCase):
    def test_project_alias_matches_native_session_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root, alias = base / "real-project", base / "project-alias"
            root.mkdir()
            if os.name == "nt":
                command = "$null = New-Item -ItemType Junction -Path '" + str(alias).replace("'", "''") + "' -Target '" + str(root).replace("'", "''") + "'"
                subprocess.run(["powershell", "-NoProfile", "-Command", command], check=True, capture_output=True)
            else:
                alias.symlink_to(root, target_is_directory=True)
            try:
                codex = base / "codex"
                write_rows(codex / "sessions" / "alias.jsonl", [meta(alias), event("task_started"), message("Work through alias path")])
                monitor = ConversationMonitor(root, codex_home=codex, claude_home=base / "claude")
                monitor.poll()
                self.assertEqual(len(monitor.snapshot()), 1)
                self.assertEqual(monitor.snapshot()[0].events[0].text, "Work through alias path")
            finally:
                if os.name == "nt":
                    alias.rmdir()
                else:
                    alias.unlink()

    def test_entry_lists_project_sessions_without_starting_any_cli(self):
        root_dir = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project with spaces"
            root.mkdir()
            codex = Path(folder) / "codex"
            source = codex / "sessions" / "existing.jsonl"
            write_rows(source, [meta(root), event("task_started"), message("Readable preparation")])
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            argv = [str(root), "--codex-home", str(codex), "--claude-home", str(Path(folder) / "claude"), "--list-sessions"]
            if os.name == "nt":
                command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(root_dir / "bin" / "agent-explain.cmd"), *argv]
            else:
                command = ["/bin/sh", str(root_dir / "bin" / "agent-explain"), *argv]
            env = dict(os.environ, PATH="", AGENT_EXPLAIN_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
            completed = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8", timeout=10)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            sessions = json.loads(completed.stdout)
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0]["saved_turn"], "working")
            self.assertEqual(sessions[0]["messages"], 1)
            self.assertEqual(before, hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(list(root.iterdir()), [])

    def test_turn_status_changes_without_new_readable_messages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            root.mkdir()
            codex = Path(folder) / "codex"
            path = codex / "sessions" / "existing.jsonl"
            write_rows(path, [meta(root), event("task_started")])
            monitor = ConversationMonitor(root, codex_home=codex, claude_home=Path(folder) / "claude")
            self.assertTrue(monitor.poll())
            self.assertEqual(monitor.snapshot()[0].activity, "working")
            self.assertEqual(monitor.snapshot()[0].message_count, 0)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event("task_complete")) + "\n")
            self.assertTrue(monitor.poll())
            self.assertEqual(monitor.snapshot()[0].activity, "completed")

    def test_late_old_turn_completion_cannot_hide_a_working_new_turn(self):
        decoder = TranscriptDecoder(Path("rollout-existing.jsonl"))
        decoder.feed(event("task_started", "old"))
        decoder.feed(event("task_started", "new"))
        decoder.feed(event("task_complete", "old"))
        self.assertEqual(decoder.activity, "working")
        decoder.feed(event("turn_aborted", "new"))
        self.assertEqual(decoder.activity, "interrupted")

    def test_independent_tui_follows_running_writer_and_source_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "project"
            root.mkdir()
            (root / "main.py").write_text("from old_module import value\n", encoding="utf-8")
            (root / "old_module.py").write_text("def value(): return 1\n", encoding="utf-8")
            codex = base / "codex"
            source = codex / "sessions" / "existing.jsonl"
            rows = [meta(root), event("task_started"), message("History before standalone reader")]
            write_rows(source, rows)
            # An unrelated project's active session must stay out of the reader.
            write_rows(codex / "sessions" / "other.jsonl", [meta(base / "other", "other"), event("task_started"), message("UNRELATED_PROJECT")])
            worker = base / "writer.py"
            worker.write_text('''import json, sys, time
from pathlib import Path
base = Path(sys.argv[1])
root, source = base / 'project', base / 'codex/sessions/existing.jsonl'
def wait_for(name):
    end = time.monotonic() + 8
    while not (base / name).exists():
        if time.monotonic() > end: raise RuntimeError(name + ' timeout')
        time.sleep(.02)
wait_for('reader-ready')
with source.open('a', encoding='utf-8') as handle:
    (root / 'main.py').write_text('from new_module import value\\n', encoding='utf-8')
    (root / 'old_module.py').unlink()
    (root / 'new_module.py').write_text('def value(): return 2\\n', encoding='utf-8')
    handle.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': 'Live preparation while files change', 'phase': 'commentary'}}) + '\\n')
    handle.flush()
    wait_for('reader-saw-live')
    handle.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 'turn-1'}}) + '\\n')
    handle.flush()
''', encoding="utf-8")
            process = subprocess.Popen([sys.executable, "-B", str(worker), str(base)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            output = io.StringIO()
            state = {"initial": False, "live": False, "completed": False}
            deadline = time.monotonic() + 10

            def observe(*args, **kwargs):
                real_render(*args, **kwargs)
                conversations, audit = args[7], args[11]
                if not audit.complete or not conversations:
                    return
                self.assertEqual(len(conversations), 1)
                self.assertNotIn("UNRELATED_PROJECT", [item.text for item in conversations[0].events])
                paths = {item.path for item in audit.files}
                if "old_module.py" in paths and not state["initial"]:
                    state["initial"] = True
                    (base / "reader-ready").touch()
                texts = [item.text for item in conversations[0].events]
                edge = any(item["from"] == "main.py" and item["to"] == "new_module.py" for item in audit.dependencies)
                if "new_module.py" in paths and "old_module.py" not in paths and edge and "Live preparation while files change" in texts:
                    if not state["live"]:
                        self.assertIsNone(process.poll(), "writer should still be working when live state is displayed")
                        self.assertEqual(conversations[0].activity, "working")
                        state["live"] = True
                        (base / "reader-saw-live").touch()
                    if conversations[0].activity == "completed":
                        state["completed"] = True

            def keyboard(timeout=.25):
                if state["completed"] or time.monotonic() > deadline:
                    return "q"
                time.sleep(.02)
                return None  # no refresh key; all updates must be automatic

            try:
                with patch("tui.render", side_effect=observe), patch("tui.read_key", side_effect=keyboard), patch("tui.launch_codex") as launch, patch("ai_chat.cli_prefix", side_effect=AssertionError("standalone local reader must not invoke an AI CLI")), patch("tui.shutil.get_terminal_size", return_value=os.terminal_size((180, 45))), contextlib.redirect_stdout(output):
                    result = main([str(root), "--codex-home", str(codex), "--claude-home", str(base / "claude"), "--poll-interval", "0.1", "--file-poll-interval", "0.1", "--view", "conversations"])
                stdout, stderr = process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0, stderr.decode("utf-8", errors="replace"))
                self.assertEqual(result, 0)
                self.assertEqual(state, {"initial": True, "live": True, "completed": True})
                launch.assert_not_called()
                self.assertIn("READ-ONLY WATCH", output.getvalue())
                self.assertIn("saved turn: working", output.getvalue())
                self.assertIn("saved turn: completed", output.getvalue())
                self.assertFalse((root / ".agent-explain-chat.jsonl").exists())
                self.assertFalse((root / ".agent-explain-audit").exists())
                self.assertEqual({item.name for item in root.iterdir()}, {"main.py", "new_module.py"})
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=3)


if __name__ == "__main__":
    unittest.main()
