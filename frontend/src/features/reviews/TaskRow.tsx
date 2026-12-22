import { theme } from "antd";
import { taskDisplayTitle } from "./taskDisplay";
import { Link } from "react-router-dom";
import type { CSSProperties } from "react";
import type { TaskViewItem } from "../../api/types";
import { verdictStyles } from "../../theme/tokens";
import { useTheme } from "../../theme/context";

type Verdict = "green" | "yellow" | "red";

function stampLabel(item: TaskViewItem): string | null {
  if (item.state === "running" || item.state === "queued" || item.state === "cancelling") {
    return "进行中";
  }
  if (item.state === "failed") return "已失败";
  if (item.state === "cancelled") return "已取消";
  return (item.conclusion as Verdict | null)?.toUpperCase() ?? null;
}

export function TaskRow({ item }: { item: TaskViewItem }) {
  const { resolved } = useTheme();
  const { token: antdToken } = theme.useToken();
  const verdict: Verdict | null =
    item.state === "completed" || item.state === "partial"
      ? (item.conclusion as Verdict | null)
      : null;
  const running = item.state === "running" || item.state === "queued" || item.state === "cancelling";
  const hasReport = item.state === "completed" || item.state === "partial";

  const stamp = stampLabel(item);
  const stampColor: Record<string, CSSProperties> = {
    GREEN: verdictColor("green", resolved),
    YELLOW: verdictColor("yellow", resolved),
    RED: verdictColor("red", resolved),
    进行中: {
      color: resolved === "dark" ? "#7C93F0" : "#2C4FC4",
      background: resolved === "dark" ? "#232C44" : "#EEF1FB",
      border: resolved === "dark" ? "#34406B" : "#C4D0F2",
    },
    已失败: verdictColor("red", resolved),
    已取消: { color: antdToken.colorTextSecondary, background: "transparent", border: antdToken.colorBorder },
  };

  const title = taskDisplayTitle(item);

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: "10px 12px",
        padding: "11px 16px",
        borderBottom: `1px solid ${antdToken.colorBorderSecondary}`,
      }}
    >
      {stamp && (
        <span
          data-testid="verdict-stamp"
          style={{
            flex: "none",
            width: 74,
            textAlign: "center",
            padding: "4px 0",
            borderRadius: 5,
            fontWeight: 650,
            fontSize: 12.5,
            letterSpacing: 1,
            ...stampColor[stamp],
          }}
        >
          {stamp}
        </span>
      )}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontWeight: 600, fontSize: 13.5 }}>
          {!item.is_quick && item.project_id && item.project_name && (
            <>
              <Link to={`/projects/${item.project_id}`}>{item.project_name}</Link>
              <span>{" · "}</span>
            </>
          )}
          <span>{title}</span>
        </div>
        <div style={{ color: antdToken.colorTextSecondary, fontSize: 12, marginTop: 1 }}>
          {item.trigger === "webhook" ? "Webhook" : item.trigger === "scheduled" ? "定时计划" : item.is_quick ? "快速评审" : "手动触发"}
          {" · "}
          {item.created_at ? new Date(item.created_at).toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" }) : ""}
        </div>
      </div>
      {item.progress && running && (
        <div style={{ width: 120, textAlign: "right" }}>
          <div style={{ fontSize: 11.5, color: antdToken.colorTextSecondary }}>
            {item.progress.done} / {item.progress.total} Agent 已完成
          </div>
          <div style={{ height: 4, background: antdToken.colorBorderSecondary, borderRadius: 999, marginTop: 3 }}>
            <div
              style={{
                height: "100%",
                width: `${Math.round((item.progress.done / item.progress.total) * 100)}%`,
                background: resolved === "dark" ? "#7C93F0" : "#2C4FC4",
              }}
            />
          </div>
        </div>
      )}
      {!running && verdict && item.state === "completed" && (
        <span style={{ color: antdToken.colorTextSecondary, fontSize: 12.5 }}>
          {item.conclusion === "red" ? "需要处理后合并" : item.conclusion === "yellow" ? "建议评估后合并" : "无需处理"}
        </span>
      )}
      <Link
        to={hasReport ? `/reviews/${item.task_id}` : `/reviews/${item.task_id}/execution`}
        style={{ color: resolved === "dark" ? "#7C93F0" : "#2C4FC4", fontSize: 12.5, whiteSpace: "nowrap" }}
      >
        {hasReport ? "查看报告" : "查看进度"}
      </Link>
    </div>
  );
}

function verdictColor(verdict: Verdict, resolved: "light" | "dark"): CSSProperties {
  const palette = verdictStyles[resolved][verdict];
  return { color: palette.color, background: palette.background, border: `1px solid ${palette.border}` };
}
