# Agent Explain · 实时项目阅读器

实时阅读侧栏：保留 Codex/Claude 的用户消息、准备和结果，过滤工具命令与内部 reasoning/thinking。提供实际代码探索、两份项目地图、逐文件职责和调用证据、重复冗余候选、可关闭的短知识卡和独立追问。建议 Python 3.12+，Windows/macOS 使用同一套程序，无需第三方运行依赖。

## 实时网页是默认入口

`agent-explain "项目路径"` 自动打开本地实时网页。工作概览和对话页从最近保存的主会话或选中的会话提取任务，显示已保存的 Codex 目标、目标状态、本轮请求和补充指令。自动续跑时沿用最近一条明确任务。Claude 使用原生用户消息作为任务依据。

文件行和目录卡片默认显示职责。职责来自项目文档、源码或摘要和引用仍有效的 AI 分析。选中节点可看依据、入口、引用和源码。独立追问可以继续解释设计原理和选型。阅读旧消息时可以暂停自动跟随，简短解释也可以关闭。

“项目架构与目录”默认打开模块协作图。页面先显示项目文档中明确写出的运行主线和启动入口，再用箭头展示聚焦模块的引用方与依赖方。展开关系可查看调用或导入的源文件与行号，点击模块可继续查看其内部结构。文档主线与静态代码依赖分别呈现。

“目录思维导图”和“逐文件图”在节点内显示职责。初始展示一层，每组八个分支，其余通过“下一组”浏览。点 `+` 展开子目录，点击节点查看详情，双击目录可将其作为中心。逐文件图支持路径搜索，两个画布都支持拖动、缩放、聚焦和全屏。源文件更新时保留已展开分支和选中位置。

“重复与冗余”支持按证据类型、文件路径和函数名筛选。静态扫描比较相同文件、JS/TS 规范化词元、Python 函数、重复语句段和相似实现。带引用的 AI 功能对照和无已解析调用线索也可单独查看。“扫描覆盖与遗漏范围”列出未读源码、排除目录和相似比较限制。跨写法的语义等价仍需进一步核对。

工作概览的「本轮工作记录」把任务、文件差异、受影响模块、测试返回结果和助手报告的待办放在一起。可从会话页进入指定会话的记录，再选择历史轮次。成功的原生编辑工具记录会标明归属，扫描前后差异只说明变化同期出现，当前 Git 工作区单独展示。阅读器观察到轮次开始前后的完整扫描时，还会显示新增的重复候选。观察快照只保留近期轮次，重启后仍可读取原生日志中的证据。

重复审查优先显示证据强、涉及近期变化或接近启动入口的候选。点「并排核对」可以切换两边的片段并查看调用点。可标记有意保留、待合并、误报或稍后判断。判断保存在阅读器的独立存储中，代码证据变化后重新进入待核对清单。

「项目架构与目录 → 业务流程」可以分别查看文档、已解析的静态调用和扫描范围内可核验的运行报告。每一步可展开职责、已知输入输出、入口和引文。项目外依赖或排除目录中的运行记录会保留为范围缺口。

「项目对话」支持搜索已发现的会话正文、查看高亮上下文和跳到原消息。原消息可以用当前服务地址刷新定位。固定会话保存在项目的独立阅读器存储中，重启换端口后仍会置顶。

网页默认选择独立 Codex 解释，页面设置中可以切换到 Claude 或本地知识卡。没有安装 AI CLI 也能阅读；只有主动追问或开始 AI 分段探索时才调用模型，失败会明确回退为本地知识卡。独立历史与 AI 缓存默认保存在 `~/.agent-explain/<项目标识>`，不写入主会话。

服务只监听 `127.0.0.1`，启动地址带本次本地访问标识。`--no-open` 可只显示完整地址，`--port` 可固定端口，`--storage` 可指定独立数据目录。关闭浏览器标签不会停止服务；在页面设置中点“停止本项目阅读器”可关闭它，主 Codex/Claude 不受影响。同项目再次执行入口会复用已运行的服务；已有服务的扫描范围保持不变，修改范围时需停止后重新启动。

终端兼容入口是 `agent-explain "项目路径" --terminal`，也可以继续直接运行 `tui.py`。[网页实际截图与来源说明](screenshots/README.md)。

## 单独运行，读取正在开发的项目

`agent-explain` 是独立阅读器。Codex 可以先在任何终端或窗口中正常工作；在另一个终端指定项目目录即可接入，不需要从 `codex-follow` 启动，也不需要恢复或重启主会话。只读阅读和项目图无需安装或登录 AI CLI。

