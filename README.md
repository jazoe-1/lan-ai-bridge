# LAN AI Bridge 工具集

两个独立的 Python 工具，面向 Windows 和 macOS。建议 Python 3.12+，日常运行只使用标准库。

| 工具 | 功能 | 入口 |
| --- | --- | --- |
| [LAN File Bridge](plugins/lan-file-bridge/README.md) | 局域网授权目录浏览、分页、搜索、阅读、完整下载、MCP 接入 | server.py / mcp_remote.py / client.py |
| [Agent Explain TUI](plugins/agent-explain-tui/README.md) | 实时阅读已有 Codex/Claude 会话、全文文件台账、两份代码地图、重复候选、短解释与独立追问 | tui.py / project_audit.py |

## 已有会话直接接入

插件可以独立运行，读取正在被 Codex 修改的项目和相关历史／实时会话。无需从插件启动 Codex：

```powershell
& "F:\AI\newP\plugins\agent-explain-tui\bin\agent-explain.cmd" "F:\AI\newP"
```

macOS 使用 `python3 /path/to/newP/plugins/agent-explain-tui/tui.py /Users/you/work/project`。项目文件和会话分别在后台更新，文件增删改后会重新生成关系图；同项目多会话可用 `o`、`[` / `]` 查看。`--view files` / `--view conversations` 选择初始页面。默认只读阅读无需 AI 登录，真实独立追问用 `--assistant codex/claude`。详见[独立运行说明](plugins/agent-explain-tui/README.md#单独运行读取正在开发的项目)。

保持原来的 Codex/Claude 窗口运行，在第二个终端执行：

```powershell
python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP --assistant codex
```

独立解释 AI 也可选择 `--assistant claude`，两个后端均已实际调用验证。`--assistant local` 使用本地知识卡，不调用模型；实时阅读本身不调用模型。

macOS 替换安装目录和项目路径：

```bash
python3 /path/to/newP/plugins/agent-explain-tui/tui.py --project-root /Users/you/work/project --assistant claude
```

`m` 主要流程与目录用途，`f` 每个文件及调用关系，`b` 重复候选，`/` 路径筛选，`x` 导出两份图和可点击离线页面；`o` 全部会话，`[` / `]` 切换，`u` / `d` 翻阅，`c` 独立追问，`h` 回看，`k` 开关短解释，`q` 退出。已有会话无需重启、导出或手动刷新，新会话也自动发现。

源码探索先由程序全文读取文件，再用固定清单、摘要和真实行引用核对 AI 分析；文件更改使旧分析失效。按 `a` 开始独立 AI 探索，或启动时加 `--audit-ai`。程序读取、AI 分段分析、脚本职责和跨批脚本组合比较分别计进度；有缺口不能冒称全项目完成。不会仅凭 AI 一句“看完了”计完成，也不能保证模型理解正确。

Windows Terminal 已有窗口可以分出侧栏：

```powershell
wt -w 0 split-pane -H --title "项目阅读与解释" python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP --assistant codex
```

原来的 Codex/Claude 保持原生界面，侧栏跟随它们已保存的会话。macOS 可在第二个终端窗口或 iTerm2 分屏中运行。

**[真实终端与两份项目地图截图](plugins/agent-explain-tui/screenshots/README.md)**：终端来自实际运行窗口，会话为标注的演示数据；离线地图经实际浏览器渲染与交互检查，包含真实 Claude 验证的功能重叠演示。

也可一次启动 Codex 和侧栏：`python plugins/agent-explain-tui/tui.py --project-root F:\AI\newP --launch-codex`。`q` 仅退出侧栏，原生 Codex 继续运行。
## `codex-follow` 多项目入口

`plugins/agent-explain-tui/bin` contains Windows `codex-follow.cmd` and macOS/Linux `codex-follow`. Add that directory to PATH. The first call in a project starts its follow TUI and native Codex; later calls in the same project reuse the TUI and open another Codex page. Different project paths have independent follow state. The original `codex` command is unchanged.
## 双机文件访问

在有文件的 Windows 机器上运行：

```powershell
$env:LFB_TOKEN = "替换为两台机器共用的长随机令牌"
python F:\AI\newP\plugins\lan-file-bridge\server.py --host 0.0.0.0 --root project=C:\work\project
```

在另一台机器设置相同令牌，按实际局域网 IP 替换地址：

```powershell
$env:LFB_TOKEN = "相同令牌"
python F:\AI\newP\plugins\lan-file-bridge\client.py --url http://192.168.1.20:8765 roots
python F:\AI\newP\plugins\lan-file-bridge\client.py --url http://192.168.1.20:8765 read project README.md
python F:\AI\newP\plugins\lan-file-bridge\client.py --url http://192.168.1.20:8765 fetch project README.md --output .\remote-README.md
```

双向读取时，两台机器各运行一个服务、共享明确指定的目录，并注册各自的 MCP 适配器。[双机配置、macOS 命令与边界](plugins/lan-file-bridge/README.md)。

## GitHub 研究与设计依据

| 项目 / 文档 | 借鉴与取舍 |
| --- | --- |
| [官方 MCP filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) | 允许目录、路径校验、只读工具标注；本项目增加 LAN HTTP，不提供远端写入 |
| [filesystem-mcp](https://github.com/j0hanz/filesystem-mcp) | 只读、HTTP、API key；本项目使用标准库降低安装成本 |
| [MCP 路径校验实现](https://github.com/modelcontextprotocol/servers/blob/main/src/filesystem/lib.ts) | 检查真实路径；浏览、搜索、读取统一验证，不递归链接目录 |
| [AgentHUD](https://github.com/neochoon/agenthud) / [Claude Fleet Monitor](https://github.com/andre-motta/claude-fleet-monitor) | 多会话监控；增加短知识卡、项目树与独立追问 |
| [Codex 会话记录器](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/recorder.rs) | 已有原生 JSONL 增量读取、去重和项目过滤 |
| [OpenAI 非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode) / [Claude CLI](https://code.claude.com/docs/en/cli-reference) | 临时独立会话、结构化回答；不恢复主对话 |
| [Pyan](https://github.com/davidfraser/pyan)、[jscpd](https://github.com/kucherenko/jscpd)、[Tree-sitter](https://github.com/tree-sitter/tree-sitter) | 研究静态依赖、代码克隆和多语言语法；本版用标准库 AST、明确区分词法线索与语义候选 |

## 计划与验收状态

| 项目 | 状态 |
| --- | --- |
| GitHub 研究、两个子目录、HTTP/MCP/完整下载 | 已实现并测试 |
| 已有历史、运行中会话、新会话、命令过滤 | 已实现；原生 Codex 接入及增量测试 |
| 独立追问、关闭解释、短流程图 | 已实现；Codex/Claude 真实中文回答验证 |
| 两份源码地图、逐文件职责/调用、重复冗余候选 | 已实现；覆盖率与证据、未知权限/部署明确标记 |
| 固定 AI 分段清单、引用核验、跨批脚本组合比较 | 已实现；拒绝遗漏和虚构引用，真实不同实现的功能重叠验证 |
| 真实终端及离线图截图 | 已捕获；Windows，演示数据与明确标注的代码快照 |
| Windows 回归测试 | 详见验收记录 |
| macOS 桌面交互、真实 Windows↔Mac LAN | 待设备实测；云端 Windows/macOS 矩阵结果见 GitHub Actions |

```powershell
python -B -m unittest discover -s plugins/lan-file-bridge/tests -v
python -B -m unittest discover -s plugins/agent-explain-tui/tests -v
```

[验收记录与复测步骤](VERIFICATION.md)区分自动化、真实 AI 调用和设备限制。`.github/workflows/test.yml` 提供 Windows/macOS × Python 3.12/3.13 矩阵，最新结果见 [GitHub Actions](https://github.com/jazoe-1/lan-ai-bridge/actions)。
