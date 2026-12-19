# 任务 10/11 需求决策记录（Q1–Q25）

> 2026-12-19 需求澄清会话的全部决策。任务 10：评审 Agent 多轮仓库查证；任务 11：按项目解析并检索团队规范。实现以本文为准，与计划文本冲突处按本文执行。

## 任务 10：评审 Agent 多轮查证

| # | 决策 | 状态 |
| --- | --- | --- |
| Q1 | 剩余范围七项：(a) 评审 Agent 多轮工具循环 (b) ToolPolicy 完整化并入 ReviewConfig (c) ToolEvent 记录持久化 (d) 证据引用校验 (e) 检出时机迁移到 worker（修任务 9 过早清理 bug + 重启清理）(f) 提示词查证指引 + 报告查证次数 (g) 计划 8 测试。已交付的 blobless 检出、RepositoryTools、ToolRegistry 不重做 | 定案 |
| Q2 | 工具循环在 `agents.py` 内实现，复用 `ToolRegistry` 分发；不抽共享 `run_tool_loop`，仲裁循环不迁移（等第三个循环场景再抽象） | 定案 |
| Q3 | `ToolPolicy` 四字段：`max_rounds=3, max_calls_per_round=6, max_results=20, max_bytes=4000`；`ReviewConfig.tool_policy` 随任务快照固化；非 repository 级评审 Agent 不注册工具；仲裁不受 ToolPolicy 约束（维持 `arbitration_max_rounds=10` + wrap-up） | 定案（部分被 Q14 修正，见 Q14'） |
| Q4 | 轮数耗尽：最后一轮去掉工具清单强制输出 JSON；`tool_events` 末尾追加 `status="budget_exhausted"` 记录 | 定案 |
| Q5 | `ToolEvent(agent, round, tool, arguments, status, truncated, duration_ms)` 按序存 `ReviewResult.tool_events`（结果 JSON payload），不建新表；SSE 不推逐条工具事件 | 定案 |
| Q6 | 证据校验仅 repository 级启用；"读取过" = `read_lines` 行范围 ∪ `search_text`/`locate_symbol` 命中行；evidence 不合规的意见直接拒绝（计入 rejected）；diff/files 级不校验 evidence | 定案 |
| Q7 | 检出迁移到 worker（领取后检出 → 快照 → 引擎 → 终态后清理）；启动清理遗留检出目录；私库凭证解密后注入 GitHub 拉取与 git fetch（不进日志/检出目录） | 定案 |

## 任务 11：团队规范检索

| # | 决策 | 状态 |
| --- | --- | --- |
| Q8' | Embedding 用**本地 sentence-transformers 加载 Qwen3-Embedding-0.6B**；封装 `EmbeddingClient` 协议，后续可换模型或接网络 Embedding 服务；env **独立配置键**（不与 LLM 共用）：`EMBEDDING_MODEL_NAME`（默认 `Qwen/Qwen3-Embedding-0.6B`，可指向本地目录）、`EMBEDDING_DEVICE`（默认 cpu）；懒加载单例；首跑联网下载权重 | 定案 |
| Q9 | `AsyncQdrantClient(url, api_key)` 从 settings；测试用 `:memory:`；检索按 `project_id + 生效版本` 过滤 | 定案（集合命名被 Q13' 细化） |
| Q10' | **RAG 做成 Agent 工具**：`search_rules(query, limit)` 为普通 `JsonTool` 子类，conformance Agent 在多轮循环中自行构造查询按需调用，后端调 `retrieve_rules` | 定案（细节见 Q14'/Q15'） |
| Q11' | 生效版本指针存 `projects` 表；索引成功才切换；旧版本向量保留 | 定案（指针语义被 Q19' 细化） |
| Q12 | Embedding 独立 env 键 + 懒加载单例（同 Q8'） | 定案 |
| Q15' | `rules_used` 宽松口径：conformance 每次 `search_rules` 返回的片段 id 去重汇总进 `ReviewResult.rules_used` | 定案 |
| Q17 | `PUT /api/projects/{id}/rules`：multipart 二选一（`file`: md/docx/pdf，或 `text` 字段录入）；解析失败返回可解释错误；索引成功返回 version 与块数 | 定案（消息被 Q24' 修正） |
| Q18 | 先任务 10 后任务 11，各一个 commit；`search_rules` 注册点在任务 11 完成后生效 | 定案 |

## 修订决策（第二轮）

