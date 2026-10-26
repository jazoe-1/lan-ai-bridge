import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import discover_conversations  # noqa: E402


class ConversationIndexTests(unittest.TestCase):
    def test_discovers_multiple_formats_for_one_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            root.mkdir()
            (root / "codex-session.jsonl").write_text(
                json.dumps({"agent": "codex", "phase": "result", "text": "built API"}) + "\n",
                encoding="utf-8",
            )
            transcripts = Path(folder) / "transcripts"
            transcripts.mkdir()
            (transcripts / "claude.jsonl").write_text(
                json.dumps({"cwd": str(root), "type": "user", "message": {"content": "review tree"}}) + "\n"
                + json.dumps({"cwd": str(root), "type": "assistant", "message": {"content": [{"text": "tree reviewed"}]}}) + "\n",
                encoding="utf-8",
            )
            conversations = discover_conversations(root, [transcripts], include_defaults=False)
            self.assertEqual(len(conversations), 2)
            self.assertTrue(any(item.agent == "claude" and item.message_count == 2 for item in conversations))

    def test_explicit_file_is_included_even_without_project_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            root.mkdir()
            transcript = Path(folder) / "outside.jsonl"
            transcript.write_text(json.dumps({"role": "user", "content": "hello"}) + "\n", encoding="utf-8")
            conversations = discover_conversations(root, explicit_files=[transcript], include_defaults=False)
            self.assertEqual(len(conversations), 1)


if __name__ == "__main__":
    unittest.main()
