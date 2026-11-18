# Stage 3 评审记录：异常关联与根因候选分析（M4）

> 规格：[spec.md](./spec.md) · 任务：[tasks.md](./tasks.md) · 本文件仅在 Review 阶段写入。

## 变更范围速览

Stage 3 在不修改 Stage 1/2 表结构与逻辑的前提下，新增 M4「异常关联与根因候选分析」：

- **数据模型**（Task 1）：`backend/aiops_platform/db/models_correlation.py` — `CorrelationRun`/`AnomalyEvent`/`RootCauseCandidate`（前缀 `crun_`/`ae_`/`rcc_`），`session.py:init_db` 注册。
- **领域逻辑**（Task 2）：`backend/aiops_platform/modules/correlation/` — `events.py`/`correlator.py`/`ranker.py` 纯函数，确定性打分。
- **异步任务**（Task 3）：`backend/aiops_platform/tasks/correlation.py`，`celery_app.py` 与 `TASK_DISPATCH` 注册。
- **API**（Task 4）：`backend/aiops_platform/api/routers/correlation.py` + `api/schemas.py` 新增 schema，`main.py` 注册。
- **Hit@1 评测**（Task 5）：`backend/tests/test_correlation.py::test_tr5_1_hit_at_one_payment_db`。
- **前端只读页**（Task 6）：`frontend/src/api/correlation.ts`、`frontend/src/views/CorrelationView.vue`、路由 + 导航。

## 验收标准（供评审核对）

| AC | 类型 | 评审关注点 |
|----|------|-----------|
| AC1 | rule | `POST /api/correlation/runs` 产生 `ROOT_CAUSE_ANALYSIS` 任务并执行 |
| AC2 | rule | 关联运行持久化 ≥1 事件 + ≥1 候选 |
| AC3 | rule | 事件参与实体并集 == 输入 anomalous subject_id 集合（无遗漏/新增） |
| AC4 | rule | 候选 `rank` 从 1 连续递增，唯一约束生效 |
| AC5 | rule | evidence 至少一项 metric/topology；不伪造 log/trace |
| AC6 | rule | 无图快照时降级为时间 + 分数排序，不抛错 |
| AC7 | rule | 无异常 → 无事件无候选，`NO_ROOT_CAUSE_CANDIDATE` |
| AC8 | rule | **core_scenario 端到端 rank=1 == payment-db**（Hit@1 门控） |
| AC9 | rule | 前端只读页可展示运行/事件/候选 |
| AC10 | rule | 不 import `thesis-code`；业务代码不读写 `docs/.../expected/` |
| AC11 | rubric | 排序依据可解释、与 evidence 一一对应（≥1） |
| AC12 | rubric | 排序确定性、平台一致（≥1） |

## 评审输入（只读）

- 规格与任务：`.trae/specs/stage3_correlation/spec.md`、`tasks.md`
- 后端实现：`backend/aiops_platform/modules/correlation/`、`backend/aiops_platform/tasks/correlation.py`、`backend/aiops_platform/api/routers/correlation.py`、`backend/aiops_platform/db/models_correlation.py`
- 测试：`backend/tests/test_correlation.py`
- 前端：`frontend/src/views/CorrelationView.vue`、`frontend/src/api/correlation.ts`
- 验证证据：`pytest -q` 全绿（45 passed）；live MySQL/Redis/Celery 链路 rank1=payment-db；浏览器 /correlation 4/4 PASS。

## Review History

（独立评审者填写：结论 PASS/FAIL + 逐条 AC 证据 + 发现的问题）

---

### Review Entry — 2026-11-14（独立只读评审）

- **评审者**：独立子代理（read-only，未修改 backend/ 与 frontend/ 任何源码）
- **总体结论**：**PASS** — 12 条 AC 全部满足，未发现破坏任一 AC 的真实缺陷。后端 `pytest -q` 与前端 `npm run build` 均独立复跑通过。

#### 独立复跑的验证命令与结果

| 命令 | 工作目录 | 结果 |
|------|---------|------|
| `.\.venv\Scripts\python.exe -m pytest -q` | `backend/` | **45 passed, 1 warning**（4.05s；warning 仅为 starlette/httpx 弃用提示，无害） |
| `npm run build`（含 `vue-tsc -b`） | `frontend/` | **exit 0**，48 modules transformed，`dist/` 产物生成成功 |

