import { Button, Collapse, Tag, Typography } from "antd";
import type {
  FindingLocation,
  RawFinding,
  ReviewResult,
} from "../../api/types";

const agentLabels: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};
const decisionLabels = {
  merged: "已合并",
  conflict_resolved: "已裁决",
  dismissed: "已删除",
  kept: "保留独立",
  needs_review: "待复核",
};

export function EvidenceRail({
  result,
  expanded,
  onExpandedChange,
  onLocate,
}: {
  result: ReviewResult;
  expanded: string[];
  onExpandedChange: (keys: string[]) => void;
  onLocate: (location: FindingLocation) => void;
}) {
  const sources = [...result.raw_findings, ...result.superseded_findings];
  function findingDetails(findings: RawFinding[]) {
    return findings.map((finding) => (
      <article className="review-evidence-finding" key={finding.id}>
        <div>
          <Tag>{agentLabels[finding.agent] ?? finding.agent}</Tag>
          <code>{finding.id}</code>
        </div>
        <Button
          type="link"
          className="review-location"
          onClick={() => onLocate(finding.location)}
        >
          {finding.location.path}:{finding.location.start_line}（
          {finding.location.side === "old" ? "旧侧" : "新侧"}）
        </Button>
        <p>{finding.description}</p>
        <p>
          严重程度 {finding.severity} · 置信度{" "}
          {Math.round(finding.confidence * 100)}%
        </p>
        <p>触发条件：{finding.trigger}</p>
        <p>影响：{finding.impact}</p>
        <p>建议：{finding.suggestion}</p>
        {finding.evidence.map((evidence, index) => (
          <Button
            key={index}
            type="link"
            className="review-location"
            onClick={() => onLocate(evidence)}
          >
            证据 {evidence.path}:{evidence.start_line}–{evidence.end_line}（
            {evidence.side === "old" ? "旧侧" : "新侧"}）
          </Button>
        ))}
      </article>
    ));
  }
  return (
    <section aria-label="来源与仲裁">
      {result.arbitration.length === 0 && (
        <Typography.Text type="secondary">
          无仲裁记录，各 Agent 意见独立保留。
        </Typography.Text>
      )}
      <ol className="review-evidence-rail">
        {result.arbitration.map((decision) => (
          <li
            key={decision.id}
            className={`review-decision review-decision-${decision.kind}`}
            data-testid={`decision-${decision.kind}`}
          >
            <span className="review-decision-node" />
            <Typography.Text strong>
              {decisionLabels[decision.kind]}
            </Typography.Text>
            <div className="review-source-chips">
              {decision.source_ids.map((id) => {
                const source = sources.find((finding) => finding.id === id);
                return (
                  <Tag key={id}>
                    {source
                      ? `${agentLabels[source.agent] ?? source.agent} · `
                      : ""}
                    {id}
                  </Tag>
                );
              })}
            </div>
            <p>{decision.rationale}</p>
          </li>
        ))}
      </ol>
      {result.arbitration_failures.map((failure, index) => (
        <p role="alert" key={index}>
          仲裁失败：{failure}
        </p>
      ))}
      <Collapse
        size="small"
        activeKey={expanded}
        onChange={(keys) =>
          onExpandedChange(typeof keys === "string" ? [keys] : keys)
        }
        items={[
          {
            key: "raw",
            label: `原始意见（${result.raw_findings.length}）`,
            children: findingDetails(result.raw_findings),
          },
          {
            key: "superseded",
            label: `已作废意见（${result.superseded_findings.length}）`,
            children: findingDetails(result.superseded_findings),
          },
        ]}
      />
    </section>
  );
}
