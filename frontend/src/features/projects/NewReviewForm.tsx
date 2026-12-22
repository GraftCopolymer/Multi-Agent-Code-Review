import { Alert, Button, Collapse, Input, Radio, Select, Space, Switch, Typography, Upload } from "antd";
import { useState } from "react";
import type { CSSProperties } from "react";
import { useNavigate } from "react-router-dom";
import type { UploadFile } from "antd";
import { useQuery } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../api/client";

type Source = "pull_request" | "files" | "snippet";

interface AgentToggle {
  key: string;
  label: string;
}

const AGENTS: AgentToggle[] = [
  { key: "security", label: "安全" },
  { key: "logic_boundary", label: "逻辑与边界" },
  { key: "performance", label: "性能" },
  { key: "conformance", label: "规范符合度" },
];

const AGENT_DESCRIPTIONS: Record<string, string> = {
  security: "检查输入校验、注入风险、敏感信息泄露以及权限与鉴权问题。",
  logic_boundary: "检查空值、异常路径、循环边界、状态一致性与并发竞态。",
  performance: "检查重复计算、N+1 查询、不必要 I/O、算法复杂度与资源泄漏。",
  conformance: "检查命名、日志、错误码、目录结构以及项目规范文档的符合度。",
};

/** 入场交错动效索引（配合 index.css 的 .stagger 契约） */
function stagger(index: number): CSSProperties {
  return { ["--stagger-i" as never]: index } as CSSProperties;
}

