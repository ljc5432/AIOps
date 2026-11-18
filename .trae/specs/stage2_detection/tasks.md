# AIOps Stage 2 异常检测引擎 - 实施计划

> 实现顺序遵循依赖关系。每个任务含 task 级 Test Requirements（`rule` / `rubric`），并映射到 `spec.md` 的 AC。全部任务完成且通过后，进入 Review 阶段创建 `review.md`。

## Task 1: 依赖与枚举准备
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 将 `scikit-learn` 写入 `backend/requirements.txt`（带版本下限）并在 venv 安装验证。
  - 核对 `core/enums.py`：`TaskType.DETECTION` 与 `BusinessResultCode.ANOMALY_DETECTED` / `NO_ANOMALY_DETECTED` 已存在；仅在确有缺口时补充检测相关业务结果码（不预先扩展）。
- **Acceptance Criteria Addressed**: 支撑 AC-1 / AC-6 / AC-9（NFR-3 最小依赖）
- **Test Requirements**:
  - `rule` TR-1.1: `backend/requirements.txt` 含 `scikit-learn`；venv 内 `python -c "import sklearn"` 成功。
- **Completion Evidence**:
  - `backend/requirements.txt` 第 17-18 行已加入 `scikit-learn>=1.4`（带用途说明）。
  - venv 安装验证输出：`sklearn 1.9.1` / `numpy 2.5.4` / `scipy 1.18.1`，导入成功（TR-1.1 pass）。
  - 核对 `core/enums.py`：`TaskType.DETECTION`、`BusinessResultCode.ANOMALY_DETECTED`/`NO_ANOMALY_DETECTED` 均已存在，本期无需新增枚举。
- **Notes**: 不引入 pandas；numpy 随 sklearn 传递依赖即可。

## Task 2: 检测相关 DB 模型
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新增 `db/models_detection.py`：`Detector`（`det_`）、`DetectorVersion`（`dver_`）、`DetectionRun`（`drun_`，含 `detector_version_id` / `dataset_version_id` / 配置 / 起止时间 / 摘要计数）、`DetectionResult`（`dres_`，字段对齐 Part-0.3 §9.1：`detection_run_id` / `subject_type` / `subject_id` / `start_time` / `end_time` / `raw_score` / `anomaly_score` / `predicted_label` / `detector_version_id` / 来源引用；图快照/节点关联列可空，非图检测器留空）。
  - 可选新增 `DetectionEvaluation`（指标 JSON + 评价协议 + 匹配粒度），供测试 / 离线脚本写入。
  - 确保新模型被 `Base.metadata.create_all` 收录（在模型导入处注册，使 sqlite 测试与生产初始化均生效）。
- **Acceptance Criteria Addressed**: AC-11
- **Test Requirements**:
  - `rule` TR-2.1: `init_db()` 后对应表存在；ID 列前缀符合 `det_` / `dver_` / `drun_` / `dres_`；`DetectionResult` 字段覆盖 Part-0.3 §9.1。
  - `rubric` TR-2.2: 同 AC-11（检测结果结构规范遵循度）；scale 1-5；anchors 见 spec AC-11；threshold >= 4；evidence 审查模型定义。
- **Completion Evidence**:
  - 新建 `db/models_detection.py`：`Detector`/`DetectorVersion`/`DetectionRun`/`DetectionResult`/`DetectionEvaluation` 五个模型。
  - `db/session.py:53` 的 `init_db()` 已追加 `models_detection` 导入，确保 `create_all` 收录。
  - 验证（sqlite 内存库 `init_db()`）：共 21 张表，其中检测表 5 张：`detectors`/`detector_versions`/`detection_runs`/`detection_results`/`detection_evaluations`（TR-2.1 pass）。
  - `DetectionResult` 字段覆盖 §9.1（detection_run_id/subject_type/subject_id/start_time/end_time/raw_score/anomaly_score/predicted_label/detector_version_id + source_refs），图关联列可空（TR-2.2 自评 5：字段齐全、ID 前缀合规、结果可追溯数据集版本与检测器版本）。