| # | 决策 |
| --- | --- |
| Q13' | **源真相持久化 + 多模型向量集合**。新增 `rule_documents` 表保存团队规范源真相（用户上传的原始文件必须保存，除非手动删除）；Qdrant 集合名带模型名与维度（如 `team_rules__qwen_qwen3-embedding-0.6b__1024`）；换模型按新集合懒重建，**已生成的向量集合直接复用**（换回旧模型零成本）；**换模型重建不推进规范版本，规范版本只由源真相变化驱动** |
| Q14' | **BaseAgent 类层次重构**：工具调用开关参数化，不为单个 Agent 特判。新增 `BaseAgent`（提示词组装对接 PromptLibrary、工具注册表、多轮循环骨架、预算与收尾），四类审查 Agent 与仲裁 Agent 继承并各自配置参数、注册工具、覆写输出解析与状态推进。验收 = **行为完全等价**（现有测试断言不变全绿）+ 对外签名（`run_agents`/`arbitrate`）不变 |
| Q16' | 向量化模块只接收 Markdown；**Markdown 标题结构化切分**；pdf/word 有前置转换模块先转 Markdown，本期转换器只写占位类 |

## 第三轮修订

| # | 决策 |
| --- | --- |
| Q19' | **版本-每次上传模型**：每次上传创建一个不可变的新版本（整份规范快照），全部保留；`projects.active_rules_version` 指针指向当前生效版本，可随时指回任何未被删除的旧版本；删除为显式操作（删除该版本文档 + 原始文件 + 对应向量点，若删除的是生效版本则指针回退到最新剩余版本）；新上传版本号取历史最大值 +1（不复用已删除的版本号）。删除 API：`DELETE /api/projects/{id}/rules/{doc_id}`；回退 API：`PATCH /api/projects/{id}/rules/active`。版本推进仅由文档上传/删除/回退驱动 |
| Q20' | 原始文件存 `runtime/rules/<project_id>/team_rules/<uuid>__<文件名>`；`rule_documents` 表只存元数据（含转换后的 Markdown 全文） |
| Q24' | docx/pdf 上传的响应消息为"不支持的文件"（不提示转换方法），状态码 501 |
| Q25' | 标题结构化切分必须有全面的测试覆盖，保证切分逻辑完全符合预期 |

## 懒重建统一机制（Q13'/Q19'/Q21 的合并语义）

- 集合按 `team_rules__<清洗后的模型名>__<维度>` 命名；维度在首次创建集合时探测（嵌入一条探针文本）。
- 检索前检查集合内是否存在当前 `(project_id, active_rules_version)` 的向量点：存在 → 直接用（换回旧模型零成本）；不存在且该版本文档存在 → 按该版本 Markdown 切块嵌入并 upsert（懒重建）。
- 版本推进（上传/删除/回退）与换模型都走同一机制；重建与查询不修改 `rules_active_version`。
- 上传路径额外做**预热**：先对新版本嵌入当前模型集合，成功后才把指针切到新版本（失败则指针保持旧版本，满足"索引失败不切换生效版本"）；模型切换的重建失败在查询时报错，指针不受影响。
- 删除版本时按过滤条件清理所有 `team_rules__*` 集合中该 `(project_id, version)` 的向量点。

## 任务 11 补充语义

- `search_rules` 工具：仅当项目存在生效规范版本时注册给 **conformance Agent**；因此 conformance 在任何 context_level 都进入多轮循环（工具仅 `search_rules`）——**修正 Q3** 的"非 repository 级保持单轮"（仅对 conformance 有规范时例外）；其余 Agent 维持 Q3 口径。`repository` 级 + 有规范时 conformance 的工具为 repo 三工具 + `search_rules` 叠加。
- `ReviewConfig.rules_active_version: int | None` 随提交固化进快照；检索器以 `(project_id, rules_active_version)` 调用。
- 规范分块：Markdown 标题结构化切分（`#`–`######`），块携带标题路径元数据，入库 text 保留标题路径前缀行；单块超 ~800 字符按段落细分、超长段落滑窗兜底。切分逻辑测试必须全面（Q25'）。
- 文档格式：向量化只接收 Markdown；docx/pdf 转换器为占位（上传返回 501"不支持的文件"）；text 录入视为 Markdown 直通。

## 已交付前置（不在本两任务内重做）

blobless 检出与本地 diff（`docs/local-diff.md`）、`RepositoryTools` 三工具与安全防护、`ToolRegistry`/`JsonTool` 工具框架、仲裁 10 轮 + wrap-up 收尾。
