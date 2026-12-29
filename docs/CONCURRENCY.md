# AIOps 并发评估与优化计划

当前阶段：已建立优化前基线，并修复第一批检测器登记与错误终态保存问题。分布式容量仍需单独测量。不能将异步返回 `202`、SQLite 测试或 SAMPLE 的 sleep 负载，描述为业务系统已支持某个生产 QPS。

已完成两组真实 MySQL / Redis / Celery threads 问题复现，发现重复任务以及检测器登记冲突引发的状态卡住，见 [本轮基线记录](../benchmarks/baselines/README.md)。这两组不是容量上限实验。

第一批修复使用数据库原子插入处理登记竞争，兼容 MySQL 的 REPEATABLE READ；已有登记不执行更新。任务事件 reason 限制为 255 字符，error_summary 最多 8,192 字符，避免 UTF-8 长异常再次使失败状态保存失败。无表结构变更，不需要新增迁移。详细验证见 [修复验收](../benchmarks/baselines/fix-p1.md)。

## 1. 当前问题与证据

| 优先级 | 问题 | 已确认的依据 | 后续优化与验收 |
| --- | --- | --- | --- |
| P0 | 同一次业务请求重复提交会创建多份任务 | `dispatch_task` 每次创建新 ID；相同 `Idempotency-Key` 与请求体的两次 HTTP 请求得到不同 ID | 按用户与幂等键建立唯一约束，并校验请求体摘要；并发重复请求仅创建、发布一份任务；同键不同内容返回冲突 |
| P0 | 同名上传可能覆盖尚未消费的文件 | 暂存路径仅由 `dataset_name` 与原始文件名拼接；两个待执行上传任务指向同一文件 | 每次上传使用不可碰撞的存储键，保存摘要；同名不同内容并发上传后分别导入各自数据 |
| 已修复 | 检测器首次并发登记发生唯一键冲突 | 原基线出现 `detector_key` 重复插入 | 原子登记 + 冲突后的 current read；三轮双连接首次登记和三轮版本缺失竞争均复用同一个版本；保留调用方事务 |
| 已修复 | 长错误使 FAILED 状态本身保存失败 | 原基线因 reason 超过 255 字符触发 MySQL 1406，回滚 FAILED | 事件与错误详情分别限长；MySQL strict mode 下 5 万字符中文 / emoji 异常仍可靠保存 FAILED |
| P1 | 消息发布与数据库提交之间存在空窗 | 先提交 `QUEUED` 再调用 `_enqueue`；模拟此处进程中断后，只剩排队记录 | 事务 outbox 与可重试发布，允许消息重复但不重复执行业务；覆盖提交后、发布前和发布后确认前的中断 |
| P1 | RUNNING 任务缺少接管机制 | 条件领取只允许 PENDING / QUEUED；旧 RUNNING 再投递也跳过业务 | 心跳 / 租约、过期接管与 fencing token；验证旧 worker 无法覆盖新尝试结果。`acks_late` 本身不能解决这个问题 |
| P1 | 接收端没有业务积压上限 | 创建路径中没有用户、任务类型或全局未完成数量检查 | 原子准入控制与明确的 `429` / `503`、重试提示；积压稳定受限，拒绝不创建孤立任务 |
| P2 | 不同资源类型任务共用 worker 默认队列 | compose 无队列路由和独立 worker 配额 | 导入 / 检测 / 模型调用分队列；混合场景下 SAMPLE 与只读接口的尾延迟不被重任务拖垮 |
| P2 | 查询列表会逐个访问事件关系 | `TaskRun.events` 默认惰性加载，列表序列化包含 events | 记录 SQL 次数并采用批量加载或列表摘要；固定列表长度时查询次数不随任务数线性增长 |
| P2 | 上传与导入的内存放大 | API 一次读取整个文件；解析、质量检查与逐条 ORM 对象在内存中处理 | 先测文件规模、峰值内存与数据库写入，再决定流式解析 / 批次写入，避免直接宣称批量化有效 |

现有数据库条件更新已经覆盖“同一个 task_id 的同一次尝试被两个 worker 同时领取”的竞争。它不能替代 HTTP 请求幂等、业务副作用幂等或 worker 崩溃恢复。

代码入口：[任务提交](../backend/aiops_platform/api/routers/tasks.py)、[领取与执行](../backend/aiops_platform/tasks/base.py)、[上传](../backend/aiops_platform/api/routers/datasets.py)。[基线复现测试](../backend/tests/test_concurrency_baseline.py) 保留尚未修复的行为；已修复的竞争与长异常期望已转为 [登记回归测试](../backend/tests/test_detection_registration.py) 和 [任务生命周期回归测试](../backend/tests/test_task_lifecycle.py)，不再要求出现缺陷。

