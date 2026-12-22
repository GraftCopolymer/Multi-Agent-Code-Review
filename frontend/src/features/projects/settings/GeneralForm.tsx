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
const AGENT_DESCRIPTIONS: Record<string, string> = {
  security: "检查输入校验、注入风险、敏感信息泄露以及权限与鉴权问题。",
  logic_boundary: "检查空值、异常路径、循环边界、状态一致性与并发竞态。",
  performance: "检查重复计算、N+1 查询、不必要 I/O、算法复杂度与资源泄漏。",
  conformance: "检查命名、日志、错误码、目录结构以及项目规范文档的符合度。",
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
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 18 }}>
        四个 Agent 会分别从安全、逻辑与边界、性能、规范符合度四个维度独立评审代码。关闭某个开关后，该 Agent 不会参与本项目评审。
      </Typography.Paragraph>
      {AGENTS_LIST.map((key) => (
        <section className="section" key={key}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span className="section-title">{AGENT_LABELS[key]}</span>
            <Switch
              aria-label={`${AGENT_LABELS[key]} 开关`}
              checked={enabled.includes(key)}
              onChange={(v) =>
                setEnabled((cur) =>
                  v ? [...cur, key] : cur.filter((x) => x !== key),
                )
              }
              disabled={project.role === "member"}
            />
          </div>
          <Typography.Paragraph type="secondary" style={{ margin: 0, fontSize: 12.5 }}>
            {AGENT_DESCRIPTIONS[key]}
          </Typography.Paragraph>
          <Input.TextArea
            aria-label={`${AGENT_LABELS[key]} 提示词`}
            rows={4}
            placeholder="留空时使用系统内置提示词"
            value={prompts[key] ?? project.effective_agent_prompts[key] ?? ""}
            onChange={(e) =>
              setPrompts((cur) => ({ ...cur, [key]: e.target.value }))
            }
            disabled={project.role === "member"}
          />
        </section>
      ))}
      <section className="section">
        <span className="section-title">仲裁提示词</span>
        <Input.TextArea
          aria-label="仲裁提示词"
          rows={3}
          value={arbitration}
          onChange={(e) => setArbitration(e.target.value)}
          disabled={project.role === "member"}
        />
        <Typography.Paragraph style={{ margin: 0 }}>
          使用仓库上下文
          <Switch
            checked={useRepo}
            onChange={setUseRepo}
            style={{ marginLeft: 10 }}
            disabled={project.role === "member"}
          />
        </Typography.Paragraph>
      </section>
      <div style={{ marginTop: 18, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <Button
          type="primary"
          loading={saving}
          onClick={() => void save()}
          disabled={project.role === "member"}
        >
          保存配置
        </Button>
        {saved && <Typography.Text type="success">已保存</Typography.Text>}
        {project.role === "member" && (
          <Typography.Text type="secondary">成员角色只读</Typography.Text>
        )}
      </div>
      {error && <Alert type="error" title={error} style={{ marginTop: 10 }} />}
    </div>
  );
}
