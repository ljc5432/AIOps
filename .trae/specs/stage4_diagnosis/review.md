# Stage 4 评审记录：知识库与智能诊断（M5、M6）

> 规格：[spec.md](./spec.md) · 任务：[tasks.md](./tasks.md) · 本文件仅在 Review 阶段写入。

## 变更范围速览

Stage 4 在不修改 Stage 1–3 表结构与业务逻辑的前提下，新增 M5「故障知识库（RAG）」与 M6「LangGraph 智能诊断」：

- **基础设施与配置**（Task 1）：`requirements.txt` 追加 qdrant-client / langgraph / sentence-transformers / openai 等；`deploy/docker-compose.yml` 增加 Qdrant 服务；`config.py` 增加 LLM / Qdrant / embedding 配置段（全部环境变量注入，无硬编码密钥）；`.env.example` 同步。
- **持久化模型**（Task 2）：`db/models_knowledge.py`（`KnowledgeDocument`，前缀 `kdoc_`）、`db/models_diagnosis.py`（`DiagnosisRun`，前缀 `diag_`），`db/session.py:init_db` 注册；`modules/knowledge/collection.py` 幂等建集合。
- **M5 纯函数层**（Task 3）：`modules/knowledge/` — `types.py`/`extraction.py`/`chunking.py`/`embeddings.py`（`Embedder` Protocol + `FakeEmbedder` + `SentenceTransformerEmbedder`）/`store.py`（`VectorStore` Protocol + `InMemoryVectorStore` + `QdrantVectorStore`）。
- **知识库 API**（Task 4）：`api/routers/knowledge.py`（documents CRUD + search）+ `api/schemas.py` + `main.py` 注册；`api/deps.py` 可注入 store/embedder。
- **M6 LangGraph 诊断图**（Task 5）：`modules/diagnosis/` — `llm.py`（`LLMClient` Protocol + `MockLLM` + `OpenAICompatibleLLM` + `get_llm` 无 key→mock）/`tools.py`（受控工具，数据缺失返回 `available=False` 不伪造）/`report.py`（`compose_report` 仅由工具返回组装 facts/evidence，LLM 只生成 reasoning）/`graph.py`（单流程 load_context→retrieve_knowledge→gather_evidence→generate_report）。
- **诊断任务 + API**（Task 6）：`tasks/diagnosis.py`（`execute_managed_task` 包装，图成功后才落库）；`api/routers/diagnosis.py`（POST 触发预校验→202、GET 列表、GET 详情含 report+tool_calls）+ `main.py` 注册。
- **合成语料 + e2e**（Task 7）：`backend/data/knowledge/runbooks/` 5 篇手册；`backend/scripts/e2e_stage4_smoke.py`（真实 bge + 真实 Qdrant 端到端，位于 tests/ 之外不被 pytest 收集）。
- **前端诊断页**（Task 8）：`frontend/src/api/diagnosis.ts`、`frontend/src/views/DiagnosisView.vue`、路由 `/diagnosis` + 顶栏「诊断」入口。
- **回归 + 隔离 + 冒烟**（Task 9）：全量 pytest 71 passed、npm build 通过、隔离 grep 干净、HTTP 级 e2e 冒烟（`scripts/api_smoke.py`）。

## 验收标准（供评审核对）

