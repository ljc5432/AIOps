"""统一 ID 生成：{prefix}_{uuid}，见 0.3 §2。"""
import uuid
import secrets
import time


def new_id(prefix: str) -> str:
    """生成带业务前缀的稳定字符串 ID。"""
    return f"{prefix}_{uuid.uuid4().hex}"


def new_time_ordered_id(prefix: str) -> str:
    """Append-local key for large result tables; time is not a business ordering guarantee.

    Milliseconds occupy 12 hex digits, followed by 80 random bits. Concurrent writers
    need no shared counter and retain the same key length as the existing UUID keys.
    """
    return f"{prefix}_{time.time_ns() // 1_000_000:012x}{secrets.token_hex(10)}"
