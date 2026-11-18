# AIOps Stage 2 异常检测引擎 - 产品需求文档（PRD）

## Overview
- **Summary**：在 Stage 1 已标准化的业务数据之上，落地 M3 异常检测引擎：建立统一检测器接口与检测器版本管理，实现至少一种可在真实标准化数据上运行的基础检测方法，执行检测任务并持久化检测结果，在实际标签可用时完成预测-真值对照与基础评价，并对原研究模型（CTRE-VCRH / RAMS-GAD）的适用性给出基于证据的评估结论。
- **Purpose**：为 Stage 3 异常关联/根因候选提供可消费的异常分数、预测标签与检测对象产物，并满足 `docs/aiops_test_assets_v1` 对 Stage 2 的验收契约。
- **Target Users**：后端/算法开发者（通过 API 与检测结果消费）、前端用户（查看检测结果与评价）。

## Goals
- 建立统一检测器接口（一致 `detect` 签名）与检测器注册表，检测器版本可追溯（ID 前缀 `det_` / `dver_`）。
- 实现 ≥1 种基础异常检测方法，能在 `core_scenario` 等真实标准化数据上运行，输出异常分数、预测标签、检测对象。
- 检测任务走 Celery + 统一 TaskRun 生命周期（`DETECTION` 类型），结果持久化到 `DetectionRun` / `DetectionResult`。
- 预测结果能与 `expected/detection_ground_truth.csv` 的 `(timestamp, entity_id)` 粒度对齐，并在测试侧完成 Precision / Recall / F1 / AUC-ROC / AUC-PR 评价。
- 对 CTRE-VCRH、RAMS-GAD 给出基于实际数据的适用性评估结论（适配，或明确不在本期适配并说明理由）。
- 提供最小可用的检测结果查询 API 与前端展示。

## Non-Goals
- 不实现异常事件关联 / 根因候选（M4，Stage 3）；不把检测结果组织为异常事件（`ae_`）。
- 不复现论文全量实验，不迁移全部研究模型，不为追求数量引入效果重复的检测器。
- 不做边级 / 图级检测（Part-1.4：首期优先节点级；边级需专项适配、图级需可靠标签）。
- 不让业务代码 / 模型 / Agent 读取 `expected/` 下真值（仅测试 / 离线评价脚本可读）。
- 不导入 `thesis-code/`（只读备份，仅作评估参考）。
- 不做模型训练流水线 / 用户上传模型权重管理（本期检测器为代码注册 + 配置版本，不托管外部模型文件）。
- 不做完整商业级检测前端（M8 完整页在 Stage 5）。

## Background & Context

**Stage 1 已提供的可消费产物**（已独立审查通过）：
- 标准化指标可按 `dataset_version_id + entity_id + metric_name + [start,end]` 查询（`MetricRecord`，`event_time` UTC）。
- `Entity`（内部 `ent_` ID）与 `EntityMapping`（外部标识 → 内部 ID，按 source 作用域）已建立；`payment-db` 等外部 id 可映射到内部 `ent_`。
- 真值标签表 `GroundTruthLabel` 与特征表物理隔离（无外键），仅由预置 Adapter 从数据集文件（非 `expected/`）写入。
- 任务生命周期基类 `tasks/base.py`：`execute_managed_task(task_id, business_fn)`，`business_fn(db, task) -> (result_code, output_refs)`；`dispatch_task` 在入队前记录 QUEUED，保证 eager/async 均形成 ≥4 个状态事件。
- `TaskType.DETECTION`、`BusinessResultCode.ANOMALY_DETECTED` / `NO_ANOMALY_DETECTED` 已在 `core/enums.py` 定义，可直接复用。

