import { Button, Input, Typography } from "antd";
import { useState } from "react";
import { apiPost, apiPut } from "../../../api/client";
import type { ProjectDetail } from "../../../api/types";

/** 仓库配置：先验证再保存；成功展示已链接状态。 */
export function RepositoryForm({
  projectId,
  project,
}: {
  projectId: string;
  project: ProjectDetail;
}) {
  const [owner, setOwner] = useState(project.repository?.owner ?? "");
  const [repo, setRepo] = useState(project.repository?.repo ?? "");
  const [token, setToken] = useState("");
  const [verified, setVerified] = useState(project.repository !== null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function verify() {
    setError(null);
    try {
      await apiPost(`/api/projects/${projectId}/repository/verify`, {
        repository: { owner, repo },
        credentials: { token },
      });
      setVerified(true);
    } catch (exc) {
      setVerified(false);
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "验证失败");
    }
  }

  async function save() {
    if (!verified) {
      setError("请先验证连接");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await apiPut(`/api/projects/${projectId}/repository`, {
        repository: { owner, repo },
        credentials: { token },
      });
      setSaved(true);
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{ maxWidth: 480 }}>
      <Typography.Paragraph>
        {project.repository
          ? `已关联：${project.repository.owner}/${project.repository.repo}`
          : "尚未关联仓库"}
      </Typography.Paragraph>
      <Input
        placeholder="仓库 Owner"
        value={owner}
        onChange={(event) => setOwner(event.target.value)}
        style={{ marginBottom: 8 }}
      />
      <Input
        placeholder="仓库名"
        value={repo}
        onChange={(event) => setRepo(event.target.value)}
        style={{ marginBottom: 8 }}
      />
      <Input.Password
        placeholder="访问令牌（私密仓库需要）"
        value={token}
        onChange={(event) => setToken(event.target.value)}
        style={{ marginBottom: 8 }}
      />
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
      <div style={{ marginTop: 10 }}>
        <Button onClick={() => void verify()}>验证连接</Button>
        <Button type="primary" style={{ marginLeft: 10 }} loading={saving} onClick={() => void save()}>
          保存仓库设置
        </Button>
      </div>
      {saved && (
        <Typography.Text type="success" style={{ display: "block", marginTop: 8 }}>
          已保存
        </Typography.Text>
      )}
    </div>
  );
}
