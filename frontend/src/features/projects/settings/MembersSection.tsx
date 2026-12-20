import { Button, Card, Input, Modal, Select, Typography } from "antd";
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

/** 成员与邀请：成员列表、角色调整、移除与邀请管理。 */
export function MembersSection({
  projectId,
  readOnly,
  canManageMembers,
  canChangeRoles,
  canInvite,
  actorRole,
}: {
  projectId: string;
  readOnly: boolean;
  canManageMembers?: boolean;
  canChangeRoles?: boolean;
  canInvite?: boolean;
  actorRole?: "owner" | "admin" | "member";
}) {
  const queryClient = useQueryClient();
  const mayManageMember = (role: MemberInfo["role"]) =>
    !readOnly &&
    canManageMembers !== false &&
    (actorRole === "owner" ? role !== "owner" : actorRole === "admin" && role === "member");
  const mayChangeRole = (role: MemberInfo["role"]) =>
    canChangeRoles !== false && mayManageMember(role);
  const canInviteMembers = !readOnly && (canInvite ?? true);
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [inviteRole, setInviteRole] = useState<"admin" | "member">("member");
  const [inviteTtl, setInviteTtl] = useState(7);
  const [error, setError] = useState<string | null>(null);

  const members = useQuery({
    queryKey: ["members", projectId],
    queryFn: () => apiGet<MemberInfo[]>(`/api/projects/${projectId}/members`),
  });
  const invites = useQuery({
    queryKey: ["invites", projectId],
    queryFn: () => apiGet<InviteOut[]>(`/api/projects/${projectId}/invites`),
  });

  async function changeRole(userId: string, role: "admin" | "member") {
    await apiPatch(`/api/projects/${projectId}/members/${userId}`, { role });
    void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
  }

  async function removeMember(userId: string) {
    await apiDelete(`/api/projects/${projectId}/members/${userId}`);
    void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
  }

  async function createInvite() {
    setError(null);
    try {
      const created = await apiPost<{ invite_id: string; token: string }>(
        `/api/projects/${projectId}/invites`,
        { role: inviteRole, ttl_days: inviteTtl },
      );
      setInviteToken(created.token);
      void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail ?? "邀请创建失败");
    }
  }

  async function revoke(id: string) {
    await apiDelete(`/api/projects/${projectId}/invites/${id}`);
    void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
  }

  return (
    <div style={{ maxWidth: 600 }}>
      <Card title="成员" size="small" style={{ marginBottom: 12 }}>
        {(members.data ?? []).map((member) => (
          <div key={member.user_id} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <Typography.Text strong>{member.username}</Typography.Text>
            <Typography.Text>{member.email}</Typography.Text>
            {mayChangeRole(member.role) ? (
              <Select
                aria-label={`${member.username} 角色`}
                size="small"
                value={member.role as "admin" | "member"}
                onChange={(role: "admin" | "member") => void changeRole(member.user_id, role)}
                options={[
                  { value: "admin", label: "Admin" },
                  { value: "member", label: "Member" },
                ]}
              />
            ) : (
              <Typography.Text>{roleLabel(member.role)}</Typography.Text>
            )}
            {mayManageMember(member.role) && (
              <Button size="small" danger onClick={() => void removeMember(member.user_id)}>
                移除
              </Button>
            )}
          </div>
        ))}
      </Card>

      {canInviteMembers && (
        <Card title="邀请链接" size="small">
          <Select
            aria-label="邀请角色"
            value={inviteRole}
            onChange={(value: "admin" | "member") => setInviteRole(value)}
            options={[
              { value: "member", label: "Member" },
              { value: "admin", label: "Admin" },
            ]}
          />
          <Input
            aria-label="邀请有效天数"
            type="number"
            min={1}
            max={30}
            value={inviteTtl}
            onChange={(event) => setInviteTtl(Math.min(30, Math.max(1, Number(event.target.value) || 1)))}
            style={{ width: 120, marginLeft: 8 }}
          />
          <Button style={{ marginLeft: 8 }} onClick={() => void createInvite()}>
            生成邀请链接
          </Button>
          {error && <Typography.Text type="danger">{error}</Typography.Text>}
          {inviteToken && (
            <Modal
              title="邀请令牌（仅显示一次）"
              open
              onCancel={() => setInviteToken(null)}
              footer={<Button onClick={() => setInviteToken(null)}>我已复制</Button>}
            >
              <Typography.Text copyable={{ text: inviteToken }}>{inviteToken}</Typography.Text>
            </Modal>
          )}
          {(invites.data ?? []).map((invite) => (
            <div key={invite.id} style={{ marginTop: 8 }}>
              <Typography.Text>
                {invite.role} · {invite.status === "pending" ? "待兑换" : `已兑换（${invite.redeemed_by?.username ?? ""}）`} ·
                过期 {new Date(invite.expires_at).toLocaleDateString("zh-CN")}
              </Typography.Text>
              {invite.status === "pending" && (
                <Button size="small" danger style={{ marginLeft: 8 }} onClick={() => void revoke(invite.id)}>
                  撤销
                </Button>
              )}
            </div>
          ))}
        </Card>
      )}
      {readOnly && <Typography.Text type="secondary">成员角色只读</Typography.Text>}
    </div>
  );
}

function roleLabel(role: string): string {
  if (role === "owner") return "Owner";
  if (role === "admin") return "Admin";
  return "Member";
}
