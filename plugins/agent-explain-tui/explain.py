from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Knowledge:
    name: str
    purpose: str
    technology: str
    reuse: str
    boundary: str
    flow: str


KNOWLEDGE = [
    Knowledge("HTTP API", "让另一台设备按请求读取资源", "请求/响应、状态码、JSON、令牌认证", "内部工具、服务间接口、远程诊断", "接口只提供配置的能力；HTTP 本身不加密", "设备 A -> 请求 -> 设备 B -> 内容"),
    Knowledge("MCP", "把受控能力以工具形式交给 AI 客户端", "JSON-RPC、工具发现、结构化调用", "文件访问、数据库查询、浏览器和企业系统连接", "MCP 统一接口；目录权限仍由服务检查", "AI -> MCP 工具 -> 文件桥 -> 授权目录"),
    Knowledge("路径边界", "防止请求跳出允许的项目目录", "规范化路径、realpath、相对路径校验", "插件式文件读写、解压、上传下载服务", "检查真实路径；目录本身应由可信用户维护", "相对路径 -> 真实路径 -> 根目录检查"),
    Knowledge("TUI", "在终端中提供可分层浏览的交互界面", "ANSI 控制序列、键盘事件、状态面板", "服务器监控、日志阅读、远程开发和运维", "受终端宽度限制；完整内容可翻页查看", "会话事件 -> 阅读面板 -> 追问解释"),
    Knowledge("子进程", "运行独立的外部 CLI 并收集回答", "stdin/stdout 管道、线程、生命周期管理", "构建流水线、测试编排、批处理和多工具工作台", "只能控制自己启动的进程；不会接管原终端", "问题 -> 独立进程 -> 回答 -> 单独历史"),
    Knowledge("JSONL", "用一行一个事件保存会话，便于持续追加", "JSON 序列化、追加记录、增量读取", "日志、审计轨迹、训练数据和可恢复任务", "只跟随已保存的完整行；不读取未落盘 token", "历史文件 -> 新增完整行 -> 自动刷新"),
    Knowledge("令牌认证", "确认局域网请求来自授权客户端", "Bearer token、恒时比较、最小权限", "内网 API、Webhook、临时协作服务", "令牌用于鉴权；传输加密需要 HTTPS", "请求 + 令牌 -> 校验 -> 允许读取"),
]


def matched_knowledge(text: str) -> list[Knowledge]:
    lowered = text.lower()
    hits = []
    for item in KNOWLEDGE:
        aliases = [item.name.lower()]
        if item.name == "路径边界":
            aliases += ["path", "traversal", "越界", "symlink", "符号链接"]
        elif item.name == "MCP":
            aliases += ["model context protocol", "tools/call", "json-rpc"]
        elif item.name == "TUI":
            aliases += ["terminal", "ansi", "界面"]
        elif item.name == "子进程":
            aliases += ["process", "subprocess", "codex", "claude"]
        elif item.name == "JSONL":
            aliases += ["jsonl", "事件"]
        elif item.name == "令牌认证":
            aliases += ["token", "bearer", "认证"]
        if any(alias in lowered for alias in aliases):
            hits.append(item)
    return hits


def explain_text(text: str, detail: str = "brief") -> str:
    hits = matched_knowledge(text)
    if not hits:
        return "这一步是在推进项目目标。\n可继续追问：解决什么问题？输入输出是什么？失败如何回退？"
    if detail == "brief":
        item = hits[0]
        return f"{item.name}\n目的：{item.purpose}\n原理：{item.technology}\n关系：{item.flow}\n边界：{item.boundary}\n复用：{item.reuse}"
    blocks = [
        f"{item.name}：\n目的：{item.purpose}\n原理：{item.technology}\n关系：{item.flow}\n边界：{item.boundary}\n可复用：{item.reuse}"
        for item in hits[:2]
    ]
    return "\n\n".join(blocks)


def answer_followup(question: str, context: str, history: list[tuple[str, str]]) -> str:
    """Offline fallback used when no external AI command is configured."""
    previous = "；".join(q for q, _ in history[-3:])
    # The normal pane stays short; a direct follow-up is the opt-in path to
    # a longer explanation.
    topic = question if matched_knowledge(question) else history[-1][0] if history and matched_knowledge(history[-1][0]) else context
    detail = "full" if any(word in question for word in ("详细", "深入", "数学", "底层", "detail", "deep")) else "brief"
    answer = explain_text(topic, detail=detail)
    if previous:
        answer = f"基于前面追问（{previous}），结合当前会话：\n{answer}"
    return answer + "\n\n你可以继续追问具体文件、替代方案、风险或复用步骤。"
