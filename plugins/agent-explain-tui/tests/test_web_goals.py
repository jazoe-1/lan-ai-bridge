import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import TranscriptDecoder
from web_goals import WorkObjectives, pick_current_conversation


def codex_event(decoder, subtype, **payload):
    decoder.feed({"type": "event_msg", "payload": {"type": subtype, **payload}})


def codex_message(decoder, role, text):
    decoder.feed({"type": "response_item", "payload": {"type": "message", "role": role,
                  "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}]}})


def codex_session(path, thread, **extra):
    decoder = TranscriptDecoder(path)
    decoder.feed({"type": "session_meta", "payload": {"id": thread, **extra}})
    return decoder


class WorkObjectivesTests(unittest.TestCase):
    def setUp(self):
        self.objectives = WorkObjectives(include_defaults=False, include_project=False)

    def test_automatic_goal_continuation_keeps_last_real_request(self):
        decoder = codex_session(Path("rollout-main.jsonl"), "main")
        codex_event(decoder, "task_started", turn_id="first", root_turn_id="root")
        codex_message(decoder, "user", "<environment_context>context</environment_context>\n把所有未分配记录归到待处理。")
        codex_event(decoder, "task_complete", turn_id="first", root_turn_id="root")
        codex_event(decoder, "thread_goal_updated", threadId="main", goal={"threadId": "main", "status": "active", "objective": "核对全部未分配记录。", "updatedAt": 5})
        codex_event(decoder, "task_started", turn_id="continuation", root_turn_id="root")
        codex_message(decoder, "user", '<codex_internal_context source="goal_continuation">AUTO</codex_internal_context>')
        codex_event(decoder, "task_complete", turn_id="first", root_turn_id="root")
        conversation = decoder.conversation(1)
        objective = self.objectives.describe(conversation)
        self.assertEqual(conversation.activity, "working")
        self.assertEqual(conversation.title, "把所有未分配记录归到待处理。")
        self.assertEqual(objective["goal"]["text"], "核对全部未分配记录。")
        self.assertEqual(objective["goal"]["updated_at"], 5000)
        self.assertEqual(objective["request"]["text"], conversation.title)
        self.assertEqual(objective["request"]["message_id"], 0)
        self.assertEqual(objective["request_kind"], "previous_request")

    def test_claude_tool_events_and_short_steering_do_not_replace_objective(self):
        decoder = TranscriptDecoder(Path(".claude/projects/demo/session.jsonl"))
        decoder.feed({"type": "user", "message": {"content": "确认报表支持整月对账，并补齐失败提示。"}})
        decoder.feed({"type": "assistant", "message": {"content": "先核对对账入口。", "stop_reason": "end_turn"}})
        self.assertEqual(decoder.conversation(1).activity, "completed")
        decoder.feed({"type": "user", "message": {"content": "请继续。"}})
        decoder.feed({"type": "user", "message": {"content": "<task-notification>任务完成</task-notification>"}})
        decoder.feed({"type": "user", "isMeta": True, "message": {"content": "这条是内部信息"}})
        decoder.feed({"type": "user", "message": {"content": [{"type": "tool_result", "content": "HIDDEN"}]}})
        conversation = decoder.conversation(2)
        objective = self.objectives.describe(conversation)
        self.assertEqual(conversation.activity, "working")
        self.assertEqual(objective["request"]["text"], conversation.title)
        self.assertEqual(objective["follow_up"]["text"], "请继续。")
        self.assertEqual(objective["follow_up"]["message_id"], 2)
        self.assertTrue(objective["request"]["carried_forward"])
        decoder.feed({"type": "user", "message": {"content": "<system-reminder>context</system-reminder>\n请先处理导出的数字格式。"}})
        objective = self.objectives.describe(decoder.conversation(2))
        self.assertEqual(objective["request_kind"], "current_turn")
        self.assertEqual(objective["request"]["text"], "请先处理导出的数字格式。")
        decoder.feed({"type": "assistant", "message": {"content": "我会检查导出模块。", "stop_reason": "tool_use"}})
        self.assertEqual(decoder.conversation(2).events[-1].phase, "preparation")

    def test_goal_database_reads_exact_native_thread_and_live_wal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scope = root / "sessions"
            scope.mkdir()
            decoder = codex_session(scope / "rollout-main.jsonl", "main", session_id="legacy alias")
            codex_event(decoder, "thread_goal_updated", threadId="main", goal={"threadId": "main", "status": "active", "objective": "Older record"})
            conversation = decoder.conversation(1)
            reader = WorkObjectives(codex_home=root, conversation_roots=[])
            self.assertEqual(reader.describe(conversation)["goal"]["source"], "transcript")
            with closing(sqlite3.connect(root / "goals_1.sqlite")) as writer:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, objective TEXT, status TEXT, updated_at_ms INTEGER)")
                writer.executemany("INSERT INTO thread_goals VALUES (?, ?, ?, ?)", [
                    ("main", "Native goal", "active", 1234), ("legacy alias", "Different thread", "paused", 4567),
                ])
                writer.commit()
                self.assertEqual(reader.describe(conversation)["goal"]["text"], "Native goal")
                writer.execute("UPDATE thread_goals SET status = 'paused', updated_at_ms = 2456 WHERE thread_id = 'main'")
                writer.commit()
                self.assertEqual(reader.describe(conversation)["goal"]["status"], "paused")
                other = codex_session(root / "other.jsonl", "main").conversation(2)
                self.assertIsNone(reader.describe(other)["goal"])
                child = codex_session(scope / "rollout-child.jsonl", "child", session_id="main", parent_thread_id="main").conversation(3)
                self.assertIsNone(reader.describe(child)["goal"])
                writer.execute("DELETE FROM thread_goals WHERE thread_id = 'main'")
                writer.commit()
                self.assertIsNone(reader.describe(conversation)["goal"])

    def test_overview_prefers_latest_main_dialogue_across_agents(self):
        codex = codex_session(Path("rollout-main.jsonl"), "main").conversation(1)
        child = codex_session(Path("rollout-child.jsonl"), "child", session_id="main", parent_thread_id="main").conversation(3)
        claude = TranscriptDecoder(Path(".claude/session.jsonl")).conversation(2)
        self.assertIs(pick_current_conversation([codex, child, claude]), claude)
        self.assertIs(pick_current_conversation([child]), child)
        self.assertIsNone(pick_current_conversation([]))
        self.assertEqual(self.objectives.describe(claude)["request_kind"], "none")

        continuation = codex_session(Path("rollout-unknown.jsonl"), "unknown")
        codex_message(continuation, "user", "继续")
        only_steering = self.objectives.describe(continuation.conversation(4))
        self.assertIsNone(only_steering["request"])
        self.assertEqual(only_steering["follow_up"]["text"], "继续")
