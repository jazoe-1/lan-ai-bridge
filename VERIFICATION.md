# 验收记录

Date: 2026-11-20. Environment: Windows, Python 3.12. Session and project exploration are read-only.

## 自动化回归

| 测试集 | 发现 | 通过 | 跳过 | 失败 |
| --- | ---: | ---: | ---: | ---: |
| LAN File Bridge | 15 | 14 | 1 | 0 |
| Agent Explain（含网页） | 116 | 114 | 2 | 0 |
| 合计 | 131 | 128 | 3 | 0 |

Skip notes: one symlink case is skipped on this Windows account; POSIX terminal paste runs on macOS/POSIX; native terminal launch is a manual integration check and does not open user windows in unit tests.

覆盖认证、绝对路径/UNC/ADS/穿越、敏感名称、越界 junction、UTF-8 MCP 中文路径、中文下载、大文件流式传输、覆盖保护、失败清理、2003 文件分页；原生 Codex/Claude 格式、去重、已有和新会话、分写 UTF-8、坏行恢复、截断替换、超过 8 MB/200 会话、项目过滤、输入时更新、独立历史、AI 错误回退与取消、关闭解释后查看追问、旧消息上下文、分支及新模块概览。

新增覆盖：135 个脚本无显示深度/前120个扫描上限、隐藏 .github 配置、空目录、读取超限、二进制/凭据台账、Python 解析失败、实际 import/调用行号、包相对与点式导入、同名模块消歧、改名克隆和不同调用/装饰器不混同、完整导出不含全文源码、实际选中文件/函数追问、文件等长修改、取消、真实越界 junction；长压缩行全段覆盖、遗漏/错误摘要/虚构引用/只引用前半段被拒绝、缓存修改后失效、架构脚本清单遗漏拒绝、跨批每对脚本被提供比较、实时 UI 文件筛选/导出、离线报告内容不作为 HTML 执行。

复测：

```powershell
python -B -m unittest discover -s plugins/lan-file-bridge/tests -v
python -B -m unittest discover -s plugins/agent-explain-tui/tests -v
```

## `codex-follow` 回归

The cross-platform entry point covers argument forwarding, one shared sidecar per project, separate state for different projects, recursion protection, stale-state cleanup, and safe Windows process liveness checks. The original `codex` command is not replaced; a failed sidecar startup falls back to Codex directly.

## 实时网页与阅读成本

新版工作台验证了原生日志的成功编辑与失败编辑区分、测试退出码、文件差异、静态受影响模块、扫描前后新增候选，以及旧重复片段仅移动行号时保留审查身份。浏览器实测可打开差异，搜索并定位旧会话中的 Unicode 正文，刷新后回到原消息，固定记录可跨端口重启恢复。重复审查验证了优先级、并排源码与调用证据和决定持久化。业务流程验证文档、静态及真实历史报告的证据分层，也核对了 Lapwing 的正常生成播放链和 Unity 重排链。真实 Lapwing 页面截图保存在本机，浏览器回归另用合成日志验证已知的工具返回值。

本轮验证了 Codex 原生目标的读取和状态更新、Claude 本轮请求、自动续跑的任务延续，以及最近主会话与子会话的区分。目录和文件职责引用文档或代码中的实际位置。模块协作图包含文档流程、启动入口和跨分页的模块关系。历史 AI 职责和功能重叠只有在摘要与引用仍有效时才显示。

在 Lapwing 的限定范围内，一次只读复查盘点 12,030 个文件，比较 2,239 个非空源码，得到 3,461 组静态候选和 307 条无已解析引用线索。48 个目录处于扫描范围外。静态候选需结合调用入口和业务差异核对，功能等价仍是独立的覆盖项。

`agent-explain` 默认改为本机网页；`--terminal` 保留原终端。文件扫描、原生会话解码、AI 引用核验和独立解释后端复用已有实现。六个页面分别提供工作概览、分页会话、两种实时思维导图、逐文件职责/证据、重复候选和独立追问。长内容折叠，源码按行分页；画布默认一层、每组八项，可继续翻组，不生成包含数万节点的巨大默认画布。

