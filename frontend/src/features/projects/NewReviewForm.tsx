import { Button, Input, Radio, Select, Space, Typography, Upload } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { UploadFile } from "antd";
import { apiPost } from "../../api/client";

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
      payload.prompt_overrides = promptOverrides;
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
    <div style={{ maxWidth: 640 }}>
      <Typography.Paragraph strong>代码来源（三选一）</Typography.Paragraph>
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
      <Space orientation="vertical" style={{ width: "100%", marginTop: 10 }} size={10}>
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

      <Typography.Paragraph strong style={{ marginTop: 20 }}>
        本次策略覆盖（可选）
      </Typography.Paragraph>
      <Space wrap>
        {AGENTS.map((agent) => {
          const on = enabledAgents.includes(agent.key);
          return (
            <Button
              key={agent.key}
              size="small"
              type={on ? "primary" : "text"}
              onClick={() =>
                setEnabledAgents((current) =>
                  on ? current.filter((key) => key !== agent.key) : [...current, agent.key],
                )
              }
            >
              {agent.label} {on ? "开" : "关"}
            </Button>
          );
        })}
      </Space>
      <Space orientation="vertical" style={{ width: "100%", marginTop: 8 }} size={6}>
        {AGENTS.filter((agent) => enabledAgents.includes(agent.key)).map((agent) => (
          <Input.TextArea
            key={agent.key}
            placeholder={`${agent.label} 临时提示词（留空用默认）`}
            rows={2}
            value={promptOverrides[agent.key] ?? ""}
            onChange={(event) =>
              setPromptOverrides((current) => ({
                ...current,
                [agent.key]: event.target.value,
              }))
            }
          />
        ))}
      </Space>
      <Typography.Paragraph style={{ marginTop: 16 }}>
        上下文等级：
        <Select
          style={{ width: 260, marginLeft: 8 }}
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
          <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
            仅 PR 评审支持完整代码库上下文
          </Typography.Text>
        )}
      </Typography.Paragraph>

      {uploadError && <Typography.Text type="danger" style={{ display: "block" }}>{uploadError}</Typography.Text>}
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
      <div style={{ marginTop: 12 }}>
        <Button type="primary" loading={submitting} onClick={() => void submit()}>
          开始评审
        </Button>
      </div>
    </div>
  );
}
