"""Turn evidence from structured log records and read-only project observations."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from difflib import unified_diff
from pathlib import Path, PurePosixPath

from project_audit import EXCLUDED_DIRS, SENSITIVE_NAMES, TEXT_EXTS
from web_duplicate_review import duplicate_candidate_ids


_PATCH = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$")
_EXIT = re.compile(r"^(?:Process exited with code|exit code:)\s*(-?\d+)\s*$", re.I | re.M)
_TESTS = (
    (r"(?:python(?:3|w)?(?:\.exe)?|py)\s+(?:-[\w.]+\s+)*-m\s+(?:unittest|pytest)\b", "Python 测试"),
    (r"pytest(?:\.exe)?\b", "pytest"),
    (r"(?:npm|pnpm|yarn)(?:\.cmd)?\s+(?:run\s+)?test\b", "JavaScript 测试"),
    (r"(?:cargo|go|dotnet)\s+test\b", "项目测试"),
    (r"(?:node)(?:\.exe)?\s+--check\b", "JavaScript 语法检查"),
)
_WRAPPED_CALL = re.compile(r"(?:[ \t]*// @exec:[^\n]*\n)?\s*text\(await tools\.(exec_command|apply_patch)\((.*)\)\);?\s*", re.S)
_JS_STRING = r'(?:"(?:[^"\\\r\n]|\\[\s\S])*"|\'(?:[^\'\\\r\n]|\\[\s\S])*\'|`(?:[^`\\]|\\[\s\S])*`)'
_JS_PROPERTY = re.compile(r'\s*([A-Za-z_]\w*|"[A-Za-z_]\w*")\s*:\s*(' + _JS_STRING + r'|-?\d+|true|false|null)\s*(,|$)')
_JS_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\r\n|[\s\S])")
_JS_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "\n": "", "\r\n": ""}


def _object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            result = json.loads(value)
        except ValueError:
            return {}
        return result if isinstance(result, dict) else {}
    return {}


def _tool_literal(value):
    """Decode the single tool's literal arguments, without evaluating JS."""
    value = value.strip()
    try:
        return json.loads(value)
    except ValueError:
        pass
    if re.fullmatch(_JS_STRING, value):
        if value.startswith("`") and "${" in value:
            raise ValueError("dynamic tool argument")
        def unescape(match):
            token = match[1]
            if len(token) > 1 and token[0] in "ux":
                return chr(int(token[1:], 16))
            return _JS_ESCAPES.get(token, token)
        return _JS_ESCAPE.sub(unescape, value[1:-1])
    if value.startswith("{") and value.endswith("}"):
        fields, remaining = {}, value[1:-1].strip()
        while remaining:
            match = _JS_PROPERTY.match(remaining)
            if not match:
                raise ValueError("dynamic tool options")
            fields[match[1].strip('"')] = _tool_literal(match[2])
            remaining = remaining[match.end():].strip()
        return fields
    raise ValueError("unsupported tool arguments")


def _check_label(command):
    if not isinstance(command, str) or not command.strip() or re.search(r"[;|&`\r\n<>]|\$\(", command):
        return None
    return next((label for pattern, label in _TESTS if re.match(pattern, command.strip(), re.I)), None)


def _patch_files(patch, cwd):
    if not isinstance(patch, str) or not patch.startswith("*** Begin Patch"):
        return []
    rows, edit, lines = [], None, []
    for line in patch.splitlines()[1:]:
        match = _PATCH.fullmatch(line)
        if match or line == "*** End Patch":
            if edit is not None:
                rows.append({**edit, "patch": "\n".join(lines)[:18000]})
            if not match or len(rows) >= 100:
                break
            edit = {"kind": {"Add": "added", "Update": "modified", "Delete": "deleted"}[match[1]], "path": match[2], "cwd": cwd}
            lines = []
        elif edit is not None and len(lines) < 260:
            if line.startswith("*** Move to: "):
                edit["to"] = line.removeprefix("*** Move to: ")
            elif line.startswith(("+", "-", " ", "@@")):
                lines.append(line[:1500])
    return rows


