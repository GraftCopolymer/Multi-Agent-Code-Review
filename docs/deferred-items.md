# 遗留项清单

> 汇总当前项目中尚未处理的待办与已知偏差，按后端 / 前端分类。各项注明来源与影响；处理前先核对对应文档或代码是否已变化。创建于 2026-12-21（前端实现计划合入 main `6550468` 之后）。

## 后端

### 热更新风险待办 TODO-1–4（进入实验阶段前必须处理）

来源：`backend/docs/tasks-12-13-decisions.md` "风险与待办"节（R1–R4）。

| # | 待办 | 说明 |
| --- | --- | --- |
| TODO-1 | 热更新接触面专门代码评审 | 核对 `BaseAgent` 工具循环、仲裁状态机、证据锚点校验、worker 终态控制与任务 9/10 锁定契约（终态 CAS、迟到写入拒绝、`failures` 语义、SSE 终态事件）一致 |
| TODO-2 | 量化热更新 Token/延迟增量 | 用真实模型测量单次热更新成本；评估是否压缩更早阶段的工具回包 |
| TODO-3 | 真实模型验证热更新重查行为 | 确认通知模板下模型确实按新锚点重新取证，而非原样重交旧意见 |
| TODO-4 | 热更新状态持久化评估 | 单进程内存态、重启即丢（恢复为 `RUNNING → FAILED`）；在 README 与论文"局限"中写明，评估待处理 head 是否落库以便重启后补建 |

### 热更新 `agent_finished` 事件时序

来源：2026-12-20 后端补充审计（未修复）。

- 现状：`agents.py` 的 `on_agent_done` 回调在结果被 `ReloadSession` 验收**之前**触发；被作废的重跑会先发出一次临时 `agent_finished`，SSE 客户端可能看到重复/临时完成事件（聚合接口按 Agent 名去重不受影响）。
- 待办：将回调移到结果验收之后，或为重跑事件加代次标记；补一条热更新场景下 SSE 事件序列的测试。

### 缺少 SSE 字节流级测试

来源：同上审计。

- 现状：`api/events.py` 的 `stream_events` 只被落库层测试间接覆盖，没有测试真实消费 `/api/reviews/{id}/events` 的 SSE 文本流（前端已按真实 envelope `{event, payload}` 对齐）。
- 待办：补一条 httpx 流式读取的 wire-level 测试，锁定 `id/event/data` 格式与终态后关闭行为。

### 聚合接口与规范的小幅偏差

来源：同上审计（当前实现可用，属规范措辞差异，按需处理）。

- `GET /api/tasks` 的 `ProgressInfo` 只有 `done/total`，无百分比字段（前端自行计算）；规范中"报告链接"由前端用 `task_id` 拼接实现。
- `GET /api/quick-reviews` 缺 `progress` 与报告跳转字段（前端以 `progress=null` 适配，报告走任务页）。
- `GET /api/projects` 用固定多条批量查询而非规范的"单次联查"（已避免 N+1，性能达标）。
- `projects/service.py` `list_for_user` 在 `async with` 块结束后继续使用 `session` 变量执行后续查询，依赖 SQLAlchemy 会话复用，写法脆弱，建议重构为同一会话上下文内完成。

### 评审判定阈值待细化

来源：根目录 `AGENT.md` 第 2 节。

- 仅有 Low 问题时的数量阈值和超出后的判定（GREEN vs YELLOW）未定案，影响 `conclusion.verdict` 逻辑与实验指标口径。

### 实验任务 14–15 未开始

来源：根目录 `AGENT.md`、开发计划。

- AACR-Bench 接入、三组对照（A/B/C）与消融实验、指标与图表产出；依赖 TODO-1–4 先行。

### 已核实不算遗留

- `backend/docs/local-diff.md` "待办"节的超长 diff 输入预算：已实现（`truncate_diff` 接入 worker，`ReviewResult.input_budget/input_truncated/input_ratio` 与报告截断标注齐备），该节描述已过时。

## 前端

### 构建体积优化

来源：前端实现计划最终审查（deferred minor，2026-12-21）。

- `pnpm build` 有 >500 kB chunk 警告；`index` 主 chunk 约 1.1 MB（gzip 366 kB）。Monaco/editor 已独立懒加载 chunk，进一步拆分（如按路由 `dynamic import`、AntD 按需）为可选优化项。

### 视觉与响应式人工验收

来源：同上。

- "审计案卷"双主题的视觉保真度与桌面优先的响应式降级未做人工走查；`code-review-demo` 的自动化验收不覆盖正式界面。
- 建议时机：后端联调环境跑通端到端评审后，按 `frontend/docs/ui-design.md` 逐页核对。

### 报告增量未流式渲染

来源：本轮实现核对。

- 现状：`report_chunk` SSE 事件仅用于执行页阶段时间线；报告正文通过结果页接口与 Markdown 下载呈现，`streamdown`/`react-markdown`（已在依赖中）未用于执行页实时渲染。
- 待办：如需"执行中实时预览报告"，用 Streamdown 消费 `report_chunk` 增量；当前下载口径已满足验收，属可选增强。

### 计划文档勾选未更新

来源：本轮执行记录。

- `docs/superpowers/plans/2026-12-20-frontend.md`（工作区根 docs/，不在 git 仓库内）的任务复选框未随实现勾选；完成记录以执行台账与 git 历史为准，如需可手动补勾。

## 运行环境备忘

- 前端测试/构建需 Node 22.24+（22.14 缺 `zlib.createZstdDecompress`，jsdom/undici 启动失败）；命令 `nvm use 22.24.0 && corepack pnpm …`。已在 `frontend/README.md` 说明。
