"""统一 ID 生成：{prefix}_{uuid}，见 0.3 §2。"""
import uuid


def new_id(prefix: str) -> str:
    """生成带业务前缀的稳定字符串 ID。"""
    return f"{prefix}_{uuid.uuid4().hex}"
