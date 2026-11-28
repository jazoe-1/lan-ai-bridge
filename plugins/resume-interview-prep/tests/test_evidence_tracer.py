"""Unit tests for read-only code & session evidence tracing reusing agent-explain-tui."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from evidence_tracer import redact, trace_resume_evidence
from resume_parser import parse_resume_text


MINI_RESUME = """# 候选人

## 核心项目

### 1. RAG 文档平台（`sample_rag`）
- 基于 FastAPI 构建 `chunk_documents` 语义切分与 `verify_citation_whitelist` 防幻觉引用白名单校验，支持 Redis 异步队列。
"""


class EvidenceTracerTests(unittest.TestCase):
    def test_traces_real_ast_line_citations_and_skips_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "sample_rag"
            (repo / "app").mkdir(parents=True)
            (repo / "node_modules" / "pkg").mkdir(parents=True)

            # Real python source file
            (repo / "app" / "pipeline.py").write_text(
                '"""RAG semantic chunking and citation whitelist pipeline."""\n\n'
                "def chunk_documents(lines: list[str]) -> list[dict]:\n"
                '    """Split document by LLM line ranges with fidelity check."""\n'
                "    return [{'start': 1, 'end': len(lines)}]\n\n"
                "def verify_citation_whitelist(answer: str, cards: list[str]) -> bool:\n"
                '    """Reject fabricated legal citations outside retrieved cards."""\n'
                "    return bool(answer and cards)\n",
                encoding="utf-8",
            )
            # Sensitive & backup/archive files that must never be surfaced
            (repo / ".env").write_text("API_KEY=sk-secretvalue1234567890\n", encoding="utf-8")
            (repo / "node_modules" / "pkg" / "index.js").write_text("function chunk() {}\n", encoding="utf-8")
            (repo / "备份").mkdir()
            (repo / "备份" / "old_pipeline.py").write_text("def chunk_documents():\n    pass\n", encoding="utf-8")

            # Synthetic Codex transcript referencing this project
            sessions_dir = tmp_path / "sessions"
            sessions_dir.mkdir()
            rollout = sessions_dir / "rollout-2026-11-28.jsonl"
            records = [
                {"type": "session_meta", "payload": {"id": "sess-1", "cwd": str(repo)}},
                {"type": "event_msg", "payload": {"type": "user_message", "message": "优化 chunk_documents 行号保真校验逻辑"}},
            ]
            rollout.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")

            parsed = parse_resume_text(MINI_RESUME)
            traces = trace_resume_evidence(
                parsed,
                project_map=[{"match": ["sample_rag"], "paths": [str(repo)]}],
                conversation_roots=[sessions_dir],
            )
            self.assertEqual(len(traces), 1)
            tr = next(iter(traces.values()))
            self.assertEqual(tr.mapped_roots, [str(repo.resolve())])
            self.assertEqual(tr.coverage.get("engines"), ["agent-explain-tui/project_audit"])

            symbols = {a.symbol: a for a in tr.anchors}
            self.assertIn("chunk_documents", symbols)
            self.assertIn("verify_citation_whitelist", symbols)
            self.assertEqual(symbols["chunk_documents"].line_start, 3)
            self.assertGreaterEqual(symbols["chunk_documents"].line_end, 5)
            # Ensure .env, node_modules, and backup dirs never leak into anchors
            for anc in tr.anchors:
                self.assertNotIn(".env", anc.file)
                self.assertNotIn("node_modules", anc.file)
                self.assertNotIn("备份", anc.file)
            # Session discovery reused cleanly
            self.assertGreaterEqual(len(tr.sessions), 1)
            self.assertIn("chunk_documents", tr.sessions[0].sample_prompt)

    def test_redacts_internal_ips_and_tokens(self) -> None:
        raw = "server=10.9.18.137 token=ghp_abc123456789012345 api_key=sk-testsecret9999999"
        cleaned = redact(raw)
        self.assertNotIn("10.9.18.137", cleaned)
        self.assertNotIn("ghp_abc123456789012345", cleaned)
        self.assertNotIn("sk-testsecret9999999", cleaned)
        self.assertIn("[REDACTED]", cleaned)


if __name__ == "__main__":
    unittest.main()
