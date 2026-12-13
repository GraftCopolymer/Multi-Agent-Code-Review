from code_review.ingestion.diff import LineAnchor
from code_review.parsing.context import SourceFile, SourceSnapshot, build_context


def _alpha_module() -> tuple[str, int]:
    lines = [
        "import os",
        "",
        "",
        "def alpha(value):",
        "    total = value * 2",
        "    return total",
        "",
        "",
        "def beta(items):",
        "    for item in items:",
        "        if item is None:",
        "            raise ValueError('none')",
        "    return len(items)",
    ]
    return "\n".join(lines) + "\n", 5


def test_changed_line_includes_enclosing_function() -> None:
    content, changed = _alpha_module()
    snapshot = SourceSnapshot(
        source="github_pr",
        version="head456",
        raw_input="diff content here",
        anchors=(LineAnchor(path="src/calc.py", side="new", line=changed),),
        source_files=(SourceFile(path="src/calc.py", content=content),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=120)

    assert context.raw_input == "diff content here"
    assert context.anchors == snapshot.anchors
    assert context.file_blocks == ()
    assert len(context.related_blocks) == 1
    block = context.related_blocks[0]
    assert block.path == "src/calc.py"
    assert block.origin == "tree_sitter"
    assert block.start_line == 4
    assert block.end_line == 6
    assert block.content.startswith("def alpha(value):")
    assert "total = value * 2" in block.content


def test_unsupported_language_keeps_original_input() -> None:
    snapshot = SourceSnapshot(
        source="upload",
        version="upload-1",
        raw_input="DATASET v1\nsome opaque content\n",
        anchors=(LineAnchor(path="data/metrics.xyz", side="new", line=1),),
        source_files=(SourceFile(path="data/metrics.xyz", content="opaque content\n" * 2),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=10_000)

    assert context.raw_input == snapshot.raw_input
    assert context.anchors == snapshot.anchors
    assert context.related_blocks == ()
    assert [block.path for block in context.file_blocks] == ["data/metrics.xyz"]


def test_disabling_tree_sitter_only_removes_enriched_context() -> None:
    lines = [f"PAD_{i:02d} = {i}" for i in range(1, 16)]
    lines += ["", "", "def target(value):", "    return value + 1"]
    content = "\n".join(lines) + "\n"
    target_line = lines.index("def target(value):") + 2
    snapshot = SourceSnapshot(
        source="github_pr",
        version="head456",
        raw_input="diff",
        anchors=(LineAnchor(path="src/big.py", side="new", line=target_line),),
        source_files=(SourceFile(path="src/big.py", content=content),),
    )

    enriched = build_context(snapshot, use_tree_sitter=True, max_context_bytes=150)
    plain = build_context(snapshot, use_tree_sitter=False, max_context_bytes=150)

    assert plain.raw_input == enriched.raw_input == snapshot.raw_input
    assert plain.anchors == enriched.anchors == snapshot.anchors
    assert plain.file_blocks == ()
    assert plain.related_blocks == ()
    assert enriched.file_blocks == ()
    assert len(enriched.related_blocks) == 1
    assert enriched.related_blocks[0].start_line == lines.index("def target(value):") + 1
    assert enriched.related_blocks[0].end_line == len(lines)


def test_context_respects_byte_budget() -> None:
    small = "VALUE = 1\nCOUNT = 2\n"
    big_lines = [f"BIG_PAD_{i:02d} = {i}" for i in range(1, 21)]
    big_lines += ["", "", "def mixed(items):", "    return list(items)"]
    big = "\n".join(big_lines) + "\n"
    huge_lines = [f"HUGE_PAD_{i:02d} = {i}" for i in range(1, 31)]
    huge_lines += ["", "", "def enormous():", '    data = "' + "x" * 160 + '"', "    return data"]
    huge = "\n".join(huge_lines) + "\n"
    snapshot = SourceSnapshot(
        source="github_pr",
        version="head456",
        raw_input="diff",
        anchors=(
            LineAnchor(path="a/small.py", side="new", line=2),
            LineAnchor(path="b/big.py", side="new", line=len(big_lines)),
            LineAnchor(path="c/huge.py", side="new", line=len(huge_lines)),
        ),
        source_files=(
            SourceFile(path="c/huge.py", content=huge),
            SourceFile(path="b/big.py", content=big),
            SourceFile(path="a/small.py", content=small),
        ),
    )

    budget = 200
    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=budget)
    blocks = (*context.file_blocks, *context.related_blocks)
    total = sum(len(block.content.encode("utf-8")) for block in blocks)

    assert total <= budget
    assert context.raw_input == snapshot.raw_input
    assert [block.path for block in context.file_blocks] == ["a/small.py"]
    assert [block.path for block in context.related_blocks] == ["b/big.py"]