@dataclass
class Turn:
    id: str
    start_event: int
    start_time: str
    end_event: int | None = None
    end_time: str = ""
    status: str = "working"
    edits: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)

    def snapshot(self):
        return Turn(self.id, self.start_event, self.start_time, self.end_event, self.end_time, self.status, self.edits.copy(), self.checks.copy())


class TurnTrace:
    def __init__(self):
        self.turns = []
        self.pending = {}

    def start(self, key, position, timestamp):
        if self.turns and self.turns[-1].id == key:
            return
        if self.turns and self.turns[-1].end_event is None:
            self.finish("unknown", position, timestamp)
        self.turns.append(Turn(key, position, timestamp))

    def finish(self, status, position, timestamp, key=""):
        turn = self.turns[-1] if self.turns else None
        if turn and (not key or turn.id == key) and turn.end_event is None:
            turn.status, turn.end_event, turn.end_time = status, position, timestamp

    def _record_call(self, name, call, arguments, cwd):
        if not self.turns or not call or self.turns[-1].end_event is not None:
            return
        wrapped = False
        if name == "exec" and isinstance(arguments, str):
            match = _WRAPPED_CALL.fullmatch(arguments)
            if match:
                name, arguments = match.groups()
                try:
                    arguments = _tool_literal(arguments)
                except ValueError:
                    return
                wrapped = True
        args = _object(arguments)
        if name in {"apply_patch", "ApplyPatch"}:
            edits = _patch_files(args.get("patch") or args.get("input") or arguments, cwd)
        elif name in {"Edit", "Write", "MultiEdit"} and isinstance(args.get("file_path"), str):
            original, replacement = args.get("old_string"), args.get("new_string")
            diff = ""
            if isinstance(original, str) and isinstance(replacement, str):
                diff = "\n".join(unified_diff(original[:18000].splitlines(), replacement[:18000].splitlines(), lineterm=""))[:18000]
            edits = [{"kind": "modified", "path": args["file_path"], "cwd": cwd, "patch": diff}]
        else:
            edits = []
        label = _check_label(args.get("cmd") or args.get("command")) if name in {"exec_command", "Bash"} else None
        if edits or label:
            workdir = args.get("workdir")
            self.pending[str(call)] = (self.turns[-1], edits, label, wrapped, name, workdir if isinstance(workdir, str) else cwd)
            if len(self.pending) > 256:
                self.pending.pop(next(iter(self.pending)))

    def _record_result(self, call, output, *, is_error=None):
        record = self.pending.pop(str(call), None)
        if not record:
            return
        turn, edits, label, wrapped, name, cwd = record
        if isinstance(output, list):
            output = "\n".join(part["text"] for part in output if isinstance(part, dict) and part.get("type") in {"text", "input_text", "output_text"} and isinstance(part.get("text"), str))
        result = _object(output)
        raw = output if isinstance(output, str) else ""
        if wrapped:
            # Only the exact single-tool wrapper above is understood. Its
            # exit code remains paired with the native call, not model prose.
            result = {}
            for line in raw.splitlines():
                possible = _object(line.strip())
                if "exit_code" in possible:
                    result = possible
                    break
        exit_code = result.get("exit_code")
        if type(exit_code) is not int and not wrapped:
            first_lines = "\n".join(raw.partition("\nOutput:")[0].splitlines()[:7])
            if match := _EXIT.search(first_lines):
                exit_code = int(match[1])
        if is_error is True and exit_code == 0:
            exit_code = None
        patch_success = name == "apply_patch" and (raw.startswith("Success. Updated the following files:") or (wrapped and raw.startswith("Script completed\n") and raw.strip().splitlines()[-1] == "{}"))
        success = is_error is not True and (exit_code == 0 if type(exit_code) is int else is_error is False or patch_success)
        if edits and success:
            turn.edits.extend(edits[:max(0, 250-len(turn.edits))])
        if label and (type(exit_code) is int or is_error is not None):
            if len(turn.checks) < 100:
                turn.checks.append({"label": label, "status": "passed" if success else "failed", "exit_code": exit_code if type(exit_code) is int else None, "cwd": cwd})

    def feed(self, row, position, cwd, timestamp, agent):
        kind, payload = row.get("type"), _object(row.get("payload"))
        subtype = payload.get("type")
        if kind == "event_msg" and subtype == "task_started":
            key = str(payload.get("turn_id") or f"turn-{position}-{len(self.turns)}")
            self.start(key, position, timestamp)
        elif kind == "event_msg" and subtype in {"task_complete", "turn_aborted"}:
            self.finish("completed" if subtype == "task_complete" else "interrupted", position, timestamp, str(payload.get("turn_id") or ""))
        elif kind == "response_item" and subtype in {"function_call", "custom_tool_call"}:
            self._record_call(payload.get("name"), payload.get("call_id"), payload.get("arguments") or payload.get("input"), cwd)
        elif kind == "response_item" and subtype in {"function_call_output", "custom_tool_call_output"}:
            self._record_result(payload.get("call_id"), payload.get("output"))
        elif agent == "claude":
            message = _object(row.get("message"))
            content = message.get("content")
            for part in content if isinstance(content, list) else []:
                if not isinstance(part, dict):
                    continue
                if kind == "assistant" and part.get("type") == "tool_use":
                    self._record_call(part.get("name"), part.get("id"), part.get("input"), cwd)
                elif kind == "user" and part.get("type") == "tool_result":
                    result = part.get("content")
                    if isinstance(result, list):
                        result = "\n".join(part.get("text", "") for part in result if isinstance(part, dict) and isinstance(part.get("text"), str))
                    self._record_result(part.get("tool_use_id"), result, is_error=bool(part.get("is_error")))


