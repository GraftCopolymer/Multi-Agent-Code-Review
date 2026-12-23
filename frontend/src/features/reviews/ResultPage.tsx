import "./ResultPage.css";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Collapse, Drawer, Spin, Tag, Typography } from "antd";
import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { apiGet, ApiError, apiText } from "../../api/client";
import type {
  FinalFinding,
  ReviewResult,
  TaskDetailOut,
} from "../../api/types";
import { AgentStrip } from "./AgentStrip";
import { CodePanel } from "./CodePanel";
import { DiffDrawer } from "./DiffDrawer";
import { EvidenceRail } from "./EvidenceRail";
import { VerdictSeal } from "./VerdictSeal";
import { taskDisplayTitle } from "./taskDisplay";

const agentLabels: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};
const severityLabels: Record<string, string> = {
  critical: "CRITICAL",
  high: "HIGH",
  medium: "MEDIUM",
  low: "LOW",
};

function sourceAgents(
  finding: FinalFinding,
  sourceMap: Map<string, string>,
): string[] {
  return [
    ...new Set(
      finding.source_ids.flatMap((id) => {
        const agent = sourceMap.get(id);
        return agent ? [agent] : [];
      }),
    ),
  ];
}

export function ResultPage() {
  const { id = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const selectedFile = searchParams.get("file");
  const line = Number(searchParams.get("line"));
  const selectedLine = Number.isSafeInteger(line) && line > 0 ? line : null;
  const end = Number(searchParams.get("end"));
  const selectedLineEnd =
    Number.isSafeInteger(end) && end > 0 && selectedLine !== null ? Math.max(end, selectedLine) : null;
  const collapsedGroups = (searchParams.get("collapsed") ?? "")
    .split(",")
    .filter(Boolean);
  const selectedSide = searchParams.get("side") === "old" ? "old" : "new";
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloaded, setDownloaded] = useState(false);

  const resultQuery = useQuery({
    queryKey: ["review-result", id],
    queryFn: () => apiGet<ReviewResult>(`/api/reviews/${id}/result`),
    retry: false,
  });

  const taskQuery = useQuery({
    queryKey: ["review-task", id],
    queryFn: () => apiGet<TaskDetailOut>(`/api/reviews/${id}`),
    retry: false,
  });
  const result = resultQuery.data;

  const findingCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const finding of result?.final_findings ?? []) {
      counts[finding.location.path] = (counts[finding.location.path] ?? 0) + 1;
    }
    return counts;
  }, [result]);
  const groupedFindings = useMemo(() => {
    const groups: { path: string; findings: NonNullable<typeof result>['final_findings'] }[] = [];
    for (const finding of result?.final_findings ?? []) {
      const last = groups[groups.length - 1];
      if (last && last.path === finding.location.path) last.findings.push(finding);
      else groups.push({ path: finding.location.path, findings: [finding] });
    }
    return groups;
  }, [result]);
  const multiFile = (result?.file_snapshots.length ?? 0) > 1;
  const statusLabels: Record<string, string> = {
  added: "新增",
  modified: "已变更",
  deleted: "已删除",
  removed: "已删除",
  renamed: "已重命名",
  copied: "已复制",
};

