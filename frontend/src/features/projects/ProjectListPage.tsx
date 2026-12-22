import { Button, Card, Input, Modal, Space, Typography, theme } from "antd";
import { useNavigate, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { apiGet, apiPost } from "../../api/client";
import type { ProjectOut } from "../../api/types";

/** 项目菜单：列表（我加入的 / 我管理的筛选 + 关键字搜索）与创建对话框。 */
export function ProjectListPage() {
  const { token } = theme.useToken();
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
    <div>
      <Space wrap style={{ marginBottom: 14 }}>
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
          style={{ width: 220 }}
        />
        <Button type="primary" onClick={() => patch({ create: "1" })}>
          + 创建项目
        </Button>
      </Space>

      {isLoading ? (
        <Typography.Text>加载中…</Typography.Text>
      ) : visible.length === 0 ? (
        <Typography.Text type="secondary">
          没有匹配的项目——创建一个，或调整筛选
        </Typography.Text>
      ) : (
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          {visible.map((project) => (
            <Card
              key={project.id}
              hoverable
              style={{ borderRadius: 8 }}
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
                {project.last_verdict
                  ? verdictEmoji(project.last_verdict)
                  : "尚无成功评审"}
              </div>
            </Card>
          ))}
        </Space>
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

function verdictEmoji(verdict: string): string {
  if (verdict === "red") return "🔴 RED";
  if (verdict === "yellow") return "🟡 YELLOW";
  return "🟢 GREEN";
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
