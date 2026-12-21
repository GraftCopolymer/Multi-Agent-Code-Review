import subprocess
from pathlib import Path

import pytest

from code_review.ingestion.diff import parse_diff
from code_review.ingestion.repository import (
    RepositoryPrepareError,
    add_worktree,
    cleanup_repository,
    cleanup_workspace,
    fetch_commit,
    prepare_repository,
    switch_worktree,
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


async def test_fetch_commit_appends_objects_without_touching_worktree(tmp_path: Path) -> None:
    """fetch 只向本地对象库追加对象：在跑 Agent 的工作树视图保持不变。"""
    origin, first, second = _origin(tmp_path)
    checkout = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )
    # 模拟 Agent 已在工作树上留下视图状态
    (checkout.root / "agent-note.txt").write_text("in-flight view", encoding="utf-8")

    await fetch_commit(checkout, commit=second)

    assert (checkout.root / "agent-note.txt").read_text(encoding="utf-8") == "in-flight view"
    assert (checkout.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    # 新对象已在本地：FETCH_HEAD 可解析到 second
    head = _git(checkout.root, "rev-parse", "FETCH_HEAD")
    assert head == second


async def test_fetch_commit_pr_mode_pins_base_and_head(tmp_path: Path) -> None:
    origin, base, head = _pr_origin(tmp_path)
    checkout = await prepare_repository(
        str(origin), commit=base, fetch_ref="main", workspace=tmp_path / "repos"
    )

    await fetch_commit(checkout, commit=head, base_ref=base)

    assert _git(checkout.root, "rev-parse", "refs/pr-review/head") == head
    assert _git(checkout.root, "rev-parse", "refs/pr-review/base") == base


async def test_fetch_commit_rejects_unknown_commit(tmp_path: Path) -> None:
    origin, first, _ = _origin(tmp_path)
    checkout = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )

    with pytest.raises(RepositoryPrepareError, match="fetch"):
        await fetch_commit(checkout, commit="f" * 40)


async def test_fetch_commit_failure_message_hides_token(tmp_path: Path) -> None:
    token = "ms-secret-token"
    origin, first, _ = _origin(tmp_path)
    checkout = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )

    with pytest.raises(RepositoryPrepareError) as excinfo:
        await fetch_commit(checkout, commit="f" * 40, token=token)

    assert token not in str(excinfo.value)


async def test_add_worktree_creates_independent_tree(tmp_path: Path) -> None:
    """每个 Agent 一棵 worktree：互不干扰，主检出视图不变。"""
    origin, first, second = _origin(tmp_path)
    main = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )
    # fetch/switch 分离：对象先入本地对象库，worktree 检出是纯本地操作
    await fetch_commit(main, commit=second)

    security = await add_worktree(main, name="security", commit=second, workspace=main.root.parent)
    performance = await add_worktree(
        main, name="performance", commit=first, workspace=main.root.parent
    )

    assert security.commit == second
    assert (security.root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert (performance.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    # 主检出不受 worktree 创建影响
    assert (main.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


async def test_switch_worktree_moves_tree_to_new_commit(tmp_path: Path) -> None:
    """Agent 自己的 worktree 切换：对象已在本地后是瞬时本地操作。"""
    origin, first, second = _origin(tmp_path)
    main = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )
    await fetch_commit(main, commit=second)
    worktree = await add_worktree(main, name="security", commit=first, workspace=main.root.parent)

    switched = await switch_worktree(worktree, commit=second)

    assert switched.commit == second
    assert switched.root == worktree.root
    assert (switched.root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    # 其他树不受影响
    assert (main.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


async def test_switch_worktree_rejects_missing_commit(tmp_path: Path) -> None:
    origin, first, _ = _origin(tmp_path)
    main = await prepare_repository(
        str(origin), commit=first, fetch_ref=first, workspace=tmp_path / "repos"
    )
    worktree = await add_worktree(main, name="security", commit=first, workspace=main.root.parent)

    with pytest.raises(RepositoryPrepareError, match="checkout"):
        await switch_worktree(worktree, commit="f" * 40)


def test_cleanup_workspace_removes_main_and_worktrees(tmp_path: Path) -> None:
    workspace = tmp_path / "task-workspace"
    (workspace / "repo-abc").mkdir(parents=True)
    (workspace / "wt-security").mkdir()
    (workspace / "wt-security" / "app.py").write_text("x", encoding="utf-8")

    cleanup_workspace(workspace)

    assert not workspace.exists()
