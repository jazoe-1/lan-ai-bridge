import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from project_audit import Audit, FileRecord
from web_duplicate_review import DuplicateReview, duplicate_candidate_ids


def snapshot(project, *, shift=0, body="    return value * 2"):
    text = "\n" * shift + f"def double(value):\n{body}\n"
    module = "app/engine.py"
    backup = "app/backup.py"

    def file(path, content, entries=()):
        return FileRecord(path, "source", status="read", digest=hashlib.sha256(content.encode()).hexdigest(),
                          lines=len(content.splitlines()), text=content, entries=list(entries))

    paths = {path: file(path, text) for path in (module, backup, "tests/two.py", "tests/one.py")}
    paths["main.py"] = file("main.py", "from app.engine import double\nif __name__ == '__main__':\n    double(3)\n", [2])
    dependency = {"from": "main.py", "to": module, "line": 1, "kind": "python-import"}
    call = {"from": "main.py", "to": module, "line": 3, "kind": "static-call", "symbol": "double",
            "definition_line": shift + 1, "owner": "<module>"}

    def candidate(first, second):
        return {"kind": "same-implementation", "confidence": "high", "reason": "函数结构一致",
                "members": [{"path": name, "line": shift+1, "end": shift+2, "symbol": "double"} for name in (first, second)]}

    audit = Audit(str(project), files=list(paths.values()), dependencies=[dependency], call_edges=[call],
                  duplicates=[candidate("tests/two.py", "tests/one.py"), candidate(module, backup)], complete=True)
    return {"audit": audit, "paths": paths, "incoming": {module: [dependency]}}


class DuplicateReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "project"
        self.project.mkdir()
        self.storage = Path(temporary.name) / "reader-data"
        self.review = DuplicateReview(self.storage, self.project)
        self.index = snapshot(self.project)

    def test_ranking_filters_recent_paths_and_explains_static_entry_relationship(self):
        initial = self.review.queue(self.index)
        self.assertEqual(initial["total"], 2)
        self.assertEqual(initial["items"][0]["priority"]["entry"], {"path": "main.py", "target": "app/engine.py", "depth": 1, "documented": False})
        observed = self.review.queue(self.index, recent_paths={"tests/two.py"}, recent_label="本轮观察到", recent_only=True)
        self.assertEqual(observed["total"], 1)
        self.assertEqual(observed["recent_label"], "本轮观察到")
        self.assertEqual(observed["items"][0]["priority"]["recent_paths"], ["tests/two.py"])
        self.assertFalse(observed["items"][0]["priority"]["entry"])
        self.assertEqual(self.review.queue(self.index, offset=100, limit=1)["offset"], 1)
        self.index["paths"]["main.py"].entries.clear()
        self.index["documented_entries"] = {"main.py": {"path": "README.md", "line": 5}}
        with_document = DuplicateReview(self.storage, self.project)
        item = with_document.queue(self.index)["items"][0]
        self.assertTrue(item["priority"]["entry"]["documented"])
        side = with_document.compare(self.index, None, item["id"])["right"]
        self.assertEqual(side["entry_route"]["document"]["path"], "README.md")

    def test_compare_returns_line_ranges_and_resolved_call_evidence(self):
        item = self.review.queue(self.index)["items"][0]
        sides = self.review.compare(self.index, None, item["id"], left_slot=1, right_slot=0)
        self.assertEqual(sides["left"]["path"], "app/engine.py")
        self.assertEqual(sides["left"]["lines"][-1], {"line": 2, "text": "    return value * 2", "candidate": True})
        self.assertEqual(sides["left"]["calls"][0]["line"], 3)
        self.assertEqual(sides["left"]["imports"][0]["line"], 1)
        self.assertEqual(sides["left"]["entry_route"]["steps"][0]["from"], "main.py")
        self.assertEqual(sides["right"]["call_total"], 0)
        with self.assertRaises(ValueError):
            self.review.compare(self.index, None, item["id"], left_slot=1, right_slot=1)

    def test_decisions_survive_reload_and_line_moves_but_not_edited_evidence(self):
        candidate = self.review.queue(self.index)["items"][0]
        identity = candidate["id"]
        self.assertIn(identity, duplicate_candidate_ids(self.index["audit"]))
        self.review.decide(self.index, None, identity, "intentional")
        self.assertEqual(self.review.queue(self.index)["total"], 1)
        self.assertFalse(list(self.project.iterdir()))
        fresh = DuplicateReview(self.storage, self.project)
        shifted = snapshot(self.project, shift=4)
        self.assertEqual(set(duplicate_candidate_ids(self.index["audit"])), set(duplicate_candidate_ids(shifted["audit"])))
        saved = fresh.queue(shifted, status="intentional")["items"]
        self.assertEqual([(item["id"], item["members"][0]["line"]) for item in saved], [(identity, 5)])
        different_project = DuplicateReview(self.storage, self.project.with_name("other"))
        self.assertEqual(different_project.queue(shifted, status="intentional")["total"], 0)
        edited = snapshot(self.project, body="    return value * 3")
        self.assertEqual(fresh.queue(edited)["total"], 2)
        with self.assertRaises(RuntimeError):
            fresh.decide(edited, None, identity, "merge")
        fresh.decide(shifted, None, identity, "pending")
        self.assertEqual(fresh.queue(shifted)["total"], 2)
