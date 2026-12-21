# 多 Agent 代码评审系统前端

前端工程使用 React、TypeScript、Vite 和 pnpm，覆盖账户登录、项目与角色权限、仓库和规范配置、评审任务、实时执行与可追溯报告。正式界面的视觉与交互依据见 `docs/ui-design.md`。

- Ant Design 和 React Router 用于应用壳与 URL 驱动的页面、筛选、对话框及抽屉。
- Monaco Editor 展示文件快照、变更行与本次评审实际使用的 diff。
- TanStack Query 管理服务端数据，eventsource-parser 解析经过 Bearer 鉴权的 SSE 进度流。
- 报告页展示最终问题、原始意见和仲裁依据，支持下载后端生成的 Markdown。

## 本地命令

使用 Node.js 22.24+ 或受支持的 24.x、pnpm 11.25+（可通过 Corepack）。较早的 Node 22.14 缺少当前 jsdom/undici 所需的 Zstandard API，无法运行测试。

```sh
pnpm install --frozen-lockfile
pnpm dev
pnpm test
pnpm lint
pnpm build
```

`pnpm lint` 同时执行 ESLint 和 TypeScript；`pnpm build` 执行类型检查与生产打包。

## 与后端联调

在 `code/backend/` 按后端 README 配置 `.env`（模型、邮件验证码、凭证密钥等，不提交任何密钥），然后运行：

```sh
uv sync
uv run alembic upgrade head
uv run uvicorn code_review.api.app:build_app --factory --host 127.0.0.1 --port 8000
```

另开终端，在 `code/frontend/` 运行 `pnpm dev`。Vite 将 `/api` 请求（包括上传、下载及 SSE）代理至 `http://localhost:8000`，后端 Swagger 位于 `http://localhost:8000/docs`。浏览器使用 Vite 输出的本地地址访问界面，不要直接打开 `dist/index.html`。

生产部署须将 `/api` 转发到后端，并为非 API 路径配置 SPA history fallback 到 `index.html`，使项目、结果及邀请 URL 可以直接访问。Webhooks 的回调地址必须使用能由 GitHub 访问的部署 origin。
