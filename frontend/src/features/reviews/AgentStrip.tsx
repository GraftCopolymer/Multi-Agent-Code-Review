import { Tag, Typography } from "antd";
import type { ReviewResult } from "../../api/types";

const labels: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};

export function AgentStrip({ result }: { result: ReviewResult }) {
  return (
    <section className="review-agent-strip" aria-label="Agent 覆盖状态">
      <div className="review-section-heading">Agent 覆盖</div>
      {Object.keys(labels).map((agent) => {
        const attempted = result.coverage.attempted.includes(agent);
        const failure = result.coverage.failed.find(
          (item) => item.agent === agent,
        );
        const count = result.raw_findings.filter(
          (finding) => finding.agent === agent,
        ).length;
        const succeeded = result.coverage.succeeded.includes(agent);
        return (
          <div className="review-agent-row" key={agent}>
            <Typography.Text strong>{labels[agent] ?? agent}</Typography.Text>
            <span className="review-agent-count">原始意见 {count} 条</span>
            {failure ? (
              <Tag color="error">失败：{failure.reason}</Tag>
            ) : (
              <Tag color={succeeded ? "success" : "default"}>
                {succeeded ? "已完成" : attempted ? "未完成" : "未启用"}
              </Tag>
            )}
          </div>
        );
      })}
      {!result.coverage.complete && (
        <Typography.Text type="warning">
          覆盖不完整，结论仅基于已完成的 Agent。
        </Typography.Text>
      )}
    </section>
  );
}
