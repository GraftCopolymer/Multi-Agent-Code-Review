import { Button, Card, Spin, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { apiGet, apiPost, getToken } from "../../api/client";

interface Me {
  id: string;
  email: string;
  username: string;
}

export function JoinPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get("token");
  const [authenticated, setAuthenticated] = useState<boolean | null>(() => getToken() ? null : false);
  const [message, setMessage] = useState<string | null>(null);
  const attempted = useRef(false);

  useEffect(() => {
    if (!getToken()) return;
    let cancelled = false;
    apiGet<Me>("/api/auth/me")
      .then(() => {
        if (!cancelled) setAuthenticated(true);
      })
      .catch(() => {
        if (!cancelled) setAuthenticated(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (attempted.current || authenticated !== true || !token) {
      return;
    }
    attempted.current = true;
    apiPost<{ project_id: string }>("/api/invites/redeem", { token })
      .then((membership) => {
        navigate(`/projects/${membership.project_id}`, { replace: true });
      })
      .catch((exc) => {
        const detail = (exc as { detail?: string })?.detail;
        setMessage(
          typeof detail === "string" && detail ? detail : "邀请兑换失败，请稍后重试",
        );
      });
  }, [authenticated, token, navigate]);

  const loginUrl = `/login?next=${encodeURIComponent(`/join?token=${token ?? ""}`)}`;

  return (
    <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Card style={{ width: 400 }}>
        <Typography.Title level={4} style={{ marginTop: 0 }}>
          项目邀请
        </Typography.Title>
        {!token && (
          <Typography.Text type="danger">链接缺少邀请令牌，请使用完整的邀请链接。</Typography.Text>
        )}
        {token && authenticated === null && <Spin />}
        {token && authenticated === false && (
          <>
            <Typography.Text>加入项目需要先登录或注册账号。</Typography.Text>
            <Button type="primary" block style={{ marginTop: 12 }} onClick={() => navigate(loginUrl)}>
              去登录 / 注册
            </Button>
          </>
        )}
        {token && authenticated === true && !message && (
          <>
            <Typography.Text>正在加入项目…</Typography.Text>
            <Spin style={{ marginLeft: 8 }} />
          </>
        )}
        {message && <Typography.Text type="danger">{message}</Typography.Text>}
      </Card>
    </div>
  );
}
