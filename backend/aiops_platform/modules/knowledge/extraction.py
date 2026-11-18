"""文档文本提取：首期支持 .md / .txt 纯文本读取 + 归一化。"""
from pathlib import Path

_SUPPORTED = {".md", ".markdown", ".txt"}


def read_text_file(path: str | Path) -> str:
    """读取受支持类型的知识文档为纯文本。类型不受支持抛 ValueError。"""
    p = Path(path)
    if p.suffix.lower() not in _SUPPORTED:
        raise ValueError(f"unsupported knowledge doc type: {p.suffix} (allowed: {sorted(_SUPPORTED)})")
    return p.read_text(encoding="utf-8")


def normalize_text(content: str | None) -> str:
    """归一化：去 BOM、统一换行为 \\n、压缩首尾空白。"""
    if not content:
        return ""
    return content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
