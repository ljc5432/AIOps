# SC-001：支付数据库连接池耗尽

## 目的
构造一个规模较小、跨数据类型可关联的微服务故障场景，验证数据接入、异常检测、异常关联和智能诊断的工程链路。本场景是确定性测试夹具，不是生产故障复现或算法效果基准。

## 系统实体
| 实体 ID | 类型 | 职责 |
|---|---|---|
| `api-gateway` | SERVICE | 接收外部请求并转发订单请求 |
| `order-service` | SERVICE | 协调订单流程，调用支付和库存服务 |
| `payment-service` | SERVICE | 处理支付请求并访问支付数据库 |
| `inventory-service` | SERVICE | 处理库存查询与预留 |
| `payment-db` | DATABASE | 保存支付业务数据 |

主要关系：`api-gateway` CALLS `order-service`；`order-service` CALLS `payment-service` 和 `inventory-service`；`payment-service` USES_DATABASE `payment-db`。

## 故障时间线
- 10:00—10:04 UTC：正常运行。
- 10:05 UTC：注入故障，`payment-db` 连接池使用率和连接等待时间明显升高。
- 10:06—10:11 UTC：支付服务出现连接等待和请求延迟；订单服务等待支付结果；API Gateway 出现部分请求超时。
- `inventory-service` 在该场景中保持正常。
- 10:12 UTC：开始恢复。
- 10:14 UTC：观察窗口结束，系统恢复至接近正常水平。

故障类型：`database_connection_pool_exhaustion`。

## 数据关联约定
- 所有数据使用 UTC 时间。
- `service_id` / `entity_id` 用于关联服务或数据库实体。
- `instance_id` 用于关联实例级观测数据。
- Trace 使用 `trace_id`、`span_id`、`parent_span_id` 表达调用链。
- Logs 可通过 `trace_id` 与 Trace 关联。
- Metrics 通过实体 ID 与服务清单、拓扑节点关联。
- Events 记录故障注入、告警和恢复等事件。

## 真值边界
根因实体为 `payment-db`；受影响实体为 `payment-service`、`order-service`、`api-gateway`；未受影响实体为 `inventory-service`。真值保存在 `expected/`，只用于测试断言和离线评价，不得进入模型输入、RAG 知识库或诊断 Agent 可访问目录。

## 限制
本场景只能验证工程链路和受控条件下的分析逻辑，不得据此声称模型具备真实生产环境中的准确率、泛化能力或根因定位能力。
