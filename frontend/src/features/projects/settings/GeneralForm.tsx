import { Alert, Button, Input, Switch, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiPatch } from "../../../api/client";
import type { ProjectConfig, ProjectDetail } from "../../../api/types";
const AGENT_LABELS: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};
const AGENTS_LIST = [
  "security",
  "logic_boundary",
  "performance",
  "conformance",
];
export function GeneralForm({
  projectId,
  project,
}: {
  projectId: string;
  project: ProjectDetail;
}) {
  const [enabled, setEnabled] = useState(project.config.enabled_agents);
  const [prompts, setPrompts] = useState(project.config.agent_prompts);
  const [arbitration, setArbitration] = useState(
    project.config.arbitration_prompt ?? "",
  );
  const [useRepo, setUseRepo] = useState(project.config.use_repository_context);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    setEnabled(project.config.enabled_agents);
    setPrompts(project.config.agent_prompts);
    setArbitration(project.config.arbitration_prompt ?? "");
    setUseRepo(project.config.use_repository_context);
  }, [project]);
  async function save() {
    setSaving(true);
    setSaved(false);
    setError("");
    try {
      const config: ProjectConfig = {
        enabled_agents: enabled,
        agent_prompts: prompts,
        arbitration_prompt: arbitration || null,
        use_repository_context: useRepo,
      };
      await apiPatch(`/api/projects/${projectId}/config`, config);
      setSaved(true);
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "保存配置失败");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div style={{ maxWidth: 560 }}>
      {AGENTS_LIST.map((key) => (
        <div key={key} style={{ marginBottom: 10 }}>
          <Typography.Text strong>{AGENT_LABELS[key]}</Typography.Text>
          <Switch
            aria-label={`${AGENT_LABELS[key]} 开关`}
            checked={enabled.includes(key)}
            onChange={(v) =>
              setEnabled((cur) =>
                v ? [...cur, key] : cur.filter((x) => x !== key),
              )
            }
            style={{ marginLeft: 10 }}
            disabled={project.role === "member"}
          />
          <Input.TextArea
            aria-label={`${AGENT_LABELS[key]} 提示词`}
            rows={2}
            placeholder={`${AGENT_LABELS[key]} 默认提示词（留空用内置模板）`}
            value={prompts[key] ?? ""}
            onChange={(e) =>
              setPrompts((cur) => ({ ...cur, [key]: e.target.value }))
            }
            disabled={project.role === "member"}
          />
        </div>
      ))}
      <Typography.Text strong>仲裁提示词</Typography.Text>
      <Input.TextArea
        aria-label="仲裁提示词"
        rows={3}
        value={arbitration}
        onChange={(e) => setArbitration(e.target.value)}
        disabled={project.role === "member"}
      />
      <Typography.Paragraph>
        使用仓库上下文
        <Switch
          checked={useRepo}
          onChange={setUseRepo}
          style={{ marginLeft: 10 }}
          disabled={project.role === "member"}
        />
      </Typography.Paragraph>
      <Button
        type="primary"
        loading={saving}
        onClick={() => void save()}
        disabled={project.role === "member"}
      >
        保存配置
      </Button>
      {saved && <Typography.Text type="success">已保存</Typography.Text>}
      {error && <Alert type="error" title={error} />}
      {project.role === "member" && (
        <Typography.Text type="secondary">成员角色只读</Typography.Text>
      )}
    </div>
  );
}
