import { useQuery } from "@tanstack/react-query";
import { Space, Typography } from "antd";
import { Link, useLocation, useParams } from "react-router-dom";
import { apiGet } from "../../../api/client";
import type { ProjectDetail } from "../../../api/types";
import { GeneralForm } from "./GeneralForm";
import { RepositoryForm } from "./RepositoryForm";
import { RulesSection } from "./RulesSection";
import { MembersSection } from "./MembersSection";
import { SchedulesSection } from "./SchedulesSection";
import { WebhookSection } from "./WebhookSection";

const SECTIONS = [
  { key: "general", label: "评审配置" },
  { key: "repository", label: "代码仓库" },
  { key: "rules", label: "团队规范" },
  { key: "members", label: "成员与邀请" },
  { key: "schedules", label: "定时计划" },
  { key: "webhooks", label: "Webhook" },
];

/** 项目设置：6 区块子导航，Member 只读。 */
export function SettingsPage() {
  const { id } = useParams();

  return (
    <SettingsBody projectId={id ?? ""} />
  );
}

function SettingsBody({ projectId }: { projectId: string }) {
  const { data: project, error, isPending } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => apiGet<ProjectDetail>(`/api/projects/${projectId}`),
    retry: false,
  });

  if (isPending) {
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
        {" / 设置"}
      </Typography.Paragraph>
      {project.role === "member" && (
        <Typography.Paragraph>
          <Typography.Text type="secondary">只读访问——成员角色不可修改项目配置</Typography.Text>
        </Typography.Paragraph>
      )}
      <Space>
        {SECTIONS.map((section) => (
          <Typography.Link key={section.key} href={`/projects/${projectId}/settings/${section.key}`}>
            {section.label}
          </Typography.Link>
        ))}
      </Space>
      <div style={{ marginTop: 16 }}>
        <SectionRouter projectId={project.id} project={project} />
      </div>
    </div>
  );
}

function SectionRouter({ projectId, project }: { projectId: string; project: ProjectDetail }) {
  const location = useLocation();
  const tail = location.pathname.split("/").pop() ?? "general";
  if (tail === "repository") return <RepositoryForm projectId={projectId} project={project} />;
  if (tail === "rules") return <RulesSection projectId={projectId} readOnly={project.role === "member"} />;
  if (tail === "members") {
    return (
      <MembersSection
        projectId={projectId}
        readOnly={project.role === "member"}
        canManageMembers={project.role === "owner" || project.role === "admin"}
        canChangeRoles={project.role === "owner" || project.role === "admin"}
        canInvite={project.role === "owner"}
        actorRole={project.role}
      />
    );
  }
  if (tail === "schedules") return <SchedulesSection projectId={projectId} readOnly={project.role === "member"} />;
  if (tail === "webhooks") return <WebhookSection projectId={projectId} readOnly={project.role === "member"} />;
  return <GeneralForm projectId={projectId} project={project} />;
}
