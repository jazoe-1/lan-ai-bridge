"""Read and follow existing Codex/Claude transcripts without touching the agents.

Native JSONL files are decoded incrementally. Source directories are scanned
again to discover new sessions; unchanged files are never parsed a second time.
"""

from __future__ import annotations

import json
import ntpath
import posixpath
import os
import re
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from parser import Event
from web_turns import Turn, TurnTrace


TRANSCRIPT_SUFFIXES = {".jsonl", ".ndjson", ".json", ".md"}
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".agent-explain-audit"}
GOAL_STATUSES = {"active", "paused", "blocked", "usage_limited", "budget_limited", "complete"}
_LEADING_CONTEXT = re.compile(r"^<(environment_context|permissions instructions|system-reminder)(?:\s[^>]*)?>.*?</\1>\s*", re.DOTALL)
_INTERNAL_USER = re.compile(r"^<(?:codex_internal_context|subagent_notification|send_user_message_question_reply|task-notification|local-command-caveat|local-command-stdout|local-command-stderr|command-name|system-reminder|user-prompt-submit-hook)(?:\s|>)")


@dataclass
class Conversation:
    path: Path
    agent: str
    title: str
    events: list[Event] = field(default_factory=list)
    session_id: str = ""
    project_hint: str = ""
    modified: float = 0
    branch: str = ""
    activity: str = "unknown"
    turn_start: int | None = None
    native_thread_id: str = ""
    subagent: bool = False
    native_goal: dict | None = None
    context_events: frozenset[int] = field(default_factory=frozenset)
    turns: tuple[Turn, ...] = field(default_factory=tuple)

    @property
    def message_count(self) -> int:
        return sum(event.phase != "command" for event in self.events)

    @property
    def last_text(self) -> str:
        return self.events[-1].text if self.events else ""


