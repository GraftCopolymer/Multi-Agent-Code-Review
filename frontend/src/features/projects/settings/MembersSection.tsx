import { Button, Card, Modal, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiDelete, apiGet, apiPatch, apiPost } from "../../../api/client";

interface MemberInfo {
  user_id: string;
  username: string;
  email: string;
  role: "owner" | "admin" | "member";
}

interface InviteOut {
  id: string;
  role: string;
  status: "pending" | "redeemed";
  created_at: string;
  expires_at: string;
  token_prefix: string;
  redeemed_by: { username: string } | null;
}

/** 成员与邀请：成员列表 / 角色调整 / 移除；邀请生成（明文一次）与撤销。 */
export function MembersSection({
  projectId,
  readOnly,
}: {
  projectId: string;
  readOnly: boolean;
}) {
  const queryClient = useQueryClient();
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [inviteId, setInviteId] = useState<string | null>(null);

  const members = useQuery({
    queryKey: ["members", projectId],
    queryFn: () => apiGet<MemberInfo[]>(`/api/projects/${projectId}/members`),
  });
  const invites = useQuery({
    queryKey: ["invites", projectId],
    queryFn: () => apiGet<InviteOut[]>(`/api/projects/${projectId}/invites`),
  });

  async function changeRole(userId: string, role: string) {
    await apiPatch(`/api/projects/${projectId}/members/${userId}`, { role });
    void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
  }

  async function removeMember(userId: string) {
    await apiDelete(`/api/projects/${projectId}/members/${userId}`);
    void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
  }

  async function createInvite() {
    const token = await apiPost<{ invite_id: string; token: string }>(
      `/api/projects/${projectId}/invites`,
      { role: "member", ttl_days: 7 },
    );
    setInviteToken(token.token);
    setInviteId(token.invite_id);
    void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
  }

  async function revoke(id: string) {
    await apiDelete(`/api/projects/${projectId}/invites/${id}`);
    void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
  }

  return (
    <div style={{ maxWidth: 560 }}>
      <Card title="成员" size="small" style={{ marginBottom: 12 }}>
        {(members.data ?? []).map((member) => (
          <div key={member.user_id} style={{ marginBottom: 8 }}>
            <Typography.Text strong>{member.username}</Typography.Text>
            <Typography.Text style={{ marginLeft: 8 }}>{roleLabel(member.role)}</Typography.Text>
            {!readOnly && member.role !== "owner" && (
              <>
                {member.role !== "admin" && (
                  <Button
                    size="small"
                    style={{ marginLeft: 8 }}
                    onClick={() => void changeRole(member.user_id, "admin")}
                  >
                    升为 Admin
                  </Button>
                )}
                <Button size="small" danger style={{ marginLeft: 8 }} onClick={() => void removeMember(member.user_id)}>
                  移除
                </Button>
              </>
            )}
          </div>
        ))}
      </Card>

      {!readOnly && (
        <Card title="邀请链接" size="small">
          <Button onClick={() => void createInvite()}>生成邀请链接（member，7 天）</Button>
          {inviteToken && (
            <Modal
              title="邀请链接已生成（仅显示一次）"
              open
              onCancel={() => setInviteToken(null)}
              footer={[
                <Button key="ok" onClick={() => setInviteToken(null)}>
                  我已复制
                </Button>,
              ]}
            >
              <Typography.Text copyable={{ text: inviteToken }}>{inviteToken}</Typography.Text>
            </Modal>
          )}
          {(invites.data ?? []).map((invite) => (
            <div key={invite.id} style={{ marginTop: 8 }}>
              <Typography.Text>
                {invite.role} · {invite.status === "pending" ? "待兑换" : `已兑换（${invite.redeemed_by?.username ?? ""}）`}
                {" · "}
                过期 {new Date(invite.expires_at).toLocaleDateString("zh-CN")}
              </Typography.Text>
              {invite.status === "pending" && !readOnly && (
                <Button size="small" danger style={{ marginLeft: 8 }} onClick={() => void revoke(invite.id)}>
                  撤销
                </Button>
              )}
            </div>
          ))}
        </Card>
      )}
      {inviteId && <span style={{ display: "none" }}>{inviteId}</span>}
    </div>
  );
}

function roleLabel(role: string): string {
  if (role === "owner") return "Owner";
  if (role === "admin") return "Admin";
  return "Member";
}
