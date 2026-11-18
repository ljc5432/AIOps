"""文本切分：基于 langchain RecursiveCharacterTextSplitter，每片保留 doc_id/chunk_index/source。"""
from langchain_text_splitters import RecursiveCharacterTextSplitter

from .types import TextChunk

# 中文友好的分隔符优先级：段落 → 行 → 中英文句末标点 → 空格 → 字符
_DEFAULT_SEPARATORS = ["\n\n", "\n", "。", "！", "？", ".", "!", "?", " ", ""]


def chunk_text(text: str, chunk_size: int = 512, chunk_overlap: int = 64) -> list[str]:
    """按字符数切分文本；空文本返回空列表。参数非法抛 ValueError。"""
    if not text:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be in [0, chunk_size)")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=_DEFAULT_SEPARATORS,
    )
    return splitter.split_text(text)


def build_chunks(
    doc_id: str,
    text: str,
    source: str | None = None,
    chunk_size: int = 512,
    chunk_overlap: int = 64,
) -> list[TextChunk]:
    """切分文本并为每片附加 doc_id 与连续 chunk_index（来源可追溯）。"""
    pieces = chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return [TextChunk(doc_id=doc_id, chunk_index=i, text=p, source=source) for i, p in enumerate(pieces)]
