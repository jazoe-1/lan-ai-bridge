"""Read work objectives from the selected conversation and its native goal state."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from contextlib import closing

from conversation_index import Conversation, GOAL_STATUSES, default_sources, user_request_text


_CONTINUATION = re.compile(
    r"(?:请)?(?:继续(?:吧|做|执行|处理|推进|完成|优化)?|接着(?:做|来)?|好(?:的)?|可以)|"
    r"(?:please\s+)?(?:continue|keep going|go ahead|carry on|proceed)|(?:yes|ok(?:ay)?)",
    re.IGNORECASE,
)
_TEXT_LIMIT = 4000


def pick_current_conversation(conversations: Sequence[Conversation]) -> Conversation | None:
    """Choose the newest saved main dialogue, across Codex and Claude."""
    candidates = [conversation for conversation in conversations if not conversation.subagent]
    return max(candidates or conversations, key=lambda c: (c.modified, str(c.path)), default=None)


def _request_details(conversation: Conversation) -> tuple[dict | None, dict | None, str]:
    # Number exactly the messages rendered by /api/messages, including context
    # events that are deliberately ineligible as work requests.
    message_id = conversation.message_count
    selected, follow_up = None, None
    request_index = -1
    for index in range(len(conversation.events) - 1, -1, -1):
        event = conversation.events[index]
        if event.phase == "command":
            continue
        message_id -= 1
        if event.role != "user" or index in conversation.context_events:
            continue
        request = user_request_text(event.text)
        if not request:
            continue
        details = {"text": request[:_TEXT_LIMIT], "message_id": message_id, "timestamp": event.timestamp,
                   "carried_forward": False, "truncated": len(request) > _TEXT_LIMIT}
        if selected is None:
            selected, request_index = details, index
            if not _CONTINUATION.fullmatch(request.strip(" \t\r\n.!?。！？")):
                break
            follow_up = details
        elif not _CONTINUATION.fullmatch(request.strip(" \t\r\n.!?。！？")):
            selected, request_index = details, index
            break
    if selected is None or selected is follow_up:
        return None, follow_up, "none"
    carried = follow_up is not None or (conversation.turn_start is not None and request_index < conversation.turn_start)
    selected["carried_forward"] = carried
    if carried:
        kind = "previous_request"
    elif conversation.turn_start is not None and conversation.activity == "working":
        kind = "current_turn"
    else:
        kind = "latest_saved"
    return selected, follow_up, kind


class WorkObjectives:
    def __init__(self, *, codex_home=None, claude_home=None, **_conversation_options):
        # Even without automatic transcript discovery, a selected transcript
        # may be an explicit file from the user's native Codex home.
        sources = default_sources(codex_home, claude_home)
        self._codex_roots = tuple(path.resolve() for path in sources[:2])
        self._codex_db = sources[0].parent.resolve() / "goals_1.sqlite" if sources else None

    def _goal(self, conversation: Conversation) -> dict | None:
        fallback = conversation.native_goal
        if self._codex_db and conversation.agent == "codex" and conversation.native_thread_id and not conversation.subagent:
            native_path = conversation.path.resolve()
            for root in self._codex_roots:
                if not native_path.is_relative_to(root):
                    continue
                try:
                    # Read only the exact selected thread. Read from the WAL
                    # when present so live status changes are reflected before
                    # the next transcript message arrives.
                    with closing(sqlite3.connect(self._codex_db.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as connection:
                        row = connection.execute(
                            "SELECT objective, status, updated_at_ms FROM thread_goals WHERE thread_id = ?",
                            (conversation.native_thread_id,),
                        ).fetchone()
                except sqlite3.Error:
                    break  # old install, unknown schema, or temporarily unavailable
                if row is None:
                    return None  # the native record was cleared
                objective, status, updated = row
                if isinstance(objective, str) and objective.strip() and isinstance(status, str) and status in GOAL_STATUSES:
                    fallback = {"text": objective.strip(), "status": status, "updated_at": updated, "source": "codex_state"}
                break
        if fallback is None:
            return None
        text = fallback["text"]
        return {**fallback, "text": text[:_TEXT_LIMIT], "truncated": len(text) > _TEXT_LIMIT}

    def describe(self, conversation: Conversation) -> dict:
        request, follow_up, kind = _request_details(conversation)
        return {"goal": self._goal(conversation), "request": request, "follow_up": follow_up, "request_kind": kind}
