import { useSearchParams } from "react-router-dom";
import { Space } from "antd";
import { Link } from "react-router-dom";
import { TaskFeed, FilterPills, TaskListPagination } from "../reviews/TaskFeed";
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

/** 主页：最近评审任务聚合流（含快速评审），三组筛选 + 分页，状态全部在 URL。默认展示全部时间。 */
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
    <div className="home-page">
      <header className="page-hero">
        <div>
          <h1 className="page-heading">评审工作台</h1>
          <p className="page-description">查看近期评审动态，按时间、状态和结论筛选任务。</p>
        </div>
      </header>
      <Space wrap className="page-toolbar" style={{ marginBottom: 14 }}>
        <FilterPills
          label="时间"
          options={RANGE_OPTIONS}
          value={range}
          onChange={(value) => patch({ range: value, offset: "0" })}
        />
        <FilterPills
          label="状态"
          options={STATUS_OPTIONS}
          value={status}
          onChange={(value) => patch({ status: value, offset: "0" })}
        />
        <FilterPills
          label="结果"
          options={VERDICT_OPTIONS}
          value={verdict}
          onChange={(value) => patch({ verdict: value, offset: "0" })}
        />
      </Space>
      <TaskFeed
        items={data?.items ?? []}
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
  );
}
