# 第一批并发修复验收

2026-12-29，修复检测器首次登记竞争，以及长异常导致 FAILED 无法落库的问题。[脱敏结构化记录](fix-p1-2026-12-29.json) 包含运行器 / 业务代码摘要、数据摘要、完整统计和专项回归结果。

## 修复内容

- 检测器及其版本：保留已有记录的只读查询路径；不存在时使用 MySQL `ON DUPLICATE KEY UPDATE` 原值更新，或 SQLite `ON CONFLICT DO NOTHING`，由唯一约束处理竞争。冲突后的查询使用 current read，避免 MySQL REPEATABLE READ 的旧快照看不到获胜记录。
- 不在登记方法中 commit / rollback，不丢弃调用方的待提交内容。首次创建仍可能持有行锁直到调用方事务结束；已有登记不新增写入或显式行锁。此实现优先保证正确性，没有声称缩短检测耗时。
- 所有状态事件的 `reason` 最多 255 字符；`TaskRun.error_summary` 最多 8,192 字符，超长部分以 `...` 标识，保证四字节 UTF-8 内容也不会超过 MySQL TEXT 容量。普通短错误保持原文。非平台异常原始堆栈仍进入本地运行日志，不上传到仓库。
- 原异常继续向调用方抛出；失败状态与事件一起提交，尚未提交的业务写入先回滚。没有表结构变更，不需要新增迁移。

## 验证结果

后端完整测试 **182 passed**，5 个既有 `datetime.utcnow` 弃用提示。已经把原来“必须出现登记冲突 / 超长字段”的基线断言替换为正确行为的回归断言。

真实 MySQL 8，`REPEATABLE-READ`，strict mode 开启：

| 回归场景 | 结果 |
| --- | --- |
| 两个独立连接都先读到检测器不存在，重复三轮 | 每轮两方均成功提交，只有一个检测器和一个版本，返回相同版本 ID |
| 检测器已存在、两个连接都先读到版本不存在，重复三轮 | 每轮两方均成功提交，只有一个版本 |
| 登记与调用方的其他写入一起回滚 | 提交前其他连接不可见，回滚后均无残留；无提前提交 |
| 已有版本再次登记 | INSERT / UPDATE / DELETE 数量为 0，已有停用标志保留 |
| 短错误、500 字符中文 / emoji、50,000 字符中文 / emoji | 均保存 FAILED 与结束时间；部分业务写入回滚，原异常仍抛出 |
| 50,000 字符异常的持久化摘要 | reason 255 字符；error_summary 8,192 字符 / 26,181 UTF-8 字节，无 MySQL 1406 |

再次运行与原基线相同的 `detection.json`：固定种子、54,000 行相同数据摘要、2 次每秒、10 秒负载、双线程 Celery worker，混合 12 次检测提交和 8 次列表查询。

| 观察项 | 修复前单轮 | 修复后单轮 |
| --- | ---: | ---: |
| 检测任务接收 | 12 | 12 |
| 检测任务成功 | 11 | 12 |
| 截止仍为 RUNNING | 1 | 0 |

本轮成功导入并核验 54,000 行后才开始负载，HTTP 写入不确定结果为 0，工作负载 worker 日志 ERROR 为 0。专项探针创建的 3 个预期 FAILED 任务不纳入 HTTP 负载统计。

以上是正确性复测，不是生产容量或性能提升实验：原基线与本轮起始库记录数不同，比较器标记不可比并退出 2，没有给出提升百分比。MySQL 时间字段仍可能只有秒级精度。运行环境是 Windows 本机 API / Celery threads 与 Docker MySQL / Redis，不能换算为 Linux prefork 容量。

## 复测命令

从仓库根目录执行，要求后端依赖环境与 Docker 已就绪，13306 / 16379 端口空闲：

```powershell
docker compose --project-name aiops-concurrency-fix-p1 -f deploy/compose.bench.yml -f deploy/compose.bench.native.yml up -d --wait mysql redis
Set-Location backend
python -m pytest tests/test_detection_registration.py tests/test_task_lifecycle.py -q
python -m scripts.concurrency.native --project-name aiops-concurrency-fix-p1 --verify-fixes --workload ../benchmarks/workloads/detection.json --data-dir ../artifacts/concurrency/data-v1 --prepare-file metrics-medium.csv --output ../artifacts/concurrency/fix-p1-repeat-01
Set-Location ..
docker compose --project-name aiops-concurrency-fix-p1 -f deploy/compose.bench.yml -f deploy/compose.bench.native.yml down
```

生成数据的命令见 [并发评估文档](../../docs/CONCURRENCY.md)。本轮实验容器与网络已停止移除，数据卷和本地原始结果保留。再验收空表冷启动时使用一个新的项目名，并给 native 传入相同名字；重复使用本轮项目会复用已有检测器登记，不再是首次登记场景。

此次没有自动重跑历史 RUNNING 任务。请求幂等、上传文件隔离、积压准入、队列隔离、outbox 与租约接管仍列为后续工作。
