import { Button, Card, Collapse, Space, Spin, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { apiGet, ApiError, apiText } from "../../api/client";
import type { ReviewResult, TaskOut } from "../../api/types";
import { verdictStyles } from "../../theme/tokens";
import { useTheme } from "../../theme/context";
import { CodePanel } from "./CodePanel";
import { DiffDrawer } from "./DiffDrawer";

const DECISION_LABELS: Record<string, string> = {
  merged: "已合并",
  conflict_resolved: "已裁决",
  dismissed: "已删除",
  kept: "保留独立",
  needs_review: "待复核",
};

const SEVERITY_LABELS: Record<string, string> = {
  critical: "CRITICAL",
  high: "HIGH",
  medium: "MEDIUM",
  low: "LOW",
};

/** 结果报告页：判定印章、Agent 条、最终问题、证据轨道、代码定位、diff 与下载。 */
export function ResultPage() {
  const { id } = useParams();
  const { resolved } = useTheme();
  const [diffOpen, setDiffOpen] = useState(false);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [selectedLine, setSelectedLine] = useState<number | null>(null);

  const taskQuery = useQuery({
    queryKey: ["review-task", id],
    queryFn: () => apiGet<TaskOut>(`/api/reviews/${id}`),
    retry: false,
  });
  const resultQuery = useQuery({
    queryKey: ["result", id],
    queryFn: () => apiGet<ReviewResult>(`/api/reviews/${id}/result`),
    retry: false,
  });

  if (resultQuery.isPending) {
    return <Spin style={{ display: "block", margin: "60px auto" }} />;
  }
  if (resultQuery.isError) {
    const detail = (resultQuery.error as ApiError).detail;
    return (
      <Typography.Text type="danger">
        {detail ?? "评审结果尚未生成"}
      </Typography.Text>
    );
  }
  const result = resultQuery.data;
  const verdict = result.conclusion.verdict;
  const verdictColor = verdictStyles[resolved][verdict === "red" ? "red" : verdict === "yellow" ? "yellow" : "green"];

  const verdictTexts: Record<string, string> = {
    red: "需要处理后才能合并",
    yellow: "建议评估后合并",
    green: "评审完整，无需处理",
  };

  async function downloadReport() {
    const report = await apiText(`/api/reviews/${id}/report.md`);
    const blob = new Blob([report], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `review-${id}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div>
      <div style={{ display: "flex", gap: 18, marginBottom: 18 }}>
        <div
          data-testid="verdict-seal"
          style={{
            flex: "none",
            width: 92,
            height: 92,
            borderRadius: 10,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            border: `2px solid ${verdictColor.border}`,
            background: verdictColor.background,
            color: verdictColor.color,
            transform: "rotate(-2deg)",
          }}
        >
          <div style={{ fontSize: 24, fontWeight: 700, letterSpacing: 4 }}>{verdict.toUpperCase()}</div>
          <div style={{ fontSize: 11, color: "rgba(0,0,0,0.45)" }}>{verdictTexts[verdict]}</div>
        </div>
        <div style={{ flex: 1, paddingTop: 4 }}>
          <Typography.Title level={4} style={{ marginTop: 0 }}>
            评审报告
          </Typography.Title>
          <Space wrap style={{ color: "rgba(0,0,0,0.45)", fontSize: 12.5 }}>
            <span>{result.version}</span>
            {taskQuery.data?.trigger && <span>触发：{taskQuery.data.trigger}</span>}
            {taskQuery.data?.source && <span>来源：{taskQuery.data.source}</span>}
            {taskQuery.data?.target_object_key && <span>{taskQuery.data.target_object_key}</span>}
            <span>
              覆盖 {result.coverage.succeeded.length} / {result.coverage.attempted.length} Agent
            </span>
            <span>
              Token {result.usage.input_tokens.toLocaleString()} 入 /{" "}
              {result.usage.output_tokens.toLocaleString()} 出
            </span>
            {result.reloads.length > 0 && <span>热更新 {result.reloads.length} 次</span>}
          </Space>
          <div style={{ marginTop: 12 }}>
            <Space>
              <Button type="primary" onClick={() => void downloadReport()}>
                下载 Markdown 报告
              </Button>
              <Button onClick={() => setDiffOpen(true)}>查看 diff</Button>
            </Space>
          </div>
        </div>
      </div>

      <Space wrap style={{ marginBottom: 14 }}>
        {result.coverage.attempted.map((agent) => (
          <Card key={agent} size="small" style={{ minWidth: 140 }}>
            <Typography.Text strong>{AGENT_LABELS[agent] ?? agent}</Typography.Text>
            <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12 }}>
              意见 {result.raw_findings.filter((f) => f.agent === agent).length} 条
            </div>
          </Card>
        ))}
      </Space>

      <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
        <div style={{ flex: 1.2, minWidth: 0 }}>
          <Card title={`最终问题（${result.final_findings.length}）`}>
            {result.final_findings.length === 0 && (
              <Typography.Text type="secondary">未发现需要处理的问题。</Typography.Text>
            )}
            {result.final_findings.map((finding) => (
              <div key={finding.id} style={{ marginBottom: 12 }}>
                <Space size={8}>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      padding: "1px 7px",
                      borderRadius: 3,
                      color: verdictColorText(finding.severity),
                    }}
                  >
                    {SEVERITY_LABELS[finding.severity]}
                  </span>
                  <Button
                    type="link"
                    style={{ height: "auto", padding: 0, fontWeight: 600, whiteSpace: "normal" }}
                    onClick={() => {
                      setSelectedFile(finding.location.path);
                      setSelectedLine(finding.location.start_line);
                    }}
                  >
                    {finding.description}
                  </Button>
                  <Typography.Text code>
                    {finding.location.path}:{finding.location.start_line}
                  </Typography.Text>
                </Space>
                <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12.5, marginTop: 2 }}>
                  建议：{finding.suggestion}
                </div>
                <div style={{ fontSize: 11.5, color: "rgba(0,0,0,0.45)", marginTop: 6 }}>
                  来源：{finding.source_ids.join(", ") || "无"}
                </div>
              </div>
            ))}
          </Card>
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <Card title="来源与仲裁" style={{ marginBottom: 14 }}>
            {result.arbitration.length === 0 && (
              <Typography.Text type="secondary">无仲裁记录——各 Agent 意见相互独立保留。</Typography.Text>
            )}
            {result.arbitration.map((decision) => (
              <div key={decision.id} style={{ marginBottom: 10, paddingLeft: 14, position: "relative" }}>
                <span
                  style={{
                    position: "absolute",
                    left: 0,
                    top: 8,
                    width: 9,
                    height: 9,
                    borderRadius: "50%",
                    background: decision.kind === "merged" || decision.kind === "conflict_resolved" ? "#2C4FC4" : "transparent",
                    border: "2px solid #2C4FC4",
                  }}
                />
                <Typography.Text strong>
                  {DECISION_LABELS[decision.kind] ?? decision.kind}
                </Typography.Text>
                <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12 }}>
                  处理：{decision.source_ids.join(", ")} — {decision.rationale}
                </div>
              </div>
            ))}
            {result.arbitration_failures.length > 0 && (
              <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12 }}>
                仲裁失败 {result.arbitration_failures.length} 条
              </div>
            )}
            <Collapse
              size="small"
              items={[
                {
                  key: "raw",
                  label: `原始意见（${result.raw_findings.length}）`,
                  children: result.raw_findings.map((finding) => (
                    <div key={finding.id} style={{ marginBottom: 8 }}>
                      <Typography.Text strong>{AGENT_LABELS[finding.agent] ?? finding.agent}</Typography.Text>
                      <Typography.Text code style={{ marginLeft: 8 }}>
                        {finding.location.path}:{finding.location.start_line}
                      </Typography.Text>
                      <div>{finding.description}</div>
                    </div>
                  )),
                },
                {
                  key: "superseded",
                  label: `已作废意见（${result.superseded_findings.length}）`,
                  children: result.superseded_findings.map((finding) => (
                    <div key={finding.id} style={{ marginBottom: 8 }}>
                      <Typography.Text>{AGENT_LABELS[finding.agent] ?? finding.agent}</Typography.Text>
                      <div>{finding.description}</div>
                    </div>
                  )),
                },
              ]}
            />
          </Card>
          <Card title="代码定位">
            <CodePanel
              taskId={id ?? ""}
              snapshots={result.file_snapshots}
              onFileSelected={setSelectedFile}
              selected={selectedFile}
              selectedLine={selectedLine}
            />
          </Card>
        </div>
      </div>

      <DiffDrawer
        open={diffOpen}
        taskId={id ?? ""}
        onClose={() => setDiffOpen(false)}
        truncated={result.input_truncated}
        ratio={result.input_ratio}
      />
    </div>
  );
}

function verdictColorText(severity: string): string {
  if (severity === "critical" || severity === "high") return "#C0392B";
  if (severity === "medium") return "#B7791F";
  return "rgba(0,0,0,0.45)";
}

const AGENT_LABELS: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};
