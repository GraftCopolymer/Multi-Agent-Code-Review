import { Button, Card, Space, Spin, Typography } from "antd";
import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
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
  { key: "report", label: "报告已生成" },
];

const TERMINAL_EVENTS = ["completed", "partial", "failed", "cancelled"];

/** 执行进度页：SSE 实时时间线 + Agent 状态卡 + 取消；终态自动跳报告。 */
export function ExecutionPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { events, status, agentStatus, retry } = useTaskEvents(id ?? "");

  const terminal = events.find((event) => TERMINAL_EVENTS.includes(event.event));
  const failed = terminal?.event === "failed" || terminal?.event === "cancelled";
  const reportReady = terminal?.event === "completed" || terminal?.event === "partial";

  useEffect(() => {
    if (reportReady) {
      const timer = setTimeout(() => navigate(`/reviews/${id}`, { replace: true }), 1500);
      return () => clearTimeout(timer);
    }
  }, [reportReady, id, navigate]);

  const stageIndex = STAGES.findIndex((stage) =>
    events.some((event) => event.event === stage.key),
  );

  async function cancel() {
    if (!id) return;
    const { apiPost } = await import("../../api/client");
    await apiPost(`/api/reviews/${id}/cancel`);
  }

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        评审执行中
      </Typography.Title>
      {status === "error" && (
        <Typography.Text type="danger">
          进度流中断{"　"}
          <Button size="small" onClick={retry}>
            重试
          </Button>
        </Typography.Text>
      )}
      <Space direction="vertical" style={{ width: "100%" }} size={16}>
        <div style={{ display: "flex", gap: 10 }}>
          {STAGES.map((stage, index) => {
            const reached = index <= (stageIndex === -1 ? 0 : stageIndex) || (reportReady && true);
            return (
              <div
                key={stage.key}
                style={{
                  flex: 1,
                  padding: "8px 12px",
                  borderRadius: 6,
                  border: `1px solid ${index <= (stageIndex === -1 ? 0 : stageIndex) ? "#2C4FC4" : "rgba(0,0,0,0.1)"}`,
                  fontWeight: index === (stageIndex === -1 ? 0 : stageIndex) ? 650 : 400,
                }}
              >
                {stage.label}
              </div>
            );
          })}
        </div>

        <Space wrap>
          {Object.entries(AGENT_LABELS).map(([key, label]) => {
            const state = agentStatus[key];
            const text =
              state === "completed"
                ? "已完成"
                : state === "failed"
                  ? "失败"
                  : "评审中";
            return (
              <Card key={key} size="small" style={{ minWidth: 150 }}>
                <Typography.Text strong>{label}</Typography.Text>
                <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12, marginTop: 2 }}>{text}</div>
              </Card>
            );
          })}
        </Space>

        {failed && (
          <Typography.Text type="danger">
            {terminal?.event === "cancelled" ? "任务已取消" : "任务失败"}
            {"　"}
            <Button size="small" onClick={() => navigate("/home")}>
              返回主页
            </Button>
          </Typography.Text>
        )}
        {status === "connecting" && <Spin />}
        {!terminal && !failed && status !== "error" && (
          <Button onClick={() => void cancel()}>终止评审</Button>
        )}
        {reportReady && (
          <Typography.Text>评审完成，正在打开报告…</Typography.Text>
        )}
      </Space>
    </div>
  );
}
