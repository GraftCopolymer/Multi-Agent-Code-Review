import { Button, Drawer, Empty, Input, Switch, Typography, Upload, theme } from "antd";
import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { apiGet, apiPost } from "../../api/client";
import type { AgentPromptInfo, TaskOut } from "../../api/types";
import { TaskRow } from "../reviews/TaskRow";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { TaskListPagination } from "../reviews/TaskFeed";

/** 快速评审菜单：发起入口（抽屉）+ 个人历史，一页完成全流程。 */
export function QuickReviewPage() {
  const { token } = theme.useToken();
  /** 入场交错动效索引（配合 index.css 的 .stagger 契约） */
  const stagger = (index: number): CSSProperties =>
    ({ ["--stagger-i" as never]: index }) as CSSProperties;
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const open = params.get("new") === "1";
  const requestedLimit = Number(params.get("limit") ?? 50);
  const limit = Number.isSafeInteger(requestedLimit) && requestedLimit > 0 ? Math.min(requestedLimit, 200) : 50;
  const requestedOffset = Number(params.get("offset") ?? 0);
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? requestedOffset : 0;

  const { data } = useQuery({
    queryKey: ["quick-reviews", limit, offset],
    queryFn: () => apiGet<{ items: TaskOut[]; total: number }>("/api/quick-reviews", { limit, offset }),
    placeholderData: keepPreviousData,
  });

  function patch(next: Record<string, string | undefined>) {
    const search = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === undefined) search.delete(key);
      else search.set(key, value);
    }
    setParams(search);
  }

  return (
    <div className="page quick-review-page">
      <header className="page-head stagger" style={stagger(0)}>
        <div>
          <h1 className="page-title">快速评审</h1>
        </div>
      </header>
      <div
        className="panel panel--hero quick-review-hero stagger"
        style={{
          ...stagger(1),
          padding: "clamp(20px, 3vw, 28px) 20px",
          textAlign: "center",
        }}
      >
        <Typography.Text strong style={{ fontSize: 14 }}>
          发起一次快速评审
        </Typography.Text>
        <div style={{ color: token.colorTextSecondary, fontSize: 12.5, marginTop: 4 }}>
          粘贴代码片段或上传文件，结果仅自己可见
        </div>
        <Button
          type="primary"
          style={{ marginTop: 10 }}
          onClick={() => patch({ new: "1" })}
        >
          立即发起…
        </Button>
      </div>

      <section className="section stagger" style={stagger(2)}>
        <div className="section-title">我的快速评审历史</div>
        <div className="panel panel--pad quick-review-history">
          <div className="task-feed-surface" style={{ overflow: "hidden" }}>
            {(data?.items ?? []).length === 0 ? (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  <span style={{ color: token.colorTextSecondary }}>
                    还没有快速评审——点击上方按钮发起第一份
                  </span>
                }
                style={{ padding: "16px 0" }}
              />
            ) : (
              (data?.items ?? []).map((item) => (
                <TaskRow
                  key={item.task_id}
                  item={{
                    task_id: item.task_id,
                    project_id: null,
                    project_name: null,
                    is_quick: true,
                    trigger: item.trigger,
                    source: item.source,
                    target_kind: item.target_kind,
                    target_object_key: item.target_object_key,
                    target_version: item.target_version,
                    state: item.state,
                    conclusion: item.conclusion,
                    created_at: item.created_at,
                    started_at: item.started_at,
                    ended_at: item.ended_at,
                    progress: item.progress,
                    report_url: item.report_url,
                  }}
                />
              ))
            )}
          </div>
          <TaskListPagination
            total={data?.total ?? 0}
            limit={limit}
            offset={offset}
            onPage={(value) => patch({ offset: value > 0 ? String(value) : undefined })}
          />
        </div>
      </section>

      <QuickReviewDrawer
        open={open}
        onClose={() => patch({ new: undefined })}
        onSubmitted={(taskId) => navigate(`/reviews/${taskId}/execution`)}
      />
    </div>
  );
}

