from code_review.ingestion.diff import parse_diff, truncate_diff


def _big_diff(blocks: int = 40, padding: int = 60) -> str:
    parts = []
    for index in range(blocks):
        body = "".join(f" ctx line {n}\n" for n in range(padding))
        parts.append(
            f"diff --git a/f{index}.py b/f{index}.py\n"
            f"--- a/f{index}.py\n"
            f"+++ b/f{index}.py\n"
            f"@@ -1,{padding + 2} +1,{padding + 3} @@\n"
            f"{body}"
            f"-old {index}\n"
            f"+new {index}\n"
        )
    return "".join(parts)


def test_within_budget_is_untouched() -> None:
    diff = _big_diff(blocks=2)

    budgeted, truncated = truncate_diff(diff, max_bytes=10_000, context_lines=3)

    assert truncated is False
    assert budgeted == diff


def test_over_budget_keeps_changes_and_drops_context() -> None:
    diff = _big_diff(blocks=40, padding=60)
    budget = 4_000

    budgeted, truncated = truncate_diff(diff, max_bytes=budget, context_lines=2)

    assert truncated is True
    assert len(budgeted.encode()) <= budget
    files = parse_diff(budgeted)
    assert files, "截断后的文本必须仍是可解析的 unified diff"
    # 变更行全部保留，纯上下文行被裁剪
    kept_changes = [
        entry.text
        for file in files
        for hunk in file.hunks
        for entry in hunk.entries
        if entry.kind in ("added", "removed")
    ]
    assert any("new 0" in text for text in kept_changes)
    for file in files:
        for hunk in file.hunks:
            contexts = [entry for entry in hunk.entries if entry.kind == "context"]
            assert len(contexts) <= 4  # 每侧最多 ±2 行


def test_budget_exhausted_drops_whole_hunks() -> None:
    diff = _big_diff(blocks=40, padding=60)

    budgeted, truncated = truncate_diff(diff, max_bytes=1_200, context_lines=3)

    assert truncated is True
    assert len(budgeted.encode()) <= 1_200
    files = parse_diff(budgeted)
    assert 0 < len(files) < 40  # 部分文件保留，其余整块丢弃


def test_non_diff_text_is_tail_truncated() -> None:
    text = "x" * 5_000

    budgeted, truncated = truncate_diff(text, max_bytes=1_000, context_lines=3)

    assert truncated is True
    assert len(budgeted.encode()) <= 1_000
    assert budgeted.startswith("x")


def test_binary_and_rename_headers_survive() -> None:
    diff = (
        "diff --git a/img.bin b/img.bin\n"
        "Binary files a/img.bin and b/img.bin differ\n"
        "diff --git a/old.py b/new.py\n"
        "similarity index 90%\n"
        "rename from old.py\n"
        "rename to new.py\n"
        "--- a/old.py\n"
        "+++ b/new.py\n"
        "@@ -1,2 +1,2 @@\n"
        " ctx\n"
        "-gone\n"
        "+here\n"
        + _big_diff(blocks=10, padding=60)
    )

    budgeted, truncated = truncate_diff(diff, max_bytes=600, context_lines=2)

    assert truncated is True
    assert len(budgeted.encode()) <= 600
    files = parse_diff(budgeted)
    paths = [file.path for file in files]
    assert "img.bin" in paths
    assert "new.py" in paths
    assert len(paths) < 12
    renamed = next(file for file in files if file.path == "new.py")
    assert renamed.old_path == "old.py"
