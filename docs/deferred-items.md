# 遗留项清单（唯一待办记录文档）

> **本文档是整个项目唯一的待办记录文档**（约定见根目录 `AGENT.md`"待办与遗留项管理"节）：尚未处理的待办、已知偏差与开放评估项只登记在这里，其他文档不再维护待办清单。接手任何开发任务前先通读本文档；产生新待办时追加到对应分类并注明来源，完成后**直接删除该条目**（完成事实以 git 历史与相关验收/决策文档为准）。
>
> 创建于 2026-12-21（前端实现计划合入 main `6550468` 之后）；2026-12-23 起作为唯一待办源，已实施的热更新重设计方案全文迁至 `backend/docs/hot-reload-redesign.md`。

## 主线（论文必需）

### 实验任务 14–15 未开始

来源：`docs/superpowers/plans/2026-12-12-backend-development.md` 任务 14、15（复选框未勾）。

- 任务 14：AACR-Bench 接入 + 指标计算（精确率/召回率按 TP 一对一匹配、误报率/漏检率、重复意见率、矛盾建议仲裁前后计数；匹配规则与官方评估规则的对应关系写入报告）。
- 任务 15：三组对照（A 单 Agent 覆盖四类 / B 四 Agent 分工 + 必要整理 / C = B + 完整仲裁）+ 消融（逐项关闭四类 Agent、Tree-sitter、语义去重、冲突仲裁）+ 指标与图表产出；同一组三个随机种子，manifest 保留配置/原始意见/仲裁记录/Token/延迟。
- 前置依赖已全部就绪：热更新架构重设计验收 17/17（见"已闭环记录"）。
- 建议先定案下方"评审判定阈值"再跑实验（影响 `conclusion.verdict` 口径与指标）。
- **当前插入任务**：执行页 Agent 过程流式展示（设计已定稿，见下方专节）。

## 后端

### 评审判定阈值待细化（实验前定案）

来源：工作区根 `AGENT.md` 第 2 节。

- 仅有 Low 问题时的数量阈值和超出后的判定（GREEN vs YELLOW）未定案，影响 `conclusion.verdict` 逻辑与实验指标口径。

### 评审引擎召回问题（评审质量观察）

来源：`frontend/docs/ui-issue-list.md` 附注（2026-12-21 dogfood）。

- dogfood 提交的片段含明显 SQL 注入与除零 bug，评审结论为 **GREEN"无需处理"**（0 findings，diff 上下文等级）。属评审引擎召回/上下文等级问题，削弱用户对产品的信任；建议随实验任务 14–15 或评审质量专项一并排查。

### `GET /api/projects` 用固定多条批量查询而非规范的"单次联查"

来源：2026-12-20 前端 API 审计；规范 = `backend/docs/frontend-api-decisions.md`。已核实（2026-12-23）：

- `list_for_user` 的 4 条查询（项目+角色 join / 规范指针 / 任务计数 / 最近判定）均为按项目 id 集合的批量 `IN` 查询，查询次数恒为 4、与项目数无关，N+1 已避免，性能等价。
- 真正的缺陷（3 条查询写在会话上下文块外）已于 2026-12-23 重构修复（见"已闭环记录"）。
- **结论：属规范措辞差异而非缺陷，建议保留现状**；仅当出现对往返延迟敏感的新消费方时再考虑合并为单条联查。

### 待处理 head 落库评估（TODO-4 尾项）

- 热更新状态为单进程内存态（局限已写入 `backend/README.md`"说明"节）；"待处理 head 落库以便重启后补建"的方案仍在评估中，实验阶段前决定做或不做。

## 前端

### 构建体积优化

来源：前端实现计划最终审查（deferred minor，2026-12-21）。

- `pnpm build` 有 >500 kB chunk 警告；`index` 主 chunk 约 1.1 MB（gzip 366 kB）。Monaco/editor 已独立懒加载 chunk，进一步拆分（按路由 `dynamic import`、AntD 按需）为可选优化项。

### 报告增量未流式渲染（可选增强）

来源：2026-12-21 实现核对。

- `report_chunk` SSE 事件仅用于执行页阶段时间线；如需"执行中实时预览报告"，用依赖中已有的 Streamdown 消费增量。当前下载口径已满足验收。

### 逐页人工走查（可选，低优）

- UI 全量重写（2026-12-22，main `43b6f37`）后已做双主题 × 主页/项目/任务/结果/设置/登录 + 375px 浏览器回归与 WCAG AA 对比度抽测；如需收尾，可按 `frontend/docs/ui-design.md` §11 做一次最终逐页走查（补发起评审/执行页/快速评审）。

## 执行页 Agent 过程流式展示（全栈；2026-12-23 设计定稿，待实施）

> 本节即唯一落地依据。目标：执行页的 Agent 卡片从"只显示完成状态"升级为**可观察的过程视图**——卡片实时滚动模型输出尾部与工具调用，点开对话框看完整过程（思考默认折叠、输出流、工具调用参数可展开）；仲裁 Agent 获得卡片与事件链路。UI 形态经可视化样张两轮确认（样张文件 `.superpowers/brainstorm/85406-1797999619/content/agent-cards-mockup.html`，工作区本地不入库；其行为注记与本节决策一致）。

