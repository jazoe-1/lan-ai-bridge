"""Prioritize and review current duplicate evidence using reader snapshots only."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from collections import defaultdict, deque
from itertools import chain
from pathlib import Path, PurePosixPath


DECISIONS = ("intentional", "merge", "false_positive", "defer")
NON_RUNTIME_DIRS = {
    "test", "tests", "autotest", "fixtures", "mocks", "example", "examples", "docs",
    "benchmark", "benchmarks", "research", "backups",
}
STRENGTH = {
    "identical-file": 3,
    "same-implementation": 3,
    "normalized-file": 2,
    "renamed-implementation": 2,
    "copied-block": 2,
}
SIDE_LINES = 65
SIDE_CHARS = 12_000


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _application_path(path):
    """Conventions provide ranking context, never proof of production use."""
    location = PurePosixPath(path)
    stem = location.stem.casefold()
    return (not any(part.casefold() in NON_RUNTIME_DIRS for part in location.parts[:-1])
            and not stem.startswith(("test_", "mock_"))
            and not stem.endswith(("_test", ".test", ".spec")))


def _identify_groups(groups, paths):
    split, hashes = {}, {}
    for group in groups:
        members = []
        for member in group["members"]:
            path = member["path"]
            source = paths.get(path)
            if source is None or source.status != "read" or not source.digest:
                continue
            start = member.get("line", 1)
            end = member.get("end") or start
            if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
                continue
            key = (path, start, end)
            if member.get("symbol") == "<whole file>":
                digest = source.digest
            else:
                if key not in hashes:
                    if path not in split:
                        split[path] = source.text.splitlines()
                    lines = split[path]
                    hashes[key] = _digest(lines[start-1:end]) if end <= len(lines) else ""
                digest = hashes[key]
            if digest:
                members.append((path, member.get("symbol") or "", digest))
        if len(members) == len(group["members"]) and len(members) > 1:
            # Ignore line movement, but do not carry a decision to edited proof.
            identity = _digest([group["kind"], group.get("relationship"), sorted(members)])
            ordered = sorted(group["members"], key=lambda member: (member["path"], member["line"], member.get("symbol", "")))
            yield identity, dict(group, members=ordered)


def duplicate_candidate_ids(audit):
    """Identify static groups with the same source evidence used when reviewing."""
    paths = {record.path: record for record in audit.files}
    return dict(_identify_groups(audit.duplicates, paths))


class DuplicateReview:
    def __init__(self, storage, project):
        project = Path(project).resolve()
        project_key = _digest(os.path.normcase(str(project)))[:20]
        storage = Path(storage).resolve()
        if storage.is_relative_to(project):
            storage = (Path.home() / ".agent-explain" / project_key).resolve()
        self.path = storage / f"duplicate-reviews-{project_key}.json"
        self.project = project
        self._lock = threading.RLock()
        self._audit = None
        self._semantic = None
        self._static_candidates = {}
        self._candidates = {}
        self._routes = {}
        self._documented_entries = {}
        self._callers = {}
        self._decisions = self._read_decisions()

    def _read_decisions(self):
        if self.path.is_symlink():
            return {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(saved, dict) or saved.get("schema") != 1 or not isinstance(saved.get("decisions"), dict):
            return {}
        return {key: value for key, value in saved["decisions"].items()
                if isinstance(value, dict) and value.get("decision") in DECISIONS}

    @staticmethod
    def _runtime_routes(audit, paths, documented):
        """Find static routes from document-backed and executable entries."""
        roots = sorted(
            (record.path for record in paths.values() if record.status == "read"
             and (record.entries or record.path in documented) and _application_path(record.path)),
            key=lambda path: (path not in documented, path),
        )
        links = defaultdict(list)
        callers = defaultdict(list)
        for edge in audit.call_edges:
            callers[edge["to"]].append(edge)
        for edge in chain(audit.call_edges, audit.dependencies):
            if edge["from"] != edge["to"] and _application_path(edge["to"]):
                links[edge["from"]].append(edge)
        routes = {root: (root, 0, None) for root in roots}
        pending = deque(roots)
        while pending:
            origin = pending.popleft()
            root, depth, _ = routes[origin]
            for edge in links.get(origin, ()):
                target = edge["to"]
                if target not in routes:
                    routes[target] = (root, depth + 1, edge)
                    pending.append(target)
        return routes, callers

    def _load_candidates(self, index, semantic):
        audit = index["audit"]
        if audit is self._audit and semantic is self._semantic:
            return
        paths = index["paths"]
        if audit is not self._audit:
            computed = index.get("duplicate_candidate_ids")
            self._static_candidates = computed if computed is not None else dict(_identify_groups(audit.duplicates, paths))
            documented = index.get("documented_entries", {})
            self._documented_entries = dict(documented) if isinstance(documented, dict) else dict.fromkeys(documented)
            self._routes, self._callers = self._runtime_routes(audit, paths, self._documented_entries)
        candidates = {key: ("static", group) for key, group in self._static_candidates.items()}
        for key, group in _identify_groups((semantic or {}).get("feature_overlaps", ()), paths):
            candidates.setdefault(key, ("ai", group))
        self._candidates = candidates
        self._audit, self._semantic = audit, semantic

    def _priority(self, group, recent):
        paths = {item["path"] for item in group["members"]}
        recent_hits = sorted(recent & paths)
        routes = self._routes
        connected = [path for path in paths if path in routes]
        linked = sorted(connected, key=lambda path: (routes[path][1], path))
        implementation = any(_application_path(path) for path in paths)
        strength = STRENGTH.get(group["kind"], 1)
        route = routes[linked[0]] if linked else None
        impact = (30 if route and route[1] == 0 else 20 if route else 5 if implementation else 0)
        score = strength * 40 + (55 if recent_hits else 0) + impact + min(len(paths), 8)
        entry = None
        if route:
            entry = {"path": route[0], "target": linked[0], "depth": route[1],
                     "documented": route[0] in self._documented_entries}
        return {"score": score, "strength": strength, "recent_paths": recent_hits[:4],
                "entry": entry, "non_test_path": implementation}

    def queue(self, index, semantic=None, *, recent_paths=(), recent_label="", query="", offset=0,
              limit=20, scope="all", status="pending", recent_only=False):
        if status not in (*DECISIONS, "all", "pending"):
            raise ValueError("无法识别审查状态")
        audit = index["audit"]
        semantic_data = semantic or {}
        needle = query.strip().casefold()
        offset = max(0, offset)
        limit = min(60, max(1, limit))
        recent = frozenset(recent_paths)
        selected = []
        counts = dict.fromkeys(("pending", *DECISIONS), 0)
        if scope == "unreferenced":
            selected = [item for item in audit.unreferenced
                        if needle in (item["path"] + " " + item["symbol"]).casefold()
                        and (not recent_only or item["path"] in recent)]
        else:
            with self._lock:
                self._load_candidates(index, semantic)
                for candidate_id, (origin, group) in self._candidates.items():
                    if scope not in ("all", origin, group["kind"]):
                        continue
                    if needle and not any(needle in (member["path"] + " " + member.get("symbol", "")).casefold() for member in group["members"]):
                        continue
                    priority = self._priority(group, recent)
                    if recent_only and not priority["recent_paths"]:
                        continue
                    review = self._decisions.get(candidate_id)
                    decision = review["decision"] if review else "pending"
                    counts[decision] += 1
                    if status == "all" or decision == status:
                        selected.append((priority["score"], candidate_id, group, priority, review))
            selected.sort(key=lambda row: (-row[0], row[1]))
        total = len(selected)
        if offset >= total:
            offset = ((total - 1) // limit) * limit if total else 0
        items = selected[offset:offset+limit]
        if scope != "unreferenced":
            items = [dict(group, id=candidate_id, priority=priority, review=review)
                     for _, candidate_id, group, priority, review in items]
        return {"items": items, "total": total, "offset": offset, "complete": audit.complete,
                "counts": counts, "recent_label": recent_label if recent else "",
                "static_total": len(audit.duplicates), "ai_total": len(semantic_data.get("feature_overlaps", ())),
                "coverage": audit.duplicate_coverage(), "compared_pairs": semantic_data.get("compared_pairs", 0),
                "script_pairs": semantic_data.get("script_pairs")}

    def _member_detail(self, index, member):
        path = member["path"]
        source = index["paths"][path]
        pivot = member["line"]
        end = member.get("end") or pivot
        lines = source.text.splitlines()
        start = max(1, pivot - 3)
        shown = []
        remaining = SIDE_CHARS
        for number in range(start, min(len(lines), end + 3, start + SIDE_LINES - 1) + 1):
            if remaining <= 0:
                break
            code = lines[number - 1]
            if len(code) > remaining:
                code = code[:remaining] + "…"
            shown.append({"line": number, "text": code, "candidate": pivot <= number <= end})
            remaining -= max(1, len(code))
        callers = self._callers.get(path, ())
        # A resolved call to the matched function gets its own label. File-level imports
        # are separate because they give no direct proof the matched range runs.
        exact_calls = [edge for edge in callers if pivot <= edge.get("definition_line", -1) <= end]
        incoming = index["incoming"].get(path, ())
        route = self._routes.get(path)
        steps = []
        current = path
        while route and current in self._routes and len(steps) < 6:
            edge = self._routes[current][2]
            if edge is None:
                break
            steps.append(edge)
            current = edge["from"]
        entry_route = None
        if route:
            entry = route[0]
            python_entries = index["paths"][entry].entries
            entry_route = {"entry": entry, "entry_line": python_entries[0] if python_entries else 1,
                           "distance": route[1], "steps": list(reversed(steps)),
                           "document": self._documented_entries.get(entry)}
        return {**member, "line": pivot, "end": end, "lines": shown,
                "truncated": not shown or shown[-1]["line"] < min(end+3, len(lines)) or remaining < 0,
                "calls": exact_calls[:12], "call_total": len(exact_calls),
                "imports": incoming[:12], "import_total": len(incoming),
                "entry_route": entry_route}

    def compare(self, index, semantic, candidate_id, *, left_slot=0, right_slot=1):
        with self._lock:
            self._load_candidates(index, semantic)
            if candidate_id not in self._candidates:
                raise KeyError("候选已变化，请返回列表刷新")
            _, group = self._candidates[candidate_id]
            members = group["members"]
            if not 0 <= left_slot < len(members) or not 0 <= right_slot < len(members) or left_slot == right_slot:
                raise ValueError("请选择两处不同的候选位置")
            return {"id": candidate_id, "group": group, "review": self._decisions.get(candidate_id),
                    "left": self._member_detail(index, members[left_slot]),
                    "right": self._member_detail(index, members[right_slot])}

    def decide(self, index, semantic, candidate_id, decision):
        if not isinstance(candidate_id, str) or not isinstance(decision, str) or decision not in (*DECISIONS, "pending"):
            raise ValueError("无法识别审查状态")
        with self._lock:
            self._load_candidates(index, semantic)
            if candidate_id not in self._candidates:
                raise RuntimeError("候选依据已变化，请刷新后重新核对")
            path = self.path
            if path.parent.resolve().is_relative_to(self.project):
                raise RuntimeError("审查记录需要保存在项目目录外")
            saved = dict(self._decisions)
            if decision == "pending":
                saved.pop(candidate_id, None)
            else:
                saved[candidate_id] = {"decision": decision, "updated_at": time.time()}
            temporary = None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    json.dump({"schema": 1, "decisions": saved}, handle, ensure_ascii=False, sort_keys=True)
                temporary.replace(path)
            except OSError as exc:
                raise RuntimeError(f"无法保存审查记录：{exc.strerror or '存储不可用'}") from exc
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            self._decisions = saved
            return {"id": candidate_id, "review": saved.get(candidate_id)}
