import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from parser import Event, context_text, parse_jsonl, parse_raw_lines, visible_events  # noqa: E402


class ParserTests(unittest.TestCase):
    def test_commands_are_hidden(self):
        events = parse_raw_lines("codex", ["准备读取项目", "PS> Get-ChildItem", "发现 README.md"])
        self.assertEqual([e.phase for e in events], ["preparation", "command", "result"])
        self.assertEqual(len(visible_events(events)), 2)

    def test_jsonl_and_context(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as handle:
            handle.write('{"agent":"claude","phase":"result","text":"MCP 工具已注册"}\n')
            name = handle.name
        events = parse_jsonl(name)
        self.assertIn("MCP", context_text(events))


if __name__ == "__main__":
    unittest.main()
