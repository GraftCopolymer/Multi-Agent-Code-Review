import { Button, Card, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiDelete, apiGet, apiPost } from "../../../api/client";

interface Delivery {
  id: string;
  repo_id: number;
  pr_number: number;
  head_sha: string;
  delivery_id: string;
  action: string;
  status: string;
  created_at: string;
}

/** Webhook：启用状态、secret 生成（明文一次）、停用与投递记录。 */
export function WebhookSection({ projectId, readOnly = false }: { projectId: string; readOnly?: boolean }) {
  const queryClient = useQueryClient();
  const [secret, setSecret] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const info = useQuery({
    queryKey: ["webhook", projectId],
    queryFn: () => apiGet<{ enabled: boolean; callback_path: string }>(`/api/projects/${projectId}/webhook`),
  });

  const deliveries = useQuery({
    queryKey: ["deliveries", projectId],
    queryFn: () => apiGet<Delivery[]>(`/api/projects/${projectId}/webhook/deliveries`),
    enabled: info.data?.enabled === true,
  });

  async function rotate() {
    try {
      const created = await apiPost<{ secret: string }>(`/api/projects/${projectId}/webhook/secret`);
      setSecret(created.secret);
      void queryClient.invalidateQueries({ queryKey: ["webhook", projectId] });
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "生成失败");
    }
  }

  async function disable() {
    await apiDelete(`/api/projects/${projectId}/webhook/secret`);
    void queryClient.invalidateQueries({ queryKey: ["webhook", projectId] });
  }

  return (
    <div style={{ maxWidth: 560 }}>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Typography.Text>
          Webhook {info.data?.enabled ? "已启用" : "未启用"}
          {info.data?.enabled && (
            <Typography.Text code style={{ marginLeft: 10 }}>
              {`${window.location.origin}${info.data.callback_path}`}
            </Typography.Text>
          )}
        </Typography.Text>
        <div style={{ marginTop: 8 }}>
          {!readOnly && <Button onClick={() => void rotate()}>生成 / 重置 Secret</Button>}
          {!readOnly && info.data?.enabled && (
            <Button danger style={{ marginLeft: 10 }} onClick={() => void disable()}>
              停用
            </Button>
          )}
          {readOnly && <Typography.Text type="secondary">只读访问</Typography.Text>}
        </div>
        {secret && (
          <Card size="small" style={{ marginTop: 10, background: "#FFFBE6" }}>
            <Typography.Text strong style={{ display: "block", marginBottom: 4 }}>
              Secret（仅显示一次，请立即复制）：
            </Typography.Text>
            <Typography.Text copyable={{ text: secret }}>{secret}</Typography.Text>
          </Card>
        )}
        {error && (
          <Typography.Text type="danger" style={{ display: "block", marginTop: 8 }}>
            {error}
          </Typography.Text>
        )}
      </Card>

      <Card title="投递记录" size="small">
        {(deliveries.data ?? []).length === 0 ? (
          <Typography.Text type="secondary">尚无投递</Typography.Text>
        ) : (
          (deliveries.data ?? []).map((delivery) => (
            <div key={delivery.id} style={{ marginBottom: 6 }}>
              <Typography.Text>
                PR #{delivery.pr_number} · {delivery.head_sha.slice(0, 8)} · {delivery.action}
              </Typography.Text>
              <Typography.Text type={delivery.status === "accepted" ? "success" : "secondary"} style={{ marginLeft: 8 }}>
                {delivery.status}
              </Typography.Text>
            </div>
          ))
        )}
      </Card>
    </div>
  );
}
