import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import ConversationMonitor, TranscriptDecoder, _within, discover_conversations
from parser import Event
from tui import SessionStore, main, wrap, cell_width


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def codex_meta(project, identifier="existing"):
    return {"type": "session_meta", "payload": {"id": identifier, "cwd": str(project)}}


def codex_message(text, role="assistant", phase="final_answer"):
    return {"timestamp": "2026-10-07T03:00:00Z", "type": "response_item", "payload": {"type": "message", "role": role, "phase": phase, "content": [{"type": "output_text", "text": text}]}}


class ExistingSessionTests(unittest.TestCase):
    def test_native_codex_messages_and_completed_items_deduplicate(self):
        decoder = TranscriptDecoder(Path("rollout-test.jsonl"))
        decoder.feed(codex_meta("F:/AI/newP"))
        decoder.feed({"type": "event_msg", "payload": {"type": "user_message", "message": "为什么 MCP？"}})
        decoder.feed(codex_message("为什么 MCP？", "user"))
        decoder.feed(codex_message("准备检查目录"))
        decoder.feed({"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "AgentMessage", "id": "1", "phase": "commentary", "content": [{"type": "Text", "text": "准备检查目录"}]}}})
        decoder.feed({"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "DO_NOT_SHOW_COMMAND"}})
        decoder.feed({"type": "response_item", "payload": {"type": "reasoning", "summary": "DO_NOT_SHOW_THINKING"}})
        decoder.feed(codex_message("已完成"))
        decoder.feed({"type": "event_msg", "payload": {"type": "agent_message", "message": "已完成"}})
        conversation = decoder.conversation(0)
        self.assertEqual([e.text for e in conversation.events], ["为什么 MCP？", "准备检查目录", "已完成"])
        self.assertEqual([e.phase for e in conversation.events], ["chat", "preparation", "result"])
        self.assertEqual([e.role for e in conversation.events], ["user", "assistant", "assistant"])
        self.assertTrue(all(e.conversation_id == "existing" for e in conversation.events))

    def test_repeated_user_questions_are_kept_as_separate_turns(self):
        decoder = TranscriptDecoder(Path("rollout-test.jsonl"))
        for _ in range(2):
            decoder.feed({"type": "event_msg", "payload": {"type": "user_message", "message": "再解释一次"}})
            decoder.feed(codex_message("再解释一次", "user"))
        self.assertEqual(len(decoder.events), 2)

    def test_claude_skips_tool_blocks_and_thinking(self):
        decoder = TranscriptDecoder(Path(".claude/projects/p/old.jsonl"))
        decoder.feed({"type": "assistant", "cwd": "/Users/me/project", "sessionId": "old", "gitBranch": "feature/bridge", "uuid": "a", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "HIDDEN"}, {"type": "tool_use", "name": "Bash", "input": {"command": "HIDDEN"}}, {"type": "text", "text": "已实现只读接口"}]}})
        decoder.feed({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "HIDDEN"}]}})
        self.assertEqual([e.text for e in decoder.events], ["已实现只读接口"])
        self.assertEqual(decoder.branch, "feature/bridge")

    def test_existing_history_and_appended_messages_reach_store_without_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            project.mkdir()
            path = Path(folder) / ".codex/sessions/old.jsonl"
            write_rows(path, [codex_meta(project), codex_message("已有结果")])
            monitor = ConversationMonitor(project, codex_home=Path(folder)/".codex", claude_home=Path(folder)/".claude")
            store = SessionStore()
            monitor.poll()
            store.replace_transcripts(monitor.snapshot())
            self.assertEqual([e.text for e in store.snapshot()], ["已有结果"])
            monitor.start(store.replace_transcripts, interval=0.05)
            try:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(codex_message("新追加结果"), ensure_ascii=False) + "\n")
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline and len(store.snapshot()) < 2:
                    time.sleep(0.02)
                self.assertEqual([e.text for e in store.snapshot()], ["已有结果", "新追加结果"])
                self.assertEqual(len(monitor.snapshot()[0].events), 2)
            finally:
                monitor.stop()

    def test_new_sessions_created_after_start_are_discovered(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            project.mkdir()
            monitor = ConversationMonitor(project, codex_home=Path(folder)/".codex", claude_home=Path(folder)/".claude")
            monitor.poll()
            self.assertEqual(monitor.snapshot(), [])
            write_rows(Path(folder)/".codex/sessions/new.jsonl", [codex_meta(project), codex_message("新会话")])
            monitor.poll()
            self.assertEqual(monitor.snapshot()[0].events[0].text, "新会话")

    def test_mixed_global_directory_does_not_import_other_projects(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            project.mkdir()
            source = Path(folder) / "sessions"
            write_rows(source/"ours.jsonl", [codex_meta(project), codex_message("OURS")])
            write_rows(source/"other.jsonl", [codex_meta(str(project)+"-other"), codex_message("OTHER")])
            result = discover_conversations(project, [source], include_defaults=False)
            self.assertEqual([c.events[0].text for c in result], ["OURS"])
            result = discover_conversations(project, explicit_files=[source/"other.jsonl"], include_defaults=False)
            self.assertTrue(any(c.events[0].text == "OTHER" for c in result))

    def test_large_file_beyond_old_8mb_limit_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"codex-session.jsonl"
            write_rows(path, [codex_meta(root), {"type": "response_item", "payload": {"type": "function_call_output", "output": "x" * (8 * 1024 * 1024 + 1)}}, codex_message("大文件末尾消息")])
            result = discover_conversations(root, include_defaults=False)
            self.assertEqual(result[0].events[0].text, "大文件末尾消息")

    def test_partial_utf8_record_and_malformed_line_do_not_break_following(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"codex-session.jsonl"
            write_rows(path, [codex_meta(root)])
            monitor = ConversationMonitor(root, include_defaults=False)
            monitor.poll()
            data = (json.dumps(codex_message("中文消息"), ensure_ascii=False) + "\n").encode("utf-8")
            split = data.index("中".encode("utf-8")) + 1
            with path.open("ab") as handle:
                handle.write(data[:split])
            monitor.poll()
            self.assertEqual(monitor.snapshot(), [])
            with path.open("ab") as handle:
                handle.write(data[split:] + b"invalid complete line\n")
                handle.write((json.dumps(codex_message("后续消息"), ensure_ascii=False)+"\n").encode("utf-8"))
            monitor.poll()
            self.assertEqual([e.text for e in monitor.snapshot()[0].events], ["中文消息", "后续消息"])

    def test_truncation_and_replacement_replace_old_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"claude-session.jsonl"
            write_rows(path, [{"role":"user", "content":"old message"}])
            monitor = ConversationMonitor(root, include_defaults=False)
            monitor.poll()
            write_rows(path, [{"role":"user", "content":"new"}])
            monitor.poll()
            self.assertEqual([e.text for e in monitor.snapshot()[0].events], ["new"])
            replacement = root/"temp"
            write_rows(replacement, [{"role":"user", "content":"new file content longer"}])
            os.replace(replacement, path)
            monitor.poll()
            self.assertEqual([e.text for e in monitor.snapshot()[0].events], ["new file content longer"])

    def test_custom_home_and_archive_are_detected_with_no_log_argument(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)/"project"
            root.mkdir()
            custom = Path(folder)/"custom-home"
            write_rows(custom/"archived_sessions/old.jsonl", [codex_meta(root), codex_message("archived")])
            with patch.dict(os.environ, {"CODEX_HOME":str(custom), "CLAUDE_CONFIG_DIR":str(Path(folder)/"no-claude")}):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(main(["--project-root", str(root), "--list-sessions"]), 0)
                items = json.loads(out.getvalue())
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["messages"], 1)

    def test_more_than_200_project_sessions_are_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index in range(205):
                write_rows(root/f"session-{index}.jsonl", [{"role":"user", "content":str(index)}])
            self.assertEqual(len(discover_conversations(root, include_defaults=False)), 205)

    def test_independent_chat_is_excluded_and_user_history_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            chat = root/".agent-explain-chat.jsonl"
            write_rows(chat, [{"role":"user", "content":"independent question"}])
            source = root/"session.jsonl"
            write_rows(source, [{"role":"user", "content":"real question"}])
            before = source.read_bytes()
            monitor = ConversationMonitor(root, include_defaults=False, excluded_files=[chat])
            monitor.poll()
            monitor.poll()
            self.assertEqual(len(monitor.snapshot()), 1)
            self.assertEqual(source.read_bytes(), before)

    def test_windows_paths_and_chinese_wrapping(self):
        self.assertTrue(_within(r"f:\AI\newP\src", r"F:\AI\newP"))
        self.assertFalse(_within(r"F:\AI\newP-other", r"F:\AI\newP"))
        self.assertTrue(_within("/Users/me/project/src", "/Users/me/project"))
        self.assertFalse(_within("/Users/me/Project", "/Users/me/project"))
        self.assertTrue(all(cell_width(line) <= 10 for line in wrap("中文项目使用MCP服务", 10)))

    def test_existing_session_can_change_into_this_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)/"project"
            root.mkdir()
            path = Path(folder)/".codex/sessions/existing.jsonl"
            write_rows(path, [codex_meta(Path(folder)/"other"), codex_message("original context")])
            monitor = ConversationMonitor(root, codex_home=Path(folder)/".codex", claude_home=Path(folder)/".claude")
            monitor.poll()
            self.assertEqual(monitor.snapshot(), [])
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"type":"turn_context", "payload":{"cwd":str(root)}})+"\n")
                handle.write(json.dumps(codex_message("now working on project"))+"\n")
            monitor.poll()
            self.assertEqual([e.text for e in monitor.snapshot()[0].events], ["original context", "now working on project"])

    def test_store_replaces_imports_without_duplicating_or_losing_local_chat(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            write_rows(root/"session.jsonl", [{"role":"user", "content":"saved question"}])
            conversations=discover_conversations(root, include_defaults=False)
            store=SessionStore()
            store.add(Event("独立AI", "chat", "independent answer"))
            store.replace_transcripts(conversations)
            store.replace_transcripts(conversations)
            self.assertEqual([e.text for e in store.snapshot()], ["saved question", "independent answer"])

    def test_tui_follows_native_existing_session_while_user_types_followup(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)/"project"
            project.mkdir()
            codex=Path(folder)/".codex"
            source=codex/"sessions/old.jsonl"
            write_rows(source, [codex_meta(project), codex_message("已有对话已读取")])
            calls=0
            output=io.StringIO()

            def keyboard(timeout=0.25):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return "c"
                if calls == 2:
                    with source.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(codex_message("输入追问时仍收到消息"),ensure_ascii=False)+"\n")
                    return "M"
                if calls >= 3:
                    time.sleep(0.06)
                if calls == 8:
                    return "\x1b"
                if calls == 9:
                    return "o"
                if calls == 10:
                    return "q"
                return None

            with patch("tui.read_key", side_effect=keyboard), patch("tui.shutil.get_terminal_size", return_value=os.terminal_size((140,32))), contextlib.redirect_stdout(output):
                result=main(["--project-root",str(project),"--codex-home",str(codex),"--claude-home",str(Path(folder)/".claude"),"--poll-interval","0.1"])
            self.assertEqual(result,0)
            self.assertIn("已有对话已读取",output.getvalue())
            self.assertIn("输入追问时仍收到消息",output.getvalue())
            self.assertIn("CONVERSATIONS",output.getvalue())


if __name__ == "__main__":
    unittest.main()
