import { useQuery } from "@tanstack/react-query";
import { Alert, Segmented, Skeleton, Typography } from "antd";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { apiGet } from "../../../api/client";
import type { ProjectDetail } from "../../../api/types";
import { ForbiddenPage, NotFoundPage } from "../../../app/FallbackPages";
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

/** 项目设置：顶栏承载面包屑；内容区 Segmented 承载 6 区块子导航，Member 只读。 */
export function SettingsPage() {
  const { id } = useParams();

  return <SettingsBody projectId={id ?? ""} />;
}

function SettingsBody({ projectId }: { projectId: string }) {
  const location = useLocation();
  const navigate = useNavigate();
  const {
    data: project,
    error,
    isPending,
  } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => apiGet<ProjectDetail>(`/api/projects/${projectId}`),
    retry: false,
  });

  if (isPending) {
    return (
      <div className="page" role="status" aria-label="正在加载项目设置">
        <div className="panel panel--pad">
          <Skeleton active title={{ width: "25%" }} paragraph={{ rows: 5, width: ["68%", "55%", "62%", "48%", "40%"] }} />
        </div>
      </div>
    );
  }
  if (error || !project) {
    const status = (error as { status?: number })?.status;
    if (status === 403) return <ForbiddenPage />;
    if (status === 404) return <NotFoundPage />;
    return (
      <Alert
        type="error"
        title={(error as { detail?: string })?.detail ?? "项目加载失败"}
      />
    );
  }

  const activeSection =
    SECTIONS.find((section) => location.pathname.endsWith(`/${section.key}`))?.key ?? "general";

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1 className="page-title">设置</h1>
          <p className="page-sub">管理项目评审策略、仓库和协作权限。</p>
        </div>
        {project.role === "member" && (
          <Typography.Text type="secondary">
            只读访问——成员角色不可修改项目配置
          </Typography.Text>
        )}
      </header>
      <div className="page-toolbar">
        <Segmented
          value={activeSection}
          onChange={(value) =>
            navigate(`/projects/${projectId}/settings/${value as string}${location.search}`)
          }
          options={SECTIONS.map((section) => ({
            value: section.key,
            label: section.label,
          }))}
        />
      </div>
      <section className="panel panel--pad">
        <SectionRouter
          key={project.id}
          projectId={project.id}
          project={project}
        />
      </section>
    </div>
  );
}

function SectionRouter({
  projectId,
  project,
}: {
  projectId: string;
  project: ProjectDetail;
}) {
  const location = useLocation();
  if (
    location.pathname.endsWith("/settings") ||
    location.pathname.endsWith("/settings/")
  )
    return (
      <Navigate
        replace
        to={`/projects/${projectId}/settings/general${location.search}`}
      />
    );
  const tail = location.pathname.split("/").pop() ?? "general";
  if (tail === "repository")
    return <RepositoryForm projectId={projectId} project={project} />;
  if (tail === "rules")
    return (
      <RulesSection
        projectId={projectId}
        readOnly={project.role === "member"}
      />
    );
  if (tail === "members") {
    return (
      <MembersSection
        projectId={projectId}
        readOnly={project.role === "member"}
        canManageMembers={project.role === "owner" || project.role === "admin"}
        canChangeRoles={project.role === "owner"}
        canInvite={project.role === "owner"}
        actorRole={project.role}
      />
    );
  }
  if (tail === "schedules")
    return (
      <SchedulesSection
        projectId={projectId}
        projectConfig={project.config}
        readOnly={project.role === "member"}
      />
    );
  if (tail === "webhooks")
    return (
      <WebhookSection
        projectId={projectId}
        readOnly={project.role === "member"}
      />
    );
  return <GeneralForm projectId={projectId} project={project} />;
}