Windows 直接运行：

```powershell
& "F:\AI\newP\plugins\agent-explain-tui\bin\agent-explain.cmd" "F:\AI\newP"
```

macOS 直接运行：

```bash
python3 /path/to/newP/plugins/agent-explain-tui/web_app.py /Users/you/work/project
```

把插件的 `bin` 目录加入 PATH 后可以用 `agent-explain "项目路径"`；macOS 先执行 `chmod +x /path/to/newP/plugins/agent-explain-tui/bin/agent-explain`。不指定路径时读取当前目录，原来的 `--project-root` 参数仍可使用。

阅读器会同时检查两个来源：项目文件本身，以及匹配该项目 cwd/workspace 的历史和正在写入的会话。Codex 工作时，新增、修改、删除文件会更新文件台账、依赖图和重复候选；同项目新会话也自动出现。对话默认每 0.5 秒检查，项目文件每 3 秒检查，实际延迟还取决于文件数量和消息何时落盘。

```powershell
agent-explain "F:\AI\newP" --view files
agent-explain "F:\AI\newP" --view conversations
agent-explain "F:\AI\newP" --poll-interval 0.5 --file-poll-interval 1
agent-explain "F:\AI\newP" --codex-home E:\huashiGZ\.codex --list-sessions
```

网页中点左侧页面即可切换会话、目录、文件和重复候选；右上角开启或关闭简短解释。独立助手默认 Codex，`--assistant local` 使用本地知识卡。后文的 `o`、`f`、`m` 等快捷键仅适用于终端兼容版。

会话列表显示最近保存的轮次状态 `working` / `completed` / `interrupted` / `unknown`。这是日志中的状态，不能用来证明 CLI 进程仍存活；崩溃时可能遗留 `working`。未保存到文件的流式文字暂时不可见。阅读器只读项目和主会话，按 `q` 不会停止原来的 Codex；只有用户追问或主动导出时才保存独立历史或报告。

大型项目若含模型词表、遥测或数据集，可用 `--no-project-transcripts`：只从原生 Codex/Claude 记录与显式指定来源读取对话，源码扫描仍正常运行。额外的项目内对话导出可用 `--conversation-file` 提供。

`--exclude-path` 可重复传入项目内目录或文件，避免把大数据集、历史备份和模型权重当作项目源码反复读取。排除项会保留在台账中，明确标注“未展开、内部文件数未知”；不算作已读取。含 `pyvenv.cfg` 的虚拟环境也会作为依赖目录排除。

首次扫描较大的项目时会逐步显示文件台账，完成前明确保持“未完成”；依赖和重复分析以完整扫描结果为准。常见图片、音视频、模型权重及二进制包仅盘点路径与大小，不读取内容。

```powershell
agent-explain "F:\AI\lapwing" --view conversations --no-project-transcripts --exclude-path data/external --exclude-path runtime/baselines --exclude-path purple/voice_system/cosyvoice_server/CosyVoice/pretrained_models
```

## 已有会话直接接入（终端兼容方式）

保持原来的 Codex/Claude 终端运行，另开终端：

```powershell
python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP
```

```bash
python3 /path/to/newP/plugins/agent-explain-tui/tui.py --project-root /Users/you/work/project
```

默认读取 `CODEX_HOME/sessions`、`CODEX_HOME/archived_sessions`、`CLAUDE_CONFIG_DIR/projects`，变量未设置时使用 `~/.codex` / `~/.claude`；也读取项目内 JSONL/NDJSON、JSON 导出和名称含 conversation/session/chat/transcript 的 Markdown。

先加载历史，再跟随已保存的完整消息，默认每 0.5 秒检查，新会话自动发现。不用按 r，不需要重启主对话或导出。全局记录按 cwd/workspace 过滤本项目；独立追问历史从主索引排除。助手正常说明中的代码示例仍可阅读。

```powershell
python tui.py --project-root F:\AI\newP --codex-home E:\huashiGZ\.codex
python tui.py --project-root F:\AI\newP --conversation-root C:\exports --conversation-file C:\exports\old.jsonl
python tui.py --project-root F:\AI\newP --list-sessions
```

`--list-sessions` 只列来源、ID、消息数、项目、分支，不输出正文。`--no-auto-discover` 仅扫描项目和指定来源，`--no-follow` 读一次快照，`--poll-interval` 调整检查频率。原生 JSONL 不再因 8 MB 或 200 会话默认上限丢弃；完整历史占用相应内存。