**真值契约**（`docs/aiops_test_assets_v1/expected/detection_ground_truth.csv`，仅测试可读）：
- 列：`scenario_id,timestamp,entity_id,anomaly_label,fault_role,is_anomalous,is_fault_related`。
- 粒度：`(scenario_id, timestamp, entity_id)`，1 分钟粒度。
- 标签：`anomaly_label ∈ {NORMAL, ANOMALOUS}`；`fault_role ∈ {NONE, IMPACTED, ROOT_CAUSE}`。
- `core_scenario`（SC-001）：5 实体（api-gateway、order-service、payment-service、inventory-service、payment-db），窗口 2026-01-15 10:00–10:14 UTC（15 个时间点）；10:00–10:04 全部 NORMAL，10:05–10:14 异常窗口（payment-db=ROOT_CAUSE，api-gateway/order-service/payment-service=IMPACTED，inventory-service=NORMAL）。
- Stage 1 标准化 metrics 可在此粒度查询（`entity_id + event_time`），检测主体需对齐此粒度。

**Part-0.3 关键约定**：
- ID 前缀：`det_`（检测器）、`dver_`（检测器版本）、`drun_`（检测运行）、`dres_`（检测结果）、`af_`/`ae_`（异常发现/事件，属 Stage 3）。
- §9.1 Detection Result 概念字段：`detection_result_id, detection_run_id, subject_type, subject_id, start_time, end_time, raw_score, anomaly_score(适用), predicted_label(适用), detector_version_id` + 来源引用；图检测器额外关联图快照/节点，非图检测器不需要。
- §8.1 标签取值：真值 `NORMAL/ANOMALOUS/UNKNOWN/NOT_APPLICABLE`；预测 `NORMAL/ANOMALOUS/UNDECIDED`；`UNKNOWN`/`UNDECIDED` 均不等于 `NORMAL`。
- §7.5 节点特征：按实体 + 时间窗口聚合；缺失特征不得默认填 0，需记录缺失状态 / 填充策略。
- §7.7 / §7.9：非图检测器可直接读标准化时间序列，无需先构图；无拓扑不影响非图检测。
- §8.4 标签防泄漏：真实标签不得作为推理特征；评估用真值不得提前提供给算法。
- §14 评价指标（异常检测）：Precision、Recall、F1、PR-AUC/AP、AUROC，需有匹配粒度的异常标签。

**研究资产审计结论**（Part-1.3 / Part-1.4，驱动"评估研究模型适用性"交付）：
- CTRE-VCRH：多层级图异常检测，借鉴关系建模，但原数据集（Reddit/Weibo 等）与 AIOps 微服务数据在特征/标签/图结构/时间组织上差异大；需业务图结构、特征和标签经过适配验证方可复用。
- RAMS-GAD：不完整观测条件下鲁棒检测；需业务数据存在可识别的属性缺失及观测掩码，当前数据缺失模式未验证。
- 审计明确：原研究模型不强制迁移为核心引擎；`thesis-code/` 只读备份；所有能力结论需证据驱动，未验证不得提前认定可用。
- 适配优先级（Part-1.4.3）：节点异常检测=高；不完整观测鲁棒检测=中（取决于缺失模式）；边级/图级=中；多层级融合=低。

