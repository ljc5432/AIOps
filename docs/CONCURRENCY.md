# AIOps 并发治理与可复现实验

本轮治理覆盖任务提交、积压控制、数据库写入和故障恢复。容量结论见 [量化验收报告](../benchmarks/baselines/concurrency-v2-results.md)；HTTP 202 表示持久化受理，任务是否完成需要查询终态。

## 实现与保证

| 问题 | 当前实现 | 验证入口 |
| --- | --- | --- |
| HTTP 重试创建多份任务 | 用户、操作路径和 Idempotency-Key 的摘要标识；相同内容复用，异内容返回 409 | 200 次重复提交、MySQL 独立连接竞争 |
| 无界积压 | 短事务预留全局、用户、类型额度，默认未完成上限 100 / 60 / 50；满载返回 429 和 Retry-After | 原子准入与超载验收 |
| 提交后、发布前中断 | 业务资源、任务、额度、幂等记录、outbox 一起提交；独立维护进程发布与重投 | Redis 停机期间受理，恢复后排空 |
| Worker 崩溃后一直 RUNNING | 数据库租约、独立会话心跳、过期重投与有限重试 | 真实导入中 SIGKILL 专用 Worker |
| 旧尝试覆盖新结果 | 提交检查租约 token、期限和运行预算；业务写入、终态、额度释放同一事务 | 两个 MySQL 会话的旧 Worker 写入回滚 |
| 同名上传覆盖 | 内部随机存储键、分块保存、SHA-256 校验；拒绝和未提交失败清理文件 | 同名不同内容并发上传与重试 |
| 上传与导入内存放大 | 默认文件上限 64 MiB，请求体流式计数；CSV / JSONL / Parquet 分批解析，指标批量 INSERT | 无 Content-Length 超限、跨批次去重 |
| 检测写入放大 | 特征按需读取并分批消费，结果每批最多 1,000 条 INSERT；批量指标与检测结果使用带毫秒时间前缀及随机后缀的 ID，改善聚簇索引写入局部性 | 2,001 条结果三批写入、ID 格式与原业务回归 |
| 任务列表 N+1 | selectinload 批量加载事件，SQL 次数不随本页任务数线性增长 | 查询数回归 |
| 前端重试放大 | 不确定写入复用幂等键、退避抖动、串行轮询、后台暂停、已受理任务继续查询 | 网络故障与轮询测试 |
| 跨进程任务指标缺失 | 独立 exporter 查询数据库，观察全部 Worker 的提交状态、积压、outbox 与租约 | 跨会话指标测试与资源采样 |

核心代码：[submission.py](../backend/aiops_platform/tasks/submission.py)、[base.py](../backend/aiops_platform/tasks/base.py)、[maintenance.py](../backend/aiops_platform/tasks/maintenance.py)、[metrics_exporter.py](../backend/aiops_platform/tasks/metrics_exporter.py)。

消息允许重复投递，数据库领取和提交检查阻止重复提交结果。外部模型调用、网络请求不随数据库事务回滚，不能承诺外部副作用 exactly-once。

## 部署必须同步变更

1. 备份并停止旧版本写入及全部旧 Worker。由新 backend 启动迁移到 0003_task_reliability。
2. 同时运行 maintenance，它直接使用数据库恢复和发布任务。
3. 按队列运行 worker-control、worker-ingestion、worker（compute）、worker-diagnosis。旧版默认队列 Worker 无法消费新任务。
4. 运行 task-metrics；需要告警时启用 monitoring profile。核对队列年龄、未发布 outbox、过期租约和 exporter 可用性。
5. 配置额度、连接池、任务预算和上传上限，见 [配置示例](../deploy/.env.example)。额度是未完成任务数量，不能解释为每秒吞吐量。

迁移不给旧任务虚构归属，历史任务由管理员查看。旧 RUNNING 无租约，不自动重跑；旧 QUEUED 不自动生成 outbox。升级前应排空，遗留任务需人工确认副作用后处理，禁止旧 Worker 与新恢复流程交叉写入。