def _relative_path(root, raw, cwd=None):
    if not isinstance(raw, str) or not raw or "\0" in raw:
        return None
    try:
        path = Path(raw)
        base = Path(cwd) if cwd and Path(cwd).is_absolute() else root
        full = (base / path).resolve()
        name = full.relative_to(root).as_posix()
    except (OSError, ValueError, RuntimeError):
        return None
    parts = PurePosixPath(name).parts
    suffix = full.suffix.lower()
    if (not parts or any(part in EXCLUDED_DIRS for part in parts) or full.name.lower() in SENSITIVE_NAMES
            or full.name.lower().startswith(".env.") or suffix in {".env", ".pem", ".key", ".p12", ".pfx"}):
        return None
    return name


def _in_project(root, path):
    if not path:
        return True
    try:
        return (root / path).resolve().is_relative_to(root)
    except (OSError, ValueError, RuntimeError):
        return False


def _readable_or_deleted(path, paths, *, deleted=False):
    record = paths.get(path)
    if record:
        return record.status == "read"
    name = PurePosixPath(path)
    if not deleted or name.suffix.lower() not in TEXT_EXTS:
        return False
    return not any(parent.as_posix()+"/" in paths and paths[parent.as_posix()+"/"].status == "excluded" for parent in name.parents)