- **Notes**: 沿用 `models_data.py` 的 `_id(prefix)` / `utcnow` / `DateTime(timezone=True)` 约定。

## Task 3: 统一检测器接口 + 注册表 + 检测器版本持久化
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 2
- **Description**:
  - `modules/detection/base.py`：定义 `BaseDetector` 抽象接口（一致 `detect` 签名：输入特征容器 + 配置 → 输出 `list[DetectionResultRow]`，含 subject / score / label）。
  - `DetectorRegistry`：`detector_key → 实现类`，支持 `register` / `get` / `list`；非法 key 抛明确 `PlatformError`。
  - 检测器版本持久化：首次运行某 `(detector_key, version)` 时写入 / 复用 `DetectorVersion`，返回 `detector_version_id`。
- **Acceptance Criteria Addressed**: AC-1, AC-10
- **Test Requirements**:
  - `rule` TR-3.1: `BaseDetector` 抽象存在；注册表可 `register`/`get`/`list`；`get` 非法 key 抛错而非返回 None。
  - `rubric` TR-3.2: 同 AC-10（接口解耦与扩展友好性）；scale 1-5；anchors 见 spec AC-10；threshold >= 4；evidence 审查 `modules/detection/`。
- **Completion Evidence**:
  - 新建 `modules/detection/base.py`：`DetectionResultRow` / `FeatureBlock`（缺失值 None，不填 0）/ `BaseDetector`（抽象 `detect` + `get_or_create_version`）/ `DetectorRegistry` + 模块级 `registry` / `load_detectors()`。
  - 新建 `modules/detection/detectors/__init__.py` 包占位；更新 `modules/detection/__init__.py` 导出。
  - 验证（sqlite）：注册 Dummy 后 `list` 含其 key、`get` 正常；非法 key 抛 `DETECTOR_NOT_FOUND`；`get_or_create_version` 写入 `dver_` 且重复调用幂等（TR-3.1 pass）。
  - TR-3.2 自评 5：检测器仅需实现 `BaseDetector` + `@registry.register`，任务/路由核心代码无需改动。
- **Notes**: 本任务先搭机制；具体检测器在 Task 5 / Task 6 接入，注册表 ≥2 在 Task 6 后验证。

## Task 4: 特征构建模块
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - `modules/detection/features.py`：从 `MetricRecord` 按 `entity_id + 1-min 时间窗` 聚合特征向量（行=entity×time，列=metric_name）。
  - 缺失特征不默认填 0：记录缺失指示；若检测器需稠密输入（如 IsolationForest），采用按实体均值填充并记录填充策略（写入 `DetectionResult` 来源引用 / 运行配置）。
  - 输出结构同时携带每行的 `entity_id` 与 `event_time`，供检测结果对齐主体。
- **Acceptance Criteria Addressed**: AC-2, AC-5
- **Test Requirements**:
  - `rule` TR-4.1: core_scenario 上构建出 5×15=75 行特征；缺失 metric 不被静默填 0（有缺失指示或显式填充记录）。
- **Completion Evidence**:
  - 新建 `modules/detection/features.py`：`build_feature_block` 从 MetricRecord 聚合 entity×time 网格，缺失值保持 None（不填 0），时间戳对齐到分钟。
  - 真实数据验证：core_scenario 构建出 5 实体 × 15 时间 = 75 主体，ent_→外部名映射正确（TR-4.1 pass）。
- **Notes**: 直接读 DB（检测任务会话内），不调 HTTP。

## Task 5: 统计基线检测器（z-score / 自适应阈值）
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3, Task 4
- **Description**:
  - `modules/detection/detectors/statistical.py`：实现 `BaseDetector`；对每个 entity×metric 时间序列计算参考分布（均值/标准差或 MAD），输出逐 entity×time 的 `anomaly_score`（聚合该时刻各 metric 的偏离）与 `predicted_label`（超阈值→ANOMALOUS，否则 NORMAL）。
  - 阈值可配置，给出默认值；注册到 `DetectorRegistry`。
