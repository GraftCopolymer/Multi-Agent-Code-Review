"""第一个里程碑的验收入口：对指定 GitHub PR 运行一次完整评审链路。

用法：
    PYTHONPATH=src uv run python scripts/review_pr.py \
        --pr https://github.com/owner/repo/pull/1 \
        --output runtime/exports/milestone-1.md

可选：GITHUB_TOKEN 环境变量用于私有仓库或提升限额；
--database 指定 SQLite 文件路径（默认 runtime/sqlite/review.db）。
"""

import argparse
import asyncio
import os
from pathlib import Path
from uuid import UUID

import httpx
from alembic import command
from alembic.config import Config
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.core.env import load_settings
from code_review.ingestion.github import GitHubClient, parse_pr_url, snapshot_from_pr
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import TaskStore
from code_review.reports.render import render_markdown
from code_review.review.contracts import ReviewConfig, ReviewDraft, ReviewTarget, TaskState
from code_review.review.engine import ReviewEngine
from code_review.review.model import OpenAIModelClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]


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
        "--database", default="runtime/sqlite/review.db", help="SQLite 数据库路径"
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> int:
    settings = load_settings()
    db_path = Path(args.database)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _migrate(db_path)

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    tasks = TaskStore(sessionmaker)
    results = ResultStore(sessionmaker)

    config = ReviewConfig(model=settings.llm_model_name)
    ref = parse_pr_url(args.pr)
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    async with httpx.AsyncClient(headers=headers, timeout=30.0) as http:
        client = GitHubClient(http)
        pr = await client.fetch_pr(ref)
        snapshot = await snapshot_from_pr(client, pr)

    draft = ReviewDraft(
        requested_by=UUID(int=0),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(
            kind="pull_request", object_key=args.pr, version=pr.head_sha
        ),
        config_snapshot=config.model_dump(mode="json"),
    )
    task = await tasks.create(draft)
    if not await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING):
        raise RuntimeError("任务领取失败")

    model = OpenAIModelClient(
        AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
        )
    )
    review_engine = ReviewEngine(model)
    result = await review_engine.review(snapshot, config)
    await results.save(task.id, result)

    task_after = await tasks.get(task.id)
    assert task_after is not None
    report = render_markdown(task_after, result)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8")

    print(f"task_id={task.id}")
    print(f"head_sha={pr.head_sha}")
    print(f"state={result.state} conclusion={result.conclusion.verdict}")
    print(f"raw_findings={len(result.raw_findings)} final_findings={len(result.final_findings)}")
    print(f"report={output_path}")
    return 0


def main() -> None:
    args = _parse_args()
    raise SystemExit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
