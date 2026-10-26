import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from ai_chat import AssistantError, AssistantRunner, assistant_argv, readable_answer
from explain import explain_text
from tui import Chat, SessionStore, render, viewport_context
from parser import Event


class IndependentAITests(unittest.TestCase):
    def test_codex_json_keeps_only_readable_answer(self):
        output = "\n".join(json.dumps(row) for row in [
            {"type": "item.completed", "item": {"type": "command_execution", "command": "HIDDEN"}},
            {"type": "item.completed", "item": {"type": "reasoning", "text": "HIDDEN"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "协议让 AI 发现工具。"}},
        ])
        self.assertEqual(readable_answer(output, "codex"), "协议让 AI 发现工具。")

    def test_claude_json_failure_is_not_treated_as_answer(self):
        self.assertEqual(readable_answer('{"result":"目的清楚","is_error":false}', "claude"), "目的清楚")
        with self.assertRaises(AssistantError):
            readable_answer('{"result":"登录失败","is_error":true}', "claude")

    def test_new_ephemeral_sessions_do_not_resume_main(self):
        with patch("ai_chat.cli_prefix", return_value=["cli"]):
            codex = assistant_argv("codex")
            claude = assistant_argv("claude")
        self.assertIn("--ephemeral", codex)
        self.assertIn("read-only", codex)
        self.assertIn("--ignore-user-config", codex)
        self.assertIn("--no-session-persistence", claude)
        self.assertEqual(claude[claude.index("--tools") + 1], "")
        self.assertNotIn("resume", codex)
        self.assertNotIn("--resume", claude)
        self.assertNotIn("--continue", claude)

    def test_actual_subprocess_handles_chinese_input_and_separate_cwd(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "worker.py"
            worker.write_text("import sys, os, json\ntext = sys.stdin.read()\nprint(json.dumps({'result': '已阅读：' + text + '\\n工作目录：' + os.getcwd()}, ensure_ascii=False))\n", encoding="utf-8")
            command = subprocess.list2cmdline([sys.executable, "-B", str(worker)]) if os.name == "nt" else __import__("shlex").join([sys.executable, "-B", str(worker)])
            runner = AssistantRunner(command=command)
            answer = runner.ask("中文追问")
            self.assertIn("已阅读：中文追问", answer)
            self.assertIn("agent-explain-", answer)
            self.assertNotIn(os.getcwd(), answer)
            runner.close()

    def test_nonzero_exit_does_not_present_stderr_as_ai_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "fail.py"
            worker.write_text("import sys\nprint('PRIVATE_DIAGNOSTIC', file=sys.stderr)\nraise SystemExit(2)\n")
            argv = [sys.executable, "-B", str(worker)]
            command = subprocess.list2cmdline(argv) if os.name == "nt" else __import__("shlex").join(argv)
            chat = Chat(Path(folder) / "chat.jsonl", command)
            answer = chat.ask("解释 MCP", "MCP 工具")
            self.assertIn("本地知识卡", answer)
            self.assertIn("退出码 2", answer)
            self.assertNotIn("PRIVATE_DIAGNOSTIC", answer)
            chat.close()

    def test_close_terminates_owned_explanation_process(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "slow.py"
            worker.write_text("import time\ntime.sleep(30)\n")
            argv = [sys.executable, "-B", str(worker)]
            command = subprocess.list2cmdline(argv) if os.name == "nt" else __import__("shlex").join(argv)
            runner = AssistantRunner(command=command)
            errors = []
            def ask():
                try:
                    runner.ask("等待")
                except AssistantError as exc:
                    errors.append(str(exc))
            thread = threading.Thread(target=ask)
            thread.start()
            deadline = time.monotonic() + 3
            while runner._process is None and time.monotonic() < deadline:
                time.sleep(0.01)
            process = runner._process
            self.assertIsNotNone(process)
            runner.close()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertIsNotNone(process.poll())
            self.assertTrue(errors)

    def test_chat_view_visible_when_knowledge_disabled_and_agent_filtered(self):
        with tempfile.TemporaryDirectory() as folder:
            chat = Chat(Path(folder) / "chat.jsonl", None)
            chat.ask("MCP 是什么", "MCP")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                render(SessionStore(), chat, "codex", 0, Path(folder), "chat", False, [], None)
            self.assertIn("MCP 是什么", output.getvalue())
            self.assertIn("非 AI 模型", output.getvalue())
            chat.close()

    def test_knowledge_card_distinguishes_boundary_and_reuse_with_diagram(self):
        card = explain_text("MCP")
        self.assertIn("关系：AI -> MCP", card)
        self.assertIn("边界：MCP 统一接口", card)
        self.assertIn("复用：文件访问", card)

    def test_followup_can_use_an_old_message_when_history_is_scrolled(self):
        events = [Event("codex", "result", f"历史步骤 {i}") for i in range(50)]
        context = viewport_context(events, 30, 110, 20)
        self.assertTrue(context)
        self.assertNotIn("历史步骤 49", "\n".join(e.text for e in context))
        self.assertIn("历史步骤 19", "\n".join(e.text for e in context))


if __name__ == "__main__":
    unittest.main()
