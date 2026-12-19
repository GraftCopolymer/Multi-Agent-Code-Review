"""Markdown 标题结构化切分：标题路径、超长细分与滑窗兜底全覆盖。"""

from code_review.knowledge.documents import (
    MarkdownConverter,
    chunk_markdown,
    convert_to_markdown,
)


def test_top_level_sections_get_heading_paths() -> None:
    text = "# 编码规范\n正文一\n\n## 输入校验\n正文二\n\n## 输出\n正文三\n"

    chunks = chunk_markdown(text)

    assert [chunk.heading_path for chunk in chunks] == [
        "编码规范",
        "编码规范 > 输入校验",
        "编码规范 > 输出",
    ]
    assert "正文二" in chunks[1].text


def test_chunk_text_carries_heading_prefix_line() -> None:
    chunks = chunk_markdown("# 规范\n内容\n")

    assert chunks[0].text.startswith("[编码规范"[:0] + "[规范]\n")
    assert "内容" in chunks[0].text


def test_nested_headings_stack_path() -> None:
    text = "# A\n## B\n### C\n深层正文\n"

    chunks = chunk_markdown(text)

    assert len(chunks) == 1
    assert chunks[0].heading_path == "A > B > C"
    assert "深层正文" in chunks[0].text


def test_heading_exits_nested_level() -> None:
    text = "# A\n## B\nB 正文\n# 顶层\n顶层正文\n"

    chunks = chunk_markdown(text)

    assert [chunk.heading_path for chunk in chunks] == ["A > B", "顶层"]


def test_long_section_splits_by_paragraph_within_target() -> None:
    paragraph = "这是足够长的一段落文字，用来撑起体积。" * 10  # ~220 字符
    text = "# 规范\n\n" + "\n\n".join(paragraph for _ in range(6)) + "\n"

    chunks = chunk_markdown(text, target_chars=400)

    assert len(chunks) >= 3
    assert all(len(chunk.text) <= 460 for chunk in chunks), "段落聚合不得超过目标块长"
    assert all(chunk.heading_path == "规范" for chunk in chunks)
    joined = "".join(chunk.text for chunk in chunks)
    assert paragraph in joined


def test_single_paragraph_over_target_uses_sliding_window() -> None:
    text = "# 规范\n" + "很" * 2500 + "\n"

    chunks = chunk_markdown(text, target_chars=800, overlap_chars=100)

    assert len(chunks) >= 3
    assert all(len(chunk.text) <= 820 for chunk in chunks)
    # 滑窗有重叠：前一块正文的尾部 overlap 字符与下一块正文开头一致
    body0 = chunks[0].text.split("\n", 1)[1]
    body1 = chunks[1].text.split("\n", 1)[1]
    assert body0[-100:] == body1[:100]


def test_empty_and_whitespace_sections_are_dropped() -> None:
    text = "# 规范\n\n\n## 空节\n   \n\n## 有内容\n实际内容\n"

    chunks = chunk_markdown(text)

    assert [chunk.heading_path for chunk in chunks] == ["规范 > 有内容"]


def test_text_before_first_heading_is_a_section() -> None:
    text = "前言说明\n# 规范\n正文\n"

    chunks = chunk_markdown(text)

    assert [chunk.heading_path for chunk in chunks] == ["", "规范"]
    assert "前言说明" in chunks[0].text


def test_markdown_converter_passes_through() -> None:
    converted = convert_to_markdown("rules.md", "# 规范\n内容".encode())

    assert converted == "# 规范\n内容"
    assert isinstance(MarkdownConverter(), MarkdownConverter)
