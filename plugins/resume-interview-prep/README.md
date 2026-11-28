# Resume Interview Prep（动态简历面试知识补全插件）

面向 **AI 辅助开发者** 的只读面试知识补全引擎，运行于 Windows 与 macOS，仅使用 **Python 3.12+ 标准库**，直接复用 `plugins/agent-explain-tui` 的源码 AST 审计（`project_audit.py`）与原生会话发现（`conversation_index.py`）能力。

## 解决什么问题

当你使用 Codex / Claude / DHS 完成了大量复杂项目的编码，准备面试时最容易在两件事上吃亏：

1. **简历变了，复习清单没跟着变**：每次按岗位裁剪简历（删掉 A 项目、加上 B 指标），复习重点必须同步动态更新。
2. **记得「做了什么」，不记得「代码在哪、为什么这么设计、怎么兜底」**：需要把简历上的每一条技术宣称反向挂接到真实本地源码的 `file:line` 锚点，并按四层结构（因果取舍 / 代码链路 / 故障排雷 / 底层原理 + 3 轮递进拷打）快速补全。

## 核心命令

```bash
# 1. 生成项目路径映射模板（可选，用于精确绑定多目录工作项目）
./plugins/resume-interview-prep/bin/resume-prep init-map /path/to/master_resume.md \
  --search-root /Volumes/aii/工作项目 \
  --search-root /Volumes/aii/个人项目 \
  --out projects.json

# 2. 解析简历 + 定向溯源本地源码/会话 + 生成动态补全手册
./plugins/resume-interview-prep/bin/resume-prep analyze /path/to/master_resume.md \
  --project-map projects.json \
  --out interview_prep_guide.md

# 3. 简历改动后查看精确增删改差异（新增/修改宣称自动标为 P0）
./plugins/resume-interview-prep/bin/resume-prep diff /path/to/master_resume.md

# 4. 标记学习掌握度（unstudied | reviewed | drilled | mastered）
./plugins/resume-interview-prep/bin/resume-prep mark rag-chunking-pipeline drilled --note "已梳理7阶段管线与行号保真校验"

# 5. 生成高风险模块 3 轮模拟拷打题单
./plugins/resume-interview-prep/bin/resume-prep quiz /path/to/master_resume.md --project-map projects.json --priority P0

# 6. 监听简历文件变化，保存即自动刷新补全手册
./plugins/resume-interview-prep/bin/resume-prep watch /path/to/master_resume.md --project-map projects.json --out interview_prep_guide.md
```

Windows 使用 `plugins\resume-interview-prep\bin\resume-prep.cmd` 或 `python plugins\resume-interview-prep\cli.py ...`。

## 安全与边界

- **严格只读**：绝不修改简历原件、项目源码或 Codex/Claude 会话日志；仅写你指定的输出文件与轻量化状态文件（默认 `~/.resume-interview-prep/state.json`，原子替换写入）。
- **敏感信息过滤**：跳过 `.env`、密钥文件、符号链接及 `node_modules`/`.venv` 等构建目录，并对输出片段中的口令/Token/内网 IP 做自动脱敏。

## 回归测试

```bash
python3 -B -m unittest discover -s plugins/resume-interview-prep/tests -v
```
