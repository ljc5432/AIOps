# Stage 3 任务分解：异常关联与根因候选分析（M4）

> 上游规格：[spec.md](./spec.md) · 依赖：Stage 1（M2）、Stage 2（M3）产物；不修改其表结构与逻辑。

## AC → 任务覆盖总览

| AC | 类型 | 覆盖任务 |
|----|------|----------|
| AC1 | rule | Task 3, Task 4 |
| AC2 | rule | Task 1, Task 2, Task 3 |
| AC3 | rule | Task 2 |
| AC4 | rule | Task 1, Task 2, Task 3 |
| AC5 | rule | Task 2 |
| AC6 | rule | Task 2 |
| AC7 | rule | Task 2, Task 3 |
| AC8 | rule | Task 5 |
| AC9 | rule | Task 6 |
| AC10 | rule | Task 7 |
| AC11 | rubric | Task 2（排序依据清晰） |
| AC12 | rubric | Task 4 / Task 6（平台一致性） |

任务状态仅记录在 `Status` 字段；标题不含状态标记。

---

## Task 1: 新增 M4 持久化数据模型

- **Status:** completed
- **Priority:** high
- **Depends On:** —
- **Maps to AC:** AC2, AC4
- **Read-first:**
  - [backend/aiops_platform/db/models_detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_detection.py)（`DetectionRun`/`DetectionResult` 写法、ID 生成方式）
  - [backend/aiops_platform/db/models_data.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_data.py)（`GraphSnapshot`/`EntityMapping` 字段）
  - [backend/aiops_platform/db/session.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/session.py#L51-L56)（`init_db` 模型注册）
  - [docs/Part-0/0-3 §2.2 ID 前缀](file:///d:/code/medium/AIOps/docs/Part-0-项目总体规范/0-3全局数据规范与数据标准化设计_V0.3.md)（`ae_`、`rcc_`）
- **Implementation Notes:**
  - 新建 `backend/aiops_platform/db/models_correlation.py`，定义三张表（继承 `Base`，与现有模型同基类）：
    - `CorrelationRun`：`correlation_run_id`（`crun_` 前缀，沿用 `drun_` 命名约定）、`task_id`、`detection_run_id`、`dataset_version_id`、`started_at`/`finished_at`、`result_summary`（JSON）、`attributes`。
    - `AnomalyEvent`：`anomaly_event_id`（`ae_`）、`correlation_run_id`、`event_start`/`event_end`、`participant_entities`（JSON 列表，存 `ent_`）、`severity`、`source_refs`（JSON）、`attributes`。
    - `RootCauseCandidate`：`root_cause_candidate_id`（`rcc_`）、`correlation_run_id`、`rank`（int）、`score`（float）、`entity_id`（`ent_`）、`evidence`（JSON：证据项列表，每项含 `type`/`summary`/`ref`）、`uncertainty`（str）、`attributes`。
  - 在 `session.py:init_db()` 的 import 行追加 `models_correlation`，确保 `create_all` 建表。
  - 不修改 `models_detection.py` / `models_data.py`。
- **Task-local Test Requirements:**
  - TR1.1（rule）：`init_db()` 在空库上创建 `correlation_run`、`anomaly_event`、`root_cause_candidate` 三张表（可通过 `Base.metadata.tables` 或插入回读验证）。
  - TR1.2（rule）：三模型可插入并回读，JSON 字段往返不丢失结构。
- **Completion Evidence:** 新建 `backend/aiops_platform/db/models_correlation.py`（`CorrelationRun`/`AnomalyEvent`/`RootCauseCandidate`，前缀 `crun_`/`ae_`/`rcc_`，候选 `(correlation_run_id, rank)` 唯一索引）；`session.py:init_db` 已注册。新增 `tests/test_correlation.py` 3 个用例（表注册、JSON 往返、唯一 rank）。`pytest -q` → 30 passed（含原 27），TR1.1/TR1.2 通过。

---

## Task 2: 领域逻辑 — 异常事件组织 + 关联 + 候选排序（纯函数）

- **Status:** completed
- **Priority:** high
- **Depends On:** Task 1
- **Maps to AC:** AC2, AC3, AC4, AC5, AC6, AC7, AC11
- **Read-first:**
  - [backend/aiops_platform/modules/detection/](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/detection)（模块组织模式：纯逻辑、可单测）
  - [backend/aiops_platform/db/models_detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_detection.py)（`DetectionResult` 字段：`subject_id`/`start_time`/`end_time`/`anomaly_score`/`predicted_label`/`source_refs`）
  - [backend/aiops_platform/db/models_data.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_data.py)（`GraphNode`/`GraphEdge` 字段）
  - [docs/aiops_test_assets_v1/expected/root_cause_expected.json](file:///d:/code/medium/AIOps/docs/aiops_test_assets_v1/expected/root_cause_expected.json)
- **Implementation Notes:**
  - 新建包 `backend/aiops_platform/modules/correlation/`（`__init__.py` + 以下模块），函数接收纯数据 / ORM 对象，不依赖 Celery，便于在无外部服务下单测：
    - `events.py` — `organize_anomaly_events(anomalous_results, gap=...)`：按时间邻近性把异常结果聚合成事件；事件参与实体 = 输入 anomalous 的 `subject_id` 集合。
    - `correlator.py` — `time_correlation(events/results)` 产出时间先后/同步/滞后关系；`topology_correlation(entities, graph_snapshot)` 产出实体间拓扑路径/距离（无图时返回空依据，不抛错）。
    - `ranker.py` — `rank_candidates(events, results, graph_snapshot, metrics_evidence)`：确定性打分排序。打分依据须可解释并写入 evidence（如：拓扑入度方向、异常最早发生时间、异常分数聚合、指标偏离）。无图 → 降级为时间 + 分数排序；无异常 → 返回空列表。
  - **关键约束（AC5/AC8）**：core_scenario 下排序须把 `payment-db` 排到第 1。利用已知拓扑影响路径 `api-gateway → order-service → payment-service → payment-db`：根因位于传播路径末端（被依赖方）、且异常最早/持续最长的实体应获更高分。算法需在代码注释中写明打分公式，满足 AC11。
  - evidence 不得引用数据集中不存在的源（core_scenario 无 logs/traces）。
- **Task-local Test Requirements:**
  - TR2.1（rule, AC3）：构造一组 anomalous DetectionResult，`organize_anomaly_events` 产出事件的参与实体集合 == 输入 anomalous `subject_id` 集合。
  - TR2.2（rule, AC4）：`rank_candidates` 输出候选 `rank` 从 1 连续递增、无重复无缺号，含 `score`/`entity_id`/`evidence`/`uncertainty`。
  - TR2.3（rule, AC5）：每个候选 evidence 至少一项拓扑或指标依据；传入「无 logs/traces」数据时，evidence 不含 `type in {log,trace}` 项。
  - TR2.4（rule, AC6）：传入 `graph_snapshot=None` 时 `rank_candidates` 不抛错且返回非空候选（当有异常时）。
  - TR2.5（rule, AC7）：传入空异常集合时返回空候选列表。
  - TR2.6（rule）：相同输入两次调用 `rank_candidates`，输出排序完全一致（确定性）。
  - TR2.7（rule, AC8 子集）：用 core_scenario 形状的合成数据（5 实体、payment-db 最早异常 + 拓扑末端）调用 `rank_candidates`，`rank=1` 为 payment-db 对应 `ent_`。
  - TR2.8（rubric, AC11）：排序打分依据在代码中清晰表达、与 evidence 项一一对应。0–2，通过 ≥1。
- **Completion Evidence:** 新建包 `backend/aiops_platform/modules/correlation/`：`events.py`（`organize_anomaly_events`，参与实体并集恒等于输入集合，满足 AC3）、`correlator.py`（`build_adjacency`/`depended_by` 反向传递可达/`is_sink_toward`，无图返回空集）、`ranker.py`（`rank_candidates` 确定性打分：`10*depended_by_count + 5*is_sink + onset_bonus + normalized_anomaly_score + 2*has_early_alert`，每项对应 evidence，满足 AC11）。`tests/test_correlation.py` 新增 TR2.1–TR2.8 共 8 个用例：参与集相等、rank 连续、无伪造 log/trace、无图降级、空输入、确定性、合成数据 payment-db rank=1、可解释性自检。`pytest -q` → **38 passed**（30 旧 + 8 新），TR2.1–TR2.8 全绿；AC11 自评分 2（依据清晰且与 evidence 一一对应）。

---

## Task 3: Celery 异步任务 + 持久化编排

- **Status:** completed
- **Priority:** high
- **Depends On:** Task 1, Task 2
- **Maps to AC:** AC1, AC2, AC4, AC7
- **Read-first:**
  - [backend/aiops_platform/tasks/detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/detection.py)（`execute_managed_task` + 业务函数模式）
  - [backend/aiops_platform/tasks/base.py](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/base.py)（`execute_managed_task` 签名与返回约定）
  - [backend/aiops_platform/tasks/celery_app.py](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/celery_app.py)（任务注册）
  - [backend/aiops_platform/core/enums.py](file:///d:/code/medium/AIOps/backend/aiops_platform/core/enums.py)（`TaskType.ROOT_CAUSE_ANALYSIS`、`BusinessResultCode.NO_ROOT_CAUSE_CANDIDATE` 已存在）
- **Implementation Notes:**
  - 新建 `backend/aiops_platform/tasks/correlation.py`：
    - `@celery_app.task(name="correlation.run_analysis") def run_correlation_analysis(task_id)`，调用 `execute_managed_task(task_id, _correlation_business)`。
    - `_correlation_business(db, task)`：从 `task.input_refs` 取 `detection_run_id` → 加载 `DetectionRun` + 全部 `DetectionResult` + 该数据集 `GraphSnapshot`（可能为空）+ `EntityMapping` → 调用 `modules/correlation` → 持久化 `CorrelationRun` + `AnomalyEvent` + `RootCauseCandidate` → 返回 `(business_result_code, output_refs)`。无异常时 `code=NO_ROOT_CAUSE_CANDIDATE`。
    - 任务类型在创建 TaskRun 时设为 `ROOT_CAUSE_ANALYSIS`（由 API 层创建，见 Task 4；或在此处校验）。
  - 在 `celery_app.py` 末尾追加 `from . import correlation  # noqa`。
  - 提供一个创建 TaskRun 的辅助（可放在路由或 `tasks/` 公共 helper，与 detection 创建任务的方式一致）。
- **Task-local Test Requirements:**
  - TR3.1（rule, AC1）：通过任务入口触发分析（eager），产生 `TaskRun`（`task_type=ROOT_CAUSE_ANALYSIS`）+ `TaskEvent`（含 `RUNNING`→`SUCCEEDED`）。
  - TR3.2（rule, AC2/AC4）：含异常的 detection_run 分析后，DB 中有 ≥1 条 `ae_` 事件与 ≥1 条 `rcc_` 候选，且关联到同一 `correlation_run_id`。
  - TR3.3（rule, AC7）：无异常的 detection_run 分析后，`TaskRun.status=SUCCEEDED`、`business_result_code=NO_ROOT_CAUSE_CANDIDATE`，无事件无候选。
- **Completion Evidence:** 新建 `backend/aiops_platform/tasks/correlation.py`（`run_correlation_analysis` 包装 `execute_managed_task`；`_correlation_business` 加载 DetectionRun 的异常结果 + 最新 GraphSnapshot 邻接 + EventRecord 告警 → 调纯逻辑 → 持久化 CorrelationRun/AnomalyEvent/RootCauseCandidate；无异常时 `code=NO_ROOT_CAUSE_CANDIDATE` 且不写事件/候选）。`celery_app.py` 末尾注册 `from . import correlation`；`api/routers/tasks.py` 的 `TASK_DISPATCH` 注册 `ROOT_CAUSE_ANALYSIS → run_correlation_analysis`。`tests/test_correlation.py` 新增 TR3.1–TR3.3（播种检测运行 + eager dispatch）：任务生命周期 RUNNING→SUCCEEDED、持久化事件/候选且 rank 连续、无异常降级为 NO_ROOT_CAUSE_CANDIDATE，全绿。

---

## Task 4: API 路由 + Pydantic schemas + 实体名解析

- **Status:** completed
- **Priority:** high
- **Depends On:** Task 3
- **Maps to AC:** AC1, AC8, AC9（后端）, AC12
- **Read-first:**
  - [backend/aiops_platform/api/routers/detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/detection.py)（端点风格、创建任务 + 轮询模式、`EntityMapping` 解析 `subject_name` 的写法）
  - [backend/aiops_platform/api/schemas.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py)（`DetectionResultOut` 等 Out schema 模式）
  - [backend/aiops_platform/main.py](file:///d:/code/medium/AIOps/backend/aiops_platform/main.py#L7-L38)（router 注册）
- **Implementation Notes:**
  - 新建 `backend/aiops_platform/api/routers/correlation.py`，前缀 `/api/correlation`：
    - `POST /runs`：body `{detection_run_id}` → 创建 `TaskRun`(type=`ROOT_CAUSE_ANALYSIS`, input_refs) → `run_correlation_analysis.delay(task_id)` → 返回 `{task_id}`。
    - `GET /runs`：分页列出 `CorrelationRun`（含关联 task 状态）。
    - `GET /runs/{correlation_run_id}`：详情，含事件列表 + 候选列表。
  - 在 `api/schemas.py` 新增 `CorrelationRunOut`、`AnomalyEventOut`、`RootCauseCandidateOut`；候选/事件的 `entity_id` 解析出外部实体名（`entity_name`），与 DetectionView 的 `subject_name` 做法一致，便于前端可读。
  - 在 `main.py` import 并 `include_router(correlation.router)`。
- **Task-local Test Requirements:**
  - TR4.1（rule, AC1）：`POST /api/correlation/runs` 返回 202/200 与 `task_id`，随后任务完成。
  - TR4.2（rule）：`GET /api/correlation/runs/{id}` 返回的候选包含 `entity_name`（外部名，如 payment-db），不是原始 `ent_`。
  - TR4.3（rule）：`GET /api/correlation/runs` 分页可用，空库返回空列表不报错。
- **Completion Evidence:** 新建 `backend/aiops_platform/api/routers/correlation.py`（`POST /runs` 202 创建并分发任务、`GET /runs` 分页列表、`GET /runs/{id}` 详情含 events+candidates，经 EntityMapping 解析 `entity_name` 与 `participant_names`，运行不存在返回 404）；`api/schemas.py` 新增 `CorrelationRunCreate/Out/ListOut`、`AnomalyEventOut`、`RootCauseCandidateOut`、`CorrelationRunDetailOut`；`main.py` 注册 `correlation.router`。`tests/test_correlation.py` 新增 TR4.1–TR4.3（client fixture）：POST 返回 task_id 且任务完成、详情候选含外部实体名 payment-db 且 404 处理正确、列表分页空库安全，全绿。

---

## Task 5: Hit@1 端到端评测测试（检测 → 关联 → 候选排序）

- **Status:** completed
- **Priority:** high
- **Depends On:** Task 3（或 Task 4）
- **Maps to AC:** AC8
- **Read-first:**
  - [backend/tests/test_detection.py](file:///d:/code/medium/AIOps/backend/tests/test_detection.py)（加载 core_scenario、触发检测的现有模式）
  - [backend/tests/conftest.py](file:///d:/code/medium/AIOps/backend/tests/conftest.py)（`assets_dir` fixture 是唯一可读 `expected/` 的位置）
  - [docs/aiops_test_assets_v1/expected/root_cause_expected.json](file:///d:/code/medium/AIOps/docs/aiops_test_assets_v1/expected/root_cause_expected.json)
- **Implementation Notes:**
  - 新建 `backend/tests/test_correlation.py`（或追加到现有文件）：
    - 复用 Stage 2 方式把 `core_scenario` 数据集导入内存库、构建图快照、跑 `statistical_zscore` 检测拿到 `detection_run_id`。
    - 调用关联分析（直接调 task 或经 API，eager 执行）。
    - 读取候选 `rank=1` 的 `entity_id` → 经 `EntityMapping`（`source_id=dataset_version_id`）解析外部名 → 断言 == `root_cause_expected.json` 的 `root_cause`（`payment-db`）。
  - 读取 expected JSON 必须通过 `assets_dir` fixture，不得在业务代码中引用。
- **Task-local Test Requirements:**
  - TR5.1（rule, AC8）：端到端执行后，`rank=1` 候选外部实体名 == `payment-db`。
  - TR5.2（rule, AC8 健壮性）：同时断言影响路径上的实体（order-service / payment-service / api-gateway）出现在候选列表中（非空），但不强制其精确排名（避免过度拟合）。
- **Completion Evidence:** 在 `tests/test_correlation.py` 新增 `test_tr5_1_hit_at_one_payment_db`：经 API 导入 core_scenario → 构图 → statistical_zscore 检测 → 关联分析（eager），通过 `assets_dir` fixture 读取 `root_cause_expected.json`，断言 rank=1 候选 `entity_name == expected.root_cause_entity == "payment-db"`；并断言 `expected.impacted_entities` 全部出现在候选列表，且若检测器误报 inventory-service 为异常，根因排名仍优于它（不过度拟合）。`pytest -q` 45 passed。另在真实 MySQL/Redis/Celery 上复跑完整链路：rank1 payment-db score 40.98，HIT@1 PASS。

---

## Task 6: 前端最小只读页（关联分析）

- **Status:** completed
- **Priority:** medium
- **Depends On:** Task 4
- **Maps to AC:** AC9, AC12
- **Read-first:**
  - [frontend/src/api/detection.ts](file:///d:/code/medium/AIOps/frontend/src/api/detection.ts)（API client 模式）
  - [frontend/src/views/DetectionView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DetectionView.vue)（页面结构 + 复用全局 `.panel`/`.tbl`/`.badge`/`.kv`）
  - [frontend/src/router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts)、[frontend/src/App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue)（路由 + 导航）
  - [frontend/src/utils/format.ts](file:///d:/code/medium/AIOps/frontend/src/utils/format.ts)（`shortId`/`statusMeta`）
- **Implementation Notes:**
  - 新建 `frontend/src/api/correlation.ts`：`listRuns()`、`getRun(id)` 类型与后端 schema 对齐（含 `entity_name`）。
  - 新建 `frontend/src/views/CorrelationView.vue`：
    - 上方面板：关联运行列表（运行 ID 截断 + 悬浮全称、来源检测运行、状态徽章、候选数）。
    - 选中运行后：异常事件面板（时间窗、参与实体名）+ 根因候选表（排名 / 实体名 / 分数 / 证据摘要 / 不确定性）。
    - 全程只读，复用全局样式基线，不新增依赖、不引入图表。
  - 在 `router/index.ts` 加路由 `/correlation`，在 `App.vue` 导航加「关联」入口。
- **Task-local Test Requirements:**
  - TR6.1（rule, AC9）：`npm run build`（含 vue-tsc）通过。
  - TR6.2（rule, AC9/AC12）：浏览器访问 `/correlation`，运行列表与选中运行的事件/候选渲染正常，无控制台报错，样式与其他页一致。
- **Completion Evidence:** 新建 `frontend/src/api/correlation.ts`（`listRuns`/`getRun` 及类型，含 `entity_name`/`participant_names`）；新建 `frontend/src/views/CorrelationView.vue`（只读：运行列表面板 + 选中运行的事件面板 + 候选排序表，rank1 高亮，复用全局 `.panel`/`.tbl`/`.badge`/`.kv` 与 `shortId`，无新增依赖、无图表）；`router/index.ts` 增加 `/correlation` 路由，`App.vue` 导航增加「关联」入口。`npm run build`（vue-tsc + vite）通过，48 模块。浏览器验证（vite :5173）：导航含「关联」、列表显示运行、候选表 rank1=payment-db(score 40.98)、控制台零错误——4/4 PASS。

---

## Task 7: 端到端冒烟 + 隔离检查 + 验收证据汇总

- **Status:** completed
- **Priority:** high
- **Depends On:** Task 1–6
- **Maps to AC:** AC10, AC12
- **Implementation Notes:**
  - 全量 `pytest -q`（backend）必须绿。
  - 隔离检查：`backend/aiops_platform` 不 `import thesis-code`；业务代码不写 `docs/.../expected/`（grep）。
  - 浏览器走查「检测 → 关联 → 候选」链路（前端触发或 API 直连），确认 payment-db 排第 1，截图留证。
  - 汇总各 Task 的 Completion Evidence，确保所有 rule AC 有通过证据、rubric AC（AC11/AC12）有评分与依据。
- **Task-local Test Requirements:**
  - TR7.1（rule, AC10）：`pytest` 全绿；grep 无 `thesis-code` 导入、无对 `expected/` 的写入。
  - TR7.2（rule）：浏览器链路走查无控制台报错，候选 rank=1 显示 payment-db。
- **Completion Evidence:** 全量 `pytest -q`（backend）→ 45 passed（原 27 + Stage 3 新增 18），全程绿。隔离检查（grep `backend/aiops_platform`）：无 `thesis-code`/`thesis_code` 导入；无 `expected/` 路径引用（业务代码不读写 expected，仅测试经 `assets_dir` fixture 读取，且既有 `test_ac7_expected_isolation` 持续覆盖 modules/detection + tasks + api）。浏览器链路走查「检测 → 关联 → 候选」：前端 `/correlation` 页渲染真实数据，rank1=payment-db，控制台无错误（4/4 PASS）。**AC11（可解释性）自评分 2**：打分公式在 `ranker.py` 注释中清晰列出（depended_by_count / is_sink / onset_bonus / normalized_anomaly_score / has_early_alert）且每个加项对应一条 evidence（metric/topology/event）。**AC12（一致性）自评分 2**：无随机数、排序按 `(-score, entity_id)` 稳定，重复运行排名一致（TR2.6），前端样式复用全局基线与其他页一致。所有 rule AC 有通过证据，rubric AC 均 ≥1。

---

## 队列排空定义

队列仅当全部任务 ∈ {completed, cancelled} 且无 pending/in_progress/blocked、每个 cancelled 项有用户批准、且 AC 覆盖完整时才算排空（参见 spec-mode 工作流）。
