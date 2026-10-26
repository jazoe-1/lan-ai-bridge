from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


PHASES = {"preparation", "command", "result", "explanation", "chat", "status"}
COMMAND_MARKERS = (
    "$ ",
    "PS>",
    "Command:",
    "Running command",
    "Executing:",
    "\\u001b[",
)


@dataclass
class Event:
    agent: str
    phase: str
    text: str
    timestamp: str = ""
    role: str = ""
    conversation_id: str = ""
    source: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        phase = str(data.get("phase", "result")).lower()
        if phase not in PHASES:
            phase = "result"
        return cls(str(data.get("agent", "session")), phase, str(data.get("text", "")), str(data.get("timestamp", "")), str(data.get("role", "")), str(data.get("conversation_id", "")), str(data.get("source", "")))

    def to_dict(self) -> dict:
        return {"agent": self.agent, "phase": self.phase, "text": self.text, "timestamp": self.timestamp, "role": self.role, "conversation_id": self.conversation_id, "source": self.source}


def parse_jsonl(path: str | Path) -> list[Event]:
    events: list[Event] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                events.append(Event.from_dict(json.loads(line)))
            except json.JSONDecodeError:
                events.extend(parse_raw_lines("session", [line.rstrip()]))
    return events


def parse_raw_lines(agent: str, lines: Iterable[str]) -> list[Event]:
    """Classify plain CLI output while keeping command echoes out of the UI."""
    events: list[Event] = []
    phase = "result"
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        lower = text.lower()
        if lower.startswith("[preparation]"):
            phase, text = "preparation", text.split("]", 1)[1].strip()
        elif lower.startswith("[command]"):
            phase, text = "command", text.split("]", 1)[1].strip()
        elif lower.startswith("[result]"):
            phase, text = "result", text.split("]", 1)[1].strip()
        elif any(marker.lower() in lower for marker in COMMAND_MARKERS) or re.match(r"^(?:\w:[\\/]|/|>)", text):
            phase = "command"
        elif lower.startswith(("thinking", "plan", "准备", "将要", "i will ")):
            phase = "preparation"
        else:
            phase = "result"
        events.append(Event(agent, phase, text))
    return events


def visible_events(events: Iterable[Event], agent: str | None = None) -> list[Event]:
    return [event for event in events if (agent is None or event.agent == agent) and event.phase != "command"]


def context_text(events: Iterable[Event], limit: int = 20) -> str:
    rows = []
    for event in list(events)[-limit:]:
        if event.phase == "command":
            continue
        rows.append(f"[{event.agent}/{event.phase}] {event.text}")
    return "\n".join(rows)