def _text(value: Any) -> str:
    """Read text blocks only: never stringify tool arguments, results or thinking."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(text for part in value if (text := _text(part)))
    if isinstance(value, dict):
        kind = str(value.get("type", "text")).lower()
        if kind not in {"text", "input_text", "output_text"}:
            return ""
        return str(value.get("text", ""))
    return ""


def user_request_text(text: str) -> str:
    text = text.strip()
    while match := _LEADING_CONTEXT.match(text):
        text = text[match.end():].lstrip()
    if text.startswith(("<environment_context", "<permissions instructions")) or _INTERNAL_USER.match(text):
        return ""
    return text


def _path_key(value: str | Path) -> str:
    text = str(value)
    # Native metadata may use /var while macOS resolves the project to
    # /private/var, or Windows may write an 8.3 TEMP path. Resolve existing
    # local absolute paths before comparing; foreign/nonexistent paths retain
    # their lexical semantics (including Windows paths inspected on macOS).
    local = Path(text).expanduser()
    try:
        if local.is_absolute() and local.exists():
            text = str(local.resolve())
    except OSError:
        pass
    if ntpath.splitdrive(text)[0] or "\\" in text:
        return ntpath.normcase(ntpath.normpath(text)).replace("\\", "/").rstrip("/")
    return posixpath.normpath(text).rstrip("/") or "/"


def _within(candidate: str | Path, project: str | Path) -> bool:
    child, parent = _path_key(candidate), _path_key(project)
    return child == parent or child.startswith(parent.rstrip("/") + "/")


def _agent_for(path: Path) -> str:
    text = str(path).lower()
    return "claude" if "claude" in text else "codex" if "codex" in text or path.name.startswith("rollout-") else "session"


class TranscriptDecoder:
    def __init__(self, path: Path, agent: str | None = None):
        self.path = path
        self.agent = agent or _agent_for(path)
        self.session_id = path.stem
        self.project_hint = ""
        self.project_paths: set[str] = set()
        self.branch = ""
        self.activity = "unknown"
        self._active_turn = ""
        self._turn_start: int | None = None
        self._native_thread_id = ""
        self._native_goal: dict | None = None
        self._subagent = False
        self._context_events: set[int] = set()
        self._turn_trace = TurnTrace()
        self.events: list[Event] = []
        # Codex may persist the same message in response_item, event_msg and
        # item_completed. Match the nth occurrence across families so repeating
        # a question in a later turn is still shown.
        self._counts: dict[tuple[str, str, str], int] = defaultdict(int)
        self._slots: dict[tuple[str, str], list[int]] = defaultdict(list)
        self._ids: set[tuple[str, str]] = set()

    def feed(self, row: Any) -> None:
        if not isinstance(row, dict):
            return
        payload = row.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        for data in (row, payload):
            hint = data.get("cwd") or data.get("project_root") or data.get("workspace")
            if isinstance(hint, str) and hint:
                self.project_hint = hint
                self.project_paths.add(hint)
            for key in ("runtime_workspace_roots", "workspace_roots"):
                for root in data.get(key, []) or []:
                    if isinstance(root, str):
                        self.project_paths.add(root)
        kind = str(row.get("type", ""))
        if kind == "event_msg":
            subtype = payload.get("type")
            turn = str(payload.get("turn_id") or payload.get("root_turn_id") or "")
            if subtype == "task_started":
                self.activity, self._active_turn = "working", turn
                self._turn_start = len(self.events)
            elif subtype in {"task_complete", "turn_aborted"}:
                # A late completion for an older turn must not make a newer
                # turn appear finished. This is saved-log state, not a process
                # liveness probe: a crashed CLI can leave a working record.
                if not turn or not self._active_turn or turn == self._active_turn:
                    self.activity = "completed" if subtype == "task_complete" else "interrupted"
            elif subtype == "thread_goal_updated" and self._native_thread_id:
                goal = payload.get("goal")
                if payload.get("threadId") == self._native_thread_id:
                    if goal is None:
                        self._native_goal = None
                    elif isinstance(goal, dict) and goal.get("threadId") == self._native_thread_id:
                        objective, status = goal.get("objective"), goal.get("status")
                        if isinstance(objective, str) and objective.strip() and isinstance(status, str) and status in GOAL_STATUSES:
                            updated = goal.get("updatedAt")
                            self._native_goal = {"text": objective.strip(), "status": status,
                                                 "updated_at": updated * 1000 if isinstance(updated, int) else None,
                                                 "source": "transcript"}
        if kind == "session_meta":
            self.agent = "codex"
            self.session_id = str(payload.get("session_id") or payload.get("id") or self.session_id)
            # Subagent rollouts can share the parent's session_id. Native goals
            # belong to the distinct id recorded in session_meta.
            self._native_thread_id = str(payload.get("id") or payload.get("session_id") or "")
            source = payload.get("source")
            self._subagent |= bool(payload.get("parent_thread_id") or source == "subagent" or
                                   (isinstance(source, dict) and "subagent" in source))
            git = payload.get("git", {})
            if isinstance(git, dict):
                self.branch = str(git.get("branch", ""))
        self.session_id = str(row.get("sessionId") or row.get("session_id") or self.session_id)
        self.branch = str(row.get("gitBranch") or self.branch)
        timestamp = str(row.get("timestamp") or row.get("created_at") or "")
        self._turn_trace.feed(row, len(self.events), self.project_hint, timestamp, self.agent)

        if (isinstance(row.get("phase"), str)
                and row["phase"] in {"preparation", "result", "explanation", "chat", "status", "command"}
                and isinstance(row.get("text"), str)):
            event = Event.from_dict(row)
            event.agent = self.agent if event.agent == "session" else event.agent
            self.events.append(event)
            return

        family = kind
        message: dict[str, Any] = {}
        if kind == "response_item" and payload.get("type") == "message":
            self.agent, family, message = "codex", "response", payload
        elif kind == "event_msg":
            self.agent = "codex"
            subtype = payload.get("type")
            if subtype in {"user_message", "agent_message"}:
                family = "event"
                message = {"role": "user" if subtype == "user_message" else "assistant", "content": payload.get("message"), "phase": payload.get("phase")}
            elif subtype == "item_completed":
                item = payload.get("item", {})
                item_kind = str(item.get("type", "")).replace("_", "").lower()
                if item_kind in {"usermessage", "agentmessage"}:
                    family = "completed"
                    message = {**item, "role": "user" if item_kind == "usermessage" else "assistant", "content": item.get("content") or item.get("text")}
        elif kind == "item.completed":
            item = row.get("item", {})
            if item.get("type") == "agent_message":
                self.agent, family = "codex", "exec"
                message = {**item, "role": "assistant", "content": item.get("text")}
        elif isinstance(row.get("message"), dict):
            message = row["message"]
            family = "claude" if kind in {"user", "assistant"} else "message"
        else:
            message = row
            family = "generic"

        role = str(message.get("role") or row.get("role") or (kind if kind in {"user", "assistant"} else "")).lower()
        role = {"human": "user", "ai": "assistant"}.get(role, role)
        if role not in {"user", "assistant"}:
            return
        text = _text(message.get("content") or message.get("text"))
        context_event = bool(row.get("isMeta") or row.get("isCompactSummary"))
        native_claude = family == "claude" and self.agent == "claude"
        claude_progress = False
        if native_claude:
            self._subagent |= bool(row.get("isSidechain") and row.get("agentId"))
            if role == "assistant":
                # Claude's saved completion is explicit even on records whose
                # content contains only tool blocks or an empty text chunk.
                stop = message.get("stop_reason")
                if stop in ("end_turn", "stop_sequence"):
                    self.activity = "completed"
                elif stop in ("tool_use", "pause_turn"):
                    self.activity = "working"
                    claude_progress = True
        if not text.strip():
            if native_claude and role == "assistant" and message.get("stop_reason") in ("end_turn", "stop_sequence"):
                self._turn_trace.finish("completed", len(self.events), timestamp)
            return
        if role == "user":
            phase = "chat"
        elif claude_progress or message.get("phase") in ("commentary", "preparation"):
            phase = "preparation"
        else:
            phase = "result"
        agent = str(row.get("agent") or self.agent)
        event = Event(agent, phase, text, timestamp, role)
        identifier = str(row.get("uuid") or message.get("id") or "")
        if identifier and (family, identifier) in self._ids:
            return
        if identifier:
            self._ids.add((family, identifier))
        if agent == "codex" and family in {"response", "event", "completed", "exec"}:
            key = (role, text.strip())
            count_key = (family, *key)
            occurrence = self._counts[count_key]
            self._counts[count_key] += 1
            slots = self._slots[key]
            if occurrence < len(slots):
                old = self.events[slots[occurrence]]
                if family == "completed":
                    old.phase = phase
                return
            slots.append(len(self.events))
        if context_event:
            self._context_events.add(len(self.events))
        elif native_claude and role == "user" and user_request_text(text):
            self.activity = "working"
            self._turn_start = len(self.events)
            self._turn_trace.start(str(row.get("uuid") or f"turn-{self._turn_start}"), self._turn_start, timestamp)
        self.events.append(event)
        if native_claude and role == "assistant" and message.get("stop_reason") in ("end_turn", "stop_sequence"):
            self._turn_trace.finish("completed", len(self.events), timestamp)

    def conversation(self, modified: float) -> Conversation:
        events = []
        for event in self.events:
            events.append(Event(event.agent, event.phase, event.text, event.timestamp, event.role, self.session_id, str(self.path)))
        title = next((request.replace("\n", " ") for i, e in enumerate(events) if e.role == "user" and i not in self._context_events and (request := user_request_text(e.text))), "")
        title = title or next((e.text.strip().replace("\n", " ") for i, e in enumerate(events)
                               if e.role != "user" and e.phase != "command" and i not in self._context_events), self.path.stem)
        agents = {e.agent for e in events if e.agent != "session"}
        agent = self.agent
        if agent == "session" and agents:
            agent = next(iter(agents)) if len(agents) == 1 else "multi-agent"
        return Conversation(self.path, agent, title[:100], events, self.session_id, self.project_hint, modified, self.branch, self.activity,
                            turn_start=self._turn_start, native_thread_id=self._native_thread_id, subagent=self._subagent,
                            native_goal=self._native_goal, context_events=frozenset(self._context_events),
                            turns=tuple(turn.snapshot() for turn in self._turn_trace.turns))


class TranscriptFile:
    """An append cursor, with recovery after truncation or file replacement."""
    def __init__(self, path: Path):
        self.path = path
        self.decoder = TranscriptDecoder(path)
        self.offset = 0
        self.signature: tuple[int, int, int, int] | None = None
        self.prefix = b""
        self.history_skipped = False
        self.published: Conversation | None = None

    def update(self) -> bool:
        stat = self.path.stat()
        signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        if signature == self.signature:
            return False
        with self.path.open("rb") as handle:
            prefix = handle.read(min(self.offset, 256))
            replaced = self.signature and (signature[:2] != self.signature[:2] or stat.st_size < self.offset or (self.prefix and prefix != self.prefix))
            # Same-sized edits are snapshot replacements rather than appends.
            if replaced or (self.signature and stat.st_size <= self.offset):
                self.decoder = TranscriptDecoder(self.path)
                self.offset = 0
            if self.path.suffix.lower() in {".jsonl", ".ndjson"}:
                handle.seek(self.offset)
                while True:
                    start = handle.tell()
                    line = handle.readline()
                    if not line:
                        break
                    if not line.endswith(b"\n"):
                        # Only complete lines are consumed. This also handles
                        # a UTF-8 character split between separate writes.
                        handle.seek(start)
                        break
                    self.offset = handle.tell()
                    try:
                        self.decoder.feed(json.loads(line.decode("utf-8-sig")))
                    except (ValueError, UnicodeDecodeError):
                        continue  # malformed *complete* lines do not block later messages
            else:
                handle.seek(0)
                raw = handle.read().decode("utf-8-sig", errors="replace")
                decoder = TranscriptDecoder(self.path)
                if self.path.suffix.lower() == ".md":
                    decoder.feed({"role": "user", "content": raw})
                else:
                    try:
                        rows = json.loads(raw)
                    except ValueError:
                        return False  # wait until the writer finishes the snapshot
                    if isinstance(rows, dict):
                        decoder.feed(rows)  # keep project metadata on export wrappers
                        rows = rows.get("messages") or rows.get("events") or [rows]
                    if isinstance(rows, list):
                        for row in rows:
                            decoder.feed(row)
                self.decoder = decoder
                self.offset = stat.st_size
            handle.seek(0)
            self.prefix = handle.read(min(self.offset, 256))
        self.signature = signature
        return True


def _candidate_files(root: Path, max_files: int | None = None) -> Iterable[Path]:
    if root.is_file():
        yield root
        return
    count = 0
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for name in sorted(names):
            path = Path(folder) / name
            suffix = path.suffix.lower()
            if suffix not in TRANSCRIPT_SUFFIXES:
                continue
            if suffix == ".md" and not any(word in path.stem.lower() for word in ("chat", "conversation", "session", "transcript")):
                continue
            if max_files is not None and count >= max_files:
                return
            count += 1
            yield path


def default_sources(codex_home: str | Path | None = None, claude_home: str | Path | None = None) -> list[Path]:
    home = Path.home()
    codex = Path(codex_home or os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    claude = Path(claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser()
    # Include nonexistent roots too: a new CLI installation/session may create them later.
    return [codex / "sessions", codex / "archived_sessions", claude / "projects"]


class ConversationMonitor:
    """Project-scoped, read-only monitor for old and still-running sessions."""
    def __init__(self, project_root: str | Path, conversation_roots: Iterable[str | Path] = (), explicit_files: Iterable[str | Path] = (), *, include_defaults: bool = True, include_project: bool = True, codex_home: str | Path | None = None, claude_home: str | Path | None = None, max_files: int | None = None, excluded_files: Iterable[str | Path] = ()):
        self.project = Path(project_root).expanduser().resolve()
        self.roots = [(self.project, True)] if include_project else []
        self.roots.extend((Path(root).expanduser().resolve(), True) for root in conversation_roots)
        if include_defaults:
            self.roots.extend((root.resolve(), False) for root in default_sources(codex_home, claude_home))
        self.explicit = {Path(path).expanduser().resolve() for path in explicit_files}
        self.excluded = {Path(path).expanduser().resolve() for path in excluded_files}
        self.max_files = max_files
        self._files: dict[Path, TranscriptFile] = {}
        self._conversations: list[Conversation] = []
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.version = 0
        self.last_error = ""
        self._force = threading.Event()

    def poll(self) -> bool:
        with self._poll_lock:
            return self._poll()

    def _poll(self) -> bool:
        self.last_error = ""
        candidates: dict[Path, bool] = {path: True for path in self.explicit}
        for root, trusted in self.roots:
            for path in _candidate_files(root, self.max_files):
                # Roots were canonicalized once. Re-resolving every file on
                # each 0.5s poll is expensive on Windows (directory junctions).
                resolved = path.absolute()
                candidates[resolved] = candidates.get(resolved, False) or trusted
        changed = False
        found: list[Conversation] = []
        for path, trusted in candidates.items():
            if path in self.excluded:
                continue
            cursor = self._files.get(path)
            if cursor is None:
                cursor = self._files[path] = TranscriptFile(path)
            try:
                # Read native metadata before reading large unrelated rollouts.
                if cursor.signature is None and not trusted:
                    with path.open("rb") as handle:
                        for _ in range(32):
                            line = handle.readline()
                            if not line:
                                break
                            try:
                                cursor.decoder.feed(json.loads(line.decode("utf-8-sig")))
                            except (ValueError, UnicodeDecodeError):
                                continue
                            if cursor.decoder.project_paths:
                                break
                    paths = cursor.decoder.project_paths
                    if not any(_within(hint, self.project) for hint in paths):
                        # Cache unrelated file stats; revisit if metadata is replaced.
                        stat = path.stat()
                        cursor.signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
                        cursor.offset = stat.st_size
                        cursor.history_skipped = True
                        with path.open("rb") as handle:
                            cursor.prefix = handle.read(min(cursor.offset, 256))
                        continue
                    # The metadata probe is not part of the append cursor.
                    cursor.decoder = TranscriptDecoder(path)
                updated = cursor.update()
                paths = cursor.decoder.project_paths
                relevant = path in self.explicit or (any(_within(hint, self.project) for hint in paths) if paths else trusted)
                if relevant and cursor.history_skipped:
                    cursor = self._files[path] = TranscriptFile(path)
                    updated = cursor.update()
                if relevant and (cursor.decoder.events or cursor.decoder.activity != "unknown" or cursor.decoder._native_goal):
                    if updated or cursor.published is None:
                        changed = True
                        cursor.published = cursor.decoder.conversation(path.stat().st_mtime)
                    found.append(cursor.published)
            except (OSError, ValueError) as exc:
                self.last_error = f"{path}: {exc}"
        for path in set(self._files) - candidates.keys():
            del self._files[path]
        found.sort(key=lambda c: (c.modified, str(c.path)), reverse=True)
        with self._lock:
            if [c.path for c in found] != [c.path for c in self._conversations]:
                changed = True
            if changed:
                self._conversations = found
                self.version += 1
        return changed

    def snapshot(self) -> list[Conversation]:
        with self._lock:
            return list(self._conversations)

    def request_refresh(self) -> None:
        self._force.set()

    def start(self, callback: Callable[[list[Conversation]], None] | None = None, interval: float = 0.5) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def follow() -> None:
            while not self._stop.is_set():
                try:
                    if self.poll() and callback:
                        callback(self.snapshot())
                except Exception as exc:
                    self.last_error = str(exc)
                self._force.wait(interval)
                self._force.clear()

        self._thread = threading.Thread(target=follow, name="existing-session-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._force.set()
        if self._thread:
            self._thread.join(timeout=3)


def discover_conversations(project_root: str | Path, conversation_roots: Iterable[str | Path] = (), explicit_files: Iterable[str | Path] = (), max_files: int | None = None, **kwargs: Any) -> list[Conversation]:
    monitor = ConversationMonitor(project_root, conversation_roots, explicit_files, max_files=max_files, **kwargs)
    monitor.poll()
    return monitor.snapshot()
