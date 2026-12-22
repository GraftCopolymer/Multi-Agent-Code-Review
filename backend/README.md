# 多 Agent 代码评审系统后端

后端工程使用 Python 3.12.16、FastAPI 和 `uv`，覆盖账户认证（邮箱验证码）、项目与角色权限、仓库与规范配置、评审任务（手动 / 定时 / GitHub Webhook）、四类专职 Agent 评审、工具调用式仲裁、可追溯报告与运行中热更新。

PR 评审的 diff 与源文件来自本地无 blob 检出（`docs/local-diff.md`）：GitHub API 只取 PR 元数据与 merge base，`prepare_repository` 无 blob 抓取 base 分支与 pull head 后本地计算三点 diff，仓库浏览工具读完整检出文件树。

后端网络调用全部为 Python 异步接口：GitHub、模型服务、Qdrant 分别使用 `httpx.AsyncClient`、`openai.AsyncOpenAI`、`qdrant_client.AsyncQdrantClient`；应用自带 OpenAPI 文档 `/docs`（Swagger UI）与 `/redoc`，全部端点带中文 `summary`。前端接口清单与数据流见 `docs/frontend-api-decisions.md`。

## 运行要求

- Python 3.12.16 与 [uv](https://docs.astral.sh/uv/)（包管理与虚拟环境）。
- 服务主机需安装 Git：PR 评审基于本地无 blob 检出计算 diff，热更新切换基于 `git worktree`。
- SQLite（默认）或任何 SQLAlchemy 支持的数据库；`tree-sitter-language-pack` 固定在 0.x 线（1.x 起运行时下载语法包，离线环境不可用）。

## 配置：`backend/.env`

```sh
cp .env-template .env   # 然后填写以下变量；.env 不提交 Git
```

应用启动时由 `load_settings()`（`src/code_review/core/env.py`）读取 `backend/.env`。必填四项缺失会直接抛 `SettingsLoadError`：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `LLM_BASE_URL` | 是 | OpenAI 兼容接口地址（含 `/v1`） |
| `LLM_API_KEY` | 是 | 模型服务密钥 |
| `LLM_MODEL_NAME` | 是 | 模型名（如 `deepseek-ai/DeepSeek-V4.1-Flash-1017`） |
| `LOW_SEVERITY_GREEN_LIMIT` | 是 | low 问题数量超过该值不给 green 结论 |
| `DATABASE_URL` | 否 | 默认 `sqlite+aiosqlite:///runtime/sqlite/review.db` |
| `REPO_CREDENTIAL_KEY` | 建议 | Fernet 密钥：仓库凭证与 Webhook secret 的加密落库；不配置则无法保存仓库凭证/启用 Webhook（生成方式见下） |
| `GITHUB_TOKEN` | 否 | 提升 GitHub API 限额，私库必需 |
| `MAX_UPLOAD_BYTES` | 否 | 上传评审的单文件字节上限，默认 512000 |
| `HOT_RELOAD_LIMIT` | 否 | 运行中热更新次数上限，默认 2 |
| `SCHEDULE_TICK_SECONDS` | 否 | 定时评审调度 tick 间隔，默认 30 |
| `EMBEDDING_MODEL_NAME` / `EMBEDDING_DEVICE` / `QDRANT_URL` / `QDRANT_API_KEY` | 否 | 规范语义检索（不配 Qdrant 则该能力停用） |
| `SMTP_*` / `AUTH_CODE_*` / `SESSION_TTL_SECONDS` | 否 | 见下节"邮箱验证码" |

`REPO_CREDENTIAL_KEY` 生成：`uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`。

### 邮箱验证码配置（注册 / 重置密码）

验证码流程：前端调 `POST /api/auth/codes`（`email` + `purpose: register|reset`）→ 后端生成 **6 位数字验证码**（哈希落库，10 分钟有效、60 秒内不可重发、最多 5 次尝试，均可通过 `AUTH_CODE_*` 变量调整）→ 经 `MailSender` 发送。`purpose=register` 总是发送；`purpose=reset` 只对已注册邮箱发送。

发送实现按 `SMTP_HOST` 是否配置自动二选一（`src/code_review/auth/mail.py` 的 `build_mail_sender`）：

**1. 未配置（默认，开发模式）→ `LoggingMailSender`：验证码不外发**，以 warning 日志事件 `mail_code_not_sent_smtp_unconfigured` 输出，含 `email / purpose / code` 明文。开发时从日志取码即可：`uv run uvicorn ...` 的终端输出，或 JSON 行日志（如配置了日志文件）。`scripts/review_pr.py` 等脚本会把日志写入 `runtime/logs/backend.jsonl`。

**2. 已配置 → `SmtpMailSender`**：`aiosmtplib` 发送，**STARTTLS**（`start_tls=True`），因此端口必须使用支持 STARTTLS 的 587（默认），**不要用 465**（隐式 SSL，当前实现不适用）。邮件主题为"代码评审系统验证码（注册/重置密码）"，正文含验证码与 10 分钟有效期提示。

`backend/.env` 示例（以 QQ 邮箱 SMTP 为例；163、Gmail 等同理）：

```sh
SMTP_HOST=smtp.qq.com
SMTP_PORT=587
SMTP_USERNAME=your-account@qq.com   # 登录名必须是完整邮箱地址，不是 QQ 号/账号别名（实测别名会被服务器直接断连）
SMTP_PASSWORD=你的SMTP授权码     # 邮箱设置里开启 SMTP 服务后生成的授权码（QQ 为 16 位字母数字），不是登录密码
SMTP_FROM=your-account@qq.com    # 发件人地址，与 SMTP_USERNAME 一致
AUTH_CODE_TTL_SECONDS=600        # 验证码有效期（秒），邮件文案同步写"10 分钟"
AUTH_CODE_RESEND_SECONDS=60      # 两次发码的最小间隔
AUTH_CODE_MAX_ATTEMPTS=5         # 单个验证码最大尝试次数
SESSION_TTL_SECONDS=1209600      # 登录会话时长（默认 14 天）
```

测试不依赖 SMTP：`create_app(mail=...)` 支持注入替身实现（测试里的 `FakeMail`），不影响生产行为。

## 数据库迁移

应用启动**不会**自动迁移，需手动执行 Alembic。两个注意点（已实测）：

- Alembic 以同步引擎运行，**迁移 URL 不能带 `+aiosqlite`**（会报 `MissingGreenlet`）：应用用的 `DATABASE_URL=sqlite+aiosqlite:///...`，迁移用 `ALEMBIC_DATABASE_URL=sqlite:///...`（驱动写法不同，指向同一文件）；
- SQLite 的父目录需提前存在（sqlite 不会自动创建）；Alembic 不读取 `.env`，URL 必须显式传。

```sh
mkdir -p runtime/sqlite
ALEMBIC_DATABASE_URL="sqlite:///./runtime/sqlite/review.db" uv run alembic upgrade head
```

迁移链当前为 0001–0009，空库可直接 `upgrade head`（`alembic current` 应显示 `0009 (head)`）。

## 本地运行

```sh
uv sync --frozen --all-groups                          # 安装依赖（editable 安装本包）
mkdir -p runtime/sqlite
ALEMBIC_DATABASE_URL="sqlite:///./runtime/sqlite/review.db" uv run alembic upgrade head   # 建表
uv run uvicorn code_review.api.app:build_app --factory --host 127.0.0.1 --port 8000
```

- Swagger：`http://localhost:8000/docs`；前端联调见 `../frontend/README.md`（Vite 将 `/api` 代理到本服务）。
- 开发模式（`SMTP_HOST` 未配置）注册用户：前端发码后从日志取 6 位验证码完成注册。
- 日志：JSON 行（structlog），脚本入口写入 `runtime/logs/`；uvicorn 模式输出到 stdout。

## 测试与质量门禁

```sh
uv run pytest -q            # 266 passed（2026-12-21 基线）
uv run ruff check .
uv run mypy .               # strict
```

测试中的 git 操作使用隔离环境（`GIT_CONFIG_GLOBAL=/dev/null`、受限 PATH、`file://` 远端注入），不触网。

## 生产部署

```sh
uv sync --frozen --all-groups
ALEMBIC_DATABASE_URL="<生产库 URL>" uv run alembic upgrade head
uv run uvicorn code_review.api.app:build_app --factory --host 0.0.0.0 --port 8000
```

- **必须单进程（`--workers 1`）**：热更新会话（`HotReloadRegistry`）、定时评审调度循环均驻留在应用 lifespan 与进程内存（见下方"已知局限"），多 worker 会互相看不到状态。
- 反向代理（nginx/Caddy）需转发 `/api/*` 到本服务；SSE 事件流（`/api/reviews/{id}/events`）需关闭代理缓冲（nginx：`proxy_buffering off;`），否则进度事件会被攒包延迟。
- 上传走 multipart：`client_max_body_size` 不小于 `MAX_UPLOAD_BYTES`（默认 512 KB）。
- Webhook 回调地址必须是 GitHub 可访问的公网 origin（`/api/webhooks/github/{project_id}`）；`REPO_CREDENTIAL_KEY` 与 `.env` 密钥不进 Git。
- 详见前端 README 的"生产部署"节（SPA 静态资源 + history fallback 的配套配置）。

## 验收入口

1. 按上文配置 `.env`（模型四项必填）。
2. 完整评审链路（PR 元数据 → 本地检出 → 四 Agent → 仲裁 → 报告；日志含每次模型调用思维链与工具结果）：

```sh
uv run python scripts/review_pr.py \
    --pr https://github.com/owner/repo/pull/1 \
    --output runtime/exports/milestone-1.md
```

3. 热更新真实模型验收（验收 16/17；本地双 head 仓库 + 通知注入 + 重跑取证）：

```sh
uv run python scripts/accept_hot_reload.py --output runtime/exports/hot-reload-acceptance.md
```

退出码 0 表示链路完整；报告含任务信息、覆盖范围、最终问题、仲裁记录与综合结论。

## IDE（PyCharm）

打开 `backend/` 目录后，将解释器设置为 `backend/.venv/bin/python`（Settings → Project → Python Interpreter）。项目以 editable 方式安装，import 会直接解析到 `backend/src/` 源文件；如个别提示仍未刷新，可执行 File → Invalidate Caches。也可以将 `src` 标记为 Sources Root（该配置仅存在于本机 `.idea/`，不进 Git）。

## 说明

- 数据库迁移通过 Alembic 管理（`alembic.ini` + `migrations/`）。
- 定时评审（任务 12）与 GitHub Webhook（任务 13）已实现：计划与投递记录的 API、`ScheduleRunner.tick` 到期处置（`created/skipped_unchanged/skipped_running/baseline_error`）、Webhook 验签与只追加投递簿记、运行中任务的热更新（fetch/switch 分离、per-agent worktree、轮末驻留检查点、验收新鲜度检查、单槽合并、上限溢出补建；架构重设计决议见 `docs/tasks-12-13-decisions.md`"热更新架构重设计决议"节，完整方案与验收记录见 `docs/hot-reload-redesign.md`）。
- **热更新状态为单进程内存态（已知局限）**：pending head、代次、reload 日志与驻留状态均不落库；进程重启后运行中任务按恢复语义标记为 `RUNNING → FAILED`，未消费的变更不会自动补建（下一次同 head 的 Webhook 投递会经完成比较重新建任务）。此局限需在论文"局限"一节如实说明（TODO-4）；待处理 head 落库以便重启后补建的方案仍在评估中（跟踪于 `docs/deferred-items.md`，唯一待办记录文档）。