## 2. 合成数据

从仓库根目录进入 `backend`，使用已安装后端依赖的 Python 环境：

```powershell
Set-Location backend
python -m scripts.concurrency.generate --output ../artifacts/concurrency/data-v1 --sizes smoke small medium large
```

| 规模 | 服务数 | 每条序列时间点 | 指标数 / 服务 | CSV 行数 |
| --- | ---: | ---: | ---: | ---: |
| smoke | 3 | 20 | 3 | 180 |
| small | 10 | 120 | 3 | 3,600 |
| medium | 30 | 600 | 3 | 54,000 |
| large | 100 | 1,200 | 3 | 360,000 |

三类指标为请求 p95 延迟、CPU 占比、错误率；每 10 秒一个点。固定种子 `20261227`，包含平稳波动、服务 000 的故障窗口以及服务 001 滞后一个点的延迟异常。全部服务名、时间和数值均为合成内容。

输出包括标准上传 CSV、独立 `expected-*.json` 注入标签和 `manifest.json`。清单保存行数、参数、字节数与 SHA-256。相同版本、种子及规模生成相同字节；运行器会检查文件摘要。标签只说明如何注入异常，不代表检测器应该达到某个准确率，也不会作为业务输入导入。

生成器要求空目录，避免覆盖旧基线。生成数据和原始测试产物默认位于被 Git / Docker 构建忽略的 `artifacts/concurrency/`；不加入用户数据、日志、模型或密钥。

## 3. 不依赖 Docker 的功能验证

```powershell
# backend 目录
python -m pytest tests/test_concurrency_baseline.py tests/test_concurrency_tooling.py -q
python -m scripts.concurrency.smoke --output ../artifacts/concurrency/http-smoke-01
```

smoke 自动启动独立的本机子进程，使用新 SQLite 文件、内存消息后端和同步 Celery，结束后仅停止自己启动的进程。它清除继承的项目配置，不读取 `.env`，不连接现有演示库。输出位于 `http-smoke-01/measurement/`。

这一步验证 HTTP 调用、报告、重复请求观察及退出清理，不测分布式吞吐量。SQLite smoke 限制主请求并发为 1；正式运行器还要求 `--allow-smoke` 才允许这种模式。普通生产入口没有 `__bench__/info` 标记，运行器会拒绝施压。

## 4. 独立分布式压测环境

本套 compose 是独立环境，不能与生产 compose 合并。数据库与 Redis 不映射宿主端口，使用独立网络、卷和一次性测试凭据；仅将 API 暴露在 `127.0.0.1:18080`。fake embedding、不配置外部 API key；当前工作负载不包含模型调用。正常服务入口、认证与生产部署配置均未改动。

```powershell
# 仓库根目录，需要已运行的 Docker Engine
docker compose -f deploy/compose.bench.yml config --quiet
docker compose -f deploy/compose.bench.yml up -d --build
docker compose -f deploy/compose.bench.yml ps
Invoke-RestMethod http://127.0.0.1:18080/__bench__/info
```

默认：1 个 API 进程，worker 使用 Linux prefork、并发 2、prefetch 1；后端与 worker 各 2 CPU / 2 GiB，MySQL 1 CPU / 1 GiB，Redis 1 CPU / 256 MiB。连接池为每个进程 size 10、overflow 20。先确认 Docker 分配的 CPU / 内存足够，再按设备配置调整，并记录实际参数。

镜像沿用后端锁定依赖与 CPU Torch；首次构建会下载较大的依赖。本工具未为压测新增重型 Python 依赖。容量结论只覆盖此配置。修改 `BENCH_WORKER_CONCURRENCY` 后应重建容器；接口记录的是声明值，仍需通过 worker 启动日志核对实际 pool / concurrency。

已安装后端依赖、希望先验证真实异步链路时，也可以只用 Docker 运行数据库和 Redis，让 API 与线程 worker 在当前 Python 环境运行：

```powershell
# 仓库根目录；此模式不要同时启动上面的容器 backend / worker
docker compose -f deploy/compose.bench.yml -f deploy/compose.bench.native.yml up -d --wait mysql redis
Set-Location backend
python -m scripts.concurrency.native --output ../artifacts/concurrency/native-duplicates-01
python -m scripts.concurrency.native --workload ../benchmarks/workloads/detection.json --data-dir ../artifacts/concurrency/data-v1 --prepare-file metrics-medium.csv --output ../artifacts/concurrency/native-detection-01
```