/** 项目内发起评审：来源三选一 + 临时策略覆盖（Agent 开关 / 提示词 / 上下文等级）。 */
export function NewReviewForm({ projectId }: { projectId: string }) {
  const navigate = useNavigate();
  const [source, setSource] = useState<Source>("snippet");
  const [snippet, setSnippet] = useState("");
  const [pullRequest, setPullRequest] = useState("");
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [uploadIds, setUploadIds] = useState<string[]>([]);
  const [contextLevel, setContextLevel] = useState<"diff" | "files" | "repository" | null>(null);
  const [enabledAgents, setEnabledAgents] = useState<string[]>(AGENTS.map((a) => a.key));
  const [promptOverrides, setPromptOverrides] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const { data: project } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => apiGet<{ effective_agent_prompts: Record<string, string> }>(`/api/projects/${projectId}`),
    staleTime: 30_000,
  });

  async function submit() {
    const sources = [snippet.trim(), pullRequest.trim(), uploadIds.length > 0];
    if (sources.filter(Boolean).length !== 1) {
      setError("请选择一个代码来源（粘贴片段、上传文件或 PR 链接）");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {};
      if (source === "snippet" && snippet.trim()) {
        payload.snippet = snippet;
      } else if (source === "pull_request" && pullRequest.trim()) {
        payload.pull_request = pullRequest.trim();
      } else if (source === "files" && uploadIds.length > 0) {
        payload.upload_ids = uploadIds;
      }
      if (contextLevel !== null) {
        payload.context_level = contextLevel;
      }
      payload.enabled_agents = enabledAgents;
      const overrides = Object.fromEntries(
        Object.entries(promptOverrides).filter(
          ([key, value]) =>
            value.trim() && value !== project?.effective_agent_prompts[key],
        ),
      );
      payload.prompt_overrides = overrides;
      const task = await apiPost<{ task_id: string }>(
        `/api/projects/${projectId}/reviews`,
        payload,
      );
      navigate(`/reviews/${task.task_id}/execution`);
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "提交失败，请稍后重试");
      setSubmitting(false);
    }
  }

  async function upload(options: {
    file: unknown;
    onSuccess?: (result?: unknown) => void;
    onError?: (error: Error) => void;
  }): Promise<void> {
    try {
      setUploadError(null);
      const formData = new FormData();
      formData.append("file", options.file as File);
      const ref = await apiPost<{ upload_id: string; filename: string }>(
        "/api/uploads",
        formData,
        { project_id: projectId },
      );
      setUploadIds((current) => [...current, ref.upload_id]);
      setFiles((current) => [
        ...current,
        { uid: ref.upload_id, name: ref.filename, status: "done" } as UploadFile,
      ]);
      options.onSuccess?.();
    } catch (exc) {
      const error = exc instanceof Error ? exc : new Error("上传失败，请重试");
      setUploadError(`上传失败，${error.message}。可重新选择文件重试。`);
      options.onError?.(error);
    }
  }

  return (
    <div className="new-review-form" style={{ maxWidth: 720 }}>
      <section className="section stagger" style={stagger(0)}>
        <h3 className="section-title">代码来源（三选一）</h3>
        <Radio.Group
          value={source}
          onChange={(event) => {
            const next = event.target.value as Source;
            setSource(next);
            if (next !== "pull_request" && contextLevel === "repository") setContextLevel(null);
          }}
          options={[
            { value: "pull_request", label: "GitHub PR" },
            { value: "files", label: "上传文件" },
            { value: "snippet", label: "粘贴片段" },
          ]}
        />
        <Space orientation="vertical" style={{ width: "100%" }} size={10}>
          {source === "pull_request" && (
            <Input placeholder="https://github.com/owner/repo/pull/7" value={pullRequest} onChange={(event) => setPullRequest(event.target.value)} />
          )}
          {source === "snippet" && (
            <Input.TextArea
              placeholder="粘贴代码片段…"
              value={snippet}
              onChange={(event) => setSnippet(event.target.value)}
              rows={8}
            />
          )}
          {source === "files" && (
            <Upload
              multiple
              customRequest={(options) => {
                void upload({
                  file: options.file,
                  onSuccess: (result: unknown) => options.onSuccess?.(result),
                  onError: options.onError,
                });
              }}
              fileList={files}
              onRemove={(file) => {
                setFiles((current) => current.filter((item) => item.uid !== file.uid));
                setUploadIds((current) => current.filter((id) => id !== file.uid));
              }}
            >
              <Button aria-label="选择文件">选择文件</Button>
            </Upload>
          )}
        </Space>
      </section>

      <section className="section stagger" style={stagger(1)}>
        <h3 className="section-title">高级选项</h3>
        <Collapse
          ghost
          items={[
            {
              key: "strategy",
              label: "高级选项：本次策略覆盖（可选）",
              children: (
                <div style={{ display: "grid", gap: 16 }}>
                  <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
                    四个 Agent 会分别从安全、逻辑与边界、性能、规范符合度四个维度独立评审代码。关闭某个开关后，该 Agent 不会参与本次评审。
                  </Typography.Paragraph>
                  {AGENTS.map((agent) => {
                    const on = enabledAgents.includes(agent.key);
                    return (
                      <div
                        key={agent.key}
                        style={{
                          paddingBottom: 14,
                          borderBottom: "1px solid var(--border)",
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                          <Switch
                            checked={on}
                            aria-label={`${agent.label} 开关`}
                            onChange={(checked) =>
                              setEnabledAgents((current) =>
                                checked
                                  ? [...current, agent.key]
                                  : current.filter((key) => key !== agent.key),
                              )
                            }
                          />
                          <Typography.Text strong>{agent.label} Agent</Typography.Text>
                        </div>
                        <Typography.Paragraph
                          type="secondary"
                          style={{ margin: "6px 0 10px", fontSize: 12.5 }}
                        >
                          {AGENT_DESCRIPTIONS[agent.key]}
                        </Typography.Paragraph>
                        {on && (
                          <Input.TextArea
                            aria-label={`${agent.label} 临时提示词`}
                            placeholder="留空时使用项目配置提示词"
                            rows={4}
                            value={
                              promptOverrides[agent.key] ??
                              project?.effective_agent_prompts[agent.key] ??
                              ""
                            }
                            onChange={(event) =>
                              setPromptOverrides((current) => ({
                                ...current,
                                [agent.key]: event.target.value,
                              }))
                            }
                          />
                        )}
                      </div>
                    );
                  })}
                </div>
              ),
            },
          ]}
        />
      </section>

      <section className="section stagger" style={stagger(2)}>
        <h3 className="section-title">上下文等级</h3>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <Select
            style={{ width: 260 }}
            placeholder="按项目配置"
            allowClear
            value={contextLevel}
            onChange={(value) => setContextLevel(value)}
            options={[
              { value: "diff", label: "仅 diff" },
              { value: "files", label: "变更文件全文" },
              { value: "repository", label: "完整代码库上下文（repository）", disabled: source !== "pull_request" },
            ]}
          />
          {source !== "pull_request" && contextLevel === "repository" && (
            <Typography.Text type="secondary">
              仅 PR 评审支持完整代码库上下文
            </Typography.Text>
          )}
        </div>
      </section>

      {uploadError && (
        <Alert
          type="error"
          showIcon
          style={{ marginTop: 12, marginBottom: 8 }}
          title={uploadError}
        />
      )}
      {error && (
        <Alert type="error" showIcon style={{ marginBottom: 8 }} title={error} />
      )}
      <div style={{ marginTop: 18 }}>
        <Button type="primary" loading={submitting} onClick={() => void submit()}>
          开始评审
        </Button>
      </div>
    </div>
  );
}
