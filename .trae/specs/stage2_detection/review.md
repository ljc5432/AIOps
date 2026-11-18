# AIOps Stage 2 异常检测引擎 - 独立审查

> 实现队列已排空（Task 1–13 全部 completed）。Checkpoint 的 Evidence 由独立审查（Review R1）填写。

## Checkpoints

- [x] CP-R1: 统一检测器接口与注册表可用
  - **Type**: `rule`
  - **Covers**: AC-1
  - **Check**: `registry.list()` 返回 ≥2 个检测器且含 `statistical_zscore` 与 `isolation_forest`；`registry.get` 非法 key 抛 `DETECTOR_NOT_FOUND`（http 400），不静默降级；统一抽象 `BaseDetector` 存在。
  - **Evidence**: PASS — 独立审查运行 `pytest`（含 `test_ac1_registry`，属 26 passed）；`modules/detection/base.py` 存在 `BaseDetector` 抽象与统一 `detect(FeatureBlock, config) -> list[DetectionResultRow]` 签名；`DetectorRegistry.get` 非法 key 抛 `PlatformError("DETECTOR_NOT_FOUND", http_status=400)`；`registry.list()` ≥2。

- [x] CP-R2: 统计检测在真实数据上产出合格结果
  - **Type**: `rule`
  - **Covers**: AC-2
  - **Check**: core_scenario 上生成 75 条 `DetectionResult`（5 实体 × 15 时间点）；字段齐全（`subject_type=ENTITY_TIME_WINDOW`、`subject_id` 为内部 `ent_`、`start_time`/`end_time`、`anomaly_score`、`predicted_label ∈ {NORMAL,ANOMALOUS}`）；`payment-db` 在异常窗口 10:05–10:14 至少 1 个时间点 `predicted_label=ANOMALOUS`。
  - **Evidence**: PASS — `test_ac2_statistical_on_core_scenario` 通过：断言 75 条结果、字段齐全、`payment-db` 10:05–10:14 ≥1 ANOMALOUS；实现见 `modules/detection/detectors/statistical.py`。

- [x] CP-R3: 检测任务生命周期与结果查询
  - **Type**: `rule`
  - **Covers**: AC-3, AC-4
  - **Check**: `DETECTION` 任务形成 ≥4 个 TaskEvent（PENDING→QUEUED→RUNNING→SUCCEEDED）；`business_result_code=ANOMALY_DETECTED`；`output_refs` 含 `detection_run_id`；`GET /api/detection/runs/{id}/results` 返回记录数与库内一致，按 `entity_id` / `predicted_label` 过滤子集正确，不存在的 run 返回 404。
  - **Evidence**: PASS — `test_ac3_detection_task_lifecycle`（≥4 事件链、`ANOMALY_DETECTED`、`output_refs.detection_run_id`、入库 75 条）与 `test_ac4_results_query_and_filters`（HTTP 计数一致、entity/label 过滤正确、缺失 run 404）通过；实现见 `tasks/detection.py` 与 `api/routers/detection.py`。真实栈冒烟亦验证（Task 13）。

- [x] CP-R4: 预测-真值对齐与评价指标
  - **Type**: `rule`
  - **Covers**: AC-5, AC-6
  - **Check**: 预测行与 `expected/detection_ground_truth.csv` 经 `EntityMapping` 对齐后连接覆盖率 100%（matched == 预测主体数 == 75）；`compute_metrics` 输出 precision/recall/f1/auc_roc/auc_pr 合法（P/R/F1 ∈ [0,1]，AUC ∈ [0,1] 或 None），core_scenario 上 recall > 0；函数为纯函数（无文件 IO、无 `expected` 字面量）。
  - **Evidence**: PASS — `test_ac5_prediction_truth_coverage`（matched==75，覆盖率 100%）与 `test_ac6_compute_metrics_real_and_synthetic`（真实数据 recall>0、指标值域合法、合成全正/全负/混合边界不崩溃、`compute_metrics` 源码无 `open(`/无 `expected`）通过；真实栈 mysql 侧评价 matched=75、recall=1.0、auc_roc=1.0（Task 13）。

