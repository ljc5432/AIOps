"""统一 UTC 时间工具，见 0.3 §3。"""
from datetime import datetime, timezone


def utcnow() -> datetime:
    """返回带时区的当前 UTC 时间。"""
    return datetime.now(timezone.utc)


def to_rfc3339(dt: datetime) -> str:
    """格式化为带尾 Z 的 RFC3339 字符串。"""
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
