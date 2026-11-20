# 截图来源与运行效果

## 当前实时网页

这组 `web-*.png` 来自运行中的本地阅读器，使用“Lapwing-界面演示”的合成项目和会话。浏览器验证了任务显示、文档主线、模块关系及引用、目录职责、逐文件职责、展开与拖动、筛选分页和实时会话更新。

![实时网页工作概览](web-overview.png)

![实时网页项目对话](web-conversations.png)

![实时网页文件职责](web-files.png)

![模块协作与文档中的运行主线](web-architecture.png)

![按步骤展示的业务流程](web-business-flow.png)

![目录思维导图与职责](web-folder-map.png)

![实时网页逐文件思维导图与点选详情](web-file-map.png)

“模块协作”聚焦一个模块并画出引用方和依赖方。目录思维导图和逐文件图默认展示一层，点击节点看依据，点 `+` 展开。拖动平移，滚轮缩放，多于八项时可切换到下一组。

![实时网页重复候选](web-duplicates.png)

![实时网页独立追问](web-chat.png)

`capture_web.py` 的开发截图依赖 `websocket-client`，日常运行阅读器无需该依赖。`web-capture.json` 记录真实浏览器检查；实际 Lapwing 网页截图单独保存在本机 `.git/lapwing-web/screenshots`，未上传用户内容。

旧截图需按来源区分：`runtime-map-*.png` 是**导出离线 HTML 的浏览器渲染**，不会实时跟随；下方 `runtime-*.png` 是**旧终端界面运行截图，使用演示会话**；`live-view.png` 等早期四张是**绘制的布局预览**。这些都不能冒称当前 Lapwing 的实时网页。

## 旧终端与离线报告（保留参考）

八张终端 runtime-*.png 来自 Windows **实际运行 tui.main 的终端窗口**，会话为标注的演示数据。独立后台线程追加 Codex/Claude 事件，验证先读历史再跟随新消息；这些终端截图没有运行两个 CLI 的真实模型。另有离线地图的实际浏览器截图和真实 Claude 功能重叠验证。真实 AI 后端验证另见[验收记录](../../../VERIFICATION.md)。

仅捕获演示终端客户区，不含私人对话和其他桌面窗口。runtime-capture.json 记录时间、视图、消息数。旧 live-view.png 等四张为手绘布局预览，非终端截图。

## 实时阅读

![实时阅读](runtime-live.png)

左侧两种 agent 的准备/结果，命令过滤；右侧目的、原理、流程、边界、复用。“新消息已实时进入”为启动后追加，无需 r。保持主窗口运行，另开侧栏：

```powershell
python F:\AI\newP\plugins\agent-explain-tui\tui.py --project-root F:\AI\newP --assistant codex
```

与原生界面同屏，使用[根目录分屏命令](../../../README.md)。

## 项目树与版本状态

![项目树](runtime-tree.png)

v 查看文件树，u/d 翻页。有 Git 时显示分支、改动和工作树；本目录未初始化 Git，图中明确说明。

## 架构和能力边界

![架构](runtime-architecture.png)

按 m 查看图 1：实际目录用途、脚本入口、import 依赖和跨目录关系。全文读取进度与 AI 分析进度分别显示；未知部署位置保留为未知。u/d 翻阅全部目录。有真实 AI 后端时，a 开始固定分段探索，补上职责、流程与边界。

## 每个文件与脚本

![每个文件](runtime-files.png)

按 f 查看图 2，/ 输入路径关键词，Enter 筛选；[ / ] 切换文件。右侧包含文件摘要、职责、定义、依赖/被引用、可解析调用与行号。u/d 翻阅全部内容，c 针对选中脚本追问。源码更改后后台重扫，旧 AI 分析按摘要失效；解释 k 关闭后这些图仍可用。

## 重复与冗余候选

![终端重复候选](runtime-redundancy.png)

b 查看候选组数与涉及文件。区分全文相同、函数实现相同、局部变量改名和职责重叠；未知调用只是核对线索，不自动删除。

## 两份可点击地图

![主流程与目录](runtime-map-flow.png)

![每个文件与依赖](runtime-map-files.png)

x 导出后，直接打开项目 `.agent-explain-audit/index.html`：① 看主要入口、目录用途与依赖，② 展开每个文件；顶部路径筛选，点击节点查看右侧职责、原理、边界和证据。终端界面继续实时跟随；离线页面是导出时快照，更新后再按 x 导出。

这三张 runtime-map-*.png 是实际 HTML 在独立浏览器测试进程中的渲染，经过视图切换、文件筛选、节点详情和重复候选的交互检查，不是手绘界面。地图本身无需服务器或联网库。当前主项目的完整逐文件 AI 分析未跑完，图上的进度不会显示成完成。

## 真实 AI 发现不同写法的功能重叠

![AI 功能重叠演示](runtime-semantic-demo-duplicates.png)

这是明确标注的**两文件临时演示项目**：一个脚本用循环，另一个用 filter/map；名称和代码形状不同，但都输出单层目录的排序文件名。静态重复候选为 0，独立 Claude 在两个文本段和两份职责均核验后，发现 1 个功能重叠文件组。跨批摘要比较也完成，并给出双方真实行号引用；这不是对主项目的完成声明。

候选数量不能直接等同于可删功能数量。客户端/服务端、测试/实现、平台适配需要核对必要差异，再由用户决定合并方式。

## 项目全部会话

![全部会话](runtime-conversations.png)

o 打开，[ / ] 切换。左侧所选历史，右侧来源和消息数。已有文件继续追加会自动更新。u/d 阅读旧步骤，再用 c 追问。

## 独立追问

![独立追问](runtime-followup.png)

c 输入问题，Enter 发送、Esc 取消，h 回看。图中为 local，明确标注本地知识卡，非 AI 模型。真实模型用 --assistant codex 或 --assistant claude；不写入主会话。

## 关闭解释

![关闭解释](runtime-knowledge-off.png)

实时视图按 k 关闭短知识卡。历史、项目图、独立追问继续可用。

## 重新捕获

仅截图脚本需要 Pillow，插件日常运行无需它：

```powershell
python -m pip install Pillow
python -B F:\AI\newP\plugins\agent-explain-tui\screenshots\capture_runtime.py
python -B F:\AI\newP\plugins\agent-explain-tui\screenshots\capture_maps.py
```

脚本打开自己的可见演示终端，依次操作并捕获，最后关闭自己启动的进程，不操作原主终端。macOS 可运行侧栏并使用系统截图。
