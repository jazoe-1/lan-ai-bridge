"""Persistent mastery state & dynamic resume-change diffing.

Tracks:
  - Previous resume snapshot (sha256, projects, claim_ids, topic_ids)
  - Incremental diff whenever the resume is edited or swapped:
      added_claims, removed_claims, unchanged_claims, added_topics, removed_topics
  - Candidate mastery level per topic and per claim:
      unstudied | reviewed | drilled | mastered (+ optional user notes)

Uses atomic temporary-file write + `os.replace` so concurrent reads never observe
a half-written JSON file on macOS or Windows.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from resume_parser import ParsedResume, ResumeClaim


VALID_LEVELS = ("unstudied", "reviewed", "drilled", "mastered")


def default_state_path() -> Path:
    return Path.home() / ".resume-interview-prep" / "state.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@dataclass
class ResumeDelta:
    is_first_run: bool
    resume_changed: bool
    previous_sha256: str
    current_sha256: str
    added_claims: list[ResumeClaim] = field(default_factory=list)
    removed_claim_texts: list[dict[str, str]] = field(default_factory=list)
    unchanged_claims: list[ResumeClaim] = field(default_factory=list)
    added_topics: list[str] = field(default_factory=list)
    removed_topics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_first_run": self.is_first_run,
            "resume_changed": self.resume_changed,
            "previous_sha256": self.previous_sha256,
            "current_sha256": self.current_sha256,
            "added_claims_count": len(self.added_claims),
            "removed_claims_count": len(self.removed_claim_texts),
            "unchanged_claims_count": len(self.unchanged_claims),
            "added_claims": [c.to_dict() for c in self.added_claims],
            "removed_claims": list(self.removed_claim_texts),
            "added_topics": list(self.added_topics),
            "removed_topics": list(self.removed_topics),
        }


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "schema_version": 1,
            "updated_at": "",
            "last_resume": None,
            "active_focus_topics": [],
            "active_focus_claims": [],
            "topic_mastery": {},
            "claim_mastery": {},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("schema_version", 1)
            data.setdefault("active_focus_topics", [])
            data.setdefault("active_focus_claims", [])
            data.setdefault("topic_mastery", {})
            data.setdefault("claim_mastery", {})
            return data
    except (OSError, ValueError):
        pass
    return {
        "schema_version": 1,
        "updated_at": "",
        "last_resume": None,
        "active_focus_topics": [],
        "active_focus_claims": [],
        "topic_mastery": {},
        "claim_mastery": {},
    }


def compute_delta(parsed: ParsedResume, state: dict[str, Any]) -> ResumeDelta:
    prev = state.get("last_resume")
    if not isinstance(prev, dict):
        return ResumeDelta(
            is_first_run=True,
            resume_changed=True,
            previous_sha256="",
            current_sha256=parsed.sha256,
            added_claims=list(parsed.claims),
            removed_claim_texts=[],
            unchanged_claims=[],
            added_topics=list(parsed.all_topics),
            removed_topics=[],
        )

    prev_claims: dict[str, dict[str, str]] = prev.get("claims", {})
    prev_topics = set(prev.get("topics", []))
    curr_claim_ids = {c.claim_id for c in parsed.claims}

    added_claims = [c for c in parsed.claims if c.claim_id not in prev_claims]
    unchanged_claims = [c for c in parsed.claims if c.claim_id in prev_claims]
    removed_claims = [
        {"claim_id": cid, "project": meta.get("project", ""), "text": meta.get("text", "")}
        for cid, meta in prev_claims.items()
        if cid not in curr_claim_ids
    ]

    added_topics = [t for t in parsed.all_topics if t not in prev_topics]
    removed_topics = sorted(t for t in prev_topics if t not in set(parsed.all_topics))

    return ResumeDelta(
        is_first_run=False,
        resume_changed=(prev.get("sha256", "") != parsed.sha256),
        previous_sha256=str(prev.get("sha256", "")),
        current_sha256=parsed.sha256,
        added_claims=added_claims,
        removed_claim_texts=removed_claims,
        unchanged_claims=unchanged_claims,
        added_topics=added_topics,
        removed_topics=removed_topics,
    )


def save_resume_snapshot(
    path: Path,
    parsed: ParsedResume,
    state: dict[str, Any],
    delta: ResumeDelta | None = None,
) -> dict[str, Any]:
    state["updated_at"] = _utc_now()
    curr_topics = set(parsed.all_topics)
    curr_claims = {c.claim_id for c in parsed.claims}
    focus_topics = [t for t in state.get("active_focus_topics", []) if t in curr_topics]
    focus_claims = [cid for cid in state.get("active_focus_claims", []) if cid in curr_claims]
    if delta is not None and (delta.is_first_run or delta.resume_changed):
        for tid in delta.added_topics:
            if tid not in focus_topics:
                focus_topics.append(tid)
        for clm in delta.added_claims:
            if clm.claim_id not in focus_claims:
                focus_claims.append(clm.claim_id)
            for tid in clm.topics:
                if tid not in focus_topics:
                    focus_topics.append(tid)
    state["active_focus_topics"] = focus_topics
    state["active_focus_claims"] = focus_claims
    state["last_resume"] = {
        "path": parsed.path,
        "sha256": parsed.sha256,
        "title": parsed.title,
        "topics": list(parsed.all_topics),
        "claims": {
            c.claim_id: {"project": c.project, "text": c.text, "topics": list(c.topics)}
            for c in parsed.claims
        },
    }
    for tid in parsed.all_topics:
        state["topic_mastery"].setdefault(tid, {"level": "unstudied", "notes": "", "updated_at": ""})
    _atomic_write_json(path, state)
    return state


def update_mastery(
    path: Path,
    target_id: str,
    level: str,
    notes: str = "",
) -> dict[str, Any]:
    if level not in VALID_LEVELS:
        raise ValueError(f"level must be one of {VALID_LEVELS}, got {level!r}")
    state = load_state(path)
    bucket = "claim_mastery" if target_id.startswith("clm-") else "topic_mastery"
    entry = state[bucket].get(target_id, {"level": "unstudied", "notes": "", "updated_at": ""})
    entry["level"] = level
    if notes:
        entry["notes"] = notes
    entry["updated_at"] = _utc_now()
    state[bucket][target_id] = entry
    if level in ("drilled", "mastered"):
        state["active_focus_topics"] = [t for t in state.get("active_focus_topics", []) if t != target_id]
        state["active_focus_claims"] = [c for c in state.get("active_focus_claims", []) if c != target_id]
    state["updated_at"] = _utc_now()
    _atomic_write_json(path, state)
    return entry


def topic_priority(topic_id: str, delta: ResumeDelta, state: dict[str, Any]) -> tuple[str, str]:
    """Compute P0/P1/P2/DONE priority dynamically from resume diff + persistent focus + mastery."""
    level = state.get("topic_mastery", {}).get(topic_id, {}).get("level", "unstudied")
    in_delta_added = topic_id in delta.added_topics or any(topic_id in c.topics for c in delta.added_claims)
    in_active_focus = topic_id in state.get("active_focus_topics", [])
    if level == "mastered" and not in_delta_added:
        return "DONE", level
    if in_delta_added or (in_active_focus and level in ("unstudied", "reviewed")):
        if level in ("unstudied", "reviewed"):
            return "P0", level
        return "P1", level
    if level == "unstudied":
        return "P1", level
    if level in ("reviewed", "drilled"):
        return "P2", level
    return "DONE", level
