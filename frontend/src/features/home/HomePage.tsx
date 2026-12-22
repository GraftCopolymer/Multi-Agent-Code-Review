import { useSearchParams, Link } from "react-router-dom";
import { TaskFeed, FilterSelect, TaskListPagination } from "../reviews/TaskFeed";
import { useTasks, type TaskFeedParams } from "../reviews/useTasks";

const RANGE_OPTIONS = [
  { value: "1d", label: "一天内" },
  { value: "3d", label: "三天内" },
  { value: "7d", label: "一周内" },
  { value: "all", label: "全部" },
];
const STATUS_OPTIONS = [
  { value: "all", label: "全部" },
  { value: "completed", label: "已完成" },
  { value: "unfinished", label: "未完成 / 失败" },
];
const VERDICT_OPTIONS = [
  { value: "all", label: "全部" },
  { value: "green", label: "GREEN" },
  { value: "yellow", label: "YELLOW" },
  { value: "red", label: "RED" },
];
const LIMIT = 50;

/** 入场交错动效：按序号延迟（CSS 变量 --stagger-i） */
function stagger(index: number) {
  return { ["--stagger-i"]: index } as React.CSSProperties;
}

/** 主页：评审工作台仪表盘 —— 问候区 + KPI 概览 + 筛选 + 任务流。状态全部在 URL。默认展示全部时间。 */
export function HomePage() {
  const [params, setParams] = useSearchParams();
  const range = params.get("range") ?? "all";
  const status = params.get("status") ?? "all";
  const verdict = params.get("verdict") ?? "all";
  const limit = Number(params.get("limit") ?? LIMIT);
  const offset = Number(params.get("offset") ?? 0);

  const feedParams: TaskFeedParams = {
    range: range as TaskFeedParams["range"],
    status: status === "all" ? undefined : (status as "completed" | "unfinished"),
    verdict: verdict === "all" ? undefined : (verdict as "green" | "yellow" | "red"),
    limit,
    offset,
  };
  const { data, isFetching, isError, refetch } = useTasks(feedParams);

  // KPI 只统计 useTasks 真实加载的数据，不做假总量
  const items = data?.items ?? [];
  const runningCount = items.filter(
    (item) =>
      item.state === "running" ||
      item.state === "queued" ||
      item.state === "cancelling",
  ).length;
  const greenCount = items.filter((item) => item.conclusion === "green").length;
  const nonGreenCount = items.filter(
    (item) => item.conclusion === "yellow" || item.conclusion === "red",
  ).length;

  function patch(next: Record<string, string>) {
    const search = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === "all" || value === undefined || value === "") {
        search.delete(key);
      } else {
        search.set(key, value);
      }
    }
    setParams(search);
  }

  return (
    <div className="page">
      <section
        className="panel panel--hero panel--pad stagger"
        style={stagger(0)}
      >
        <h1 className="page-title">评审工作台</h1>
        <p className="page-sub">查看近期评审动态，按时间、状态和结论筛选任务。</p>
      </section>
      <div className="kpi-strip stagger" style={stagger(1)}>
        <div className="kpi">
          <div className="kpi-label">评审任务总数</div>
          <div className="kpi-value">{data?.total ?? 0}</div>
          <div className="kpi-hint">按当前筛选结果口径</div>
        </div>
        <div className="kpi kpi--amber">
          <div className="kpi-label">进行中 / 排队</div>
          <div className="kpi-value">{runningCount}</div>
          <div className="kpi-hint">按本页列表统计</div>
        </div>
        <div className="kpi kpi--green">
          <div className="kpi-label">本页 GREEN 结论</div>
          <div className="kpi-value">{greenCount}</div>
          <div className="kpi-hint">按本页列表统计</div>
        </div>
        <div className="kpi kpi--violet">
          <div className="kpi-label">本页非 GREEN 结论</div>
          <div className="kpi-value">{nonGreenCount}</div>
          <div className="kpi-hint">按本页列表统计</div>
        </div>
      </div>
      <div className="page-toolbar stagger" style={stagger(2)}>
        <FilterSelect
          label="时间"
          options={RANGE_OPTIONS}
          value={range}
          onChange={(value) => patch({ range: value, offset: "0" })}
        />
        <FilterSelect
          label="状态"
          options={STATUS_OPTIONS}
          value={status}
          onChange={(value) => patch({ status: value, offset: "0" })}
        />
        <FilterSelect
          label="结果"
          options={VERDICT_OPTIONS}
          value={verdict}
          onChange={(value) => patch({ verdict: value, offset: "0" })}
        />
      </div>
      <div className="stagger" style={stagger(3)}>
        <TaskFeed
          items={items}
          loading={isFetching}
          error={isError}
          onRetry={() => void refetch()}
          emptyHint={
            <div style={{ padding: "16px 0" }}>
              <div>该范围内没有评审任务</div>
              <div style={{ marginTop: 10, display: "flex", gap: 8, justifyContent: "center" }}>
                <Link to="/projects">进入项目</Link>
                <Link to="/quick-reviews?new=1">发起一次快速评审</Link>
              </div>
            </div>
          }
          pagination={
            <TaskListPagination
              total={data?.total ?? 0}
              limit={limit}
              offset={offset}
              onPage={(value) => patch({ offset: String(value) })}
            />
          }
        />
      </div>
    </div>
  );
}
