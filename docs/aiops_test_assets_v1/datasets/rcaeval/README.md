# RCAEval RE2 子集（真实标注数据）

来源：[phamquiluan/RCAEval](https://huggingface.co/datasets/phamquiluan/RCAEval)（MIT License，arXiv:2412.17015）。
上游共 735 个故障 case；本目录仅取 **RE2** 三个系统各 1 个 case，用于平台的多场景接入与根因评价演示。

| 目录 | 数据集 | 系统 | 根因服务 | 故障 | 注入时间（UTC） |
| --- | --- | --- | --- | --- | --- |
| `re2ob_checkoutservice_cpu_1` | RE2-OB | Online Boutique | checkoutservice | CPU stress | 2024-01-15 21:36:06 |
| `re2ss_payment_loss_1` | RE2-SS | Sock Shop | payment | 网络丢包 | 2024-01-18 21:02:34 |
| `re2tt_ts-travel-service_cpu_1` | RE2-TT | Train Ticket | ts-travel-service | CPU stress | 2024-02-20 18:17:36 |

每个 case 保留：`metrics.parquet`、`logs.parquet`、`inject_time.txt`、`case_meta.json`；若有 traces，另附派生的 `topology.json`。

## 与上游原始文件的差异

为控制演示环境的数据量，做了等间隔压缩（原始 case 为 1s 采样、十几万条日志、数十万 span）：

- `metrics`：按 5s 间隔抽取，每个 case 289 个时间点（原始 1441 个）。
- `logs`：错误关键字（error/exception/fail/timeout/…）优先，其余按时间均匀补齐，每个 case ≤ 5000 条。
- `traces`：未纳入库内（单 case 40–100 万 span，超出演示需求；上游文件仍可按需下载）。
- `topology.json`：仅对上游有 traces 的 case 生成（RE2-OB / RE2-TT），由 span 的 parent→child 跨服务调用
  计数聚合为 `CALLS` 边（出现次数 ≥10），节点为 trace 中的服务名（`frontendservice` 归一为 `frontend`）；
  RE2-SS 上游无 traces，故无拓扑。
- 其余字段、服务名、指标名、单位与上游一致，未做值修改。

## 导入方式

- 平台 API：`POST /api/datasets`，`preset_scenario="rcaeval"`，`case_dir` 指向本目录下某个 case，
  `case_meta` 至少包含 `root_cause_service` / `fault` / `inject_time`。
- 容器内路径：`/docs/aiops_test_assets_v1/datasets/rcaeval/<case>`。
- 真值语义：`inject_time` 为故障注入起点，`root_cause_service` 为注入目标服务；检测/根因评价应使用该时间点
  至 case 结束的窗口，而非全窗口。
