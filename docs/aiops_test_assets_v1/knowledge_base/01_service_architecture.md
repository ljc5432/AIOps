# 电商微服务示例系统架构说明

> 本文档属于合成测试知识，不代表真实生产架构。

## 服务职责
- `api-gateway`：接收外部 HTTP 请求，将订单请求转发给 `order-service`。
- `order-service`：协调订单流程，并调用 `payment-service` 和 `inventory-service`。
- `payment-service`：处理支付请求，并访问 `payment-db`。
- `inventory-service`：处理库存查询和预留，与支付数据库无直接依赖。
- `payment-db`：保存支付业务数据。

## 主要依赖关系
`api-gateway` CALLS `order-service`；`order-service` CALLS `payment-service` 和 `inventory-service`；`payment-service` USES_DATABASE `payment-db`。

## 故障影响分析提示
当 `payment-db` 出现连接获取延迟时，`payment-service` 可能等待数据库连接；订单流程等待支付服务后，可能进一步影响 `order-service` 和 `api-gateway`。库存服务不在这条支付数据库依赖链上。

诊断时应使用当前运行数据验证上述关系是否与实际异常时间一致，不应仅凭本架构文档认定故障已经发生。
