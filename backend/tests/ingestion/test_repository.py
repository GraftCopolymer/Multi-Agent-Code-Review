import subprocess
from pathlib import Path

import pytest

from code_review.ingestion.repository import (
    RepositoryPrepareError,
    cleanup_repository,
    prepare_repository,
)


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={"GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"},
    )
    return result.stdout.strip()


def _commit(cwd: Path, message: str, *, body: str) -> str:
    (cwd / "app.py").write_text(body, encoding="utf-8")
    _git(cwd, "add", ".")
    _git(
        cwd,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(cwd, "rev-parse", "HEAD")


def _origin(tmp_path: Path) -> tuple[Path, str, str]:
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    first = _commit(origin, "first", body="VALUE = 1\n")
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    second = _commit(origin, "second", body="VALUE = 2\n")
    return origin, first, second


async def test_prepare_checks_out_pinned_commit(tmp_path: Path) -> None:
    origin, first, _ = _origin(tmp_path)
    workspace = tmp_path / "repos"

    checkout = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=workspace
    )

    assert checkout.commit == first
    assert (checkout.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


async def test_prepare_rejects_mismatched_commit(tmp_path: Path) -> None:
    origin, first, _ = _origin(tmp_path)
    workspace = tmp_path / "repos"

    with pytest.raises(RepositoryPrepareError, match="不一致"):
        await prepare_repository(str(origin), commit=first, fetch_ref="main", workspace=workspace)

    assert not (workspace / f"repo-{first[:12]}").exists()


async def test_prepare_failure_message_hides_token(tmp_path: Path) -> None:
    token = "ms-secret-token"

    with pytest.raises(RepositoryPrepareError) as excinfo:
        await prepare_repository(
            str(tmp_path / "missing.git"),
            commit="0" * 40,
            fetch_ref="refs/heads/main",
            workspace=tmp_path / "repos",
            token=token,
        )

    assert token not in str(excinfo.value)


def test_cleanup_removes_checkout(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    from code_review.ingestion.repository import RepositoryCheckout

    checkout = RepositoryCheckout(root=root, commit="abc")

    cleanup_repository(checkout)

    assert not root.exists()
