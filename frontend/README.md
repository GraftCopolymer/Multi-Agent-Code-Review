# 多 Agent 代码评审系统前端

前端工程使用 React、TypeScript、Vite 和 pnpm。系统界面覆盖项目与权限、仓库管理、评审任务及报告查看。当前工程包含应用入口和依赖配置，业务页面按开发计划实现。

- Ant Design 和 React Router 用于界面组件与路由。Monaco Editor 用于代码和 Git Diff 查看。
- TanStack Query 管理服务端数据。eventsource-parser 读取后端的评审进度和报告增量。
- react-markdown 与 remark-gfm 渲染完整报告，Streamdown 渲染增量内容。

## 本地命令

```sh
pnpm install
pnpm dev
pnpm test
pnpm lint
pnpm build
```