## Functional Requirements
- **FR-1 统一检测器接口与注册**：定义 `BaseDetector` 抽象接口（一致的 `detect` 签名：输入特征与配置 → 输出带 subject/score/label 的结果列表）；提供检测器注册表（`detector_key` → 实现）；可枚举可用检测器；非法 key 触发明确错误。
- **FR-2 检测器版本管理**：持久化 `Detector`（`det_`）与 `DetectorVersion`（`dver_`）；每次检测运行引用 `detector_version_id`；配置与代码版本可追溯。
- **FR-3 基础检测方法（统计基线）**：实现非图统计基线检测器（z-score / 自适应阈值，标准库实现），在 entity×metric 时间序列上输出 `anomaly_score` 与 `predicted_label`。
- **FR-4 第二检测器（传统机器学习基线）**：实现基于 IsolationForest 的实体-时间特征向量检测，作为对比基线（依赖 scikit-learn），与统计基线在相同数据与评价协议下可对比。
- **FR-5 特征构建**：从标准化 `MetricRecord` 按 `entity + 时间窗口` 聚合特征向量；与真值 1 分钟粒度对齐；缺失特征不默认填 0，记录缺失指示 / 填充策略。
- **FR-6 检测任务执行**：`POST` 创建 `DetectionRun`，走 `DETECTION` Celery 任务；流程为加载数据 → 构建特征 → 调用检测器 → 写 `DetectionResult`；设置 `business_result_code`（`ANOMALY_DETECTED` / `NO_ANOMALY_DETECTED`）与 `output_refs`（含 `detection_run_id`）。
- **FR-7 检测结果持久化与查询**：`DetectionResult` 含 Part-0.3 §9.1 字段；提供 `GET` 列表 / 详情 / 结果查询（可按 entity / predicted_label 过滤）。
- **FR-8 预测-真值对照与评价**：提供纯函数 `compute_metrics`（输入预测行 + 真值行，无文件 IO、不读 `expected/`），输出 Precision / Recall / F1 / AUC-ROC / AUC-PR；匹配粒度 `(timestamp, entity_id)`，内部 `ent_` 经 `EntityMapping` 对齐真值外部 id；测试侧读取 `expected/detection_ground_truth.csv` 完成对照。
- **FR-9 研究模型适用性评估**：产出 CTRE-VCRH / RAMS-GAD 针对实际数据（数据规模、标签、图结构、缺失观测）的适用性评估结论文档，明确本期是否适配及理由。
- **FR-10 最小前端展示**：检测运行列表 + 结果查看（检测对象、异常分数、预测标签）。
- **FR-11 不破坏 Stage 0/1**：现有 API 与测试保持通过。

## Non-Functional Requirements
- **NFR-1 规范一致性**：ID 前缀遵循 Part-0.3（`det_`/`dver_`/`drun_`/`dres_`）；标签取值遵循 §8.1；`DetectionResult` 字段遵循 §9.1；结果可追溯到输入数据集版本与检测器版本。
- **NFR-2 真值隔离**：业务 / 模型 / Agent 代码不得读取 `docs/aiops_test_assets_v1/expected/`；仅 `backend/tests/` 可读；以 grep 测试强制（同 Stage 1 AC-10）。
- **NFR-3 最小依赖新增**：仅新增 `scikit-learn`（IsolationForest 基线 + 评价指标 `roc_auc_score` / `average_precision_score`）；统计检测器与特征构建用标准库；不引入 pandas（数值处理经 sklearn 传递依赖的 numpy，不直接依赖 pandas）。写入 `backend/requirements.txt`。
- **NFR-4 可测试性**：核心逻辑可用 pytest（sqlite + eager）覆盖代表性正常与失败场景；不依赖 MySQL；不依赖外网。
- **NFR-5 不破坏 Stage 0/1**：现有 health/task/dataset API 与既有测试保持通过；`npm run build` 通过。
- **NFR-6 不读 `thesis-code/`**：业务代码无 `thesis-code` 导入；评估文档仅引用审计结论与实际数据事实。
- **NFR-7 标签防泄漏**：检测器推理输入仅来自标准化指标；真值标签不进入特征（Part-0.3 §8.4）。

## Constraints
- **Technical**：复用 Stage 0/1 栈（FastAPI + SQLAlchemy 2.x + Celery）；检测实现放 `modules/detection/`（目录已存在空占位）；Celery 任务放 `tasks/detection.py` 并注册到 `TASK_DISPATCH`；新增 DB 模型须确保被 `Base.metadata.create_all` 收录（测试 `conftest` 与生产初始化均生效）。
- **Business**：遵循 Part-0.3（数据 / 检测结果 / 标签规范）、Part-0.4（任务生命周期 / 错误处理）、Part-2.3（M3 职责）、Part-2.5（Stage 2 交付与验收）、Part-1.4（研究资产复用决策）。
- **Dependencies**：`scikit-learn`（新增运行时依赖）；测试资产 `docs/aiops_test_assets_v1/` 只读不修改。
- **Scope**：`thesis-code/` 只读备份，禁止导入或纳入构建；不修改 `docs/` 设计文档（除非实现与文档冲突且经确认）。