新增真实 HTTP 测试覆盖：本机访问标识、Host/Origin、私密配置不返回内容、路径越界拒绝、分页、源文件/会话实时更新、旧消息定点追问、独立历史落盘、同项目并发启动复用、19 个脚本分页不遗漏以及服务发现不跟随重定向。隔离的 headless Edge 实际执行页面切换、两种思维导图、分支展开、缩放、指针拖动、相似候选标记、文件侧栏、19 项翻组、实时更新后保留选中与缩放、消息追加、追问、解释开关和 390px 布局；用户/项目文本包含 HTML 标签时只显示文字，不执行脚本。生成八张实际网页截图，合成数据与私人项目截图分开保存。

上一轮跨平台 CI 暴露两项竞争：macOS 并发启动可能误把尚未写完的 JSON 当成失效锁，现改为由操作系统持有的项目锁；Windows 的增量日志测试可能在读取器建立游标前追加，现用明确的 ready 事件同步。均保留原始失败记录，通过同一回归集检查修复。

再次运行时，macOS 并发启动检查暴露了原有三秒等待过短的问题。服务改用不查询反向 DNS 的 loopback 绑定，复用入口按三十秒截止时间等待 HTTP 就绪，并补充启动失败的 stderr 诊断。新增测试把 `socket.getfqdn` 设为失败，验证本机阅读器仍能启动。

Lapwing 已打开真实网页，原终端阅读器已关闭，主 Codex 不变。真实网页独立 Codex 追问已返回 201 字中文解释。第一次连通测试因测试脚本的 PowerShell 文本编码导致问题变成问号，修正为 UTF-8 脚本后通过；该失败不算有效解释结果。真实项目截图与独立追问测试数据仅保存在本机 `.git/lapwing-web`，不会随本仓库提交。
## 独立阅读运行中的项目

新增 `agent-explain` / `agent-explain.cmd` 直接入口，项目路径可作为位置参数传入；无需安装 Codex/Claude 即可只读查看源码与已有会话。

- 启动入口测试清空 PATH，只提供 Python，验证带空格项目路径、历史加载、工作中状态以及会话文件摘要未改变。
- 独立写入进程在阅读器已启动后修改入口依赖、删除旧模块、创建新模块，并持续向原生格式 JSONL 写入消息。TUI 未接收任何刷新按键，自动显示新消息、新文件关系及最终完成状态；无关项目被过滤，未创建项目报告或独立聊天文件。
- 验证目录 junction/symlink 别名与实际项目路径归一化；修复 GitHub runner 上 Windows 短路径及 macOS `/var` / `/private/var` 导致会话漏配的问题。
- 检查本项目正在运行的真实 Codex 会话，只输出状态和条数：观察到 `working`，可读消息由 51 增至 52，未复制用户正文到测试或报告。
- 会话状态只表示最后保存的轮次状态；不把 `working` 当作 CLI 进程存活证明，也不声称能读取未落盘 token。

## 原生 Codex 同时启动

`codex_launcher.py` 支持同时启动原生 Codex 窗口并跟随会话。Windows Terminal、独立 Windows 控制台和 macOS Terminal 的真实交互窗口仍属手动集成检查；自动化单元测试不会打开用户窗口。

## Lapwing 实际使用

2026-10-25 已在 `F:\AI\lapwing` 上使用独立阅读器。对话检查定位 162 份原生记录（129 Codex、33 Claude），初次读到 6605 条可读消息，运行期间增加到 6606 条；此统计包含历史和子会话，不等于独立窗口数量。只输出计数，用户对话正文不进入本仓库。

该项目含约 3.3 GB JSON/JSONL 数据。新增 `--no-project-transcripts` 后，原生对话首次加载约 4.75 秒；非对话数据继续由源码台账处理。修正词表因含 `phase`/`text` token 被误识别为事件的问题；新增显式目录排除和命名虚拟环境检测。试用排除 `data/external`、`runtime/baselines` 和 CosyVoice 的 `pretrained_models`，不宣称已读这些目录。试用状态与输出保存在本仓库 `.git/lapwing-use`，未写入 Lapwing 工程，也未上传其源码或对话。

大项目首轮扫描现在每约 0.5 秒发布部分台账，保持 `inventory_complete=false`，完整依赖和重复分析完成后再替换；后续扫描保留上一份完整图以避免闪烁。常见二进制资源只盘点路径/大小，明确标注未读内容；大型模型权重不再被当作超限源码缺口。新增测试验证部分台账不被后续文件追加污染、词表排除、原生目录模式、显式目录台账、命名虚拟环境、本地 env 文件和二进制元数据读取边界。

