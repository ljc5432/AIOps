# Stage 4 知识库与智能诊断（M5、M6）- Product Requirements Document

## Overview
- **Summary**: 新增 M5（故障知识库与 RAG）和 M6（LangGraph 智能诊断）。在已完成的 M3 异常检测、M4 异常关联与根因候选基础上，整合语义知识检索与受控运行证据，生成**带证据引用和不确定性说明的结构化诊断报告**，并经平台统一任务生命周期持久化与展示。
- **Purpose**: 把 M4 的「根因候选」升级为可解释的「诊断结论」，为运维提供辅助决策依据。首期只辅助、不替代人工，不做自动修复。
- **Target Users**: 平台运维/开发人员，通过前端只读页或 API 查看诊断报告；平台自身以诊断报告作为业务链路终点产物。

## Goals
- 故障知识文档可导入、解析、切分、向量化并存入 Qdrant，**来源可追溯**。
- 提供语义检索接口，返回相关知识片段 + 相似度分数 + 来源引用。
- 建立 LangGraph **单一主诊断流程**，配受控工具集（检测结果 / 关联候选 / 指标 / 拓扑 / 知识检索；日志、trace 在数据缺失时返回「不可用」，绝不伪造）。
- 生成结构化诊断报告：明确区分**事实 / 推断 / 待确认 / 证据不足**，所有结论带可追溯引用。
- 诊断记录持久化（任务生命周期、工具调用记录、报告），可经 API 与前端查询。
- 沿用平台 `TaskRun` / Celery 模式，从关联运行（`correlation_run_id`）触发。
- **可离线测试**：M6 图逻辑用 mock LLM 验证，M5 检索用本地 embedding 真实可测，不依赖真实 DeepSeek key 与外网。

## Non-Goals
- 不建设多 Agent 自主协作、长期记忆、自动化修复执行。
- 不建设复杂知识图谱，不自动生成故障因果关系。
- 不引入 Neo4j 等新基础设施（Qdrant 是 Stage 4 唯一新增基础设施）。
- 不保证诊断结论等于真实根因（与 M4 一致：区分候选与真实根因，不虚构验证）。
- 不伪造 logs / traces 证据：`core_scenario` 无此类数据时，对应工具返回「不可用」，报告不得出现编造的日志/trace 内容。
- 不修改 M1–M4 的表结构与业务逻辑（仅新增依赖与配置，不回归）。
- 首期不做报告文件导出（留待 Stage 5 系统集成）。