class TurnWork:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self._lock = threading.RLock()
        self._audit = None
        self._files = {}
        self._groups = {}
        self._baselines = OrderedDict()
        self._seen = set()
        self._active = None
        self._git_at = -100.0
        self._git_rows = None

    def _git(self, *args):
        try:
            return subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", "-c", "core.fsmonitor=false", "-C", str(self.root), *args],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return None

    def observe(self, conversation, audit):
        """Keep the last complete scan before a recorded turn transition."""
        with self._lock:
            if conversation and conversation.turns:
                current = conversation.turns[-1]
                key = (str(conversation.path), current.id)
                if key not in self._seen:
                    # The first turn already open when the page connects has
                    # no known before state. For later turns use an observed
                    # snapshot at or before the recorded start, never a claim
                    # that one agent authored those changes.
                    if self._audit is not None and self._active and current.status == "working":
                        self._baselines[key] = (self._files, self._groups, None, None)
                    self._seen.add(key)
                    if len(self._baselines) > 5:
                        self._baselines.popitem(last=False)
                if self._active != key and self._active in self._baselines:
                    before, groups, _, _ = self._baselines[self._active]
                    self._baselines[self._active] = (before, groups, self._files, self._groups)
                self._active = key
            if audit.complete and self._audit is not audit:
                self._audit = audit
                self._files = {file.path: file for file in audit.files if file.status == "read"}
                self._groups = duplicate_candidate_ids(audit)
                if self._active in self._baselines:
                    before, groups, _, _ = self._baselines[self._active]
                    self._baselines[self._active] = (before, groups, self._files, self._groups)

    def group_ids(self, audit):
        with self._lock:
            return self._groups if self._audit is audit else duplicate_candidate_ids(audit)

    def workspace(self, paths):
        with self._lock:
            now = time.monotonic()
            if now - self._git_at > 5:
                git_root = self._git("rev-parse", "--show-toplevel")
                prefix = None
                if git_root:
                    try:
                        subdir = self.root.relative_to(Path(os.fsdecode(git_root).strip()).resolve()).as_posix()
                        prefix = "" if subdir == "." else subdir + "/"
                    except (OSError, ValueError, RuntimeError):
                        pass
                data = self._git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--", ".") if prefix is not None else None
                self._git_rows = None if data is None else [
                    (item[:2], item[3+len(prefix):]) for item in os.fsdecode(data).split("\0")
                    if len(item) > 3 and item[3:].startswith(prefix)
                ]
                self._git_at = now
            rows = self._git_rows
        if rows is None:
            return None
        return [{"path": path, "status": status.strip()} for status, raw in rows
                if (path := _relative_path(self.root, raw)) and _readable_or_deleted(path, paths, deleted="D" in status)]

    def view(self, conversation, index, turn_id=""):
        from conversation_index import user_request_text

        turns = conversation.turns if conversation else ()
        turn = next((value for value in turns if value.id == turn_id), None) if turn_id else (turns[-1] if turns else None)
        if turn_id and turn is None:
            raise KeyError("找不到该轮次的记录")
        index_paths = index["paths"]
        workspace = self.workspace(index_paths)
        choices = [{"id": t.id, "start": t.start_time, "status": t.status} for t in reversed(turns)]
        if not turn:
            return {"turns": choices, "turn": None, "workspace": (workspace or [])[:50], "workspace_total": len(workspace or []), "git_available": workspace is not None}
        saved = {}
        for edit in turn.edits:
            path = _relative_path(self.root, edit["path"], edit["cwd"])
            destination = _relative_path(self.root, edit["to"], edit["cwd"]) if edit.get("to") else None
            if path and _readable_or_deleted(destination or path, index_paths, deleted=edit["kind"] == "deleted"):
                name = destination or path
                saved[name] = {"path": name, "kind": edit["kind"], "basis": "tool_record", "has_diff": bool(edit["patch"])}
        key = (str(conversation.path), turn.id)
        with self._lock:
            baseline = self._baselines.get(key)
        observed, newly_seen = {}, []
        if baseline and baseline[2] is not None:
            before, groups, after, current_groups = baseline
            for path in before.keys() | after.keys():
                first, current = before.get(path), after.get(path)
                if first and current and first.digest == current.digest:
                    continue
                observed[path] = {"path": path, "kind": "modified" if first and current else "added" if current else "deleted", "basis": "observed", "has_diff": True}
            for signature, candidate in current_groups.items():
                if signature not in groups and any(member["path"] in observed for member in candidate["members"]):
                    newly_seen.append({"id": signature, "kind": candidate["kind"], "members": candidate["members"][:5]})
        changes = sorted(({**observed, **saved}).values(), key=lambda item: (item["basis"] != "tool_record", item["path"]))
        modules = {}
        changed_paths = {row["path"] for row in changes}
        reverse_calls = {}
        for edge in index["audit"].call_edges:
            if edge["to"] in changed_paths:
                reverse_calls.setdefault(edge["to"], []).append(edge)
        for change in changes:
            path = change["path"]
            own_module = path.split("/", 1)[0]
            modules.setdefault(own_module, {"module": own_module, "from": path, "to": path, "line": None})
            for edge in index["incoming"].get(path, []) + reverse_calls.get(path, []):
                origin = edge["from"]
                module = origin.split("/", 1)[0]
                modules.setdefault(module, {"module": module, "from": origin, "to": path, "line": edge["line"]})
        stop = turn.end_event if turn.end_event is not None else len(conversation.events)
        events = conversation.events[turn.start_event:stop]
        request = next((text for i, event in enumerate(events, turn.start_event) if event.role == "user" and i not in conversation.context_events and (text := user_request_text(event.text))), "")
        result = next((e.text for e in reversed(events) if e.role == "assistant" and e.phase == "result"), "")
        pending = [line.strip()[:260] for line in result.splitlines() if re.search(r"尚未|待核对|待验证|待处理|未完成|仍需|后续需|not yet|not run|remaining|pending", line, re.I)][:5]
        message_id = sum(event.phase != "command" for event in conversation.events[:turn.start_event])
        checks = [{k: v for k, v in check.items() if k != "cwd"} for check in turn.checks if _in_project(self.root, check["cwd"])]
        return {"turns": choices, "turn": {"id": turn.id, "start": turn.start_time, "end": turn.end_time, "status": turn.status, "checks": checks,
                                             "request": request[:800], "result": result[:1200], "reported_pending": pending, "message_id": message_id},
                "changes": changes[:100], "change_total": len(changes), "affected": list(modules.values())[:15], "affected_total": len(modules),
                "baseline": bool(baseline and baseline[2] is not None), "new_duplicates": newly_seen[:8], "new_duplicate_total": len(newly_seen),
                "workspace": (workspace or [])[:50], "workspace_total": len(workspace or []), "git_available": workspace is not None}

    def diff(self, conversation, index, turn_id, path, basis):
        safe = _relative_path(self.root, path)
        if safe != path:
            raise KeyError("该文件不在可查看的项目范围内")
        path_record = index["paths"].get(path)
        if basis == "workspace" and any(item["path"] == path for item in self.workspace(index["paths"]) or []):
            data = self._git("diff", "--no-ext-diff", "--no-textconv", "HEAD", "--", path)
            if data == b"" and path_record and path_record.status == "read":
                return {"text": "\n".join(unified_diff([], path_record.text.splitlines(), fromfile="/dev/null", tofile=path, lineterm=""))[:24000], "basis": basis}
            return {"text": (data or b"").decode("utf-8", "replace")[:24000], "basis": basis}
        if conversation and basis == "tool_record" and path_record and path_record.status == "read":
            selected = next((t for t in conversation.turns if t.id == turn_id), None)
            patches = [edit["patch"] for edit in selected.edits if _relative_path(self.root, edit.get("to") or edit["path"], edit["cwd"]) == path] if selected else []
            if patches:
                return {"text": "\n\n".join(patches)[:24000], "basis": basis}
        if conversation and basis == "observed":
            with self._lock:
                baseline = self._baselines.get((str(conversation.path), turn_id))
            if baseline and baseline[2] is not None:
                first, last = baseline[0].get(path), baseline[2].get(path)
                if first or last:
                    old = first.text.splitlines() if first else []
                    new = last.text.splitlines() if last else []
                    return {"text": "\n".join(unified_diff(old, new, fromfile=f"观察前/{path}", tofile=f"观察后/{path}", lineterm=""))[:24000], "basis": basis}
        raise KeyError("该项目范围内暂无这份差异证据")
