# 缓存击穿与 Redis 饱和排查手册

## 适用场景
热点 key 失效或被攻击导致请求穿透到数据库/后端，Redis 自身或其后端被打满。
本场景与 order-service / payment-service 的支付链路无直接拓扑关联，用于知识检索时作为**无关主题**对照。

## 典型现象
- Redis `used_memory` 接近 `maxmemory`，出现 `OOM command not allowed` 或大量 eviction。
- 热点 key 过期瞬间后端 QPS 突增（缓存击穿）。
- 缓存命中率 `hit_rate` 骤降。

## 排查步骤
1. 查看 Redis 内存、命中率、慢日志与 `bigkeys`。
2. 定位热点 key，设置永不过期 + 互斥锁重建，或本地缓存兜底。
3. 检查是否存在缓存穿透（恶意查询不存在的 key），加布隆过滤器。

## 与根因定位的关系
若调用链实体为 order-service / payment-service / payment-db 且无 Redis 节点，
本主题不应作为诊断证据命中，仅用于验证检索不会误召回无关知识。
