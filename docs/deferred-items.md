# 遗留项清单

> 汇总当前项目中尚未处理的待办与已知偏差，按后端 / 前端分类。各项注明来源与影响；处理前先核对对应文档或代码是否已变化。创建于 2026-12-21（前端实现计划合入 main `6550468` 之后）。

## 后端

### 热更新风险待办 TODO-1–4（进入实验阶段前必须处理）

来源：`backend/docs/tasks-12-13-decisions.md` “风险与待办”节（R1–R4）。

| # | 待办 | 说明 |
| --- | --- | --- |
| TODO-1 | 热更新接触面专门代码评审 | 核对 `BaseAgent` 工具循环、仲裁状态机、证据锚点校验、worker 终态控制与任务 9/10 锁定契约（终态 CAS、迟到写入拒绝、`failures` 语义、SSE 终态事件）一致 |
| TODO-2 | 量化热更新 Token/延迟增量 | 用真实模型测量单次热更新成本；评估是否压缩更早阶段的工具回包 |
| TODO-3 | 真实模型验证热更新重查行为 | 确认通知模板下模型确实按新锚点重新取证，而非原样重交旧意见 |
| TODO-4 | 热更新状态持久化评估 | 单进程内存态、重启即丢（恢复为 `RUNNING → FAILED`）；在 README 与论文“局限”中写明，评估待处理 head 是否落库以便重启后补建 |

> **2026-12-21 完成记录**：TODO-1 接触面评审已按重设计清单完成（终态 CAS、迟到写入拒绝、failures 语义、SSE 终态事件逐条核对未破坏；另修复 `finish()` 在途 fetch 收敛缺口）；TODO-2/TODO-3 数据与证据见 `backend/docs/hot-reload-acceptance.md`（真实模型 DeepSeek-V4.1-Flash，input=6855/output=1030 tokens，重跑轮重新取证、旧意见未重交）；TODO-4 局限声明已写入 `backend/README.md`。
>
> 并入情况（重设计定稿后）：**TODO-1** 不再对旧屏障实现单独评审，接触面清单按重设计架构重列（Phase 0）；**TODO-3** 已并入重设计验收标准第 16 条（按新通知格式重做）；**TODO-2** 可与 Phase 7 真实模型验收（第 16、17 条）合并采集 Token/延迟数据；**TODO-4** 语义原样保留（重设计“注意事项”节），仍独立执行。

### 已并入重设计的问题记录（2026-12-20 审计，不再单独跟踪）

- `agent_finished` 事件时序：`on_agent_done` 在结果验收前触发，被作废的重跑会先发出临时完成事件，SSE 客户端可能看到重复/临时事件（聚合接口按 Agent 名去重不受影响）；已由重设计“事件语义修正”（Phase 3）修复，验收标准第 11 条锁定。
- 缺少 SSE 字节流级测试：`stream_events` 只有落库层间接覆盖，无真实消费 `/api/reviews/{id}/events` SSE 流的 wire-level 测试（前端已按真实 envelope `{event, payload}` 对齐）；已由重设计 Phase 6 覆盖，验收标准第 12 条锁定。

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

- AACR-Bench 接入、三组对照（A/B/C）与消融实验、指标与图表产出；依赖热更新架构重设计（见下方专节）与 TODO-1–4 先行（TODO-3 已并入重设计验收第 16 条，TODO-2 可随真实模型验收合并采集）。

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

## 热更新架构重设计（后端；2026-12-21 定稿，**已实施并验收**，见文末验收记录）

> **本文即唯一落地依据**，由一次完整的设计评审产出，方案已经用户确认采纳；实施 agent 只需读本节即可独立开工，不依赖原始讨论。定位：运行时热更新是论文**创新点**（业界主流评审 bot 均不做在途热更新，见"业界对照"）。
>
> 范围说明：本方案重写 `review/reload.py` 的协调协议与 `review/agents.py` 的检查点/验收路径，**保留**现有已锁定的任务级契约（终态 CAS、迟到写入拒绝、failures 语义、单槽合并 Q20、上限 HOT_RELOAD_LIMIT=2、溢出补建 Q18、恢复语义=单进程内存态 TODO-4）。TODO-1 的接触面评审按新架构执行；TODO-2/3/4 语义不变。

### 0. 背景与现状问题

