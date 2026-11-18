# 服务线程池耗尽与请求超时排查手册

## 适用场景
payment-service 自身线程池/工作队列打满，导致请求排队超时，即使下游 payment-db 正常也无法及时响应。

## 典型现象
- payment-service 的 `http_server_requests_seconds` P99 显著升高，出现 `ReadTimeout`。
- 工作线程数 `executor.active` 接近 `executor.max`，任务队列持续堆积。
- payment-service CPU 不一定高，但线程都阻塞在等待下游或锁上。
- order-service 调用 payment-service 超时，但 payment-db 连接数与响应时间正常。

## 排查步骤
1. 查看 payment-service 线程池指标：活跃线程数、队列长度、拒绝次数。
2. 抓取线程栈（jstack / py-spy），确认线程阻塞点：是等待下游响应、锁竞争，还是慢代码。
3. 若阻塞在下游调用，进一步排查下游（payment-db）；若阻塞在内部锁/计算，则为服务自身问题。
4. 临时止血：扩容实例、调大线程池、降级非核心接口；根本措施是消除阻塞点或扩容。

## 与根因定位的关系
当 payment-service 异常早于 payment-db、且 payment-db 指标正常时，根因更可能在 payment-service 自身（线程池耗尽），而非数据库。
