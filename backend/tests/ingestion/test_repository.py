import subprocess
from pathlib import Path

import pytest

from code_review.ingestion.diff import parse_diff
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
    _git(origin, "config", "uploadpack.allowFilter", "true")
    second = _commit(origin, "second", body="VALUE = 2\n")
    return origin, first, second


def _pr_origin(tmp_path: Path) -> tuple[Path, str, str]:
    """main 停在 base 提交，PR 变更以分离 HEAD 提交并挂到 refs/pull/42/head。"""
    origin, first, base = _origin(tmp_path)
    _git(origin, "checkout", "-q", "--detach")
    (origin / "app.py").write_text("VALUE = 3\n", encoding="utf-8")
    (origin / "added.py").write_text("NEW = 1\n", encoding="utf-8")
    _git(origin, "add", ".")
    _git(
        origin,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "pr",
    )
    head = _git(origin, "rev-parse", "HEAD")
    _git(origin, "update-ref", "refs/pull/42/head", head)
    return origin, base, head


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


async def test_checkout_matches_reviewed_commit_and_hides_credentials(tmp_path: Path) -> None:
    token = "ms-secret-token"
    origin, first, _ = _origin(tmp_path)
    workspace = tmp_path / "repos"

    checkout = await prepare_repository(
        str(origin),
        commit=first,
        fetch_ref=first,
        workspace=workspace,
        token=token,
    )

    # HEAD 内容对应被评审的提交
    assert (checkout.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    # 凭证不进入检出目录的任何配置文件
    config = (checkout.root / ".git" / "config").read_text(encoding="utf-8")
    assert token not in config
    assert "extraheader" not in config


def test_cleanup_removes_checkout(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    from code_review.ingestion.repository import RepositoryCheckout

    checkout = RepositoryCheckout(root=root, commit="abc")

    cleanup_repository(checkout)

    assert not root.exists()


async def test_prepare_pr_mode_computes_local_diff(tmp_path: Path) -> None:
    origin, base, head = _pr_origin(tmp_path)
    workspace = tmp_path / "repos"

    checkout = await prepare_repository(
        str(origin),
        commit=head,
        fetch_ref="refs/pull/42/head",
        workspace=workspace,
        base_ref="main",
        merge_base=base,
    )

    assert checkout.commit == head
    assert checkout.merge_base == base
    assert checkout.diff is not None
    assert "-VALUE = 2" in checkout.diff
    assert "+VALUE = 3" in checkout.diff
    assert "+NEW = 1" in checkout.diff
    paths = [changed.path for changed in parse_diff(checkout.diff)]
    assert paths == ["added.py", "app.py"]
    # 无 blob 检出按需下载 blob，工作树内容为 head 提交的版本
    assert (checkout.root / "app.py").read_text(encoding="utf-8") == "VALUE = 3\n"
    assert (checkout.root / "added.py").read_text(encoding="utf-8") == "NEW = 1\n"


async def test_prepare_pr_mode_resolves_merge_base_locally(tmp_path: Path) -> None:
    origin, base, head = _pr_origin(tmp_path)

    checkout = await prepare_repository(
        str(origin),
        commit=head,
        fetch_ref="refs/pull/42/head",
        workspace=tmp_path / "repos",
        base_ref="main",
    )

    assert checkout.merge_base == base


async def test_prepare_pr_mode_rejects_unknown_merge_base(tmp_path: Path) -> None:
    origin, _, head = _pr_origin(tmp_path)
    workspace = tmp_path / "repos"

    with pytest.raises(RepositoryPrepareError, match="diff"):
        await prepare_repository(
            str(origin),
            commit=head,
            fetch_ref="refs/pull/42/head",
            workspace=workspace,
            base_ref="main",
            merge_base="f" * 40,
        )

    assert not (workspace / f"repo-{head[:12]}").exists()
