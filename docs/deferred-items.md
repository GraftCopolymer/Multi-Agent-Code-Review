# 遗留项清单（唯一待办记录文档）

> **本文档是整个项目唯一的待办记录文档**（约定见根目录 `AGENT.md`"待办与遗留项管理"节）：尚未处理的待办、已知偏差与开放评估项只登记在这里，其他文档不再维护待办清单。接手任何开发任务前先通读本文档；产生新待办时追加到对应分类并注明来源，完成后移入"已闭环记录"并注明日期与提交。
>
> 创建于 2026-12-21（前端实现计划合入 main `6550468` 之后）；2026-12-23 起作为唯一待办源，已实施的热更新重设计方案全文迁至 `backend/docs/hot-reload-redesign.md`。

## 主线（论文必需）

### 实验任务 14–15 未开始

来源：`docs/superpowers/plans/2026-12-12-backend-development.md` 任务 14、15（复选框未勾）。

- 任务 14：AACR-Bench 接入 + 指标计算（精确率/召回率按 TP 一对一匹配、误报率/漏检率、重复意见率、矛盾建议仲裁前后计数；匹配规则与官方评估规则的对应关系写入报告）。
- 任务 15：三组对照（A 单 Agent 覆盖四类 / B 四 Agent 分工 + 必要整理 / C = B + 完整仲裁）+ 消融（逐项关闭四类 Agent、Tree-sitter、语义去重、冲突仲裁）+ 指标与图表产出；同一组三个随机种子，manifest 保留配置/原始意见/仲裁记录/Token/延迟。
- 前置依赖已全部就绪：热更新架构重设计验收 17/17（见"已闭环记录"）。
- 建议先定案下方"评审判定阈值"再跑实验（影响 `conclusion.verdict` 口径与指标）。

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

## 已闭环记录（不再是待办，供溯源）

- **聚合接口对齐设计规范（2026-12-23）**：`GET /api/tasks` 的 `ProgressInfo` 补 `percent`（规范"与百分比"），TaskViewItem/TaskOut 补 `report_url`（规范"报告链接"，有结果时 `/reviews/{task_id}`）；`GET /api/quick-reviews` 补 `progress` 与 `report_url`（规范"结论 / 进度 / 报告跳转"）；项目历史列表同口径补齐（TaskRow 行组件复用语义一致）。前端 TaskRow/QuickReviewPage/ProjectPage 改为直接消费后端字段，不再自行计算百分比或拼接链接。契约记录见 `backend/docs/frontend-api-decisions.md` 变更表。
- **`projects/service.py` `list_for_user` 会话写法重构（2026-12-23）**：规范指针 / 任务计数 / 最近判定三条查询移回 `async with self._sessionmaker() as session:` 块内，消除"关闭会话的隐式重开"依赖与悬空隐式事务；查询结构不变（仍为 4 条固定批量查询，见上方 `/api/projects` 条目）。
- **热更新风险 TODO-1–4（2026-12-21 全部闭环）**：TODO-1 接触面评审按重设计清单完成；TODO-2/TODO-3 真实模型数据与证据见 `backend/docs/hot-reload-acceptance.md`（DeepSeek-V4.1-Flash，input=6855/output=1030 tokens，模型按新锚点重新取证、旧意见未重交）；TODO-4 局限声明写入 `backend/README.md`，唯一开放尾项"落库评估"见上方后端节。架构重设计方案全文与验收记录 1–17 见 `backend/docs/hot-reload-redesign.md`。
- **前端 UI 问题 I-01–I-17、D1–D9 全部处置**（2026-12-21/22）：见 `frontend/docs/ui-issue-list.md` 各条修复标注（I-01/02/04 复测为 agent-browser 自动化假象，产品链路有单元测试锁定）。
- **超长 diff 输入预算已实现**：`truncate_diff` 接入 worker（hunk 级取舍），`ReviewResult.input_budget/input_truncated/input_ratio` 与报告截断标注齐备；`backend/docs/local-diff.md` 原"待办"节已改写为完成记录。
- **计划文档复选框已补钩（2026-12-23）**：工作区 `docs/superpowers/plans/2026-12-20-frontend.md`（任务 1–20）与 `2026-12-12-backend-development.md`（任务 1–9）全部勾选；后端任务 14–15 复选框保留未勾（真实未开始）。

## 运行环境备忘

- 前端测试/构建需 Node 22.24+（22.14 缺 `zlib.createZstdDecompress`，jsdom/undici 启动失败）；命令 `nvm use 22.24.0 && corepack pnpm …`。已在 `frontend/README.md` 说明。
