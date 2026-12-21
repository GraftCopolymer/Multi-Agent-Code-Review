import { Button, Card, Form, Input, Tabs, Typography } from "antd";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { apiPost, setToken } from "../../api/client";

interface TokenResponse {
  token: string;
  expires_at: string;
}

type Mode = "login" | "register" | "reset";

export function LoginPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const mode: Mode = (params.get("mode") as Mode) ?? "login";

  const next = params.get("next") ?? "/home";
  const switchMode = (target: Mode) => {
    const search = new URLSearchParams(params);
    search.set("mode", target);
    setParams(search);
    setError(null);
    setNotice(null);
  };

  async function run(action: () => Promise<void>) {
    setSubmitting(true);
    setError(null);
    try {
      await action();
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "请求失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  const forms: Record<Mode, React.ReactNode> = {
    login: (
      <Form
        layout="vertical"
        onFinish={(values: { email: string; password: string }) =>
          run(async () => {
            const session = await apiPost<TokenResponse>("/api/auth/login", values);
            setToken(session.token);
            navigate(next, { replace: true });
          })
        }
      >
        <Form.Item name="email" rules={[{ required: true, message: "请输入邮箱" }]}>
          <Input placeholder="邮箱" autoComplete="email" />
        </Form.Item>
        <Form.Item name="password" rules={[{ required: true, message: "请输入密码" }]}>
          <Input.Password placeholder="密码" autoComplete="current-password" />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={submitting}>
          登录
        </Button>
      </Form>
    ),
    register: (
      <Form
        layout="vertical"
        onFinish={(values: {
          email: string;
          username: string;
          password: string;
          code: string;
        }) =>
          run(async () => {
            const session = await apiPost<TokenResponse>("/api/auth/register", values);
            setToken(session.token);
            navigate(next, { replace: true });
          })
        }
      >
        <Form.Item name="email" rules={[{ required: true, message: "请输入邮箱" }]}>
          <Input placeholder="邮箱" autoComplete="email" />
        </Form.Item>
        <Form.Item name="username" rules={[{ required: true, message: "请输入用户名" }]}>
          <Input placeholder="用户名" autoComplete="username" />
        </Form.Item>
        <Form.Item name="password" rules={[{ required: true, min: 8, message: "密码至少 8 位" }]}>
          <Input.Password placeholder="密码" autoComplete="new-password" />
        </Form.Item>
        <Form.Item
          name="code"
          rules={[{ required: true, message: "请输入邮箱验证码" }]}
          extra={
            <Button
              size="small"
              type="link"
              onClick={async (event) => {
                event.preventDefault();
                const email = (
                  document.querySelector('input[placeholder="邮箱"]') as HTMLInputElement
                )?.value;
                if (!email) {
                  setError("先填写邮箱再获取验证码");
                  return;
                }
                await run(async () => {
                  await apiPost("/api/auth/codes", { email, purpose: "register" });
                  setNotice("验证码已发送，请查收邮箱");
                });
              }}
            >
              获取验证码
            </Button>
          }
        >
          <Input placeholder="验证码" autoComplete="one-time-code" />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={submitting}>
          注册并登录
        </Button>
      </Form>
    ),
    reset: (
      <Form
        layout="vertical"
        onFinish={(values: { email: string; code: string; new_password: string }) =>
          run(async () => {
            await apiPost("/api/auth/password/reset", values);
            switchMode("login");
            setNotice("密码已重置，请用新密码登录");
          })
        }
      >
        <Form.Item name="email" rules={[{ required: true, message: "请输入邮箱" }]}>
          <Input placeholder="邮箱" autoComplete="email" />
        </Form.Item>
        <Form.Item name="code" rules={[{ required: true, message: "请输入邮箱验证码" }]} extra={
          <Button type="link" onClick={(event) => {
            const email = event.currentTarget.closest("form")?.querySelector<HTMLInputElement>('input[autocomplete="email"]')?.value;
            if (!email) { setError("先填写邮箱再获取验证码"); return; }
            void run(async () => {
              await apiPost("/api/auth/codes", { email, purpose: "reset" });
              setNotice("验证码已发送，请查收邮箱");
            });
          }}>获取重置验证码</Button>
        }>
          <Input placeholder="验证码" autoComplete="one-time-code" />
        </Form.Item>
        <Form.Item name="new_password" rules={[{ required: true, min: 8, message: "密码至少 8 位" }]}>
          <Input.Password placeholder="新密码" autoComplete="new-password" />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={submitting}>
          重置密码
        </Button>
      </Form>
    ),
  };

  return (
    <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Card style={{ width: 380 }}>
        <Typography.Title level={4} style={{ marginTop: 0 }}>
          多 Agent 代码评审平台
        </Typography.Title>
        <Tabs
          activeKey={mode}
          onChange={(key) => switchMode(key as Mode)}
          items={[
            { key: "login", label: "登录" },
            { key: "register", label: "注册" },
            { key: "reset", label: "重置密码" },
          ]}
        />
        {error && <Typography.Text type="danger">{error}</Typography.Text>}
        {notice && <Typography.Text type="success">{notice}</Typography.Text>}
        {forms[mode]}
        <div style={{ marginTop: 12, display: "flex", justifyContent: "space-between" }}>
          {mode === "login" && (
            <>
              <Button type="link" size="small" onClick={() => switchMode("reset")}>
                忘记密码
              </Button>
              <Button type="link" size="small" onClick={() => switchMode("register")}>
                注册账号
              </Button>
            </>
          )}
          {mode !== "login" && (
            <Button type="link" size="small" onClick={() => switchMode("login")}>
              返回登录
            </Button>
          )}
        </div>
      </Card>
    </div>
  );
}