- **Acceptance Criteria Addressed**: AC-2
- **Test Requirements**:
  - `rule` TR-5.1: core_scenario 上输出 75 条结果，字段齐全；`payment-db` 在 10:05–10:14 至少 1 个时间点 `predicted_label=ANOMALOUS`。
- **Completion Evidence**:
  - 新建 `modules/detection/detectors/statistical.py`：`@registry.register` 的 `StatisticalZScoreDetector`，基于初始参考窗口 z-score（纯标准库）。
  - 真实数据验证：75 条结果；payment-db 10:00–10:04 NORMAL、10:05–10:14 全部 ANOMALOUS（TR-5.1 pass，且超出最低要求）。
- **Notes**: 纯标准库实现，不依赖 sklearn。

## Task 6: IsolationForest 检测器 + 注册（对比基线）
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1, Task 3, Task 4
- **Description**:
  - `modules/detection/detectors/isolation_forest.py`：实现 `BaseDetector`；以 entity×time 特征向量为输入，用 `sklearn.ensemble.IsolationForest` 产出异常分数与预测标签。
  - 注册到 `DetectorRegistry`；处理特征缺失（用 Task 4 的填充策略）。
- **Acceptance Criteria Addressed**: AC-1, AC-2
- **Test Requirements**:
  - `rule` TR-6.1: 注册表 `list` 返回 ≥2 个检测器；IsolationForest 在 core_scenario 上可运行并产出 75 条结果。
- **Completion Evidence**:
  - 新建 `modules/detection/detectors/isolation_forest.py` + 更新 `detectors/__init__.py` 注册两检测器。
  - 真实数据验证：注册表返回 `['isolation_forest','statistical_zscore']`（≥2）；IsolationForest 产出 75 条结果，payment-db 异常窗口被检出（TR-6.1 pass）。
- **Notes**: 这是"传统机器学习基线"，与统计基线在相同数据 / 评价协议下可对比（AC-6 评价函数统一）。

## Task 7: 评价指标纯函数
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - `modules/detection/evaluation.py`：`compute_metrics(predicted_rows, ground_truth_rows) -> dict`，输出 precision / recall / f1 / auc_roc / auc_pr；AUC 用 sklearn 计算。
  - 标签按 `(timestamp, entity_id)` 匹配；内部 `ent_` → 真值外部 id 的对齐由调用方（测试）经 `EntityMapping` 完成并传入；函数本身无文件 IO、不读 `expected/`。
- **Acceptance Criteria Addressed**: AC-5, AC-6
- **Test Requirements**:
  - `rule` TR-7.1: `compute_metrics` 为纯函数（源码无 `open`/路径读取、无 `expected` 字面量）；用构造的小样本断言指标值域合法（P/R/F1 ∈ [0,1]，AUC ∈ [0,1] 或在无正/负样本时返回可解释的空值）。
- **Completion Evidence**:
  - 新建 `modules/detection/evaluation.py`：`compute_metrics` 纯函数，输出 matched/tp/fp/fn/precision/recall/f1/auc_roc/auc_pr，无文件 IO、无 `expected` 引用。
  - 真实数据端到端验证（提前完成，原计划 Task 11）：统计检测器 matched 75/75、recall 1.0、auc_roc 1.0、auc_pr 1.0（AC-5/AC-6 pass）。
- **Notes**: 与真实数据的端到端 recall>0 验证放在 Task 11。

