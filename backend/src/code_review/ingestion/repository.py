import asyncio
import base64
import os
import shutil
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

logger = structlog.get_logger()


class RepositoryCheckout(BaseModel):
    model_config = ConfigDict(frozen=True)

    root: Path
    commit: str
    merge_base: str | None = None
    diff: str | None = None


class RepositoryPrepareError(RuntimeError):
    pass


async def _run_git(
    args: list[str], *, cwd: Path, extra_env: dict[str, str] | None = None
) -> str:
    process = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, **(extra_env or {})},
    )
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        message = stderr.decode("utf-8", errors="replace").strip()[:300]
        raise RepositoryPrepareError(f"git {args[0]} 失败: {message}")
    return stdout.decode("utf-8", errors="replace").strip()


def _auth_env(token: str | None) -> dict[str, str]:
    if token is None:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
    }


async def prepare_repository(
    remote: str,
    *,
    commit: str,
    fetch_ref: str,
    workspace: Path,
    token: str | None = None,
    base_ref: str | None = None,
    merge_base: str | None = None,
) -> RepositoryCheckout:
    """把 remote 在 fetch_ref 指向的提交取到 workspace 下，并核对 HEAD 与 commit 一致。

    提供 base_ref 时进入 PR 模式：无 blob 抓取 base 分支与 pull head 的完整提交历史，
    以 merge_base（缺省时本地 git merge-base 兜底）为起点本地计算三点 diff，
    并检出 pinned 提交供仓库浏览工具读取完整文件树。
    访问凭证只通过子进程环境注入，不出现在命令参数、检出目录与日志中。
    """
    root = workspace / f"repo-{commit[:12]}"
    root.mkdir(parents=True, exist_ok=True)
    env = _auth_env(token)
    try:
        await _run_git(["init", "-q", "."], cwd=root)
        await _run_git(["remote", "add", "origin", remote], cwd=root)
        if base_ref is None:
            await _run_git(["fetch", "--depth", "1", "origin", fetch_ref], cwd=root, extra_env=env)
            await _run_git(["checkout", "-q", "--detach", "FETCH_HEAD"], cwd=root)
            resolved_base = None
        else:
            await _run_git(
                [
                    "fetch",
                    "--filter=blob:none",
                    "origin",
                    f"+{base_ref}:refs/pr-review/base",
                    f"+{fetch_ref}:refs/pr-review/head",
                ],
                cwd=root,
                extra_env=env,
            )
            resolved_base = merge_base or await _run_git(
                ["merge-base", "refs/pr-review/base", "refs/pr-review/head"], cwd=root
            )
            await _run_git(["checkout", "-q", "--detach", commit], cwd=root)
        head = await _run_git(["rev-parse", "HEAD"], cwd=root)
        diff = (
            await _run_git(
                ["diff", "--no-color", "--find-renames", resolved_base, head], cwd=root
            )
            if resolved_base is not None
            else None
        )
    except RepositoryPrepareError:
        shutil.rmtree(root, ignore_errors=True)
        raise
    if head != commit:
        shutil.rmtree(root, ignore_errors=True)
        raise RepositoryPrepareError(
            f"检出的提交 {head[:12]} 与评审版本 {commit[:12]} 不一致"
        )
    logger.info(
        "repository_prepared",
        remote=remote,
        commit=commit,
        merge_base=resolved_base,
        diff_lines=None if diff is None else len(diff.splitlines()),
        root=str(root),
    )
    return RepositoryCheckout(root=root, commit=commit, merge_base=resolved_base, diff=diff)


async def diff_between(checkout: RepositoryCheckout, base: str, head: str) -> str:
    """在同一检出内计算两个提交间的 diff（热更新的增量变更）。"""
    return await _run_git(
        ["diff", "--no-color", "--find-renames", base, head], cwd=checkout.root
    )


def cleanup_repository(checkout: RepositoryCheckout) -> None:
    shutil.rmtree(checkout.root, ignore_errors=True)
