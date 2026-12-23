# 执行页 Agent 过程流式——验收记录（2026-12-23）

> 功能：模型层真流式（一行一 SSE 事件）+ Agent 过程卡片/对话框 + 仲裁事件链路。
> 实现分五阶段 TDD 合入 main（`251e9ae` 模型层 / `04f9e7d` Agent 钩子与仲裁事件 / `6017aa7` SSE wire / `8d4759c` 前端卡片与对话框 / `a8fb6b8` 历史模式不跳转）；设计定稿与决策记录见 git 历史中 `docs/deferred-items.md` 的同名专节（main `79374a2`，完成后按"完成即删条目"约定移除）。

## 探针结论（ModelScope DeepSeek-V4.1-Flash）

- `stream=True` 增量 ✅；`reasoning_content` 以独立 delta 交付 ✅；`stream_options.include_usage` ✅（usage 在末 chunk，choices 为空）。
- 工具调用走标准 `delta.tool_calls` 增量（按 index 聚合）；非工具 chunk 的 `delta.function_calls` 恒为空列表，属噪声。

## 真实模型验收

### 快速评审（片段：SQL 注入 + 除零）

全程 26.6s，证据 `backend/runtime/logs/agent-stream-acceptance.jsonl`：

- `agent_thinking_line` 57 条（首条 1.8s）、`agent_output_line` 9 条；
- `arbitration_started` 1 条（14.8s）+ 仲裁 `agent_tool_call`（submit_arbitration，arguments JSON 完整：4 意见合并、除零定级 high）；
- `agent_finished` 5 条（四评审 Agent + 仲裁），终态 `completed`；
- 评审质量旁证：注入与除零均被正确定级（critical/high）。

### 项目评审（pallets/flask#5918，repository 级）

全程 270.6s，结论 `red`（6 条最终意见），证据 `backend/runtime/logs/agent-stream-acceptance-pr.jsonl`：

- `agent_thinking_line` 2263 条、`agent_output_line` 16 条（最终 JSON）；
- `agent_tool_call` 40 条（search_text / read_lines，覆盖各 Agent 多轮）；
- 仲裁 8 条裁决（merge/keep），`agent_finished(arbitration)` 如实上报。

## 浏览器核对（agent-browser，qa@example.com）

- 运行中页面：纵向行卡实时渲染（徽标 `评审中 · R2/R3`、`已调用工具` 前缀 + 工具 chip 横向排布、最新 chip 高亮）；截图见本轮验收截图。
- 点开卡片：对话框内思考默认折叠（行数随流式增长 143→172 行）、展开后为真实模型推理；工具行 `search_text · 文本搜索` 中文标注，展开显示 arguments JSON。
- 完成后 live 模式 1.5s 自动跳报告页（浏览器 URL 验证）；重新打开执行页进入**历史模式**——不再跳转，完整回放（已完成 · 3/4/2/5 条意见 + 已完成 · 8 条裁决），"打开报告"按钮手动跳转。

## 环境注记

- `backend/.env` 生成并写入 `REPO_CREDENTIAL_KEY`（Fernet，仓库凭证加密此前为空，仓库配置功能依赖）。
- 观察到：`~/.gitconfig` 配置 `http(s).proxy=127.0.0.1:7897`（Clash），代理应用关闭时后端 `git fetch` 会连接失败。本次验收的后端进程以 `GIT_CONFIG_COUNT` 覆盖 github.com 直连启动；用户日常使用需保证代理开启或自行调整全局配置。

## 结构化意见 Row（2026-12-23 追加，main `03ae53b`/`44b2645`）

用户反馈：评审 Agent 最终 JSON 为紧凑单行，行粒度流式导致"长时间空白 + 一次性怼出 JSON"。定稿方案 C：

- 后端：output 发射从"仅换行"放宽为**换行 / 字符串感知的 JSON 结构收口（`}`/`]`）/ 240 字符兜底**三重切分，分块保留原字符（零损重组）；thinking 仍按行；SSE 事件契约不变。
- 前端：`findingStream.ts` 增量括号扫描（字符串/转义感知、散文前后缀容错、非法对象跳过），意见对象收口即渲染——**意见按模型生成顺序逐条出现**；卡片尾部紧凑 Row（[严重程度] 路径:行 · 描述 + 生成中游标），对话框完整意见卡（severity/kind/置信度/路径/描述/建议/触发/影响/证据 chip），原始 JSON 以折叠"查看原始输出"保留；非 JSON 输出回落原文展示。

真实验证（快速评审片段：转账函数多缺陷）：16 个卡片 Row、严重度徽标 CRITICAL/HIGH/MEDIUM/LOW 正确；对话框 4 张意见卡（kind/置信度 0.98/建议/触发/影响/证据 chip）+ 思考折叠（60 行）+ 原文折叠；仲裁散文输出正确回落原文。测试：后端 288 passed（+3 分块用例）、前端 142 passed（+8 解析用例 + 组件用例更新）。

## 门禁

- 后端 288 passed + ruff + mypy strict 全绿（新增模型流式 12 项、Agent 钩子 6 项、SSE wire 1 项）。
- 前端 142 passed + eslint + tsc + build 全绿（新增派生逻辑 5 项、解析器 8 项、卡片/对话框组件 6 项、执行页历史模式 2 项）。
- 补充修复（main `2619cae`）：`ArbitrationOutcome` 增 `tool_events` 并随 `ReviewResult.tool_events` 落库（规划内的顺带修复项，验收时补齐）；对话框对无 reasoning 调用隐藏思考块。
- 热更新重跑语义（作废轮次行如实流出、`agent_finished` 仅验收后发出）由 `tests/review/test_hot_reload.py` 与 `tests/api/test_events_wire.py` 锁定，本轮未做真实 webhook 热更新现场抽查。