- [x] CP-R5: 真值隔离与研究模型评估
  - **Type**: `rule`
  - **Covers**: AC-7, AC-8
  - **Check**: 业务代码（`backend/aiops_platform`）无 `expected/` 路径字面量；全仓 `*.py` 无 `thesis-code` 导入；`research_model_assessment.md` 含 CTRE-VCRH 与 RAMS-GAD 两者适用性结论及数据驱动理由。
  - **Evidence**: PASS — grep `backend/aiops_platform` 搜 `expected` → 0 匹配；grep 全仓 `*.py` 搜 `thesis-code|thesis_code` → 0 匹配；`research_model_assessment.md` §4/§5 含两者"本期不适配"结论及数据驱动理由。（注：Task 11 修复了 `evaluation.py` / `models_detection.py` docstring 中 `expected/` 字面量，门禁转绿。）

- [x] CP-R6: 不破坏 Stage 0/1
  - **Type**: `rule`
  - **Covers**: AC-9
  - **Check**: 全量 `pytest` 通过（既有 Stage 0/1 测试不回归）；前端 `npm run build` 通过。
  - **Evidence**: PASS — 独立审查在 `backend/` 运行 `.venv\Scripts\python.exe -m pytest -q` → `26 passed, 1 warning`（无害 StarletteDeprecationWarning），exit 0；在 `frontend/` 运行 `npm.cmd run build` → `vue-tsc -b` 类型检查通过 + `vite build` 41 modules 产物生成，exit 0。

- [x] CP-U1: 检测器接口解耦与扩展友好性
  - **Type**: `rubric`
  - **Covers**: AC-10
  - **Dimension**: 统一接口的解耦程度与新增检测器的成本
  - **Scale**: 1-5
  - **Anchors**: 1 = 检测器逻辑散落在任务/路由中，强耦合具体算法；3 = 有接口但注册/配置侵入核心；5 = 检测器实现统一接口 + 注册表 + 配置版本，新增检测器不改核心任务/路由代码
  - **Pass Threshold**: >= 4
  - **Evidence**: PASS — 评分 **5/5**。`base.py`：`BaseDetector` 抽象 + 统一签名；`DetectorRegistry`（register/get/list，非法 key 明确抛错）；模块级 `registry` + `load_detectors()` 导入子包触发 `@registry.register`；新增检测器仅需实现接口 + 装饰器，不改 `tasks/detection.py` / `api/routers/detection.py`。符合 5 分锚点。

- [x] CP-U2: 检测结果结构对 Part-0.3 的遵循度
  - **Type**: `rubric`
  - **Covers**: AC-11
  - **Dimension**: `DetectionResult` 字段、标签取值、来源追溯、版本关联对 Part-0.3 §8/§9 的遵循度
  - **Scale**: 1-5
  - **Anchors**: 1 = 字段/标签多处违反规范；3 = 核心字段对齐但缺来源追溯或版本关联；5 = `dres`/`drun`/`dver` 字段齐全、标签取值合规、结果可追溯到输入数据集版本与检测器版本
  - **Pass Threshold**: >= 4
  - **Evidence**: PASS — 评分 **5/5**。`db/models_detection.py`：`DetectionResult` 字段齐全（`dres_`/`drun_`/`dver_` 关联、`subject_type/subject_id/start_time/end_time/raw_score/anomaly_score/predicted_label/source_refs`，图关联列可空）；`predicted_label` 取 `NORMAL/ANOMALOUS/UNDECIDED`（§8.1）；`DetectionRun` 关联 `dataset_version_id`+`detector_version_id` 可追溯；`db/session.py` 导入 `models_detection` 确保 `create_all` 收录。符合 5 分锚点。

## Review History