const statusLabelOf = (path: string) => {
    const snapshot = result?.file_snapshots.find((item) => item.path === path);
    return snapshot ? statusLabels[snapshot.status] ?? snapshot.status : null;
  };
  const agentsSummary = result
    ? `Agent 覆盖 · ${result.coverage.succeeded.length}/${result.coverage.attempted.length} 已完成 · 原始意见 ${result.raw_findings.length} 条${
        result.coverage.failed.length
          ? ` · ${result.coverage.failed.length} 个失败维度`
          : " · 无失败维度"
      }`
    : "Agent 覆盖";

  const diffOpen = searchParams.get("diff") === "1";
  const detailOpen = searchParams.get("detail") === "1";

  function updatedSearch(updates: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    Object.entries(updates).forEach(([key, value]) =>
      value === null ? next.delete(key) : next.set(key, value),
    );
    return next;
  }
  function updateSearch(updates: Record<string, string | null>) {
    setSearchParams(updatedSearch(updates));
  }
  function locate(
    path: string,
    line: number,
    side: "old" | "new" = "new",
    end?: number,
  ) {
    updateSearch({
      file: path,
      line: String(line),
      end: end !== undefined && end > line ? String(end) : null,
      side: side === "new" ? null : side,
    });
  }
  function locateFinding(finding: FinalFinding) {
    locate(
      finding.location.path,
      finding.location.start_line,
      finding.location.side,
      finding.location.end_line,
    );
  }
  function findingArticle(finding: FinalFinding, index: number) {
    const agents = sourceAgents(finding, sourceMap);
    const decisions = finding.decision_ids.flatMap(
      (id) => decisionMap.get(id) ?? [],
    );
    return (
      <article
        className="review-finding stagger"
        key={finding.id}
        style={{ ["--stagger-i"]: index } as CSSProperties}
      >
        <div className="review-finding-title">
          <span
            className={`review-severity review-severity-${finding.severity}`}
          >
            {severityLabels[finding.severity]}
          </span>
          <Button type="link" onClick={() => locateFinding(finding)}>
            {finding.description}
          </Button>
        </div>
        <Button
          type="link"
          className="review-location"
          onClick={() => locateFinding(finding)}
        >
          {finding.location.path}:{finding.location.start_line}–
          {finding.location.end_line}（
          {finding.location.side === "old" ? "旧侧" : "新侧"}）
        </Button>
        <p>建议：{finding.suggestion}</p>
        <div
          className="review-source-chips review-finding-meta"
          aria-label="来源 Agent"
        >
          来源 Agent：
          {agents.length
            ? agents.map((agent) => (
                <Tag key={agent}>{agentLabels[agent] ?? agent}</Tag>
              ))
            : "未知"}
        </div>
        <div className="review-finding-meta">
          仲裁依据：
          {decisions.map((decision) => decision.rationale).join("；") ||
            "无独立仲裁记录"}
        </div>
      </article>
    );
  }
  async function downloadReport() {
    setDownloadError(null);
    setDownloaded(false);
    setDownloading(true);
    try {
      const report = await queryClient.fetchQuery({
        queryKey: ["review-report", id],
        queryFn: () => apiText(`/api/reviews/${id}/report.md`),
        staleTime: 0,
        retry: false,
      });
      const url = URL.createObjectURL(
        new Blob([report], { type: "text/markdown;charset=utf-8" }),
      );
      try {
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `review-${id}.md`;
        document.body.append(anchor);
        try {
          anchor.click();
        } finally {
          anchor.remove();
        }
        setDownloaded(true);
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
      }
    } catch (error) {
      setDownloadError(
        (error as { detail?: string }).detail ?? "报告下载失败，请稍后重试。",
      );
    } finally {
      setDownloading(false);
    }
  }
  function openDrawer(key: "diff" | "detail", open: boolean) {
    updateSearch({ [key]: open ? "1" : null });
  }

  if (resultQuery.isPending)
    return (
      <div className="review-loading">
        <Spin tip="正在读取报告…" />
      </div>
    );
  if (resultQuery.isError || !result) {
    const error = resultQuery.error as ApiError;
    return (
      <Alert
        type="error"
        showIcon
        title={
          error?.status === 404
            ? "评审结果尚未生成"
            : (error?.detail ?? "无法读取评审结果，请刷新重试。")
        }
      />
    );
  }
  const snapshots = result.file_snapshots;
  const sourceMap = new Map(
    [...result.superseded_findings, ...result.raw_findings].map(
      ({ id, agent }) => [id, agent],
    ),
  );
  const decisionMap = new Map(
    result.arbitration.map((decision) => [decision.id, decision]),
  );
  return (
    <main className="page review-report review-report-fixed">
      <header
        className="panel panel--hero panel--pad review-report-header stagger"
        style={{ ["--stagger-i"]: 0 } as CSSProperties}
      >
        <VerdictSeal key={id} verdict={result.conclusion.verdict} />
        <div className="review-report-heading">
          <h1 className="page-title">
            {taskQuery.data ? taskDisplayTitle(taskQuery.data) : "评审报告"}
          </h1>
          <div className="review-report-meta">
            <code>评审版本 {result.version}</code>
            {taskQuery.data?.trigger && (
              <span>触发：{taskQuery.data.trigger}</span>
            )}
            {taskQuery.data?.source && (
              <span>来源：{taskQuery.data.source}</span>
            )}
            <span>
              覆盖：{result.coverage.succeeded.length}/
              {result.coverage.attempted.length} Agent
            </span>
            <span>
              Token：{result.usage.input_tokens.toLocaleString()} 入 /{" "}
              {result.usage.output_tokens.toLocaleString()} 出
            </span>
            <span>热更新：{result.reloads.length} 次</span>
          </div>
          <p className="review-report-rationale">{result.conclusion.rationale}</p>
          <div className="review-report-actions">
            <Button
              type="primary"
              loading={downloading}
              onClick={() => void downloadReport()}
            >
              下载 Markdown 报告
            </Button>
            <Button onClick={() => updateSearch({ diff: "1", detail: null })}>
              查看 diff
            </Button>
            <Link
              className="review-detail-link"
              to={{ search: `?${updatedSearch({ detail: "1", diff: null })}` }}
            >
              任务详情
            </Link>
          </div>
          {downloaded && (
            <Typography.Text type="success">
              已下载 Markdown 报告
            </Typography.Text>
          )}
          {downloadError && (
            <Typography.Text type="danger" role="alert">
              {downloadError}
            </Typography.Text>
          )}
        </div>
      </header>

      <Collapse
        className="review-agents-collapse stagger"
        style={{ ["--stagger-i"]: 1 } as CSSProperties}
        items={[
          {
            key: "agents",
            label: agentsSummary,
            children: <AgentStrip result={result} />,
          },
        ]}
      />
      <div
        className="review-report-columns stagger"
        style={{ ["--stagger-i"]: 2 } as CSSProperties}
      >
        <Card
          className="panel review-col"
          title={`最终问题（${result.final_findings.length}）`}
        >
          <div className="review-col-body">
          {result.final_findings.length === 0 && (
            <Typography.Text type="secondary">
              未发现需要处理的问题。
            </Typography.Text>
          )}
          {!multiFile &&
            result.final_findings.map((finding, index) =>
              findingArticle(finding, index),
            )}
          {multiFile &&
            groupedFindings.map((group) => {
              const collapsed = collapsedGroups.includes(group.path);
              const status = statusLabelOf(group.path);
              return (
                <div
                  key={`group-${group.path}`}
                  className={`review-fgroup${selectedFile === group.path ? " is-active" : ""}`}
                >
                  <div
                    className="review-fgroup-head"
                    role="button"
                    tabIndex={0}
                    onClick={() =>
                      updateSearch({
                        file: group.path,
                        line: null,
                        end: null,
                        collapsed: null,
                      })
                    }
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        updateSearch({
                          file: group.path,
                          line: null,
                          end: null,
                          collapsed: null,
                        });
                      }
                    }}
                  >
                    <span
                      className="review-fgroup-arrow"
                      role="button"
                      tabIndex={0}
                      aria-label={collapsed ? "展开该文件的意见" : "折叠该文件的意见"}
                      onClick={(event) => {
                        event.stopPropagation();
                        updateSearch({
                          collapsed: collapsed
                            ? collapsedGroups.filter((p) => p !== group.path).join(",") || null
                            : [...collapsedGroups, group.path].join(","),
                        });
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.stopPropagation();
                          updateSearch({
                            collapsed: collapsed
                              ? collapsedGroups.filter((p) => p !== group.path).join(",") || null
                              : [...collapsedGroups, group.path].join(","),
                          });
                        }
                      }}
                    >
                      {collapsed ? "▶" : "▼"}
                    </span>
                    <code className="review-fgroup-path">{group.path}</code>
                    {status && <span className="review-fgroup-status">{status}</span>}
                    <span className="review-fgroup-count">{group.findings.length} 条</span>
                  </div>
                  {!collapsed && (
                    <div className="review-fgroup-body">
                      {group.findings.map((finding, index) => findingArticle(finding, index))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </Card>
        <Card className="panel review-col" title="代码定位">
          <div className="review-col-body review-col-body--flush">
            <CodePanel
              taskId={id}
              snapshots={snapshots}
              selected={selectedFile}
              selectedLine={selectedLine}
              selectedLineEnd={selectedLineEnd}
              selectedSide={selectedSide}
              findingCounts={findingCounts}
              onFileSelected={(path) =>
                updateSearch({ file: path, line: null, side: null })
              }
            />
          </div>
        </Card>
        <Card className="panel review-col" title="来源与仲裁">
          <div className="review-col-body">
            <EvidenceRail
              result={result}
              expanded={(searchParams.get("evidence") ?? "")
                .split(",")
                .filter(Boolean)}
              onExpandedChange={(keys) =>
                updateSearch({ evidence: keys.length ? keys.join(",") : null })
              }
              onLocate={(location) =>
                locate(location.path, location.start_line, location.side)
              }
            />
          </div>
        </Card>
      </div>

      <DiffDrawer
        open={diffOpen}
        taskId={id}
        onClose={() => openDrawer("diff", false)}
        truncated={result.input_truncated}
        ratio={result.input_ratio}
      />
      <Drawer
        title="任务详情"
        open={detailOpen}
        onClose={() => openDrawer("detail", false)}
      >
        {taskQuery.isPending && <Spin tip="正在读取任务详情…" />}
        {taskQuery.isError && (
          <Alert
            type="error"
            showIcon
            title={
              (taskQuery.error as { detail?: string }).detail ??
              "任务详情读取失败，请重试。"
            }
          />
        )}
        {taskQuery.data && (
          <dl className="review-task-details">
            <dt>任务 ID</dt>
            <dd>
              <code>{taskQuery.data.task_id}</code>
            </dd>
            <dt>状态</dt>
            <dd>{taskQuery.data.state}</dd>
            <dt>触发方式</dt>
            <dd>{taskQuery.data.trigger}</dd>
            <dt>来源</dt>
            <dd>{taskQuery.data.source}</dd>
            <dt>发起人</dt>
            <dd>
              <code>{taskQuery.data.requested_by ?? "系统"}</code>
            </dd>
            <dt>目标</dt>
            <dd>{taskQuery.data.target_object_key}</dd>
            <dt>版本</dt>
            <dd>
              <code>{taskQuery.data.target_version}</code>
            </dd>
            <dt>项目</dt>
            <dd>
              {taskQuery.data.project_id ? (
                <Link to={`/projects/${taskQuery.data.project_id}`}>
                  {taskQuery.data.project_id}
                </Link>
              ) : (
                "快速评审"
              )}
            </dd>
            <dt>创建时间</dt>
            <dd>{taskQuery.data.created_at ?? "未记录"}</dd>
            <dt>开始时间</dt>
            <dd>{taskQuery.data.started_at ?? "未开始"}</dd>
            <dt>结束时间</dt>
            <dd>{taskQuery.data.ended_at ?? "未结束"}</dd>
            <dt>目标类型</dt>
            <dd>{taskQuery.data.target_kind}</dd>
            <dt>配置快照</dt>
            <dd>
              <pre>
                {JSON.stringify(taskQuery.data.config_snapshot, null, 2)}
              </pre>
            </dd>
          </dl>
        )}
      </Drawer>
    </main>
  );
}
