# 设计：基于本地检出的 PR diff 获取方案

> 状态：已实现（2026-12-14）。PR 评审的 diff 与源文件均来自本地无 blob 检出：GitHub API 只取 PR 元数据与 merge base，`snapshot_from_pr` 直接读检出工作树。覆盖校验在 `Coverage.input_complete` 中体现并在报告中展示。对应问题：compare 接口 300 文件截断、大 diff 5xx、REST 限额与逐文件拉取；同时是任务 10 仓库浏览工具的完整数据源。

## 背景与动机

当前链路通过 GitHub REST API 获取 PR 变更：

1. `GET /repos/{owner}/{repo}/pulls/{n}` 取 base/head SHA；
2. `GET .../compare/{base}...{head}`（`Accept: application/vnd.github.diff`）取 diff 全文；
3. `snapshot_from_pr` 逐文件调用 contents API 按 head 提交拉取源文件内容。

该方案有三个已确认的限制：

- **文件数上限**：compare 接口的变更文件列表整个比较最多 300 个文件（文档原文："it includes up to 300 changed files for the entire comparison"）；diff 媒体类型没有任何截断标记，超出后行为未定义，可能静默截断——报告的"覆盖范围"会照常声称已评审。
- **大 diff 失败**：文档明确警告 "Larger diffs may time out and return a 5xx status code"。
- **REST 限额与逐文件延迟**：contents API 每文件一次请求，匿名限额 60 次/小时，大 PR 直接耗尽。

## 方案概述

把仓库拉到本地，PR diff 不再依赖 GitHub 渲染，而是本地计算：

1. 无 blob 克隆（`--filter=blob:none`）拉取 base 仓库：commit/tree 元数据全量，文件内容按需下载；
2. 追加拉取 PR head 引用：`refs/pull/<编号>/head`（GitHub 为每个 PR 在 base 仓库自动维护，fork 的 PR 也可取）；
3. merge base 从 compare 接口的 JSON 响应取（`merge_base_commit.sha`，一次请求，不受分页影响）；
4. 本地 `git diff` 生成评审输入；检出 pinned 提交后，仓库浏览工具（search_text / locate_symbol / read_lines）直接读本地文件树。

## 原理

PR 页面展示的 diff 语义是**三点 diff**：从 merge-base（head 提交与 base 分支的最近公共祖先）到 head 提交。它不依赖 GitHub 渲染——本地持有两个提交对象即可用 `git diff` 复算。

命令草案：

```sh
git init repo && git remote add origin https://github.com/owner/repo.git
git fetch --filter=blob:none origin main refs/pull/5918/head

# merge base：一次 compare JSON 请求（commits 列表上限 250 不影响 merge_base 字段）
merge_base=$(curl -s .../compare/main...<head_sha> -H "Accept: application/vnd.github+json" \
    | jq -r .merge_base_commit.sha)

# 本地 diff，与 GitHub 渲染的 PR diff 等价
git diff --no-color --find-renames "$merge_base" "$head_sha"
```

要点：

- `git diff A B` 只需要两个提交的 tree 与 blob，不需要祖先历史——因此两次 depth=1 的浅抓（base tip、PR head）加上 API 提供的 merge base 即可完成 diff，无需全量历史；
- 无 blob 克隆在检出 pinned 提交时按需下载 blob，之后浏览工具读的是本地完整文件树；
- git 协议的 fetch/clone 不消耗 REST API 限额。

## 关键决策点

| 决策 | 选择 | 理由与代价 |
| --- | --- | --- |
| merge base 来源 | compare 接口 JSON（1 次请求） | 本地计算 `git merge-base` 需要完整祖先历史（浅抓不足）；API 方式浅抓即可满足 |
| 克隆方式 | `--filter=blob:none` 无 blob 克隆 | 元数据全量、blob 按需；检出时需要网络（在线评审场景成立） |
| 历史深度 | 不做 depth 截断（无 blob 克隆本身很小） | 保证 `git merge-base` 可本地计算，作为 API 方式的兜底 |
| 凭证注入 | `GIT_CONFIG_COUNT`/`http.extraheader` 子进程环境 | 与 `prepare_repository` 现方案一致：凭证不进命令参数、检出目录与日志 |
| rename 检测 | git ≥ 2.9 默认 `diff.renames=true` | 与 GitHub 渲染一致，解析器已支持 `rename from/to` |

## 语义注意事项

