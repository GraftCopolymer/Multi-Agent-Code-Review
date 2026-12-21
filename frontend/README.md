# 多 Agent 代码评审系统前端

前端工程使用 React、TypeScript、Vite 和 pnpm，覆盖账户登录、项目与角色权限、仓库和规范配置、评审任务、实时执行与可追溯报告。正式界面的视觉与交互依据见 `docs/ui-design.md`。

- Ant Design 和 React Router 用于应用壳与 URL 驱动的页面、筛选、对话框及抽屉。
- Monaco Editor 展示文件快照、变更行与本次评审实际使用的 diff（本地打包 worker，`src/features/reviews/monaco.ts`）。
- TanStack Query 管理服务端数据，eventsource-parser 解析经过 Bearer 鉴权的 SSE 进度流。
- 报告页展示最终问题、原始意见和仲裁依据，支持下载后端生成的 Markdown。

## 运行要求

- Node.js **22.24+** 或受支持的 24.x、pnpm 11.25+（可通过 Corepack）。较早的 Node 22.14 缺少当前 jsdom/undici 所需的 Zstandard API，**无法运行测试**（报 `Cannot read properties of undefined (reading 'bind')` 即此原因）。使用 nvm 时：

```sh
nvm use 22.24.0
corepack pnpm --version
```

## 本地命令

```sh
corepack pnpm install --frozen-lockfile
corepack pnpm dev          # 开发服务器（/api 代理到 localhost:8000）
corepack pnpm test         # 26 文件 / 114 项（2026-12-21 基线）
corepack pnpm lint         # ESLint + tsc -b
corepack pnpm build        # tsc -b && vite build（输出 dist/）
```

## 与后端联调

1. 在 `code/backend/` 按后端 README 配置 `.env`（模型、邮箱验证码 SMTP、凭证密钥等，不提交任何密钥），然后：

```sh
uv sync --frozen --all-groups
mkdir -p runtime/sqlite
# 迁移 URL 用同步驱动（无 +aiosqlite），与 DATABASE_URL 指向同一文件
ALEMBIC_DATABASE_URL="sqlite:///./runtime/sqlite/review.db" uv run alembic upgrade head
uv run uvicorn code_review.api.app:build_app --factory --host 127.0.0.1 --port 8000
```

（注意：`alembic upgrade head` 需要显式 `ALEMBIC_DATABASE_URL`，Alembic 不读取 `.env`；且必须用同步驱动写法 `sqlite:///...`——带 `+aiosqlite` 会报 `MissingGreenlet`。）

2. 另开终端，在 `code/frontend/` 运行 `corepack pnpm dev`。Vite 将 `/api` 请求（包括上传、下载及 SSE）代理至 `http://localhost:8000`（`vite.config.ts` 的 `server.proxy`），后端 Swagger 位于 `http://localhost:8000/docs`。浏览器使用 Vite 输出的本地地址访问界面，不要直接打开 `dist/index.html`。

3. **验证码（开发模式）**：`SMTP_HOST` 未配置时后端不真正发信，验证码以后端日志 warning 事件 `mail_code_not_sent_smtp_unconfigured` 输出（含 6 位 code）。配置真实 SMTP 后（如 QQ 邮箱 587 端口 + 授权码），验证码直接进入邮箱——详见后端 README"邮箱验证码配置"节。

## 页面与路由

左侧可折叠侧边栏：主页（最近评审聚合流，时间/状态/结论筛选）、项目（列表 + 项目页 tab：任务历史/发起评审/设置六区块）、评审任务（全量任务库）、快速评审（发起 + 个人历史一页流）。所有页面、对话框、抽屉与筛选条件均进 URL（可分享），404 兜底路由兜住未知路径；`/join?token=` 为邀请兑换落地路由（未登录保留 token，认证后自动兑换进项目页）。

## 生产构建与部署

```sh
corepack pnpm build       # 产物 dist/
```

`dist/` 是纯静态资源，由 nginx（或同类）伺服，并把 `/api` 反向代理到后端 uvicorn（默认 8000 端口）。nginx 参考配置：

```nginx
server {
    listen 80;
    server_name your-domain.example.com;

    root /srv/app/dist;
    index index.html;

    # SPA history fallback：非 API 路径全部回落 index.html，
    # 保证 /projects/...、/reviews/...、/join?token=... 可直达
    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

        # SSE 进度流（/api/reviews/{id}/events）必须关闭缓冲，否则事件被攒包延迟
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
    }
}
```

要点：

- **SPA history fallback** 必须配置：项目、结果、邀请等 URL 需可直接访问。
- **SSE 不缓冲**：`proxy_buffering off`（或仅对 `location /api/reviews/` 单独设置）；`proxy_read_timeout` 需大于评审时长。
- **上传体积**：评审输入 multipart 上传，`client_max_body_size` 不小于后端 `MAX_UPLOAD_BYTES`（默认 512 KB）。
- **Webhook 回调**：GitHub 只能回调公网可达的部署 origin（`/api/webhooks/github/{project_id}`），本地开发收不到真实 Webhook。
- **单进程后端**：热更新会话与定时调度驻留在后端进程内存，后端必须单 worker 部署（见后端 README"生产部署"）。

## 说明

- `pnpm lint` 同时执行 ESLint 和 TypeScript；`pnpm build` 执行类型检查与生产打包。
- 遗留优化项（构建 chunk 拆分、视觉/响应式人工走查、报告流式渲染）见 `code/docs/deferred-items.md` 前端节。
