# Stage 5：系统集成与部署交付 — Independent Review

> 仅 Review 阶段可写。实现者自验不作为最终结论；本文件记录独立评审的检查点、证据与结论。
> 规格：[spec.md](./spec.md)；实现队列与证据：[tasks.md](./tasks.md)。

## Review 概览

- **评审者**：独立只读 general_purpose 子代理（fresh context，与实现者隔离）。
- **评审方式**：对照 spec.md 的 AC-1~AC-13 复核 tasks.md 中记录的证据，并对仍在运行的容器栈做**现场抽查**（前端 http://localhost:18080、后端直连 http://localhost:18000），确认证据为真实容器请求而非「测试全绿推断」。
- **只读约束**：评审者未修改任何文件、未启停容器、未改数据库状态。
- **Rubric**：AC-12、AC-13 按 spec.md anchors 打 1-5 分，≥3 通过，附打分依据。

## AC 复核清单（Review 1 结论）

| AC | 类型 | 结论 | 关键证据 / 现场抽查 | 备注 |
|----|------|------|---------------------|------|
| AC-1 前端关联页可触发新关联 | rule | **PASS** | CorrelationView 含 SUCCEEDED 过滤的检测运行下拉 + 触发按钮 → createRun → getTask 轮询 → 自动选中新运行；现场 `/api/correlation/runs` 含 `crun_e67c03c8`（FK→`drun_62ff0d87`），worker 日志 task 已接收并 SUCCEEDED | 无 |
| AC-2 前端完整业务闭环可连续操作 | rule | **PASS** | 现场 DB + worker 日志确认纯 UI 链路：`drun_62ff0d87`→`crun_e67c03c8`→`diag_0b4b7403`，每步产物以下拉被下一步选中，未复制 ID、未调原始 API | 无 |
| AC-3 检测结果预测/实际标签对照 | rule | **PASS**（含范围决策） | `predicted_label` 已展示（DetectionView L196/L204-208，现场 results API 每行含 predicted_label）。**无 ground_truth 对照**为已记录的范围决策：DetectionResult 无 ground_truth 列、core_scenario 数据无标签列、ground truth 在 docs/.../expected/ 且业务代码禁止读取（NFR-5），新增列违反「不改 M1–M6 schema」硬约束。非静默缺口 | 对照半部分为合理范围收敛，见 Findings |
| AC-4 全栈一键启动且全部健康 | rule | **PASS** | 现场 `docker compose ps -a`：mysql/redis/qdrant/backend healthy，worker/frontend Up，seed Exited(0)；`:18080`→200；nginx `/health`→200；直连 `:18000/health`→200 | 无 |
| AC-5 容器内置置数据集可用 | rule | **PASS** | `docker compose exec backend ls /docs/.../core_scenario` → 6 文件齐全；seed 导入成功（`/api/datasets` 200） | 无 |
| AC-6 开箱有演示数据 | rule | **PASS** | `/api/datasets`→200 1 项（core_scenario）；`/api/knowledge/documents`→200 total=5；`/api/knowledge/search?q=连接池`→200 total=5 hits=5；seed Exited(0) | 无 |
| AC-7 无 key 无外网诊断降级跑通 | rule | **PASS** | `GET /api/diagnosis/runs/diag_0b4b7403`→200 status=SUCCEEDED，report 含六字段（phenomena/candidates/evidence/reasoning/uncertainty/to_confirm）共 12 key，无 500；容器默认无 LLM_API_KEY、EMBEDDING_PROVIDER=fake | 无 |
| AC-8 部署配置经 .env 注入且完整 | rule | **PASS** | 变量名比对 deploy/.env.example(37) ⊇ backend/.env.example(29)；compose backend/worker/seed environment 全用 `${VAR:-default}`，无硬编码业务字面值；现场栈跑在覆盖端口（13306/16379/16333/18000/18080）证明注入生效 | 无 |
| AC-9 文档与代码一致 | rule | **PASS** | grep backend/README.md 无「Stage 0/占位/工程骨架/M1–M6 占位」；deploy/README.md 与根 README.md 均存在且内容完整 | 无 |
| AC-10 真实容器内端到端跑通全链路 | rule | **PASS** | 四步均有现场 HTTP 证据 + 真实 worker 执行（非测试推断）：detection/correlation/diagnosis 各 task 在 worker 日志有接收/成功记录，时间戳与 run created_at 吻合；FK 链 drun→crun→diag 现场确认 | 无 |
| AC-11 测试不回归 + 前端构建通过 | rule | **PASS** | 评审者独立复跑 `backend/.venv python -m pytest -q` → **73 passed in 22.91s** exit 0（与基线一致）；前端容器镜像由 `docker compose up --build` 构建成功（vue-tsc + vite 通过），现场 dist 正常服务 | 无 |
| AC-12 前端跨页面流程连贯性 | rubric | **5/5**（≥3 通过） | 四阶段纯浏览器走完；现场复核链路 FK 与 worker 时间戳；每页下拉选上一步产物 + 按钮触发 + getTask 轮询反馈 + 结果完整渲染，全程不离开前端、不复制 ID。完全命中 5 分 anchor | 无 |
| AC-13 部署说明可读性 | rubric | **4/5**（≥3 通过） | deploy/README 覆盖 anchor 全部要素：环境要求/一键命令/配置表/端口冲突覆盖/降级与开启真实模型/幂等 seed/5 步验证/6 FAQ。评审后已据其非阻塞建议补齐两处（见 Findings 处理） | 非阻塞 nits 已处理 |

## 发现物（Findings）

**无 FAIL 项、无证据不一致。** tasks.md 记录的每个 run id / task id / 计数 / 时间戳均与现场 API 及 worker 日志吻合，无伪造或由「测试全绿」推断之处。

1. **AC-3 范围决策（非失败）**：预测 vs 实际对照的「对照」半部分有意未实现。理由充分且非静默：① tasks.md Task 6 已记录并明确提请评审核对；② DetectionResult 模型无 ground_truth 列，新增违反 spec 硬 Non-Goal「不改 M1–M6 schema」与 NFR-1；③ ground truth 位于 docs/.../expected/，工程约定与 NFR-5 禁止业务代码读取；④ 导入数据 metrics.csv 无标签列。按 AC-3 自身条件措辞（「实际标签可用时展示对照」），实际标签在业务数据层按设计不可用，对照正确缺失。predicted_label 已展示并现场验证。**结论：合理范围收敛，不阻塞。**

2. **deploy/README.md 两处非阻塞清晰度 nits（评审后已补齐）**：
   - 验证段示例用默认端口（8080/8000），未提醒覆盖端口时替换 → 已加提示。
   - 未警示首次后端构建较慢（torch 下载约 2 GB，10–15 分钟）→ 已在「环境要求」加说明。
   - （实现者额外发现并修复）验证段原写 `curl .../api/health`，实际健康端点在根路径 `/health`（`/api/health` 返回 404）→ 已修正为 `/health`。
   - 以上均为文档改动，不影响运行栈与 PASS 结论。

## Review History

- **Review 1**（独立只读子代理）：完成。结论 **PASS** — 11 条 rule AC 全部通过，AC-12=5/5、AC-13=4/5 均达阈值 ≥3。无需修复项，无需重跑。评审后对 deploy/README 做了非阻塞文档润色（见 Findings 第 2 条）。
