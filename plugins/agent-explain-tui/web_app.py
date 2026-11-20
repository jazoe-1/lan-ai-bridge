"""Local, live browser reader. Project files and main agent sessions stay read-only."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from socketserver import TCPServer

from ai_chat import AssistantRunner
from audit_ai import SemanticAudit
from codex_follow import _remove_owned_state, project_state_path
from codex_launcher import launch_codex
from conversation_index import ConversationMonitor
from explain import explain_text
from project_audit import ProjectAuditMonitor, grounded_context
from tui import Chat, build_parser, parse_reader_options
from web_goals import WorkObjectives, pick_current_conversation
from web_insights import ProjectInsights
from web_business_flows import BusinessFlows
from web_duplicate_review import DuplicateReview
from web_session_search import SessionPins, SessionSearch, conversation_key
from web_turns import TurnWork


WEB_DIR = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
for name in ("turn-work", "session-search", "duplicate-review", "business-flows"):
    ASSETS[f"/{name}.js"] = (f"{name}.js", "text/javascript; charset=utf-8")
    ASSETS[f"/{name}.css"] = (f"{name}.css", "text/css; charset=utf-8")


class ProjectLease:
    """OS-owned project lock; an incomplete JSON marker is never a lock."""
    def __init__(self, path):
        self.path, self.handle = path, None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                if self.path.stat().st_size == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def close(self):
        if self.handle:
            self.handle.close()
            self.handle = None


def file_row(file, duplicate_count=0):
    return {key: getattr(file, key) for key in ("path", "kind", "status", "purpose", "reason", "size", "lines", "engine")} | {"duplicates": duplicate_count, "entry": bool(file.entries)}


class Reader:
    def __init__(self, root, *, conversation_options=None, source_options=None, assistant="local", assistant_cmd=None, executable=None, timeout=120, storage=None, chat_file=None):
        self.root = Path(root).resolve()
        digest = hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()[:20]
        self.storage = Path(storage) if storage else Path.home() / ".agent-explain" / digest
        self.chat = Chat(Path(chat_file) if chat_file else self.storage / "chat.jsonl", assistant_cmd, assistant, executable, timeout)
        self.timeout, self.executable = timeout, executable
        self.conversations = ConversationMonitor(self.root, excluded_files=[self.chat.path, self.root / ".agent-explain-chat.jsonl"], **(conversation_options or {}))
        self.objectives = WorkObjectives(**(conversation_options or {}))
        self.work = TurnWork(self.root)
        self.session_search = SessionSearch()
        self.duplicate_review = DuplicateReview(self.storage, self.root)
        self.session_pins = SessionPins(self.duplicate_review.path.parent / f"session-pins-{digest}.json")
        options = dict(source_options or {})
        exclusions = options.pop("excluded_paths", [])
        self.source = ProjectAuditMonitor(self.root, excluded_paths=[self.storage, self.chat.path, self.root / ".agent-explain-chat.jsonl", *exclusions], **options)
        self._index_lock, self._chat_lock, self._semantic_lock = threading.Lock(), threading.Lock(), threading.Lock()
        self._closed = threading.Event()
        self._index_version = -1
        self._index = None
        self.chat_busy = False
        self.chat_job = None
        self.chat_items = [{"question": q, "answer": a, "status": "已保存的独立追问", "id": str(i)} for i, (q, a) in enumerate(self.chat.history)]
        ledger = self.storage / "ai-ledger.json"
        self.semantic = self.new_semantic_audit(ledger) if ledger.is_file() else None
        self._semantic_key, self._semantic_data = None, None
        self.launch_note = ""
        self.started = time.time()

    def new_semantic_audit(self, ledger):
        runner = AssistantRunner(self.chat.runner.backend, self.chat.assistant_cmd, self.executable, self.timeout)
        return SemanticAudit(runner, ledger)

    def start(self, interval=.5, follow=True):
        if follow:
            self.conversations.start(interval=interval)
        else:
            threading.Thread(target=self.conversations.poll, daemon=True).start()
        self.source.start()

    def close(self):
        self._closed.set()
        self.chat.close()
        with self._semantic_lock:
            if self.semantic:
                self.semantic.close()
        self.conversations.stop()
        self.source.stop()

    def semantic_data(self, audit):
        if not audit.complete:
            return None
        with self._semantic_lock:
            if not self.semantic:
                return None
            version = self.semantic.version
            if self._semantic_key is None or self._semantic_key[0] is not audit or self._semantic_key[1] != version:
                self._semantic_data = self.semantic.snapshot(audit)
                self._semantic_data["reviews_by_path"] = {r["path"]: r for r in self._semantic_data["file_reviews"]}
                overlaps_by_path = defaultdict(list)
                for group in self._semantic_data["feature_overlaps"]:
                    if group["relationship"] == "duplicate_candidate":
                        for path in {m["path"] for m in group["members"]}:
                            overlaps_by_path[path].append(group)
                self._semantic_data["overlaps_by_path"] = overlaps_by_path
                self._semantic_key = audit, version
            return self._semantic_data

    def state(self, session=""):
        audit = self.source.snapshot()
        conversations = self.conversations.snapshot()
        latest = pick_current_conversation(conversations)
        self.work.observe(latest, audit)
        selected = next((c for c in conversations if session and conversation_key(c.path) == session), None)
        readable = [e for e in (latest.events if latest else []) if e.role == "assistant" and e.phase != "command"]
        current = (latest.events[latest.turn_start:] if latest.turn_start is not None else latest.events) if latest else []
        last = readable[-1] if readable else None
        preparation = next((e for e in reversed(current) if e.role == "assistant" and e.phase == "preparation"), None)
        result = next((e for e in reversed(current) if e.role == "assistant" and e.phase == "result"), None)
        previous_result = next((e for e in reversed(readable) if e.phase == "result"), None) if result is None else None
        semantic = self.semantic_data(audit)
        return {"project": str(self.root), "name": self.root.name, "source_version": self.source.version, "conversation_version": self.conversations.version,
                "coverage": audit.coverage(), "scan_status": self.source.status, "sessions": len(conversations), "messages": sum(c.message_count for c in conversations),
                "duplicates": len(audit.duplicates) + sum(g["relationship"] == "duplicate_candidate" for g in (semantic or {}).get("feature_overlaps", [])), "imports": len(audit.dependencies), "calls": len(audit.call_edges), "watch_error": self.conversations.last_error,
                "latest": {"conversation": conversation_key(latest.path), "title": latest.title, "agent": latest.agent, "saved_turn": latest.activity, "objective": self.objectives.describe(latest),
                           "preparation": preparation.text[:4000] if preparation else "", "result": result.text[:4000] if result else "",
                           "previous_result": previous_result.text[:4000] if previous_result else "", "text": last.text[:4000] if last else ""} if latest else None,
                "knowledge": explain_text(last.text, detail="brief") if last else "", "assistant": self.chat.backend_name, "chat_status": self.chat.status,
                "chat_busy": self.chat_busy, "chat_count": len(self.chat_items), "launch_note": self.launch_note,
                "selected_objective": self.objectives.describe(selected) if selected is not None else None,
                "semantic_version": self.semantic.version if self.semantic else None,
                "semantic": {k: semantic[k] for k in ("validated", "total", "status", "reviewed_files", "review_total", "comparison_status")} if semantic else None}

    def conversation_list(self, query="", offset=0, limit=40, include_pinned=False):
        rows = self.conversations.snapshot()
        pins = set(self.session_pins.snapshot()) if include_pinned else set()
        pinned = [c for c in rows if conversation_key(c.path) in pins]
        if pins:
            rows = [c for c in rows if conversation_key(c.path) not in pins]
        if query:
            rows = [c for c in rows if query.casefold() in (c.title + " " + c.agent + " " + c.session_id).casefold()]
        return {"total": len(rows), "items": [{"id": conversation_key(c.path), "agent": c.agent, "title": c.title, "messages": c.message_count, "saved_turn": c.activity,
                                              "modified": c.modified, "branch": c.branch, "session_id": c.session_id, "source": str(c.path)} for c in [*pinned, *rows[offset:offset+limit]]]}

    def conversation(self, key):
        rows = self.conversations.snapshot()
        return next((c for c in rows if conversation_key(c.path) == key), None) if key else pick_current_conversation(rows)

    def turn_work(self, key="", turn_id=""):
        conversation = self.conversation(key)
        index = self.index()
        self.work.observe(self.conversation(""), index["audit"])
        return {"session": conversation_key(conversation.path) if conversation else None, **self.work.view(conversation, index, turn_id)}

    def review_queue(self, **options):
        index = self.review_index()
        conversation = self.conversation("")
        self.work.observe(conversation, index["audit"])
        evidence = self.work.view(conversation, index)
        recent = [row["path"] for row in evidence.get("changes", [])]
        return self.duplicate_review.queue(index, self.semantic_data(index["audit"]), recent_paths=recent, recent_label="最近主会话的工具记录及同期观察", **options)

    def review_index(self):
        index = self.index()
        return {**index, "duplicate_candidate_ids": self.work.group_ids(index["audit"]),
                "documented_entries": index["insights"].documented_entries}

    def messages(self, key, before=None, limit=30):
        conversation = self.conversation(key) if key else None
        if conversation is None:
            raise KeyError("没有找到这份会话记录")
        events = [e for e in conversation.events if e.phase != "command"]
        end = min(len(events), before) if before is not None else len(events)
        begin = max(0, end-limit)
        return {"id": key, "title": conversation.title, "total": len(events), "before": begin, "has_older": begin > 0,
                "objective": self.objectives.describe(conversation),
                "items": [{"id": i, "role": e.role or "assistant", "phase": e.phase, "text": e.text, "timestamp": e.timestamp, "agent": e.agent} for i, e in enumerate(events[begin:end], begin)]}

    def index(self):
        version = self.source.version
        with self._index_lock:
            if self._index_version == version and self._index is not None:
                return self._index
            audit = self.source.snapshot()
            paths = {file.path: file for file in audit.files}
            outgoing, incoming, calls, duplicates = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
            folders = defaultdict(lambda: {"files": 0, "source": 0, "entries": 0})
            children = defaultdict(list)
            for file in audit.files:
                if file.kind == "directory":
                    folders[file.path.rstrip("/")]
                    children[str(PurePosixPath(file.path.rstrip("/")).parent)].append(file)
                    continue
                children[str(PurePosixPath(file.path).parent)].append(file)
                parent = PurePosixPath(file.path).parent
                while True:
                    folders[str(parent)]["files"] += 1
                    folders[str(parent)]["source"] += file.kind == "source"
                    folders[str(parent)]["entries"] += bool(file.entries)
                    if str(parent) == ".":
                        break
                    parent = parent.parent
            for edge in audit.dependencies:
                outgoing[edge["from"]].append(edge)
                incoming[edge["to"]].append(edge)
            for edge in audit.call_edges:
                calls[edge["from"]].append(edge)
            for i, group in enumerate(audit.duplicates):
                for path in {m["path"] for m in group["members"]}:
                    duplicates[path].append(i)
            insights = ProjectInsights(audit, paths, children, outgoing, incoming)
            self._index = {"audit": audit, "paths": paths, "outgoing": outgoing, "incoming": incoming, "calls": calls, "duplicates": duplicates, "folders": folders, "children": children, "insights": insights, "business_flows": BusinessFlows(insights)}
            self._index_version = version
            return self._index

    def files(self, query="", directory="", scope="source", offset=0, limit=60):
        index = self.index()
        prefix = directory.rstrip("/") + "/" if directory and directory != "." else ""
        rows = [f for f in index["audit"].files if f.kind != "directory" and (scope != "source" or f.kind == "source") and f.path.startswith(prefix) and query.casefold() in f.path.casefold()]
        rows.sort(key=lambda f: f.path.casefold())
        folders = []
        for path, counts in index["folders"].items():
            if path != "." and str(PurePosixPath(path).parent) == (directory or "."):
                record = index["paths"].get(path+"/")
                if scope == "source" and not counts["source"] and not (record and record.status == "excluded"):
                    continue
                folders.append({"path": path, "kind": "directory", "name": PurePosixPath(path).name, **counts,
                                "status": record.status if record else "directory", "responsibility": index["insights"].folder(path)})
        folders.sort(key=lambda f: f["name"].casefold())
        semantic = self.semantic_data(index["audit"]) or {}
        reviews = semantic.get("reviews_by_path", {})
        overlaps = semantic.get("overlaps_by_path", {})
        items = [{**file_row(f, len(index["duplicates"].get(f.path, [])) + len(overlaps.get(f.path, []))),
                  "responsibility": index["insights"].file(f.path, reviews.get(f.path))} for f in rows[offset:offset+limit]]
        return {"items": items, "total": len(rows), "folders": folders, "offset": offset,
                "complete": index["audit"].complete, "directory": directory, "responsibility": index["insights"].folder(directory)}

    def file(self, path, start=1, limit=120, symbol_offset=0):
        index = self.index()
        file = index["paths"].get(path)
        if file is None:
            raise KeyError("该路径尚未出现在项目台账中")
        symbols = file.symbols[symbol_offset:symbol_offset+100]
        semantic = self.semantic_data(index["audit"]) or {}
        review = semantic.get("reviews_by_path", {}).get(path)
        duplicates = [index["audit"].duplicates[i] for i in index["duplicates"].get(path, [])]
        duplicates.extend(semantic.get("overlaps_by_path", {}).get(path, []))
        text = file.text.splitlines() if file.status == "read" else []
        start = max(1, min(start, max(1, len(text))))
        return {**file_row(file), "digest": file.digest, "symbols": [{k: getattr(s, k) for k in ("name", "kind", "line", "end", "purpose")} for s in symbols],
                "symbol_total": len(file.symbols), "symbol_offset": symbol_offset, "entries": file.entries,
                "outgoing": index["outgoing"][path][:60], "incoming": index["incoming"][path][:60], "outgoing_total": len(index["outgoing"][path]), "incoming_total": len(index["incoming"][path]),
                "calls": index["calls"][path][:60], "call_total": len(index["calls"][path]), "boundaries": file.boundaries[:60],
                "duplicates": duplicates[:8], "duplicate_total": len(duplicates),
                "source": [{"line": i+1, "text": line} for i, line in enumerate(text[start-1:start-1+limit], start-1)], "source_total": len(text), "source_start": start,
                "review": review, "responsibility": index["insights"].file(path, review), "complete": index["audit"].complete}

    def architecture(self, directory="", offset=0, limit=12, focus=""):
        index = self.index()
        graph = index["insights"].architecture(directory, offset, limit, focus)
        reviews = (self.semantic_data(index["audit"]) or {}).get("reviews_by_path", {})
        for node in [*graph["nodes"], *graph["related_nodes"], *graph["entries"]]:
            if node["path"] in reviews:
                node["responsibility"] = index["insights"].file(node["path"], reviews[node["path"]])
        return graph

    def duplicate_groups(self, query="", offset=0, limit=30, scope="all"):
        audit = self.source.snapshot()
        semantic = self.semantic_data(audit) or {}
        overlaps = semantic.get("feature_overlaps", [])
        scopes = {"all": [*audit.duplicates, *overlaps], "static": audit.duplicates, "ai": overlaps, "unreferenced": audit.unreferenced}
        groups = scopes.get(scope)
        if groups is None:
            groups = [group for group in audit.duplicates if group["kind"] == scope]
        needle = query.casefold()
        groups = [g for g in groups if not needle or any(needle in (m["path"] + " " + m.get("symbol", "")).casefold() for m in g.get("members", [g]))]
        return {"total": len(groups), "items": groups[offset:offset+limit], "complete": audit.complete, "offset": offset,
                "static_total": len(audit.duplicates), "ai_total": len(overlaps), "coverage": audit.duplicate_coverage(),
                "compared_pairs": semantic.get("compared_pairs", 0), "script_pairs": semantic.get("script_pairs")}

    def tree(self, directory="", mode="structure", scope="source", offset=0, limit=8, query=""):
        index = self.index()
        records = index["children"].get(directory or ".", [])
        if query:
            records = [f for f in index["audit"].files if f.kind != "directory" and (scope == "all" or f.kind == "source") and query.casefold() in f.path.casefold()]
        elif mode == "structure":
            folders = [f for f in records if f.kind == "directory" and (scope == "all" or f.status != "excluded")]
            records = folders or [f for f in records if f.kind == "source"]
        else:
            records = [f for f in records if scope == "all" or (f.kind == "directory" and index["folders"][f.path.rstrip("/")]["source"] > 0) or f.kind == "source"]
        def order(record):
            source_count = index["folders"].get(record.path.rstrip("/"), {}).get("source", 0)
            return (record.kind != "directory", -source_count if mode == "structure" and not query else 0, record.path.casefold())
        records = sorted(records, key=order)
        nodes = []
        semantic = self.semantic_data(index["audit"]) or {}
        reviews = semantic.get("reviews_by_path", {})
        overlaps = semantic.get("overlaps_by_path", {})
        for record in records[offset:offset+limit]:
            path = record.path.rstrip("/")
            is_folder = record.kind == "directory"
            counts = index["folders"].get(path, {})
            responsibility = index["insights"].folder(path) if is_folder else index["insights"].file(record.path, reviews.get(record.path))
            nodes.append({"path": path, "name": PurePosixPath(path).name, "kind": "folder" if is_folder else "file", "status": record.status,
                          "purpose": responsibility["summary"], "responsibility": responsibility,
                          "source": counts.get("source", 1 if record.kind == "source" else 0), "entries": counts.get("entries", int(bool(record.entries))),
                          "files": counts.get("files", 1), "duplicates": len(index["duplicates"].get(record.path, [])) + len(overlaps.get(record.path, [])),
                          "expandable": is_folder and record.status != "excluded"})
        return {"directory": directory, "nodes": nodes, "total": len(records), "offset": offset, "has_more": offset+limit < len(records),
                "complete": index["audit"].complete, "responsibility": index["insights"].folder(directory)}

    def ask(self, question, file=None, conversation=None, message_id=None):
        if self._closed.is_set():
            raise RuntimeError("阅读器已停止")
        if not isinstance(question, str) or not question.strip() or len(question) > 4000:
            raise ValueError("请输入 1–4000 字的问题")
        with self._chat_lock:
            if self.chat_busy:
                raise RuntimeError("独立助手正在回答，请稍后继续追问")
            self.chat_busy = True
            key = secrets.token_hex(8)
            self.chat_job = key
        def respond():
            try:
                audit = self.source.snapshot()
                context = grounded_context(audit, question, file, budget=16000, semantic=self.semantic_data(audit))
                conversations = self.conversations.snapshot()
                selected = next((c for c in conversations if conversation_key(c.path) == conversation), conversations[0] if conversations else None)
                if selected:
                    readable = [e for e in selected.events if e.phase != "command"]
                    focus = readable[max(0, message_id-8):message_id+1] if isinstance(message_id, int) and 0 <= message_id < len(readable) else readable[-12:]
                    context += "\n选中位置附近的可读消息（辅助证据）：\n" + "\n".join(f"{e.role}: {e.text}" for e in focus)[-10000:]
                answer = self.chat.ask(question.strip(), context)
                item = {"id": key, "question": question.strip(), "answer": answer, "status": self.chat.status, "file": file, "timestamp": time.time()}
            except Exception as exc:
                item = {"id": key, "question": question.strip(), "answer": str(exc), "status": "追问未完成", "timestamp": time.time()}
            with self._chat_lock:
                self.chat_items.append(item)
                self.chat_busy = False
        threading.Thread(target=respond, name="web-independent-chat", daemon=True).start()
        return {"job": key}

    def set_assistant(self, backend):
        if backend not in {"local", "codex", "claude"}:
            raise ValueError("未知解释后端")
        with self._chat_lock:
            if self.chat_busy:
                raise RuntimeError("等待当前追问完成后再切换")
            with self._semantic_lock:
                if self.semantic:
                    self.semantic.close()
                self.chat.close()
                self.chat = Chat(self.chat.path, None, backend, self.executable, self.timeout)
                ledger = self.storage / "ai-ledger.json"
                self.semantic = self.new_semantic_audit(ledger) if ledger.is_file() else None
                self._semantic_key, self._semantic_data = None, None
        return {"assistant": self.chat.backend_name}

    def start_analysis(self):
        if self.chat.backend_name == "local":
            raise ValueError("请先选择 Codex 或 Claude，逐段探索会使用模型额度")
        audit = self.source.snapshot()
        if not audit.complete:
            raise ValueError("首轮文件扫描尚未完成，请稍后开始 AI 探索")
        with self._semantic_lock:
            if self._closed.is_set():
                raise RuntimeError("阅读器已停止")
            if not self.semantic:
                self.semantic = self.new_semantic_audit(self.storage / "ai-ledger.json")
            return {"started": self.semantic.start(audit)}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer normally resolves the host's FQDN here. This service only
        # accepts the loopback literal; reverse DNS adds no information and can
        # block startup on machines with slow or unavailable DNS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def __init__(self, reader, port=0, token=None):
        self.reader, self.token = reader, token or secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = "http://127.0.0.1:" + str(self.server_port)
        self.url = self.origin + "/#token=" + self.token


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, data, content_type="application/json; charset=utf-8"):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def authorized(self):
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            self.send(403, {"error": "只接受本机访问"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {self.server.origin, f"http://localhost:{self.server.server_port}"}:
            self.send(403, {"error": "不接受跨站请求"})
            return False
        if not hmac.compare_digest(self.headers.get("X-Agent-Token", ""), self.server.token):
            self.send(401, {"error": "请通过启动时显示的完整本地地址打开阅读器"})
            return False
        return True

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path in ASSETS:
            if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
                return self.send(403, {"error": "只接受本机访问"})
            filename, kind = ASSETS[url.path]
            return self.send(200, (WEB_DIR / filename).read_bytes(), kind)
        if not self.authorized():
            return
        query = urllib.parse.parse_qs(url.query)
        def value(key, default=""):
            return query.get(key, [default])[0]
        def number(key, default, minimum=0, maximum=10000000):
            return min(maximum, max(minimum, int(value(key, str(default)))))
        reader = self.server.reader
        try:
            if url.path == "/api/state":
                data = reader.state(value("session"))
            elif url.path == "/api/conversations":
                data = reader.conversation_list(value("q"), number("offset", 0), number("limit", 40, maximum=100), value("pinned") == "1")
            elif url.path == "/api/session-search":
                data = reader.session_search.search(reader.conversations.snapshot(), value("q"), number("offset", 0), number("limit", 20, 1, 50))
            elif url.path == "/api/session-pins":
                data = {"items": reader.session_pins.snapshot()}
            elif url.path == "/api/messages":
                data = reader.messages(value("id"), number("before", 0) if "before" in query else None, number("limit", 30, 1, 100))
            elif url.path == "/api/turn-work":
                data = reader.turn_work(value("session"), value("turn"))
            elif url.path == "/api/turn-diff":
                data = reader.work.diff(reader.conversation(value("session")), reader.index(), value("turn"), value("path"), value("basis"))
            elif url.path == "/api/files":
                data = reader.files(value("q"), value("directory"), value("scope", "source"), number("offset", 0), number("limit", 60, maximum=100))
            elif url.path == "/api/file":
                data = reader.file(value("path"), number("start", 1, 1), number("limit", 120, 1, 250), number("symbol_offset", 0))
            elif url.path == "/api/architecture":
                data = reader.architecture(value("directory"), number("offset", 0), number("limit", 12, 1, 30), value("focus"))
            elif url.path == "/api/business-flows":
                data = reader.index()["business_flows"].view(value("directory"), value("flow"))
            elif url.path == "/api/tree":
                data = reader.tree(value("directory"), value("mode", "structure"), value("scope", "source"), number("offset", 0), number("limit", 8, 1, 30), value("q"))
            elif url.path == "/api/duplicates":
                data = reader.duplicate_groups(value("q"), number("offset", 0), number("limit", 30, 1, 60), value("scope", "all"))
            elif url.path == "/api/duplicate-review":
                data = reader.review_queue(query=value("q"), scope=value("scope", "all"), status=value("status", "pending"),
                                           offset=number("offset", 0), limit=number("limit", 20, 1, 60), recent_only=value("recent_only") == "1")
            elif url.path == "/api/duplicate-review/compare":
                index = reader.review_index()
                data = reader.duplicate_review.compare(index, reader.semantic_data(index["audit"]), value("id"), left_slot=number("left", 0), right_slot=number("right", 1))
            elif url.path == "/api/chat":
                with reader._chat_lock:
                    data = {"items": list(reader.chat_items), "busy": reader.chat_busy, "status": reader.chat.status}
            else:
                return self.send(404, {"error": "不存在此页面"})
            self.send(200, data)
        except KeyError as exc:
            self.send(404, {"error": str(exc)})
        except ValueError as exc:
            self.send(400, {"error": str(exc)})

    def do_POST(self):
        if not self.authorized():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384 or not self.headers.get("Content-Type", "").startswith("application/json"):
                raise ValueError("请发送有效 JSON 请求（最多 16 KB）")
            row = json.loads(self.rfile.read(size))
            if not isinstance(row, dict):
                raise ValueError("请求格式应为 JSON 对象")
            if self.path == "/api/chat":
                data = self.server.reader.ask(row.get("question"), row.get("file"), row.get("conversation"), row.get("message_id"))
            elif self.path == "/api/assistant":
                data = self.server.reader.set_assistant(row.get("assistant"))
            elif self.path == "/api/analysis":
                data = self.server.reader.start_analysis()
            elif self.path == "/api/session-pins":
                reader = self.server.reader
                session_id, pinned = row.get("session_id"), row.get("pinned")
                if not isinstance(session_id, str) or type(pinned) is not bool or (pinned and reader.conversation(session_id) is None):
                    raise ValueError("固定会话必须属于当前项目")
                data = {"items": reader.session_pins.set(session_id, pinned)}
            elif self.path == "/api/duplicate-review":
                reader = self.server.reader
                index = reader.review_index()
                data = reader.duplicate_review.decide(index, reader.semantic_data(index["audit"]), row.get("id"), row.get("decision"))
            elif self.path == "/api/stop":
                data = {"stopped": True}
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                return self.send(404, {"error": "不存在此操作"})
            self.send(200, data)
        except (ValueError, TypeError) as exc:
            self.send(400, {"error": str(exc)})
        except KeyError as exc:
            self.send(404, {"error": str(exc)})
        except RuntimeError as exc:
            self.send(409, {"error": str(exc)})


def existing_reader(marker, root):
    try:
        row = json.loads(marker.read_text(encoding="utf-8"))
        url = urllib.parse.urlsplit(row.get("url", ""))
        token = urllib.parse.parse_qs(url.fragment).get("token", [""])[0]
        if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or not token:
            return None
        request = urllib.request.Request(f"http://127.0.0.1:{url.port}/api/state", headers={"X-Agent-Token": token})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        with urllib.request.build_opener(NoRedirect).open(request, timeout=2) as response:
            state = json.load(response)
        return row["url"] if Path(state["project"]).resolve() == root else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--terminal" in argv or "--list-sessions" in argv:
        from tui import main as terminal_main
        return terminal_main([arg for arg in argv if arg != "--terminal"])
    parser = build_parser()
    parser.set_defaults(assistant="codex")
    parser.description = "Agent Explain · 实时项目阅读器（本地网页）"
    parser.add_argument("--port", type=int, default=0, help="local browser server port; 0 selects a free port")
    parser.add_argument("--no-open", action="store_true", help="print the local URL without opening a browser")
    parser.add_argument("--storage", help="independent chat / AI cache directory; default: ~/.agent-explain/<project-id>")
    parser.add_argument("--terminal", action="store_true", help="use the original terminal reader instead of the browser")
    args, root, exclusions = parse_reader_options(parser, argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be 0–65535")
    if args.codex_cmd or args.claude_cmd:
        parser.error("piped CLI commands use --terminal; browser mode follows saved native sessions")
    storage = Path(args.storage or args.audit_output).expanduser().resolve() if args.storage or args.audit_output else None
    if storage == root:
        parser.error("the reader storage directory must be separate from the project root")
    marker = project_state_path(root).with_suffix(".web.json")
    view = {"live": "overview", "tree": "files", "redundancy": "duplicates"}.get(args.view, args.view)
    def with_view(url):
        parts = urllib.parse.urlsplit(url)
        fragment = urllib.parse.parse_qs(parts.fragment)
        fragment["view"] = [view]
        return urllib.parse.urlunsplit(parts._replace(fragment=urllib.parse.urlencode({k: v[0] for k, v in fragment.items()})))
    def reuse(url):
        url = with_view(url)
        if args.launch_codex:
            launch_codex(args.codex_executable, args.codex_arg, root, args.codex_launch_mode, args.codex_title)
        print(url, flush=True)
        print("复用已运行的阅读器；来源与扫描范围保持不变，解释后端可在网页设置中切换。", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        return 0
    url = existing_reader(marker, root)
    if url:
        return reuse(url)
    lease = ProjectLease(marker.with_suffix(".lock"))
    if not lease.acquire():
        deadline = time.monotonic()+30
        while time.monotonic() < deadline:
            time.sleep(.1)
            url = existing_reader(marker, root)
            if url:
                return reuse(url)
        parser.error("该项目的网页阅读器正在启动，请稍后重试")
    # This is only a local discovery marker, never an authentication credential
    # for a remote service. A dead marker can be replaced without killing PIDs.
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        reader = Reader(root, conversation_options={"conversation_roots": args.conversation_root, "explicit_files": [*args.conversation_file, *args.log],
                        "include_defaults": not args.no_auto_discover, "include_project": not args.no_project_transcripts, "codex_home": args.codex_home, "claude_home": args.claude_home},
                        source_options={"interval": args.file_poll_interval, "max_bytes": args.max_file_bytes, "excluded_paths": exclusions},
                        assistant=args.assistant, assistant_cmd=args.assistant_cmd, executable=args.assistant_executable, timeout=args.assistant_timeout, storage=storage, chat_file=args.chat_file)
        server = LocalServer(reader, args.port)
    except BaseException:
        lease.close()
        raise
    server.url = with_view(server.url)
    marker.write_text(json.dumps({"pid": os.getpid(), "project": str(root), "url": server.url}), encoding="utf-8")
    if os.name != "nt":
        marker.chmod(0o600)
    print("Agent Explain 本地网页阅读器：" + server.url, flush=True)
    print("仅本机可访问。终止阅读器不会停止 Codex；可在页面设置中停止服务。", flush=True)
    reader.start(args.poll_interval, args.follow)
    if args.launch_codex:
        try:
            result = launch_codex(args.codex_executable, args.codex_arg, root, args.codex_launch_mode, args.codex_title)
            reader.launch_note = result.note
        except (OSError, ValueError) as exc:
            reader.launch_note = "Codex 启动失败：" + str(exc)
    if args.audit_ai:
        def analyze_after_scan():
            while not reader.source._stop.wait(.5):
                if reader.source.snapshot().complete:
                    reader.start_analysis()
                    return
        threading.Thread(target=analyze_after_scan, daemon=True).start()
    if not args.no_open:
        webbrowser.open(server.url)
    try:
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        reader.close()
        _remove_owned_state(marker, os.getpid())
        lease.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
