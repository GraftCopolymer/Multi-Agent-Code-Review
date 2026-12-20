import { Typography, Tabs } from "antd";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { apiGet } from "../../api/client";
import type { ProjectDetail, TaskViewItem } from "../../api/types";
import { TaskRow } from "../reviews/TaskRow";
import { NewReviewForm } from "./NewReviewForm";

/** 项目页：面包屑 + 三个 tab（任务历史 / 发起评审 / 设置）。 */
/** 项目页：面包屑 + 三个 tab（任务历史 / 发起评审 / 设置）。 */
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
      <Tabs
        items={[
          { key: "tasks", label: "任务历史", children: <ProjectTasksTab projectId={project.id} /> },
          { key: "new", label: "发起评审", children: <NewReviewForm projectId={project.id} /> },
          { key: "settings", label: "设置", children: <Placeholder label="设置（Task 17–19）" /> },
        ]}
      />
    </div>
  );
}

export function ProjectTasksTab({ projectId }: { projectId?: string }) {
  const { data } = useQuery({
    queryKey: ["project-reviews", projectId],
    queryFn: () =>
      apiGet<{ items: TaskViewItem[]; total: number }>(
        `/api/projects/${projectId ?? ""}/reviews`,
      ),
  });
  const items = data?.items ?? [];
  if (items.length === 0) {
    return <Typography.Text type="secondary">还没有评审任务——点击"发起评审"开始</Typography.Text>;
  }
  return (
    <div style={{ border: "1px solid rgba(0,0,0,0.1)", borderRadius: 8, overflow: "hidden" }}>
      {items.map((item) => (
        <TaskRow key={item.task_id} item={item} />
      ))}
    </div>
  );
}

function Placeholder({ label }: { label: string }) {
  return <Typography.Text type="secondary">{label}</Typography.Text>;
}
