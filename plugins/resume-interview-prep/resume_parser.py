"""Parse Markdown resumes into structured projects, verifiable claims, metrics, and tech triggers.

Deterministic claim IDs allow incremental diffing whenever the user edits or swaps
a resume version (e.g., master resume vs. RAG-focused or Agent-focused variant).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
_QUOTE_RE = re.compile(r"^\s*>\s*(.+?)\s*$")
_CODE_SPAN_RE = re.compile(r"`([^`]{2,80})`")
_METRIC_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])\d[\d,]*(?:\.\d+)?\s*(?:(?:%|ms|s|KB|MB|GB|TB|K|M|tok/s|commits?)(?![A-Za-z0-9_])|(?:秒|分钟|小时|个|项|条|份|库|次|轮|并发|倍|人|张|页|万行?|万\+|\+))"
    r"|(?<![A-Za-z0-9_])(?:TTFT|TPOT|p95|p99|QPS|SLA)\s*[≈:=]?\s*\d[\d.]*\s*(?:ms|s|tok/s|%)?"
    r"|(?<![A-Za-z0-9_])\d+\s*/\s*\d+(?![A-Za-z0-9_]))",
    re.I,
)
_OWNERSHIP_RE = re.compile(
    r"(接手|二次开发|二开|基于[^，。；]{1,20}(?:底座|框架|原型|平台)|主导|独立|主力|参与|协作|分支)",
    re.I,
)


def _norm(text: str) -> str:
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(re.sub(r"\s+", " ", p.strip().lower()) for p in parts if p)
    return f"{prefix}-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:10]}"


def _extract_project_slugs(title: str, body: str) -> list[str]:
    """Extract likely repo/folder identifiers from headings and inline code spans."""
    candidates: list[str] = []
    for span in _CODE_SPAN_RE.findall(title):
        for token in re.split(r"[/|｜,，、\s]+", span.strip()):
            tok = token.strip("`()（） ")
            if len(tok) >= 2 and tok not in candidates:
                candidates.append(tok)
    for m in re.findall(r"[（(]([^）)]{2,60})[）)]", title):
        for token in re.split(r"[/|｜,，、]+", m):
            tok = token.strip("`()（） ")
            if len(tok) >= 2 and tok not in candidates:
                candidates.append(tok)
    clean_title = _norm(title)
    clean_title = re.sub(r"^\d+[\.\、]\s*", "", clean_title)
    head_part = re.split(r"[｜|—–：:]", clean_title)[0].strip()
    if head_part and head_part not in candidates:
        candidates.append(head_part)
    # Also scan first 300 chars of body for explicit code-span repo names
    for span in _CODE_SPAN_RE.findall(body[:300]):
        tok = span.strip()
        if re.fullmatch(r"[A-Za-z0-9_.-]{3,40}", tok) and tok not in candidates:
            candidates.append(tok)
    return candidates[:12]


@dataclass
class ResumeClaim:
    claim_id: str
    project: str
    section: str
    text: str
    metrics: list[str] = field(default_factory=list)
    code_refs: list[str] = field(default_factory=list)
    ownership_cues: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    line_no: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "project": self.project,
            "section": self.section,
            "text": self.text,
            "metrics": list(self.metrics),
            "code_refs": list(self.code_refs),
            "ownership_cues": list(self.ownership_cues),
            "topics": list(self.topics),
            "line_no": self.line_no,
        }


@dataclass
class ResumeProject:
    project_id: str
    title: str
    section: str
    line_start: int
    line_end: int
    slugs: list[str] = field(default_factory=list)
    ownership_note: str = ""
    tech_stack_line: str = ""
    claims: list[ResumeClaim] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "title": self.title,
            "section": self.section,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "slugs": list(self.slugs),
            "ownership_note": self.ownership_note,
            "tech_stack_line": self.tech_stack_line,
            "topics": list(self.topics),
            "claims": [c.to_dict() for c in self.claims],
        }


@dataclass
class ParsedResume:
    path: str
    sha256: str
    title: str
    skills_lines: list[str] = field(default_factory=list)
    projects: list[ResumeProject] = field(default_factory=list)
    claims: list[ResumeClaim] = field(default_factory=list)
    all_topics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "title": self.title,
            "skills_lines": list(self.skills_lines),
            "all_topics": list(self.all_topics),
            "projects": [p.to_dict() for p in self.projects],
            "claims_count": len(self.claims),
        }


def _is_excluded_appendix(heading: str) -> bool:
    h = heading.strip()
    return any(tok in h for tok in ("附一", "附二", "附录", "核验速查", "裁剪", "面试核验", "基本信息", "教育背景"))


def _is_skills_section(heading: str) -> bool:
    return any(tok in heading for tok in ("专业技能", "技术栈", "核心技能", "Skills", "专业能力"))


def _is_project_container(heading: str) -> bool:
    return any(
        tok in heading
        for tok in ("工作", "项目", "实战", "经历", "自研", "开源", "Experience", "Projects")
    )


def parse_resume_text(text: str, source_path: str = "<memory>") -> ParsedResume:
    """Parse resume Markdown into projects, verifiable bullet claims, and topic tags."""
    from knowledge_taxonomy import detect_topics

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lines = text.splitlines()

    doc_title = ""
    current_h2 = ""
    current_h3 = ""
    current_project: ResumeProject | None = None
    in_appendix = False

    skills_lines: list[str] = []
    projects: list[ResumeProject] = []
    all_claims: list[ResumeClaim] = []

    def _close_project(end_line: int) -> None:
        nonlocal current_project
        if current_project is not None:
            current_project.line_end = max(current_project.line_start, end_line)
            if current_project.claims or current_project.ownership_note:
                projects.append(current_project)
            current_project = None

    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()
        m_head = _HEADING_RE.match(line)
        if m_head:
            level = len(m_head.group(1))
            heading_text = _norm(m_head.group(2))
            if level == 1 and not doc_title:
                doc_title = heading_text
                continue
            if level == 2:
                _close_project(idx - 1)
                current_h2 = heading_text
                current_h3 = ""
                in_appendix = _is_excluded_appendix(heading_text)
                continue
            if in_appendix:
                continue
            if level == 3:
                _close_project(idx - 1)
                current_h3 = heading_text
                # Decide whether H3 is a company header (will contain H4 projects)
                # or a standalone project heading.
                if _is_project_container(current_h2):
                    current_project = ResumeProject(
                        project_id=_stable_id("proj", current_h2, heading_text),
                        title=heading_text,
                        section=current_h2,
                        line_start=idx,
                        line_end=idx,
                        slugs=_extract_project_slugs(m_head.group(2), ""),
                    )
                continue
            if level >= 4:
                # If previous H3 had no claims (it was a company header), drop it cleanly.
                if current_project is not None and not current_project.claims:
                    current_project = None
                else:
                    _close_project(idx - 1)
                section_label = f"{current_h2} / {current_h3}" if current_h3 else current_h2
                current_project = ResumeProject(
                    project_id=_stable_id("proj", section_label, heading_text),
                    title=heading_text,
                    section=section_label,
                    line_start=idx,
                    line_end=idx,
                    slugs=_extract_project_slugs(m_head.group(2), ""),
                )
                continue

        if in_appendix or not line.strip():
            continue

        if _is_skills_section(current_h2):
            m_b = _BULLET_RE.match(line)
            if m_b:
                skills_lines.append(_norm(m_b.group(1)))
            continue

        if current_project is None:
            continue

        m_q = _QUOTE_RE.match(line)
        if m_q:
            qtext = _norm(m_q.group(1))
            if any(k in qtext for k in ("边界", "接手", "提交", "主导", "底座")):
                current_project.ownership_note = (
                    f"{current_project.ownership_note}；{qtext}" if current_project.ownership_note else qtext
                )
            continue

        # Backtick tech-stack subtitle line directly under H3/H4 project heading
        if not line.lstrip().startswith(("-", "*", "+", "|")) and "`" in line and not current_project.claims:
            if not current_project.tech_stack_line:
                current_project.tech_stack_line = _norm(line)
                for slug in _extract_project_slugs(line, ""):
                    if slug not in current_project.slugs:
                        current_project.slugs.append(slug)
                continue

        m_b = _BULLET_RE.match(line)
        if m_b:
            bullet_raw = m_b.group(1)
            bullet_norm = _norm(bullet_raw)
            if len(bullet_norm) < 8:
                continue
            metrics = list(dict.fromkeys(m.group(0).strip() for m in _METRIC_RE.finditer(bullet_norm)))
            code_refs = list(dict.fromkeys(s.strip() for s in _CODE_SPAN_RE.findall(bullet_raw)))
            ownership = list(dict.fromkeys(m.group(0).strip() for m in _OWNERSHIP_RE.finditer(bullet_norm)))
            topics = detect_topics(f"{current_project.title} {current_project.tech_stack_line} {bullet_norm}")
            claim = ResumeClaim(
                claim_id=_stable_id("clm", current_project.title, bullet_norm),
                project=current_project.title,
                section=current_project.section,
                text=bullet_norm,
                metrics=metrics,
                code_refs=code_refs,
                ownership_cues=ownership,
                topics=topics,
                line_no=idx,
            )
            current_project.claims.append(claim)
            all_claims.append(claim)
            for t in topics:
                if t not in current_project.topics:
                    current_project.topics.append(t)
            for slug in _extract_project_slugs("", bullet_raw):
                if slug not in current_project.slugs:
                    current_project.slugs.append(slug)

    _close_project(len(lines))

    # Also detect global topics from skills + all project titles/claims
    topic_pool: list[str] = []
    for p in projects:
        for t in detect_topics(f"{p.title} {p.tech_stack_line} {p.ownership_note}"):
            if t not in p.topics:
                p.topics.append(t)
        for t in p.topics:
            if t not in topic_pool:
                topic_pool.append(t)
    for sk in skills_lines:
        for t in detect_topics(sk):
            if t not in topic_pool:
                topic_pool.append(t)

    return ParsedResume(
        path=source_path,
        sha256=digest,
        title=doc_title or Path(source_path).stem,
        skills_lines=skills_lines,
        projects=projects,
        claims=all_claims,
        all_topics=topic_pool,
    )


def parse_resume_file(path: str | Path) -> ParsedResume:
    resolved = Path(path).expanduser().resolve()
    text = resolved.read_text(encoding="utf-8")
    return parse_resume_text(text, source_path=str(resolved))