## 真实连接和界面

- 当前项目已有原生 Codex 会话已直接接入；原终端继续运行，新保存的准备/结果进入侧栏。
- Codex CLI 0.160.1 独立解释调用成功，约 26 秒，返回两句中文 MCP 原理说明。
- Claude Code 2.1.251 独立解释调用成功，约 6.6 秒，中文输入与回答正常。
- 本轮 Claude 中文连通检查约 7 秒。实际 parser.py 一个文本段约 42 秒完成职责/原理/边界并通过摘要与行号引用检查。
- 真实功能比较使用两份临时演示脚本：2/2 文本段、2/2 脚本职责均通过，约 127 秒；静态查重 0 组，Claude 找到不同名称和实现的同一文件清单功能候选。跨批摘要比较约 13 秒通过，1/1 脚本组合完成。协议更新后该摘要比较又实际调用一次，约 22 秒；验证 JSON 记录 new_model_calls。截图脚本只复用核验结果，本身不调用模型。
- 曾尝试主项目较大批次的 AI 全文分析，首批两次 120 秒超时，未计为成功；已缩小批次并保留失败/未完成台账。**主项目程序读取完成，不等于主项目全部 AI 分析完成**。真实 AI 可用性与延迟取决于 CLI 后端，不能据此给出吞吐保证。
- 八张真实 Windows 终端截图已捕获，使用标注的演示会话验证两个事件源的追加与视图切换；不能将它们称作两个真实 CLI 的同屏录屏。
- 两种完整主项目地图与重复候选、三种临时 AI 演示地图已实际渲染；独立 headless Edge 使用临时用户目录，验证切换视图、路径筛选、文件详情与重复页。未访问用户浏览器配置。导出 HTML 是快照，终端继续实时跟随。
- [实际截图和操作方法](plugins/agent-explain-tui/screenshots/README.md)、[捕获清单](plugins/agent-explain-tui/screenshots/runtime-capture.json)。

主动检查真实 AI（会使用对应 CLI 的模型额度）：

```powershell
python -B plugins/agent-explain-tui/scripts/verify_assistant.py --assistant codex
python -B plugins/agent-explain-tui/scripts/verify_assistant.py --assistant claude
python -B plugins/agent-explain-tui/scripts/verify_audit_ai.py --assistant claude --output .agent-explain-audit/ai-verification.json
```

## 待设备验证

macOS 桌面交互和真实 Windows↔Mac LAN 未完成。本项目已发布到私有 GitHub 仓库，`.github/workflows/test.yml` 的 Windows/macOS × Python 3.12/3.13 矩阵已实际运行。首次失败暴露项目路径别名匹配及 Python 可执行文件 symlink 的断言问题；本次已修正，最新结果以 [GitHub Actions](https://github.com/jazoe-1/lan-ai-bridge/actions) 为准。云端自动化结果不能替代原生桌面交互和真实双机 LAN 测试。

设备就绪后的步骤：

1. 将目录复制到 Mac，使用 Python 3.12+ 跑两组测试，重点核对 POSIX 输入与 symlink。
2. 两台机器在同一 LAN，各建含中文文档和二进制的共享测试目录，设置令牌并启动 server.py。
3. 另一台机器执行 client.py 的 health、roots、list、read、fetch；比较内容、字节数和本地摘要，确认错误令牌及越界路径被拒绝。
4. 各注册对方 MCP 适配器，让 Codex/Claude 调用 list_roots 与 read_text_file，确认返回另一台机器的文件内容。
5. 保持已有 Codex/Claude 对话，另开 tui.py；核对历史、新消息、中文追问、项目图、退出后原对话继续运行。

项目图含实际文件、Python AST 定义/导入/部分静态调用及其他语言词法线索；静态图不是完整运行时序。AI 对全部文本段、脚本职责和脚本组合摘要比较分别记录覆盖率，核验清单/摘要/引用不能证明理解正确或证明不存在语义冗余。依赖、构建产物、凭据与链接排除范围明确展示。实时性以消息落盘为准；其他能力边界见两份插件 README。
