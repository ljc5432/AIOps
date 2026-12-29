<div align="center">

# AIOps 智能故障诊断平台

**从异常信号到诊断证据，一站式分析服务故障。**

指标与日志处理 · 异常检测 · 服务拓扑 · 根因候选排序 · Runbook RAG

[![CI](https://github.com/ljc5432/AIOps/actions/workflows/ci.yml/badge.svg)](https://github.com/ljc5432/AIOps/actions/workflows/ci.yml)

[界面预览](#界面预览) · [核心实现](#核心实现) · [系统架构](#系统架构) · [快速开始](#快速开始) · [验证与边界](#验证与边界)

</div>

## 项目介绍

服务发生故障时，指标、日志、调用关系和处置手册通常分散在不同位置。AIOps 将这些信息接入同一个分析流程：导入数据、检测异常、结合服务依赖关系对根因候选排序，再检索运维手册，形成带证据和待确认项的诊断报告。

项目提供可视化工作台和异步任务记录，可以沿着一次检测运行追踪关联结果、候选依据与诊断输出。

## 界面预览

### 服务拓扑与异常上下文

以从左到右的依赖布局展示业务链路，服务与数据库使用独立卡片；叠加一次检测运行后，区分正常、异常与未判定节点。

- 搜索服务并按 Enter 定位；支持拖动、缩放、适应画布及自由布局。
- 点击节点查看异常分数、时间窗及上下游，沿依赖列表继续跳转。
- 点击连线查看调用方、依赖方与关系类型，关系标签可按需显示。

<p align="center">
  <img src="docs/images/topology.jpg" width="1000" alt="新版业务拓扑：服务卡片、有向依赖、检测状态与实体列表" />
</p>

<details>
<summary>展开查看节点详情与上下游追踪</summary>

![支付服务的检测分数、依赖数据库及上游订单服务](docs/images/topology-detail.jpg)

</details>

### 数据质量与知识库问答

<table>
  <tr>
    <td width="50%" align="center"><strong>导入质量报告</strong></td>
    <td width="50%" align="center"><strong>带来源的运维问答</strong></td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/data-quality.jpg" alt="窄屏数据处理页面：导入批次、有效记录及数据质量检查" /></td>
    <td valign="top"><img src="docs/images/assistant.jpg" alt="窄屏智能对话页面：离线手册摘录与可追溯引用" /></td>
  </tr>
</table>

<details>
<summary>展开查看全域态势总览</summary>

![合成支付故障案例：检测结果、异常热力图与根因候选](docs/images/overview.jpg)

</details>

> 以上为真实运行截图，使用合成 core_scenario 数据。对话截图为明确标注的离线手册摘录，未调用生成模型；截图内的小样本检测分数仅用于检查该场景流程。详见 [展示说明](docs/SHOWCASE.md)。

## 核心实现

| 能力 | 实现方式 | 对应代码 |
| --- | --- | --- |
| 多源数据处理 | 指标、日志、事件与拓扑的解析、字段映射、标准化和质量报告 | [data_processing](backend/aiops_platform/modules/data_processing) |
| 可替换的异常检测 | 统计 Z-score 与 Isolation Forest，保留检测运行及异常事件 | [detection](backend/aiops_platform/modules/detection) |
| 可解释的候选排序 | 综合依赖关系、异常先后、强度和持续时间打分，输出各项依据 | [ranker.py](backend/aiops_platform/modules/correlation/ranker.py) |
| 图流程诊断 | LangGraph 编排证据收集、候选分析与报告生成 | [diagnosis](backend/aiops_platform/modules/diagnosis) |
| Runbook 检索与问答 | 文档分块、向量检索、上下文组装与来源引用 | [knowledge](backend/aiops_platform/modules/knowledge) / [conversation](backend/aiops_platform/modules/conversation) |
| 异步任务与并发治理 | 请求幂等、原子准入、事务 outbox、租约恢复、fencing 与分队列 Celery；批量导入和检测写入 | [tasks](backend/aiops_platform/tasks) |
| 可视化工作台 | 质量报告、时间序列、拓扑与诊断结果；拓扑支持有向依赖布局、状态叠加和上下游追踪 | [frontend](frontend/src) |

根因输出是辅助排查的候选排序，仍需结合现场信息核实。报告保留待确认项，帮助区分已有证据和后续检查。

## 系统架构

~~~mermaid
flowchart LR
    UI[Vue 3 工作台] --> N[Nginx]
    N --> API[FastAPI]
    API --> DB[(MySQL)]
    DB --> MT[Outbox 发布 / 租约恢复]
    MT --> R[(Redis)]
    R --> W[分队列 Celery Worker]
    W --> DB
    DB --> PM[跨进程任务指标]
    D[指标 / 日志 / 事件 / 拓扑] --> P[解析与标准化]
    W --> P
    P --> AD[异常检测]
    AD --> C[异常关联与候选排序]
    C --> G[LangGraph 诊断]
    K[Runbook 文档] --> Q[(Qdrant)]
    Q --> G
    G --> M[模型网关 / MockLLM]
    G --> O[结构化报告与证据]
    O --> DB
~~~

| 层次 | 技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vite、ECharts、Cytoscape.js |
| API 与任务 | FastAPI、Pydantic、Celery、LangGraph |
| 持久化与检索 | SQLAlchemy 2、Alembic、MySQL 8、Redis 7、Qdrant |
| 交付与验证 | Docker Compose、Nginx、pytest、GitHub Actions |

## 快速开始

命令从仓库根目录执行。准备 Docker 与 Compose v2；首次构建需要下载镜像和依赖。

### 1. 准备配置

~~~powershell
Set-Location deploy
Copy-Item .env.example .env
~~~

编辑本地 .env：

- 替换全部 CHANGE_ME_* 占位值。数据库与 Redis 密码变更后，同步更新连接 URL；URL 中的特殊字符需要编码。
- 在 TLS_CERT_DIR 目录准备 server.crt 和 server.key。证书准备与端口配置见 [部署手册](deploy/README.md)。
- 示例使用真实向量模型，需准备 deploy/models/ 下的对应模型目录，或配置可访问的模型来源。

只验证页面与业务流程时，可设 EMBEDDING_PROVIDER=fake，并清空 EMBEDDING_MODEL_PATH。伪嵌入没有语义检索质量，不能据此评估 RAG 效果。LLM_API_KEY 留空时诊断使用 MockLLM，推理文字为模板内容。

### 2. 启动并手动导入演示数据

~~~powershell
docker compose up -d --build
docker compose ps
docker compose --profile seed run --rm seed
~~~

按示例配置访问 https://localhost:8443，使用 admin 和自行设置的 ADMIN_INITIAL_PASSWORD 登录。演示数据需要显式执行 seed，不会随首次启动自动导入。

### 3. 走完一次诊断流程

1. 在「数据」选择 core_scenario，检查导入批次与质量报告。
2. 在「检测」选择数据集版本并运行检测，查看异常时间窗。
3. 在「拓扑」关联该次检测，查看异常服务与依赖关系。
4. 在「关联」运行分析，检查候选排序及证据。
5. 在「诊断」生成报告；在「智能对话」检索相关 Runbook 并核对引用。
6. 在「任务」回看运行状态和错误记录。

## 验证与边界

[GitHub Actions](https://github.com/ljc5432/AIOps/actions/workflows/ci.yml) 对后端执行 pytest，对前端执行构建、拓扑布局、网络重试与轮询测试。后端单测使用 SQLite 和同步任务；分布式验收另用受资源限制的 Linux / MySQL / Redis / Celery prefork。真实 Qdrant 与外部模型需单独验收。

并发评估工具提供固定种子数据、三轮只读 / 混合负载、超载保护和真实故障注入；分别统计受理、完成、排队和总耗时。实现与复现步骤见 [并发治理](docs/CONCURRENCY.md)，实测指标见 [量化报告](benchmarks/baselines/concurrency-v2-results.md)。容量仅覆盖报告中的直连 API、资源和数据规模；不据此声明公网或外部模型吞吐量，也不与旧 Windows 环境计算提升比例。

| 2026-12-29 独立 Linux 实测 | 结果 |
| --- | --- |
| 50 次列表查询/s，每轮 30 秒，3 轮 | 4,500 次全部成功，HTTP p95 17.34–18.07 ms |
| 20 主请求/s，每轮 60 秒，3 轮；54,000 行检测与查询混合 | 162 个检测任务全部成功，排队 p95 0.55–0.69 s，端到端 p95 1.40–1.73 s |
| 200 次同键重试 | 仅 1 个逻辑任务 |
| 360,000 行导入中杀掉 Worker | 自动第 2 次尝试成功，精确导入 360,000 行，恢复 63.18 s |

混合负载每轮实际为 54 次检测提交与 1,146 次查询，20 主请求/s 不表示每秒完成 20 个检测。API 配额为 2 CPU / 2 GiB，compute 同配额、prefork 并发 2；完整配额、失败实验及故障结果见上述报告。

~~~powershell
# 已安装后端依赖的 Python 环境
Set-Location backend
python -m pytest -q

# 另一个终端，从仓库根目录执行
Set-Location frontend
npm ci
npm test
npm run build
~~~

- 合成案例用于复现数据链路与检查结果，不能代表生产故障的泛化性能。
- 候选排序使用确定性规则，不等同于因果推断；平台不自动执行修复操作。
- 接入外部模型时，问题和相关证据可能发送到模型提供方。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [展示说明](docs/SHOWCASE.md) | 截图来源、演示条件与建议演示顺序 |
| [部署手册](deploy/README.md) | 环境变量、TLS、模型与常见问题 |
| [运行手册](deploy/RUNBOOK.md) | 运行维护与故障处理 |
| [后端说明](backend/README.md) | API、任务与开发入口 |
| [并发评估](docs/CONCURRENCY.md) | 已发现问题、合成数据、压测步骤与优化验收标准 |
| [GitHub 托管与部署](docs/GITHUB_DEPLOYMENT.md) | 私有仓库、CI 与服务器部署的关系 |
