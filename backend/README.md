# 多 Agent 代码评审系统后端

后端工程使用 Python 3.12.16、FastAPI 和 `uv`。当前已完成第一个里程碑（开发计划任务 1–6）：配置加载、任务持久化、GitHub PR 接入、上下文提取、四类专职 Agent 评审、工具调用式仲裁与可追溯报告。

PR 评审的 diff 与源文件来自本地无 blob 检出（`docs/local-diff.md`）：GitHub API 只取 PR 元数据与 merge base，`prepare_repository` 无 blob 抓取 base 分支与 pull head 后本地计算三点 diff，仓库浏览工具读完整检出文件树。

后端网络调用采用 Python 异步接口。GitHub、模型服务和 Qdrant 分别使用 `httpx.AsyncClient`、`openai.AsyncOpenAI` 和 `qdrant_client.AsyncQdrantClient`。

## 运行要求

服务主机需安装 Git：PR 评审基于本地无 blob 检出计算 diff（见 `docs/local-diff.md`）。

## API 文档

应用自带 OpenAPI 文档：`/docs`（Swagger UI）与 `/redoc`。全部 49 个端点带中文 `summary`，`response_model` 标注齐全，路由统一 `async def`。前端接口清单与数据流见 `docs/frontend-api-decisions.md`。

## 本地命令

工程本身已是可安装包（`uv sync` 时以 editable 方式装入 `.venv`），因此 `code_review.*` 的 import 在任何运行方式下都能解析，无需 `PYTHONPATH=src`。

```sh
uv sync --frozen --all-groups
uv run pytest -q
uv run ruff check . && uv run mypy .
```

## IDE（PyCharm）

打开 `backend/` 目录后，将解释器设置为 `backend/.venv/bin/python`（Settings → Project → Python Interpreter）。项目以 editable 方式安装，import 会直接解析到 `backend/src/` 源文件；如个别提示仍未刷新，可执行 File → Invalidate Caches。也可以将 `src` 标记为 Sources Root（该配置仅存在于本机 `.idea/`，不进 Git）。

## 里程碑验收入口

1. 在 `backend/.env` 中配置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL_NAME`、`LOW_SEVERITY_GREEN_LIMIT`（见 `.env-template`）；可选设置 `GITHUB_TOKEN` 环境变量。
2. 运行验收脚本（报告与数据库落在 `runtime/`，日志为 JSON 行，写入 `runtime/logs/backend.jsonl` 并同步输出到终端，包含每次模型调用的思维链、输出文本和仲裁工具调用的参数与结果）：

```sh
uv run python scripts/review_pr.py \
    --pr https://github.com/owner/repo/pull/1 \
    --output runtime/exports/milestone-1.md
```

3. 退出码 0 表示链路完整；报告包含任务信息、覆盖范围、最终问题、仲裁记录与综合结论。

## 说明

- 数据库迁移通过 Alembic 管理（`alembic.ini` + `migrations/`），验收脚本会自动执行迁移。
- `tree-sitter-language-pack` 固定在 0.x 线：1.x 起改为运行时下载语法包，离线环境不可用。
- 定时评审（任务 12）与 GitHub Webhook（任务 13）已实现：计划与投递记录的 API、`ScheduleRunner.tick` 到期处置（`created/skipped_unchanged/skipped_running/baseline_error`）、Webhook 验签与只追加投递簿记、运行中任务的热更新（fetch/switch 分离、per-agent worktree、轮末驻留检查点、验收新鲜度检查、单槽合并、上限溢出补建；架构重设计决议见 `docs/tasks-12-13-decisions.md`"热更新架构重设计决议"节，完整方案见 `docs/deferred-items.md`）。
- **热更新状态为单进程内存态（已知局限）**：pending head、代次、reload 日志与驻留状态均不落库；进程重启后运行中任务按恢复语义标记为 `RUNNING → FAILED`，未消费的变更不会自动补建（下一次同 head 的 Webhook 投递会经完成比较重新建任务）。此局限需在论文"局限"一节如实说明（TODO-4）；待处理 head 落库以便重启后补建的方案仍在评估中。
- 环境变量新增：`SCHEDULE_TICK_SECONDS`（调度 tick 间隔，默认 30）、`HOT_RELOAD_LIMIT`（运行中热更新次数上限，默认 2）。
- 定时评审的调度循环随 `run_scheduler_loop=True` 在应用 lifespan 内启动；单进程 uvicorn 部署。
