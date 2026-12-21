import { Space, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useParams, useSearchParams } from "react-router-dom";
import { ForbiddenPage, NotFoundPage } from "../../app/FallbackPages";
import { apiGet } from "../../api/client";
import type { Paginated, ProjectDetail, TaskOut } from "../../api/types";
import { TaskFeed, TaskListPagination } from "../reviews/TaskFeed";

/** 项目页：面包屑 + URL 驱动的任务历史 / 发起评审 / 设置页签。 */
export function ProjectPage() {
  const { id } = useParams();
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

  return (
    <div>
      <Typography.Paragraph style={{ marginBottom: 10 }}>
        <Link to="/home">主页</Link>
        {" / "}
        <Link to="/projects">项目</Link>
        {" / "}
        <Typography.Text strong>{project.name}</Typography.Text>
      </Typography.Paragraph>
      <Space style={{ marginBottom: 16 }}>
        <NavLink to={`/projects/${project.id}/tasks`}>任务历史</NavLink>
        <NavLink to={`/projects/${project.id}/new`}>发起评审</NavLink>
        <NavLink to={`/projects/${project.id}/settings/general`}>设置</NavLink>
      </Space>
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
