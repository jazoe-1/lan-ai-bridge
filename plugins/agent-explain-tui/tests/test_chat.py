import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from tui import Chat  # noqa: E402


class ChatTests(unittest.TestCase):
    def test_followup_keeps_history(self):
        with tempfile.TemporaryDirectory() as folder:
            chat = Chat(Path(folder) / "chat.jsonl", None)
            first = chat.ask("MCP 是什么？", "[codex/result] MCP 工具已注册")
            second = chat.ask("它还能复用在哪里？", "[codex/result] MCP 工具已注册")
            self.assertTrue(first)
            self.assertIn("前面追问", second)
            self.assertEqual(len(chat.history), 2)


if __name__ == "__main__":
    unittest.main()
