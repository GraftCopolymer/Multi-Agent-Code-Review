from code_review.review.contracts import (
    AgentRole,
    Coverage,
    FinalFinding,
    FindingLocation,
    ReviewResult,
    ReviewTask,
)

_DECISION_LABELS = {
    "merged": "合并",
    "conflict_resolved": "冲突裁决",
    "dismissed": "删除",
    "kept": "保留独立",
    "needs_review": "待复核",
}


def render_markdown(task: ReviewTask, result: ReviewResult) -> str:
    lines = [
        "# 代码评审报告",
        "",
        "## 任务信息",
        "",
        f"- 任务 ID: {task.id}",
        f"- 触发方式: {task.trigger}",
        f"- 代码来源: {task.source}",
        f"- 评审对象: {task.target.kind} {task.target.object_key}",
        f"- 评审版本: {result.version}",
        *([f"- 评审基线 (merge base): {result.merge_base}"] if result.merge_base else []),
        f"- 任务状态: {task.state.value}",
        f"- 评审状态: {result.state}",
        f"- 综合结论: {result.conclusion.verdict}",
        "",
        "## 覆盖范围",
        "",
        f"- 已评审维度: {_join_roles(result.coverage.attempted)}",
        f"- 成功维度: {_join_roles(result.coverage.succeeded)}",
        f"- 失败维度: {_render_failures(result)}",
        *_input_coverage_lines(result.coverage),
        *([f"- 查证次数: {len(result.tool_events)} 次"] if result.tool_events else []),
        *(
            [
                "- 热更新: {} 次（{}）".format(
                    len(result.reloads),
                    "; ".join(
                        f"{r.from_head[:8]}→{r.to_head[:8]} {r.status}" for r in result.reloads
                    ),
                )
            ]
            if result.reloads
            else []
        ),
        *(
            [
                "- **输入已截断: 保留 "
                f"{round(result.input_ratio * 100)}%（{result.input_bytes} 字节 / "
                f"预算 {result.input_budget} 字节）**"
            ]
            if result.input_truncated
            else []
        ),
        "",
        "## 最终问题",
        "",
    ]
    if not result.final_findings:
        lines.append("未发现需要处理的问题。")
    else:
        for finding in result.final_findings:
            lines.extend(_render_finding(finding))
    lines.extend(["", "## 仲裁记录", ""])
    if not result.arbitration:
        lines.append("无仲裁记录。")
    else:
        for decision in result.arbitration:
            label = _DECISION_LABELS.get(decision.kind, decision.kind)
            lines.append(
                f"- {decision.id}（{label}）：处理 {', '.join(decision.source_ids)}"
                f" — {_flatten(decision.rationale)}"
            )
    if result.arbitration_failures:
        lines.extend(["", "### 仲裁失败记录", ""])
        for failure in result.arbitration_failures:
            lines.append(f"- {_flatten(failure)}")
    lines.extend(
        [
            "",
            "## 综合结论",
            "",
            f"{result.conclusion.verdict}：{_flatten(result.conclusion.rationale)}",
            "",
        ]
    )
    return "\n".join(lines)


def _flatten(text: str) -> str:
    """模型输出中的换行会破坏 Markdown 行结构，压平为单行。"""
    return " ".join(text.split())


def _join_roles(roles: tuple[AgentRole, ...]) -> str:
    return ", ".join(role.value for role in roles) or "无"


def _render_failures(result: ReviewResult) -> str:
    if not result.coverage.failed:
        return "无"
    return "; ".join(
        f"{failure.agent.value}（{failure.reason}）" for failure in result.coverage.failed
    )


def _input_coverage_lines(coverage: Coverage) -> list[str]:
    if coverage.input_files_declared is None:
        return []
    if coverage.input_complete:
        return [f"- 输入完整性: 完整（{coverage.input_files_declared} 个变更文件）"]
    return [
        "- 输入完整性: 部分覆盖"
        f"（diff 含 {coverage.input_files_in_diff} 个文件，"
        f"来源声明 {coverage.input_files_declared} 个）"
    ]


def _render_finding(finding: FinalFinding) -> list[str]:
    title = (
        f"### [{finding.severity.value}] {_format_location(finding.location)}"
        f" — {_flatten(finding.kind)}"
    )
    return [
        title,
        "",
        f"- 描述: {_flatten(finding.description)}",
        f"- 修改建议: {_flatten(finding.suggestion)}",
        f"- 来源意见: {', '.join(finding.source_ids) or '无'}",
        f"- 关联决策: {', '.join(finding.decision_ids) or '无'}",
        f"- 置信度: {finding.confidence:.2f}",
        "",
    ]


def _format_location(location: FindingLocation) -> str:
    suffix = " (old)" if location.side == "old" else ""
    if location.start_line == location.end_line:
        return f"`{location.path}:{location.start_line}`{suffix}"
    return f"`{location.path}:{location.start_line}-{location.end_line}`{suffix}"
