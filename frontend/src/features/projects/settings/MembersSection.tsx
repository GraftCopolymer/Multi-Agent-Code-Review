import { Alert, Button, Input, Modal, Popconfirm, Select, Skeleton, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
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
    (actorRole === "owner"
      ? role !== "owner"
      : actorRole === "admin" && role === "member");
  const mayChangeRole = (role: MemberInfo["role"]) =>
    actorRole === "owner" && canChangeRoles !== false && mayManageMember(role);
  const canInviteMembers =
    !readOnly && actorRole === "owner" && canInvite !== false;
  const [params, setParams] = useSearchParams();
  const [busy, setBusy] = useState(false);
  function closeInvite() {
    setInviteToken(null);
    const next = new URLSearchParams(params);
    next.delete("invite");
    setParams(next);
  }
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [inviteRole, setInviteRole] = useState<"admin" | "member">("member");
  const [inviteTtl, setInviteTtl] = useState(7);
  const [error, setError] = useState<string | null>(null);

  const inviteOpen = params.get("invite") === "token" && canInviteMembers;
  useEffect(() => {
    if (!inviteOpen) setInviteToken(null);
  }, [inviteOpen]);

  const members = useQuery({
    queryKey: ["members", projectId],
    queryFn: () => apiGet<MemberInfo[]>(`/api/projects/${projectId}/members`),
  });
  const invites = useQuery({
    queryKey: ["invites", projectId],
    queryFn: () => apiGet<InviteOut[]>(`/api/projects/${projectId}/invites`),
  });

  async function changeRole(userId: string, role: "admin" | "member") {
    setBusy(true);
    setError(null);
    try {
      await apiPatch(`/api/projects/${projectId}/members/${userId}`, { role });
      void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "角色修改失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeMember(userId: string) {
    setBusy(true);
    setError(null);
    try {
      await apiDelete(`/api/projects/${projectId}/members/${userId}`);
      void queryClient.invalidateQueries({ queryKey: ["members", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "移除失败");
    } finally {
      setBusy(false);
    }
  }

  async function createInvite() {
    setError(null);
    setBusy(true);
    try {
      const created = await apiPost<{ invite_id: string; token: string }>(
        `/api/projects/${projectId}/invites`,
        { role: inviteRole, ttl_days: inviteTtl },
      );
      setInviteToken(created.token);
      const next = new URLSearchParams(params);
      next.set("invite", "token");
      setParams(next);
      void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail ?? "邀请创建失败");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    setBusy(true);
    setError(null);
    try {
      await apiDelete(`/api/projects/${projectId}/invites/${id}`);
      void queryClient.invalidateQueries({ queryKey: ["invites", projectId] });
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "撤销失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      {(members.isPending || invites.isPending) && (
        <div role="status" aria-label="正在加载成员信息">
          <Skeleton active title={{ width: "25%" }} paragraph={{ rows: 4, width: ["70%", "55%", "62%", "48%"] }} />
        </div>
      )}
      {(error || members.error || invites.error) && (
        <Alert
          type="error"
          title={error || members.error?.message || invites.error?.message}
        />
      )}
      <section className="section" style={{ marginTop: 14 }}>
        <span className="section-title">成员管理</span>
        {(members.data ?? []).map((member) => (
          <div
            key={member.user_id}
            style={{
              display: "flex",
              gap: 8,
              alignItems: "center",
              flexWrap: "wrap",
            }}
          >
            <Typography.Text strong>{member.username}</Typography.Text>
            <Typography.Text>{member.email}</Typography.Text>
            {mayChangeRole(member.role) ? (
              <Select
                disabled={busy}
                aria-label={`${member.username} 角色`}
                size="small"
                value={member.role as "admin" | "member"}
                onChange={(role: "admin" | "member") =>
                  void changeRole(member.user_id, role)
                }
                options={[
                  { value: "admin", label: "Admin" },
                  { value: "member", label: "Member" },
                ]}
              />
            ) : (
              <Typography.Text>{roleLabel(member.role)}</Typography.Text>
            )}
            {mayManageMember(member.role) && (
              <Popconfirm
                title={`移除成员 ${member.username}？`}
                description="移除后其成员访问权限立即收回。"
                okText="确认移除"
                cancelText="取消"
                okButtonProps={{ danger: true, size: "small" }}
                cancelButtonProps={{ size: "small" }}
                onConfirm={() => void removeMember(member.user_id)}
                disabled={busy}
              >
                <Button size="small" danger disabled={busy}>
                  移除
                </Button>
              </Popconfirm>
            )}
          </div>
        ))}
      </section>

      {canInviteMembers && (
        <section className="section">
          <span className="section-title">邀请链接</span>
          <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap" }}>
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
              onChange={(event) =>
                setInviteTtl(
                  Math.min(30, Math.max(1, Number(event.target.value) || 1)),
                )
              }
              style={{ width: 120, marginLeft: 8 }}
            />
            <Button
              loading={busy}
              style={{ marginLeft: 8 }}
              onClick={() => void createInvite()}
            >
              生成邀请链接
            </Button>
          </div>

          {inviteOpen && (
            <Modal
              title="邀请令牌（仅显示一次）"
              open
              onCancel={closeInvite}
              footer={<Button onClick={closeInvite}>我已复制</Button>}
            >
              {inviteToken ? (
                <Typography.Text copyable={{ text: inviteToken }}>
                  {inviteToken}
                </Typography.Text>
              ) : (
                <Typography.Text>
                  令牌仅在创建后显示一次，请重新生成邀请。
                </Typography.Text>
              )}
            </Modal>
          )}
        </section>
      )}
      <section className="section">
        <span className="section-title">邀请历史</span>
        {(invites.data ?? []).map((invite) => (
          <div key={invite.id}>
            <Typography.Text>
              {invite.role} ·{" "}
              {invite.status === "pending"
                ? "待兑换"
                : `已兑换（${invite.redeemed_by?.username ?? ""}）`}{" "}
              · 过期 {new Date(invite.expires_at).toLocaleDateString("zh-CN")}
            </Typography.Text>
            {canInviteMembers && invite.status === "pending" && (
              <Popconfirm
                title="撤销该邀请？"
                description="撤销后邀请链接立即失效。"
                okText="确认撤销"
                cancelText="取消"
                okButtonProps={{ danger: true, size: "small" }}
                cancelButtonProps={{ size: "small" }}
                onConfirm={() => void revoke(invite.id)}
                disabled={busy}
              >
                <Button disabled={busy} size="small" danger>
                  撤销
                </Button>
              </Popconfirm>
            )}
          </div>
        ))}
      </section>
      {readOnly && (
        <Typography.Text type="secondary">成员角色只读</Typography.Text>
      )}
    </div>
  );
}

function roleLabel(role: string): string {
  if (role === "owner") return "Owner";
  if (role === "admin") return "Admin";
  return "Member";
}