### 现状事实（2026-12-23 调查）

- 模型调用为一次性 complete 非流式（`review/model.py`）；`reasoning_content`（思考）已在该文件解析但只进 structlog 日志即丢弃，不进 `ModelResult`、不进事件、不进数据库。
- `ToolEvent`（agent/round/tool/arguments/status/duration_ms）只在任务终态随 `review_results.payload` 一次性落库；评审过程中无任何事件；**不记录工具结果正文**。
- SSE 共 11 种粗粒度事件，全部持久化于 `review_events` 表；历史回看 = 连接后从 seq 0 全量重放（前端按 seq 去重）；envelope 为 `{event, payload}`，流以终态事件结束。
- **仲裁 Agent 全程零事件**（`agent_finished` 仅覆盖四个评审 Agent）；`ArbitrationAgent.tool_events` 甚至未纳入 `ReviewResult.tool_events`（顺带修复项）。
- 模型 = ModelScope `deepseek-ai/DeepSeek-V4.1-Flash-1017`；其 stream 增量与 reasoning delta、`stream_options.include_usage` 支持性需 Phase 1 实测确认。

### 已定案决策（grill 澄清 2026-12-23，Q1–Q7 全部经用户确认）

| # | 决策 |
| --- | --- |
| Q1 | **真流式**：模型客户端改 `stream=True`，文本增量缓冲到换行即发一条 SSE（一行 = 一事件）；流结束后拼回完整文本，走既有 JSON 校验/去重/仲裁链路，零改动 |
| Q2 | 思考（reasoning_content）**同样逐行实时**流式（独立事件类型）；某次调用模型未返回思考则前端隐藏该块 |
| Q3 | 展示**模型原始输出流**（评审 Agent 最终轮为 JSON 原文逐行出现），不做美化/解析渲染 |
| Q4 | 输出行/思考行/工具调用**全部持久化** `review_events`，历史任务完整重放（存储代价已接受） |
| Q5 | 卡片 = 纵向"Agent 行卡"：状态徽标 + 元信息（轮次/意见数/tokens）+ 输出尾部（最近若干行自动滚动、顶部渐隐）+ 工具 chip 行（"已调用工具"前缀 sticky、横向滑动、自制 3px 细滚动条、hover 淡绿 `--card-bg` 变量）；**仲裁卡常驻第 5 位**，未触发灰置并标注触发条件（原始意见 ≥ 2 且仲裁开启）；整卡点击开对话框 |
| Q6 | 工具调用显示 = 工具名 + 灰色中文标注（read_lines · 文件读取 / locate_symbol · 符号定位 / search_text · 文本搜索 / search_rules · 规范检索 / submit_arbitration · 提交仲裁）；对话框内可展开 **arguments JSON**（模型生成的调用参数）；**不含工具执行结果正文** |
| Q7 | 对话框（AntD Modal）实时追加、关闭再开**状态保留**（页面内存）；历史任务 = 回放后查看完整过程；热更新重跑轮次的输出如实流出并按 round 标注 |

### 目标设计

**新增 SSE 事件**（envelope / 持久化 / 重放机制不变）：

| event | payload | 时机 |
| --- | --- | --- |
| `agent_thinking_line` | `{agent, round, text}` | reasoning_content 每凑满一行 |
| `agent_output_line` | `{agent, round, text}` | content 每凑满一行 |
| `agent_tool_call` | `{agent, round, tool, arguments}` | 工具分派前（arguments 为模型生成的 JSON 字符串，与 ToolEvent.arguments 同源） |
| `arbitration_started` | `{}` | `arbitrate()` 入口 |
| `agent_finished`（agent="arbitration"） | `{agent, status, decisions_count}` | 仲裁产出验收后（复用既有事件名，新增来源；四评审 Agent 行为不变） |

**后端**：

1. 模型客户端（`review/model.py`）：`complete()` 增 keyword-only `on_line: Callable[[LineKind, str], None] | None`（`LineKind = Literal["thinking", "output"]`）。`stream=True` + `stream_options={"include_usage": True}`；文本 delta 缓冲按 `\n` 切行回调，reasoning delta 同理；**首个 chunk 到达前保留 tenacity 重试，流开始后中断不重试直接失败**（避免重复输出）；usage 取自末 chunk 照旧填 `ModelResult`（预算/实验口径不变）；完整文本拼装返回，后续解析校验零改动。
2. Agent 层（`review/agents.py` / `review/arbitration.py`）：`BaseAgent`/`ArbitrationAgent` 增可选构造钩子 `on_model_line(agent, round, kind, text)` 与 `on_tool_call(agent, round, tool, arguments)`，在 run_loop 的模型调用与工具分派处转发；`ArbitrationAgent.tool_events` 纳入 `ReviewResult.tool_events`（修复遗漏）。
3. worker 接线：为任务构造 emitter（`EventStore.append`），注入 `run_agents` 与 `arbitrate`；`arbitrate` 前发 `arbitration_started`，产出验收后发 `agent_finished(agent="arbitration", ...)`。
4. 兼容：`on_line` 与两个钩子全部可选——既有测试的假模型/假 Agent 不强制适配；热更新路径的注入通知、预算刷新、验收新鲜度检查行为不变。