## Background & Context
- 蓝图依据：[2-5 Stage 4 定义](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md#L161-L184)、[2-3 M5/M6 模块定义](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-3核心功能模块与开发任务分配.md#L190-L280)、[2-1 技术选型](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-1总体技术架构与技术选型.md#L68-L90)（Qdrant + LangGraph）、[2-4 模块接口契约](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-4模块接口与系统业务流程.md#L41-L67)。
- 已完成上游：`DetectionRun`/`DetectionResult`、`CorrelationRun`/`AnomalyEvent`/`RootCauseCandidate`、`GraphSnapshot`、`EntityMapping` 均可查询，作为 M6 输入。
- 平台预留已就位：[enums.py](file:///d:/code/medium/AIOps/backend/aiops_platform/core/enums.py) 已定义 `KNOWLEDGE_PROCESSING`/`KNOWLEDGE_RETRIEVAL`/`DIAGNOSIS`/`REPORT_GENERATION` 与 `INSUFFICIENT_EVIDENCE`/`NO_RELEVANT_KNOWLEDGE`；[modules/knowledge](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/__init__.py) 与 [modules/diagnosis](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/__init__.py) 已有空占位包。
- 现状缺口：`requirements.txt` 不含 langgraph/qdrant/torch；`deploy/docker-compose.yml` 无 Qdrant 服务；[config.py](file:///d:/code/medium/AIOps/backend/aiops_platform/config.py) 无 LLM/Qdrant/embedding 配置 → Stage 4 需补齐。
- 已确认决策（用户）：chat LLM = **DeepSeek**（OpenAI 兼容，环境变量配置）；embedding = **本地 sentence-transformers**（`BAAI/bge-small-zh-v1.5`）；测试用 **mock LLM**；知识语料用**合成示例文档**；Qdrant 加入 docker-compose；诊断沿用 **API + Celery** 模式。
- 环境事实：当前开发环境可直连 DeepSeek / 智谱 / 通义 / OpenAI（HTTPS 可达），本地 embedding 权重需一次性下载缓存。

## Functional Requirements
- **FR-1 知识文档管理**：支持导入故障知识文档（首期 `.md`/`.txt`），保存文档元信息（`doc_id`、标题、来源、创建时间）到 MySQL。
- **FR-2 文档解析与切分**：提取纯文本，按可配置策略切分（chunk size / overlap），每片保留 `doc_id` + `chunk_index` 来源引用。
- **FR-3 向量化与存储**：用本地 embedding 模型生成向量，写入 Qdrant collection，payload 含 `doc_id`/`chunk_index`/`text`/`source`。
- **FR-4 语义检索**：给定查询文本，返回 top-k 相关片段（`text`/`score`/`doc_id`/`source`）。
- **FR-5 知识更新**：文档删除时同步清除 Qdrant 中该文档全部 chunk，索引与元数据一致。
- **FR-6 LangGraph 诊断主流程**：单一主图 —— 接收 `correlation_run_id` → 构建诊断上下文（异常事件 + 根因候选）→ 检索相关知识 → 形成初步假设 → 调用工具收集证据 → 验证/调整假设 → 生成结构化报告 → 持久化。
- **FR-7 诊断工具集**：受控工具 `get_detection_results`、`get_correlation_candidates`、`get_metrics`、`get_topology`、`search_knowledge`；`get_logs`/`get_traces` 在数据缺失时返回「不可用」标记，不抛错、不伪造。
- **FR-8 结构化诊断报告**：报告含 ① 异常现象 ② 候选根因（排名/分数）③ 支持证据（每条带引用：来源类型 + 引用标识）④ 推断过程 ⑤ 不确定性说明 ⑥ 待确认事项；显式区分事实/推断/证据不足。
- **FR-9 LLM 行为约束**：LLM 不得凭空补充运行数据；未验证的推断不得表述为确定结论；报告中每条引用必须可追溯到工具返回或知识片段。
- **FR-10 诊断记录持久化**：新增 `DiagnosisRun` 模型（任务关联、`correlation_run_id`、报告 JSON、状态、工具调用记录），走 `TaskRun` 生命周期。
- **FR-11 API**：`POST /api/diagnosis/runs`（触发，返回 `task_id`）、`GET /api/diagnosis/runs`（列表）、`GET /api/diagnosis/runs/{id}`（报告详情）；知识侧 `POST /api/knowledge/documents`（导入）、`GET /api/knowledge/search?q=`（检索，供诊断调用也可独立调试）、`DELETE /api/knowledge/documents/{id}`（删除）。
- **FR-12 前端只读页**：新增 `/diagnosis` 页 —— 诊断运行列表 + 选中运行的结构化报告展示，复用全局样式基线。
- **FR-13 可测试性**：提供可注入的 LLM 客户端接口与 mock 实现，使 M6 图逻辑可在无网络/无 key 下单测；M5 用本地 embedding 真实验证检索质量。

## Non-Functional Requirements
- **NFR-1 确定性可测**：mock LLM 下图结构与工具调用顺序可复现。
- **NFR-2 配置外置**：LLM / Qdrant / embedding 全部走环境变量，代码不硬编码密钥；`.env.example` 同步更新。
- **NFR-3 隔离**：不 `import thesis-code`；业务代码不读写 `docs/.../expected/`（同 Stage 3 约束）。
- **NFR-4 不回归**：M1–M4 全量 pytest 仍绿；新增诊断测试全绿；`npm run build` 通过。
- **NFR-5 来源可追溯**：每个知识片段、每条报告证据都带来源引用。
- **NFR-6 优雅降级**：空知识库时检索返回空且诊断标注 `NO_RELEVANT_KNOWLEDGE`；无 DeepSeek key 时流程仍可用 mock 跑通（测试场景）。
- **NFR-7 范围控制**：单一流水线、受控工具集、无多 Agent（符合 2-1.5 / 2-5 首期约束）。

## Constraints
- **Technical**: 必须使用 Qdrant（蓝图选定）+ LangGraph（蓝图选定）；embedding 用本地 sentence-transformers；chat LLM 走 OpenAI 兼容客户端（DeepSeek）；沿用 FastAPI + SQLAlchemy 2.x + Celery + Vue3。
- **Business**: 不伪造证据；诊断结论必须标注不确定性；不做自动修复。
- **Dependencies**: 输入依赖 M3 `DetectionResult`、M4 `RootCauseCandidate`/`AnomalyEvent`、M2 `GraphSnapshot`/`EntityMapping`；新增依赖 `qdrant-client`、`langgraph`、`sentence-transformers`（含 torch）、`openai`（兼容客户端）、`langchain-core`/`langchain-text-splitters`（切分）。新增 Qdrant 容器服务。

## Assumptions
- 用户在 `.env` 配置 DeepSeek `LLM_API_KEY` 用于 live/演示；测试用 mock LLM，不阻塞、不消耗 key。
- 合成示例知识语料（围绕演示场景的微服务故障手册）足以演示检索与诊断，后续可替换为真实文档。
- `core_scenario` 仅含 metrics + topology，无 logs/traces → 对应工具返回「不可用」。
- Qdrant 在开发环境经 docker 本地可达，生产经 compose 部署。
- 本地 embedding 权重（`BAAI/bge-small-zh-v1.5`）需一次性下载缓存到本地；若运行环境无外网，需预先离线放置模型权重并通过环境变量指向本地路径。

## Acceptance Criteria

### AC-1: 知识文档导入与向量化落库
- **Type**: `rule`
- **Given**: 一份有效 `.md` 知识文档
- **When**: 调用 `POST /api/knowledge/documents` 导入
- **Then**: MySQL 写入一条文档记录（含 `doc_id`、标题、来源），Qdrant 对应 collection 中存在该文档的 ≥1 个向量点，每个点 payload 含 `doc_id`/`chunk_index`/`text`/`source`
- **Pass Condition**: DB 记录与 Qdrant 点均可回读且来源引用完整
- **Evidence**: 后端测试（导入后查 DB + 查 Qdrant）

### AC-2: 语义检索相关性
- **Type**: `rule`
- **Given**: 已导入围绕演示场景的合成知识语料（含「数据库连接池耗尽」「订单服务超时」等主题）
- **When**: 用自然语言查询检索（如「数据库连接打满怎么办」）
- **Then**: 返回 top-k 片段，含 `text`/`score`/`doc_id`/`source`，且 top 结果与查询语义相关（命中对应主题文档）
- **Pass Condition**: 查询命中正确主题文档的片段，分数 > 无关片段
- **Evidence**: 后端测试（合成语料 + 断言 top 结果 doc）

### AC-3: 知识删除的索引一致性
- **Type**: `rule`
- **Given**: 已导入文档 D
- **When**: 调用 `DELETE /api/knowledge/documents/{D.doc_id}`
- **Then**: DB 文档记录删除，Qdrant 中 D 的全部 chunk 被清除，再次检索不再返回 D 的片段
- **Pass Condition**: 删除后检索结果不含 D
- **Evidence**: 后端测试

### AC-4: 空知识库优雅降级
- **Type**: `rule`
- **Given**: Qdrant collection 为空
- **When**: 执行检索或触发诊断
- **Then**: 检索返回空列表不抛错；诊断报告标注 `NO_RELEVANT_KNOWLEDGE`（或等价标识），流程不中断
- **Pass Condition**: 不抛异常，报告含无知识标识
- **Evidence**: 后端测试

### AC-5: 诊断任务触发与生命周期
- **Type**: `rule`
- **Given**: 一个已完成的 `correlation_run_id`（含候选）
- **When**: `POST /api/diagnosis/runs` 携带该 id（eager 执行）
- **Then**: 创建 `task_type=DIAGNOSIS` 的 `TaskRun`，产生 `TaskEvent` 链（PENDING→QUEUED→RUNNING→SUCCEEDED），返回 `task_id`
- **Pass Condition**: 任务类型正确且到达 SUCCEEDED
- **Evidence**: 后端测试（eager dispatch + 断言事件链）

### AC-6: 诊断报告持久化
- **Type**: `rule`
- **Given**: AC-5 完成
- **When**: 查询 `GET /api/diagnosis/runs/{diagnosis_run_id}`
- **Then**: 返回 `DiagnosisRun`，关联到输入 `correlation_run_id`，含结构化报告 JSON 与工具调用记录
- **Pass Condition**: 报告字段齐全且关联正确
- **Evidence**: 后端测试

### AC-7: 报告结构完整性
- **Type**: `rule`
- **Given**: 一份生成的诊断报告
- **When**: 校验报告 JSON
- **Then**: 包含 ① 异常现象 ② 候选根因（含排名/分数）③ 证据列表（每条含 `ref_type` + `ref_id`）④ 推断过程 ⑤ 不确定性说明 ⑥ 待确认事项
- **Pass Condition**: 六类字段均存在且非空（无证据项时对应为空列表并标注）
- **Evidence**: 后端测试（mock LLM 产出报告后断言结构）

### AC-8: 报告引用可追溯
- **Type**: `rule`
- **Given**: 一份诊断报告
- **When**: 逐条校验其证据引用
- **Then**: 引用的知识 `doc_id` 在知识库存在；引用的检测/关联结果对应真实记录；无悬空引用
- **Pass Condition**: 所有引用均可解析到真实来源
- **Evidence**: 后端测试

### AC-9: 缺失数据不伪造
- **Type**: `rule`
- **Given**: `core_scenario`（无 logs/traces）
- **When**: 诊断流程调用 `get_logs`/`get_traces` 工具
- **Then**: 工具返回「不可用」标记且不抛错；最终报告不含任何编造的日志/trace 文本
- **Pass Condition**: 工具返回 unavailable，报告无伪造内容
- **Evidence**: 后端测试（断言工具返回 + 报告内容 grep）

### AC-10: LLM 不凭空补充数据
- **Type**: `rule`
- **Given**: mock LLM + 受控工具返回的固定证据集
- **When**: 生成诊断报告
- **Then**: 报告「事实」部分仅包含工具/知识返回过的实体与数值，不含工具未提供的实体名或指标值
- **Pass Condition**: 报告事实集合 ⊆ 工具返回集合
- **Evidence**: 后端测试（对比工具返回与报告事实）

### AC-11: 代码隔离
- **Type**: `rule`
- **Given**: 全仓代码
- **When**: grep 检查
- **Then**: `backend/aiops_platform` 无 `thesis-code`/`thesis_code` 导入；无 `expected/` 路径字面量（业务代码不读写真值目录）
- **Pass Condition**: grep 无匹配
- **Evidence**: grep 命令输出

### AC-12: 无回归 + 构建通过
- **Type**: `rule`
- **Given**: Stage 4 实现完成
- **When**: 运行后端全量 pytest 与前端 `npm run build`
- **Then**: M1–M4 既有测试全绿，新增 M5/M6 测试全绿，`npm run build`（含 vue-tsc）exit 0
- **Pass Condition**: 全部通过
- **Evidence**: 命令输出

### AC-13: 配置外置
- **Type**: `rule`
- **Given**: 代码与 `.env.example`
- **When**: 检查配置项
- **Then**: LLM base_url / api_key / model、embedding 模型路径、Qdrant 地址均来自环境变量；`.env.example` 含对应项；代码无硬编码密钥
- **Pass Condition**: 配置项齐全且外置
- **Evidence**: 代码审查 + `.env.example` 内容

### AC-14: 报告可解释性与结构质量（rubric）
- **Type**: `rubric`
- **Dimension**: 诊断报告是否清晰区分事实/推断/不确定性，引用是否可读、无矛盾
- **Scale**: 1-5
- **Anchors**: 1 = 报告混淆事实与推断、引用缺失或矛盾；3 = 基本区分事实/推断，引用基本完整但有少量模糊；5 = 事实/推断/不确定性清晰分层，每条结论有明确引用且无矛盾
- **Pass Threshold**: >= 3
- **Evidence**: 独立评审抽检 ≥2 份生成报告（mock + 若可用则 live）

### AC-15: 平台一致性（rubric）
- **Type**: `rubric`
- **Dimension**: 诊断模块是否与平台既有模式一致（TaskRun 生命周期、API 202+轮询、前端样式基线、配置管理）
- **Scale**: 1-5
- **Anchors**: 1 = 另起炉灶，与检测/关联模块模式不一致；3 = 基本复用平台模式但有少量不一致；5 = 完全复用 TaskRun/Celery/API/前端基线，与 M3/M4 体验一致
- **Pass Threshold**: >= 3
- **Evidence**: 独立评审对照 M3/M4 实现

## Open Questions
- [x] LLM / embedding 选型 → DeepSeek chat + 本地 bge embedding（已确认）。
- [ ] DeepSeek `LLM_API_KEY` 由用户在 `.env` 提供（仅 live 用）；测试用 mock，不阻塞实现与评审。
- [ ] 报告文件导出留待 Stage 5，Stage 4 仅存 DB + 前端展示（倾向，待用户确认无异议）。
- [ ] 本地 embedding 权重离线放置方式（若演示环境无外网）—— 实现阶段通过环境变量 `EMBEDDING_MODEL_PATH` 支持本地路径。
