from code_review.ingestion.diff import line_anchors, parse_diff


def test_added_file_anchors() -> None:
    diff = (
        "diff --git a/new.py b/new.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/new.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+VALUE = 1\n"
        "+COUNT = 2\n"
    )
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.status == "added"
    assert file.path == "new.py"
    assert file.old_path is None
    assert [(a.side, a.line) for a in line_anchors(files)] == [("new", 1), ("new", 2)]


def test_deleted_file_anchors() -> None:
    diff = (
        "diff --git a/old.py b/old.py\n"
        "deleted file mode 100644\n"
        "--- a/old.py\n"
        "+++ /dev/null\n"
        "@@ -1,2 +0,0 @@\n"
        "-VALUE = 1\n"
        "-COUNT = 2\n"
    )
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.status == "deleted"
    assert file.path == "old.py"
    assert [(a.side, a.line) for a in line_anchors(files)] == [("old", 1), ("old", 2)]


def test_binary_deleted_file() -> None:
    diff = "diff --git a/logo.png b/logo.png\nBinary files a/logo.png and /dev/null differ\n"
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.is_binary is True
    assert file.status == "deleted"
    assert file.path == "logo.png"


def test_multiple_hunks_line_numbers() -> None:
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -2,3 +2,3 @@\n"
        " one\n"
        "-two\n"
        "+TWO\n"
        " three\n"
        "@@ -20,3 +20,3 @@\n"
        " twenty\n"
        "+twenty-one\n"
        "-twenty-two\n"
        " twenty-three\n"
    )
    files = parse_diff(diff)
    assert len(files) == 1
    hunks = files[0].hunks
    assert len(hunks) == 2
    assert (hunks[0].old_start, hunks[0].new_start) == (2, 2)
    anchors = line_anchors(files)
    assert ("old", 3) in [(a.side, a.line) for a in anchors]
    assert ("new", 3) in [(a.side, a.line) for a in anchors]
    assert ("new", 21) in [(a.side, a.line) for a in anchors]
    assert ("old", 21) in [(a.side, a.line) for a in anchors]


def test_quoted_unicode_path_is_decoded() -> None:
    name = "a/docs/\\350\\257\\264\\346\\230\\216.md"
    quoted = f'diff --git "{name}" "{name}"\n'
    diff = (
        quoted
        + f'--- "{name}"\n'
        + f'+++ "{name}"\n'
        + "@@ -1 +1 @@\n"
        + "-old\n"
        + "+new\n"
    )
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.status == "modified"
    assert file.path == "docs/说明.md"
    assert file.old_path is None


def test_mode_only_change_keeps_path() -> None:
    diff = "diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n"
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.status == "modified"
    assert file.path == "run.sh"
    assert file.hunks == ()


def test_pure_rename_without_hunks() -> None:
    diff = (
        "diff --git a/before.txt b/after.txt\n"
        "similarity index 100%\n"
        "rename from before.txt\n"
        "rename to after.txt\n"
    )
    files = parse_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file.status == "renamed"
    assert file.path == "after.txt"
    assert file.old_path == "before.txt"


def test_form_feed_does_not_truncate_hunk() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1,4 +1,4 @@\n"
        " def keep():\n"
        "-    old = 1\n"
        "+    new = 'x\x0cy'\n"
        "+    tail = call()\n"
        "     return new\n"
    )
    anchors = line_anchors(parse_diff(diff))
    assert [(a.side, a.line) for a in anchors] == [("old", 2), ("new", 2), ("new", 3)]


def test_crlf_diff_lines() -> None:
    diff = (
        "diff --git a/a.py b/a.py\r\n"
        "--- a/a.py\r\n"
        "+++ b/a.py\r\n"
        "@@ -1,2 +1,2 @@\r\n"
        "-old = 1\r\n"
        "+new = 1\r\n"
    )
    anchors = line_anchors(parse_diff(diff))
    assert [(a.side, a.line) for a in anchors] == [("old", 1), ("new", 1)]


def test_trailing_blank_line_adds_no_ghost_context() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-old = 1\n"
        "+new = 1\n"
        "\n"
    )
    files = parse_diff(diff)
    entries = files[0].hunks[0].entries
    assert [entry.kind for entry in entries] == ["removed", "added"]


def test_no_newline_marker_is_ignored() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "\\ No newline at end of file\n"
        "+new\n"
        "\\ No newline at end of file\n"
    )
    anchors = line_anchors(parse_diff(diff))
    assert [(a.side, a.line) for a in anchors] == [("old", 1), ("new", 1)]
