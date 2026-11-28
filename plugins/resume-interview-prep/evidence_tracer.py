"""Read-only evidence tracer reusing `plugins/agent-explain-tui` primitives.

Maps resume projects and claims to:
  1. Real local source files, AST/lexical symbols, and exact `file:start-end` line citations
     (via `agent-explain-tui/project_audit.py:scan_project`, with fast targeted fallback).
  2. Recent Codex/Claude user session evidence (via `agent-explain-tui/conversation_index.py`).

Strictly read-only, never reads sensitive files (`.env`, keys, credentials), and redacts
any accidental secret-like patterns in extracted snippets.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge_taxonomy import TOPIC_BY_ID
from resume_parser import ParsedResume, ResumeProject


_AGENT_EXPLAIN_DIR = Path(__file__).resolve().parent.parent / "agent-explain-tui"
if _AGENT_EXPLAIN_DIR.is_dir() and str(_AGENT_EXPLAIN_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_EXPLAIN_DIR))

try:
    import project_audit as _project_audit  # type: ignore
except Exception:  # pragma: no cover - graceful standalone fallback
    _project_audit = None

try:
    import conversation_index as _conversation_index  # type: ignore
except Exception:  # pragma: no cover - graceful standalone fallback
    _conversation_index = None


_SECRET_RE = re.compile(
    r"(?:(?:password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*\S+"
    r"|sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}"
    r"|\b(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b)",
    re.I,
)
_SKIP_PARTS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", ".venv-v13",
    "__pycache__", ".pytest_cache", "dist", "build", "target", ".npm-cache",
    "vendor", "third_party", "thirdparty", "backups", "backup", "备份",
    "archive", "releases", "release_packages", "v7_package_source",
    "交付", "验证", "test_runs", "dify-test-runs", "local-service-test-runs",
    "data", "logs", "screenshots", "payload",
}
_SKIP_PREFIXES = ("hotfix_backup", "backend-hotfix-", "rag3_backend_hotfix", "._")
_CORE_PATH_HINTS = ("/app/", "/src/", "/services/", "/backend/", "/plugins/", "/pipeline/", "/core/", "/workflow_src/", "/工具/", "/中间件/")
_SENSITIVE_NAMES = {".env", "credentials.json", "credential.json", "id_rsa", "id_ed25519"}
_SOURCE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".cjs", ".sh", ".sql", ".yml", ".yaml"}


def _is_skipped_part(part: str) -> bool:
    low = part.lower()
    return part in _SKIP_PARTS or low in _SKIP_PARTS or any(low.startswith(p) for p in _SKIP_PREFIXES)


def _path_priority_bonus(rel_posix: str) -> int:
    padded = "/" + rel_posix.lower().lstrip("/")
    if any(tok in padded for tok in ("/tests/", "/test/", "/test_", "_test.", "/spec.", "/deploy/scripts/")):
        return -4
    if any(h in padded for h in _CORE_PATH_HINTS):
        return 3
    return 0


def redact(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED]", text)


@dataclass
class CodeAnchor:
    file: str
    symbol: str
    kind: str
    line_start: int
    line_end: int
    purpose: str
    score: int
    matched_terms: list[str] = field(default_factory=list)

    def citation(self) -> str:
        return f"{self.file}:{self.line_start}-{self.line_end}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "symbol": self.symbol,
            "kind": self.kind,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "citation": self.citation(),
            "purpose": self.purpose,
            "score": self.score,
            "matched_terms": list(self.matched_terms),
        }


@dataclass
class SessionAnchor:
    agent: str
    title: str
    path: str
    sample_prompt: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "title": self.title,
            "path": self.path,
            "sample_prompt": self.sample_prompt,
        }


@dataclass
class ProjectTrace:
    project_id: str
    project_title: str
    mapped_roots: list[str] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)
    anchors: list[CodeAnchor] = field(default_factory=list)
    sessions: list[SessionAnchor] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "project_title": self.project_title,
            "mapped_roots": list(self.mapped_roots),
            "coverage": dict(self.coverage),
            "anchors": [a.to_dict() for a in self.anchors],
            "sessions": [s.to_dict() for s in self.sessions],
            "notes": list(self.notes),
        }


def load_project_map(map_path: str | Path | None) -> list[dict[str, Any]]:
    """Load optional JSON mapping resume project aliases -> local source roots."""
    if not map_path:
        return []
    p = Path(map_path).expanduser().resolve()
    if not p.is_file():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("projects"), list):
        return raw["projects"]
    if isinstance(raw, list):
        return raw
    return []


def match_project_roots(
    project: ResumeProject,
    project_map: list[dict[str, Any]],
    search_roots: list[Path] | None = None,
) -> list[Path]:
    """Match a resume project heading/slugs to local directories (without scanning unrelated paths)."""
    found: list[Path] = []
    seen: set[str] = set()
    title_low = project.title.lower()
    slugs_low = [s.lower() for s in project.slugs]

    def _add(path_str: str) -> None:
        p = Path(path_str).expanduser()
        if p.is_dir():
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                found.append(p.resolve())

    for entry in project_map:
        aliases = [str(a).lower() for a in entry.get("match", []) if str(a).strip()]
        if any(a in title_low or any(a == s or a in s for s in slugs_low) for a in aliases):
            for root in entry.get("paths", []):
                _add(str(root))

    if not found and search_roots:
        for base in search_roots:
            if not base.is_dir():
                continue
            try:
                children = list(base.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir() or child.name.startswith(".") or child.name.startswith("._"):
                    continue
                cname = child.name.lower()
                if cname in title_low or any(cname == s or s == cname for s in slugs_low):
                    _add(str(child))
    return found


def _collect_search_terms(project: ResumeProject) -> list[str]:
    terms: list[str] = []
    for tid in project.topics:
        topic = TOPIC_BY_ID.get(tid)
        if topic:
            for t in topic.code_search_terms:
                if t not in terms:
                    terms.append(t)
    for clm in project.claims:
        for ref in clm.code_refs:
            for tok in re.split(r"[/\\.:()\[\]\s]+", ref):
                tok_low = tok.strip().lower()
                if len(tok_low) >= 3 and tok_low.isascii() and tok_low not in terms:
                    terms.append(tok_low)
    return terms[:40]


def _scan_root_for_anchors(
    root: Path,
    search_terms: list[str],
    max_files: int = 350,
    max_anchors: int = 12,
) -> tuple[list[CodeAnchor], dict[str, Any]]:
    """Scan a project root read-only, reusing `agent-explain-tui/project_audit.py` when suitable."""
    anchors: list[CodeAnchor] = []
    terms_low = [t.lower() for t in search_terms if len(t) >= 2]

    # Prefer `agent-explain-tui`'s AST-backed `scan_project` for bounded repos
    # so we get verified AST symbol ranges & coverage reporting.
    eligible_count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if not _is_skipped_part(d) and not (Path(dirpath) / d).is_symlink()
        ]
        for fn in filenames:
            if fn.startswith("._") or fn in _SENSITIVE_NAMES or fn.startswith(".env"):
                continue
            if Path(fn).suffix.lower() in _SOURCE_EXTS:
                eligible_count += 1
        if eligible_count > max_files:
            break

    if _project_audit is not None and eligible_count <= max_files:
        audit = _project_audit.scan_project(root)
        cov = audit.coverage()
        for rec in audit.files:
            if rec.status != "read" or rec.kind != "source":
                continue
            path_low = rec.path.lower()
            if any(_is_skipped_part(part) for part in Path(rec.path).parts):
                continue
            if Path(rec.path).name.startswith("._"):
                continue
            path_hits = [t for t in terms_low if t in path_low]
            bonus = _path_priority_bonus(rec.path)
            # Rank symbols inside the file
            scored_any = False
            for sym in rec.symbols:
                blob = f"{rec.path} {sym.name} {sym.purpose} {' '.join(sym.calls)}".lower()
                hits = [t for t in terms_low if t in blob]
                if not hits:
                    continue
                score = max(1, len(hits) * 3 + len(path_hits) * 2 + bonus)
                anchors.append(
                    CodeAnchor(
                        file=f"{root.name}/{rec.path}",
                        symbol=sym.name,
                        kind=sym.kind,
                        line_start=sym.line,
                        line_end=sym.end,
                        purpose=redact(sym.purpose or rec.purpose or "(source symbol)")[:160],
                        score=score,
                        matched_terms=hits[:6],
                    )
                )
                scored_any = True
            if not scored_any and path_hits:
                anchors.append(
                    CodeAnchor(
                        file=f"{root.name}/{rec.path}",
                        symbol=Path(rec.path).stem,
                        kind="module",
                        line_start=1,
                        line_end=min(rec.lines or 1, 80),
                        purpose=redact(rec.purpose or "(source module)")[:160],
                        score=max(1, len(path_hits) * 2 + bonus),
                        matched_terms=path_hits[:6],
                    )
                )
        anchors.sort(key=lambda a: (-a.score, a.file, a.line_start))
        return _dedupe_anchors(anchors, max_anchors), {
            "engine": "agent-explain-tui/project_audit",
            "source_read": cov.get("source_read", 0),
            "python_parsed": cov.get("python_parsed", 0),
            "gaps": cov.get("gaps", 0),
        }

    # Bounded fast lexical fallback for very large repos (e.g. >350 source files)
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not _is_skipped_part(d) and not (Path(dirpath) / d).is_symlink()
        )
        for fn in sorted(filenames):
            if fn.startswith("._") or fn in _SENSITIVE_NAMES or fn.startswith(".env"):
                continue
            ext = Path(fn).suffix.lower()
            if ext not in _SOURCE_EXTS:
                continue
            fp = Path(dirpath) / fn
            if fp.is_symlink():
                continue
            rel = fp.relative_to(root).as_posix()
            rel_low = rel.lower()
            path_hits = [t for t in terms_low if t in rel_low]
            bonus = _path_priority_bonus(rel)
            if not path_hits and bonus <= 0 and scanned >= max_files:
                continue
            try:
                if fp.stat().st_size > 512 * 1024:
                    continue
                text = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            lines = text.splitlines()
            head_blob = "\n".join(lines[:140]).lower()
            hits = list(dict.fromkeys(path_hits + [t for t in terms_low if t in head_blob]))
            if not hits:
                continue
            # Find first matching def/class/function line
            sym_name = fp.stem
            sym_kind = "module"
            line_no = 1
            for i, ln in enumerate(lines[:350], start=1):
                m = re.match(r"^\s*(?:async\s+)?(?:def|class|export\s+(?:async\s+)?function|function)\s+([A-Za-z_][A-Za-z0-9_]*)", ln)
                if m and any(t in ln.lower() for t in hits):
                    sym_name = m.group(1)
                    sym_kind = "def"
                    line_no = i
                    break
            score = max(1, len(hits) * 3 + len(path_hits) * 2 + bonus)
            anchors.append(
                CodeAnchor(
                    file=f"{root.name}/{rel}",
                    symbol=sym_name,
                    kind=sym_kind,
                    line_start=line_no,
                    line_end=min(len(lines), line_no + 30),
                    purpose=redact(lines[line_no - 1].strip() if lines else "")[:140],
                    score=score,
                    matched_terms=hits[:6],
                )
            )
    anchors.sort(key=lambda a: (-a.score, a.file, a.line_start))
    return _dedupe_anchors(anchors, max_anchors), {
        "engine": "bounded-lexical-fallback",
        "source_read": scanned,
        "gaps": 0,
    }


def _dedupe_anchors(anchors: list[CodeAnchor], limit: int) -> list[CodeAnchor]:
    out: list[CodeAnchor] = []
    per_file: dict[str, int] = {}
    seen_keys: set[tuple[str, str]] = set()
    for a in anchors:
        key = (a.file, a.symbol)
        if key in seen_keys or per_file.get(a.file, 0) >= 2:
            continue
        seen_keys.add(key)
        per_file[a.file] = per_file.get(a.file, 0) + 1
        out.append(a)
        if len(out) >= limit:
            break
    return out


def _trace_sessions_for_root(
    root: Path,
    conversation_roots: list[Path] | None = None,
    max_sessions: int = 3,
) -> list[SessionAnchor]:
    """Reuse `agent-explain-tui/conversation_index.py` to find related Codex/Claude transcripts."""
    if _conversation_index is None or not conversation_roots:
        return []
    try:
        convs = _conversation_index.discover_conversations(
            root,
            conversation_roots=conversation_roots,
            max_files=80,
        )
    except Exception:
        return []
    out: list[SessionAnchor] = []
    for conv in convs[:max_sessions]:
        sample = ""
        for ev in getattr(conv, "events", ()):
            role = str(getattr(ev, "role", "")).lower()
            phase = str(getattr(ev, "phase", "")).lower()
            text = str(getattr(ev, "text", "")).strip()
            if (role == "user" or phase == "chat") and text:
                sample = redact(text.splitlines()[0])[:140]
                break
        if not sample and getattr(conv, "events", ()):
            for ev in conv.events:
                if str(getattr(ev, "phase", "")).lower() != "command" and str(getattr(ev, "text", "")).strip():
                    sample = redact(ev.text.strip().splitlines()[0])[:140]
                    break
        out.append(
            SessionAnchor(
                agent=str(getattr(conv, "agent", "session")),
                title=redact(str(getattr(conv, "title", conv.path.stem)))[:100],
                path=str(conv.path),
                sample_prompt=sample,
            )
        )
    return out


def trace_resume_evidence(
    parsed: ParsedResume,
    project_map: list[dict[str, Any]] | None = None,
    search_roots: list[Path] | None = None,
    conversation_roots: list[Path] | None = None,
    max_anchors_per_project: int = 10,
) -> dict[str, ProjectTrace]:
    """Trace every parsed resume project to local source anchors and AI transcripts."""
    pmap = project_map or []
    traces: dict[str, ProjectTrace] = {}
    for proj in parsed.projects:
        roots = match_project_roots(proj, pmap, search_roots=search_roots)
        terms = _collect_search_terms(proj)
        trace = ProjectTrace(
            project_id=proj.project_id,
            project_title=proj.title,
            mapped_roots=[str(r) for r in roots],
        )
        if not roots:
            trace.notes.append("未映射到本地源码目录（可在 projects.json 中补充映射以启用源码行号溯源）")
            traces[proj.project_id] = trace
            continue

        all_anchors: list[CodeAnchor] = []
        total_read = 0
        total_parsed = 0
        engines: set[str] = set()
        for r in roots:
            anchors, cov = _scan_root_for_anchors(r, terms, max_anchors=max_anchors_per_project)
            all_anchors.extend(anchors)
            total_read += int(cov.get("source_read", 0))
            total_parsed += int(cov.get("python_parsed", 0))
            if cov.get("engine"):
                engines.add(str(cov["engine"]))
            trace.sessions.extend(_trace_sessions_for_root(r, conversation_roots=conversation_roots))

        all_anchors.sort(key=lambda a: (-a.score, a.file, a.line_start))
        trace.anchors = _dedupe_anchors(all_anchors, max_anchors_per_project)
        trace.coverage = {
            "engines": sorted(engines),
            "source_read": total_read,
            "python_parsed": total_parsed,
        }
        traces[proj.project_id] = trace
    return traces
