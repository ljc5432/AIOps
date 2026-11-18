# Stage 6（首期）：前端页面补全与诊断报告导出 — 独立评审报告

- **评审人**：独立只读评审（未修改任何代码）
- **评审日期**：2026-11-16
- **评审对象**：`d:/code/medium/AIOps` Stage 6 实现
- **评审依据**：[spec.md](./spec.md) 的 AC-1 ~ AC-10、NFR-1 ~ NFR-6 与 [tasks.md](./tasks.md) 的完成证据声明
- **评审方法**：源码走查 + 后端 `pytest` 实测 + 前端 `npm.cmd run build` 实测。
- **基线说明**：`git -C D:/code` 仓库当前无任何 commit（`master` 分支尚无提交，全部文件为 untracked），因此**无法用 `git diff` 对比本阶段改动**。本评审改为：以 spec/tasks 声明的改动清单为索引，逐一核对对应源文件的当前状态，并核查新增代码是否纯增量、是否越界。

---

## 结论：**PASS**

10 条 AC 全部满足；前端 `npm.cmd run build` exit 0、后端 `pytest` 82 passed exit 0；未触碰 M1–M6 表结构与检测/关联/诊断核心业务逻辑；未发现伪造指标或导出内容篡改。详见下方逐条核查。

---

## 一、构建与测试实测结果（独立复现）

| 项 | 命令（执行目录） | 结果 |
|----|------|------|
| 前端构建 | `npm.cmd run build`（`frontend/`）含 `vue-tsc -b` 类型检查 | **exit 0**；`vue-tsc -b` 通过，`vite build` → `✓ 66 modules transformed`、`✓ built in 6.06s`。仅一条 chunk>500kB **advisory 警告**（cytoscape 致包体增大），非错误（NFR-1） |
| 后端全量测试 | `.venv\Scripts\python.exe -m pytest -q`（`backend/`） | **exit 0**；`82 passed in 19.73s`，0 failed（AC-8 无回归） |
| Stage 6 新增用例 | `pytest tests/test_datasets_entities.py tests/test_stage6_export.py -v` | **9 passed in 0.62s**（3 entities + 6 export），离线内存 sqlite + eager 执行（NFR-2） |

> 复现命令符合 spec Constraints：PowerShell 5 用 `;` 串联；pytest 从 `backend/` 用 `.venv`；前端 build 从 `frontend/` 用 `npm.cmd`。

---

## 二、逐条 AC 核查

### AC-1：4 个新页面路由可达且导航可见 — **PASS**
- [router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts) 共 10 条路由，新增 `/processing`、`/topology`、`/analysis`、`/knowledge`（L19/21/23/24），原 6 条（`/`、`/tasks`、`/data`、`/detection`、`/correlation`、`/diagnosis`）保留。
- [App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue) 导航 10 个 `RouterLink`，新增「数据处理/拓扑/结果分析/知识库」（L13/15/17/18），原 6 链接保留。
- 4 个组件均正确 import 且无缺失（build exit 0 佐证，无未解析模块）。