## Assumptions
- 检测主体（subject）首期为 `ENTITY_TIME_WINDOW` 粒度（entity × 1-min 时间窗），与 `detection_ground_truth.csv` 对齐；metric 级信号可作为 `raw_score` 来源，但不单独做 metric 级评价。
- `core_scenario` 已由 Stage 1 导入并可按 `dataset_version_id` 查询；检测任务直接读 `MetricRecord`（DB 会话内），不经过 HTTP。
- 内部 `ent_` 与真值外部 `entity_id` 经 `EntityMapping` 对齐（`source_namespace`/`external_entity_id`）。
- 评价在测试 / 离线脚本侧进行（读取 `expected/`）；业务 API 不读取 `expected/`。
- 检测阈值可配置，并给出合理默认值；不追求 SOTA 指标，基线在小样本上的表现以"能检出已知异常窗口 + 指标可计算"为准。
- 检测默认时间窗口 = 数据集全部覆盖范围；可由配置指定子窗口。

## Acceptance Criteria

### AC-1: 统一检测器接口与注册表
- **Type**: `rule`
- **Given**: 检测模块初始化
- **When**: 枚举可用检测器并选择执行
- **Then**: 至少 2 个检测器（统计基线 + IsolationForest）已注册，均实现统一接口；每个有 `detector_key` 与 version；可按 key 选择；非法 key 触发明确错误
- **Pass Condition**: 注册表返回 ≥2 个检测器；统一抽象接口存在；非法 key 不静默降级
- **Evidence**: pytest 断言

### AC-2: 基础检测在真实数据上运行并产出结果
- **Type**: `rule`
- **Given**: `core_scenario` 已导入（Stage 1 夹具 / 冒烟数据）
- **When**: 用统计基线检测器对该 `dataset_version` 执行检测（默认全窗口）
- **Then**: 生成 `DetectionResult`，覆盖 entity×timestamp 网格（core_scenario = 5×15 = 75）；每条含 `subject_type=ENTITY_TIME_WINDOW`、`subject_id`（内部 entity_id）、`start_time`/`end_time`、`raw_score`、`anomaly_score`、`predicted_label ∈ {NORMAL, ANOMALOUS}`
- **Pass Condition**: 结果数 = 75；字段齐全；`payment-db` 在异常窗口（10:05–10:14）至少 1 个时间点 `predicted_label=ANOMALOUS`
- **Evidence**: pytest 断言计数、字段与异常窗口检出

### AC-3: 检测任务生命周期可追溯
- **Type**: `rule`
- **Given**: 触发一次 `DETECTION` 任务
- **When**: 查询任务详情
- **Then**: 经历 PENDING→QUEUED→RUNNING→SUCCEEDED；`business_result_code=ANOMALY_DETECTED`（core_scenario 有异常）；`output_refs` 含 `detection_run_id`；TaskEvent ≥4
- **Pass Condition**: 事件序列与终态正确；`output_refs` 非空且含运行引用
- **Evidence**: pytest 断言事件序列与终态

### AC-4: 检测结果持久化与查询
- **Type**: `rule`
- **Given**: 检测运行完成
- **When**: `GET /api/detection/runs/{id}/results`（可带 entity / predicted_label 过滤）
- **Then**: 返回该运行的 `DetectionResult`，字段与入库一致；过滤生效
- **Pass Condition**: HTTP 返回记录数与库内一致；按 entity / label 过滤后子集正确
- **Evidence**: pytest + 冒烟 HTTP 调用