## 与 Codex 同时启动（终端兼容方式）

如果希望一次命令同时打开原生 Codex 和阅读侧栏，使用 `--launch-codex`（别名 `--start-codex`）：

```powershell
python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP --launch-codex --assistant local
```

```bash
python3 /path/to/newP/plugins/agent-explain-tui/tui.py --project-root /Users/you/work/project --launch-codex --assistant local
```

Windows 的 `auto` 模式优先在 Windows Terminal 新标签页打开 Codex，没有 Windows Terminal 时使用独立控制台；macOS 使用 Terminal.app。侧栏读取 Codex 保存的会话文件，Codex 的输入与审批继续在原生窗口中进行。按 `q` 只退出侧栏。

可选模式：`auto`、`wt`、`conhost`、`terminal`、`process`。正常使用保持 `auto`；`process` 主要用于测试。可执行文件与参数分开传入：

```powershell
python tui.py --project-root F:\AI\newP --launch-codex --codex-executable codex --codex-arg=--model --codex-arg gpt-5
```

以连字符开头的参数使用 `--codex-arg=--model` 形式；每个 `--codex-arg` 对应 Codex 的一个参数。

`--codex-home` 指定侧栏读取的会话目录；同时启动 Codex 时，应先将相同路径设置为 `CODEX_HOME`。`--codex-cmd` 是管道接入模式，原生交互窗口使用 `--launch-codex`。单独阅读已有项目不需要这两个参数。

## `codex-follow` 命令

使用一个命令同时打开原生 Codex 和实时网页。把 `bin` 目录加入 PATH：

```powershell
$env:Path = "F:\\AI\\newP\\plugins\\agent-explain-tui\\bin;$env:Path"
codex-follow
```

```bash
chmod +x /path/to/newP/plugins/agent-explain-tui/bin/codex-follow
export PATH="/path/to/newP/plugins/agent-explain-tui/bin:$PATH"
codex-follow
```

第一次在项目目录执行时启动该项目的实时网页和原生 Codex。同一项目再次执行时复用阅读器，并打开新的 Codex 原生窗口；网页自动发现新增会话。不同项目各自隔离。

在网页“项目对话”中选择记录即可阅读。原始 `codex` 命令不被替换。可用 `CODEX_FOLLOW_CODEX` 指定真实 Codex 可执行文件：

```powershell
$env:CODEX_FOLLOW_CODEX = "C:\\Tools\\codex.exe"
codex-follow --model gpt-5
```

State markers live in the system temporary directory, never in the project source tree. They are removed when the TUI exits; stale markers are checked and cleared on the next invocation.

## 独立 AI 追问

真实 AI 需要安装并登录对应 CLI：

```powershell
python tui.py --project-root F:\AI\newP --assistant codex
python tui.py --project-root F:\AI\newP --assistant claude
```

macOS 使用 python3 与实际路径，参数相同。两个后端已真实验证。

Codex 使用新的 exec --ephemeral --json 会话、只读沙箱及独立临时工作目录，不恢复主对话。预设使用 --ignore-user-config；登录身份仍来自 CLI。依赖自定义 provider/config 时，可改用下方自定义命令。

Claude 使用新的 -p JSON 会话、--no-session-persistence、禁用工具和技能、独立 MCP 配置及 safe mode。已在 Codex CLI 0.160.1 / Claude Code 2.1.251 验证；旧版本缺参数会明确失败并回退本地知识卡。

独立追问在 c/e 时调用 AI；项目逐段 AI 探索由 a 或 --audit-ai 开启，使用对应 CLI 的登录和额度。默认简短解释目的、架构、原理、选型、边界和复用，适当画字符流程图；数学和底层细节由追问触发。退出会关闭侧栏自己启动的解释/探索进程，原主会话继续运行。

`--assistant local` 为本地规则知识卡，**不是 AI 模型**；界面与失败回退都会标明，不能替代任意项目的模型分析。

历史保存在项目 `.agent-explain-chat.jsonl`，h 回看，--chat-file 改位置。追问使用实际文件台账、源码依赖/调用、选中文件或问题匹配的脚本、代码摘录和已核验的 AI 分析，再参考阅读位置附近最多 20 条对话。上下文会限长，未提供的源码明确标记；f 选择文件后用 c，可针对该脚本继续问。问题含函数名称时，摘录优先定位该函数。

自定义命令接收 UTF-8 stdin，返回纯文本、Codex JSONL 或 Claude JSON：

