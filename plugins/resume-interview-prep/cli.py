"""CLI entry point for `resume-interview-prep` (Python 3.12+ stdlib only).

Subcommands:
  analyze   Parse resume, trace mapped source repos & sessions, diff state, output MD/JSON
  diff      Show exact claim/topic delta since the last saved resume snapshot
  mark      Update mastery level (`unstudied|reviewed|drilled|mastered`) for a topic or claim
  quiz      Emit focused 3-round deep-dive interview questions for P0/P1 weak spots
  watch     Watch a resume file for edits and auto-regenerate the backfill guide on save
  init-map  Create a starter `projects.json` mapping resume project aliases to local folders
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Sequence

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from evidence_tracer import load_project_map, trace_resume_evidence
from report_builder import build_study_payload, render_markdown_guide, render_quiz_markdown
from resume_parser import parse_resume_file
from state_tracker import (
    VALID_LEVELS,
    compute_delta,
    default_state_path,
    load_state,
    save_resume_snapshot,
    update_mastery,
)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".prep-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve_paths(items: Sequence[str] | None) -> list[Path]:
    out: list[Path] = []
    for raw in items or ():
        p = Path(raw).expanduser()
        if p.exists():
            out.append(p.resolve())
    return out


def _run_analyze(args: argparse.Namespace, *, persist: bool = True) -> dict:
    parsed = parse_resume_file(args.resume)
    state_path = Path(args.state).expanduser().resolve() if args.state else default_state_path()
    state = load_state(state_path)
    delta = compute_delta(parsed, state)

    pmap = load_project_map(args.project_map)
    search_roots = _resolve_paths(args.search_root)
    conv_roots = _resolve_paths(args.session_root)
    traces = trace_resume_evidence(
        parsed,
        project_map=pmap,
        search_roots=search_roots,
        conversation_roots=conv_roots,
        max_anchors_per_project=args.max_anchors,
    )

    payload = build_study_payload(parsed, traces, delta, state)
    if persist and not args.no_save_state:
        save_resume_snapshot(state_path, parsed, state, delta=delta)

    md_text = render_markdown_guide(payload)
    if args.out:
        _atomic_write_text(Path(args.out).expanduser().resolve(), md_text)
    if args.json_out:
        _atomic_write_text(
            Path(args.json_out).expanduser().resolve(),
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.out:
        print(md_text)
    else:
        s = payload["summary"]
        print(
            f"Updated {args.out} | projects={s['projects_count']} claims={s['claims_count']} "
            f"topics={s['topics_count']} (P0={s['p0_count']}, P1={s['p1_count']}, P2={s['p2_count']}, DONE={s['mastered_count']}) "
            f"anchors={s['total_code_anchors']}"
        )
    return payload


def cmd_analyze(args: argparse.Namespace) -> int:
    _run_analyze(args, persist=True)
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    parsed = parse_resume_file(args.resume)
    state_path = Path(args.state).expanduser().resolve() if args.state else default_state_path()
    state = load_state(state_path)
    delta = compute_delta(parsed, state)
    if args.json:
        print(json.dumps(delta.to_dict(), ensure_ascii=False, indent=2))
        return 0
    if delta.is_first_run:
        print(f"[first run] {len(delta.added_claims)} claims, {len(delta.added_topics)} topics detected.")
        return 0
    if not delta.resume_changed:
        print("No changes detected compared to last snapshot.")
        return 0
    print(f"Resume changed: {delta.previous_sha256[:10]} -> {delta.current_sha256[:10]}")
    print(f"  + Added/modified claims: {len(delta.added_claims)}")
    for c in delta.added_claims[:10]:
        print(f"    + [{c.project}] {c.text[:100]}")
    print(f"  - Removed claims: {len(delta.removed_claim_texts)}")
    for r in delta.removed_claim_texts[:10]:
        print(f"    - [{r['project']}] {r['text'][:100]}")
    if delta.added_topics:
        print(f"  + New topics (P0): {', '.join(delta.added_topics)}")
    if delta.removed_topics:
        print(f"  - Removed topics: {', '.join(delta.removed_topics)}")
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    state_path = Path(args.state).expanduser().resolve() if args.state else default_state_path()
    entry = update_mastery(state_path, args.target_id, args.level, notes=args.note or "")
    if args.json:
        print(json.dumps({"target_id": args.target_id, **entry}, ensure_ascii=False, indent=2))
    else:
        print(f"Marked {args.target_id} -> {entry['level']}" + (f" ({entry['notes']})" if entry.get("notes") else ""))
    return 0


def cmd_quiz(args: argparse.Namespace) -> int:
    parsed = parse_resume_file(args.resume)
    state_path = Path(args.state).expanduser().resolve() if args.state else default_state_path()
    state = load_state(state_path)
    delta = compute_delta(parsed, state)
    pmap = load_project_map(args.project_map)
    traces = trace_resume_evidence(
        parsed,
        project_map=pmap,
        search_roots=_resolve_paths(args.search_root),
        conversation_roots=[],
        max_anchors_per_project=5,
    )
    payload = build_study_payload(parsed, traces, delta, state)
    quiz_md = render_quiz_markdown(payload, limit=args.limit, only_priority=args.priority or "")
    if args.out:
        _atomic_write_text(Path(args.out).expanduser().resolve(), quiz_md)
        print(f"Wrote quiz pack -> {args.out}")
    else:
        print(quiz_md)
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    resume_path = Path(args.resume).expanduser().resolve()
    last_sig: tuple[int, int] | None = None
    cycles = 0
    while True:
        try:
            st = resume_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError as exc:
            print(f"[watch] waiting for {resume_path}: {exc}", file=sys.stderr)
            sig = None
        if sig is not None and sig != last_sig:
            _run_analyze(args, persist=True)
            last_sig = sig
            cycles += 1
            if args.max_updates and cycles >= args.max_updates:
                return 0
        time.sleep(max(0.2, args.interval))


def cmd_init_map(args: argparse.Namespace) -> int:
    parsed = parse_resume_file(args.resume)
    search_roots = _resolve_paths(args.search_root)
    from evidence_tracer import match_project_roots

    entries = []
    for proj in parsed.projects:
        matched = match_project_roots(proj, [], search_roots=search_roots)
        entries.append({
            "match": proj.slugs[:5] or [proj.title],
            "paths": [str(p) for p in matched],
            "resume_title": proj.title,
        })
    payload = {"schema_version": 1, "projects": entries}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        _atomic_write_text(Path(args.out).expanduser().resolve(), text)
        print(f"Wrote project map ({len(entries)} entries) -> {args.out}")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resume-prep",
        description="Dynamic resume-driven interview knowledge backfill engine (Python stdlib only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def _add_common_analyze(p: argparse.ArgumentParser) -> None:
        p.add_argument("resume", help="Path to Markdown resume file.")
        p.add_argument("--project-map", default="", help="Optional JSON mapping resume projects to local folders.")
        p.add_argument("--search-root", action="append", default=[], help="Parent directory to auto-match local repos (repeatable).")
        p.add_argument("--session-root", action="append", default=[], help="Codex/Claude transcript root directory (repeatable).")
        p.add_argument("--state", default="", help="Path to mastery & snapshot state JSON.")
        p.add_argument("--out", default="", help="Write Markdown study guide to this file.")
        p.add_argument("--json-out", default="", help="Write structured JSON report to this file.")
        p.add_argument("--json", action="store_true", help="Print JSON payload to stdout.")
        p.add_argument("--max-anchors", type=int, default=10, help="Max source anchors per project (default: 10).")
        p.add_argument("--no-save-state", action="store_true", help="Do not overwrite the saved resume snapshot.")

    p_analyze = sub.add_parser("analyze", help="Analyze resume, trace code/sessions, diff state, and emit backfill guide.")
    _add_common_analyze(p_analyze)
    p_analyze.set_defaults(func=cmd_analyze)

    p_watch = sub.add_parser("watch", help="Watch resume file for edits and regenerate guide automatically.")
    _add_common_analyze(p_watch)
    p_watch.add_argument("--interval", type=float, default=1.5, help="Poll interval in seconds (default: 1.5).")
    p_watch.add_argument("--max-updates", type=int, default=0, help="Stop after N updates (0 = run forever).")
    p_watch.set_defaults(func=cmd_watch)

    p_diff = sub.add_parser("diff", help="Show exact claim and knowledge-topic delta since last snapshot.")
    p_diff.add_argument("resume", help="Path to Markdown resume file.")
    p_diff.add_argument("--state", default="", help="Path to state JSON.")
    p_diff.add_argument("--json", action="store_true", help="Print JSON delta.")
    p_diff.set_defaults(func=cmd_diff)

    p_mark = sub.add_parser("mark", help="Mark mastery status for a topic_id or claim_id.")
    p_mark.add_argument("target_id", help="Topic ID (e.g. rag-chunking-pipeline) or claim ID (clm-...).")
    p_mark.add_argument("level", choices=VALID_LEVELS, help="New mastery level.")
    p_mark.add_argument("--note", default="", help="Optional personal note or key takeaway.")
    p_mark.add_argument("--state", default="", help="Path to state JSON.")
    p_mark.add_argument("--json", action="store_true", help="Print JSON output.")
    p_mark.set_defaults(func=cmd_mark)

    p_quiz = sub.add_parser("quiz", help="Generate targeted 3-round mock-interview drill questions.")
    p_quiz.add_argument("resume", help="Path to Markdown resume file.")
    p_quiz.add_argument("--project-map", default="", help="Optional project map JSON.")
    p_quiz.add_argument("--search-root", action="append", default=[], help="Auto-match local project parent dir.")
    p_quiz.add_argument("--state", default="", help="Path to state JSON.")
    p_quiz.add_argument("--limit", type=int, default=5, help="Max topics in quiz (default: 5).")
    p_quiz.add_argument("--priority", default="", help="Filter by priority (P0, P1, P2).")
    p_quiz.add_argument("--out", default="", help="Write quiz Markdown to this file.")
    p_quiz.set_defaults(func=cmd_quiz)

    p_init = sub.add_parser("init-map", help="Generate starter projects.json from a Markdown resume.")
    p_init.add_argument("resume", help="Path to Markdown resume file.")
    p_init.add_argument("--search-root", action="append", default=[], help="Parent dir to auto-match repos.")
    p_init.add_argument("--out", default="", help="Output JSON file path.")
    p_init.set_defaults(func=cmd_init_map)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
