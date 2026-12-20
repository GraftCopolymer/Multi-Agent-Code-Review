import { Button, Card, Input, Upload, Typography } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
  const [pasteText, setPasteText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const { data } = useQuery({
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
        const res = await fetch(`/api/projects/${projectId}/rules`, {
          method: "PUT",
          body: formData,
        });
        if (!res.ok) throw new Error("上传失败");
        return;
      }
      await apiPut(`/api/projects/${projectId}/rules`, { text: payload.text });
    },
    onSuccess: () => {
      setPasteText("");
      void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
    },
    onError: () => setError("上传失败，请检查文件格式（Markdown）"),
  });

  async function activate(version: number) {
    await apiPatch(`/api/projects/${projectId}/rules/active`, { version });
    void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
  }

  async function remove(doc: RuleDoc) {
    await apiDelete(`/api/projects/${projectId}/rules/${doc.id}`);
    void queryClient.invalidateQueries({ queryKey: ["rules", projectId] });
  }

  const docs = data?.documents ?? [];

  return (
    <div style={{ maxWidth: 560 }}>
      {!readOnly && (
        <Card size="small" style={{ marginBottom: 12 }}>
          <Typography.Text strong style={{ display: "block", marginBottom: 6 }}>
            上传规范（Markdown / 粘贴文本）
          </Typography.Text>
          <Upload
            maxCount={1}
            showUploadList={false}
            customRequest={({ file, onSuccess }) => {
              upload.mutate({ file: file as File });
              onSuccess?.({});
            }}
          >
            <Button size="small">选择 Markdown 文件</Button>
          </Upload>
          <Input.TextArea
            rows={3}
            placeholder="或直接粘贴 Markdown 文本…"
            value={pasteText}
            onChange={(event) => setPasteText(event.target.value)}
            style={{ marginTop: 8 }}
          />
          <Button
            size="small"
            style={{ marginTop: 6 }}
            disabled={!pasteText.trim()}
            onClick={() => upload.mutate({ text: pasteText })}
          >
            保存粘贴文本
          </Button>
          {error && (
            <Typography.Text type="danger" style={{ display: "block", marginTop: 6 }}>
              {error}
            </Typography.Text>
          )}
        </Card>
      )}
      {docs.length === 0 ? (
        <Typography.Text type="secondary">尚未上传团队规范</Typography.Text>
      ) : (
        docs.map((doc) => (
          <Card key={doc.id} size="small" style={{ marginBottom: 8 }}>
            <Typography.Text strong>
              {doc.name}（v{doc.version}）
            </Typography.Text>
            {(data?.active_version ?? 0) === doc.version ? (
              <Typography.Text type="success" style={{ marginLeft: 10 }}>
                生效中
              </Typography.Text>
            ) : (
              !readOnly && (
                <Button size="small" style={{ marginLeft: 10 }} onClick={() => void activate(doc.version)}>
                  切换为生效
                </Button>
              )
            )}
            {!readOnly && (
              <Button
                size="small"
                danger
                style={{ marginLeft: 8 }}
                onClick={() => void remove(doc)}
              >
                删除
              </Button>
            )}
          </Card>
        ))
      )}
    </div>
  );
}