| AC | 类型 | 评审关注点 |
|----|------|-----------|
| AC-1 | rule | POST 导入文档 → 分块 → 嵌入 → 写 Qdrant + DB 元信息，失败回滚 |
| AC-2 | rule | 语义检索 top-k 相关性（真实本地 bge 验证，相关主题排在无关主题前） |
| AC-3 | rule | 删除文档同步清理向量索引，DB 与向量库一致 |
| AC-4 | rule | 空知识库诊断降级（NO_RELEVANT_KNOWLEDGE），不抛错 |
| AC-5 | rule | POST 触发产生 `DIAGNOSIS` 任务 + TaskRun 生命周期 PENDING→QUEUED→RUNNING→SUCCEEDED，API 202 + 轮询 |
| AC-6 | rule | 诊断图成功后持久化 `DiagnosisRun`（report JSON + tool_calls），失败无半完成记录 |
| AC-7 | rule | 报告含 phenomena / candidates / evidence / reasoning / uncertainty / to_confirm 六字段 |
| AC-8 | rule | 报告 evidence 每条 ref_id 可追溯到真实来源，无悬空引用 |
| AC-9 | rule | 缺失 logs/traces 时工具返回 `available=False`，不伪造内容 |
| AC-10 | rule | LLM 只生成 reasoning，不凭空补充 facts/evidence（facts/evidence ⊆ 工具返回集） |
| AC-11 | rule | 无 `thesis-code`/`thesis_code` 导入；业务代码不读写 `docs/.../expected/` |
| AC-12 | rule | `pytest` 全绿（M1–M4 不回归）+ `npm run build` exit 0 |
| AC-13 | rule | LLM / Qdrant / embedding 配置全部环境变量外置，无硬编码密钥 |
| AC-14 | rubric | 报告事实/推断/不确定性清晰分层，引用可读无矛盾（1–5，通过 ≥3） |
| AC-15 | rubric | 复用 TaskRun / Celery / API 202+轮询 / 前端样式基线，与 M3/M4 体验一致（1–5，通过 ≥3） |

## 评审输入（只读）

- 规格与任务：`.trae/specs/stage4_diagnosis/spec.md`、`tasks.md`
- 后端实现：
  - `backend/aiops_platform/db/models_knowledge.py`、`db/models_diagnosis.py`、`db/session.py`（注册行）
  - `backend/aiops_platform/modules/knowledge/`（全部）、`backend/aiops_platform/modules/diagnosis/`（全部）
  - `backend/aiops_platform/tasks/diagnosis.py`、`tasks/celery_app.py`、`tasks/base.py`、`api/routers/tasks.py`（TASK_DISPATCH）
  - `backend/aiops_platform/api/routers/knowledge.py`、`api/routers/diagnosis.py`、`api/schemas.py`、`api/deps.py`、`main.py`（router 注册）
  - `backend/aiops_platform/config.py`
- 测试：`backend/tests/test_stage4_models.py`、`test_stage4_knowledge.py`、`test_stage4_knowledge_api.py`、`test_stage4_diagnosis.py`、`test_stage4_diagnosis_api.py`、`backend/tests/conftest.py`
- e2e 冒烟脚本（不被 pytest 收集）：`backend/scripts/e2e_stage4_smoke.py`、`backend/scripts/api_smoke.py`；语料 `backend/data/knowledge/runbooks/`
- 前端：`frontend/src/api/diagnosis.ts`、`frontend/src/views/DiagnosisView.vue`、`frontend/src/router/index.ts`、`frontend/src/App.vue`
- 既有模式对照（M3/M4）：`backend/aiops_platform/tasks/correlation.py`、`api/routers/correlation.py`、`frontend/src/views/CorrelationView.vue`
- 实现者自验证据：`tasks.md` 各 Task Completion Evidence（后端 71 passed、前端 build exit 0、e2e 冒烟结果）

## Review History

### Review Entry — 2026-11-14（独立只读评审）

- **评审者**：独立子代理（read-only，未修改 backend/ 与 frontend/ 任何源码或测试；复跑产生的临时输出已清理）
- **总体结论**：**PASS** — 15 条 AC 全部满足，未发现破坏任一 AC 的真实缺陷。后端 `pytest -q` 与前端 `npm run build` 均独立复跑通过。

#### 独立复跑的验证命令与结果

| 命令 | 工作目录 | 结果 |
|------|---------|------|
| `.\.venv\Scripts\python.exe -m pytest -q` | `backend/` | **71 passed in 17.64s**（全绿，离线未联网，无 warning） |
| `npm.cmd run build`（含 `vue-tsc -b`） | `frontend/` | **exit 0**：`vue-tsc -b && vite build` 无类型错误，**52 modules transformed**，`dist/` 产物生成成功，built in 1.53s |

测试分布：Stage 1–3 既有 45 个不回归 + Stage 4 新增 26 个（models 5 / knowledge 8 / knowledge_api 4 / diagnosis 6 / diagnosis_api 3）= 71，与 tasks.md 记录一致。

