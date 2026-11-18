# Parquet 样例生成说明

当前资产生成运行环境没有安装 `pyarrow` 或 `fastparquet`，因此本次没有伪造 `.parquet` 文件（将 CSV 改名为 `.parquet` 会产生无效测试数据）。

在开发环境安装 `pyarrow` 后，运行：

```bash
pip install pyarrow
python generate_parquet_sample.py
```

脚本会基于同目录 `upload_sample.csv` 生成真正的 `upload_sample.parquet`。在该文件生成前，CSV、JSON、JSONL 样例可用于先行完成其他导入开发；Parquet 验收应待真实文件生成后执行。
