"""统一时间解析：自动识别 ISO8601 与 Unix epoch（秒/毫秒/微秒），统一返回 UTC datetime。"""
from datetime import datetime, timezone


def _from_epoch(number: float) -> datetime:
    # <= 1e12 秒；<= 1e15 毫秒；否则微秒
    if number > 1e15:
        number = number / 1e6
    elif number > 1e12:
        number = number / 1e3
    return datetime.fromtimestamp(number, tz=timezone.utc)


def parse_ts(value) -> datetime:
    """解析时间戳为带 UTC tzinfo 的 datetime；失败抛 ValueError。"""
    if value is None:
        raise ValueError("timestamp is None")

    # 数值类型：Unix epoch
    if isinstance(value, bool):
        raise ValueError(f"invalid timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))

    if isinstance(value, str):
        s = value.strip()
        if not s:
            raise ValueError("empty timestamp")
        # 数字字符串 → Unix epoch
        try:
            return _from_epoch(float(s))
        except (ValueError, OSError, OverflowError):
            pass
        # ISO8601：处理尾部 Z
        iso = s.replace("Z", "+00:00") if s.endswith("Z") else s
        try:
            dt = datetime.fromisoformat(iso)
        except ValueError:
            raise ValueError(f"unparseable timestamp: {value!r}")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    # datetime 对象
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    raise ValueError(f"unsupported timestamp type: {type(value).__name__}")
