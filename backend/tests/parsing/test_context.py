from code_review.ingestion.diff import ChangedFile, DiffEntry, Hunk, LineAnchor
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


def _padded_python(lines: list[str]) -> tuple[str, int]:
    """返回 (文件内容, 传入代码块的首行行号)。"""
    padded = [f"# {'x' * 60}" for _ in range(5)] + lines
    return "\n".join(padded) + "\n", 6


def test_python_class_line_gets_class_block() -> None:
    content, changed = _padded_python(["class Inventory:", "    def add(self):", "        pass"])
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="d",
        anchors=(LineAnchor(path="src/inv.py", side="new", line=changed),),
        source_files=(SourceFile(path="src/inv.py", content=content),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=200)

    assert context.file_blocks == ()
    assert len(context.related_blocks) == 1
    block = context.related_blocks[0]
    assert block.start_line == changed
    assert block.content.startswith("class Inventory:")
    assert block.end_line == len(content.splitlines())


def test_java_method_body_line_gets_method_block() -> None:
    lines = [
        "public class Service {",
        "    public int compute(int value) {",
        "        Helper helper = new Helper();",
        "        return helper.transform(value);",
        "    }",
        "}",
    ]
    content, changed = _padded_python(lines)
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="d",
        anchors=(LineAnchor(path="src/Service.java", side="new", line=changed + 3),),
        source_files=(SourceFile(path="src/Service.java", content=content),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=220)

    assert len(context.related_blocks) == 1
    block = context.related_blocks[0]
    assert block.start_line == changed + 1
    assert block.end_line == changed + 4
    assert "public int compute" in block.content


def test_python_decorator_line_gets_block() -> None:
    content, changed = _padded_python(['@app.route("/x")', "def view():", '    return "hi"'])
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="d",
        anchors=(LineAnchor(path="src/views.py", side="new", line=changed),),
        source_files=(SourceFile(path="src/views.py", content=content),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=200)

    assert len(context.related_blocks) == 1
    block = context.related_blocks[0]
    assert block.start_line == changed
    assert 'return "hi"' in block.content


def test_diff_context_level_skips_all_blocks() -> None:
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="diff",
        anchors=(LineAnchor(path="src/app.py", side="new", line=2),),
        source_files=(SourceFile(path="src/app.py", content="def load():\n    return 1\n"),),
    )

    context = build_context(
        snapshot, use_tree_sitter=True, max_context_bytes=10_000, context_level="diff"
    )

    assert context.file_blocks == ()
    assert context.related_blocks == ()
    assert context.raw_input == snapshot.raw_input
    assert context.anchors == snapshot.anchors


def test_files_context_level_keeps_blocks() -> None:
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="diff",
        anchors=(LineAnchor(path="src/app.py", side="new", line=2),),
        source_files=(SourceFile(path="src/app.py", content="def load():\n    return 1\n"),),
    )

    context = build_context(
        snapshot, use_tree_sitter=True, max_context_bytes=10_000, context_level="files"
    )

    assert [block.path for block in context.file_blocks] == ["src/app.py"]


def test_deleted_only_hunk_uses_hunk_start_for_context() -> None:
    content, _ = _padded_python(["def keep(value):", "    return value + 1"])
    keep_start = next(
        i + 1 for i, line in enumerate(content.splitlines()) if line.startswith("def keep")
    )
    hunk = Hunk(
        old_start=keep_start,
        old_length=1,
        new_start=keep_start,
        new_length=0,
        entries=(DiffEntry(kind="removed", old_line=keep_start, new_line=None, text="x = 1"),),
    )
    snapshot = SourceSnapshot(
        source="github_pr",
        version="h",
        raw_input="d",
        anchors=(LineAnchor(path="src/gone.py", side="old", line=3),),
        changed_files=(
            ChangedFile(
                path="src/gone.py",
                old_path=None,
                status="modified",
                is_binary=False,
                hunks=(hunk,),
            ),
        ),
        source_files=(SourceFile(path="src/gone.py", content=content),),
    )

    context = build_context(snapshot, use_tree_sitter=True, max_context_bytes=200)

    assert len(context.related_blocks) == 1
    block = context.related_blocks[0]
    assert block.start_line == keep_start
    assert "def keep" in block.content
