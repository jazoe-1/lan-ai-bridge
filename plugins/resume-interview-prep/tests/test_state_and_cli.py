"""End-to-end tests for dynamic resume diffing, mastery progression, CLI, and launchers."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

import cli


RESUME_V1 = """# 候选人简历 v1

## 核心项目

### 1. Rag2 文档平台（`rag_demo`）
- 基于 FastAPI + Redis/RQ 实现 7 阶段 RAG 文档预处理与父子块切分。
"""

RESUME_V2 = """# 候选人简历 v2

## 核心项目

### 1. Rag2 文档平台（`rag_demo`）
- 基于 FastAPI + Redis/RQ 实现 7 阶段 RAG 文档预处理与父子块切分。

### 2. 昇腾 910B 压测（`bench_demo`）
- 在昇腾 910B 上实测 Qwen3.8-27B TTFT 491ms 与 1->4->10 并发瓶颈。
"""


class StateAndCliTests(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(argv)
        return code, buf.getvalue()

    def test_dynamic_resume_change_updates_priorities_and_mastery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resume_file = root / "resume.md"
            state_file = root / "state.json"
            guide_file = root / "guide.md"
            json_file = root / "guide.json"
            repo = root / "rag_demo"
            repo.mkdir()
            (repo / "pipeline.py").write_text("def merge_parent_chunks(x):\n    return x\n", encoding="utf-8")

            # 1. First analyze on V1
            resume_file.write_text(RESUME_V1, encoding="utf-8")
            code, _ = self._run_cli([
                "analyze", str(resume_file),
                "--search-root", str(root),
                "--state", str(state_file),
                "--out", str(guide_file),
                "--json-out", str(json_file),
            ])
            self.assertEqual(code, 0)
            data1 = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertTrue(data1["delta"]["is_first_run"])
            self.assertGreaterEqual(data1["summary"]["p0_count"], 1)
            self.assertIn("rag-chunking-pipeline", [c["topic_id"] for c in data1["knowledge_cards"]])
            self.assertIn("merge_parent_chunks", guide_file.read_text(encoding="utf-8"))

            # 2. Mark existing topics mastered
            for tid in ("rag-chunking-pipeline", "async-backend-fastapi-queue"):
                c2, _ = self._run_cli(["mark", tid, "mastered", "--note", "已复盘源码", "--state", str(state_file)])
                self.assertEqual(c2, 0)

            # 3. Edit resume to V2 (adds Ascend 910B project) -> diff detects exact delta
            resume_file.write_text(RESUME_V2, encoding="utf-8")
            c_diff, diff_out = self._run_cli(["diff", str(resume_file), "--state", str(state_file), "--json"])
            self.assertEqual(c_diff, 0)
            diff_data = json.loads(diff_out)
            self.assertTrue(diff_data["resume_changed"])
            self.assertEqual(diff_data["added_claims_count"], 1)
            self.assertEqual(diff_data["unchanged_claims_count"], 1)
            self.assertIn("ascend-910b-llm-ocr-bench", diff_data["added_topics"])

            # 4. Re-analyze V2 -> mastered old topics drop to DONE, newly added 910B rises to P0!
            c3, _ = self._run_cli([
                "analyze", str(resume_file),
                "--search-root", str(root),
                "--state", str(state_file),
                "--out", str(guide_file),
                "--json-out", str(json_file),
            ])
            self.assertEqual(c3, 0)
            data2 = json.loads(json_file.read_text(encoding="utf-8"))
            prio_by_id = {c["topic_id"]: c["priority"] for c in data2["knowledge_cards"]}
            self.assertEqual(prio_by_id["rag-chunking-pipeline"], "DONE")
            self.assertEqual(prio_by_id["ascend-910b-llm-ocr-bench"], "P0")

            # 5. Quiz command focuses on P0
            c_quiz, quiz_out = self._run_cli([
                "quiz", str(resume_file),
                "--state", str(state_file),
                "--priority", "P0",
            ])
            self.assertEqual(c_quiz, 0)
            self.assertIn("ascend-910b-llm-ocr-bench", quiz_out)
            self.assertNotIn("rag-chunking-pipeline", quiz_out)

            # 6. Watch executes cleanly with --max-updates 1
            c_watch, _ = self._run_cli([
                "watch", str(resume_file),
                "--state", str(state_file),
                "--out", str(guide_file),
                "--interval", "0.2",
                "--max-updates", "1",
            ])
            self.assertEqual(c_watch, 0)

            # 7. init-map auto-discovers matching folders
            map_out = root / "projects.json"
            c_map, _ = self._run_cli([
                "init-map", str(resume_file),
                "--search-root", str(root),
                "--out", str(map_out),
            ])
            self.assertEqual(c_map, 0)
            mp = json.loads(map_out.read_text(encoding="utf-8"))
            self.assertEqual(len(mp["projects"]), 2)
            self.assertEqual(mp["projects"][0]["paths"], [str(repo.resolve())])

    def test_launcher_scripts_exist_and_work(self) -> None:
        bin_dir = PLUGIN_DIR / "bin"
        self.assertTrue((bin_dir / "resume-prep").is_file())
        self.assertTrue((bin_dir / "resume-prep.cmd").is_file())
        if os.name != "nt":
            res = subprocess.run(
                [sys.executable, str(PLUGIN_DIR / "cli.py"), "--help"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0)
            self.assertIn("analyze", res.stdout)


if __name__ == "__main__":
    unittest.main()