此变体仅把独立测试 MySQL / Redis 映射到 `127.0.0.1:13306` / `16379`，启动前检查端口属于本套 compose。API 与 worker 子进程不继承项目密钥，也不读取 `.env`；当前模型以 `create_all` 初始化测试库，不能代替迁移验收。worker 使用 threads、并发 2；宿主进程不受 compose 的 CPU / 内存上限约束。报告明确记录 server_os、pool、resource_profile、schema_setup，不能将 Windows 线程结果换算成 Linux prefork 容量。脚本结束后停止自己的子进程，数据库和 Redis 保留；结束整套实验时在仓库根目录执行带这两个 `-f` 参数的 `down`，不加 `-v`。

修复专项回归可加 `--verify-fixes`，在负载前执行确定性的双连接登记竞争、调用方回滚、已有记录只读和长异常测试。专项探针只使用新的合成键，不删除旧数据，也不预先登记统计检测器。用 `--project-name` 指定与 compose 的 `--project-name` 相同的新实验名，可以保留历史基线卷并验证空检测器表下的冷启动。具体命令见修复验收文档。

停止时使用 `docker compose -f deploy/compose.bench.yml down`，默认保留测量数据库。需要全新数据库进行下一组比较时，应先保存报告，再使用不同项目名启动隔离实验；运行器不自动删除数据库或卷。

## 5. 场景与命令

| 配置 | 默认到达负载 | 验证目标 |
| --- | --- | --- |
| `duplicates.json` | 10 次 / 秒 × 2 秒 | 同一幂等键、相同内容是否只产生一个任务 |
| `burst.json` | 20 次 / 秒 × 10 秒 | 接收速度、积压与处理速度是否脱节；SAMPLE 固定 sleep 1 秒 |
| `mixed.json` | 15 次 / 秒 × 20 秒 | 任务提交、列表、详情读取竞争；配比 4:3:3 |
| `ingestion.json` | 2 次 / 秒 × 10 秒 | 54,000 行导入与 SAMPLE、列表共享资源的影响；配比 1:3:1 |
| `detection.json` | 2 次 / 秒 × 10 秒 | 固定数据集重复检测与列表查询；配比 3:1 |

这些是预设到达率，不是测得的承载能力。上传场景每次使用不同测试数据集名，避免将已知的同名覆盖缺陷混入吞吐量实验；覆盖问题由独立正确性测试复现。

```powershell
Set-Location backend
python -m scripts.concurrency.runner --workload ../benchmarks/workloads/duplicates.json --output ../artifacts/concurrency/before-duplicates-01
python -m scripts.concurrency.runner --workload ../benchmarks/workloads/burst.json --output ../artifacts/concurrency/before-burst-01
python -m scripts.concurrency.runner --workload ../benchmarks/workloads/mixed.json --output ../artifacts/concurrency/before-mixed-01
python -m scripts.concurrency.runner --workload ../benchmarks/workloads/ingestion.json --data-dir ../artifacts/concurrency/data-v1 --output ../artifacts/concurrency/before-ingestion-01
python -m scripts.concurrency.runner --workload ../benchmarks/workloads/detection.json --data-dir ../artifacts/concurrency/data-v1 --prepare-file metrics-medium.csv --output ../artifacts/concurrency/before-detection-01
```

检测场景先上传固定文件并等到导入成功，检查实际入库条数等于 manifest；准备阶段不计入压测窗口。既有数据和已完成任务不会自动清理。对比实验必须保持相同的起始数据规模和预热方式，不能把旧库与全新库直接比较。

每个配置用固定种子预先选定操作序列。采用按时到达的开放负载，不因服务变慢而自动减小目标到达率；超过客户端在途上限或调度延迟上限的到达会记录为跳过，不进入无界等待队列。首次读取详情时如果尚无自己创建的任务，会记录 `no_known_task`。这些跳过都不能当成服务端已承载的请求。

建议先复制配置，逐档测试 1 / 5 / 10 / 20 次每秒；每档至少重复三轮。只有同一档、同一个配置摘要下的 before / after 才用于优化比较。不要并行启动多个场景，否则很难归因。观测客户端调度延迟、CPU、容器内存与 MySQL 连接数，排除压测机先饱和。

## 6. 指标口径

每次运行写入 `result.json`（脱敏请求记录、任务时间点与统计）和 `report.md`。不保存请求体、响应全文、Authorization、连接串、主机名或个人目录。

