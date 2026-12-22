# 前端 API 补全决策记录

> 2026-12-19 需求澄清（两轮）定稿。目标：`code/frontend/` 开工前把 API 面一次定稿，联调期不再改协议。文档要求：全部端点补中文 `summary`，Swagger UI（`/docs`）完整可用；路由一律 `async def`（驱动全异步，禁止 async 内阻塞 I/O）；`response_model` + 返回类型标注齐全。

## 澄清决策

| # | 决策 |
| --- | --- |
| Q1 | 新增 `GET /api/reviews/{task_id}/result`：完整结构化评审结果，字段即 `ReviewResult` 契约；`TaskDetailOut` 扩展 `trigger/project_id/started_at/ended_at`。无结果返回 404 |
| Q2 | 文件内容**按需拉取**：result 响应剔除文件正文与 diff 文本（载荷控制），`GET files?path=` 按需取单文件 |
| Q3 | `GET /api/reviews/{task_id}/diff` **必须做**（前端需要 diff 视图）：返回评审实际使用的 diff 文本（截断后三点 diff，`text/plain`） |
| Q4 | 任务列表**分页必做**：`limit`（默认 50，上限 200）+ `offset`，响应 `{items, total}`；`review_tasks` 补 `created_at` 列（迁移 0009，存量回填 `started_at`），按创建时间倒序。schedule_runs / webhook deliveries 本轮不分页 |
| Q5 | 发起人姓名：前端用成员列表自行映射 UUID→username，系统触发任务显示"定时计划"/"GitHub Webhook"；后端不做 join |
| Q6 | 邀请管理：新增列表（含已兑换记录与兑换人）与撤销 |
| Q7 | result 附 `file_snapshots` 元数据（path/status/changed_lines），供"涉及文件"面板与 files 接口的 path 参数 |
| Q8 | 本轮仅后端；`GET /api/auth/me` + `POST /api/auth/logout` 补齐会话面；登录态改密码不做 |

## 新增/变更接口清单

### 新增

| 端点 | 说明 |
| --- | --- |
| `GET /api/reviews/{task_id}/result` | 结构化评审结果：最终问题、原始意见、仲裁决策与失败记录、覆盖、结论、用量、reloads、superseded_findings、file_snapshots 元数据；不含文件正文与 diff 文本 |
| `GET /api/reviews/{task_id}/files?path=...` | 单文件快照：`{path, content, status, changed_lines}`；来自持久化的 `file_bodies` |
| `GET /api/reviews/{task_id}/diff` | 评审实际使用的 diff 文本（`text/plain`，与报告截断标注一致） |
| `GET /api/auth/me` | 当前会话用户（id/email/username） |
| `POST /api/auth/logout` | 吊销当前 Bearer 会话 |
| `GET /api/projects/{id}/invites` | 邀请列表（未兑换 + 已兑换含兑换人、过期时间） |
| `DELETE /api/projects/{id}/invites/{invite_id}` | 撤销未兑换邀请 |

### 变更

| 端点 | 变更 |
| --- | --- |
| `GET /api/reviews/{task_id}` | TaskDetailOut 增 `trigger/project_id/started_at/ended_at` |
| `GET /api/projects/{id}/reviews`、`GET /api/quick-reviews` | 分页 `{items, total}`；TaskOut 增 `trigger/requested_by/created_at/started_at/ended_at/target_version/conclusion/has_result`（结论经 `json_extract` 批量取自结果表） |
| `GET /api/tasks`、项目/快速评审历史（2026-12-23 对齐设计规范） | 进度 = `ProgressInfo{done, total, percent}`（已完成 Agent 数 / 配置快照启用数，仅 queued/running/cancelling 且启用非空时下发，`percent = round(done/total*100)`）；TaskOut/TaskViewItem 增 `report_url`（有结果时 `/reviews/{task_id}`，否则 null），前端不再自行拼接报告链接或计算百分比 |
| 全部端点 | 补中文 `summary`（复杂端点补 docstring） |

## 契约与持久化变更

- `ReviewResult` 新增：`input_diff: str = ""`（评审实际输入 diff）、`file_snapshots: tuple[FileSnapshotMeta, ...]`（path/status/changed_lines）、`file_bodies: dict[str, str]`（文件正文，随 payload 持久化，API 响应剔除）。
- 迁移 `0009`：`review_tasks.created_at`（UTC，可空；存量回填 `started_at`）。
- 结果写入路径：`engine.review` 组装三字段 → `ResultStore.save` 随 payload 落库。

## 提交切分（TDD，2026-12-19 全部完成）

1. `feat: expose structured review results and file contents`（result/files/diff + 契约扩展 + TaskDetail 字段）
2. `feat: add pagination and task list fields`（迁移 0009 + 分页 + 列表字段）
3. `feat: add session introspection and invite management`（me/logout + 邀请列表/撤销）
4. summary 与文档：全部 49 个端点补中文 `summary`，OpenAPI（`/docs`）验证零缺失；路由全部 `async def`（驱动全异步）。

> **状态**：已交付。测试规模：新增 19 项（结果/文件/diff 6、分页 4、会话/邀请 5、既有回归补充 4），全量 236 passed；ruff / mypy（strict）/ 迁移链 0001–0009 空库验证通过。澄清中 Q3 修订：diff 接口由"暂缓"改为**必须**（前端确认需要），已随第 1 提交实现。

## 交接注意（前端开工时）

- 发起人显示：任务列表 `requested_by` 为 UUID，用 `GET members` 映射 username；`requested_by=null` 时按 `trigger` 显示"定时计划"（scheduled）/"GitHub Webhook"（webhook）。
- 执行页：`GET /api/reviews/{id}/events` 为 SSE，`completed/partial/failed/cancelled` 事件后流结束；回看历史任务同样可用。
- ResultPage 数据流：`result`（结构化字段）→ `files?path=`（代码面板按需取内容）→ `diff`（Monaco Diff 视图）→ `report.md`（下载按钮）。
- 邀请链接管理：创建响应含 `invite_id`；列表含 `status`（pending/redeemed）与 `redeemed_by`；撤销仅限 pending。
