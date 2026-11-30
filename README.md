# LAN AI Bridge 工具集

三个独立的 Python 工具，面向 Windows 和 macOS。建议 Python 3.12+，日常运行只使用标准库（零第三方运行依赖）。

> 📌 在线作品集与更多项目演示：**[jazoe-1.github.io](https://jazoe-1.github.io)**

| 工具 | 功能 | 入口 |
| --- | --- | --- |
| [LAN File Bridge](plugins/lan-file-bridge/README.md) | 局域网授权目录浏览、分页、搜索、阅读、完整下载、MCP 接入 | server.py / mcp_remote.py / client.py |
| [Agent Explain](plugins/agent-explain-tui/README.md) | 本地实时网页：可读会话、目录架构、逐文件职责、重复候选、独立追问；保留终端兼容入口 | agent-explain / web_app.py |
| [Resume Interview Prep](plugins/resume-interview-prep/README.md) | 随简历动态变化的面试知识补全插件：宣称 Diff、源码行号溯源、掌握度追踪、3 轮深挖拷打 | resume-prep / cli.py |

## 界面实拍（Agent Explain 本地实时网页）

> 以下 `web-*.png` 均为实时本地 HTTP 网页的真实浏览器运行截图（使用标注的合成示例数据，详见 [截图来源说明](plugins/agent-explain-tui/screenshots/README.md)）。

<table>
  <tr>
    <td align="center" width="50%">
      <img src="plugins/agent-explain-tui/screenshots/web-overview.png" alt="工作概览与实时改动" />
      <br /><sub>工作概览：实时会话、文件改动与验证状态</sub>
    </td>
    <td align="center" width="50%">
      <img src="plugins/agent-explain-tui/screenshots/web-architecture.png" alt="项目架构与模块协作" />
      <br /><sub>项目架构：运行主线与模块间真实代码引用</sub>
    </td>
  </tr>
</table>

## 已有会话直接接入

插件可以独立运行，读取正在被 Codex 修改的项目和相关历史／实时会话。无需从插件启动 Codex：

```powershell
& "F:\AI\newP\plugins\agent-explain-tui\bin\agent-explain.cmd" "F:\AI\newP"
```

命令会打开本地实时网页。macOS 使用 `python3 /path/to/newP/plugins/agent-explain-tui/web_app.py /Users/you/work/project`。网页将工作概览、项目对话、架构、文件职责、重复候选与独立追问分开呈现；长内容折叠、文件按页读取，随项目和会话变化自动更新。

保持原来的 Codex/Claude 窗口运行，在第二个终端执行：

```powershell
& "F:\AI\newP\plugins\agent-explain-tui\bin\agent-explain.cmd" "F:\AI\newP" --assistant codex
```

网页默认提供独立 Codex 追问，也可在页面设置切换到 Claude 或本地知识卡。只在用户提问或主动开始 AI 分段探索时调用模型；实时阅读不调用模型。主项目和主会话只读，独立历史默认保存到 `~/.agent-explain/<项目标识>`。

macOS 替换安装目录和项目路径：

```bash
python3 /path/to/newP/plugins/agent-explain-tui/web_app.py /Users/you/work/project --assistant claude
```

网页不需要记快捷键：点左侧页面，选择会话或文件，按需展开证据；右上角可关闭简短解释。`--view files` / `--view conversations` 可选择初始页面。网页只监听本机，不上传项目或对话。

源码探索先由程序读取实际文件，再用固定清单、摘要和真实行引用核对 AI 分析；文件更改使旧分析失效。在页面设置中可开始 AI 分段探索，或启动时加 `--audit-ai`。程序读取、AI 分段分析和脚本组合比较分别计进度，有缺口不能声称全项目完成。

需要终端兼容版时：

```powershell
agent-explain "F:\AI\newP" --terminal
```

原来的 Codex/Claude 始终保留自己的原生界面，阅读器跟随已保存的消息；停止阅读器不会停止主会话。

**[截图来源与实际网页效果](plugins/agent-explain-tui/screenshots/README.md)**：新的 `web-*.png` 来自实时 HTTP 网页的实际浏览器运行，使用标注的合成数据。旧终端、离线地图和早期绘制预览分别标注，不能当作当前项目的实时网页。

也可一次启动 Codex 和网页：`agent-explain "F:\AI\newP" --launch-codex`。
## `codex-follow` 多项目入口

将 `plugins/agent-explain-tui/bin` 加入 PATH 后，可直接执行 `codex-follow`：打开原生 Codex，并同时打开该项目的实时网页阅读器。同项目复用一个服务、分页查看多个会话；不同项目使用独立网页与端口。原始 `codex` 命令不被替换。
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
