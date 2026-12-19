"""规范文档解析与切块：向量化只接收 Markdown，docx/pdf 转换器为占位。"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_DEFAULT_TARGET = 800
_DEFAULT_OVERLAP = 100


class UnsupportedDocumentError(Exception):
    def __init__(self) -> None:
        super().__init__("不支持的文件")


class DocumentConverter(Protocol):
    def to_markdown(self, filename: str, payload: bytes) -> str: ...


class MarkdownConverter:
    def to_markdown(self, filename: str, payload: bytes) -> str:
        return payload.decode("utf-8", errors="replace")


class DocxToMarkdownConverter:
    def to_markdown(self, filename: str, payload: bytes) -> str:
        raise NotImplementedError("docx 转 Markdown 尚未实现")


class PdfToMarkdownConverter:
    def to_markdown(self, filename: str, payload: bytes) -> str:
        raise NotImplementedError("pdf 转 Markdown 尚未实现")


_CONVERTERS: dict[str, DocumentConverter] = {
    ".md": MarkdownConverter(),
    ".markdown": MarkdownConverter(),
    ".txt": MarkdownConverter(),
    ".docx": DocxToMarkdownConverter(),
    ".pdf": PdfToMarkdownConverter(),
}


def convert_to_markdown(filename: str, payload: bytes) -> str:
    converter = _CONVERTERS.get(Path(filename).suffix.lower())
    if converter is None:
        raise UnsupportedDocumentError()
    return converter.to_markdown(filename, payload)


@dataclass(frozen=True)
class MarkdownChunk:
    """一个规范块：标题路径与正文（text 已带标题路径前缀行）。"""

    heading_path: str
    text: str


def _heading_path(stack: list[tuple[int, str]]) -> str:
    return " > ".join(title for _, title in stack)


def _split_long_text(text: str, target: int, overlap: int) -> list[str]:
    if len(text) <= target:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + target, len(text))
        if end < len(text):
            newline = text.rfind("\n", start + target // 2, end)
            if newline > start:
                end = newline + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [chunk for chunk in chunks if chunk]


def _split_section(body: str, heading: str, target: int, overlap: int) -> list[MarkdownChunk]:
    prefix = f"[{heading}]\n" if heading else ""
    chunks: list[MarkdownChunk] = []

    def emit(buffer: str) -> None:
        text = f"{prefix}{buffer}".strip()
        if text:
            chunks.append(MarkdownChunk(heading_path=heading, text=text))

    if len(body) <= target:
        emit(body)
        return chunks

    buffer = ""
    for paragraph in (p for p in body.split("\n\n") if p.strip()):
        if len(paragraph) > target:
            if buffer:
                emit(buffer)
                buffer = ""
            for part in _split_long_text(paragraph, target, overlap):
                emit(part)
            continue
        if buffer and len(buffer) + len(paragraph) + 2 > target:
            emit(buffer)
            buffer = ""
        buffer = f"{buffer}\n\n{paragraph}".strip() if buffer else paragraph
    if buffer:
        emit(buffer)
    return chunks


def chunk_markdown(
    text: str, *, target_chars: int = _DEFAULT_TARGET, overlap_chars: int = _DEFAULT_OVERLAP
) -> list[MarkdownChunk]:
    """按 Markdown 标题结构化切分：块携带标题路径，超长按段落细分、滑窗兜底。"""
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    current_lines: list[str] = []

    def flush() -> None:
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((_heading_path(stack), body))
        current_lines.clear()

    for line in text.splitlines():
        match = _HEADING.match(line)
        if match is None:
            current_lines.append(line)
            continue
        flush()
        level = len(match.group(1))
        title = match.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
    flush()

    chunks: list[MarkdownChunk] = []
    for heading, body in sections:
        chunks.extend(_split_section(body, heading, target_chars, overlap_chars))
    return chunks