现实现（`backend/src/code_review/review/reload.py`）：集齐屏障——Agent 在轮边界（`round_gate`）、产出提交（`submit`）、退出（`retire`）三个检查点进入共享屏障，**全部到齐**才触发 `_adjudicate()` 统一裁决（应用热更新并作废重跑 / 放行）；单槽 pending、代次（generation）一致性判定、applier 检出新 head 并注入通知。语义由 `tests/review/test_hot_reload.py` 钉死（213 集齐、261 产出后作废重跑、288 burst 合并、305 refresh 期间再来 push、335 上限、366 失败保旧版、396 工具重绑/已读范围作废、505 applied-head 幂等、533 引擎汇报）。

设计评审确认的四个问题：

1. **事件时序**：`agents.py` `_drive`（约 582 行起）中 `on_agent_done` 在 `session.submit()` **之前**触发——被热更新作废的重跑会先发出一次临时 `agent_finished`，SSE 流出现重复/临时完成事件；聚合接口按 Agent 名去重不受影响，事件流失真。
2. **retire 边角**：Agent 完全退出（submit+retire 通过、屏障人数已递减）之后到达的 push **不会重跑该 Agent**——其旧版本意见与新版本意见混入同一最终报告，锚点按新版本渲染旧版本内容；无测试覆盖，属真实缺口。
3. **常见路径锁步**：`_checkpoint` 在无任何 pending 时也要求集体到齐（快 Agent 在每个检查点等慢 Agent），纯延迟成本。
4. **无 SSE wire-level 测试**（见上节条目）。