### Review R1
- **Result**: `pass`
- **Reviewer**: 独立只读子代理（fresh context，未修改任何文件）
- **Evidence**:
  - 独立复跑：`backend/` `pytest -q` → 26 passed（exit 0）；`frontend/` `npm.cmd run build` → 通过（exit 0）。
  - 独立 grep：`backend/aiops_platform` 无 `expected` 字面量（0 匹配）；全仓 `*.py` 无 `thesis-code` 导入（0 匹配）。
  - 代码审查覆盖 `modules/detection/`、`db/models_detection.py`、`tasks/detection.py`、`api/routers/detection.py`、`db/session.py`、`tasks/celery_app.py`、`api/routers/tasks.py`、`main.py`、测试与规格文档；集成链路完整（建表收录 → 任务注册 → TASK_DISPATCH 映射 → 路由注册）。
- **Checkpoint Results**: CP-R1..CP-R6 全部 PASS；CP-U1 = 5/5；CP-U2 = 5/5。
- **Actionable Findings**: 无（NFR-2/NFR-3/NFR-6/NFR-7 均成立；无 spec 违规）。
- **Advisory Findings（非阻塞，不改变 PASS 判定，排入后续阶段 backlog）**:
  1. `isolation_forest.py` 中 `else 0.0` 为死代码（`present` 恒含 ≥1 非空值），实际填充为按实体均值并记录于 `source_refs`，不违反 §7.5，但字面量易误导；建议改为断言或 `np.nan`。
  2. `statistical.py` 参考分布取序列前 `ref_window` 个非空观测，若数据起始于异常窗口内会污染基线；core_scenario 正常窗口在前故无影响，建议生产使用要求前置正常窗口并在 docstring 注明。
  3. `evaluation.py` 当部分预测行 `anomaly_score` 为 None 时，AUC 因长度不等静默返回 None（P/R/F1 仍在全匹配集计算）；行为合理且有测试覆盖，可考虑返回 partial 标志提升可观测性。
  4. `test_detection.py` 未对 `isolation_forest` 做端到端回归断言（仅 `test_ac1` 验证其注册）；Task 6 的 75 条结果为手动/冒烟验证，建议补一条 e2e 测试以防回归（IsolationForest 为对比基线、非硬性 AC，故非阻塞）。
  5. `DetectionEvaluation` 模型已建但当前无代码路径写入——spec Open Questions 明确首期可选、业务 API 不读真值目录，属有意留白。
- **Conclusion**: 全部 8 个 checkpoint 通过，两个 rubric 均达阈值（≥4），无 actionable 项，无阻塞检查。Stage 2 验收通过。

### Advisory Remediation（R1 通过后，按用户要求处理非阻塞 advisory）
- 已修复 + 验证：
  1. ✅ `isolation_forest.py`：死代码 `else 0.0` 替换为 `assert valid.size > 0` 显式不变量，避免被误读为"缺失时静默填 0"。
  2. ✅ `statistical.py`：docstring 补充"参考窗口隐含数据起始于正常段"的假设说明。
  3. ✅ `evaluation.py`：返回字典新增 `n_scored`（参与 AUC 的有分样本数），`n_scored < matched` 即可判断评价部分缺失，提升可观测性。
  4. ✅ `test_detection.py`：新增 `test_ac2b_isolation_forest_on_core_scenario` 端到端回归（75 条、无 UNDECIDED、含 ANOMALOUS、字段齐全），IsolationForest 不再仅手动验证。
  - 附带修复：`DetectionView.vue` "结果摘要"列显示 `[object Object]` 的可见 bug → `fmtSummary` 格式化为 `key: value`。
- 有意保留（不处理）：
  5. `DetectionEvaluation` 模型无写入路径——spec Open Questions 明确首期可选，属有意留白。
- 验证：后端全量 `pytest` → **27 passed**（+1 新用例，无回归）；前端 `npm run build` → 通过；浏览器实测 `/detection` 正常渲染、摘要列显示 `total: 75, anomalous: 47/67`、无控制台错误。
