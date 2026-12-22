import { Input } from "antd";
import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { apiGet } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { FilterSelect, EllipsisSelect, TaskFeed, TaskListPagination } from "../reviews/TaskFeed";
import { useTasks, type TaskFeedParams } from "../reviews/useTasks";

const STATUS_OPTIONS = [
  { value: "completed", label: "已完成" },
  { value: "unfinished", label: "未完成 / 失败" },
];
const VERDICT_OPTIONS = [
  { value: "green", label: "GREEN" },
  { value: "yellow", label: "YELLOW" },
  { value: "red", label: "RED" },
];
const LIMIT = 50;

/** 入场交错动效索引（配合 index.css 的 .stagger 契约） */
function stagger(index: number): CSSProperties {
  return { ["--stagger-i" as never]: index } as CSSProperties;
}

/** 评审任务菜单：全量任务库——完整分页、项目 / 状态 / 结论 / 关键字筛选。 */
export function TasksPage() {
  const [params, setParams] = useSearchParams();
  const projectId = params.get("project_id") ?? undefined;
  const status = params.get("status") ?? undefined;
  const verdict = params.get("verdict") ?? undefined;
  const keyword = params.get("q") ?? undefined;
  const limit = Number(params.get("limit") ?? LIMIT);
  const offset = Number(params.get("offset") ?? 0);

  const feedParams: TaskFeedParams = {
    range: (params.get("range") ?? "all") as TaskFeedParams["range"],
    status: status as TaskFeedParams["status"],
    verdict: verdict as TaskFeedParams["verdict"],
    project_id: projectId,
    q: keyword,
    limit,
    offset,
  };
  const { data, isFetching, isError, refetch } = useTasks(feedParams);

  const { data: projects } = useQuery({
    queryKey: ["projects", "for-filter"],
    queryFn: () => apiGet<ProjectOut[]>("/api/projects"),
    staleTime: 30_000,
  });

  function patch(next: Record<string, string | undefined>) {
    const search = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === undefined || value === "") {
        search.delete(key);
      } else {
        search.set(key, value);
      }
    }
    setParams(search);
  }

  const [draft, setDraft] = useState(keyword ?? "");

  useEffect(() => {
    setDraft(keyword ?? "");
  }, [keyword]);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (draft !== (keyword ?? "")) patch({ q: draft || undefined, offset: "0" });
    }, 300);
    return () => clearTimeout(timer);
  }, [draft, keyword]);

  function search() {
    patch({ q: draft || undefined, offset: "0" });
  }

  return (
    <div className="page">
      <header className="page-head stagger" style={stagger(0)}>
        <div>
          <h1 className="page-title">全部任务</h1>
          <p className="page-sub">浏览并筛选所有评审任务。</p>
        </div>
      </header>
      <div className="page-toolbar stagger" style={stagger(1)}>
        <EllipsisSelect
          placeholder="全部项目"
          allowClear
          aria-label="项目筛选"
          style={{ minWidth: 180, flex: "1 1 180px", maxWidth: 260 }}
          value={projectId}
          onChange={(value) => patch({ project_id: value ?? undefined, offset: "0" })}
          options={(projects ?? []).map((project) => ({
            value: project.id,
            label: project.name,
          }))}
        />
        <FilterSelect
          label="状态"
          value={status ?? "all"}
          onChange={(value) => patch({ status: value === "all" ? undefined : value, offset: "0" })}
          options={[{ value: "all", label: "全部" }, ...STATUS_OPTIONS]}
        />
        <FilterSelect
          label="结论"
          value={verdict ?? "all"}
          onChange={(value) => patch({ verdict: value === "all" ? undefined : value, offset: "0" })}
          options={[{ value: "all", label: "全部" }, ...VERDICT_OPTIONS]}
        />
        <Input
          placeholder="搜索目标（PR / 文件 / 片段）"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onPressEnter={search}
          style={{ minWidth: 220, flex: "2 1 240px", maxWidth: 360 }}
          allowClear
        />
      </div>
      <div className="stagger" style={stagger(2)}>
        <TaskFeed
          items={data?.items ?? []}
          loading={isFetching}
          error={isError}
          onRetry={() => void refetch()}
          emptyHint={<div>没有匹配的评审任务。<Link to="/quick-reviews?new=1">发起快速评审</Link>或调整筛选。</div>}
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