```powershell
python tui.py --assistant-cmd 'codex exec --ephemeral --json --skip-git-repo-check --sandbox read-only -'
```

也可设置 AGENT_EXPLAIN_AI_CMD、--assistant-executable、--assistant-timeout。自定义命令的隔离和权限由其参数决定；不要用 resume/--continue 指向主会话。

## 终端版视图与操作

| 按键 | 功能 |
| --- | --- |
| v | 实时 → 文件台账 → 主要流程 → 每个文件 → 重复候选 → 全部会话 → 独立追问 |
| m | 图 1：主要入口依赖、目录用途、运行位置及能力边界 |
| f | 图 2：每个文件；[ / ] 切换，右侧查看定义、调用、被引用与重复证据 |
| / | 输入文件路径关键词筛选；空输入清除筛选 |
| b | 重复/冗余候选数量、涉及文件、类型、置信程度与行号 |
| a | 开始独立 AI 全文件分段探索；需要 --assistant codex/claude，使用模型额度 |
| x | 导出完整台账、两份图、交互式离线页面及证据报告 |
| o、[ / ] | 全部会话、切换所选会话 |
| u / d | 向旧 / 新消息滚动；翻阅长项目图与卡片 |
| c | 输入独立问题，Enter 发送、Esc 取消；自动显示回答 |
| h | 回看独立追问历史 |
| e | 简短解释当前步骤，打开独立追问 |
| k | 开关短知识卡，项目图和追问仍可用 |
| Tab、1 / 2 | 全部 / Codex / Claude 过滤 |
| r | 手动检查；实时模式无需使用 |
| q | 退出侧栏，保留原主会话 |

输入和等待回答时仍会读取新消息。退出还原原屏幕和光标。

两份图都由实际文件产生，不依赖对话是否完整。终端只限制当前屏幕显示行数；台账和导出不限制三层或前 120 个文件。每个文件包含状态、摘要、行数、定义、可解析调用、依赖/被引用、能力边界线索和重复候选。Python 使用标准库 AST；其他语言明确标为词法线索，不能声称具有同等调用解析精度。有 .git 时异步显示当前分支、工作树与改动，不创建分支或提交；扫描覆盖当前项目根目录，其他工作树/未检出的分支源码不会自动混入。

## 项目探索与防遗漏

程序先遍历目录，逐个读取并登记文件，AI 不能自行决定只看哪些脚本。源码变动后自动重新核对摘要，变化段的旧 AI 分析失效。后台读取不阻塞会话跟随和输入。

| 阶段 | 必须完成什么 | 如何核对 |
| --- | --- | --- |
| 文件清单 | 每个发现的文件和目录有台账 | 状态、读取数量、明确的未展开范围和错误 |
| 源码探索 | 全文读取可用文本，提取定义/入口/依赖/调用 | SHA-256、真实文件、代码行号；不同语言显示解析方法 |
| AI 分段 | 每个可读且非空文本段必须提交职责、原理、边界 | 必须返回段 ID/摘要与真实行引用；长段前后半部分都要引用 |
| 脚本职责 | 所有已读且非空脚本都有流程、入口/上线线索和边界；空文件单独标注 | 少一个脚本、摘要失效或引用虚构，都不能计为完成 |
| 功能比较 | 每对脚本至少进入一批摘要比较 | 记录任务和脚本组合覆盖率；跨批配对避免只比较邻近批次 |

这能检查清单、提供材料和引用是否遗漏，**不能证明 AI 理解正确或证明项目没有语义冗余**。失败段自动修正一次，仍失败会保留缺口；a 可重试。退出 q 取消侧栏自己的 AI 进程。缓存以当前内容和引用重新验证，不能仅凭历史“完成”标记复用。

默认不展开依赖、构建产物与版本库目录（node_modules、.venv、dist、build、.git 等），会逐项显示排除范围，内部数量不冒称已统计；读取 .github 等普通隐藏配置。凭据文件、独立聊天只登记路径，二进制资源登记路径/大小；链接及 Windows junction 不跟随。默认单文件读取上限 2 MiB，超限显示缺口，可用 --max-file-bytes 提高。未知编码、权限错误和 Python 解析失败有明确状态；不执行项目脚本来“探索”。

```powershell
# 现有对话实时跟随，同时独立 AI 探索代码
python tui.py --project-root F:\AI\newP --assistant claude --audit-ai
# 只做源码台账，不调用模型；完整报告默认在项目 .agent-explain-audit
python project_audit.py --project-root F:\AI\newP
# 终端外完成同一套独立 AI 探索并导出，之后 TUI 可读取已核验缓存
python project_audit.py --project-root F:\AI\newP --assistant codex
```