## Task 8: 检测任务执行（Celery + 结果持久化）
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 2, Task 3, Task 5, Task 6
- **Description**:
  - `tasks/detection.py`：`run_detection` Celery 任务，`business_fn(db, task)` 从 `input_refs` 读取 `dataset_version_id` / `detector_key` / 配置 / 时间窗口；加载数据 → 构建特征（Task 4）→ 取检测器（Task 3 注册表）→ 执行 → 写 `DetectionRun` + 批量 `DetectionResult`；返回 `(business_result_code, output_refs)`。
  - 注册到 `api/routers/tasks.py` 的 `TASK_DISPATCH`（`TaskType.DETECTION`）。
  - 无异常时 `business_result_code=NO_ANOMALY_DETECTED`，仍 `SUCCEEDED`（0.4 §5.2）；有异常时 `ANOMALY_DETECTED`。
- **Acceptance Criteria Addressed**: AC-2, AC-3
- **Test Requirements**:
  - `rule` TR-8.1: core_scenario 上 `DETECTION` 任务 TaskEvent ≥4（PENDING→QUEUED→RUNNING→SUCCEEDED）；`business_result_code=ANOMALY_DETECTED`；`output_refs` 含 `detection_run_id`；`DetectionResult` 入库 75 条。
- **Completion Evidence**:
  - 新建 `tasks/detection.py`（`run_detection` + `_detection_business`）；`celery_app.py` 注册 detection 模块；`api/routers/tasks.py` 的 `TASK_DISPATCH` 增加 `TaskType.DETECTION → run_detection`。
  - 真实数据验证：DETECTION 任务事件链 PENDING→QUEUED→RUNNING→SUCCEEDED（4 个，≥4）；`business_result_code=ANOMALY_DETECTED`；`output_refs` 含 `detection_run_id`；`DetectionResult` 入库 75 条（TR-8.1 pass，AC-2/AC-3 pass）。
- **Notes**: 复用 `execute_managed_task` 与 `dispatch_task`，不另造状态机。

## Task 9: 检测 API 路由 + schemas
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 8
- **Description**:
  - `api/routers/detection.py`：`POST /api/detection/runs`（创建 `DetectionRun` 并派发 `DETECTION` 任务，复用 `dispatch_task`）；`GET /api/detection/runs`（列表）；`GET /api/detection/runs/{id}`（详情）；`GET /api/detection/runs/{id}/results`（可按 entity_id / predicted_label 过滤）。
  - `api/schemas.py` 增加检测相关请求 / 响应 schema；在 `main.py` 注册路由。
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `rule` TR-9.1: `POST` 创建返回任务并触发检测；`GET /results` 返回记录数与库内一致；按 entity / label 过滤后子集正确。
- **Completion Evidence**:
  - 新建 `api/routers/detection.py`（`GET /detectors`、`POST /runs`、`GET /runs`、`GET /runs/{id}`、`GET /runs/{id}/results` 支持 entity_id/predicted_label 过滤）；`schemas.py` 追加 6 个检测 schema；`main.py` 注册路由。
  - 真实数据验证：`GET /detectors` 返回 2 个；`POST /runs` 202 且任务 SUCCEEDED；`GET /results` total=75；`predicted_label=ANOMALOUS` 过滤=47；按实体过滤=15；不存在运行返回 404（TR-9.1 pass，AC-4 pass）。
- **Notes**: 检测器可枚举接口（`GET /api/detection/detectors`）可选，便于前端选择。

## Task 10: 研究模型适用性评估文档
- **Status**: `completed`
- **Priority**: medium
- **Depends On**: None（建议在 Task 4 / Task 5 跑通实际数据后定稿，以数据事实为据）
- **Description**:
  - 产出 `.trae/specs/stage2_detection/research_model_assessment.md`：针对 core_scenario 的实际数据规模（5 节点 / 4 边 / 15 时间点 / 75 主体）、标签可用性、图结构、缺失观测模式，分别评估 CTRE-VCRH（关系建模 / 多层级）与 RAMS-GAD（不完整观测鲁棒性）的适用性，给出明确结论（本期是否适配）与理由，并引用 Part-1.4 审计结论。
