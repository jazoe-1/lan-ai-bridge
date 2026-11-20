import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import TranscriptDecoder
from project_audit import scan_project
from web_turns import TurnWork


def emit(decoder, kind, payload):
    decoder.feed({"type": kind, "timestamp": "2026-11-20T08:00:00Z", "payload": payload})


def event(decoder, subtype, **values):
    emit(decoder, "event_msg", {"type": subtype, **values})


def tool(decoder, call, name, args, output):
    emit(decoder, "response_item", {"type": "custom_tool_call", "call_id": call, "name": name, "input": args})
    emit(decoder, "response_item", {"type": "custom_tool_call_output", "call_id": call, "output": output})


def index(audit):
    incoming = {}
    for edge in audit.dependencies:
        incoming.setdefault(edge["to"], []).append(edge)
    return {"audit": audit, "paths": {f.path: f for f in audit.files}, "incoming": incoming}


def wrapped(name, value):
    return "text(await tools."+name+"("+json.dumps(value)+"));"


def tool_blocks(result):
    return [{"type": "input_text", "text": "Script completed\nWall time 0.1 seconds\nOutput:"}, {"type": "input_text", "text": result}]


class TurnWorkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.decoder = TranscriptDecoder(self.root / "rollout-test.jsonl")
        emit(self.decoder, "session_meta", {"id": "thread", "cwd": str(self.root)})
        self.work = TurnWork(self.root)
        test_git = patch.object(self.work, "_git", return_value=None)
        test_git.start()
        self.addCleanup(test_git.stop)

    def test_turn_uses_native_success_and_keeps_validation_distinct_from_prose(self):
        (self.root / "service.py").write_text("VALUE = 2\n", encoding="utf-8")
        (self.root / "caller.py").write_text("import service\n", encoding="utf-8")
        (self.root / "other.py").write_text("VALUE = 3\n", encoding="utf-8")
        event(self.decoder, "task_started", turn_id="one")
        event(self.decoder, "user_message", message="加一项检查")
        patch_text = "*** Begin Patch\n*** Update File: service.py\n@@\n-VALUE = 1\n+VALUE = 2\n*** End Patch"
        tool(self.decoder, "edit", "exec", "text(await tools.apply_patch(`"+patch_text+"`));", tool_blocks("{}"))
        tool(self.decoder, "failed-edit", "exec", wrapped("apply_patch", patch_text.replace("service.py", "other.py")), tool_blocks('error'))
        tool(self.decoder, "test", "exec", "text(await tools.exec_command({cmd:'python -B -m unittest',yield_time_ms:1000}));", tool_blocks('{"exit_code":0,"output":"OK"}'))
        tool(self.decoder, "failed-test", "exec_command", {"cmd": "pytest"}, "Process exited with code 1\nOutput:\nFAILED")
        tool(self.decoder, "ambiguous", "exec_command", {"cmd": "pytest; echo checks"}, "Process exited with code 0")
        event(self.decoder, "agent_message", message="仍需核对打包后的输出。")
        event(self.decoder, "task_complete", turn_id="one")
        event(self.decoder, "task_started", turn_id="two")
        c = self.decoder.conversation(5)
        project = index(scan_project(self.root))
        data = self.work.view(c, project, "one")
        self.assertEqual(data["turn"]["request"], "加一项检查")
        self.assertEqual(data["turn"]["reported_pending"], ["仍需核对打包后的输出。"])
        self.assertEqual([check["status"] for check in data["turn"]["checks"]], ["passed", "failed"])
        self.assertEqual([(row["path"], row["basis"]) for row in data["changes"]], [("service.py", "tool_record")])
        self.assertIn("caller.py", {row["module"] for row in data["affected"]})
        self.assertIn("+VALUE = 2", self.work.diff(c, project, "one", "service.py", "tool_record")["text"])
        with self.assertRaises(KeyError):
            self.work.diff(c, project, "one", "../private.py", "tool_record")

    def test_two_scans_compare_observed_changes_and_stable_duplicate_identity(self):
        original = "def current(n):\n    total = 0\n    for item in range(n):\n        total += item\n    return total\n"
        (self.root / "a.py").write_text(original, encoding="utf-8")
        (self.root / "b.py").write_text(original.replace("current", "copy"), encoding="utf-8")
        event(self.decoder, "task_started", turn_id="old")
        older = index(scan_project(self.root))
        self.work.observe(self.decoder.conversation(5), older["audit"])
        self.assertFalse(self.work.view(self.decoder.conversation(5), older)["baseline"])
        event(self.decoder, "task_complete", turn_id="old")
        event(self.decoder, "task_started", turn_id="new")
        c = self.decoder.conversation(6)
        self.work.observe(c, older["audit"])
        (self.root / "a.py").write_text("# New header\n"+original, encoding="utf-8")
        shifted = index(scan_project(self.root))
        self.work.observe(c, shifted["audit"])
        data = self.work.view(c, shifted)
        self.assertTrue(data["baseline"])
        self.assertEqual(data["changes"][0]["basis"], "observed")
        self.assertEqual(data["new_duplicate_total"], 0)
        self.assertIn("+# New header", self.work.diff(c, shifted, "new", "a.py", "observed")["text"])
        (self.root / "c.py").write_text(original.replace("current", "other"), encoding="utf-8")
        added = index(scan_project(self.root))
        self.work.observe(c, added["audit"])
        self.assertGreater(self.work.view(c, added)["new_duplicate_total"], 0)


if __name__ == "__main__":
    unittest.main()