macOS 使用 python3 和实际路径，其他参数相同。--audit-output（TUI）或 --output（审计 CLI）可改报告位置。index.html 可直接在浏览器打开，无服务器/CDN：切换目录图和逐文件图、输入路径筛选、点击文件看证据、查看重复候选。JSON、REPORT.md、两份 .txt 和两份 Mermaid .mmd 供完整核对。

静态检测区分全文相同、函数 AST 相同、局部变量改名后相同、同名职责重叠线索；AI 比较进一步发现名称和实现都不同的功能候选。客户端/服务端、代码/测试、平台适配可能属于必要分工，会单独说明。未找到静态调用的顶层函数仅是核对线索，可能是外部 API。数量是**候选组数，不是已确认可删除的功能数**；不自动删脚本。

## 实现计划与研究

| 工作 | 状态 |
| --- | --- |
| GitHub 研究：调用图、代码克隆、多语言解析 | 已研究 Pyan、jscpd、Tree-sitter |
| 文件台账、源码图、逐文件关系和覆盖率 | 已实现；全文/隐藏配置/链接/超限/动态变化测试 |
| AI 分段清单、引用校验、缓存失效 | 已实现；漏段/错误摘要/虚构引用/只读开头测试 |
| 脚本职责及跨批功能比较 | 已实现；脚本组合覆盖测试、真实 Claude 功能重叠验证 |
| 实时 UI、独立追问、两份图与离线报告 | 已实现；终端输入/选择/导出及浏览器交互检查 |
| Windows 实际截图和两组插件回归 | 已完成，见验收记录 |
| macOS 实机、真实跨设备 LAN | 待设备验证，未冒称通过 |

参考 [Pyan](https://github.com/davidfraser/pyan) 的静态定义/引用分析、[jscpd](https://github.com/kucherenko/jscpd) 的克隆类型与候选解释、[Tree-sitter](https://github.com/tree-sitter/tree-sitter) 的语言语法树分层。本版复用 Python 标准库 AST，保持免编译安装；没有复制这些项目的实现，也未捆绑 jscpd 或 Tree-sitter。多语言精确语法解析属于后续扩展，当前词法线索的限制明确展示。

## 与原生界面同时运行

默认保留原生 Codex/Claude 界面，旁边运行侧栏。Windows Terminal 已有窗口可以：

```powershell
wt -w 0 split-pane -H --title "项目阅读与解释" python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP --assistant codex
```

macOS 在第二个终端窗口或 iTerm2 分屏执行 python3 命令。主提示输入和操作批准继续在原窗口完成。

可选子进程模式适用于支持管道的命令：

```powershell
python tui.py --codex-cmd 'codex exec --json "inspect this project"' --claude-cmd 'claude -p "inspect this project"'
```

p 仅向插件启动且仍运行的 stdin 子进程发送文本；一次性的 exec/print 命令不会因此变成完整交互会话。原生会话持续追问在原窗口进行。--log 可跟随其他 JSONL 事件源。

## 验证与边界

[真实终端、两份可点击项目图和功能重复演示](screenshots/README.md)，Windows 实际窗口/实际 HTML 渲染，标注演示数据，无个人历史。

```powershell
python -B -m unittest discover -s tests -v
python -B scripts/verify_assistant.py --assistant codex
python -B scripts/verify_assistant.py --assistant claude
python -B scripts/verify_audit_ai.py --assistant claude --output ../../.agent-explain-audit/ai-verification.json
```

第一条不调用真实 AI；后两条为自愿的真实连接检查。[完整验收记录](../../VERIFICATION.md)。云端 Windows/macOS 矩阵已实际运行，结果见 [GitHub Actions](https://github.com/jazoe-1/lan-ai-bridge/actions)；macOS 原生桌面交互仍待设备验证。

只读已保存的本机记录，不读取未落盘 token、其他用户或仅云端的对话。格式变化可能需更新解码器，也可用 --conversation-file 提供导出。纯文本 stdout 命令过滤为启发式，原生结构化过滤更可靠。

依据：[Codex 会话记录器](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/recorder.rs)、[OpenAI 官方非交互说明](https://learn.chatgpt.com/docs/non-interactive-mode)、[Claude 官方 CLI](https://code.claude.com/docs/en/cli-reference)。
