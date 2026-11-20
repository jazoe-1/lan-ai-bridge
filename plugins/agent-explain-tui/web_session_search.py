"""Search the reader's project-scoped transcript snapshot and remember pins."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from collections import OrderedDict

from conversation_index import user_request_text


MAX_SESSION_PINS = 50
_SESSION_ID = re.compile(r"[a-f0-9]{24}\Z")
_CONTEXT_LENGTH = 90
_QUERY_LENGTH = 200
_CACHED_PAGES = 8


def conversation_key(path):
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:24]


def _match_context(text, start, end):
    """Translate Unicode case-folded offsets back to displayable text."""
    if not text.isascii():
        folded_offset = 0
        original_start = None
        for index, character in enumerate(text):
            folded_offset += len(character.casefold())
            if original_start is None and folded_offset > start:
                original_start = index
            if folded_offset >= end:
                start, end = original_start, index + 1
                break
    before = text[max(0, start - _CONTEXT_LENGTH):start]
    after = text[end:end + _CONTEXT_LENGTH]
    return {
        "before": ("…" if start > _CONTEXT_LENGTH else "") + before,
        "match": text[start:end],
        "after": after + ("…" if end + _CONTEXT_LENGTH < len(text) else ""),
    }


class SessionSearch:
    """Literal Unicode search with bounded page caching and stable message IDs."""

    def __init__(self):
        self._snapshot = []
        self._pages = OrderedDict()
        self._lock = threading.Lock()

    def search(self, conversations, query, offset=0, limit=20):
        query = query.strip()
        if len(query) > _QUERY_LENGTH:
            raise ValueError(f"搜索词最多 {_QUERY_LENGTH} 个字符")
        needle = query.casefold()
        offset = max(0, offset)
        limit = max(1, min(50, limit))
        if not needle:
            return {"total": 0, "items": [], "offset": offset, "limit": limit}
        with self._lock:
            if len(conversations) != len(self._snapshot) or any(
                previous is not current for previous, current in zip(self._snapshot, conversations)
            ):
                self._snapshot = list(conversations)
                self._pages.clear()
            key = (needle, offset, limit)
            if key not in self._pages:
                self._pages[key] = self._find(conversations, needle, offset, limit)
                if len(self._pages) > _CACHED_PAGES:
                    self._pages.popitem(last=False)
            self._pages.move_to_end(key)
            return self._pages[key]

    def _find(self, conversations, needle, offset, limit):
        items = []
        total = 0
        for conversation in conversations:
            # Number every visible message, including context hidden from
            # search, exactly as the transcript reader does.
            message_id = conversation.message_count
            key = conversation_key(conversation.path)
            for event_index in range(len(conversation.events) - 1, -1, -1):
                event = conversation.events[event_index]
                if event.phase == "command":
                    continue
                message_id -= 1
                if event_index in conversation.context_events:
                    continue
                text = user_request_text(event.text) if event.role == "user" else event.text
                match_start = text.casefold().find(needle)
                if match_start < 0:
                    continue
                if offset <= total < offset + limit:
                    items.append({
                        "session_id": key, "message_id": message_id, "title": conversation.title,
                        "agent": event.agent or conversation.agent, "role": event.role or "assistant",
                        "timestamp": event.timestamp, "source": str(conversation.path),
                        **_match_context(text, match_start, match_start + len(needle)),
                    })
                total += 1
        return {"total": total, "items": items, "offset": offset, "limit": limit}


class SessionPins:
    """Read and update pin IDs in the reader's persistent project storage."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            saved = []
        ids = (item for item in saved if isinstance(item, str) and _SESSION_ID.fullmatch(item)) if isinstance(saved, list) else ()
        self._items = list(dict.fromkeys(ids))[:MAX_SESSION_PINS]

    def snapshot(self):
        with self._lock:
            return list(self._items)

    def set(self, session_id, pinned):
        if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id) or not isinstance(pinned, bool):
            raise ValueError("会话置顶参数无效")
        with self._lock:
            if (session_id in self._items) == pinned:
                return list(self._items)
            items = [session_id, *self._items] if pinned else [item for item in self._items if item != session_id]
            if len(items) > MAX_SESSION_PINS:
                raise ValueError(f"最多置顶 {MAX_SESSION_PINS} 份会话")
            self._save(items)
            self._items = items
            return list(self._items)

    def _save(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as output:
                temp_path = output.name
                json.dump(items, output)
            os.replace(temp_path, self.path)
            temp_path = None
        finally:
            if temp_path is not None:
                os.unlink(temp_path)