#### 逐条 AC 证据核对

| AC | 类型 | 结论 | 证据（文件 / 行号 / 断言） |
|----|------|------|---------------------------|
| AC-1 | rule | PASS | `POST /api/knowledge/documents`：先 `db.flush()` 拿 `doc_id` 保证 chunk 来源正确 → `build_chunks` 切分 → `embedder.embed` + `store.upsert` 写向量库 → `db.commit()`，失败 `db.rollback()` + 502：[knowledge.py L43-103](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py#L43-L103)（flush L69、rollback L91-98）。向量点 payload 含 `doc_id/chunk_index/text/source`：[store.py L109-126](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py#L109-L126)。`KnowledgeDocument` 元信息模型：[models_knowledge.py L23-35](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_knowledge.py#L23-L35)。测试 TR-4.1 断言导入后 DB 有记录 + 向量库有点 + 可回读：[test_stage4_knowledge_api.py L34-58](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge_api.py#L34-L58)。 |
| AC-2 | rule | PASS | **真实本地 bge 语义检索**：`SentenceTransformerEmbedder` 加载 `BAAI/bge-small-zh-v1.5`（dim 512）：[embeddings.py L50-88](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/embeddings.py#L50-L88)；cosine 排名检索：[store.py L56-79](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py#L56-L79)。单测 TR-3.1：查询「数据库连接打满了怎么办」top1 = `doc_db_pool`，且分数 > `doc_order_timeout`/`doc_disk_full`：[test_stage4_knowledge.py L177-200](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge.py#L177-L200)。e2e 冒烟（真实 bge + 真实 Qdrant，tests/ 外不被收集）top1 命中连接池手册且分数 > 无关缓存击穿主题：[e2e_stage4_smoke.py L253-268](file:///d:/code/medium/AIOps/backend/scripts/e2e_stage4_smoke.py#L253-L268)。合成语料 5 篇：[runbooks/](file:///d:/code/medium/AIOps/backend/data/knowledge/runbooks)。 |
| AC-3 | rule | PASS | `DELETE` 同步清向量库 + DB：`store.delete_by_doc(doc_id)` → `db.delete` → `commit`：[knowledge.py L152-163](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py#L152-L163)。`InMemoryVectorStore.delete_by_doc` 按 doc_id 过滤：[store.py L81-84](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py#L81-L84)；`QdrantVectorStore.delete_by_doc` 用 `Filter(doc_id=...)` 清全部 chunk：[store.py L152-158](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py#L152-L158)。测试 TR-3.2（删后检索无该文档 + 幂等）：[test_stage4_knowledge.py L134-152](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge.py#L134-L152)；TR-4.3（DB 与向量库同步清除 + 404）：[test_stage4_knowledge_api.py L93-117](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge_api.py#L93-L117)。 |
| AC-4 | rule | PASS | 空库检索返回 `[]` 不抛错：[store.py L57-58](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py#L57-L58)。诊断图 `retrieve_knowledge`：无知识片段 → 加 `NO_RELEVANT_KNOWLEDGE` 标记且不中断：[graph.py L82-86](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/graph.py#L82-L86)；`compose_report` 把标记写入 `business_result_code`：[report.py L80-84](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L80-L84)。测试 TR-3.3（空库 `[]`）：[test_stage4_knowledge.py L105-111](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge.py#L105-L111)；TR-4.4（空库 API `[]`）：[test_stage4_knowledge_api.py L122-129](file:///d:/code/medium/AIOps/backend/tests/test_stage4_knowledge_api.py#L122-L129)；TR-5.5（空知识库 → 仍出报告 + `NO_RELEVANT_KNOWLEDGE`）：[test_stage4_diagnosis.py L212-220](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis.py#L212-L220)。 |
| AC-5 | rule | PASS | `POST /api/diagnosis/runs` 返回 202 + `task_id`，`task_type=DIAGNOSIS`：[diagnosis.py L35-51](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py#L35-L51)。`TASK_DISPATCH` 注册 `DIAGNOSIS → run_diagnosis_analysis`：[tasks.py L22-29](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L22-L29)（L28）。`dispatch_task` 建 `TaskRun` PENDING→QUEUED：[tasks.py L54-81](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L54-L81)（PENDING L62、QUEUED L73）；`execute_managed_task` 流转 RUNNING→SUCCEEDED：[base.py L63-110](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/base.py#L63-L110)（RUNNING L76、SUCCEEDED L78-85）。Celery 任务：[tasks/diagnosis.py L98-100](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/diagnosis.py#L98-L100)。测试 TR-6.1 断言 202 + `task_type=DIAGNOSIS` + 事件链 `== [PENDING,QUEUED,RUNNING,SUCCEEDED]`：[test_stage4_diagnosis_api.py L166-185](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis_api.py#L166-L185)。前端 202+轮询（`getTask` 至 TERMINAL）：[DiagnosisView.vue L89-102](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue#L89-L102)。 |
| AC-6 | rule | PASS | `_diagnosis_business` 仅在图成功后 `db.add(DiagnosisRun)` 并 `commit`：[tasks/diagnosis.py L60-95](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/diagnosis.py#L60-L95)（落库 L77-89）；图报错则在落库前 `raise`（L67-73），由 `execute_managed_task` 捕获 → FAILED，无半完成 `DiagnosisRun`（[base.py L91-110](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/base.py#L91-L110)）。路由预校验不存在的 `correlation_run_id` → 404 且不建 `TaskRun`：[diagnosis.py L37-45](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py#L37-L45)。`DiagnosisRun` 模型含 `report` JSON + `tool_calls`：[models_diagnosis.py L22-37](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_diagnosis.py#L22-L37)（L32/L33）。测试 TR-6.2（GET 详情含 report + tool_calls）：[test_stage4_diagnosis_api.py L190-227](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis_api.py#L190-L227)；TR-6.3（不存在 → 404，TaskRun/DiagnosisRun 计数不变）：[L232-252](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis_api.py#L232-L252)。 |
| AC-7 | rule | PASS | `AC7_FIELDS = [phenomena, candidates, evidence, reasoning, uncertainty, to_confirm]`：[report.py L13](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L13)；`compose_report` 返回字典六字段齐全：[report.py L86-99](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L86-L99)。测试 TR-5.1 断言 `all(f in report for f in AC7_FIELDS)` 且 top 候选 `payment-db` rank 1：[test_stage4_diagnosis.py L119-129](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis.py#L119-L129)；API 层六字段断言：[test_stage4_diagnosis_api.py L213-215](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis_api.py#L213-L215)。 |
| AC-8 | rule | PASS | `evidence_out` 仅收录 `available` 且带 `ref_id` 的条目 → 无悬空引用：[report.py L52-61](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L52-L61)。各工具 `ref_id` 均来自真实记录主键：detection `detection_result_id`（[tools.py L100](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L100)）、metric `record_id`（[L127](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L127)）、graph_edge `snapshot_id:edge_id`（[L155](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L155)）、knowledge `doc_id`（[L172](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L172)）、log `record_id`（[L203](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L203)）、span（[L228](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L228)）。测试 TR-5.2 逐条解析到真实 DB/文档：[test_stage4_diagnosis.py L134-155](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis.py#L134-L155)。 |
| AC-9 | rule | PASS | `get_logs`/`get_traces` 无数据时返回 `available=False, items=[]` 且不抛错：[tools.py L188-210](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L188-L210)（L193-199）、[L213-236](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/tools.py#L213-L236)（L218-224）。`gather_evidence` 对不可用源只记入 `unavailable_sources`，**不**加入 evidence：[graph.py L128-137](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/graph.py#L128-L137)。测试 TR-5.3 断言工具 unavailable 且报告 evidence 无 `log_record`/`span_record`、无伪造正文：[test_stage4_diagnosis.py L160-180](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis.py#L160-L180)。 |
| AC-10 | rule | PASS | `phenomena`/`candidates`/`evidence`/`facts` 全部由工具返回确定性组装，LLM **仅**生成 `reasoning`：[report.py L27-64](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L27-L64)（reasoning 仅 L64）。`facts` 由 `det`/`met` items 构建：[graph.py L99-116](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/graph.py#L99-L116)。prompt 明确「仅使用证据中出现的实体与数值」：[report.py L102-112](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L102-L112)；system prompt 禁止补充证据外实体/数值：[llm.py L18-21](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py#L18-L21)。测试 TR-5.4 断言 `fact_entity_ids ⊆ tool_entity_ids`：[test_stage4_diagnosis.py L185-207](file:///d:/code/medium/AIOps/backend/tests/test_stage4_diagnosis.py#L185-L207)。 |
| AC-11 | rule | PASS | 隔离检查（ripgrep）：`backend/aiops_platform` 中 `thesis[-_]code` → **0 匹配**；`expected[/\\]` → **0 匹配**；`frontend/src` 同样两模式 → **0 匹配**。`expected/` 仅由测试经 `assets_dir` fixture 读取：[conftest.py L30-32](file:///d:/code/medium/AIOps/backend/tests/conftest.py#L30-L32)。 |
| AC-12 | rule | PASS | 后端全量 `pytest -q` → **71 passed**（M1–M4 不回归 + M5/M6 新增全绿），见上表；前端 `npm run build` → **exit 0 / 52 modules**，见上表。 |
| AC-13 | rule | PASS | LLM/Qdrant/embedding 全部环境变量注入，无硬编码密钥：[config.py L37-60](file:///d:/code/medium/AIOps/backend/aiops_platform/config.py#L37-L60)（`llm_api_key` 默认空 L56、`qdrant_api_key` 默认空 L39、`embedding_model_path` 支持本地路径 L46）。`.env.example` 含全部 Stage 4 变量：[.env.example L24-48](file:///d:/code/medium/AIOps/backend/.env.example#L24-L48)。`get_llm` 无 key 降级 Mock：[llm.py L79-84](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py#L79-L84)。对 `backend/aiops_platform` grep 硬编码密钥模式（`sk-…` / `api_key="…"`）→ **0 匹配**。docker-compose Qdrant 服务：[docker-compose.yml L29-34](file:///d:/code/medium/AIOps/deploy/docker-compose.yml#L29-L34)。 |
| AC-14 | rubric | **4/5**（≥3 通过） | 见下方「AC-14 / AC-15 打分」。 |
| AC-15 | rubric | **4/5**（≥3 通过） | 见下方「AC-14 / AC-15 打分」。 |

#### AC-14 / AC-15 打分

- **AC-14 = 4/5（≥3，通过）**：报告清晰分层——`phenomena`（事实，来自异常事件）/ `candidates`（排名+分数+不确定性）/ `evidence`（每条 `ref_type`+`ref_id`+`summary`+`available`，可追溯）/ `reasoning`（明确标注为 LLM 推断）/ `uncertainty`（显式免责声明 + 缺失数据源）/ `to_confirm`（待确认动作），并附独立 `facts` 列表与 `unavailable_sources` 列表（[report.py L86-99](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L86-L99)）。`evidence` 仅收录可用且带 ref 的条目（[L52-61](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L52-L61)），缺失 logs/traces 单独列出不混入证据，无矛盾。LLM 被 prompt + system 双重约束不得补充证据外实体（[report.py L103](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L103)、[llm.py L18-21](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py#L18-L21)）。**扣 1 分（见观察项 O2）**：`reasoning` 为自由文本，未对每条推断语句内联标注具体 `ref_id`，可追溯性由独立的 evidence/facts 表承载而非推理文内逐句引用，未达锚点 5「每条结论有明确引用」。
- **AC-15 = 4/5（≥3，通过）**：完全复用平台模式——任务走 `TaskRun`/`TaskEvent` 生命周期（`dispatch_task` → `execute_managed_task`，与 detection/correlation 同一套：[tasks.py L54-81](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L54-L81)、[base.py L63-110](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/base.py#L63-L110)），`TASK_DISPATCH` 统一注册（[tasks.py L22-29](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L22-L29)），Celery `@task`（[tasks/diagnosis.py L98](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/diagnosis.py#L98)），API 返回 202 + `task_id`（[diagnosis.py L35](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py#L35)），前端轮询 `GET /api/tasks/{id}` 至 TERMINAL 的代码与 [DataView.vue L48-50](file:///d:/code/medium/AIOps/frontend/src/views/DataView.vue#L48-L50)、[DetectionView.vue L67-69](file:///d:/code/medium/AIOps/frontend/src/views/DetectionView.vue#L67-L69)、[TasksView.vue L27-30](file:///d:/code/medium/AIOps/frontend/src/views/TasksView.vue#L27-L30) 完全同构（[DiagnosisView.vue L90-92](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue#L90-L92)）。前端复用全局 `.panel/.tbl/.badge/.kv/.cols` 与 `shortId/statusMeta`（[DiagnosisView.vue L16](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue#L16)、L190/L207/L238/L255/L288），路由 `/diagnosis`（[router/index.ts L17](file:///d:/code/medium/AIOps/frontend/src/router/index.ts#L17)）+ 顶栏入口（[App.vue L15](file:///d:/code/medium/AIOps/frontend/src/App.vue#L15)），配置沿用 `config.py` 环境变量模式，与 M3/M4 体验一致。**扣 1 分**：轮询逻辑在各视图内联重复（未抽共享 composable，属 M1–M4 既有惯例，故仍一致），且 DiagnosisView 新增少量 scoped 样式（`kv-top`/`row-top`），但未引入新 UI 框架、未破坏其他路由。

#### 发现的问题 / 观察项

- **O1（非阻塞，AC-1 相关 —— 回滚覆盖度）**：导入失败回滚已实现（向量化/upsert 异常 → `db.rollback()` + 502，[knowledge.py L91-98](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py#L91-L98)），但 `backend/tests` 中**无测试覆盖该回滚路径**（grep `rollback|VECTOR_STORE_ERROR|FailingStore` 0 匹配）；且存在反向边缘情形：Qdrant `upsert` 成功后若随后的 `db.commit()`（[L101](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py#L101)）失败，DB 回滚但向量点成为孤儿（无补偿删除）。两者均不影响正常流程与现有 71 项测试，建议后续补一个注入失败 store 的回滚测试，并在 commit 失败时做补偿 `delete_by_doc`。
- **O2（非阻塞，AC-14 相关 —— 见打分）**：`reasoning` 自由文本未对每条推断内联引用 `ref_id`，可追溯性由独立 evidence/facts 表承载，AC-14 由满分 5 下调为 4（仍 ≥3 通过）。
- **未发现阻塞性问题**。AC-3 索引一致性、AC-6 失败无半完成记录、AC-9 无伪造 logs/traces、AC-10 facts⊆工具集、AC-11 隔离干净、AC-13 无硬编码密钥——均经代码审查 + 测试复跑双重确认。

#### 评审范围确认

已按要求只读检查以下全部文件，未修改 backend/ 或 frontend/ 下任何源码与测试（复跑临时输出文件已删除）：

- `backend/aiops_platform/config.py`、`db/models_knowledge.py`、`db/models_diagnosis.py`、`db/session.py`
- `backend/aiops_platform/modules/knowledge/`（`collection.py`/`store.py`/`embeddings.py`/`chunking.py`/`extraction.py`/`types.py`/`__init__.py`）
- `backend/aiops_platform/modules/diagnosis/`（`graph.py`/`report.py`/`tools.py`/`llm.py`/`__init__.py`）
- `backend/aiops_platform/tasks/diagnosis.py`、`tasks/base.py`、`api/routers/tasks.py`、`api/routers/knowledge.py`、`api/routers/diagnosis.py`、`api/deps.py`、`api/schemas.py`、`main.py`
- `backend/tests/conftest.py`、`test_stage4_models.py`、`test_stage4_knowledge.py`、`test_stage4_knowledge_api.py`、`test_stage4_diagnosis.py`、`test_stage4_diagnosis_api.py`
- `backend/scripts/e2e_stage4_smoke.py`、`backend/data/knowledge/runbooks/`（5 篇）、`backend/.env.example`、`deploy/docker-compose.yml`
- `frontend/src/api/diagnosis.ts`、`views/DiagnosisView.vue`、`views/CorrelationView.vue`（对照）、`router/index.ts`、`App.vue`
- 复跑命令：`backend/` pytest、`frontend/` npm build；隔离 grep：`backend/aiops_platform` 与 `frontend/src` 的 `thesis[-_]code` / `expected[/\\]`、硬编码密钥模式

---

### Post-Review 缺陷跟进 — 2026-11-14（上线运行后发现并修复）

独立评审 PASS 后，用户在真实运行环境（前端 + 真实 MySQL/Redis）中复现到两处报错，核查发现 **3 个被测试掩盖的真实缺陷**，均已修复并补回归测试（全量 **73 passed**，评审时为 71）。这些缺陷在评审时未暴露，原因是评审复跑依赖 `task_always_eager=True` 的内存 sqlite + 合成字符串 evidence，未走真实 Celery worker 与真实 ranker 产出的 dict evidence。

| # | 现象 | 根因 | 修复 | 回归测试 |
|---|------|------|------|----------|
| D1 | 关联页「服务内部错误」：`GET /api/correlation/runs/{id}` 500 | 历史种子把 `RootCauseCandidate.evidence` 写成**字符串列表**，但输出 schema `RootCauseCandidateOut.evidence: list[dict]` 严格校验 → Pydantic ValidationError；页面自动选中最新（坏）行即崩 | [schemas.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py) 给 `RootCauseCandidateOut.evidence` 加 `@field_validator(mode="before")`：str→`{type,summary,ref}`、dict 补全默认字段，单行坏数据不再拖垮整页；同步修正 [e2e_stage4_smoke.py](file:///d:/code/medium/AIOps/backend/scripts/e2e_stage4_smoke.py) 与两个测试 fixture 的 evidence 为符合 schema 的 dict | `test_regression_detail_tolerates_legacy_string_evidence` |
| D2 | 诊断在真实关联运行上必崩（report 生成 TypeError） | [report.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py) 用 `"; ".join(c["evidence"])` 拼 `evidence_summary`，仅当 evidence 为字符串列表时成立；真实 ranker 产出 dict 列表 → `TypeError`。被全量字符串 fixture 掩盖 | 新增 `_evidence_summary()`：dict 取 `summary`、兼容 str | 由 D1 把 fixture 改为 dict 后，原 TR-5.x / TR-6.x 即覆盖此路径 |
| D3 | 诊断页「请求失败」+ 触发后任务永远 QUEUED | ① 运行中后端是 Stage 4 前启动的 conda 旧进程（`--reload` 未加载新代码），缺 `/api/diagnosis/*`、`/api/knowledge/*` 路由 → 404；② [tasks/celery_app.py](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/celery_app.py) 注册任务模块时**漏了 diagnosis**，worker 报 `Received unregistered task 'diagnosis.run_analysis'` 并丢弃消息 | ① 用 `backend\.venv` 重启 uvicorn + celery worker（加载当前代码，路由 15→20）；② celery_app 补 `from . import diagnosis` | `test_regression_diagnosis_task_registered_in_celery_app` |

验证：真实 run（dict evidence）上 `POST /api/diagnosis/runs` → 202 → worker 消费 → SUCCEEDED → 报告 AC-7 六字段齐全；浏览器复核关联页与诊断页均无报错文案。

> 教训：测试全绿 ≠ 上线可用。`task_always_eager` + 合成 fixture 掩盖了「worker 未注册任务」与「真实数据形状」两类集成缺陷；后续阶段应增加一条不经 eager、走真实 worker 的端到端冒烟（本项目 `scripts/api_smoke.py` 已具备雏形，但需确保其 seed 的 evidence 形状与 ranker 一致——D1/D2 即由此暴露）。

遗留（非本次修复范围）：DB 中存在一条上一会话遗留的 QUEUED 任务 `task_ca6a1dca…`（ROOT_CAUSE_ANALYSIS，非本次产生），如需清理可手动处理。

---