### AC-2：数据处理页展示质量/指标/实体映射 — **PASS**
- [ProcessingView.vue](file:///d:/code/medium/AIOps/frontend/src/views/ProcessingView.vue)：数据集下拉 → 三块并行加载（`Promise.allSettled`，单块失败不影响其他块）：① 质量报告（batches 表 + issues 表 + summary.disposition 徽章，L177-250）；② 标准化指标样本 `getMetrics(id,{limit:50})`（L253-282）；③ 实体映射 `getEntities`（L285-313）。空态均有「暂无…」提示不抛错。
- 后端端点 [datasets.py L244-255](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/datasets.py#L244-L255) `GET /api/datasets/{dsv_id}/entities` 返回 `{total, items}`，数据集不存在走 `_get_dsv_or_404`（404），纯只读。
- 前端 [api/datasets.ts L164-166](file:///d:/code/medium/AIOps/frontend/src/api/datasets.ts#L164-L166) 新增 `getEntities` 与 `EntityMapping`/`EntityMappingList` 类型。
- 证据：`test_datasets_entities.py` 3 例全过（作用域隔离不泄漏 / 空集返回空列表 / 不存在 dsv 返回 404 `DATASET_NOT_FOUND`）。

### AC-3：业务拓扑页 Cytoscape 渲染 + 构建 + 异常高亮 — **PASS**
- [TopologyView.vue](file:///d:/code/medium/AIOps/frontend/src/views/TopologyView.vue)：
  - 数据集下拉 → `fetchGraph`：404 且 `error_code=GRAPH_NOT_FOUND` → 显示「触发图构建」按钮（L393-400），点击调 `buildGraph` 后 `pollTask` 轮询至终端态，成功则 `loadGraph` 刷新出图（L280-324）。
  - 有图快照 → cytoscape 渲染 nodes/edges（节点 label 取 `entityLabels` 映射的 external_entity_id，回退 entity_id；边 label 取 edge_type），`cose` 布局（L179-249）。
  - 检测 run 下拉按 `dataset_version_id` 前端过滤（`filteredRuns`，L74-76）→ 选中后取 `getRunResults`，将 `predicted_label==='ANOMALOUS'` 的 `subject_id` 集合与图节点 `entity_id` 匹配，加 `.anomaly` class 红底高亮（L331-349、L211-218）。
  - **NFR-6**：cytoscape 初始化 `try/catch`，失败置 `cyError` 渲染错误提示而非白屏（L245-248、L410-413）；`onUnmounted` 调 `destroyCy`+`stopPolling` 避免泄漏（L58-72）。
- 依赖：[package.json](file:///d:/code/medium/AIOps/frontend/package.json) 仅新增 `cytoscape`（dependencies）与 `@types/cytoscape`（devDependencies），**未引入 ECharts**；`node_modules/cytoscape` 存在。
- 浏览器走查（5 节点 4 边 + 红色高亮 +「异常 5」徽标）证据见 tasks.md Task 6；本评审在代码层确认渲染/构建/高亮三态逻辑完整且 build 通过。

### AC-4：结果分析页展示分数/标签/明细并标注评价边界，无伪造指标 — **PASS**
- [AnalysisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/AnalysisView.vue)：
  - 汇总 total/anomalous 取 `result_summary`（无则回退到结果条数/聚合）（L53-64）。
  - 分布：predicted_label 计数条形 + anomaly_score 的 min/max/avg（L75-106）。
  - 明细：subject/时间窗/raw_score/anomaly_score/predicted_label 列表（L253-280）。
  - 评价指标区：`availableMetrics` 仅从 `result_summary` 中**真实存在的数值型** precision/recall/f1/auc_roc/auc_pr 过滤得出；无则显示固定边界文案 `BOUNDARY_TEXT = '当前数据集无标签列，Precision/Recall/F1/AUC 对照与评价在离线测试侧完成'`（L13、L66-72、L209-221）。**绝不伪造数值**。
- 后端佐证：[tasks/detection.py L84](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/detection.py#L84) `run.result_summary = {"total": len(rows), "anomalous": anomalous}`，仅 total/anomalous；`compute_metrics` 全仓库 grep 确认**仅在 `tests/test_detection.py`（离线侧）与 `modules/detection/evaluation.py`（定义）出现**，业务路径（tasks/detection.py、tasks/correlation.py、schemas.py）无调用（D2 约束）。
- `frontend/src` grep `console.log`：**无残留**。

### AC-5：知识库管理页导入/列表/检索/删除可用 — **PASS**
- [KnowledgeView.vue](file:///d:/code/medium/AIOps/frontend/src/views/KnowledgeView.vue)：导入表单（title/source/doc_type select/content textarea）→ `createDocument`；列表 `listDocuments`（title/source/doc_type/chunk_count/created_at + 删除按钮，删除前 `window.confirm`，删除后同步剔除当前检索命中该 doc 的片段以保持一致，L92-106）；检索 `searchKnowledge(q, top_k)` 展示命中 text/score/source/chunk_index（L108-131、L238-251）。
- [api/knowledge.ts](file:///d:/code/medium/AIOps/frontend/src/api/knowledge.ts) 四函数路径与后端 `/api/knowledge/*` 一致（createDocument POST `/documents`、listDocuments GET `/documents`、searchKnowledge GET `/search`、deleteDocument DELETE `/documents/{id}`）。
- 浏览器走查（导入→列表→检索命中→删除后消失）证据见 tasks.md Task 8；代码层确认四步链路状态一致。

### AC-6：后端报告导出端点正确返回文件 — **PASS**
- [diagnosis.py L87-130](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py#L87-L130) `GET /api/diagnosis/runs/{diagnosis_run_id}/export?format=md|json`（默认 md）：
  - run 不存在 → 404 `DIAGNOSIS_RUN_NOT_FOUND`（复用 `_run_or_404`）。
  - report 为空 → 409 `DIAGNOSIS_REPORT_NOT_READY`。
  - format 非 md/json → 400 `INVALID_EXPORT_FORMAT`（spec 外的健壮性补充）。
  - `format=json`：`media_type=application/json`，body 为原 report JSON；`format=md`：`media_type=text/markdown`，body 为 `render_report_markdown(report)`；两者均带 `Content-Disposition: attachment; filename="diag_<短码>.{md|json}"`（短码取 id 末 8 位，L81-84）。
- [report.py L151-296](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py#L151-L296) `render_report_markdown` 为**纯函数**：不调用 LLM、不重算、不新增/篡改字段；末尾附 `json.dumps(report, sort_keys=True)` 原始数据块以保证逐字段可比对（NFR-4）。
- 证据：`test_stage6_export.py` 6 例全过，其中 `test_tr2_1_export_md_and_json_match_detail_report` 断言：
  - md 正文 `== render_report_markdown(report)` 且**末尾 JSON 块 == 详情 report**（逐字段一致）；
  - json 导出 `js.json() == report`（原 report，不重算不新增）；
  - 状态码 / Content-Type / Content-Disposition 附件头均正确。
  - 另覆盖：默认 md、空 report 409、不存在 404、非法格式 400。

### AC-7：前端导出按钮可下载且内容一致 — **PASS**
- [DiagnosisView.vue L221-231](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue#L221-L231)：报告区 panel-head 新增「导出报告」Markdown/JSON 按钮，仅当 `detailReport` 非空时可用（` :disabled="!detailReport || exporting"`），失败显示 `exportError`，不影响详情展示。
- [api/diagnosis.ts L86-106](file:///d:/code/medium/AIOps/frontend/src/api/diagnosis.ts#L86-L106) `exportRun`：`fetch` + `response.blob()` 触发浏览器下载（绕开固定解析 json 的 `http`）；优先取服务端 `Content-Disposition` 文件名，失败回退 `diag_<run末8位>.<format>`。
- 内容一致性由后端 AC-6 测试强制保证（导出 body == 详情 report）；spec 目录下 [diag_export_sample.json](./diag_export_sample.json) / [diag_export_sample.md](./diag_export_sample.md) 为真实 run 的导出样本，md 文末含原始 JSON 块可与 json 样本逐字段核对。tasks.md 记录走查下载文件字节数与字段一致。

### AC-8：不破坏现有功能 + 构建/测试通过 — **PASS**
- `npm.cmd run build` exit 0（见第一节）。
- 后端全量 pytest **82 passed exit 0**，0 失败，含新增 9 例，无回归。
- 现有 6 页代码未被改动：仅 [DiagnosisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue) 增量添加导出按钮与 `onExport`/`exporting`/`exportError`，其余 Health/Tasks/Data/Detection/Correlation 视图未触碰（grep 确认）。根 [README.md L16](file:///d:/code/medium/AIOps/README.md) M8 行已同步列全 10 页。

### AC-9：新页面与现有风格一致性（rubric，阈值 ≥4）— **PASS，独立评分 5/5**
- 4 个新页面全部复用全局 [style.css](file:///d:/code/medium/AIOps/frontend/src/style.css) 的 `.panel`/`.tbl`/`.badge`(含 -gray/-blue/-green/-amber/-red/-purple)/`.kv`/`.row`/`.muted`/`.err`/`.tag-anom`/`.tag-norm`（grep 确认均存在）。
- 局部 scoped 样式（`.page-title`/`.btn-link`/`.dist-*`/`.cy-canvas`/`.legend` 等）为微调，且 `.btn-link`/`.page-title` 的定义与现有 [DiagnosisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue) 完全一致，未引入新 UI 框架或独立样式体系。
- 未引入 ECharts；仅拓扑页硬性引入 cytoscape（符合 D1）。
- 走查 10 页对比无割裂（tasks.md 自评 5/5 与本评审代码层判断一致）。

### AC-10：前端业务流程完整性（rubric，阈值 ≥4）— **PASS，独立评分 5/5**
- 数据处理页选数据集、拓扑页选数据集→选检测 run（同数据集过滤）、结果分析页选检测 run、诊断页选 run 均为**下拉**；知识库导入/检索为表单输入。全程无需手动复制 ID。
- 跨页产物衔接：拓扑页检测 run 下拉按当前数据集过滤（`filteredRuns`），与数据处理/检测页的数据集概念一致。
- 本评审在代码层确认所有选择器均为 `<select>` 绑定 ref，无 `prompt`/手动粘贴 ID 入口。

---

## 三、约束核查

### 3.1 是否触碰 M1–M6 表结构 — **未触碰**
- Stage 6 新增 schema 仅 [schemas.py L129-139](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py#L129-L139) 的 `EntityMappingOut`/`EntityMappingListOut`（纯响应模型，非 DB 表）。
- `EntityMappingOut.entity_type` 通过 `validation_alias="external_entity_type"` 映射到模型**既有的** `external_entity_type` 列（[models_data.py L81](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_data.py#L81)），**未新增列、未改表**。
- `db/models_*.py`、`db/base.py`、`db/session.py` 无 Stage 6 改动（新增端点均在既有 router 内，无需迁移）。

### 3.2 是否触碰检测/关联/诊断核心业务逻辑 — **未触碰**
- 后端增量仅 3 处，均为**只读路由/纯渲染**，且未修改既有函数：
  - `datasets.py` 仅追加 `get_entities`（L244-255）；
  - `diagnosis.py` 仅追加 `export_run` + `_short_run_code`（L81-130），未改动 `create_diagnosis_run`/`list_runs`/`get_run`；
  - `report.py` 仅在文件末尾追加 `render_report_markdown`（L130-296），未改动 `compose_report`/`_build_prompt`/`AC7_FIELDS`（M6 报告组装逻辑保持原样）。
- `tasks/detection.py`、`tasks/correlation.py`、`tasks/diagnosis.py`、`modules/detection/*`、`modules/correlation/*`、`modules/diagnosis/graph.py`、`modules/diagnosis/tools.py`、`modules/diagnosis/llm.py` 均无 Stage 6 改动。

### 3.3 伪造证据核查 — **未发现伪造**
- **AC-4 无伪造指标**：前端评价区仅展示 `result_summary` 中真实存在的数值字段，否则显示边界文案；后端 `result_summary` 仅存 total/anomalous，`compute_metrics` 不进业务路径（见 AC-4 证据）。
- **AC-6/AC-7 导出内容与 report 逐字段一致**：`test_stage6_export.py` 用 `==` 强断言 md 末尾 JSON 块 / json 导出体与 `GET /runs/{id}` 的 report 完全相等；`render_report_markdown` 不调 LLM、不重算、不增删字段。无内容篡改。

---

## 四、代码质量观察（非阻塞，仅记录）

1. `.btn-link` 与 `.page-title` 的 scoped 样式在多个视图中重复定义（ProcessingView/AnalysisView/TopologyView/DiagnosisView/KnowledgeView 各自一份），可后续上提到全局 `style.css` 去重；当前各份定义一致，不构成缺陷。
2. [TopologyView.vue](file:///d:/code/medium/AIOps/frontend/src/views/TopologyView.vue) 内联了 `fetchGraph`（raw fetch，为读取 `error_code`）与 `loadEntityLabels`（复用 `http`），未走 `api/datasets.ts` 的 `getGraph`/`getEntities`。注释已说明原因（`http` 不暴露 error_code），属合理取舍；仅轻微重复。
3. `render_report_markdown` 在 md 中同时渲染了正文表格与文末原始 JSON 块，使 md 文件略冗余，但这是 NFR-4「逐字段一致」可测试性的刻意设计，可接受。

以上均不影响任一 AC 通过。

---

## 五、问题清单

**无 FAIL 级问题。** 仅第四节 3 条非阻塞代码风格建议。

---

## 六、最终结论

**Stage 6（首期）评审结论：PASS。**

- AC-1 ~ AC-8（rule 类）全部满足，有代码 + 实测证据；
- AC-9、AC-10（rubric 类）独立评分均为 5/5，超过 ≥4 阈值；
- 前端 build exit 0、后端 pytest 82 passed（含新增 9 例）无回归；
- 未越界改动 M1–M6 表结构或检测/关联/诊断核心业务逻辑；
- 未发现伪造指标或导出内容篡改。
