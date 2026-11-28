"""Structured 4-layer interview knowledge taxonomy for AI-assisted engineers.

Each topic encodes what an interviewer actually probes when a candidate lists a
technology or architectural claim on their resume:
  1. Why / Architectural Tradeoffs (因果与方案取舍)
  2. Code Flow & Anchor Checklist (必须能在源码中指出的执行链路与文件)
  3. Failure Modes & Debugging Drills (排雷与线上故障追问)
  4. Core Engineering Fundamentals (底层通用原理与 3 轮递进深挖题)
  5. Red-Line Boundaries (防穿帮红线)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class KnowledgeTopic:
    topic_id: str
    title: str
    category: str
    triggers: tuple[str, ...]
    code_search_terms: tuple[str, ...]
    why_tradeoffs: tuple[str, ...]
    code_flow_checklist: tuple[str, ...]
    failure_modes: tuple[str, ...]
    fundamentals: tuple[str, ...]
    drill_questions: tuple[str, ...]
    red_line: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "title": self.title,
            "category": self.category,
            "why_tradeoffs": list(self.why_tradeoffs),
            "code_flow_checklist": list(self.code_flow_checklist),
            "failure_modes": list(self.failure_modes),
            "fundamentals": list(self.fundamentals),
            "drill_questions": list(self.drill_questions),
            "red_line": self.red_line,
        }


TOPICS: tuple[KnowledgeTopic, ...] = (
    KnowledgeTopic(
        topic_id="rag-chunking-pipeline",
        title="RAG 文档预处理管线与语义切分（父子块 / 质量门禁）",
        category="RAG与文档智能",
        triggers=("rag", "预处理", "切分", "分块", "父子块", "语义切分", "ragflow", "weknora", "puredoc", "知识库"),
        code_search_terms=("chunk", "parent", "splitter", "pipeline", "merge", "fidelity", "quality", "ingest", "convert"),
        why_tradeoffs=(
            "为什么不能只按固定字符数切分？固定窗口会切断条款、表格和跨段落因果，导致召回片段缺主语或上下文断裂。",
            "为什么用「LLM 返回行号区间」而不是让 LLM 直接重写正文？行号切分零幻觉、不改写原文字面、可做原文保真校验（fidelity check）且大幅省输出 token。",
            "为什么引入父子块（小块精准检索、大块上下文拼装）与微块合并？平衡召回精度与回答上下文完整度。",
        ),
        code_flow_checklist=(
            "能说出 7 阶段管线的输入/输出产物落盘位置（ingest → convert → enrich_images → extract_toc → chunk_and_annotate → merge_parent_chunks → finalize）。",
            "能定位 LLM 切分失败或越界时的多级降级代码位置（行号校验失败怎么回退到规则切分）。",
            "能说出质量门禁如何判定「低质量/误判降级」，以及提交 Dify/RAGFlow 时的分隔符契约。",
        ),
        failure_modes=(
            "扫描 PDF 表格跨页、OCR 乱序、纯图片文档返回空文本导致后续切分静默产出空块。",
            "LLM 返回不合法 JSON / 行号重叠 / 漏行导致正文静默丢失（必须有覆盖率与保真检查）。",
            "文档删除时只删了数据库记录、漏清理 MinIO 对象和下游知识库切片造成幽灵召回。",
        ),
        fundamentals=(
            "Chunk size vs overlap 权衡；父子检索（Parent-Child）与摘要索引区别。",
            "Hybrid Search（BM25 关键词 + Dense Embedding 向量）+ RRF/加权融合 + Cross-Encoder Rerank 各自解决什么问题。",
            "离线评测指标：Recall@K、MRR、Context Precision 与 Faithfulness（忠实度）。",
        ),
        drill_questions=(
            "【第1轮】你的 7 阶段文档管线里，一份带复杂表格和插图的扫描 PDF 从上传到入库，每一步产出什么中间数据？",
            "【第2轮】如果 LLM 语义切分漏掉了原文第 45-60 行，或者返回了重叠行号，你们代码怎么检测并兜底？",
            "【第3轮】线上用户反馈「文档里明明写了这条规则但搜不到」，你会按什么顺序排查（解析→切分→Embedding→召回→重排→提示词）？",
        ),
        red_line="切忌说「全靠大模型自动切效果就好」；必须能讲清保真核验、降级路径以及遇到大表格/扫描件时的真实限制。",
    ),
    KnowledgeTopic(
        topic_id="hybrid-retrieval-citation-guard",
        title="混合检索、查询改写与引用白名单防幻觉",
        category="RAG与文档智能",
        triggers=("引用白名单", "防幻觉", "防编造", "法条", "判例", "重排", "rerank", "embedding", "向量", "检索循环", "graphrag"),
        code_search_terms=("citation", "whitelist", "rerank", "embed", "legal", "recall", "search", "rewrite", "retrieval"),
        why_tradeoffs=(
            "为什么法条/政企问答不能只靠 Prompt 写「不要编造法条」？软提示无法保证 100% 服从，必须在生成后做确定性的引用抽取与白名单核对。",
            "为什么巡察系统检索循环选择「确定性零-LLM 子查询派生 + SQL 通道与向量通道隔离」？避免多轮 LLM 改写引入飘移与延迟叠加，同时保证结构化统计题 100% 精确。",
            "为什么白名单需要做中文数字与阿拉伯数字归一（如「第三十七条」↔「第37条」）？否则模型合法改写格式会被白名单误杀。",
        ),
        code_flow_checklist=(
            "定位法条检索（关键词 + 向量 + Rerank）与 `citation_whitelist` 生成后拦截函数及正则归一化规则。",
            "定位离线检索循环的终止条件、每文档 Top-K 上限与去重合并逻辑。",
            "说清「0 命中卡片」时的 fail-closed 策略（拒答/提示依据不足，而非放任模型裸答）。",
        ),
        failure_modes=(
            "Embedding 模型切换或维度变更后，旧缓存仅按 `COUNT(*)` 失效导致静默截断或余弦相似度失真。",
            "负缓存与 fail-closed 叠加：一次上游模型抖动把合法查询写入负缓存导致后续永久无气泡。",
            "审核驳回/废止法条后，60s 检索缓存未主动失效导致已废止条款继续被下发。",
        ),
        fundamentals=(
            "Bi-Encoder（召回快、可预计算向量）与 Cross-Encoder（交互打分准但慢）的工程配合。",
            "查询改写（Query Rewrite / HyDE / 槽位抽取）的收益与延迟代价。",
            "生成后校验（Post-generation Verification / Guardrails）如何与拒答/降级交互。",
        ),
        drill_questions=(
            "【第1轮】你的法条引用白名单是怎么校验模型输出没有编造条号的？遇到「第37条」和「第三十七条」不一致怎么处理？",
            "【第2轮】如果向量检索和 Rerank 服务临时超时，你是选择 fail-open 退回关键词还是 fail-closed 拒答？为什么？",
            "【第3轮】巡察项目里为什么把 A 组 SQL 通道和向量检索循环严格隔离？如果混合查询既要统计数量又要引原文怎么路由？",
        ),
        red_line="明确区分哪些防幻觉已代码落地（引用白名单、数字归一），哪些仍属后续规划（如接入国家法规库实时效力同步、NER 自动脱敏）。",
    ),
    KnowledgeTopic(
        topic_id="async-backend-fastapi-queue",
        title="FastAPI 异步后端、Redis/RQ 队列与 SQLite/PG 并发锁",
        category="后端与系统工程",
        triggers=("fastapi", "sqlalchemy", "redis", "rq", "异步", "队列", "sqlite", "minio", "并发", "p95", "压测", "锁"),
        code_search_terms=("fastapi", "router", "queue", "worker", "redis", "sqlite", "lock", "session", "minio", "health", "ready"),
        why_tradeoffs=(
            "为什么文档解析/OCR 必须走异步任务队列（inline / Redis+RQ 可切换）？HTTP 长连接超时、Worker 崩溃需重试、本地开发与生产部署需无缝切换。",
            "为什么 SQLite 在高并发下容易报 `database is locked` 或事务嵌套异常？单写锁模型 + 多线程/协程复用连接缺乏统一加锁和 WAL 配置。",
            "为什么把 `/health`（存活）和 `/ready`（依赖就绪：DB/Redis/MinIO/上游模型）分开？避免容器刚启动或下游挂掉时网关误判就绪并打入流量。",
        ),
        code_flow_checklist=(
            "指出核心 FastAPI 路由注册入口、中间件链（鉴权/CORS/异常拦截）和数据库会话生命周期。",
            "指出 `SaleAssistant` 修复并发 turn 事务嵌套时连接包装层的加锁点与批量查询优化点。",
            "指出异步任务状态机流转（pending → running → succeeded/failed）和失败步骤日志定位方式。",
        ),
        failure_modes=(
            "在 `async def` 路由中直接调用同步阻塞 IO（如 `requests.get` / 同步 OCR / CPU 密集 PDF 解析）卡死整个 Uvicorn 事件循环。",
            "200 并发只读正常，但 6 并发写/LLM 链路时上游排队导致请求堆积，若无超时和背压会拖垮连接池。",
            "计划内重启时正在执行的 in-flight 任务状态卡死在 `running`（需要启动巡检恢复或幂等重试）。",
        ),
        fundamentals=(
            "FastAPI `async def`（事件循环）vs `def`（AnyIO 线程池）的执行模型差异。",
            "SQLite WAL 模式、`busy_timeout`、连接池隔离与迁移到 PostgreSQL 的注意点。",
            "幂等性设计（Idempotency Key / 唯一约束 / 重建派生数据）与背压/超时控制。",
        ),
        drill_questions=(
            "【第1轮】FastAPI 里什么时候写 `async def`，什么时候写普通 `def`？你们调同步 PDF/OCR 库时有没有阻塞事件循环？",
            "【第2轮】你在 SaleAssistant 修过「并发 turn 事务嵌套」和连接层加锁，具体是什么并发场景触发的？为什么不是直接切 PG？",
            "【第3轮】你们做 30 秒 1,143 次混合请求压测和计划内重启 5.65 秒恢复，怎么验证重启期间数据不丢、状态不悬空？",
        ),
        red_line="实事求是说明测试服 200 并发是只读接口，6 路并发接待时 18–39s 的耗时瓶颈在上游 LLM 排队而非单机吞吐。",
    ),
    KnowledgeTopic(
        topic_id="multi-tenant-rbac-security",
        title="多租户数据隔离、RBAC 权限矩阵与生产安全加固",
        category="安全与多租户架构",
        triggers=("多租户", "权限", "rbac", "安全补丁", "未授权", "idor", "鉴权", "nginx", "令牌", "越权", "隔离", "角色"),
        code_search_terms=("auth", "perm", "role", "tenant", "org_id", "token", "middleware", "scope", "nginx", "security", "audit"),
        why_tradeoffs=(
            "为什么多租户隔离不能只靠前端隐藏菜单或路由传 `org_id`？客户端参数可篡改，必须由服务端从登录态 Token 派生租户范围并在每条 SQL/KB 查询强绑定。",
            "为什么 Rag3 安全热补丁采用「管理端 Nginx 注入 Admin Token + 用户台 Scope 中间件」？在不改旧前端大版本、零停机回归的前提下先立即封堵公网未授权暴露面，同时如实暴露内网管理端口残余风险。",
            "为什么演示模式（Demo Mode）必须在 API Client 与服务端统一做只读拦截（403）？防止销售演示时误写生产/判例库。",
        ),
        code_flow_checklist=(
            "定位鉴权中间件与 `org_id`/部门范围过滤在路由与 Service 层的强制校验点。",
            "定位 Rag3 安全热补丁的 401 拦截规则、Nginx 注入头位置以及一键回滚脚本逻辑。",
            "指出你在 6 角色权限矩阵（111 项用例）中修掉的两个越权/越界具体路径。",
        ),
        failure_modes=(
            "IDOR 越权：接口校验了已登录（401 通过），但未校验资源 `org_id` 归属当前用户（漏 403）。",
            "商品抽取/缓存 Key 未带 `org_id` 维度，导致跨机构同名商品互相覆盖污染。",
            "容器 `--force-recreate` 重建后通过 `docker cp` 注入的 Nginx 配置丢失导致管理端 401（你已在残余风险中识别！）。",
        ),
        fundamentals=(
            "认证（Authentication，你是谁）vs 授权（Authorization，你能看/改什么）以及 RBAC vs ABAC。",
            "JWT/Session Token 安全边界、Nginx 反向代理剥离客户端伪造内部头（防 Header Spoofing）的重要性。",
            "IDOR、SSRF、路径穿越（Path Traversal）、XSS 的最小防线。",
        ),
        drill_questions=(
            "【第1轮】你给 Rag2 上安全热补丁封堵公网 `/api/documents` 未授权访问，为什么当时选择 Nginx 注入管理 Token？如果外部请求自己伪造这个 Header 怎么防？",
            "【第2轮】在 SaleAssistant 多租户改造里，你们怎么做到 6 个角色 111 项权限测试全过？如果一个门店经理改请求里的 `org_id` 或 `session_id` 会怎样？",
            "【第3轮】你报告里主动写了「内网管理端端口仍是残余风险」，如果是你做下一期彻底整改，架构上怎么收口？",
        ),
        red_line="绝不掩盖残余风险（如管理端内网端口未接 SSO、热补丁容器重建需重注入），主动讲清临时止血与长期治理的区别是巨大加分项。",
    ),
    KnowledgeTopic(
        topic_id="ai-quality-audit-anti-fake",
        title="AI 系统质量审计：消除「规则冒充模型」与「假成功空壳」",
        category="AI工程治理（核心差异化优势）",
        triggers=("rule_only", "placeholder", "空壳", "质量审计", "8 域", "8域", "严重功能错误", "去美业", "降级", "门禁", "冒充"),
        code_search_terms=("rule_based", "fallback", "mock", "placeholder", "score_quality", "eval", "audit", "structured", "fail_closed"),
        why_tradeoffs=(
            "为什么 AI 项目里最危险的不是「直接报错 500」，而是「静默降级为正则/Mock 并对外宣称 AI 成功」？它会持续污染业务指标（如能力雷达均分、风险报警、假连通探针）。",
            "为什么要把「模型可用主路径」与「规则兜底路径」显式打标（`source=llm|rule`）并隔离出绩效排名？保证业务连续性与数据真实性不互相欺骗。",
            "为什么引入只读多域复测代理？防止“修 Bug 的人/AI 自己给自己打 100 分”带来的虚假闭环。",
        ),
        code_flow_checklist=(
            "能举出 3 个你亲手抓出来的典型 `rule_only` / `placeholder` 案例及修复代码位置（如：连通性 4xx 判 ok、空声纹随机生成 512 维向量、法律系统提示词混入美业面诊话术、规则兜底分混入语义均分）。",
            "能说清 `structured.complete_json` 统一结构化解析 + Schema 校验 + 重试机制替代手写正则截取的过程。",
        ),
        failure_modes=(
            "模型优先改造后引发「LLM 调用放大」（单轮对话触发 7–8 次模型调用，拖慢端到端延迟）。",
            "测试 fixture 固化了旧口径导致前端 smoke 全绿但真实后端契约已回归。",
            "AI 编写修复提交时只改了测试或文档声称已修，但实际路由未改（必须靠只读复测揭穿）。",
        ),
        fundamentals=(
            "Fail-open vs Fail-closed 设计原则在 AI 业务场景中的取舍。",
            "LLM 结构化输出（JSON Schema / Function Calling / Pydantic 校验重试）与离线评测集设计。",
            "如何评估 AI 辅助编程产出的代码质量（契约测试、路由鉴权矩阵、行为 E2E 而非源码 grep 测试）。",
        ),
        drill_questions=(
            "【第1轮】你说在 SaleAssistant 里清理了 67 条 rule_only 和 12 条 placeholder，举两个最隐蔽的例子，当初是怎么发现的？",
            "【第2轮】把规则全换成 LLM 后，单轮延迟和模型调用次数变多了（单轮 7-8 次调用），你怎么在效果、成本和响应速度间做权衡？",
            "【第3轮】你大量借助 Codex/Claude/DHS 开发，面试官问「如果代码主要是 AI 写的，你的核心不可替代价值是什么」，你准备怎么答？",
        ),
        red_line="坦诚自己借助 AI 提效编码，把核心优势锚定在「需求拆解、架构边界、发现假实现/真瓶颈的工程直觉、以及多维验收闭环」。",
    ),
    KnowledgeTopic(
        topic_id="agent-workflow-dify-mcp",
        title="Multi-Agent 编排、Dify 代码编译式 DSL 与 MCP/A2A 协议",
        category="Agent与开发者工具链",
        triggers=("dify", "chatflow", "dsl", "agent", "multi-agent", "mcp", "a2a", "langgraph", "状态机", "openclaw", "planning factory", "模型路由"),
        code_search_terms=("chatflow", "workflow", "build_chatflows", "dsl", "mcp", "jsonrpc", "router", "state", "agent", "orchestr"),
        why_tradeoffs=(
            "为什么在 `dify-docx-agents` 和巡察项目里用 Python 脚本编译生成 Dify YAML，而不是在 Dify UI 里手拖？手拖不可 diff、不可代码评审、多环境离线同步极易漏改节点。",
            "为什么把公文大模型的对话/预览（Dify Chatflow）与 DOCX 原生排版批注（FastAPI 服务）解耦？LLM 擅长语义修改，确定性排版/红头格式/黄色批注必须由代码精确控制。",
            "为什么 `lan-file-bridge` 选择本地 stdio MCP 适配器转发到局域网 HTTP，而不是直接暴露公网写权限？贴合 Codex/Claude 本地 MCP 形态、零三方依赖且严格限制只读。",
        ),
        code_flow_checklist=(
            "指出 `build_chatflows.py` 如何编译/注入节点和 Prompt，以及 DOCX 服务原件缓存与双稿输出接口。",
            "指出 `mcp_remote.py` 的 JSON-RPC 2.0 `initialize` / `tools/list` / `tools/call` 处理循环。",
            "指出 `Planning Factory` 7 阶段状态机的退出条件、失败回退与 `ModelHub + LLMRouter` 路由策略。",
        ),
        failure_modes=(
            "Dify 跨版本导入 DSL 时附件输出类型声明不兼容或变量作用域校验失败。",
            "Agent 无限循环重试消耗大量 Token（必须在状态机加有界步数/预算护栏与早停条件）。",
            "MCP stdio 协议中把普通 `print()` 日志打到 `stdout` 破坏 JSON-RPC 帧解析（日志必须走 `stderr`）。",
        ),
        fundamentals=(
            "Workflow（确定性 DAG/状态机）vs Autonomous Agent（ReAct/工具循环）的适用边界。",
            "MCP（Model Context Protocol）架构：Host / Client / Server，stdio vs SSE/Streamable HTTP 传输机制。",
            "多模型路由策略（按阶段复杂度/成本/延迟选型 + 降级链 + 熔断）。",
        ),
        drill_questions=(
            "【第1轮】为什么你宁愿写 `build_chatflows.py` 编译 Dify YAML 也不在界面上拖？团队协作和离线升级时差在哪？",
            "【第2轮】MCP 的 stdio 传输底层是怎么跟 Codex/Claude 通信的？如果工具返回大文件（比如 50MB 压缩包）为什么不能直接塞进 MCP 返回值？",
            "【第3轮】什么时候该用确定性状态机工作流，什么时候该用自主规划 Agent？结合你的 Planning Factory 和 OpenClaw 项目举例。",
        ),
        red_line="明确区分「Dify 应用编排」与「底层自研 Agent 引擎」的边界，不把拖拽工作流包装成从零手写推理框架。",
    ),
    KnowledgeTopic(
        topic_id="ascend-910b-llm-ocr-bench",
        title="昇腾 910B 国产算力压测、LLM 推理指标与离线交付",
        category="国产化算力与离线部署",
        triggers=("910b", "昇腾", "npu", "ttft", "tpot", "prefill", "decode", "vllm", "paddleocr", "arm64", "麒麟", "离线"),
        code_search_terms=("bench_llm", "bench_ocr", "ttft", "tpot", "npu", "stream", "prefill", "layout-parsing", "jsonl", "sha256"),
        why_tradeoffs=(
            "为什么要自己写轻量无网离线压测工具而不是直接拿开源压测框架？政企 910B 内网无互联网、依赖受限，且需要同时兼容 NVIDIA (`nvidia-smi`) 与昇腾 (`npu-smi`) 显存/HBM 采样。",
            "为什么长上下文（32K/64K/128K）下 Prefill 和 Decode 必须分开测？Prefill 是算力密集型（决定 TTFT 首字等待），Decode 是显存带宽密集型（决定流式吐字速度 TPOT）。",
            "为什么 `ocr-delivery-service` 坚持每页生成 SHA-256 与 `raw_receipt_file` 回源？政企/司法文档验收要求「结果可审计、错漏可追溯到原始物理页和原始引擎回执」。",
        ),
        code_flow_checklist=(
            "指出 `bench_llm.py` 里流式 SSE 解析如何读取真实 `usage.completion_tokens` 而不是按 chunk 数量硬算 TPOT。",
            "指出并发压测（1→4→10）与 256K→128K 降级探测的控制逻辑。",
            "指出 `ocr-delivery-service` 处理 PDF/多帧图/Excel 并生成 `逐页文字与回源.jsonl` + `manifest.json` 的主流程。",
        ),
        failure_modes=(
            "SSE 单个 chunk 包含多个 token（如平均 2.46 token/片），误把分片间隔当 TPOT 会把真实 decode 速度低估 2 倍以上。",
            "1→4→10 并发总吞吐不涨、墙钟线性放大 8 倍（典型指向 `max-num-seqs`/网关队列/KV Cache 显存不足导致请求串行）。",
            "多页 PDF 一次送入 PaddleOCR-VL 导致显存峰值飙升返回 HTTP 500（需拆页隔离与限流）。",
        ),
        fundamentals=(
            "LLM 推理两阶段：Prefill（Compute-bound）vs Decode（Memory-bandwidth-bound）及 KV Cache 显存占用估算。",
            "核心指标定义：TTFT、TPOT、ITL、End-to-End Throughput、Continuous Batching 与 Tensor Parallelism（TP=4 跨 4 张 NPU）。",
            "纯内网 ARM64/x86 跨架构镜像构建（`docker buildx` / 离线 tar 包 / SHA-256 校验 / 回滚包）。",
        ),
        drill_questions=(
            "【第1轮】解释一下 TTFT、TPOT 和 Prefill 速度的区别；你在 910B 上是怎么发现旧脚本把 decode 速度算错的？",
            "【第2轮】实测 Qwen3.8-27B 在 4 卡 TP 上 1→4→10 并发总吞吐几乎不变，你会重点查 vLLM 和部署层的哪几个参数？",
            "【第3轮】在完全无互联网的政务内网交付 Docker 服务（含 ARM64 麒麟），你怎么提前在开发机规避架构不匹配和依赖缺失？",
        ),
        red_line="明确你是做「模型服务压测、瓶颈诊断、应用层交付与降级方案」，不是做昇腾 CANN 底层算子开发或模型训练。",
    ),
    KnowledgeTopic(
        topic_id="devtools-security-static-analysis",
        title="跨平台系统编程、路径安全边界与 Python AST 静态分析",
        category="开发者工具链与底层基础",
        triggers=("lan-ai-bridge", "lan-file-bridge", "agent-explain", "标准库", "realpath", "junction", "unc", "ads", "ast", "重复代码", "竞态", "xss"),
        code_search_terms=("realpath", "junction", "symlink", "ast", "duplicate", "traversal", "normalize", "escape", "atomic", "transcript"),
        why_tradeoffs=(
            "为什么 `lan-ai-bridge` 坚持 Python 3.12+ 纯标准库零第三方依赖？跨 Windows/macOS 双机快速分发零 `pip` 冲突，在内网/客户机上拷贝即用。",
            "为什么路径安全校验必须同时检查「原始路径词法」和「`realpath` 解析后真实路径」，且禁止递归符号链接/Windows junction？防止通过 symlink/junction/UNC/NTFS ADS (`file.txt:stream`) 逃逸出授权目录。",
            "为什么本地 Web UI 必须把源码/会话内容按纯文本转义且默认一层每组 8 项分页？防止恶意项目源码触发本地 XSS，以及在万级文件大仓中压垮浏览器 DOM。",
        ),
        code_flow_checklist=(
            "指出 `plugins/lan-file-bridge/server.py` 的路径白名单校验、敏感名过滤和分块临时文件原子发布（失败不留半文件）逻辑。",
            "指出 `plugins/agent-explain-tui/project_audit.py` 的 Python AST 规范化（`_Normalize` 局部变量重命名保留外部调用）与重复候选检测原理。",
            "指出 `conversation_index.py` 如何增量读取大 JSONL 会话文件（不重读未变更字节）以及跨平台路径归一（`/var` vs `/private/var`、Windows 盘符）。",
        ),
        failure_modes=(
            "TOCTOU 与原子写入竞态：macOS 并发启动服务时进程 A 读到进程 B 尚未写完的半截状态 JSON（需临时文件写完后 `os.replace` 原子替换）。",
            "Windows 路径陷阱：盘符大小写、8.3 短路径、反斜杠、UNC 路径（`\\\\server\\share`）和 NTFS Alternate Data Streams。",
            "本地 HTTP 服务未校验 `Host`/`Origin` 可能被恶意网页通过 DNS Rebinding 访问本机接口。",
        ),
        fundamentals=(
            "Python `ast` 模块（AST 解析 vs 正则词法分析的边界：静态分析不能替代动态运行时追踪）。",
            "文件系统原子替换（`write temp -> fsync/close -> os.replace`）与跨平台路径规范化。",
            "流式传输（Chunked Streaming + SHA-256 校验）与内存上限控制。",
        ),
        drill_questions=(
            "【第1轮】`lan-file-bridge` 是怎么防止路径穿越的？除了 `..`，在 Windows 上还要防哪些绕过（UNC/ADS/junction）？",
            "【第2轮】`agent-explain-tui` 怎么检测「改了变量名的重复函数」但又不会把调用不同外部接口的函数误判成完全重复？",
            "【第3轮】你验证文档提到跨平台 CI 抓到了「macOS 并发启动读到未写完 JSON」的竞态，具体怎么定位和修的？",
        ),
        red_line="明确 `lan-ai-bridge` 的重复分析属于静态候选 + 人工/AI 复核（静态分析无法证明语义等价），不要夸大为全自动编译器级重构。",
    ),
    KnowledgeTopic(
        topic_id="voice-asr-tts-realtime",
        title="实时语音交互链路（ASR / TTS / VAD / 说话人分离）",
        category="多模态与实时交互",
        triggers=("asr", "tts", "声纹", "说话人", "语音", "vad", "录音", "实时接待", "whisper"),
        code_search_terms=("asr", "tts", "voice", "diarize", "speaker", "vad", "audio", "websocket", "turn"),
        why_tradeoffs=(
            "为什么把 ASR 网关、声纹说话人分离与业务 API 拆开？实时流式 WebSocket 音频帧吞吐高、状态长连接多，解耦便于独立扩缩容和切换上游语音引擎。",
            "为什么不能让 ASR 网关用关键词正则永久锁定说话人角色？一旦误判（比如客户复述销售的话），后续整场对话的画像和风控全会反掉，必须拆分「候选 vs 权威角色」。",
            "为什么在真实手机录音里需要「重复连续句保留」和「静音/噪声过滤」平衡？防止把客户连续说「好/对」误吞，也防止把空调噪音送进 LLM 产生幻觉气泡。",
        ),
        code_flow_checklist=(
            "指出客户端音频采集 → WebSocket → `asr-gateway` → 业务 API `turns` 落库 → 异步派生气泡/画像的完整时序。",
            "指出生产环境禁止 `mock` TTS 静默扣费的校验点以及 WebSocket 重连资源释放逻辑。",
        ),
        failure_modes=(
            "ASR 启动/停止竞态与重连失败时未关闭旧 WebSocket 导致连接泄漏。",
            "批转任务连接被意外关闭且 0 条 final 结果时被误标为 `done`（假成功）。",
            "TTS 上游密钥过期导致线上故障，需要后台动态配置与无感轮换机制。",
        ),
        fundamentals=(
            "WebSocket 全双工连接生命周期、心跳保活、断线重连与幂等 seq 编号。",
            "VAD（能量阈值 RMS vs Silero/WebRTC VAD）与 Diarization（声纹聚类）的基本概念。",
            "流式 ASR 的 `partial`（中间结果）与 `final`（定稿结果）处理差异。",
        ),
        drill_questions=(
            "【第1轮】手机端实时收音到页面弹出 AI 话术建议气泡，整条链路经过哪些服务和协议？延迟主要花在哪里？",
            "【第2轮】面对面接待时销售和客户同时说话，怎么区分谁是销售谁是客户？如果规则判错了怎么纠偏？",
            "【第3轮】如果网络抖动导致 WebSocket 断连重连，怎么避免同一段话重复入库或丢失？",
        ),
        red_line="明确 `SaleAssistant` 初始 ASR 网关底座是团队同事搭建，你负责的是接手后的稳定性修复、密钥轮换、角色权威拆分与全链路压测验收。",
    ),
    KnowledgeTopic(
        topic_id="frontend-crossplatform-e2e",
        title="全栈前后端分离、跨端打包（Tauri/Expo/Vue/React）与 E2E 测试",
        category="前端与跨端工程",
        triggers=("react", "vue", "typescript", "vite", "tauri", "expo", "playwright", "monorepo", "bff", "e2e", "真机", "ota"),
        code_search_terms=("vite", "tauri", "playwright", "spec", "bff", "component", "store", "ota", "semver", "mobile"),
        why_tradeoffs=(
            "为什么 `ai-novel-engineer` 和 `life-scribe` 要拆出 Node BFF 后端而不是前端直连模型 API？保护 API Key 不暴露在浏览器、统一持久化/限流与多 Provider 适配。",
            "为什么在 ExFAT 外置盘上构建 `life-scribe` 时使用 HFS+ `sparseimage` 稀疏镜像？ExFAT 不支持 pnpm 必需的符号链接和硬链接，用挂载镜像兼顾外置存储和 POSIX 文件系统能力。",
            "为什么 UI 回归必须用 Playwright 真实行为断言而不是 grep `.tsx` 源码字符串？源码存在某行代码不代表运行时真正渲染、请求成功且状态同步。",
        ),
        code_flow_checklist=(
            "指出 `dify_market_pc/src/rag2/` 新增分类+标签表单与后端只读字典接口的数据流和失败兜底行为。",
            "指出 `life-scribe` Monorepo 共享层与 Web/Expo/Tauri 三端构建入口，以及 `tests/e2e/v25.spec.ts` 验证的关键交互。",
            "指出 `SaleAssistant` OTA 版本比较如何统一收口为后端 `packaging.version` semver 口径。",
        ),
        failure_modes=(
            "切换账号后未取消在途异步请求（race condition），旧账号慢响应覆盖新账号行业文案。",
            "会话被后台删除后前端轮询未捕获 404 导致页面死循环报错。",
            "真机测试 DPR 缩放与系统弹窗拦截点击坐标导致 E2E 假失败。",
        ),
        fundamentals=(
            "前端竞态处理（AbortController / 请求序号丢弃过期响应）与状态隔离。",
            "BFF（Backend for Frontend）架构价值与 Monorepo 共享类型契约（`packages/shared`）。",
            "Semver 版本比较陷阱（字符串比较 `'1.10' < '1.9'`）与 Playwright 稳定等待策略。",
        ),
        drill_questions=(
            "【第1轮】在 `dify_market_pc` 这个 700 多次提交的存量 Vue3 项目里加「分类+标签」，你怎么保证零破坏且不引入旧页面回归？",
            "【第2轮】你在客户端修过「会话删除后停止轮询」和「跨账号行业状态竞态」，前端怎么正确取消或作废过期的异步请求？",
            "【第3轮】聊聊你在 `life-scribe` 做 Tauri 桌面端 + Expo + Playwright CI 时踩过哪些跨平台坑（比如 ExFAT 或 Windows smoke）？",
        ),
        red_line="清晰说明 `dify_market_pc` 全站不是你独立写的，你负责的是其中的知识库用户台模块集成与联调验证。",
    ),
    KnowledgeTopic(
        topic_id="aigc-visual-workflow-gateway",
        title="AIGC 视觉工作流（ComfyUI/LoRA）与多模态生成网关",
        category="AIGC视觉与多模态",
        triggers=("comfyui", "lora", "vto", "虚拟试穿", "商品图", "seedream", "kling", "runway", "seedance", "套图", "分块放大", "aigc"),
        code_search_terms=("prompt", "video", "image", "kling", "runway", "seedance", "seedream", "proxy", "upscale", "tryon"),
        why_tradeoffs=(
            "为什么设计 `TASK / CHANGES / UNCHANGED` 三段式提示词规范并给多参考图打角色标签？纯自然语言描述容易让图像模型改坏服装版型、颜色或人物身份，强约束保留项能显著降低返工。",
            "为什么把带文字的电商卖点图拆成「纯视觉生成 + 后期排版」？规避扩散模型中文渲染错字和乱码，保证商用交付稳定性。",
            "为什么 VTO 后端要包一层 Express 代理网关而不是前端直调 Kling/Runway/OpenRouter？统一密钥隔离、异常 JSON 容错、模型策略路由与防越权。",
        ),
        code_flow_checklist=(
            "指出 `vto` Express 代理路由里针对多视频供应商的状态轮询、异常响应容错与区域 fallback 逻辑。",
            "指出 2×2 分块放大与拼缝融合的前后端处理链路。",
        ),
        failure_modes=(
            "上游多模态聚合网关返回非标准 JSON 或 MIME 类型错误导致前端渲染崩溃（你已修过 Seedream MIME 探测与畸形 JSON 容错）。",
            "公共演示模式意外暴露共享 API Key 或未限制高成本视频模型导致费用失控。",
            "批量出图时参考图顺序错位导致服装材质漂移。",
        ),
        fundamentals=(
            "扩散模型条件控制基础（ControlNet / IP-Adapter / LoRA 权重与过拟合权衡 / Inpainting）。",
            "异步长任务（视频生成）的提交-轮询-回调状态机与幂等防重。",
            "图片预处理（压缩、WebP、尺寸/面积 Clamp）对多模态 API 成功率与成本的影响。",
        ),
        drill_questions=(
            "【第1轮】你交付过 10,000+ 电商服饰图，最难控的是商品版型、花色和细节不走样，你在 ComfyUI/LoRA 和 Prompt 上具体怎么做一致性控制？",
            "【第2轮】VTO 接入了多家图像和视频模型供应商，不同厂商的异步任务状态码和返回格式千差万别，你的代理网关怎么抽象和容错？",
            "【第3轮】VTO 最初原型是别人搭的，你在分支上做了 28/29 次提交，你最核心的工程改造是哪三块？",
        ),
        red_line="明确说明 VTO 是基于初始原型分支主导二开工程化；商业出图 10,000+ 强调 SOP 与工具化交付价值。",
    ),
)

TOPIC_BY_ID: dict[str, KnowledgeTopic] = {t.topic_id: t for t in TOPICS}


def detect_topics(text: str) -> list[str]:
    """Return ordered list of matching topic_ids triggered by the text."""
    low = text.lower()
    matched: list[str] = []
    for topic in TOPICS:
        for kw in topic.triggers:
            if kw.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
                    matched.append(topic.topic_id)
                    break
            else:
                if kw in low:
                    matched.append(topic.topic_id)
                    break
    return matched
