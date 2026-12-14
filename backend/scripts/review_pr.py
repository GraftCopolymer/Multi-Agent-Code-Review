"""第一个里程碑的验收入口：对指定 GitHub PR 运行一次完整评审链路。

用法：
    uv run python scripts/review_pr.py \
        --pr https://github.com/owner/repo/pull/1 \
        --output runtime/exports/milestone-1.md \
        [--context-level files|diff|repository]

说明：
- 配置从 backend/.env 读取（见 .env-template）；GITHUB_TOKEN 环境变量可选，
  用于私有仓库与提升限额。
- PR diff 由本地无 blob 检出计算（见 docs/local-diff.md）：GitHub API 只取
  PR 元数据与 merge base，diff 与源文件均来自本地检出。
- 日志以 JSON 行写入 runtime/logs/backend.jsonl 并同步输出到终端，包含每次
  模型调用的思维链、输出文本和工具调用的参数与结果。
- --database 指定 SQLite 文件路径（默认 runtime/sqlite/review.db）。
"""

import argparse
import asyncio
import os
from pathlib import Path
from uuid import UUID

import httpx
import structlog
from alembic import command
from alembic.config import Config
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.core.env import load_settings
from code_review.core.logging import configure_logging
from code_review.ingestion.github import (
    GitHubClient,
    GitHubClientError,
    parse_pr_url,
    snapshot_from_pr,
)
from code_review.ingestion.repository import (
    RepositoryCheckout,
    cleanup_repository,
    prepare_repository,
)
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import TaskStore
from code_review.reports.render import render_markdown
from code_review.review.contracts import ReviewConfig, ReviewDraft, ReviewTarget, TaskState
from code_review.review.engine import ReviewEngine
from code_review.review.model import OpenAIModelClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]

logger = structlog.get_logger()


def _migrate(db_path: Path) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(config, "head")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="对指定 GitHub PR 运行一次完整评审")
    parser.add_argument("--pr", required=True, help="GitHub PR 链接")
    parser.add_argument("--output", required=True, help="Markdown 报告输出路径")
    parser.add_argument(
        "--context-level",
        choices=["diff", "files", "repository"],
        default="files",
        help="上下文等级：repository 会检出仓库并给仲裁 Agent 提供浏览工具",
    )
    parser.add_argument(
        "--database", default="runtime/sqlite/review.db", help="SQLite 数据库路径"
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> int:
    configure_logging(log_file=Path("runtime/logs/backend.jsonl"))
    settings = load_settings()
    db_path = Path(args.database)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _migrate(db_path)

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    tasks = TaskStore(sessionmaker)
    results = ResultStore(sessionmaker)

    config = ReviewConfig(
        model=settings.llm_model_name,
        context_level=args.context_level,
        low_severity_green_limit=settings.low_severity_green_limit,
    )
    try:
        ref = parse_pr_url(args.pr)
    except ValueError as exc:
        logger.error("invalid_pr_url", reason=str(exc))
        return 1

    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with httpx.AsyncClient(
            headers=headers, timeout=30.0, follow_redirects=True
        ) as http:
            client = GitHubClient(http)
            pr = await client.fetch_pr(ref)
    except (GitHubClientError, httpx.HTTPError) as exc:
        logger.error("github_fetch_failed", reason=f"{type(exc).__name__}: {str(exc)[:200]}")
        return 1

    draft = ReviewDraft(
        requested_by=UUID(int=0),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(kind="pull_request", object_key=args.pr, version=pr.head_sha),
        config_snapshot=config.model_dump(mode="json"),
    )
    task = await tasks.create(draft)
    if not await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING):
        logger.error("task_claim_failed", label=f"task:{task.id}")
        return 1

    model = OpenAIModelClient(
        AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
        )
    )
    review_engine = ReviewEngine(model)
    label = f"task:{task.id}"
    checkout: RepositoryCheckout | None = None
    try:
        checkout = await prepare_repository(
            f"https://github.com/{pr.repository_id}.git",
            commit=pr.head_sha,
            fetch_ref=f"refs/pull/{pr.number}/head",
            workspace=Path("runtime/repos") / str(task.id),
            token=token,
            base_ref=pr.base_ref,
            merge_base=pr.merge_base_sha,
        )
        snapshot = snapshot_from_pr(pr, checkout)
        result = await review_engine.review(snapshot, config)
        await results.save(task.id, result)
    except Exception as exc:
        reason = f"{type(exc).__name__}: {str(exc)[:300]}"
        logger.error("review_failed", label=label, reason=reason)
        await tasks.transition(task.id, TaskState.RUNNING, TaskState.FAILED)
        return 1
    finally:
        if checkout is not None:
            cleanup_repository(checkout)
        await engine.dispose()

    task_after = await tasks.get(task.id)
    assert task_after is not None
    report = render_markdown(task_after, result)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8")

    print(f"task_id={task.id}")
    print(f"head_sha={pr.head_sha}")
    print(f"merge_base={pr.merge_base_sha}")
    print(f"state={result.state} conclusion={result.conclusion.verdict}")
    print(f"raw_findings={len(result.raw_findings)} final_findings={len(result.final_findings)}")
    print(f"report={output_path}")
    return 0 if result.state != "failed" else 1


def main() -> None:
    args = _parse_args()
    raise SystemExit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
