# 数据库连接池耗尽排查手册

## 适用场景
payment-db（MySQL）连接数打满，应用侧出现 `Too many connections` 或获取连接超时，
payment-service 调用数据库大面积失败并向上游 order-service 传播。

## 典型现象
- payment-db 的 `Threads_connected` 接近 `max_connections` 上限。
- payment-service 日志出现 `HikariPool-Connection is not available, request timed out`。
- payment-db CPU 升高不明显，但活跃连接数持续高位，`SHOW PROCESSLIST` 出现大量 `Sleep` 连接。
- 上游 order-service / api-gateway 出现 5xx 超时，但自身指标正常。

## 排查步骤
1. 在 payment-db 执行 `SHOW PROCESSLIST` 与 `SHOW STATUS LIKE 'Threads_connected'`，确认连接是否打满。
2. 统计连接来源：`SELECT user, host, db, COUNT(*) FROM information_schema.processlist GROUP BY user, host, db;`，定位是哪个服务占满。
3. 检查 payment-service 连接池配置：`maximumPoolSize` / `maxActive` 是否大于数据库 `max_connections`。
4. 检查是否存在连接泄漏：长事务未提交、`finally` 未关闭连接、慢 SQL 持锁导致连接长期不归还。
5. 临时止血：`KILL` 空闲长连接，或调大 `max_connections`；根本措施是缩小应用连接池上限 + 修复泄漏/慢 SQL。

## 与根因定位的关系
当异常时间线上 payment-db 最早出现异常、且 payment-service 仅表现为调用数据库超时时，
根因候选应落在 payment-db（连接池耗尽），而非上游服务。
