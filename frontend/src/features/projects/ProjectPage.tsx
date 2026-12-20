import { Space, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useParams } from "react-router-dom";
import { apiGet } from "../../api/client";
import type { ProjectDetail, TaskViewItem } from "../../api/types";
import { TaskRow } from "../reviews/TaskRow";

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
    return <Typography.Text type="danger">{detail ?? "项目不存在"}</Typography.Text>;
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
  const { data } = useQuery({
    queryKey: ["project-reviews", id],
    queryFn: () => apiGet<{ items: TaskViewItem[]; total: number }>(`/api/projects/${id ?? ""}/reviews`),
    enabled: Boolean(id),
  });
  const items = data?.items ?? [];
  if (items.length === 0) {
    return <Typography.Text type="secondary">还没有评审任务——点击“发起评审”开始</Typography.Text>;
  }
  return (
    <div style={{ border: "1px solid rgba(0,0,0,0.1)", borderRadius: 8, overflow: "hidden" }}>
      {items.map((item) => (
        <TaskRow key={item.task_id} item={item} />
      ))}
    </div>
  );
}
