"""文本切分：Markdown 标题感知聚合 + 字符重叠兜底，每片保留 doc_id/chunk_index/source。

普通文本走 RecursiveCharacterTextSplitter；含 ATX 标题（# / ## ...）的 Markdown 先按标题
切成小节，再把相邻小节贪心打包到 chunk_size，并给每片加上「标题路径」前缀。
这样片段自带章节语义（如「手册 > 典型现象」），不会出现只有半句话、脱离标题的孤儿片段。
"""
import re

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .types import TextChunk

# 中文友好的分隔符优先级：段落 → 行 → 中英文句末标点 → 空格 → 字符
_DEFAULT_SEPARATORS = ["\n\n", "\n", "。", "！", "？", ".", "!", "?", " ", ""]
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _check_params(chunk_size: int, chunk_overlap: int) -> None:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be in [0, chunk_size)")


def chunk_text(text: str, chunk_size: int = 512, chunk_overlap: int = 64) -> list[str]:
    """按字符数切分文本；空文本返回空列表。参数非法抛 ValueError。"""
    if not text:
        return []
    _check_params(chunk_size, chunk_overlap)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=_DEFAULT_SEPARATORS,
    )
    return splitter.split_text(text)


def has_markdown_headings(text: str) -> bool:
    """判断文本是否包含 ATX 标题（用于自动选择切分策略）。"""
    return any(_HEADING_RE.match(line) for line in text.splitlines())


def _markdown_sections(text: str) -> list[tuple[str, str]]:
    """按标题把 Markdown 切成 (标题路径, 正文) 小节；正文不含标题行本身。"""
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append((" > ".join(title for _, title in stack), body))
        buf.clear()

    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:  # 同级或更浅的标题出栈
                stack.pop()
            stack.append((level, m.group(2)))
        else:
            buf.append(line)
    flush()
    return sections


def _markdown_chunk_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """每个标题小节独立成块（带标题路径前缀）；单节超长时退回字符切分。

    不跨小节合并：小节是天然语义边界，独立成块能提高检索精度；
    前缀补回上下文，避免短片段丢失所属章节。
    """
    chunks: list[str] = []
    for path, body in _markdown_sections(text):
        block = f"【{path}】\n{body}" if path else body
        if len(block) > chunk_size:
            chunks.extend(chunk_text(block, chunk_size=chunk_size, chunk_overlap=chunk_overlap))
        else:
            chunks.append(block)
    return chunks


def build_chunks(
    doc_id: str,
    text: str,
    source: str | None = None,
    chunk_size: int = 512,
    chunk_overlap: int = 64,
    markdown: bool | None = None,
) -> list[TextChunk]:
    """切分文本并为每片附加 doc_id 与连续 chunk_index（来源可追溯）。

    markdown=None 时自动识别：含标题按小节聚合，否则按字符切分。
    """
    if not text:
        return []
    _check_params(chunk_size, chunk_overlap)
    use_markdown = has_markdown_headings(text) if markdown is None else markdown
    pieces = (
        _markdown_chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        if use_markdown
        else chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    )
    return [TextChunk(doc_id=doc_id, chunk_index=i, text=p, source=source) for i, p in enumerate(pieces)]