- **Acceptance Criteria Addressed**: AC-8
- **Test Requirements**:
  - `rule` TR-10.1: 文档存在且含 CTRE-VCRH、RAMS-GAD 两者结论；Grep 确认业务代码无 `thesis-code` 导入。
- **Completion Evidence**:
  - 新建 `.trae/specs/stage2_detection/research_model_assessment.md`：含 CTRE-VCRH（§4）与 RAMS-GAD（§5）两者评估，均结论"本期不适配"并给出数据驱动理由（core_scenario 5 节点/4 边/75 主体、统计基线 recall=1.0/AUC=1.0、无系统性属性缺失掩码），引用 Part-1.4 审计结论。
  - Grep `aiops_platform/**/*.py` 确认无 `thesis-code` 导入（仅 `backend/README.md` 提及，非业务代码）（TR-10.1 pass，AC-8 pass）。
- **Notes**: 结论须证据驱动，不夸大未验证能力。

## Task 11: pytest 测试套件
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 5, Task 6, Task 7, Task 8, Task 9
- **Description**:
  - 新增 `backend/tests/test_detection.py`，复用 `conftest` 的 sqlite + eager 与 core_scenario 导入夹具（若无则补充）：
    - 注册表 ≥2、非法 key 报错（AC-1）。
    - 统计基线在 core_scenario 上产出 75 条结果 + payment-db 异常窗口检出（AC-2）。
    - 检测任务生命周期 ≥4 事件 + 终态 + output_refs（AC-3）。
    - API 查询与过滤（AC-4）。
    - 预测-真值连接覆盖率 100%（读 `expected/detection_ground_truth.csv`，经 EntityMapping 对齐）（AC-5）。
    - `compute_metrics` 在 core_scenario 上指标合法且 recall>0（AC-6）。
    - 真值隔离 grep：业务代码无 `expected` 路径字面量（AC-7）。
  - 确保既有 Stage 0/1 测试不回归（AC-9 部分）。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-9
- **Test Requirements**:
  - `rule` TR-11.1: 新增测试覆盖 AC-1~AC-7；既有测试全绿（AC-9）。
- **Completion Evidence**:
  - 新建 `backend/tests/test_detection.py`：7 个用例覆盖 AC-1（注册表≥2+非法 key 报 DETECTOR_NOT_FOUND）、AC-2（75 条结果+字段齐全+payment-db 10:05–10:14 检出 ANOMALOUS）、AC-3（≥4 事件 PENDING→QUEUED→RUNNING→SUCCEEDED+ANOMALY_DETECTED+output_refs.detection_run_id）、AC-4（results 计数/entity/label 过滤+404）、AC-5（compute_metrics matched=75/75 覆盖率 100%）、AC-6（真实数据 recall>0+指标值域合法+合成全正/全负/混合边界 AUC 处理）、AC-7（modules/detection+tasks+api 无 expected 路径字面量）。
  - 全量 `pytest` 通过：26 passed（19 个 Stage 0/1 + 7 个 Stage 2），无回归（TR-11.1 pass，AC-1~AC-7 + AC-9 pass）。
  - 本轮 AC-7/AC-9 门禁发现并修复两处 NFR-2 违规：`modules/detection/evaluation.py` 与 `db/models_detection.py` 的 docstring 含 `expected/` 字面量（触发 Stage 1 `test_ac10` 全仓 grep），已改写为"真值目录"表述，保留语义、移除字面量。
- **Notes**: `expected/` 仅在本测试文件读取；评价函数的真实数据 recall>0 在此端到端验证。

## Task 12: 最小前端检测页
- **Status**: `completed`
- **Priority**: low
- **Depends On**: Task 9
- **Description**:
  - `frontend/src/api/detection.ts` + `frontend/src/views/DetectionView.vue`：检测运行列表、创建检测（选检测器 / 数据集）、结果查看（检测对象 / 异常分数 / 预测标签）。
  - 注册路由 `/detection` 与导航链接。