**业界对照（论文素材）**：主流评审 bot 不做在途热更新，三种模式——① 取消重跑（GitHub Actions `concurrency + cancel-in-progress` 行业默认）；② 完成后增量评审（[CodeRabbit](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)：新 push 触发只看 delta 的增量评审并新旧评论对账，rapid push 自动暂停合并——与本项目单槽 Q20 同思路；[PR-Agent](https://docs.pr-agent.ai/commands/review) `handle_push_trigger` + incremental）；③ 安全点驻留恢复（[LangGraph interrupt + checkpointer + Command(resume)](https://docs.langchain.com/oss/python/langgraph/interrupts)：节点在安全点保存状态、可无限期等外部事件后恢复）。本项目现屏障与本方案的驻留唤醒均属模式 ③ 变体；溢出补建对应模式 ① 兜底。论文可将"运行中热更新"对比三种模式论证为创新点，局限节引用单进程内存态（TODO-4）。

### 1. 目标架构

三条设计公理（评审中确立，实施时不得违背）：

- **fetch 无害、switch 才危险**：`git fetch` 只向本地对象库追加对象，不触碰任何工作树；只有 checkout/worktree 更新改变文件视图。危险操作必须收敛到"对象已在本地后的瞬时本地切换"。
- **确定性归代码，复杂决策归模型**：diff 计算、产出作废、验收新鲜度检查、冻结与溢出全部由确定性代码完成；模型只负责"基于新版本重新核查"这一行为本身。禁止把"哪里变了"交给模型用工具推导（保证知情必然性，降低 TODO-3 风险）。
- **产出有效性是全局状态转移**：`applied_head`/代次/作废集合/上限计数是任务级状态，必须由单点（ReloadSession）在同一把锁下串行裁决；Agent 不自治应用切换。

架构组成（十项）：

1. **per-agent worktree**：blobless clone 共享对象库 + 每个评审 Agent 一个 `git worktree`。各 Agent 检出互不干扰，从根上消除共享树竞态（不再需要"等在途调用排空"或集齐静止）。
2. **fetch/switch 分离**：webhook 到达 → 立即后台 `git fetch` 新 head（append-only，对在跑 Agent 零影响，可设长超时）；Agent 轮末检查点驻留等待 fetch 完成 → 各自在**自己的 worktree** 上 checkout 新 head（对象已在本地，瞬时本地操作）。
3. **轮末驻留检查点（替代集齐屏障）**：每轮循环末检查 pending；**无 pending 直接放行**（消除锁步，吸收延迟优势）；有 pending → 驻留等 fetch → switch → 注入 → 继续。
4. **确定性注入为主，工具为辅**：switch 时向对话尾部注入通知（Q17 模板 + **文件级变更摘要**（哪些文件、行号范围）+ 预算内增量 diff 文本；超预算则摘要 + "可使用仓库工具查看"），刷新 ToolPolicy 轮数/调用数预算，作废**变更文件**的已读范围（未变更文件继续有效，Q15 步骤 5），记录 `(reload)` ToolEvent 与 `target_version_changed` 事件；仓库工具供模型核查细节。
5. **验收新鲜度检查（确定性）**：outcome 被接受时，代码检查其携带的 head == 当前 `applied_head`（代次等价检查）；不等则整体作废进 `superseded_findings`。不依赖模型自觉。
6. **唤醒已完成 Agent**：已完成的 Agent 驻留（park）至冻结点；push 到达且未冻结时唤醒重跑（刷新预算、走完整循环重新提交）——**关闭 retire 边角**（现状问题 2）。
7. **冻结语义（= Q18a）**：4 个评审 Agent 全部完成后不再唤醒；仲裁阶段输入集稳定、不受新 commit 影响；冻结时若 pending 存在 → 溢出 → 任务成功终态后按投递处理流程补建（经完成比较去重）。
8. **冻结原子性**：冻结标志的置位与 `push()`/`close()` 在同一把条件锁下串行，消除"engine 判定全部完成 → 开始聚合"与"webhook 置位 pending"的 check-then-act 竞态（防止丢变更）。
9. **失败/超时路径**：fetch 失败或超时 → **取消 fetch 任务本身**（树从未被碰，"当作不存在"物理成立）、保 `applied_head` 继续、记录 skipped head → 补建；所有 Agent 的 await 有界（超时唤醒），永不挂死。检出失败不自动重试的既有语义保留。
10. **锚点归属**：每条 finding/outcome 显式携带其基于的 head（或代次）；报告渲染、`result.version` 声明与文件快照对照据此。

事件语义修正（并入本方案）：`on_agent_done` 移到产出**验收之后**——只有被接受的产出才发 `agent_finished`，被作废的重跑不发临时事件；`target_version_changed` 仍由切换时发出（payload `from/to` 不变，前端执行页契约不变）。

### 2. 与现实现的差异（迁移要点）

| 维度 | 现实现 | 新架构 |
|---|---|---|
| 协调协议 | 三检查点集齐屏障（`_arrived`/`_count`/`_generation` 漏斗） | 轮末驻留 + 事件唤醒；无 pending 零等待 |
| 检出 | 单共享检出，切换需全员静止 | 每人一棵 worktree，切换互不干扰 |
| fetch | applier 内检出与取回一体 | fetch 独立后台（无害），switch 瞬时本地 |
| 已完成 Agent | retire 后出屏障，不重跑（边角缺口） | 驻留至冻结，push 唤醒重跑 |
| 事件 | `on_agent_done` 在裁决前（临时事件） | 仅验收后发出 |
| 验收 | 屏障代次判定（`_generation != gen0`） | outcome 携带 head 的确定性新鲜度检查（语义等价，形态迁移） |
| 冻结/单槽/上限/溢出/补建 | 已实现 | **语义原样保留**，实现挂到新会话上 |

保留的既有测试语义（重写后必须继续成立）：burst 合并到最新 head（288）、refresh 期间再来 push 紧接着应用（305）、上限后最新 head 转 pending（335）、失败保 applied_head 并记录（366）、工具重绑与变更文件已读范围作废（396）、applied-head 幂等（505）、引擎汇报含 superseded 与用量（533）。**删除/重写的语义**：集齐才应用（213——被"驻留等待 fetch、各自切换"取代）、产出提交时作废重跑（261——语义保留，机制改为驻留唤醒）。

最小回退方案（若工程量超预期）：不整体重写，改为在现 `_checkpoint` 入口加"无 pending 直接放行"（消除锁步）+ `on_agent_done` 移到验收后 + retire 边角单独修复（已完成 Agent 驻留）。此回退不引入 worktree，共享树竞态仍由集齐静止防护——只有 Agent 全部在场时才允许 switch。**注意回退方案关闭 retire 边角的方式受限**（驻留集齐与人数递减语义冲突），若走回退需重新设计 retire 驻留条件。

### 3. 落地实施计划（TDD 分阶段，每阶段先失败测试后实现）

命令约定：`cd code/backend && uv run pytest -q && uv run ruff check . && uv run mypy .`；每阶段门禁全绿才提交。

- **Phase 0　决策文档修订**：`backend/docs/tasks-12-13-decisions.md` 增补"热更新架构重设计决议"节（引用本文档；Q15 暂停粒度改为"轮末驻留"，Q16 重跑范围含已完成 Agent 的唤醒，Q18a 冻结语义不变，新增 fetch/switch 分离与 per-agent worktree 两项定案）。TODO-1 的接触面评审清单按新架构重列。
- **Phase 1　per-agent worktree**（`ingestion/repository.py`）：`prepare_repository` 扩展 worktree 模式（blobless 主库 + N 个 worktree）；测试：多 Agent 并发独立检出、Agent 结束/异常路径的清理（复用 `cleanup_repository`）、私库凭证注入通道不变。沿用测试环境 git 约定（`GIT_CONFIG_GLOBAL=/dev/null`、受限 PATH、`snapshot_remote_base` 注入、`uploadpack.allowFilter`）。
- **Phase 2　reload.py 协调协议重写**：单槽 pending + 后台 fetch 协调（完成事件/失败事件/超时）+ per-agent 驻留唤醒 + 冻结（与 push/close 同锁）。保留：单槽覆盖、端点累积 diff（`applied → 最新`）、上限计数每次应用 +1、溢出、`reload_log`、`superseded_outcomes`。测试：burst 合并、refresh 期间新 push、上限、溢出、冻结原子性（竞态窗口用例）。
- **Phase 3　agents.py 检查点与验收**：`_drive` 轮末检查点重写（无 pending 零等待）；outcome 携带 head 戳；验收新鲜度检查；`on_agent_done` 移到验收后。测试：无 push 零锁步、切版本后旧产出作废、事件只在验收后发出。
- **Phase 4　worker.py 接线**：applier 改两段（fetch 后台 / 每Agent worktree switch + 注入 + 预算刷新 + 已读范围作废）；已完成 Agent 的驻留与唤醒重提交（`run_agents`/引擎结构改造：Agent 协程可驻留至冻结）；冻结接线与溢出补建（补建走既有投递处理流程 + 完成比较）。测试：唤醒重跑全链路、冻结后 push 溢出、补建去重。
- **Phase 5　失败/超时路径**：fetch 超时/失败 → 取消、保旧版、记录 skipped head、Agent 有界唤醒；检出失败保留既有语义。测试：超时不挂死、失败后报告版本=applied_head、skipped head 进补建。
- **Phase 6　SSE 事件与 wire-level 测试**：`api/events.py` 新增 httpx 流式消费测试（锁定 `id/event/data` 格式、`{event,payload}` envelope、终态后关闭）；执行页相关事件语义回归（前端契约不变）。
- **Phase 7　全量门禁与真实模型验收**：后端全量 pytest/ruff/mypy；前端 114 项不受影响（契约未变，跑一遍确认）；真实模型验收见验收标准第 16、17 条。

### 4. 注意事项

- **锁定契约不得破坏**：终态 CAS、迟到写入拒绝、`failures` 语义、`ResultStore.save` 内部完成转移——Phase 3/4 改动直接接触这些路径，逐条对照 TODO-1 清单。
- **通知模板**必须保留 Q16/Q17 关键句："此前基于旧版本的意见已作废……重新提交完整的 JSON 意见；引用变更文件中的证据前请重新读取"，并新增文件级变更摘要段。
- **已读范围作废只针对变更文件**；未变更文件内容相同，作废是浪费（Q15 步骤 5 原文）。
- **worktree 生命周期**：Agent 正常结束、失败、任务取消、异常路径都要清理；泄漏的 worktree 会吃磁盘。
- **驻留协程的资源**：已完成 Agent 驻留期间不持有模型连接/工具会话；唤醒时重建（沿用 apply_reload 的重绑路径）。
- **代次/head 戳贯通**：outcome → finding → 报告渲染全链路携带版本归属；前端结果页文件快照按 `result.version` 渲染，锚点必须同版本。
- **补建去重**：补建任务经完成比较，若新 head 已被其他评审覆盖则不再建（既有语义）。
- **恢复语义不变**：单进程内存态，重启 → `RUNNING → FAILED`，文档声明（TODO-4，论文局限）。
- **前端零改动**：执行页已渲染 `target_version_changed`（from/to）与 `agent_finished` 意见数；本次只让事件更干净，不改 payload 结构。
- **论文叙事**：创新点 = 运行中热更新（对比业界三种模式）；工程原则引用"确定性归代码"的切分；局限引用单进程内存态与 LLM 重查依赖（TODO-3）。

### 5. 最终验收标准

行为类（每条配自动化测试，先失败后实现）：

- [x] 1. 无 push 时轮末检查点零等待（常见路径无锁步，可用事件顺序断言）
- [x] 2. push 到达 → fetch 后台执行，fetch 期间在跑 Agent 的工具调用不受任何影响（旧 worktree 视图不变）
- [x] 3. fetch 完成后各 Agent 在轮末切换：通知含 old→new 与文件级摘要、预算刷新、变更文件已读范围作废、`(reload)` ToolEvent 与 `target_version_changed` 事件齐备
- [x] 4. 被切换作废的产出全部进 `superseded_findings` 留档；最终报告只含 `applied_head` 版本的意见
- [x] 5. 已完成 Agent 在冻结前遇到 push 被唤醒重跑（retire 边角关闭）；唤醒重跑保留对话历史
- [x] 6. 冻结后到达的 push → 溢出 → 任务成功终态后补建，完成比较去重；任何 push 都不静默丢失
- [x] 7. 冻结标志置位与 push 置位原子（构造竞态窗口用例）
- [x] 8. burst 合并：只应用最新 head，端点累积 diff 覆盖中间变更，投递记录标 `superseded`
- [x] 9. fetch 失败/超时：取消 fetch、树未被碰、保 `applied_head` 继续、Agent 有界唤醒不挂死、skipped head 进补建
- [x] 10. `HOT_RELOAD_LIMIT` 计数语义不变（每次应用 +1，任务生命周期累计）
- [x] 11. `agent_finished` 仅在产出验收后发出；热更新重跑不产生临时/重复完成事件
- [x] 12. SSE wire-level 测试：真实消费 `/api/reviews/{id}/events` 字节流，锁定 `id/event/data` 格式、`{event,payload}` envelope 与终态后关闭
- [x] 13. 每条 accepted finding 可归因到单一 head；`result.version` 与 `file_snapshots` 一致

回归类：

- [x] 14. 后端全量测试适配后全绿（`test_hot_reload.py` 按新架构重写，被取代的语义逐条记录）；ruff/mypy 全绿；迁移链无新增
- [x] 15. 前端 114 项测试全绿（契约未变，回归确认）

真实模型验收：

- [x] 16. TODO-3 按新通知格式重做：真实模型下确认模型重新取证、按新锚点校验，而非原样重交旧意见
- [x] 17. 公开 PR 上完成一次真实热更新端到端验收（复用 `scripts/review_pr.py` 验收入口），日志留档 `runtime/logs/`


### 6. 实施验收记录（2026-12-21）

- 实施分支 `feat/hot-reload-redesign`（Phase 0–7 TDD），关键提交：worktree 助手、协议重写、SSE wire 测试、finish 收敛修复。
- 行为类验收 1–13 与回归类 14–15 全部由自动化测试锁定：`tests/review/test_hot_reload.py` 重写为 22 项（burst 合并、在途 supersede、上限溢出、fetch 失败/超时、零等待 gate、驻留指令、代次追赶、park/唤醒/冻结、冻结-push 竞态、新鲜度+head 归属、通知模板、工具重绑/未变更文件保留），集成测试 5 项（吸收、worktree 布局、溢出补建、失败补建、排队改写），SSE wire 2 项。后端 266 passed + ruff/mypy strict 全绿；前端 114 passed + lint/build 全绿。
- 真实模型验收 16/17：证据与数据见 `backend/docs/hot-reload-acceptance.md`。
- 被取代语义的记录：集齐屏障（原 213）被"驻留等待 fetch、各自切换"取代；产出提交时统一作废重跑（原 261）由"提交时代次验收 + 驻留唤醒重跑"取代——两条语义（过期产出作废留档、预算刷新重查）均在新测试中等价锁定。

## 运行环境备忘

- 前端测试/构建需 Node 22.24+（22.14 缺 `zlib.createZstdDecompress`，jsdom/undici 启动失败）；命令 `nvm use 22.24.0 && corepack pnpm …`。已在 `frontend/README.md` 说明。
