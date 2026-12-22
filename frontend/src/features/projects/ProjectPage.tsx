import { Tabs, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ForbiddenPage, NotFoundPage } from "../../app/FallbackPages";
import { apiGet } from "../../api/client";
import type { Paginated, ProjectDetail, TaskOut } from "../../api/types";
import { TaskFeed, TaskListPagination } from "../reviews/TaskFeed";

/** 项目页：顶栏承载面包屑；内容区 Tabs 承载任务历史 / 发起评审 / 设置。 */
export function ProjectPage() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { data: project, error, isLoading } = useQuery({
    queryKey: ["project", id],
    queryFn: () => apiGet<ProjectDetail>(`/api/projects/${id}`),
    retry: false,
  });

  if (isLoading) {
    return <Typography.Text>加载中…</Typography.Text>;
  }
  if (error || !project) {
    const detail = (error as { detail?: string })?.detail;
    return (error as { status?: number })?.status === 403
      ? <ForbiddenPage detail={detail} />
      : <div><NotFoundPage /><Typography.Text type="danger">{detail ?? "项目不存在"}</Typography.Text></div>;
  }

  const activeKey = location.pathname.includes("/settings")
    ? "settings"
    : location.pathname.endsWith("/new")
      ? "new"
      : "tasks";
  const base = `/projects/${project.id}`;

  return (
    <div className="project-page page">
      <nav className="panel panel--pad project-navigation">
        <Tabs
          activeKey={activeKey}
          onChange={(key) =>
            navigate(key === "settings" ? `${base}/settings/general` : `${base}/${key}`)
          }
          items={[
            { key: "tasks", label: "任务历史" },
            { key: "new", label: "发起评审" },
            { key: "settings", label: "设置" },
          ]}
        />
      </nav>
      <Outlet />
    </div>
  );
}

export function ProjectTasksTab({ projectId }: { projectId?: string } = {}) {
  const params = useParams();
  const id = projectId ?? params.id;
  const [search, setSearch] = useSearchParams();
  const requestedLimit = Number(search.get("limit"));
  const requestedOffset = Number(search.get("offset"));
  const limit = Number.isSafeInteger(requestedLimit) && requestedLimit >= 1 && requestedLimit <= 200 ? requestedLimit : 50;
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? requestedOffset : 0;
  const { data, isPending, error } = useQuery({
    queryKey: ["project-reviews", id, limit, offset],
    queryFn: () => apiGet<Paginated<TaskOut>>(`/api/projects/${id}/reviews`, { limit, offset }),
    enabled: Boolean(id),
  });
  if (error) return <Typography.Text type="danger">{error.message}</Typography.Text>;

  const pagination = (
    <TaskListPagination total={data?.total ?? 0} limit={limit} offset={offset} onPage={(value) => {
      const next = new URLSearchParams(search);
      if (value > 0) next.set("offset", String(value));
      else next.delete("offset");
      setSearch(next);
    }} />
  );
  return (
    <TaskFeed
      items={(data?.items ?? []).map((item) => ({ ...item, project_id: id ?? null, project_name: null, is_quick: false, progress: null }))}
      loading={isPending}
      emptyHint={<>还没有评审任务。<Link to="../new">发起评审</Link>{offset > 0 && pagination}</>}
      pagination={pagination}
    />
  );
}
