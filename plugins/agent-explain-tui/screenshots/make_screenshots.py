"""Generate reviewable PNG previews using the same TUI data helpers."""

from __future__ import annotations

import textwrap
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
PROJECT = HERE.parents[2]

from conversation_index import Conversation  # noqa: E402
from parser import Event  # noqa: E402
from project_view import architecture_cards, tree_lines  # noqa: E402


def font(size: int, bold: bool = False):
    candidates = [
        Path("C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default()


MONO = font(22)
SMALL = font(18)
BOLD = font(24, True)
TITLE = font(30, True)


def panel(title: str, meta: str, left: list[str], right: list[str], filename: str) -> None:
    width, height = 1800, 1000
    image = Image.new("RGB", (width, height), (13, 18, 27))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 76), fill=(20, 36, 56))
    draw.text((34, 22), title, font=TITLE, fill=(111, 222, 255))
    draw.text((650, 28), meta, font=SMALL, fill=(186, 198, 214))
    draw.line((30, 94, width - 30, 94), fill=(66, 87, 110), width=2)
    split = width // 2
    draw.line((split, 120, split, height - 48), fill=(66, 87, 110), width=2)
    draw.text((34, 112), "LIVE / SESSION", font=BOLD, fill=(255, 204, 102))
    draw.text((split + 28, 112), "ORIENTATION / EXPLANATION", font=BOLD, fill=(255, 204, 102))

    def draw_lines(lines: list[str], x: int, y: int, max_width: int) -> None:
        for raw in lines:
            for raw_line in raw.splitlines() or [""]:
                chunks = textwrap.wrap(raw_line, width=max_width // 14, replace_whitespace=False) or [""]
                for chunk in chunks:
                    color = (220, 226, 236)
                    if chunk.startswith("["):
                        color = (126, 227, 164) if "RESULT" in chunk else (255, 207, 97) if "PREP" in chunk else (225, 156, 255)
                    draw.text((x, y), chunk, font=MONO, fill=color)
                    y += 31
                    if y > height - 64:
                        return
            y += 8

    draw_lines(left, 34, 160, split - 70)
    draw_lines(right, split + 28, 160, split - 70)
    draw.text((34, height - 38), "q quit   c independent chat   p prompt agent   v view   k knowledge   o conversations   [ / ] switch", font=SMALL, fill=(144, 163, 184))
    image.save(HERE / filename)


def main() -> None:
    events = [
        Event("codex", "preparation", "准备检查项目结构并读取 README。"),
        Event("codex", "result", "发现两个插件目录和测试文件。"),
        Event("claude", "preparation", "准备分析 MCP 的工具边界和路径安全。"),
        Event("claude", "result", "服务启动成功，根目录限制生效。"),
    ]
    panel(
        "Agent Explain TUI · Live",
        "sessions: codex / claude    view: LIVE    knowledge: ON",
        ["[codex/PREP] 准备检查项目结构并读取 README。", "[codex/RESULT] 发现两个插件目录和测试文件。", "[claude/PREP] 准备分析 MCP 的工具边界和路径安全。", "[claude/RESULT] 服务启动成功，根目录限制生效。"],
        ["KNOWLEDGE CARD / WHY", "MCP", "一句话：把受控能力以工具形式交给 AI 客户端", "原理：JSON-RPC、tools/list、tools/call", "边界：只暴露明确授权的工具和目录", "", "解释默认短小，c 可继续追问"],
        "live-view.png",
    )
    tree = tree_lines(PROJECT, max_depth=3, max_entries=60)
    panel(
        "Agent Explain TUI · Project Tree",
        "view: TREE    project root: F:/AI/newP",
        ["[codex/RESULT] 已创建 LAN File Bridge", "[claude/RESULT] 已接入实时 TUI", "[status] 最近 AI 活动会和树状图一起查看"],
        ["PROJECT TREE / MIND MAP", *tree, "", "v 切换到架构视图"],
        "project-tree-view.png",
    )
    cards = architecture_cards(PROJECT, events)
    panel(
        "Agent Explain TUI · Architecture",
        "view: ARCHITECTURE    knowledge: OFF",
        ["[codex/RESULT] 文件桥负责只读访问", "[claude/RESULT] TUI 负责实时阅读和解释", "[status] 每个模块都显示职责、边界和上线入口"],
        ["ARCHITECTURE / RESPONSIBILITY", *cards, "", "k 可关闭/开启知识卡"],
        "architecture-view.png",
    )
    conversations = [
        Conversation(Path("~/.codex/sessions/2026-10-05-project.jsonl"), "codex", "检查项目结构和安全边界", [Event("codex", "chat", "检查项目结构和安全边界"), Event("codex", "chat", "已完成根目录扫描")]),
        Conversation(Path("~/.claude/projects/newP/session-02.jsonl"), "claude", "解释 MCP 选择和部署位置", [Event("claude", "chat", "解释 MCP 选择和部署位置"), Event("claude", "chat", "建议使用只读 token")]),
    ]
    panel(
        "Agent Explain TUI · Conversations",
        "view: CONVERSATIONS    conversations: 2    selected: 1",
        ["[codex/CHAT] 检查项目结构和安全边界", "[codex/CHAT] 已完成根目录扫描", "", "[claude/CHAT] 可按 [ / ] 查看下一条对话"],
        ["ALL PROJECT CONVERSATIONS", "> [1] codex | 2 messages | 检查项目结构和安全边界", "    source: ~/.codex/sessions/2026-10-05-project.jsonl", "  [2] claude | 2 messages | 解释 MCP 选择和部署位置", "    source: ~/.claude/projects/newP/session-02.jsonl", "", "o 进入此视图；c 仍是独立追问"],
        "conversations-view.png",
    )


if __name__ == "__main__":
    main()