### AC-5: 预测与真值粒度对齐
- **Type**: `rule`
- **Given**: core_scenario 检测结果 + `expected/detection_ground_truth.csv`
- **When**: 按 `(timestamp, entity_id)` 连接（内部 `ent_` 经 `EntityMapping` 映射到外部 id）
- **Then**: 检测覆盖范围内的预测行均可匹配到真值行，无多余悬空键；匹配行数 = 预测主体数
- **Pass Condition**: 连接覆盖率 = 100%（在检测覆盖的时间 / 实体范围内）
- **Evidence**: pytest 断言连接覆盖率

### AC-6: 评价指标计算
- **Type**: `rule`
- **Given**: 对齐后的预测与真值
- **When**: 调用 `compute_metrics`
- **Then**: 输出 `precision` / `recall` / `f1` / `auc_roc` / `auc_pr`，均为有限数值（PR/AUC ∈ [0,1]，P/R/F1 ∈ [0,1]）；函数为纯函数（无文件 IO、无 `expected/` 引用）
- **Pass Condition**: 指标合法；core_scenario 上 `recall > 0`（至少检出 1 个真值异常点）
- **Evidence**: pytest 断言指标值域与 recall>0

### AC-7: 真值目录隔离
- **Type**: `rule`
- **Given**: 业务代码与 Agent 工具目录
- **When**: 全仓搜索 `expected` 路径引用
- **Then**: 仅 `backend/tests/` 下引用 `docs/aiops_test_assets_v1/expected/`；`modules/detection`、`tasks`、`api` 不引用
- **Pass Condition**: Grep 确认业务代码无 `expected` 路径字面量
- **Evidence**: Grep 结果

### AC-8: 研究模型适用性评估结论
- **Type**: `rule`
- **Given**: 实际数据（core_scenario 规模 / 标签 / 图 / 缺失）与 Part-1.4 审计结论
- **When**: 查阅评估产物
- **Then**: 存在对 CTRE-VCRH 与 RAMS-GAD 的适用性评估，含数据适配分析与明确结论（本期是否适配）及理由；`thesis-code/` 未被 import
- **Pass Condition**: 评估文档存在且含两者结论；Grep 确认无 `thesis-code` 导入
- **Evidence**: 评估文档 + Grep 结果

### AC-9: 不破坏 Stage 0/1
- **Type**: `rule`
- **Given**: Stage 2 实现完成
- **When**: 运行全量 pytest 与前端构建
- **Then**: Stage 0/1 既有测试仍通过；现有 API 行为不变
- **Pass Condition**: 既有测试全绿；`npm run build` 通过
- **Evidence**: 测试输出 + 构建输出

### AC-10: 检测器接口与扩展友好性
- **Type**: `rubric`
- **Dimension**: 统一接口的解耦程度与新增检测器的成本
- **Scale**: 1-5
- **Anchors**: 1 = 检测器逻辑散落在任务 / 路由中，强耦合具体算法；3 = 有接口但注册 / 配置侵入核心；5 = 检测器实现统一接口 + 注册表 + 配置版本，新增检测器不改核心任务 / 路由代码
- **Pass Threshold**: >= 4
- **Evidence**: 审查 `modules/detection/`

### AC-11: 检测结果结构对 Part-0.3 的遵循度
- **Type**: `rubric`
- **Dimension**: `DetectionResult` 字段、标签取值、来源追溯、版本关联对 Part-0.3 §8 / §9 的遵循度
- **Scale**: 1-5
- **Anchors**: 1 = 字段 / 标签多处违反规范；3 = 核心字段对齐但缺来源追溯或版本关联；5 = `dres`/`drun`/`dver` 字段齐全、标签取值合规、结果可追溯到输入数据集版本与检测器版本
- **Pass Threshold**: >= 4
- **Evidence**: 审查检测模型与序列化

## Open Questions
- 无阻塞性问题。检测评价指标的持久化（是否入库 `DetectionEvaluation`）由实现阶段按需决定：首期可由测试 / 离线脚本计算并可选写入，业务 API 不读取 `expected/`。
