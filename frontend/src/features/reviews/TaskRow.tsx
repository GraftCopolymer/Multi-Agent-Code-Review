import { taskDisplayTitle } from "./taskDisplay";
import { Link } from "react-router-dom";
import type { CSSProperties } from "react";
import type { TaskViewItem } from "../../api/types";
import { accentStyles, verdictStyles } from "../../theme/tokens";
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

/** 账目行：判定印章（verdictStyles 三色）+ 标题 + 进度条 + 报告链接；样式集中在 TaskFeed.css。 */
export function TaskRow({ item, index = 0 }: { item: TaskViewItem; index?: number }) {
  const { resolved } = useTheme();
  const verdict: Verdict | null =
    item.state === "completed" || item.state === "partial"
      ? (item.conclusion as Verdict | null)
      : null;
  const running = item.state === "running" || item.state === "queued" || item.state === "cancelling";
  const hasReport = item.state === "completed" || item.state === "partial";

  const stamp = stampLabel(item);
  const accent = accentStyles[resolved];
  // 印章颜色走判定三色 token（亮/暗主题），版式（宽度/圆角/字距）交给 .task-stamp
  const stampTone: Record<string, CSSProperties> = {
    GREEN: verdictColor("green", resolved),
    YELLOW: verdictColor("yellow", resolved),
    RED: verdictColor("red", resolved),
    进行中: {
      color: accent.color,
      background: accent.background,
      border: `1px solid ${accent.border}`,
    },
    已失败: verdictColor("red", resolved),
    已取消: {},
  };

  const title = taskDisplayTitle(item);
  const progress = item.progress;
  const progressPct = progress
    ? Math.round((progress.done / progress.total) * 100)
    : 0;

  return (
    <div
      className="task-row stagger"
      style={{ ["--stagger-i"]: index } as CSSProperties}
    >
      {stamp && (
        <span
          data-testid="verdict-stamp"
          className={`task-stamp${stamp === "已取消" ? " task-stamp--cancelled" : ""}`}
          style={stampTone[stamp]}
        >
          {stamp}
        </span>
      )}
      <div className="task-row-main">
        <div className="task-row-title">
          {!item.is_quick && item.project_id && item.project_name && (
            <>
              <Link to={`/projects/${item.project_id}`}>{item.project_name}</Link>
              <span>{" · "}</span>
            </>
          )}
          <span>{title}</span>
        </div>
        <div className="task-row-meta">
          {item.trigger === "webhook" ? "Webhook" : item.trigger === "scheduled" ? "定时计划" : item.is_quick ? "快速评审" : "手动触发"}
          {" · "}
          {item.created_at ? new Date(item.created_at).toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" }) : ""}
        </div>
      </div>
      {progress && running && (
        <div className="task-row-progress">
          <div className="task-row-progress-label">
            {progress.done} / {progress.total} Agent 已完成
          </div>
          <div className="task-row-progress-track">
            <div
              className="task-row-progress-fill"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      )}
      {!running && verdict && item.state === "completed" && (
        <span className="task-row-verdict-copy">
          {item.conclusion === "red" ? "需要处理后合并" : item.conclusion === "yellow" ? "建议评估后合并" : "无需处理"}
        </span>
      )}
      <Link
        to={hasReport ? `/reviews/${item.task_id}` : `/reviews/${item.task_id}/execution`}
        className="task-row-link"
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
