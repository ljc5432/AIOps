"""字段别名映射：把各异构来源字段映射到 Part-0.3 规范字段。

来源差异（合成长表 / 上传别名 / RCAEval 宽表与 camelCase）收敛于此；
未识别字段归入 attributes，不丢弃。
"""

# 任意外部字段 → 规范字段（含别名链：time→timestamp→event_time 等直接映射到最终目标）
FIELD_MAP: dict[str, str] = {
    # 时间
    "time": "event_time_raw",
    "timestamp": "event_time_raw",
    "startTimeMillis": "start_time_ms",
    "startTime": "start_time_micros",
    "endTime": "end_time_raw",
    # 实体
    "entity_id": "entity_id",
    "service_id": "entity_id",
    "service": "entity_id",
    "serviceName": "entity_id",
    "container_name": "entity_id",
    "host": "host_id",
    "host_id": "host_id",
    "instance_id": "instance_id",
    "entity_type": "entity_type",
    # 指标
    "metric": "metric_name",
    "metric_name": "metric_name",
    "value": "metric_value",
    "metric_value": "metric_value",
    "unit": "metric_unit",
    "metric_unit": "metric_unit",
    "metric_type": "metric_type",
    # 日志
    "level": "severity_text",
    "severity": "severity_text",
    "severity_text": "severity_text",
    "message": "body",
    "body": "body",
    "event_code": "event_code",
    # 链路
    "trace_id": "trace_id",
    "traceID": "trace_id",
    "span_id": "span_id",
    "spanID": "span_id",
    "parent_span_id": "parent_span_id",
    "parentSpanID": "parent_span_id",
    "operation": "operation_name",
    "operationName": "operation_name",
    "methodName": "method_name",
    "span_kind": "span_kind",
    "start_time": "start_time_raw",
    "end_time": "end_time_raw",
    "startTimeMillis": "start_time_ms",
    "startTime": "start_time_micros",
    "duration": "duration_ms",
    "duration_ms": "duration_ms",
    "status": "status",
    "statusCode": "status_code",
    "error_message": "error_message",
    # 事件
    "event_id": "event_id",
    "event_type": "event_type",
    "severity": "severity",
    "description": "description",
    "scenario_id": "scenario_id",
    "source_id": "source_id",
}

# 直接归入 attributes 的已知非核心字段（保留原始信息用于追溯）
_EXTRA_KEEP = {
    "event_code", "scenario_id", "method_name", "span_kind", "status_code",
    "start_time_micros", "end_time_raw", "host",
}


def map_fields(record: dict) -> tuple[dict, dict]:
    """返回 (canonical_fields, attributes)。未映射字段放入 attributes。"""
    canonical: dict = {}
    attributes: dict = {}
    for key, value in record.items():
        target = FIELD_MAP.get(key)
        if target is not None:
            # event_time_raw / start_time_ms 等是规范层中间字段，也放 canonical
            canonical[target] = value
        else:
            attributes[key] = value
    return canonical, attributes
