"""Render dynamic interview knowledge-backfill study guides, JSON payloads, and quiz drills."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from evidence_tracer import ProjectTrace
from knowledge_taxonomy import TOPIC_BY_ID
from resume_parser import ParsedResume
from state_tracker import ResumeDelta, topic_priority


_PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "DONE": 3}


def build_study_payload(
    parsed: ParsedResume,
    traces: dict[str, ProjectTrace],
    delta: ResumeDelta,
    state: dict[str, Any],
) -> dict[str, Any]:
    """Assemble machine-readable study plan combining resume claims, code anchors, and mastery."""
    topic_projects: dict[str, list[str]] = defaultdict(list)
    topic_claims: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for proj in parsed.projects:
        for tid in proj.topics:
            if proj.title not in topic_projects[tid]:
                topic_projects[tid].append(proj.title)
        for clm in proj.claims:
            for tid in clm.topics:
                topic_claims[tid].append({
                    "claim_id": clm.claim_id,
                    "project": clm.project,
                    "text": clm.text,
                    "metrics": clm.metrics,
                    "line_no": clm.line_no,
                })

    cards: list[dict[str, Any]] = []
    for tid in parsed.all_topics:
        topic = TOPIC_BY_ID.get(tid)
        if topic is None:
            continue
        prio, level = topic_priority(tid, delta, state)
        # Collect code anchors from all projects that triggered this topic
        related_anchors: list[dict[str, Any]] = []
        seen_cites: set[str] = set()
        for proj in parsed.projects:
            if tid not in proj.topics:
                continue
            tr = traces.get(proj.project_id)
            if not tr:
                continue
            for anc in tr.anchors:
                if any(term in anc.matched_terms for term in topic.code_search_terms):
                    cite = anc.citation()
                    if cite not in seen_cites:
                        seen_cites.add(cite)
                        related_anchors.append(anc.to_dict())
                if len(related_anchors) >= 6:
                    break

        cards.append({
            "topic_id": tid,
            "title": topic.title,
            "category": topic.category,
            "priority": prio,
            "mastery": level,
            "notes": state.get("topic_mastery", {}).get(tid, {}).get("notes", ""),
            "triggered_by_projects": topic_projects.get(tid, []),
            "triggered_claims": topic_claims.get(tid, [])[:8],
            "code_anchors": related_anchors[:6],
            "why_tradeoffs": list(topic.why_tradeoffs),
            "code_flow_checklist": list(topic.code_flow_checklist),
            "failure_modes": list(topic.failure_modes),
            "fundamentals": list(topic.fundamentals),
            "drill_questions": list(topic.drill_questions),
            "red_line": topic.red_line,
        })

    cards.sort(key=lambda c: (_PRIORITY_ORDER.get(c["priority"], 9), -len(c["triggered_by_projects"]), c["topic_id"]))

    return {
        "schema_version": 1,
        "resume": parsed.to_dict(),
        "delta": delta.to_dict(),
        "summary": {
            "projects_count": len(parsed.projects),
            "claims_count": len(parsed.claims),
            "topics_count": len(cards),
            "p0_count": sum(1 for c in cards if c["priority"] == "P0"),
            "p1_count": sum(1 for c in cards if c["priority"] == "P1"),
            "p2_count": sum(1 for c in cards if c["priority"] == "P2"),
            "mastered_count": sum(1 for c in cards if c["priority"] == "DONE"),
            "mapped_projects": sum(1 for t in traces.values() if t.mapped_roots),
            "total_code_anchors": sum(len(t.anchors) for t in traces.values()),
        },
        "knowledge_cards": cards,
        "project_traces": [traces[p.project_id].to_dict() for p in parsed.projects if p.project_id in traces],
    }


def render_markdown_guide(payload: dict[str, Any]) -> str:
    """Render a concise, interview-ready Markdown backfill guide."""
    res = payload["resume"]
    delta = payload["delta"]
    summary = payload["summary"]
    cards = payload["knowledge_cards"]
    traces = payload["project_traces"]

    lines: list[str] = [
        f"# 动态面试知识补全手册 · {res['title']}",
        "",
        f"> **简历来源**：`{res['path']}` (`sha256:{res['sha256'][:12]}`)  ",
        f"> **解析规模**：{summary['projects_count']} 个项目 · {summary['claims_count']} 条可核验宣称 · {summary['topics_count']} 个知识模块 · {summary['mapped_projects']} 个项目已挂接本地源码（共定位 {summary['total_code_anchors']} 处真实代码锚点）",
        "",
    ]

    # 1. Dynamic Change Delta Banner
    lines.append("## 一、简历变更感知与动态优先级总览")
    lines.append("")
    if delta["is_first_run"]:
        lines.append("- **状态**：首次基线建立——已将当前简历全部技术宣称纳入知识补全队列，后续你每次增删改简历，只需重新运行 `resume-prep analyze`，新增/改动项会自动标为 **P0**，删掉的项目自动移出。")
    elif not delta["resume_changed"]:
        lines.append("- **状态**：简历内容与上次快照一致（无文本变动），当前队列按你的掌握度状态（`state.json`）实时排序。")
    else:
        lines.append(
            f"- **检测到简历变更**：新增/改写宣称 **+{delta['added_claims_count']}** 条，移出 **-{delta['removed_claims_count']}** 条，保留 **{delta['unchanged_claims_count']}** 条。"
        )
        if delta["added_topics"]:
            lines.append(f"- **新触发知识模块（自动升 P0）**：`{'`, `'.join(delta['added_topics'])}`")
        if delta["removed_topics"]:
            lines.append(f"- **已从简历移出的知识模块（已自动折叠）**：`{'`, `'.join(delta['removed_topics'])}`")
        if delta["added_claims"]:
            lines.append("")
            lines.append("### 本次新增/改写的高风险追问条目")
            for item in delta["added_claims"][:8]:
                lines.append(f"- **[{item['project']}]** {item['text'][:140]}")
    lines.append("")

    # Priority overview table
    lines.extend([
        "| 优先级 | 模块 ID | 知识主题 | 掌握度 | 关联简历项目数 | 源码锚点数 |",
        "| :---: | --- | --- | :---: | :---: | :---: |",
    ])
    for c in cards:
        lines.append(
            f"| **{c['priority']}** | `{c['topic_id']}` | {c['title']} | `{c['mastery']}` | {len(c['triggered_by_projects'])} | {len(c['code_anchors'])} |"
        )
    lines.append("")

    # 2. Per-Project Source Anchor Map
    lines.append("## 二、项目源码与 AI 会话溯源锚点（面试前 5 分钟速览）")
    lines.append("")
    for tr in traces:
        lines.append(f"### {tr['project_title']}")
        if tr["mapped_roots"]:
            cov = tr.get("coverage") or {}
            lines.append(
                f"- **本地目录**：`{'`, `'.join(tr['mapped_roots'])}`（引擎：`{', '.join(cov.get('engines', [])) or 'N/A'}`，只读扫描源码 {cov.get('source_read', 0)} 个）"
            )
        else:
            for note in tr.get("notes", []):
                lines.append(f"- ⚠️ {note}")
        if tr["anchors"]:
            lines.append("- **必看关键源码锚点**：")
            for anc in tr["anchors"][:6]:
                terms = ", ".join(anc["matched_terms"][:4])
                lines.append(
                    f"  - `{anc['citation']}` (`{anc['symbol']}`, {anc['kind']}) — {anc['purpose']} *(命中: {terms})*"
                )
        if tr["sessions"]:
            lines.append("- **关联 Codex/Claude 历史会话**：")
            for s in tr["sessions"][:3]:
                lines.append(f"  - [{s['agent']}] `{s['title']}` — {s['sample_prompt']}")
        lines.append("")

    # 3. 4-Layer Knowledge Backfill Cards
    lines.append("## 三、四层必补知识卡片与 3 轮递进拷打题")
    lines.append("")
    lines.append("> 学完一个模块后执行：`resume-prep mark <topic_id> reviewed|drilled|mastered --note \"关键心得\"`，优先级会自动降级。")
    lines.append("")
    for idx, c in enumerate(cards, start=1):
        if c["priority"] == "DONE":
            lines.append(f"### {idx}. [DONE] {c['title']} (`{c['topic_id']}`)")
            lines.append(f"- 已标记掌握（`mastered`）。备注：{c['notes'] or '无'}")
            lines.append("")
            continue
        lines.append(f"### {idx}. [{c['priority']}] {c['title']} (`{c['topic_id']}`)")
        lines.append(f"- **归类**：{c['category']} ｜ **当前掌握度**：`{c['mastery']}` ｜ **触发项目**：{'、'.join(c['triggered_by_projects'][:4])}")
        if c["code_anchors"]:
            cites = "、".join(f"`{a['citation']}`(`{a['symbol']}`)" for a in c["code_anchors"][:4])
            lines.append(f"- **对应源码锚点**：{cites}")
        lines.append("")
        lines.append("1. **架构因果与取舍（Why）**")
        for item in c["why_tradeoffs"]:
            lines.append(f"   - {item}")
        lines.append("2. **代码链路自检（面试前务必打开对照一遍）**")
        for item in c["code_flow_checklist"]:
            lines.append(f"   - {item}")
        lines.append("3. **排雷现场与常见故障模式**")
        for item in c["failure_modes"]:
            lines.append(f"   - {item}")
        lines.append("4. **底层通用原理（防止八股/基础追问穿帮）**")
        for item in c["fundamentals"]:
            lines.append(f"   - {item}")
        lines.append("5. **面试官 3 轮递进深挖题**")
        for q in c["drill_questions"]:
            lines.append(f"   - {q}")
        lines.append(f"6. **防穿帮红线**：{c['red_line']}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_quiz_markdown(payload: dict[str, Any], limit: int = 5, only_priority: str = "") -> str:
    """Generate a focused mock-interview question pack for the highest-risk unmastered topics."""
    cards = payload["knowledge_cards"]
    selected = [
        c for c in cards
        if c["priority"] != "DONE" and (not only_priority or c["priority"] == only_priority.upper())
    ][:limit]
    lines = [
        f"# 模拟面试拷打题单 · {payload['resume']['title']}",
        "",
        f"> 聚焦当前优先级最高的前 {len(selected)} 个未掌握模块，按 3 轮递进深挖设计。",
        "",
    ]
    for i, c in enumerate(selected, start=1):
        lines.append(f"## {i}. [{c['priority']}] {c['title']} (`{c['topic_id']}`)")
        lines.append(f"- 涉及项目：{'、'.join(c['triggered_by_projects'][:3])}")
        if c["code_anchors"]:
            lines.append(f"- 核验源码：`{c['code_anchors'][0]['citation']}` (`{c['code_anchors'][0]['symbol']}`)")
        for q in c["drill_questions"]:
            lines.append(f"- {q}")
        lines.append(f"- **红线提醒**：{c['red_line']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
