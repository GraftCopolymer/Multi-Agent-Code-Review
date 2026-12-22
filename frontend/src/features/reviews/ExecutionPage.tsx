import { Button, Card, Space, Spin, Typography, theme } from "antd";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { apiPost } from "../../api/client";
import { useTaskEvents } from "./useTaskEvents";

const AGENT_LABELS: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};

const STAGES = [
  { key: "created", label: "任务已创建" },
  { key: "agents_started", label: "多 Agent 并行评审" },
  { key: "review_finished", label: "汇总与仲裁" },
  { key: "report_chunk", label: "报告已生成" },
];

const TERMINAL_EVENTS = ["completed", "partial", "failed", "cancelled"];

/** 执行进度页：SSE 实时时间线 + Agent 状态卡 + 取消；终态自动跳报告。 */
export function ExecutionPage() {
  const { token } = theme.useToken();
  const { id } = useParams();
  const navigate = useNavigate();
  const { events, status, agentStatus, retry } = useTaskEvents(id ?? "");

  const [cancelRequested, setCancelRequested] = useState(false);
  const [cancelError, setCancelError] = useState<string>();
  const version = events.findLast((event) => event.event === "target_version_changed");
  const cancelling = cancelRequested || events.some((event) => event.event === "cancelling");
  const terminal = events.find((event) => TERMINAL_EVENTS.includes(event.event));
  const failed = terminal?.event === "failed" || terminal?.event === "cancelled";
  const reportReady = terminal?.event === "completed" || terminal?.event === "partial";

  useEffect(() => {
    if (reportReady) {
      const timer = setTimeout(() => navigate(`/reviews/${id}`, { replace: true }), 1500);
      return () => clearTimeout(timer);
    }
  }, [reportReady, id, navigate]);

  const stageIndex = STAGES.findLastIndex((stage) =>
    events.some((event) => event.event === stage.key),
  );

  async function cancel() {
    if (!id) return;
    setCancelError(undefined);
    setCancelRequested(true);
    try {
      await apiPost(`/api/reviews/${id}/cancel`);
    } catch (error) {
      setCancelRequested(false);
      setCancelError(error instanceof Error ? error.message : "取消失败，请重试。");
    }
  }

  return (
    <div>
      <header className="page-hero execution-page-hero">
        <Typography.Title level={4} className="page-heading" style={{ margin: 0 }}>
          评审执行中
        </Typography.Title>
      </header>
      {status === "error" && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 12 }}>
          <Typography.Text type="danger">进度流中断，以下为已收到的最新状态。</Typography.Text>
          <Button size="small" onClick={retry}>重试</Button>
          <Button size="small" onClick={() => navigate("/home")}>返回主页</Button>
        </div>
      )}
      <Space orientation="vertical" style={{ width: "100%" }} size={16}>
        <div className="execution-stages" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          {STAGES.map((stage, index) => {
            const current = stageIndex === -1 ? 0 : stageIndex;
            const reached = index <= current || reportReady;
            return (
              <div
                key={stage.key}
                className="execution-stage"
                style={{
                  flex: "1 1 140px",
                  minWidth: 0,
                  padding: "8px 12px",
                  borderRadius: 12,
                  border: `1px solid ${reached ? token.colorPrimary : token.colorBorderSecondary}`,
                  fontWeight: index === current ? 650 : 400,
                }}
              >
                {stage.label}
              </div>
            );
          })}
        </div>

        {version && <Typography.Text>评审版本已更新：<code>{String(version.payload.from)}</code> → <code>{String(version.payload.to)}</code></Typography.Text>}
        <Space wrap>
          {Object.entries(AGENT_LABELS).map(([key, label]) => {
            const state = agentStatus[key];
            const count = events.findLast((event) => event.event === "agent_finished" && event.payload.agent === key)?.payload.findings_count;
            const text =
              state === "completed"
                ? typeof count === "number" ? `已完成 · ${count} 条意见` : "已完成"
                : state === "failed"
                  ? "失败"
                  : "评审中";
            return (
              <Card key={key} size="small" className="metric-card" style={{ minWidth: 150 }}>
                <Typography.Text strong>{label}</Typography.Text>
                <div style={{ color: token.colorTextSecondary, fontSize: 12, marginTop: 2 }}>{text}</div>
              </Card>
            );
          })}
        </Space>

        {failed && (
          <Typography.Text type="danger">
            {terminal?.event === "cancelled" ? "任务已取消" : `任务失败${typeof terminal?.payload.reason === "string" ? `：${terminal.payload.reason}` : ""}`}
            {"　"}
            <Button size="small" onClick={() => navigate("/home")}>
              返回主页
            </Button>
          </Typography.Text>
        )}
        {status === "connecting" && <Spin tip="正在连接执行流…" />}
        {!terminal && !failed && status !== "error" && (
          <Button disabled={cancelling} onClick={() => void cancel()}>{cancelling ? "正在取消…" : "终止评审"}</Button>
        )}
        {cancelError && <Typography.Text type="danger">{cancelError}</Typography.Text>}
        {reportReady && (
          <Typography.Text>评审完成，正在打开报告…</Typography.Text>
        )}
      </Space>
    </div>
  );
}
