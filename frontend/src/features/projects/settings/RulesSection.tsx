import { Alert, Button, Card, Input, Modal, Skeleton, Upload, Typography } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { useState } from "react";
import { apiDelete, apiGet, apiPatch, apiPut } from "../../../api/client";

interface RuleDoc {
  id: string;
  name: string;
  version: number;
  created_at: string;
}

/** 团队规范：上传（md / 粘贴文本）、切换生效版本、删除。 */
export function RulesSection({
  projectId,
  readOnly,
}: {
  projectId: string;
  readOnly: boolean;
}) {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [busy, setBusy] = useState(false);
  function closeDelete() {
    const next = new URLSearchParams(params);
    next.delete("delete");
    setParams(next);
  }
  const [pasteText, setPasteText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const {
    data,
    isPending,
    error: loadError,
  } = useQuery({
    queryKey: ["rules", projectId],
    queryFn: () =>
      apiGet<{ documents: RuleDoc[]; active_version: number | null }>(
        `/api/projects/${projectId}/rules`,
      ),
  });

  const upload = useMutation({
    mutationFn: async (payload: { text?: string; file?: File }) => {
      if (payload.file) {
        const formData = new FormData();
        formData.append("file", payload.file);
        await apiPut(`/api/projects/${projectId}/rules`, formData);
        return;
      }
      const formData = new FormData();
      formData.append("text", payload.text ?? "");
      await apiPut(`/api/projects/${projectId}/rules`, formData);
    },
    onSuccess: () => {
      setPasteText("");
      void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
    },
    onError: () => setError("上传失败，请检查文件格式（Markdown）"),
  });

  async function activate(version: number) {
    setError(null);
    setBusy(true);
    try {
      await apiPatch(`/api/projects/${projectId}/rules/active`, { version });
      void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "切换失败");
    } finally {
      setBusy(false);
    }
  }

  async function remove(doc: RuleDoc) {
    setError(null);
    setBusy(true);
    try {
      await apiDelete(`/api/projects/${projectId}/rules/${doc.id}`);
      void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
      closeDelete();
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "删除失败");
    } finally {
      setBusy(false);
    }
  }

  const docs = data?.documents ?? [];

  return (
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      {isPending && (
        <div role="status" aria-label="正在加载团队规范">
          <Skeleton active title={{ width: "28%" }} paragraph={{ rows: 3, width: ["70%", "58%", "46%"] }} />
        </div>
      )}
      {loadError && <Alert type="error" title={loadError.message} />}
      {error && <Alert type="error" title={error} />}
      {!readOnly && params.has("delete") && (
        <Modal
          title="删除团队规范"
          open
          confirmLoading={busy}
          okText="确认删除"
          onCancel={closeDelete}
          onOk={() => {
            const doc = docs.find((item) => item.id === params.get("delete"));
            if (doc) void remove(doc);
          }}
          okButtonProps={{
            disabled: !docs.some((doc) => doc.id === params.get("delete")),
          }}
        >
          <p>删除后不可恢复，确认删除此规范？</p>
        </Modal>
      )}
      {!readOnly && (
        <section className="section" style={{ marginBottom: 14 }}>
          <span className="section-title">上传规范（Markdown / 粘贴文本）</span>
          <Upload
            accept=".md,.markdown,text/markdown"
            disabled={upload.isPending}
            maxCount={1}
            showUploadList={false}
            customRequest={({ file, onSuccess, onError }) => {
              setError(null);
              upload.mutate(
                { file: file as File },
                {
                  onSuccess: () => onSuccess?.({}),
                  onError: () => onError?.(new Error("上传失败")),
                },
              );
            }}
          >
            <Button size="small">选择 Markdown 文件</Button>
          </Upload>
          <Input.TextArea
            rows={3}
            placeholder="或直接粘贴 Markdown 文本…"
            value={pasteText}
            onChange={(event) => setPasteText(event.target.value)}
          />
          <div>
            <Button
              size="small"
              loading={upload.isPending}
              disabled={!pasteText.trim()}
              onClick={() => upload.mutate({ text: pasteText })}
            >
              保存粘贴文本
            </Button>
          </div>
        </section>
      )}
      {docs.length === 0 ? (
        <Typography.Text type="secondary">尚未上传团队规范</Typography.Text>
      ) : (
        <div className="section">
          {docs.map((doc) => (
            <Card key={doc.id} size="small">
              <Typography.Text strong>
                {doc.name}（v{doc.version}）
              </Typography.Text>
              <Typography.Text style={{ marginLeft: 8 }}>
                {new Date(doc.created_at).toLocaleDateString("zh-CN")}
              </Typography.Text>
              {(data?.active_version ?? 0) === doc.version ? (
                <Typography.Text type="success" style={{ marginLeft: 10 }}>
                  生效中
                </Typography.Text>
              ) : (
                !readOnly && (
                  <Button
                    size="small"
                    style={{ marginLeft: 10 }}
                    disabled={busy}
                    onClick={() => void activate(doc.version)}
                  >
                    切换为生效
                  </Button>
                )
              )}
              {!readOnly && (
                <Button
                  size="small"
                  danger
                  style={{ marginLeft: 8 }}
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    next.set("delete", doc.id);
                    setParams(next);
                  }}
                >
                  删除
                </Button>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
