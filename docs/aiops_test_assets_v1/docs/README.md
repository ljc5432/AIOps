# AIOps Test Assets V1

本目录是一套用于 AIOps 智能故障诊断平台开发阶段的合成测试资产，用于验证数据导入、字段映射、标准化、实体关联、按需图构建、异常检测接口、根因候选分析、RAG 检索和 LangGraph 工具调用链路。

## 重要边界
- 全部数据为人工构造的合成数据，不代表真实生产系统，不能用于宣称模型真实场景检测效果。
- `expected/` 中的真值只供测试断言和离线评价使用，禁止作为普通业务输入、模型特征或诊断 Agent 可访问的数据。
- `datasets/core_scenario/` 是核心业务输入；`upload_formats/` 和 `quality_cases/` 是导入测试输入。
- `knowledge_base/` 是 RAG 输入；`expected/rag_expected_results.csv` 是独立检索预期。
- 时间统一使用 UTC，格式为 ISO 8601，并以 Z 结尾。
- 本包字段是测试夹具字段，不自动取代 Part 0.3 正式 Schema。GLM 应按 Part 0.3 建立映射，不得静默另造生产 Schema。

## 核心场景
`SC-001`：电商微服务系统中的支付数据库连接池耗尽。
- 观察窗口：2026-01-15 10:00 至 10:14 UTC。
- 故障开始：10:05 UTC；恢复开始：10:12 UTC。
- 根因实体：`payment-db`。
- 受影响实体：`payment-service`、`order-service`、`api-gateway`。
- 未受影响实体：`inventory-service`。

## 目录
- `docs/`：场景说明、测试计划和字段映射模板。
- `datasets/core_scenario/`：Metrics、Logs、Traces、Topology、Events 和服务清单。
- `datasets/upload_formats/`：CSV、JSON、JSONL、Parquet 样例及字段别名样例。
- `datasets/quality_cases/`：缺失字段、非法时间戳和重复记录样例。
- `knowledge_base/`：模拟运维知识文档及检索问题。
- `expected/`：检测真值、根因真值、质量预期和 RAG 检索预期。

## 使用方式
Stage 1 使用核心数据、上传格式和质量样例；Stage 2 使用标准化数据并由测试代码单独读取检测真值；Stage 3 使用拓扑和事件并对照根因真值；Stage 4 导入知识文档并测试检索来源；Stage 5 使用 SC-001 完成一次代表性端到端演示。

`expected/` 不得暴露给被测模型或诊断 Agent。测试真值不得被修改来让实现通过。