其中 test_correlation.py 贡献 18 个用例（TR1.1–TR5.2），其余 27 个为 Stage 1/2 既有，全绿。

#### 逐条 AC 证据核对

| AC | 类型 | 结论 | 证据（文件 / 行号 / 断言） |
|----|------|------|---------------------------|
| AC1 | rule | PASS | `POST /api/correlation/runs` 返回 202 + `task_id`，`task_type=ROOT_CAUSE_ANALYSIS`：[correlation.py L38-53](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/correlation.py#L38-L53)；`TASK_DISPATCH` 注册：[tasks.py L21-27](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L21-L27)（`ROOT_CAUSE_ANALYSIS → run_correlation_analysis`）；`dispatch_task` 建 `TaskRun`+`TaskEvent` PENDING→QUEUED→RUNNING→SUCCEEDED：[tasks.py L52-79](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L52-L79)。测试断言任务类型与事件链：[test_correlation.py L280-295 (TR3.1)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L280-L295)、[L350-363 (TR4.1)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L350-L363)。Celery 注册：[celery_app.py L15](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/celery_app.py#L15)；任务入口：[tasks/correlation.py L149-151](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/correlation.py#L149-L151)。 |
| AC2 | rule | PASS | 含异常运行持久化 ≥1 `ae_` 事件（时间窗/参与实体/来源 run）：[tasks/correlation.py L112-123](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/correlation.py#L112-L123)；模型 `AnomalyEvent`：[models_correlation.py L38-52](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_correlation.py#L38-L52)。测试：[test_correlation.py L298-319 (TR3.2)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L298-L319) 断言 `len(evs)>=1` 且关联同一 `correlation_run_id`。 |
| AC3 | rule | PASS | 事件参与实体并集 == 输入 anomalous `subject_id` 集合，**无遗漏、无凭空新增**。业务层只加载 `predicted_label='ANOMALOUS'`：[tasks/correlation.py L41-48](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/correlation.py#L41-L48)；`organize_anomaly_events` 每个点恰好归入一个簇、簇内去重：[events.py L59-117](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/events.py#L59-L117)（AC3 约束见注释 L5-7、L64）。测试集合比对：[test_correlation.py L127-134 (TR2.1)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L127-L134) 断言 `union == {p.entity_id for p in points}`。 |
| AC4 | rule | PASS | `rcc_` 候选含 rank/score/entity_id/evidence/uncertainty，rank 从 1 连续递增：[ranker.py L138-149](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L138-L149)；唯一索引 `(correlation_run_id, rank)`：[models_correlation.py L59-61](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_correlation.py#L59-L61)。测试断言连续 rank：[test_correlation.py L137-145 (TR2.2)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L137-L145)、重复 rank 触发 `IntegrityError`：[L79-92](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L79-L92)。 |
| AC5 | rule | PASS | 每个候选 evidence 必含 metric 项（[ranker.py L104-114](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L104-L114) 无条件追加）；topology 仅在有图时追加（[L116-126](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L116-L126)）；event 仅在真实存在早期告警时追加（[L127-135](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L127-L135)）。**无任何 log/trace 证据生成路径**——全模块只产出 metric/topology/event 三类，core_scenario 无 logs/traces 时不会伪造。测试：[test_correlation.py L148-154 (TR2.3)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L148-L154) 断言每候选含 metric/topology 且不含 log/trace。metric 的 `ref` 来自 `DetectionResult.source_refs.metrics_used`（真实数据，非虚构）。 |
| AC6 | rule | PASS | 无图快照时优雅降级：`correlator.depended_by` 空邻接返回空集（[correlator.py L56-57](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/correlator.py#L56-L57)）、`is_sink_toward` 返回 False（[L66-67](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/correlator.py#L66-L67)），ranker 退化为 onset + 分数排序仍返回非空候选；任务层 `snapshot is None` 时 `adjacency` 保持 `{}` 不抛错（[tasks/correlation.py L84-95](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/correlation.py#L84-L95)）。测试：[test_correlation.py L157-161 (TR2.4)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L157-L161)。 |
| AC7 | rule | PASS | 无异常 → `_correlation_business` 走无异常分支：写运行壳、`code=NO_ROOT_CAUSE_CANDIDATE`、不写事件/候选（[tasks/correlation.py L60-71](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/correlation.py#L60-L71)）；纯函数空输入返回空（[ranker.py L71-72](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L71-L72)、[events.py L66-67](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/events.py#L66-L67)）。测试：[test_correlation.py L322-336 (TR3.3)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L322-L336) 断言 SUCCEEDED + NO_ROOT_CAUSE_CANDIDATE + 0 事件 + 0 候选；[L164-168 (TR2.5)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L164-L168)。 |
| AC8 | rule | PASS | **Hit@1：core_scenario 端到端 rank=1 经 EntityMapping 解析为 payment-db**。端到端测试经 `assets_dir` 读取 `root_cause_expected.json` 断言：[test_correlation.py L422-453 (TR5.1)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L422-L453)（`top["entity_name"] == expected["root_cause_entity"] == "payment-db"`，并校验 impacted_entities 全覆盖、若误报 inventory-service 则根因排名仍更优）。该用例在本次 pytest 复跑中通过。打分公式手工推演（合成数据，payment-db 最早 onset + 拓扑末端）：`10*depended_by_count(=3) + 5*is_sink(=1) + onset_bonus(=3) + normalized_anomaly_score(≈1.0) + 2*has_early_alert` = 41.0，高于 payment-service(~22.9)/order-service(~10.9)/api-gateway(~1.8)，排第 1；与 tasks.md 记录的 live 分数 40.98 吻合（差异源于真实指标分数归一化）。合成子集测试：[test_correlation.py L180-190 (TR2.7)](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L180-L190)。公式文档：[ranker.py L1-19](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L1-L19)。 |
| AC9 | rule | PASS | 只读前端页存在：[CorrelationView.vue](file:///d:/code/medium/AIOps/frontend/src/views/CorrelationView.vue) 展示运行列表（L86-115）、异常事件面板（L147-166，含时间窗/参与实体名）、候选排序表（L168-197，含排名/分数/证据/不确定性，rank1 高亮 L181）；全程只读无写操作。API client 类型与后端 schema 对齐：[correlation.ts](file:///d:/code/medium/AIOps/frontend/src/api/correlation.ts)。路由 `/correlation`：[router/index.ts L15](file:///d:/code/medium/AIOps/frontend/src/router/index.ts#L15)；导航「关联」入口：[App.vue L14](file:///d:/code/medium/AIOps/frontend/src/App.vue#L14)。复用全局 `.panel/.tbl/.badge/.kv` 基线，无新增依赖、无图表。`npm run build`（vue-tsc 类型检查 + vite）独立复跑 **exit 0 / 48 modules**（见上表）。 |
| AC10 | rule | PASS | 后端 pytest 全绿（45 passed，见上表）。隔离检查：对 `backend/aiops_platform` grep `thesis[-_]code` → **无匹配**；grep `expected[/\\]` → **无匹配**（业务代码不读写 `docs/.../expected/`）。`expected/root_cause_expected.json` 仅由测试经 `assets_dir` fixture 读取：[test_correlation.py L426](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L426)；fixture 定义：[conftest.py L30](file:///d:/code/medium/AIOps/backend/tests/conftest.py#L30)。eager 配置：[conftest.py L19](file:///d:/code/medium/AIOps/backend/tests/conftest.py#L19)。 |
| AC11 | rubric | **1**（≥1，通过） | 打分公式在 [ranker.py L1-19 文档字符串](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L1-L19) 中清晰列出全部 5 个加项（depended_by_count / is_sink / onset_bonus / normalized_anomaly_score / has_early_alert），并在 [L101](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L101) 实现。证据映射：normalized_anomaly_score→metric 项、depended_by_count+is_sink→topology 项、has_early_alert→event 项，一一对应（测试 [TR2.8 L193-204](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L193-L204) 校验 ranker 源码含全部关键词且 top 候选含 metric/topology/event 三类证据）。uncertainty 明确标注「根因候选，非已确认真实根因」（[ranker.py L31-34](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L31-L34)）。**扣 1 分原因（见下方观察项 O1）**：`onset_bonus` 未在候选 evidence 中单独体现，与证据并非完全一一对应，属「部分说明对应不完整」，但 ≥1 仍通过。 |
| AC12 | rubric | **2**（≥1，通过） | **确定性**：排序键为 `(-score, entity_id)`（[ranker.py L139](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L139)），onset 同分时按 `entity_id` 升序（[L82](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L82)），无任何随机数/时间抖动；测试 [TR2.6 L171-177](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py#L171-L177) 断言两次调用完全一致。**平台一致性**：API 复用 `dispatch_task` + 202 + 轮询模式（与 detection 一致），任务走统一 `TaskRun`/`TaskEvent` 生命周期，前端复用全局样式基线与 `shortId`/`statusMeta`，无突兀不一致。 |

#### 发现的问题 / 观察项

- **O1（非阻塞，AC11 相关）**：`onset_bonus`（最早发生 +3、其后 +2/+1）是 `rank_candidates` 打分的组成部分（[ranker.py L98、L101](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py#L98-L101)），但候选的 `evidence` 列表中没有单独的「时间先后 / onset 排名」证据项来解释该项加分（onset 顺序仅记录在 `AnomalyEvent.time_relation.onset_order`，未下沉到候选证据）。这使得打分依据与 evidence 并非严格一一对应，AC11 由自评 2 下调为独立评审 1（仍 ≥1，通过）。建议后续在候选 evidence 中补一项 `type=time`、summary 含 onset 排名与 bonus，以达到完全可解释。
- 其余未发现破坏任一 AC 的真实缺陷。AC3 无遗漏/新增实体、AC5 无伪造 log/trace、AC8 payment-db 排第 1、AC10 无 thesis-code 导入/无业务代码读 expected、AC12 排序确定性——均经代码审查 + 测试复跑双重确认。

#### 评审范围确认

已按要求只读检查以下全部文件，未修改 backend/ 或 frontend/ 下任何源码（唯一写入为本 review.md）：

- `backend/aiops_platform/db/models_correlation.py`、`db/session.py`（注册行）
- `backend/aiops_platform/modules/correlation/`（`__init__.py`/`events.py`/`correlator.py`/`ranker.py`）
- `backend/aiops_platform/tasks/correlation.py`、`tasks/celery_app.py`、`api/routers/tasks.py`（TASK_DISPATCH）
- `backend/aiops_platform/api/routers/correlation.py`、`api/schemas.py`（关联 schema）、`main.py`（router 注册）
- `backend/tests/test_correlation.py`、`backend/tests/conftest.py`
- `frontend/src/api/correlation.ts`、`frontend/src/views/CorrelationView.vue`、`router/index.ts`、`App.vue`
- 真值文件 `docs/aiops_test_assets_v1/expected/root_cause_expected.json`（仅读）

---

### Remediation follow-up — O1 已修复（实现者，2026-11-14）

针对独立评审的非阻塞观察项 **O1**（`onset_bonus` 未在候选 evidence 中单独体现，导致 AC11 打分依据与 evidence 非严格 1:1），已完成修复：

- 在 [ranker.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/correlation/ranker.py) 候选 evidence 中新增一项 **`type=time`**，summary 含 `onset_rank` 与 `onset_bonus`（必有，对应打分公式中的 onset 加项）。至此 5 个打分加项各自对应一条 evidence：
  - `normalized_anomaly_score` → `metric`
  - `depended_by_count` + `is_sink` → `topology`
  - `has_early_alert` → `event`
  - `onset_bonus` → `time`
- 测试 [TR2.8](file:///d:/code/medium/AIOps/backend/tests/test_correlation.py) 已同步断言 `time` 证据存在，锁定 1:1 对应关系。
- 复跑 `backend/.venv/Scripts/python.exe -m pytest -q` → **45 passed**，无回归。

修复后 **AC11 由独立评审的 1 提升为 2**（打分依据清晰且与 evidence 严格一一对应），其余结论不变，总体仍为 PASS。
