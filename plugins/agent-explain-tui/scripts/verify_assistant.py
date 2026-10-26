"""Opt-in real AI connectivity check; creates only temporary explanation history."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tui import Chat


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assistant", choices=["codex", "claude"], required=True)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="agent-explain-check-") as folder:
        chat = Chat(Path(folder) / "chat.jsonl", None, args.assistant, timeout=args.timeout)
        start = time.monotonic()
        try:
            answer = chat.ask("请用两句中文说明 MCP 的工具发现和调用，只讲原理，不给代码。", "tools/list 返回可用工具；tools/call 调用只读文件服务。")
            print(json.dumps({"backend": args.assistant, "status": chat.status, "seconds": round(time.monotonic() - start, 2), "answer": answer}, ensure_ascii=False, indent=2))
            return 0 if chat.status == f"独立 AI：{args.assistant}" else 1
        finally:
            chat.close()


if __name__ == "__main__":
    raise SystemExit(main())