**前端**：

1. `useTaskEvents`：按 agent 累积 `thinkingLines / outputLines / toolCalls / maxRound`，新事件类型并入既有 seq 去重与终态关闭逻辑（零破坏）。
2. `ExecutionPage`：KPI 卡带替换为纵向行卡（mockup 形态）；仲裁卡未触发灰置、收到 `arbitration_started` 后转正常形态；Agent 失败徽标琥珀且已收内容保留；输出尾部自动滚动，`prefers-reduced-motion` 降级为直接显示最新行。工具中文标注映射表与 `AGENT_LABELS` 同模式维护。
3. 过程对话框（AntD Modal，状态提升到页面级避免关开丢失）：思考块**默认折叠**（显示轮次/行数/字符量概要）；输出区实时追加；工具行点击展开 arguments JSON。历史任务打开 = 回放完成后的完整内容。
4. 徽标文案：`评审中 · R{n}/{max}`、`已完成 · N 条意见`、`失败`、`未触发`。

### 实施阶段（TDD，每阶段门禁全绿才提交）

- **Phase 1　模型层流式**：先用假 streaming SDK 响应写失败测试（行缓冲/思考回调/usage 提取/首 chunk 前重试/流中断失败）；**实测 ModelScope `stream=True` + reasoning delta + `include_usage`**（临时探针脚本，结论回写本节）；若模型不支持流式，本节回炉重议（备选伪流式需用户重新决策）。
  - **探针结论（2026-12-23 实测）**：DeepSeek-V4.1-Flash 流式增量 ✅（116 chunks）、`reasoning_content` delta ✅（与 content 分开、独立 chunk 交付）、`include_usage` ✅（usage 在最后一个 chunk，choices 为空）；工具调用走**标准 `delta.tool_calls` 增量**（按 index 聚合 id/name/arguments 拼接），非工具 chunk 的 `delta.function_calls` 恒为空列表属噪声可忽略 → 方案维持真流式，不回炉。
- **Phase 2　Agent/仲裁接线**：钩子转发、`arbitration_started`、`agent_finished(arbitration)`、tool_events 纳入结果；定向测试（四评审 Agent + 仲裁各一）。
- **Phase 3　SSE wire**：新事件持久化与重放断言（扩展 `tests/api/test_events_wire.py`）；终态事件仍最后写入。
- **Phase 4　前端**：`useTaskEvents` 累积 + 行卡重构 + 对话框组件（组件测试：徽标态、尾部滚动、对话框折叠/展开、工具中文标注、历史回放）。
- **Phase 5　门禁与真实验收**：前后端全量 + lint/build；真实模型各跑一次快速评审与项目评审，浏览器核对流式/对话框/仲裁卡；热更新场景抽查重跑轮标注。

### 验收标准（完成后逐条勾选并删除本节条目）

- [ ] 进行中任务的卡片输出尾部逐行实时追加；工具 chip 行含"已调用工具"前缀、可横向滑动（自制细滚动条）
- [ ] 对话框：思考默认折叠可展开；输出完整流；工具调用可展开 arguments JSON；关闭再开状态保留
- [ ] 仲裁卡：未触发灰置并说明条件；触发后与评审 Agent 卡同形态（工具含 submit_arbitration）
- [ ] 历史任务执行页完整重放输出/思考/工具调用
- [ ] 思考缺失的调用对应块隐藏；失败 Agent 徽标琥珀且已收内容保留
- [ ] `ReviewResult` token 用量与既有口径一致（流式不改变用量统计）
- [ ] 热更新重跑：作废轮次行如实展示并带 round 标注；`agent_finished` 仅在验收后发出的语义不变
- [ ] 全量门禁绿（后端 pytest/ruff/mypy；前端 test/lint/tsc/build）

### 注意事项

- 事件量：一行一事件 → 单任务新增数百~数千行 `review_events`（Q4 已接受）；EventStore 写入已有 `asyncio.Lock` 串行化，SQLite 单写者不受影响。
- SSE 轮询 0.3s 会把多行合并在一次 poll 返回，但每行仍是独立 SSE message，前端逐条入列。
- 终态事件"最后写入"契约、`report_chunk` 语义、`{event, payload}` envelope 均不变。
- 对话框长文本：毕设量级直接渲染；若明显卡顿再做虚拟滚动（不预先做，避免过度防御）。

## 运行环境备忘

- 前端测试/构建需 Node 22.24+（22.14 缺 `zlib.createZstdDecompress`，jsdom/undici 启动失败）；命令 `nvm use 22.24.0 && corepack pnpm …`。已在 `frontend/README.md` 说明。
