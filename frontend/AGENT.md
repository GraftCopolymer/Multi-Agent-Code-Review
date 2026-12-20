# 前端项目指南

本目录是多 Agent 代码评审系统的 React 前端，使用 Vite、React、TypeScript 和 pnpm。前端面向开发者展示代码片段或 Git Diff、四类 Agent 的原始意见、汇总仲裁过程、最终 Markdown 报告及实验图表，并通过 HTTP API 和 SSE 与后端通信。

## 界面设计基线（2026-12-20 决策）

界面设计**不参考** `code-review-demo/` 交互原型：该原型服务于开题演示，其信息架构与视觉风格不作为正式前端蓝本。正式设计依据为：

1. `代码审查系统用例文档.md`——角色、权限与业务流程；
2. `docs/毕设开发指导文档.md`——功能需求与数据需求；
3. `code/backend/docs/frontend-api-decisions.md`——已定稿的后端 API 面与前端数据流。

`code-review-demo/` 仅作历史原型留存，不再同步维护。设计定稿后的正式设计文档放 `docs/superpowers/specs/`（仓库根 `docs/` 下）。

## 视觉设计规范

UI 视觉风格（"审计案卷"：亮/暗双主题 token、组件词汇、动效与文案原则）见 `docs/ui-design.md`——实现界面时是唯一视觉依据；主题三态（浅色 / 深色 / 跟随系统）经 AntD `theme.algorithm` 切换。导航结构为可折叠侧边栏（主页 / 项目 / 评审任务 / 快速评审）+ 右侧内容区 + 页面左上角面包屑，所有页面、对话框、抽屉与筛选状态均可经 URL 直达。

主要依赖包括 Ant Design、Monaco Editor、TanStack Query、React Router、react-markdown、remark-gfm、Streamdown、eventsource-parser 和 ECharts。TanStack Query 管理服务端状态，eventsource-parser 解析评审进度和报告增量的 SSE 消息。简单的组件内状态使用 React 原生状态，跨页面状态确有需要时可引入 Zustand。

依赖清单位于 `package.json`，锁文件为 `pnpm-lock.yaml`。常用命令：`pnpm dev`、`pnpm test`、`pnpm lint`、`pnpm build`。`pnpm lint` 同时运行 ESLint 和 TypeScript 类型检查。每次判定一个需求完成，或完成用户反馈的 Bug 修复、微调修改时，必须运行一次 `pnpm lint`，确认没有类型或语法错误。新增或修改界面时应同时维护对应测试，并遵守上级 `../AGENT.md` 的代码与注释规则。
