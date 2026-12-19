from pathlib import Path

import pytest

from code_review.ingestion.repository import RepositoryCheckout
from code_review.review.tools import RepositoryTools, ToolPolicy


def _checkout(tmp_path: Path) -> RepositoryCheckout:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text(
        "def load():\n    return open('x').read()\n", encoding="utf-8"
    )
    (root / "src" / "util.py").write_text(
        "ADDITIONAL = 1\n\ndef add(value):\n    return value + 1\n", encoding="utf-8"
    )
    (root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (root / "blob.bin").write_bytes(b"\x00\x01binary")
    return RepositoryCheckout(root=root, commit="head456")


async def test_search_text_is_case_insensitive_and_skips_git_and_binary(tmp_path: Path) -> None:
    tools = RepositoryTools(_checkout(tmp_path))

    hits = await tools.search_text("OPEN")

    assert [(hit.path, hit.line) for hit in hits] == [("src/app.py", 2)]
    assert await tools.search_text("core") == []
    assert await tools.search_text("binary") == []


async def test_search_text_respects_result_limit(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "many.py").write_text(
        "\n".join("hit = 1" for _ in range(30)), encoding="utf-8"
    )
    tools = RepositoryTools(_checkout(tmp_path), policy=ToolPolicy(max_results=5))

    hits = await tools.search_text("hit")

    assert len(hits) == 5


async def test_locate_symbol_uses_word_boundaries(tmp_path: Path) -> None:
    tools = RepositoryTools(_checkout(tmp_path))

    hits = await tools.locate_symbol("add")

    assert [(hit.path, hit.line) for hit in hits] == [("src/util.py", 3)]
    assert await tools.locate_symbol("additional") == []


async def test_read_lines_slices_and_truncates(tmp_path: Path) -> None:
    tools = RepositoryTools(_checkout(tmp_path))

    slice = await tools.read_lines("src/util.py", 2, 3)

    assert slice.path == "src/util.py"
    assert slice.start_line == 2
    assert slice.lines == ("", "def add(value):")
    assert slice.truncated is False

    big = RepositoryTools(_checkout(tmp_path), policy=ToolPolicy(max_bytes=30))
    truncated = await big.read_lines("src/util.py", 1, 5)
    assert truncated.truncated is True


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", ".git/config"])
async def test_paths_cannot_escape_checkout(tmp_path: Path, path: str) -> None:
    tools = RepositoryTools(_checkout(tmp_path))

    with pytest.raises(ValueError):
        await tools.read_lines(path, 1, 1)


async def test_symlink_target_outside_checkout_is_rejected(tmp_path: Path) -> None:
    checkout = _checkout(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    (checkout.root / "link.txt").symlink_to(secret)
    tools = RepositoryTools(checkout)

    with pytest.raises(ValueError):
        await tools.read_lines("link.txt", 1, 1)
    hits = await tools.search_text("SECRET")
    assert hits == []
