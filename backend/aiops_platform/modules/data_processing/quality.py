"""数据质量检查：必需字段、时间戳、重复记录。纯函数，不写库。

处置策略（只要求识别并报告问题码，不强制具体阻断 vs 隔离策略）：
- 缺失必需实体字段 → IMPORT_BLOCKED_OR_NEEDS_MAPPING，整批阻断（不导入）。
- 非法时间戳 → INVALID_RECORD_DETECTED，隔离坏行，其余导入（PARTIAL）。
- 重复记录 → DUPLICATE_RECORD_DETECTED，去重保留首条，报告 duplicate_count。
"""
import hashlib
import json

from .time_parser import parse_ts

# 必需字段：实体标识（任一存在即认为可关联实体）
ENTITY_KEYS = ("entity_id",)


def _hash_record(record: dict) -> str:
    payload = json.dumps(record, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_quality_checks(records: list[dict], *, seen: set[str] | None = None, row_offset: int = 0) -> dict:
    """对已映射的规范记录（含 event_time_raw）做质量检查。

    返回：{valid_records, issues, disposition, summary}
      disposition ∈ {"OK", "PARTIAL", "BLOCKED"}
    """
    issues: list[dict] = []
    summary = {
        "total": len(records),
        "valid": 0,
        "invalid_timestamps": 0,
        "duplicates_removed": 0,
        "blocked": False,
    }

    # 1. 必需字段：实体标识是否整列缺失
    has_entity = any(
        str(r.get("entity_id", "")).strip() != "" for r in records
    )
    if not has_entity:
        issues.append({
            "issue_code": "IMPORT_BLOCKED_OR_NEEDS_MAPPING",
            "severity": "ERROR",
            "row_number": None,
            "message": "未找到实体标识字段（entity_id/service_id/service 等），无法关联实体",
            "details": {"missing_keys": list(ENTITY_KEYS)},
        })
        summary["blocked"] = True
        return {
            "valid_records": [],
            "issues": issues,
            "disposition": "BLOCKED",
            "summary": summary,
        }

    # 2. 时间戳检查（1-indexed 行号）
    timed_records: list[tuple[int, dict]] = []
    for idx, record in enumerate(records, start=1 + row_offset):
        raw = record.get("event_time_raw")
        try:
            parsed = parse_ts(raw)
        except ValueError:
            issues.append({
                "issue_code": "INVALID_RECORD_DETECTED",
                "severity": "ERROR",
                "row_number": idx,
                "message": f"无法解析时间戳: {raw!r}",
                "details": {"raw_value": raw},
            })
            summary["invalid_timestamps"] += 1
            continue
        enriched = dict(record)
        enriched["event_time"] = parsed
        timed_records.append((idx, enriched))

    # 3. 重复检查（基于完整内容 hash）
    seen = seen if seen is not None else set()
    valid_records: list[dict] = []
    for idx, record in timed_records:
        digest = _hash_record(record)
        if digest in seen:
            summary["duplicates_removed"] += 1
            continue
        seen.add(digest)
        valid_records.append(record)

    if summary["duplicates_removed"] > 0:
        issues.append({
            "issue_code": "DUPLICATE_RECORD_DETECTED",
            "severity": "WARNING",
            "row_number": None,
            "message": f"检测到 {summary['duplicates_removed']} 条重复记录，已去重",
            "details": {"duplicate_count": summary["duplicates_removed"]},
        })

    summary["valid"] = len(valid_records)

    if summary["invalid_timestamps"] > 0 or summary["duplicates_removed"] > 0:
        disposition = "PARTIAL" if valid_records else "BLOCKED"
    else:
        disposition = "OK"

    return {
        "valid_records": valid_records,
        "issues": issues,
        "disposition": disposition,
        "summary": summary,
    }
