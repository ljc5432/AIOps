# Stage 3 规格：异常关联与根因候选分析（M4）

> 阶段：Stage 3 · 模块：M4 · 上游：Stage 2（M3 异常检测）、Stage 1（M2 数据处理与拓扑）· 下游：Stage 4（M6 智能诊断）、Stage 5（M8 前端故障分析）

## 1. 背景与问题

Stage 2 的异常检测引擎（M3）已能按 `entity_id + time_window` 输出逐条异常结果（`DetectionResult`：异常分数、预测标签、检测对象）。但单条检测结果之间是孤立的——平台尚不能回答：

- 这一批异常是否属于同一次故障事件？
- 异常之间在时间上谁先谁后、是否同步？
- 在服务拓扑上异常实体之间是否存在调用/依赖路径？
- 哪个实体最可能是根因，依据是什么？

按 [2-3 §2.3.5 M4](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-3核心功能模块与开发任务分配.md#L148-L188) 的定位，**M4 负责分析异常之间的关系**，与 M3「识别异常对象」严格分离。Stage 3 交付 M4 的最小可验证闭环。

## 2. 目标

1. 将一次检测运行（`detection_run`）中的异常结果组织为具有业务意义的**异常事件**（`ae_`）。
2. 结合**时间信息**与**服务拓扑**分析异常之间的关联关系，产出可解释的关联依据。
3. 生成并排序**根因候选**（`rcc_`），记录每个候选的分数、排名、证据引用与不确定性。
4. 以 `core_scenario` 的可信根因真值（`root_cause_expected.json`）为基准，自动化验证候选排序的正确性（Hit@1）。
5. 提供后端 API + 异步任务 + 最小只读前端页，使「检测 → 关联 → 根因候选」链路可演示、可回归。

## 3. 非目标（Non-Goals）

- 不实现 LangGraph 智能诊断 / 诊断报告生成（M6，Stage 4）。Stage 3 只输出 M6 将消费的「异常事件 + 关联 + 候选 + 证据」诊断上下文 bundle，不执行诊断推理。
- 不实现完整 M8 前端可视化图表（Stage 5）。本阶段前端仅为最小只读展示。
- 不引入图数据库、因果推断模型、实时流处理或自动修复（见 V0.3 README 修订说明第 9 条）。
- 不修改 M3 检测引擎或 M2 数据处理的既有逻辑与表结构；M4 只读消费其产物，不反向写入检测表。
- 不虚构定量指标；缺少可信根因标签的场景只做定性候选说明，不输出 Precision/F1/Hit@K（见 V0.3 第 8 条）。

## 4. 功能需求（FR）

- **FR1 输入消费**：给定 `detection_run_id`，M4 读取该次检测的全部 `DetectionResult`（`subject_id`=`ent_`、`start_time`/`end_time`、`anomaly_score`、`predicted_label`、`source_refs`），并通过 `dataset_version_id` 获取对应 `GraphSnapshot`、`EntityMapping` 与 `MetricRecord`。
- **FR2 异常事件组织**：将同一分析窗口内时间相邻/重叠的异常检测结果聚合为异常事件（`ae_`），记录事件时间窗、参与实体集合、严重度、来源检测运行。异常事件的参与实体必须等于该次运行中 `predicted_label=ANOMALOUS` 的 `subject_id` 集合（无遗漏、无凭空新增）。
- **FR3 时间关联分析**：计算异常对象之间的发生时间、持续时间与先后关系，产出关联关系（如「先于 / 同步 / 滞后于」），并持久化或在事件上可查询。
- **FR4 拓扑关联分析**：基于该数据集的 `GraphSnapshot`（节点/边）判断异常实体之间是否存在调用/依赖路径，产出拓扑关联依据。无图快照时优雅降级（见 FR6）。
- **FR5 多源证据整合（best-effort）**：为候选根因收集运行证据，至少包含**指标偏离证据**（来自 `MetricRecord`）；日志 / 链路 / 事件仅在数据集中存在时纳入，不存在时**不得虚构**。
- **FR6 根因候选生成与排序**：基于时间先后、拓扑位置（入度/异常传播方向）、异常分数与证据，对候选实体打分排序（`rcc_`），输出 `rank`（从 1 连续递增）、`score`、证据引用、不确定性说明。无异常时不产生候选。
- **FR7 结果解释**：每个候选记录证据来源、关联依据、不确定性；输出明确标注为「根因候选」，不得表述为已确认的真实根因。
- **FR8 API**：提供 `POST` 触发关联分析、查询分析运行列表/详情、查询异常事件、查询根因候选的接口，风格与现有检测 API（`/api/detection/*`）一致；关联分析通过 `detection_run_id` 消费 M3 产物，与检测解耦。
- **FR9 任务生命周期**：使用 Celery 异步任务，任务类型 `ROOT_CAUSE_ANALYSIS`（内部包含事件关联子步骤），状态与事件历史走统一 `TaskRun`/`TaskEvent`；无候选时 `status=SUCCEEDED` 且 `business_result_code=NO_ROOT_CAUSE_CANDIDATE`；遵循 [0-4 任务生命周期规范](file:///d:/code/medium/AIOps/docs/Part-0-项目总体规范/0-4任务生命周期与统一错误处理规范_V0.3.md)。
- **FR10 最小只读前端页**：新增一个只读页面，展示关联运行列表，以及某次运行的异常事件与根因候选排序（排名 / 分数 / 证据 / 不确定性）；复用现有全局样式基线，不含图表与写操作。
- **FR11 排序正确性评测**：在 `core_scenario` 上执行端到端「检测 → 关联 → 候选排序」后，候选 `rank=1` 的实体经 `EntityMapping` 解析须为 `payment-db`，与 `root_cause_expected.json` 一致（Hit@1），并由 pytest 自动化验证。

## 5. 非功能需求（NFR）

- **NFR1 依赖受控**：不新增运行时依赖（除非确有必要并经确认）；不引入图数据库 / 因果推断框架。
- **NFR2 隔离**：后端代码不 `import thesis-code`；`docs/.../expected/` 仅由测试读取，业务代码不写入。
- **NFR3 测试**：后端测试使用内存 sqlite + Celery eager，`pytest` 全绿。
- **NFR4 前端构建**：`npm run build`（含 `vue-tsc` 类型检查）通过。
- **NFR5 解耦**：关联分析通过 `detection_run_id` 消费 M3 产物，不修改检测表；与检测请求不强制自动耦合（可在 e2e 中按序调用演示链路）。
- **NFR6 可复现**：候选排序算法确定性可复现（相同输入 → 相同排序）。

## 6. 约束与依赖

- **上游产物**：Stage 2 `DetectionResult` / `DetectionRun`；Stage 1 `GraphSnapshot` / `GraphNode` / `GraphEdge` / `EntityMapping` / `MetricRecord` / `DatasetVersion`。
- **规范**：遵循 [0-3 ID 前缀](file:///d:/code/medium/AIOps/docs/Part-0-项目总体规范/0-3全局数据规范与数据标准化设计_V0.3.md)（`ae_` 异常事件、`rcc_` 根因候选）与 0-4 任务生命周期 / 错误处理规范。
- **真值数据**：`docs/aiops_test_assets_v1/expected/root_cause_expected.json`（根因 `payment-db`、`fault_kind=DATABASE_CONNECTION_POOL_EXHAUSTION`、影响路径 `api-gateway → order-service → payment-service → payment-db`）；`detection_ground_truth.csv`（`fault_role` / `is_fault_related` 列）。
- **环境**：单测 sqlite + eager；端到端使用 MySQL 3308 + Redis 6379 + Celery worker（与 Stage 2 一致）。

## 7. 假设与开放问题

- **假设 A1（触发方式）**：关联分析通过 API 手动触发（给定 `detection_run_id`），不自动耦合进检测请求；「检测 → 关联 → 候选」链路在 e2e 测试与前端演示中按顺序调用。是否需要自动联动留到 Stage 5 系统集成。
- **假设 A2（证据源）**：`core_scenario` 仅有 metrics + topology，无 logs / traces / events；证据整合对缺失源优雅降级，不伪造。
- **假设 A3（前端范围）**：本阶段前端为最小只读页，完整 M8 可视化图表属 Stage 5。
- **开放问题 Q1**：M4 输出的「诊断上下文 bundle」结构是否需与未来 M6 提前对齐？Stage 3 先定义稳定的「异常事件 + 关联 + 候选 + 证据引用」结构供 M6 消费；若 M6（Stage 4）需要额外字段，届时按需求变更流程增补，不阻塞 Stage 3 验收。

## 8. 验收标准（Acceptance Criteria）

类型仅为 `rule`（可客观验证的二元条件）或 `rubric`（带阈值的评估维度）。

- **AC1（rule）**：存在 `POST /api/correlation/runs` 接口，接受 `detection_run_id`，返回 `task_id`；该任务类型为 `ROOT_CAUSE_ANALYSIS`，并产生 `TaskRun` + `TaskEvent` 状态历史（含 `RUNNING → SUCCEEDED`）。**证据**：pytest 调用接口并查询任务表。
- **AC2（rule）**：对含异常的 `detection_run` 执行分析后，持久化至少 1 条异常事件（ID `ae_` 前缀），事件记录时间窗、参与实体列表、来源 `detection_run_id`。**证据**：pytest 查询 DB。
- **AC3（rule）**：异常事件的参与实体集合等于该 `detection_run` 中 `predicted_label='ANOMALOUS'` 的 `subject_id` 集合（无遗漏、无凭空新增）。**证据**：pytest 集合比对。
- **AC4（rule）**：持久化根因候选（ID `rcc_` 前缀），字段含 `rank`、`score`、`entity_id`、证据引用、不确定性说明；同一分析运行内 `rank` 从 1 连续递增、无重复无缺号。**证据**：pytest。
- **AC5（rule）**：每个候选的 `evidence` 至少包含一项拓扑或指标依据，且不引用数据集中不存在的源（无 logs/traces 时不得出现伪造的日志/链路证据）。**证据**：pytest + 代码审查。
- **AC6（rule）**：当数据集无可用图快照时，分析仍成功并产出候选（降级为时间 + 分数排序），不抛错；任务终态 `SUCCEEDED`。**证据**：pytest 构造无图数据集。
- **AC7（rule）**：对无异常的 `detection_run` 执行分析，任务 `status=SUCCEEDED`、`business_result_code=NO_ROOT_CAUSE_CANDIDATE`，不产生异常事件与候选。**证据**：pytest。
- **AC8（rule）**：Hit@1 评测——`core_scenario` 端到端（检测 → 关联 → 候选排序）后，候选 `rank=1` 的 `entity_id` 经 `EntityMapping` 解析为 `payment-db`，与 `root_cause_expected.json` 的 `root_cause` 一致。**证据**：pytest 读取 expected JSON 断言。
- **AC9（rule）**：前端存在只读关联分析页，能列出分析运行并展示某运行的异常事件与候选排序（排名 / 分数 / 证据 / 不确定性），浏览器无控制台报错；`npm run build` 通过。**证据**：构建日志 + 浏览器实测。
- **AC10（rule）**：后端 `pytest` 全绿；`backend/aiops_platform` 不 `import thesis-code`、不写 `docs/.../expected/`。**证据**：pytest 输出 + grep。
- **AC11（rubric）**：**排序可解释性**——候选打分依据在代码中清晰表达，与 AC5 的 evidence 一一对应，不确定性有明确说明。量表 0–2：0=黑箱无说明；1=有部分说明但与证据对应不完整；2=依据清晰且与证据一一对应。**通过阈值 ≥1**。**证据**：代码 + 本规格。
- **AC12（rubric）**：**平台一致性**——API 风格、任务生命周期、前端样式与现有平台（检测 API / 统一任务 / 全局样式基线）一致，无突兀不一致。量表 0–2：0=明显不一致；1=基本一致有少量偏差；2=高度一致。**通过阈值 ≥1**。**证据**：代码审查 + 浏览器实测。
