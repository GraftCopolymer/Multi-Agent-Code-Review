import { Button, Input, Typography } from "antd";
import { useState } from "react";
import { apiPost, apiPut } from "../../../api/client";
import type { ProjectDetail, RepositoryLink } from "../../../api/types";

/** 仓库配置：先验证再保存；成功展示已链接状态。 */
export function RepositoryForm({
  projectId,
  project,
  readOnly = project.role === "member",
}: {
  projectId: string;
  project: ProjectDetail;
  readOnly?: boolean;
}) {
  const [owner, setOwner] = useState(project.repository?.owner ?? "");
  const [repo, setRepo] = useState(project.repository?.repo ?? "");
  const [token, setToken] = useState("");
  const [verified, setVerified] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);
  const currentValues = JSON.stringify([owner, repo, token]);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [savedRepository, setSavedRepository] = useState<RepositoryLink | null>(
    null,
  );
  const linkedRepository = savedRepository ?? project.repository;
  const [error, setError] = useState<string | null>(null);

  async function verify() {
    setError(null);
    setVerifying(true);
    setVerified(null);
    try {
      await apiPost(`/api/projects/${projectId}/repository/verify`, {
        repository: { owner, repo },
        credentials: { token },
      });
      setVerified(currentValues);
    } catch (exc) {
      setVerified(null);
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "验证失败");
    } finally {
      setVerifying(false);
    }
  }

  async function save() {
    if (readOnly || verifying || verified !== currentValues) {
      setError("请先验证连接");
      return;
    }
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const linked = await apiPut<RepositoryLink>(
        `/api/projects/${projectId}/repository`,
        {
          repository: { owner, repo },
          credentials: { token },
        },
      );
      setSavedRepository(linked);
      setSaved(true);
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      <Typography.Paragraph>
        {linkedRepository
          ? `已关联：${linkedRepository.owner}/${linkedRepository.repo}`
          : "尚未关联仓库"}
      </Typography.Paragraph>
      {readOnly && <Typography.Text type="secondary">只读访问</Typography.Text>}
      <section className="section" style={{ marginTop: 14 }}>
        <span className="section-title">仓库连接</span>
        <Input
          placeholder="仓库 Owner"
          value={owner}
          onChange={(event) => setOwner(event.target.value)}
          disabled={readOnly}
        />
        <Input
          placeholder="仓库名"
          value={repo}
          onChange={(event) => setRepo(event.target.value)}
          disabled={readOnly}
        />
        <Input.Password
          placeholder="访问令牌（私密仓库需要）"
          value={token}
          onChange={(event) => setToken(event.target.value)}
          disabled={readOnly}
        />
      </section>
      {error && (
        <Typography.Text type="danger" style={{ display: "block", marginTop: 10 }}>
          {error}
        </Typography.Text>
      )}
      <div style={{ marginTop: 10, display: "flex", gap: 10, flexWrap: "wrap" }}>
        <Button
          onClick={() => void verify()}
          loading={verifying}
          disabled={readOnly || !owner.trim() || !repo.trim()}
        >
          验证连接
        </Button>
        <Button
          type="primary"
          loading={saving}
          onClick={() => void save()}
          disabled={readOnly || verifying || verified !== currentValues}
        >
          保存仓库设置
        </Button>
      </div>
      {saved && (
        <Typography.Text
          type="success"
          style={{ display: "block", marginTop: 8 }}
        >
          已保存
        </Typography.Text>
      )}
    </div>
  );
}
