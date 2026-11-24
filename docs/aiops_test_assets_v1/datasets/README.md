# 数据目录说明

- `core_scenario/`：SC-001 核心业务输入数据。
- `rcaeval/`：RCAEval RE2 真实标注子集（Online Boutique / Sock Shop / Train Ticket 各 1 case），采样说明见其 README。
- `upload_formats/`：用于验证文件格式解析和字段映射；CSV、JSON、JSONL、Parquet 样例表达相同逻辑记录。
- `quality_cases/`：针对性数据质量异常样例。

上传样例是最小化导入夹具，不等同于完整核心场景数据。Parquet 样例应与其他格式样例具有相同逻辑记录。
