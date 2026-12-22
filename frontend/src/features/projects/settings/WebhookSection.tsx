import { Alert, Button, Card, Modal, Popconfirm, Skeleton, Tag, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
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
export function WebhookSection({
  projectId,
  readOnly = false,
}: {
  projectId: string;
  readOnly?: boolean;
}) {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [busy, setBusy] = useState(false);
  function closeSecret() {
    setSecret(null);
    const next = new URLSearchParams(params);
    next.delete("secret");
    setParams(next);
  }
  const [secret, setSecret] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const secretOpen = params.get("secret") === "1" && !readOnly;
  useEffect(() => {
    if (!secretOpen) setSecret(null);
  }, [secretOpen]);

  const info = useQuery({
    queryKey: ["webhook", projectId],
    queryFn: () =>
      apiGet<{ enabled: boolean; callback_path: string }>(
        `/api/projects/${projectId}/webhook`,
      ),
  });

  const deliveries = useQuery({
    queryKey: ["deliveries", projectId],
    queryFn: () =>
      apiGet<Delivery[]>(`/api/projects/${projectId}/webhook/deliveries`),
  });

  async function rotate() {
    setBusy(true);
    setError(null);
    try {
      const created = await apiPost<{ secret: string }>(
        `/api/projects/${projectId}/webhook/secret`,
      );
      setSecret(created.secret);
      const next = new URLSearchParams(params);
      next.set("secret", "1");
      setParams(next);
      void queryClient.invalidateQueries({ queryKey: ["webhook", projectId] });
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function disable() {
    setBusy(true);
    setError(null);
    try {
      await apiDelete(`/api/projects/${projectId}/webhook/secret`);
      void queryClient.invalidateQueries({ queryKey: ["webhook", projectId] });
      closeSecret();
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "停用失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      {(info.isPending || deliveries.isPending) && (
        <div role="status" aria-label="正在加载 Webhook 信息">
          <Skeleton active title={{ width: "30%" }} paragraph={{ rows: 3, width: ["75%", "60%", "45%"] }} />
        </div>
      )}
      {(info.error || deliveries.error) && (
        <Alert
          type="error"
          title={info.error?.message || deliveries.error?.message}
        />
      )}
      <Card size="small" style={{ marginBottom: 14 }}>
        <Typography.Text>
          Webhook {info.data?.enabled ? "已启用" : "未启用"}
          {info.data && (
            <Typography.Text code style={{ marginLeft: 10 }}>
              {`${window.location.origin}${info.data.callback_path}`}
            </Typography.Text>
          )}
        </Typography.Text>
        <div style={{ marginTop: 8 }}>
          {!readOnly &&
            (info.data?.enabled ? (
              // 已启用的 webhook 重置 secret 会使旧密钥立即失效，需确认
              <Popconfirm
                title="重置 Secret？"
                description="旧 Secret 立即失效，需同步更新发送端配置。"
                okText="确认重置"
                cancelText="取消"
                onConfirm={() => void rotate()}
                disabled={busy}
              >
                <Button loading={busy}>生成 / 重置 Secret</Button>
              </Popconfirm>
            ) : (
              <Button loading={busy} onClick={() => void rotate()}>
                生成 / 重置 Secret
              </Button>
            ))}
          {!readOnly && info.data?.enabled && (
            <Popconfirm
              title="停用 Webhook？"
              description="停用后 GitHub 回调将被拒绝，投递记录保留。"
              okText="确认停用"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={() => void disable()}
              disabled={busy}
            >
              <Button disabled={busy} danger style={{ marginLeft: 10 }}>
                停用
              </Button>
            </Popconfirm>
          )}
          {readOnly && (
            <Typography.Text type="secondary">只读访问</Typography.Text>
          )}
        </div>
        {secretOpen && (
          <Modal
            open
            title="Secret（仅显示一次，请立即复制）"
            onCancel={closeSecret}
            footer={<Button onClick={closeSecret}>我已复制</Button>}
          >
            {secret ? (
              <Typography.Text copyable={{ text: secret }}>
                {secret}
              </Typography.Text>
            ) : (
              <Typography.Text>Secret 已关闭，请重新生成。</Typography.Text>
            )}
          </Modal>
        )}
        {error && (
          <Typography.Text
            type="danger"
            style={{ display: "block", marginTop: 8 }}
          >
            {error}
          </Typography.Text>
        )}
      </Card>

      <section className="section">
        <span className="section-title">投递记录</span>
        {(deliveries.data ?? []).length === 0 ? (
          <Typography.Text type="secondary">尚无投递</Typography.Text>
        ) : (
          (deliveries.data ?? []).map((delivery) => (
            <div key={delivery.id}>
              <Typography.Text>
                PR #{delivery.pr_number} · {delivery.head_sha.slice(0, 8)} ·{" "}
                {delivery.action}
              </Typography.Text>
              <Tag
                color={
                  delivery.status === "accepted"
                    ? "success"
                    : delivery.status.includes("error") ||
                        delivery.status === "failed"
                      ? "error"
                      : "default"
                }
                style={{ marginLeft: 8 }}
              >
                {delivery.status}
              </Tag>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