- **Acceptance Criteria Addressed**: 支撑 FR-10（无独立 AC）；纳入 AC-9 不回归
- **Test Requirements**:
  - `rule` TR-12.1: `npm run build` 通过；页面可调用检测 API（不要求完整可视化，M8 完整版在 Stage 5）。
- **Completion Evidence**:
  - 新建 `frontend/src/api/detection.ts`（listDetectors / createRun / listRuns / getRun / getRunResults，类型对齐后端 schema）与 `frontend/src/views/DetectionView.vue`（数据集+检测器选择 → 创建检测 → 轮询任务 → 运行列表 → 结果查看，支持按 predicted_label 过滤）。
  - `router/index.ts` 注册 `/detection`；`App.vue` 导航增加"检测"链接。
  - `npm run build` 通过：`vue-tsc -b` 类型检查无错 + `vite build` 产物生成（41 modules，index.js 107KB）（TR-12.1 pass）。
- **Notes**: 最小可用，不堆叠无业务作用的图表（2.5 §1 控制范围）。

## Task 13: 端到端冒烟与审查准备
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 11, Task 12
- **Description**:
  - 启动真实服务（uvicorn + celery worker + mysql 3308 + redis 6379），完成 core_scenario 导入 → 检测（统计 + IsolationForest）→ 测试侧评价 的端到端冒烟。
  - 运行全量 pytest、`npm run build`、真值隔离 grep，汇总证据。
  - 不创建 `review.md`（待任务队列排空后由 Review 阶段创建）。
- **Acceptance Criteria Addressed**: AC-2, AC-6, AC-9
- **Test Requirements**:
  - `rule` TR-13.1: 真实服务冒烟通过（检测任务 SUCCEEDED + 结果可查）；pytest 全量通过；`npm run build` 通过；grep 确认真值隔离。
- **Completion Evidence**:
  - 重启真实服务（停掉旧 uvicorn/celery，启动加载 Stage 2 新代码的 uvicorn :8000 + celery worker `--pool=solo`，mysql 3308 + redis 6379 healthy）。发现旧 worker 未注册 `detection.run_detection`（启动早于 Task 8 注册），重启后 `celery_app.py` 的 `from . import detection` 生效。
  - 端到端冒烟（`httpx.Client(trust_env=False)` 避免代理 502）：core_scenario 导入 SUCCEEDED → `GET /detectors` 返回 2 → 统计检测器 SUCCEEDED/ANOMALY_DETECTED/75 结果/47 异常 → IsolationForest SUCCEEDED/ANOMALY_DETECTED/75 结果/67 异常 → 结果 API 可查（total=75，predicted_label 过滤生效）。
  - mysql 侧评价（统计运行 vs `expected/detection_ground_truth.csv`，经 EntityMapping 对齐）：matched=75/75，tp=28/fp=19/fn=0，precision=0.596/recall=1.0/f1=0.747，auc_roc=1.0/auc_pr=1.0（AC-2/AC-6 在真实栈成立，与 pytest 一致）。
  - 全量 `pytest`：26 passed（无回归，AC-9）；`npm run build`：通过；Grep：`backend/aiops_platform` 无 `expected/` 路径字面量、全仓 `*.py` 无 `thesis-code` 导入（AC-7/AC-8 隔离）。
  - 未创建 `review.md`（留待 Review 阶段）（TR-13.1 pass）。
- **Notes**: 现有后台服务（uvicorn/celery）代码变更后需重启；冒烟脚本用 `httpx.Client(trust_env=False)` 避免代理 502（已记录问题）。

## AC → Task 映射
- AC-1 → Task 1, 3, 6, 11
- AC-2 → Task 4, 5, 6, 8, 11, 13
- AC-3 → Task 8, 11
- AC-4 → Task 9, 11
- AC-5 → Task 4, 7, 11
- AC-6 → Task 7, 11, 13
- AC-7 → Task 11
- AC-8 → Task 10
- AC-9 → Task 11, 12, 13
- AC-10 → Task 3
- AC-11 → Task 2
