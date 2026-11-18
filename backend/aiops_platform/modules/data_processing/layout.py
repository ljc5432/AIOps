"""metrics 布局识别：宽表（time + <service>_<metric> 列）→ 长记录熔化。

长表（含 entity_id/metric_name/metric_value 等）不处理，直接交给 map_fields。
来源差异收敛于此，上层无需感知宽/长。
"""

# 长表特征列：出现任一列即判定为长表
_LONG_MARKERS = {"entity_id", "service_id", "service", "metric_name", "metric", "metric_value", "value"}


def _columns(records: list[dict]) -> list[str]:
    if not records:
        return []
    return list(records[0].keys())


def is_wide_metrics(records: list[dict]) -> bool:
    cols = _columns(records)
    if not cols or "time" not in cols:
        return False
    if any(c in _LONG_MARKERS for c in cols):
        return False
    # 其余列需存在带 "_" 的 <service>_<metric> 列
    metric_cols = [c for c in cols if c != "time"]
    return len(metric_cols) > 0 and any("_" in c for c in metric_cols)


def melt_wide_metrics(records: list[dict]) -> list[dict]:
    """宽表 → 长记录：每条输出 {time, entity_id, metric_name, metric_value}。

    按最后一个 "_" 拆分 service 与 metric，避免 frontend-external_workload 被误拆。
    """
    out: list[dict] = []
    for row in records:
        t = row.get("time")
        for col, val in row.items():
            if col == "time":
                continue
            if "_" not in col:
                continue
            service, _, metric = col.rpartition("_")
            if not service or not metric:
                continue
            out.append({
                "event_time_raw": t,
                "entity_id": service,
                "metric_name": metric,
                "metric_value": val,
            })
    return out
