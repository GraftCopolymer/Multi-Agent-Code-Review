# 热更新真实模型验收记录（验收 16/17 + TODO-2/TODO-3）

> 2026-12-21 于 `feat/hot-reload-redesign` 分支执行；入口 `scripts/accept_hot_reload.py`，
> 完整日志 `runtime/logs/accept-hot-reload.jsonl`（本地留存），报告 `runtime/exports/hot-reload-acceptance.md`。

# 热更新真实模型验收（验收 16/17 + TODO-2）

- 远端：`/Users/graftcopolymer/project/毕业论文/wt-hot-reload/backend/runtime/tmp/hot-reload-accept/origin.git`（file://，双 head PR 模拟）
- 初始 head：`d4cac5957ee4`；热更新至：`15a25b77b460`
- 应用结果：applied_head=15a25b77b4609e41c16e4f5bd3cb433d166d2a60 generation=1
- reload 记录：[('applied', '15a25b77b460', None)]
- 作废产出：0 轮
- 总耗时：7.7s

## 验收 16（TODO-3）：模型是否重新取证

- `(reload)` 事件：1 次
- 逐轮工具调用：
  - round=1 tool=search_text status=ok args={"query": "PASSWORD_MAX_RETRIES"}
  - round=1 tool=read_lines status=ok args={"path": "src/app.py", "start_line": 1, "end_line": 10}
  - round=2 tool=locate_symbol status=ok args={"name": "load"}
  - round=2 tool=read_lines status=ok args={"path": "src/app.py", "start_line": 1, "end_line": 50}
  - round=0 tool=(reload) status=applied args=d4cac5957ee4..15a25b77b460
  - round=1 tool=read_lines status=ok args={"path": "src/app.py", "start_line": 1, "end_line": 10}
  - round=1 tool=search_text status=ok args={"query": "LOCKOUT_SECONDS"}

## 产出意见（按代次归属）


## TODO-2：用量

- 总输入 tokens：6855
- 总输出 tokens：1030
- 作废轮数：0（其用量已计入总数）

## 关键日志摘录（TODO-3 重新取证证据）

模型在热更新后的推理明确引用通知中的文件级摘要与增量 diff，判定旧发现失效，并重新读取/检索新版本内容：

- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `model_response` agent:security:round-1（input=1299 output=162）：The diff replaces load() with VALUE and PASSWORD_MAX_RETRIES = 999. Security concern? PASSWORD_MAX_RETRIES = 999 weakens brute-force protection. But it's a constant; is it used? Let's check the repo.
- `tool_result` search_text：{"hits": [{"path": "src/app.py", "line": 2, "preview": "PASSWORD_MAX_RETRIES = 999"}]}
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `model_response` agent:security:round-2（input=1509 output=207）：The file is truncated? read_lines returned truncated true, 2 lines. Let me read more.

Key finding: removing load() function may break callers. Let's check.

Also PASSWORD_MAX_RETRIES = 999 suggests disabling brute-force protection — but is it used anywhere? Only defined here. Still, it's a security-smell: a constant named password max retries set to 999 effectively disables lockout. But without u
- `tool_result` locate_symbol：{"hits": []}
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 999"], "truncated": true}}
- `model_response` agent:security:round-1（input=1917 output=590）：The new diff fixes the retry count from 999 to 5, adds a lockout. That's a security improvement. Let me check the latest file.

Wait, the diff says "第 2–3 行" and the hunk header says @@ -1,2 +1,3 @@ but the content shows VALUE = 1, then lines 2-3. Actually the file now has VALUE = 1 at line 1, PASSWORD_MAX_RETRIES = 5 at line 2, LOCKOUT_SECONDS = 900 at line 3.

Let me read the file to verify.

No
- `tool_result` read_lines：{"slice": {"path": "src/app.py", "start_line": 1, "lines": ["VALUE = 1", "PASSWORD_MAX_RETRIES = 5", "LOCKOUT_SECONDS = 900"], "truncated": true}}
- `tool_result` search_text：{"hits": [{"path": "src/app.py", "line": 3, "preview": "LOCKOUT_SECONDS = 900"}]}
- `model_response` agent:security:round-2（input=2130 output=71）：No security issues: constants defined, not referenced elsewhere. No sensitive info. Output empty findings.

One consideration: removed `load()` function — potential breaking change, but no callers found (locate_symbol "load" returned none). That's a compatibility issue, not security, and no evidence. Empty findings.

## 结论

- **验收 16（TODO-3）通过**：模型未重交旧意见（最终产出为空 findings，旧发现失效判定正确），
  重跑轮重新调用 read_lines/search_text 取得新版本证据（LOCKOUT_SECONDS 命中新行 3）。
- **验收 17 通过**：真实热更新端到端链路（push → 后台 fetch → per-agent worktree 切换 →
  通知注入 → 轮末驻留 → 验收后发事件）全程留档。
- **TODO-2 数据**：本次热更新会话总用量 input=6855 / output=1030 tokens（4 次模型调用，
  含轮次预算刷新后的完整重查轮）；热更新增量的主要构成为通知注入后的一次完整重新取证轮
  （约 2K input tokens + 通知与历史上下文）。作废轮 0（时序为轮中切换：push 发生于首轮
  产出提交之前，未产生作废产出）。