# 多 Agent 代码评审系统后端

后端工程使用 Python 3.12.16、FastAPI 和 `uv`。当前已完成第一个里程碑（开发计划任务 1–6）：配置加载、任务持久化、GitHub PR 接入、上下文提取、四类专职 Agent 评审、工具调用式仲裁与可追溯报告。

PR 评审的 diff 与源文件来自本地无 blob 检出（`docs/local-diff.md`）：GitHub API 只取 PR 元数据与 merge base，`prepare_repository` 无 blob 抓取 base 分支与 pull head 后本地计算三点 diff，仓库浏览工具读完整检出文件树。

后端网络调用采用 Python 异步接口。GitHub、模型服务和 Qdrant 分别使用 `httpx.AsyncClient`、`openai.AsyncOpenAI` 和 `qdrant_client.AsyncQdrantClient`。

## 运行要求

服务主机需安装 Git：PR 评审基于本地无 blob 检出计算 diff（见 `docs/local-diff.md`）。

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
- Qdrant 与规范检索（任务 11）尚未实现。
