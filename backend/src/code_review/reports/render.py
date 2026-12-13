from code_review.review.contracts import (
    FinalFinding,
    FindingLocation,
    ReviewResult,
    ReviewTask,
)

_DECISION_LABELS = {"merged": "合并", "conflict_resolved": "冲突裁决"}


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
        f"- 任务状态: {task.state.value}",
        f"- 评审状态: {result.state}",
        f"- 综合结论: {result.conclusion.verdict}",
        "",
        "## 覆盖范围",
        "",
        f"- 已评审维度: {_join_roles(result.coverage.attempted)}",
        f"- 成功维度: {_join_roles(result.coverage.succeeded)}",
        f"- 失败维度: {_render_failures(result)}",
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
                f" — {decision.rationale}"
            )
    lines.extend(
        [
            "",
            "## 综合结论",
            "",
            f"{result.conclusion.verdict}：{result.conclusion.rationale}",
            "",
        ]
    )
    return "\n".join(lines)


def _join_roles(roles: tuple) -> str:
    return ", ".join(role.value for role in roles) or "无"


def _render_failures(result: ReviewResult) -> str:
    if not result.coverage.failed:
        return "无"
    return "; ".join(
        f"{failure.agent.value}（{failure.reason}）" for failure in result.coverage.failed
    )


def _render_finding(finding: FinalFinding) -> list[str]:
    return [
        f"### [{finding.severity.value}] {_format_location(finding.location)} — {finding.kind}",
        "",
        f"- 描述: {finding.description}",
        f"- 修改建议: {finding.suggestion}",
        f"- 来源意见: {', '.join(finding.source_ids) or '无'}",
        f"- 关联决策: {', '.join(finding.decision_ids) or '无'}",
        f"- 置信度: {finding.confidence:.2f}",
        "",
    ]


def _format_location(location: FindingLocation) -> str:
    if location.start_line == location.end_line:
        return f"{location.path}:{location.start_line}"
    return f"{location.path}:{location.start_line}-{location.end_line}"