function QuickReviewDrawer({
  open,
  onClose,
  onSubmitted,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted: (taskId: string) => void;
}) {
  const [snippet, setSnippet] = useState("");
  const [prompts, setPrompts] = useState<Record<string, string>>({});
  const [enabled, setEnabled] = useState<string[]>([]);
  const [uploadIds, setUploadIds] = useState<string[]>([]);
  const [files, setFiles] = useState<{ uid: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const { data: agents = [] } = useQuery({
    queryKey: ["agent-prompt-catalog"],
    queryFn: () => apiGet<AgentPromptInfo[]>("/api/projects/agent-prompts"),
    enabled: open,
    staleTime: 5 * 60 * 1000,
  });
  // 目录加载后默认全开（不写 URL/不持久化，快速评审的一次性配置）
  useEffect(() => {
    if (agents.length && enabled.length === 0) {
      setEnabled(agents.map((agent) => agent.key));
    }
  }, [agents, enabled.length]);

  async function submit() {
    if (submitting) return;
    const sources = [snippet.trim(), uploadIds.length > 0];
    if (sources.filter(Boolean).length !== 1) {
      setError("粘贴代码片段或上传文件（二选一）");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {};
      if (snippet.trim()) payload.snippet = snippet;
      if (uploadIds.length > 0) payload.upload_ids = uploadIds;
      // 全开 = 后端默认，不传字段；关闭了部分才下发子集
      if (agents.length > 0 && enabled.length < agents.length) {
        payload.enabled_agents = enabled;
      }
      const defaults = new Map(agents.map((agent) => [agent.key, agent.default_prompt]));
      const overrides = Object.fromEntries(
        Object.entries(prompts).filter(
          ([key, value]) =>
            enabled.includes(key) && value.trim() && value !== defaults.get(key),
        ),
      );
      if (Object.keys(overrides).length) payload.prompt_overrides = overrides;
      const task = await apiPost<{ task_id: string }>("/api/quick-reviews", payload);
      onSubmitted(task.task_id);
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
  }) {
    try {
      setError(null);
      const formData = new FormData();
      formData.append("file", options.file as File);
      const ref = await apiPost<{ upload_id: string; filename: string }>("/api/uploads", formData);
      setUploadIds((current) => [...current, ref.upload_id]);
      setFiles((current) => [...current, { uid: ref.upload_id, name: ref.filename }]);
      options.onSuccess?.(ref);
    } catch (exc) {
      const error = exc instanceof Error ? exc : new Error("上传失败，请重试");
      setError(`上传失败，${error.message}。可重新选择文件重试。`);
      options.onError?.(error);
    }
  }

  return (
    <Drawer
      title="快速评审"
      open={open}
      onClose={onClose}
      size={520}
      destroyOnHidden
    >
      <Input.TextArea
        placeholder="粘贴代码片段…"
        rows={10}
        value={snippet}
        onChange={(event) => setSnippet(event.target.value)}
      />
      <Upload
        customRequest={(options) => {
          void upload({
            file: options.file,
            onSuccess: (result) => options.onSuccess?.(result),
            onError: options.onError,
          });
        }}
        fileList={files as never}
        onRemove={(file) => {
          setFiles((current) => current.filter((item) => item.uid !== file.uid));
          setUploadIds((current) => current.filter((id) => id !== file.uid));
        }}
        style={{ marginTop: 12 }}
      >
        <Button>上传文件</Button>
      </Upload>
      <details className="agent-editor" style={{ marginTop: 16 }}>
        <summary style={{ cursor: "pointer", fontWeight: 600 }}>
          本次 Agent 开关与提示词覆盖（可选）
        </summary>
        <Typography.Paragraph type="secondary" style={{ margin: "8px 0 14px" }}>
          四个 Agent 会分别独立检查安全、逻辑与边界、性能、规范符合度；用开关选择本次参与评审的
          Agent，提示词只覆盖本次快速评审。
        </Typography.Paragraph>
        <div style={{ display: "grid", gap: 18 }}>
          {agents.map((agent) => {
            const on = enabled.includes(agent.key);
            return (
              <div key={agent.key}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <Switch
                    aria-label={`${agent.label} 开关`}
                    checked={on}
                    onChange={(checked) =>
                      setEnabled((current) =>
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
                  style={{ margin: "4px 0 8px", fontSize: 12.5 }}
                >
                  {agent.description}
                </Typography.Paragraph>
                {on && (
                  <Input.TextArea
                    aria-label={`${agent.label} 临时提示词`}
                    rows={4}
                    value={prompts[agent.key] ?? agent.default_prompt}
                    onChange={(event) =>
                      setPrompts((current) => ({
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
      </details>
      {error && (
        <Typography.Text type="danger" style={{ display: "block", marginTop: 10 }}>
          {error}
        </Typography.Text>
      )}
      <Button
        type="primary"
        block
        style={{ marginTop: 16 }}
        loading={submitting}
        onClick={() => void submit()}
      >
        提交评审
      </Button>
    </Drawer>
  );
}