- **`base.sha` 会漂移**：PR 元数据里的 `base.sha` 是 base 分支当前 tip，随基分支前进而变化；diff 的真实起点是 merge base。迁移后快照与报告应记录 `merge_base_sha`，追溯口径从"base 分支 tip"修正为"merge base"。
- **与 GitHub 渲染的一致性**：上下文行数（默认 3 行）、rename 检测、二进制文件标记、`\ No newline` 语义均一致；本地 diff 无 GitHub 侧截断。
- **超大仓库**：无 blob 克隆只拉元数据，巨型仓库（如 cpython）首拉也可控；blob 按需下载发生在 checkout 与 diff 时。

## 对现有代码的影响面（已实现）

| 模块 | 变化 |
| --- | --- |
| `ingestion/repository.py` | `prepare_repository` 扩展为可同时抓取 base 分支与 pull head（blobless），新增本地 `git diff` 与 merge base 参数 |
| `parsing/context.py` | `SourceSnapshot` 增加 `merge_base_sha`；`raw_input` 的来源从 GitHub diff 文本改为本地计算结果（内容格式不变，解析器无需改动） |
| `ingestion/github.py` | `snapshot_from_pr` 的逐文件 contents 拉取被本地文件读取替代；`fetch_pr` 保留元数据职责（记录 `changed_files` 总数用于覆盖校验） |
| `review/tools.py` | 数据源从"变更文件快照"变为完整检出文件树（`search_text`/`locate_symbol`/`read_lines` 接口不变） |
| 覆盖校验 | `changed_files` 总数与本地 diff 文件数对比，不一致时在任务与报告标注部分覆盖（作为 compare 方案的兜底） |

实现口径：`PrSnapshot` 记录 `base_ref`、`merge_base_sha` 与 `changed_files_count`（PR 元数据），不再承载 diff 文本；`fetch_file` 已随 contents 路径移除。`Coverage` 新增 `input_complete`、`input_files_declared`、`input_files_in_diff`，`ReviewResult` 记录 `merge_base`；报告"任务信息"展示 merge base、"覆盖范围"展示输入完整性，输入不完整时结论不给 green。

## 迁移与兼容

- 已选择整体切换：GitHub diff 文本路径与 contents API 逐文件拉取已移除，`fetch_pr` 只做元数据与 merge base 请求。两种来源的 diff 一致性由同一 PR 的真实运行验收对比（解析器 fixture 测试覆盖 rename 等格式细节）。
- 现有 diff 解析器（`ingestion/diff.py`）不受影响：本地 `git diff` 产出的仍是 unified diff。
- 私有仓库：无 blob 克隆与 fetch 走同一凭证注入通道（`prepare_repository` 现方案）。

## 已实现记录（原待办：超长 diff 文本无输入上限）

> **状态**：本节原为待办，已实现并合入——`truncate_diff` 接入 worker（hunk 级取舍），`ReviewResult.input_budget/input_truncated/input_ratio` 与报告截断标注齐备（核实记录见 `docs/deferred-items.md`"已闭环记录"）。以下保留当时的分析与修复方向，仅作设计溯源。

### 超长 diff 文本无输入上限

**现状**：`snapshot.raw_input` 承载 GitHub diff 全文，原样进入 `ReviewContext` 并被模板嵌入每份提示词；`max_context_bytes` 只约束文件块与语法块等**补充上下文**，最主要的 token 消耗源不受任何预算控制。四个评审 Agent 加仲裁，同一份 diff 嵌入 5 份提示词。

**后果**：

- diff 超出模型上下文窗口（如 2MB 文本对 128K token 窗口）→ API 返回 400 → 四个 Agent 全部失败 → `state=failed`，整单报废；
- 未超窗口但很大时（数百 KB），单次评审输入成本与延迟线性放大，长上下文下模型细节注意力下降；
- 实验维度：B/C 组的成本、延迟、失败率随 PR 大小剧烈波动，而任务快照中没有"输入规模"与"是否截断"变量，指标差异无法归因到机制。

**修复方向**（实现时按此执行）：

1. 给 `raw_input` 设显式字节预算（进 `ReviewConfig`），超限按 hunk 粒度取舍：丢弃纯上下文行、保留 ±N 行，预算耗尽后整段 hunk 丢弃；
2. 截断必须在快照（`config_snapshot`）与 `ReviewResult` 中标注"输入已截断及保留比例"，报告"覆盖范围"同步醒目展示；
3. 实际输入字节数记入 `ReviewResult`（与 token 用量并列为开销指标）；
4. 与任务 9 上传文件路径的"按配置控制输入大小"同口径实现。

**与本地检出方案的关系**：迁移到本地 `git diff` 后，hunk 级取舍可以直接在本地计算（无需依赖 GitHub 渲染的文本），也可以配合"超预算文件走仓库浏览工具查证"的策略，避免为节省提示词体积而丢失关键证据。
