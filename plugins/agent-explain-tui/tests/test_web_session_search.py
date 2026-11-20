from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1]))
from conversation_index import Conversation
from parser import Event
from web_session_search import SessionPins, SessionSearch, conversation_key


class TestSessionSearch(unittest.TestCase):
    def test_unicode_phrase_returns_original_snippet_and_visible_message_id(self):
        path = Path('somewhere') / 'conversation.jsonl'
        conversation = Conversation(path, 'codex', '旧会话', [
            Event('codex', 'command', 'hidden argument Straße'),
            Event('codex', 'result', 'hidden context Straße', role='user'),
            Event('codex', 'result', '确认🥭 Straße 大小寫。', role='assistant'),
        ], context_events=frozenset({1}))
        result = SessionSearch().search([conversation], 'STRASSE 大小寫')
        self.assertEqual(result['total'], 1)
        match = result['items'][0]
        self.assertEqual(match['session_id'], conversation_key(path))
        self.assertEqual(match['message_id'], 1)
        self.assertEqual(match['before'], '确认🥭 ')
        self.assertEqual(match['match'], 'Straße 大小寫')
        self.assertEqual(match['after'], '。')
        self.assertEqual(match['source'], str(path))

    def test_pagination_and_live_changes_invalidate_a_cached_page(self):
        path = Path('current.jsonl')
        previous = Conversation(path, 'claude', '当前会话', [
            Event('claude', 'result', 'alpha oldest'),
            Event('claude', 'preparation', 'Alpha newer'),
        ])
        search = SessionSearch()
        self.assertEqual(search.search([previous], 'alpha', limit=1)['items'][0]['message_id'], 1)
        page = search.search([previous], 'alpha', offset=1, limit=1)
        self.assertEqual(page['total'], 2)
        self.assertEqual(page['items'][0]['message_id'], 0)
        updated = Conversation(path, 'claude', '当前会话', [*previous.events, Event('claude', 'result', 'ALPHA live')])
        result = search.search([updated], 'alpha', limit=1)
        self.assertEqual((result['total'], result['items'][0]['message_id']), (3, 2))
        self.assertEqual(search.search([], 'alpha', limit=1)['total'], 0)


class TestSessionPins(unittest.TestCase):
    def test_pins_persist_across_server_instances_and_removals(self):
        with TemporaryDirectory() as storage:
            path = Path(storage) / 'reader' / 'session-pins.json'
            older, newer = 'a' * 24, 'b' * 24
            pins = SessionPins(path)
            self.assertEqual(pins.snapshot(), [])
            self.assertEqual(pins.set(older, True), [older])
            self.assertEqual(pins.set(newer, True), [newer, older])
            reopened = SessionPins(path)
            self.assertEqual(reopened.snapshot(), [newer, older])
            self.assertEqual(reopened.set(older, True), [newer, older])
            self.assertEqual(reopened.set(newer, False), [older])
            self.assertEqual(SessionPins(path).snapshot(), [older])
            with self.assertRaises(ValueError):
                reopened.set('arbitrary value', True)
            with self.assertRaises(ValueError):
                reopened.set(older, 'false')
