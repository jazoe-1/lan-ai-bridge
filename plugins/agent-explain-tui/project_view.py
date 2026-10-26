"""Low-cost project tree and architecture cards for the TUI."""

from __future__ import annotations

import os
import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Iterable

from parser import Event


IGNORED = {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
_GIT_CACHE = {}
_GIT_LOCK = threading.Lock()


def _read_git(base: Path) -> list[str]:
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    def read(*args):
        result = subprocess.run(["git", "-C", str(base), *args], text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=3, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), **options)
        return result.stdout.strip() if result.returncode == 0 else ""
    try:
        branch = read("symbolic-ref", "--short", "HEAD") or read("rev-parse", "--short", "HEAD")
        changes = read("-c", "core.quotepath=false", "status", "--porcelain=v1", "--untracked-files=normal").splitlines()
        worktrees = [line.removeprefix("worktree ") for line in read("worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]
        lines = [f"分支：{branch or '尚无提交/未知'}", f"改动：{len(changes)} 项；工作树：{len(worktrees)} 个"]
        lines += [f"  {line}" for line in changes[:8]]
        if len(changes) > 8:
            lines.append(f"  … 其余 {len(changes)-8} 项可在原终端查看 git status")
        lines += ["工作树位置：", *[f"  {path}" for path in worktrees[:5]]] if worktrees else []
        return lines
    except (OSError, subprocess.TimeoutExpired):
        return ["Git 信息暂不可用；文件树仍可查看。"]


def repository_lines(root: str | Path) -> list[str]:
    """Refresh Git state asynchronously, so typing and live following stay responsive."""
    base = Path(root).resolve()
    if not (base / ".git").exists():
        return ["版本状态：此目录没有 Git 元数据；当前文件结构见下方。"]
    with _GIT_LOCK:
        state = _GIT_CACHE.setdefault(base, {"time": 0, "busy": False, "lines": ["Git 状态读取中…"]})
        if not state["busy"] and time.monotonic() - state["time"] > 3:
            state["busy"] = True
            def refresh():
                lines = _read_git(base)
                with _GIT_LOCK:
                    state.update(lines=lines, time=time.monotonic(), busy=False)
            threading.Thread(target=refresh, name="project-git-inspector", daemon=True).start()
        return list(state["lines"])


def _visible(path: Path) -> bool:
    return path.name not in IGNORED and not path.name.startswith(".")


def tree_lines(root: str | Path, max_depth: int = 3, max_entries: int = 120) -> list[str]:
    """Return an uncluttered, mind-map-like tree with bounded scan cost."""
    base = Path(root).expanduser().resolve()
    if not base.exists():
        return [f"[project root missing] {base}"]
    lines = [f"{base.name}/"]
    count = 0

    def walk(folder: Path, prefix: str, depth: int) -> None:
        nonlocal count
        if depth > max_depth or count >= max_entries:
            return
        try:
            children = sorted((child for child in folder.iterdir() if _visible(child)), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            lines.append(prefix + "└── [unreadable]")
            return
        for index, child in enumerate(children):
            if count >= max_entries:
                lines.append(prefix + "└── … more items")
                return
            count += 1
            branch = "`-- " if index == len(children) - 1 else "|-- "
            suffix = "/" if child.is_dir() else ""
            lines.append(prefix + branch + child.name + suffix)
            if child.is_dir():
                walk(child, prefix + ("    " if index == len(children) - 1 else "|   "), depth + 1)

    walk(base, "", 1)
    return lines


def _component_for(path: Path, root: Path) -> tuple[str, str, str, str] | None:
    rel = path.relative_to(root).as_posix()
    first = rel.split("/", 1)[0]
    if rel == "plugins/lan-file-bridge" or rel.startswith("plugins/lan-file-bridge/"):
        return (
            "plugins/lan-file-bridge",
            "局域网只读文件桥：浏览、搜索、阅读、下载和 MCP 适配",
            "只访问启动参数指定的根目录；不提供写入、删除、上传",
            "上线：拥有项目文件的机器；server.py（服务端） / mcp_remote.py（AI 接入）",
        )
    if rel == "plugins/agent-explain-tui" or rel.startswith("plugins/agent-explain-tui/"):
        return (
            "plugins/agent-explain-tui",
            "实时终端阅读、知识卡片、项目树和独立追问",
            "只读已有会话并跟随落盘消息；独立追问不写入主对话",
            "上线：运行 Codex/Claude 的终端；tui.py（终端入口） / explain.py（解释器）",
        )
    if first in {"tests", "test"} or "/tests/" in rel:
        return (first, "自动化验证和回归检查", "只读测试夹具和临时目录", "上线：不部署；tests/ 仅用于验证")
    if path.is_dir():
        purpose = "项目模块目录（职责尚待确认）"
        for name in ("README.md", "readme.md"):
            readme = path / name
            if readme.is_file():
                try:
                    with readme.open(encoding="utf-8") as handle:
                        lines = handle.read(16000).splitlines()
                    purpose = next((line.lstrip("# ").strip() for line in lines if line.strip() and not line.startswith(("```", "![", "<"))), purpose)[:120]
                except OSError:
                    pass
                break
        entries = [name for name in ("main.py", "app.py", "server.py", "tui.py", "index.js", "index.ts", "Dockerfile", "docker-compose.yml") if (path / name).is_file()]
        manifest = path / "package.json"
        if manifest.is_file():
            try:
                with manifest.open(encoding="utf-8") as handle:
                    data = json.loads(handle.read(32000))
                purpose = str(data.get("description") or data.get("name") or purpose)[:120]
                entries += [f"package.json scripts.{key}" for key in data.get("scripts", {}) if key in {"start", "dev", "build"}]
            except (OSError, ValueError, AttributeError):
                pass
        entry = "、".join(entries) if entries else "未发现常见入口，需阅读模块文档确认"
        return (rel, purpose, "仅根据目录和文档概览；实际权限、对外接口需进一步确认", f"入口线索：{entry}；部署位置尚待确认")
    return None


def architecture_cards(root: str | Path, events: Iterable[Event] = ()) -> list[str]:
    """Summarize responsibilities, boundaries, and likely deployment entrypoints."""
    base = Path(root).expanduser().resolve()
    cards: list[str] = []
    seen: set[str] = set()
    candidates = [base / "plugins" / "lan-file-bridge", base / "plugins" / "agent-explain-tui", base / "tests"]
    for candidate in candidates:
        if candidate.exists():
            card = _component_for(candidate, base)
            if card and card[0] not in seen:
                seen.add(card[0])
                name, purpose, boundary, deploy = card
                cards.append(f"{name}\n  功能：{purpose}\n  边界：{boundary}\n  上线/入口：{deploy}")
    additional = sorted((p for p in base.iterdir() if _visible(p) and p.is_dir()), key=lambda p: p.name.lower())
    if (base / "plugins").is_dir():
        additional += sorted((p for p in (base / "plugins").iterdir() if _visible(p) and p.is_dir()), key=lambda p: p.name.lower())
    for child in additional:
        if child.name == "plugins" and any(name.startswith("plugins/") for name in seen):
            continue
        card = _component_for(child, base)
        if card and card[0] not in seen:
            seen.add(card[0])
            name, purpose, boundary, deploy = card
            cards.append(f"{name}\n  功能：{purpose}\n  边界：{boundary}\n  上线/入口：{deploy}")
    if "plugins/lan-file-bridge" in seen and "plugins/agent-explain-tui" in seen:
        cards.insert(0, "架构关系\n  AI 客户端 -> MCP 适配器 -> LAN HTTP -> 授权目录\n  Codex/Claude -> 本地会话文件 -> TUI 阅读面板\n  用户追问 -> 独立解释后端 -> 单独历史")
    else:
        cards.insert(0, "项目架构概览\n  下列职责和入口依据目录、README 和配置。\n  未确认的依赖、权限和部署位置会明确标记。")
    recent = [event for event in events if event.phase != "command"][-5:]
    if recent:
        cards.append("最近 AI 活动\n" + "\n".join(f"  • {event.agent}/{event.phase}: {event.text[:90]}" for event in recent))
    return cards or ["尚未发现可展示的项目模块。"]
