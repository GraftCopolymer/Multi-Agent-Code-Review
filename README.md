# 基于 Agent 协作的代码评审系统

毕业论文配套工程：后端编排安全、逻辑与边界、性能、规范符合度四类专职 Agent 对代码变更做评审，执行意见聚合、去重与工具调用式仲裁，输出可追溯报告；前端提供项目与权限管理、评审任务发起、Agent 执行过程实时流（SSE）与结果报告浏览。评审入口覆盖手动上传、定时任务与 GitHub Webhook。

## 目录结构

```
code/
├── backend/    # Python 3.12 + FastAPI 后端（含实验代码、脚本与运行产物）
├── frontend/   # React + TypeScript + Vite 前端
└── docs/       # 跨端文档（待办登记、热更新架构重设计等）
```

前后端通过 HTTP API 与 SSE 通信，不直接共享运行时依赖；各自的架构、配置与部署细节见 `backend/README.md` 与 `frontend/README.md`。

## 技术栈

| 端 | 技术 | 依赖管理 |
| --- | --- | --- |
| 后端 | Python 3.12.16、FastAPI、SQLAlchemy + Alembic、structlog | uv（`backend/pyproject.toml` + `backend/uv.lock`） |
| 前端 | React、TypeScript、Ant Design、Monaco Editor、TanStack Query、React Router | pnpm（`frontend/package.json` + `frontend/pnpm-lock.yaml`） |

外部依赖：Git（PR 评审基于本地无 blob 检出算 diff、热更新基于 `git worktree`）、OpenAI 兼容模型服务、可选 Qdrant（规范语义检索）。

## 快速开始

前端开发服务器将 `/api`（含 SSE）代理到 `http://localhost:8000`，两条终端并行即可联调。

**后端**（在 `backend/`，完整步骤与 `.env` 变量说明见 [backend/README.md](backend/README.md)）：

```sh
uv sync --frozen --all-groups
mkdir -p runtime/sqlite
ALEMBIC_DATABASE_URL="sqlite:///./runtime/sqlite/review.db" uv run alembic upgrade head
uv run uvicorn code_review.api.app:build_app --factory --host 127.0.0.1 --port 8000
```

**前端**（在 `frontend/`，Node 22.24+/24 与 pnpm 版本要求见 [frontend/README.md](frontend/README.md)）：

```sh
corepack pnpm install --frozen-lockfile
corepack pnpm dev
```

开发模式注册：`SMTP_HOST` 未配置时验证码不外发，从后端日志 warning 事件 `mail_code_not_sent_smtp_unconfigured` 取 6 位验证码。

## 测试与质量门禁

```sh
# backend/
uv run pytest -q && uv run ruff check . && uv run mypy .

# frontend/
corepack pnpm test && corepack pnpm lint && corepack pnpm build
```

2026-12-23 基线（main `4100c49`）：后端 288 项、前端 147 项测试全绿。需求开发采用 TDD，质量要求的完整表述见根目录 [AGENT.md](AGENT.md)。

## 文档索引

| 位置 | 内容 |
| --- | --- |
| [AGENT.md](AGENT.md) | 仓库协作指南：目录边界、依赖管理、代码与注释规则、质量要求 |
| [docs/deferred-items.md](docs/deferred-items.md) | **唯一待办记录文档**（主线 / 后端 / 前端分类，完成即删条目） |
| [docs/hot-reload-redesign.md](docs/hot-reload-redesign.md) | 运行中热更新架构重设计：完整方案与验收记录 |
| [backend/docs/](backend/docs/) | 本地无 blob 检出、前端接口决策、任务 10–13 决议、流式与热更新验收记录 |
| [frontend/docs/](frontend/docs/) | 界面设计依据（`ui-design.md`）、重构计划与走查记录 |

## 说明

- 实验入口在 `backend/experiments/`（配置、运行器、指标与报告），脚本入口为 `backend/scripts/review_pr.py`（端到端评审链路）与 `backend/scripts/accept_hot_reload.py`（热更新验收）。
- 生产部署要点（后端单 worker、nginx SPA fallback、SSE 不缓冲、Webhook 公网回调）分别见两份子 README 的"生产部署"节。
- 待办与遗留项只登记在 `docs/deferred-items.md`，本 README 及其他文档不维护待办清单。
