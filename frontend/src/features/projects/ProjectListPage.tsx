import { App, Button, Card, Empty, Input, Modal, Skeleton, Space, Typography, theme } from "antd";
import { useNavigate, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { apiGet, apiPost } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { verdictStyles } from "../../theme/tokens";
import { useTheme } from "../../theme/context";

/** 项目菜单：列表（我加入的 / 我管理的筛选 + 关键字搜索）与创建对话框。 */
export function ProjectListPage() {
  const { token } = theme.useToken();
  /** 入场交错动效索引（配合 index.css 的 .stagger 契约） */
  const stagger = (index: number): CSSProperties =>
    ({ ["--stagger-i" as never]: index }) as CSSProperties;
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const scope = params.get("scope") ?? "joined";
  const keyword = params.get("q") ?? "";
  const createOpen = params.get("create") === "1";
  const [draft, setDraft] = useState(keyword);

  useEffect(() => setDraft(keyword), [keyword]);
  useEffect(() => {
    const timer = setTimeout(() => {
      if (draft !== keyword) patch({ q: draft || undefined });
    }, 300);
    return () => clearTimeout(timer);
  }, [draft, keyword]);

  const { data: projects, isLoading } = useQuery({
    queryKey: ["projects", scope, keyword],
    queryFn: () => apiGet<ProjectOut[]>("/api/projects"),
    placeholderData: keepPreviousData,
  });

  const visible = (projects ?? []).filter((project) => {
    const managed = project.role === "owner" || project.role === "admin";
    if (scope === "managed" && !managed) return false;
    if (keyword && !project.name.includes(keyword)) return false;
    return true;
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

  return (
    <div className="page">
      <header className="page-head stagger" style={stagger(0)}>
        <div>
          <h1 className="page-title">项目</h1>
          <p className="page-sub">管理已加入的项目和评审范围。</p>
        </div>
      </header>
      <div className="page-toolbar stagger" style={stagger(1)}>
        <Button
          type={scope === "joined" ? "primary" : "text"}
          style={{ borderRadius: 999 }}
          onClick={() => patch({ scope: "joined" })}
        >
          我加入的
        </Button>
        <Button
          type={scope === "managed" ? "primary" : "text"}
          style={{ borderRadius: 999 }}
          onClick={() => patch({ scope: "managed" })}
        >
          我管理的
        </Button>
        <Input.Search
          placeholder="搜索项目名…"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          style={{ minWidth: 200, flex: "1 1 220px", maxWidth: 340 }}
        />
        <Button type="primary" onClick={() => patch({ create: "1" })}>
          + 创建项目
        </Button>
      </div>

      {isLoading ? (
        <Space orientation="vertical" style={{ width: "100%" }} size={10} role="status" aria-label="正在加载项目">
          {Array.from({ length: 3 }, (_, index) => (
            <Card key={index} className="panel panel--pad" styles={{ body: { padding: 0 } }}>
              <Skeleton active title={{ width: "30%" }} paragraph={{ rows: 2, width: ["55%", "40%"] }} />
            </Card>
          ))}
        </Space>
      ) : visible.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <span style={{ color: token.colorTextSecondary }}>
              没有匹配的项目——创建一个，或调整筛选
            </span>
          }
          style={{ padding: "24px 0" }}
        />
      ) : (
        <div className="panel-grid">
          {visible.map((project, index) => (
            <Card
              key={project.id}
              hoverable
              className="panel panel--pad project-list-card stagger"
              style={{
                ...stagger(index),
                borderRadius: "var(--radius-panel)",
                transition:
                  "box-shadow var(--motion-base) ease, border-color var(--motion-base) ease, transform var(--motion-base) ease",
              }}
              styles={{ body: { padding: 0 } }}
              onClick={() => navigate(`/projects/${project.id}`)}
            >
              <Typography.Text strong style={{ fontSize: 14 }}>
                {project.name}
              </Typography.Text>
              <Typography.Text style={{ marginLeft: 10 }}>
                {roleLabel(project.role)}
              </Typography.Text>
              <div style={{ color: token.colorTextSecondary, fontSize: 12, marginTop: 4 }}>
                {project.repository ? `${project.repository.owner}/${project.repository.repo}` : "未关联仓库"}
                {" · "}
                {project.rules_version ? `规范 v${project.rules_version}` : "未上传规范"}
                {" · "}
                {project.task_count} 个任务
              </div>
              <div style={{ color: token.colorTextSecondary, fontSize: 12 }}>
                最近任务：
                {project.last_verdict ? (
                  <VerdictDot verdict={project.last_verdict} />
                ) : (
                  "尚无成功评审"
                )}
              </div>
            </Card>
          ))}
        </div>
      )}

      <CreateProjectDialog
        open={createOpen}
        onClose={() => patch({ create: undefined })}
        onCreated={(id) => navigate(`/projects/${id}`)}
      />
    </div>
  );
}

function roleLabel(role: string): string {
  if (role === "owner") return "Owner";
  if (role === "admin") return "Admin";
  return "Member";
}

/** 判定色圆点徽标（颜色即结论；不用 emoji，避免跨平台字形不一致） */
export function VerdictDot({ verdict }: { verdict: string }) {
  const { resolved } = useTheme();
  const palette =
    verdictStyles[resolved][verdict as keyof (typeof verdictStyles)["light"]];
  if (!palette) return <span>{verdict.toUpperCase()}</span>;
  return (
    <span
      aria-label={`最近判定 ${verdict.toUpperCase()}`}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        marginLeft: 6,
        color: palette.color,
        fontWeight: 600,
      }}
    >
      <span
        aria-hidden
        style={{
          width: 8,
          height: 8,
          borderRadius: "50%",
          background: palette.background,
          border: `1.5px solid ${palette.color}`,
        }}
      />
      {verdict.toUpperCase()}
    </span>
  );
}

export function CreateProjectDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { message } = App.useApp();

  async function create() {
    if (!name.trim()) {
      setError("请输入项目名称");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const project = await apiPost<{ id: string }>("/api/projects", { name: name.trim() });
      setName("");
      message.success("项目已创建");
      onCreated(project.id);
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "创建失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title="创建项目"
      open={open}
      onCancel={onClose}
      footer={[
        <Button key="cancel" onClick={onClose}>
          取消
        </Button>,
        <Button key="create" type="primary" loading={submitting} onClick={() => void create()}>
          创建并进入项目
        </Button>,
      ]}
    >
      <Input placeholder="项目名称" value={name} onChange={(event) => setName(event.target.value)} />
      {error && (
        <Typography.Text type="danger" style={{ marginTop: 8, display: "block" }}>
          {error}
        </Typography.Text>
      )}
    </Modal>
  );
}