| 指标 | 含义 |
| --- | --- |
| planned / sent / client_skipped | 计划到达、实际发出、客户端未发出；三者要对账 |
| accepted_responses | 返回有效任务 ID 的 HTTP 202 次数；429 / 5xx / 超时不计入 |
| unique_accepted_tasks | 已确认接收的不同任务数；幂等生效后应小于重复响应次数 |
| succeeded / terminal / outstanding | 完整成功、所有已观测终态、截止时未到终态；部分成功不混入完整成功 |
| uncertain_submission_outcomes | 超时、传输错误、5xx、协议错误的写请求；可能已创建任务，不能宣称任务未丢失或不存在 |
| accepted_responses_per_load_s | 接收次数 / 实际主请求窗口（含窗口末尾请求返回的耗时） |
| succeeded_tasks_per_total_s | 完整成功任务数 / 主请求加排空观察窗口；不等于接收率 |
| queue_wait / execution / server_end_to_end | 分别使用 started−queued、finished−started、finished−created；缺失值保持缺失 |
| client_observed_end_to_end | 从提交到首次观测终态，包含网络及轮询误差 |
| by_operation / by_task_type | 分别查看接口尾延迟及导入、检测、SAMPLE 的排队和执行时间 |

延迟给出样本量、p50 / p95 / p99 / max；小样本分位数只验证统计输出，不适合简历。轮询流量单独统计，但仍实际消耗服务资源。所有任务状态采样只涉及本轮已知任务，不能充当全局队列深度；截止时还有未知写结果或未完成任务时，报告不能证明可靠交付。

当前 MySQL 时间列未声明小数秒精度，实际时间可能量化到秒；不能据此解读毫秒级排队差异。多主机还需校时。后续可通过高精度时间列迁移和服务端排队直方图改进观测。客户端 HTTP 时间采用单调时钟，不受这个字段精度限制。

当前协议只覆盖直接访问 API，不经过 Nginx。正式 Nginx 按 IP 限流会使单机压测提前收到 429，需另开“入口限流验收”，不能把它与后端容量比较混为一谈。

## 7. 故障实验与优化顺序

| 实验 | 已自动化程度 | 实际验收条件 |
| --- | --- | --- |
| 重复 HTTP 提交 | 本地复现测试 + 分布式 duplicates 负载 | 同一键相同内容只创建一个任务；冲突内容被拒绝 |
| 同名上传 | 本地暂存目录复现测试 | 两份任务引用不同、内容正确的文件 |
| 同一任务并发领取 | 既有双连接测试 | 当前尝试仅执行业务一次；仍需补 MySQL 下的独立 worker 竞争 |
| 提交后发布前中断 | 本地函数边界模拟 BaseException | outbox 可扫描并重投；需在真实进程中断后重新验收 |
| worker 运行中崩溃 | 本地复现旧 RUNNING 被跳过 | 在独立环境识别本轮 task_id 的 RUNNING 后终止测试 worker，验证有限时间恢复；需要真实 broker 与后续租约实现 |
| Redis 暂时不可用 | 暂未运行的隔离环境实验 | 记录明确失败 / 可重试与持久化任务对账；恢复后不能永久卡住或重复副作用 |

只在独立 benchmark 项目中执行故障注入，禁止针对演示 / 用户业务容器运行 stop、kill 或清库。当前没有向生产 API 添加 sleep 参数、故障开关或任意任务执行入口。

第一批 **检测器登记竞争 + 错误终态保存** 已修复，接下来完成 **请求幂等 + 上传文件隔离**，再加 **原子准入与队列隔离**，随后完善 **outbox + 租约接管**。列表批量加载可以独立优化。每一步先用同一套数据与场景测量，再决定下一项，避免同时更改多项导致无法解释收益。此次不自动重跑历史 RUNNING 任务；崩溃接管和业务副作用幂等仍需后续实现。

对比命令（相同场景的实际结果文件）：

```powershell
python -m scripts.concurrency.compare ../artifacts/concurrency/before-burst-01/result.json ../artifacts/concurrency/after-burst-01/result.json --output ../artifacts/concurrency/compare-burst-01.md
```

比较器检查配置摘要、数据摘要、运行模式、客户端信息、起始任务 / 数据集数量和运行器版本。字段不同、运行中代码发生变化或 SQLite smoke 会标记不可比并退出 2，不给提升百分比。报告还记录业务 Python 代码摘要，便于追踪优化版本。即使元数据匹配，也需人工确认硬件、资源配额、实际数据库体积与预热条件。修好幂等后，duplicates 场景加 `--require-idempotency` 可作为门禁；修复前退出 2 是预期结果。

简历中的容量与提升数字必须等分布式测试完成、三轮结果稳定后再填写，并附硬件、负载、成功率和延迟口径。