MySQL 在 1 GiB 配额下使用 256 MiB buffer pool、IO capacity 1,000；保留 innodb_flush_log_at_trx_commit=1 和 sync_binlog=1。参数需随实际磁盘与内存调整，不能只增加连接数或 Worker。

## 固定合成数据

在 backend 目录使用已安装依赖的 Python：

```powershell
python -m scripts.concurrency.generate --output ../artifacts/concurrency/data-v2 --sizes smoke small medium large
```

| 规模 | 服务数 | 每条序列时间点 | 指标数 / 服务 | CSV 行数 |
| --- | ---: | ---: | ---: | ---: |
| smoke | 3 | 20 | 3 | 180 |
| small | 10 | 120 | 3 | 3,600 |
| medium | 30 | 600 | 3 | 54,000 |
| large | 100 | 1,200 | 3 | 360,000 |

固定种子 20261227，每 10 秒采样，含平稳波动、故障注入及滞后异常。manifest 保存行数、参数、字节数与 SHA-256；标签不作为业务输入。生成器要求空目录，原始产物在被 Git / Docker 忽略的 artifacts/concurrency/。

## Linux 分布式验收

独立 compose 不与生产配置合并，仅暴露本机 API / 指标端口。MySQL / Redis 使用专用网络、卷和测试凭据，不调用外部模型。

```powershell
# 仓库根目录，使用新的项目名保留旧卷
docker compose -p aiops-concurrency-v3 -f deploy/compose.bench.yml config --quiet
docker compose -p aiops-concurrency-v3 -f deploy/compose.bench.yml up -d --build --wait
Set-Location backend
python -m scripts.concurrency.acceptance --project-name aiops-concurrency-v3 --phase all --output ../artifacts/concurrency/acceptance-v3-all-01 --data-dir ../artifacts/concurrency/data-v2
```

输出目录必须全新，phase 可选 functional / loads / faults / all。故障注入只接受 aiops-concurrency-* 项目，并核对容器归属；不得对生产或演示环境运行。

预先约定的标准见 [ACCEPTANCE.md](../benchmarks/ACCEPTANCE.md)：三轮 50 主请求/s × 30 s 只读；三轮 20 主请求/s × 60 s 混合负载，检测与列表权重 1:19，每轮重新导入固定 54,000 行数据；超载为 30 次 SAMPLE 提交/s × 10 s，验证积压上限和拒绝行为。SAMPLE 固定 sleep 1 s，不能换算为检测吞吐量。另测 200 次同键重试、同名上传、Redis 停机、Worker 中断。

运行器采用开放到达负载，记录客户端跳过、调度延迟、未知写入、完成率和任务耗时。相邻负载前等待额度排空。报告核对镜像与业务源码摘要（CRLF 统一为 LF），记录实际 prefork 并发、容器配额、资源采样和数据库连接高水位。可用 scripts.concurrency.summarize 导出不含原始请求的汇总。测试结束在仓库根目录执行以下命令，保留卷与报告：

```powershell
docker compose -p aiops-concurrency-v3 -f deploy/compose.bench.yml down
```

## 功能回归与边界

backend 执行 python -m pytest -q；frontend 执行 npm ci、npm test 和 npm run build。SQLite eager 和 Windows threads 仅检查功能，容量使用 Linux / MySQL / Redis / prefork。早期 [问题基线](../benchmarks/baselines/README.md) 的部署、数据和队列不同，不能计算前后提升百分比。

容量测试直连 API，未经过正式 Nginx 每 IP 120 次普通 API 请求/分钟限制；不包含公网、TLS、真实鉴权、大量在线用户和外部模型配额。短时验收不能代替长期稳定性、持续数据增长、多机故障或完整生产容量规划。

准入事务仍有一个短暂的全局数据库锁，不是无限横向扩展。去重集合与特征网格随数据规模增长；JSON 数组仍整文件解析，受文件上限和独立 Worker 约束。任务、事件、幂等记录、暂存文件的保留清理，以及外部模型限流、跨节点容灾，需按使用规模另行设计。
