"""Unit tests for Markdown resume parsing, metrics, boundaries, and topic triggers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from knowledge_taxonomy import detect_topics
from resume_parser import parse_resume_text


SAMPLE_RESUME = """# 测试候选人 · 主简历

## 专业技能

- Python / FastAPI / Redis / RAG / Dify / MCP

## 核心工作经历

### 某科技公司（2026.01 – 2026.11）

#### 1. 企业级 RAG 预处理平台（`Rag2` / `PureDoc`）
> **贡献边界说明**：主导后端 7 阶段管线研发。
- 主导开发 FastAPI + Redis/RQ 异步文档预处理管线，支持父子块合并与 Dify（82 库）接入，通过 132 项后端测试。
- 独立上线安全补丁封堵公网未授权 `/api/documents` 接口，Playwright 验证 19/19 全绿。

#### 2. 多行业 AI 销售助手（`SaleAssistant`）
> **贡献边界说明**：接手基础框架后主导 141 commits 改造。
- 回填 1,755 条法条向量，落地引用白名单防幻觉，清零 31 条严重功能错误与 67 条 rule_only 假实现。

## 个人自研项目

### 1. LAN AI Bridge（`lan-ai-bridge`）
`Python 3.12+ 纯标准库` · `HTTP / stdio MCP`
- 实现 `lan-file-bridge` 只读局域网 MCP 桥接与 `realpath` 防路径穿越，通过 131 项跨平台单元测试。

## 附一：裁剪指南

- 这部分不应被当成简历项目宣称解析。
"""


class ResumeParserTests(unittest.TestCase):
    def test_parses_projects_claims_metrics_and_skips_appendix(self) -> None:
        parsed = parse_resume_text(SAMPLE_RESUME, source_path="resume.md")
        self.assertEqual(parsed.title, "测试候选人 · 主简历")
        self.assertEqual(len(parsed.projects), 3)
        self.assertEqual(len(parsed.claims), 4)
        self.assertEqual(len(parsed.skills_lines), 1)

        rag = parsed.projects[0]
        self.assertIn("Rag2", rag.slugs)
        self.assertIn("PureDoc", rag.slugs)
        self.assertIn("主导后端", rag.ownership_note)
        self.assertIn("82 库", rag.claims[0].metrics)
        self.assertIn("132 项", rag.claims[0].metrics)
        self.assertIn("rag-chunking-pipeline", rag.topics)
        self.assertIn("multi-tenant-rbac-security", rag.topics)

        sale = parsed.projects[1]
        self.assertIn("SaleAssistant", sale.slugs)
        self.assertIn("接手", sale.ownership_note)
        self.assertIn("hybrid-retrieval-citation-guard", sale.topics)
        self.assertIn("ai-quality-audit-anti-fake", sale.topics)

        lan = parsed.projects[2]
        self.assertIn("lan-ai-bridge", lan.slugs)
        self.assertIn("devtools-security-static-analysis", lan.topics)
        self.assertIn("agent-workflow-dify-mcp", lan.topics)

    def test_claim_ids_are_deterministic_for_unchanged_bullets(self) -> None:
        p1 = parse_resume_text(SAMPLE_RESUME, source_path="a.md")
        modified = SAMPLE_RESUME.replace("131 项跨平台单元测试", "140 项跨平台单元测试")
        p2 = parse_resume_text(modified, source_path="b.md")
        # First 3 claims untouched -> identical claim_id
        self.assertEqual([c.claim_id for c in p1.claims[:3]], [c.claim_id for c in p2.claims[:3]])
        # 4th claim changed -> new claim_id
        self.assertNotEqual(p1.claims[3].claim_id, p2.claims[3].claim_id)

    def test_topic_detection_word_boundaries(self) -> None:
        # "rq" must not trigger on random word "baroque"
        self.assertNotIn("async-backend-fastapi-queue", detect_topics("baroque painting style"))
        self.assertIn("async-backend-fastapi-queue", detect_topics("使用 Redis + RQ 异步队列"))
        self.assertIn("ascend-910b-llm-ocr-bench", detect_topics("昇腾 910B 实测 TTFT 491ms"))


if __name__ == "__main__":
    unittest.main()
