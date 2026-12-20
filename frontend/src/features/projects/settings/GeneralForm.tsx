import { Button, Input, Switch, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiPatch } from "../../../api/client";
import type { ProjectConfig, ProjectDetail } from "../../../api/types";

const AGENT_LABELS: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
};

/** 评审配置：Agent 开关、默认提示词、仓库上下文开关。 */
export function GeneralForm({
  projectId,
  project,
}: {
  projectId: string;
  project: ProjectDetail;
}) {
  const [enabled, setEnabled] = useState<string[]>(project.config.enabled_agents);
  const [prompts, setPrompts] = useState<Record<string, string>>(project.config.agent_prompts);
  const [useRepo, setUseRepo] = useState(project.config.use_repository_context);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setEnabled(project.config.enabled_agents);
    setPrompts(project.config.agent_prompts);
    setUseRepo(project.config.use_repository_context);
  }, [project]);

  async function save() {
    setSaving(true);
    setSaved(false);
    try {
      const config: ProjectConfig = {
        enabled_agents: enabled,
        agent_prompts: prompts,
        arbitration_prompt: project.config.arbitration_prompt,
        use_repository_context: useRepo,
      };
      await apiPatch(`/api/projects/${projectId}/config`, config);
      setSaved(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{ maxWidth: 560 }}>
      {AGENTS_LIST.map((agent) => (
        <div key={agent.key} style={{ marginBottom: 10 }}>
          <Typography.Text strong>{AGENT_LABELS[agent.key] ?? agent.key}</Typography.Text>
          <Switch
            aria-label={`${AGENT_LABELS[agent.key]} 开关`}
            checked={enabled.includes(agent.key)}
            onChange={(checked) =>
              setEnabled((current) =>
                checked ? [...current, agent.key] : current.filter((key) => key !== agent.key),
              )
            }
            style={{ marginLeft: 10 }}
            disabled={project.role === "member"}
          />
          <Input.TextArea
            rows={2}
            placeholder={`${AGENT_LABELS[agent.key]} 默认提示词（留空用内置模板）`}
            value={prompts[agent.key] ?? ""}
            onChange={(event) =>
              setPrompts((current) => ({ ...current, [agent.key]: event.target.value }))
            }
            style={{ marginTop: 6 }}
            disabled={project.role === "member"}
          />
        </div>
      ))}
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
      {saved && (
        <Typography.Text type="success" style={{ marginLeft: 10 }}>
          已保存
        </Typography.Text>
      )}
      {project.role === "member" && (
        <Typography.Text type="secondary" style={{ marginLeft: 10 }}>
          成员角色只读
        </Typography.Text>
      )}
    </div>
  );
}

const AGENTS_LIST = [
  { key: "security" },
  { key: "logic_boundary" },
  { key: "performance" },
  { key: "conformance" },
];
