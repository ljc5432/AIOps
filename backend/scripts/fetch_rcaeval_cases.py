"""拉取 / 压缩 RCAEval RE2 case，用于构建 held-out 根因评测集。

上游数据量大（单 case 原始 1441 个 1s 采样点、十几万条日志、traces 可达 10MB+），
这里按演示资产口径压缩：metrics 每 5 个点取 1（5s），logs 错误关键字优先 + 均匀补齐。

两种用法（容器内无外网，故拆成两步）：
1) 宿主机下载原始文件到 --raw-dir（curl -L 跟随 hf-mirror 的 308 重定向）
2) 容器内执行本脚本压缩并生成 case_meta.json：

    python scripts/fetch_rcaeval_cases.py \
        --raw-root /tmp/rcaeval_raw --out-root /tmp/rcaeval_ready \
        --cases re2ob_productcatalogservice_mem_1 re2ss_orders_delay_1

拓扑不在此脚本内：OB / TT 的拓扑是系统级静态结构，复用同系统已有 topology.json。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

SYSTEMS = {
    "re2ob": ("RE2-OB", "Online Boutique"),
    "re2ss": ("RE2-SS", "Sock Shop"),
    "re2tt": ("RE2-TT", "Train Ticket"),
}
FAULTS = {
    "cpu": "CPU stress",
    "delay": "Network delay",
    "disk": "Disk stress",
    "loss": "Network loss",
    "mem": "Memory stress",
    "socket": "Socket stress",
}
CASE_RE = re.compile(r"^(re2ob|re2ss|re2tt)_(.+)_(cpu|delay|disk|loss|mem|socket)_(\d+)$")
ERROR_WORDS = ("error", "exception", "fail", "timeout", "refused", "panic", "fatal", "unavailable")
METRIC_STRIDE = 5
LOG_LIMIT = 5000


def parse_case(case: str) -> dict:
    m = CASE_RE.match(case)
    if not m:
        raise ValueError(f"无法解析 case 名: {case}")
    dataset, service, fault, index = m.groups()
    system_code, system_name = SYSTEMS[dataset]
    return {
        "case": case,
        "dataset": system_code,
        "system_name": system_name,
        "root_cause_service": service,
        "fault": fault,
        "fault_description": FAULTS[fault],
        "fault_index": int(index),
    }


def compress_metrics(src: Path, dst: Path) -> int:
    table = pq.read_table(src)
    if "time" in table.column_names:
        table = table.sort_by("time")
    kept = table.to_pylist()[::METRIC_STRIDE]
    pq.write_table(pa.Table.from_pylist(kept, schema=table.schema), dst)
    return len(kept)


def compress_logs(src: Path, dst: Path) -> int:
    table = pq.read_table(src)
    rows = table.to_pylist()
    if not rows:
        pq.write_table(pa.Table.from_pylist([], schema=table.schema), dst)
        return 0

    is_error = [
        any(w in str(r.get("message", "")).lower() for w in ERROR_WORDS) for r in rows
    ]
    error_idx = [i for i, flag in enumerate(is_error) if flag]
    other_idx = [i for i, flag in enumerate(is_error) if not flag]

    if len(error_idx) >= LOG_LIMIT:
        picked = error_idx[:LOG_LIMIT]
    else:
        # 其余按均匀步长补齐，尽量保留时间分布
        need = LOG_LIMIT - len(error_idx)
        step = max(1, len(other_idx) // max(1, need))
        picked = error_idx + other_idx[::step][:need]

    keep = [rows[i] for i in sorted(picked)]
    pq.write_table(pa.Table.from_pylist(keep, schema=table.schema), dst)
    return len(keep)


def build_case(raw_dir: Path, out_dir: Path, topology: Path | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    meta = parse_case(out_dir.name)
    metrics_src = raw_dir / "metrics.parquet"
    logs_src = raw_dir / "logs.parquet"
    if not metrics_src.exists() or not logs_src.exists():
        raise FileNotFoundError(f"{raw_dir} 缺少 metrics.parquet / logs.parquet")

    metric_rows = compress_metrics(metrics_src, out_dir / "metrics.parquet")
    log_rows = compress_logs(logs_src, out_dir / "logs.parquet")

    inject_src = raw_dir / "inject_time.txt"
    inject_time = int(inject_src.read_text(encoding="utf-8").strip())
    (out_dir / "inject_time.txt").write_text(str(inject_time), encoding="utf-8")

    if topology and topology.exists():
        shutil.copy2(topology, out_dir / "topology.json")

    meta.update(
        {
            "inject_time": inject_time,
            "source": "RCAEval (https://huggingface.co/datasets/phamquiluan/RCAEval)",
            "trace_included": False,
            "metrics_resolution_s": 5,
            "metrics_points": metric_rows,
            "logs_retained": log_rows,
            "holdout": True,
            "note": "held-out：未参与 ranker 权重调参，仅用于最终复测",
        }
    )
    (out_dir / "case_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return meta


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-root", required=True, help="已下载原始文件的目录（每 case 一个子目录）")
    parser.add_argument("--out-root", required=True, help="压缩后输出根目录")
    parser.add_argument("--cases", nargs="+", required=True)
    parser.add_argument("--topology-from", help="复用拓扑的系统目录（如现有 re2ob_* case 目录）")
    args = parser.parse_args()

    raw_root, out_root = Path(args.raw_root), Path(args.out_root)
    for case in args.cases:
        topology = Path(args.topology_from) / "topology.json" if args.topology_from else None
        meta = build_case(raw_root / case, out_root / case, topology)
        print(
            f"[ok] {case}: {meta['dataset']}/{meta['root_cause_service']}/{meta['fault']} "
            f"metrics={meta['metrics_points']} logs={meta['logs_retained']} inject={meta['inject_time']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
