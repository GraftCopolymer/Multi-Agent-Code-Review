# 前端项目指南

本目录是多 Agent 代码评审系统的 React 前端，使用 Vite、React、TypeScript 和 pnpm。前端面向开发者展示代码片段或 Git Diff、四类 Agent 的原始意见、汇总仲裁过程、最终 Markdown 报告及实验图表，并通过 HTTP API 和 SSE 与后端通信。

主要依赖包括 Ant Design、Monaco Editor、TanStack Query、React Router、react-markdown、remark-gfm、Streamdown、eventsource-parser 和 ECharts。TanStack Query 管理服务端状态，eventsource-parser 解析评审进度和报告增量的 SSE 消息。简单的组件内状态使用 React 原生状态，跨页面状态确有需要时可引入 Zustand。

依赖清单位于 `package.json`，锁文件为 `pnpm-lock.yaml`。常用命令：`pnpm dev`、`pnpm test`、`pnpm lint`、`pnpm build`。`pnpm lint` 同时运行 ESLint 和 TypeScript 类型检查。每次判定一个需求完成，或完成用户反馈的 Bug 修复、微调修改时，必须运行一次 `pnpm lint`，确认没有类型或语法错误。新增或修改界面时应同时维护对应测试，并遵守上级 `../AGENT.md` 的代码与注释规则。
