import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from parser import Event  # noqa: E402
from tui import AgentSession, SessionStore, tail_jsonl  # noqa: E402


class LiveTests(unittest.TestCase):
    def test_agent_output_is_followed_while_process_runs(self):
        code = "import time; print('[preparation] first', flush=True); time.sleep(0.15); print('[result] second', flush=True)"
        command = f'"{sys.executable}" -u -c "{code}"'
        store = SessionStore()
        session = AgentSession("codex", command, store)
        session.start()
        deadline = time.time() + 5
        while time.time() < deadline and not any(event.text == "second" for event in store.snapshot()):
            time.sleep(0.05)
        texts = [event.text for event in store.snapshot()]
        self.assertIn("first", texts)
        self.assertIn("second", texts)
        session.stop()

    def test_jsonl_appends_are_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "live.jsonl"
            path.write_text(json.dumps({"agent": "claude", "phase": "result", "text": "initial"}) + "\n", encoding="utf-8")
            store = SessionStore()
            stop = threading.Event()
            ready = threading.Event()
            thread = threading.Thread(target=tail_jsonl, args=(path, store, stop, True, ready), daemon=True)
            thread.start()
            self.assertTrue(ready.wait(3), "append cursor should be established before writing")
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"agent": "claude", "phase": "result", "text": "live append"}) + "\n")
                handle.flush()
            deadline = time.time() + 3
            while time.time() < deadline and not any(event.text == "live append" for event in store.snapshot()):
                time.sleep(0.05)
            stop.set()
            thread.join(2)
            self.assertTrue(any(event.text == "live append" for event in store.snapshot()))


if __name__ == "__main__":
    unittest.main()
