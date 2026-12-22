import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { SettingsPage } from "./SettingsPage";
import { renderSettings } from "./settingsTestUtils";

const { apiGet, apiPatch, apiPut, apiPost } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPatch: vi.fn(),
  apiPut: vi.fn(),
  apiPost: vi.fn(),
}));
vi.mock("../../../api/client", () => ({
  apiGet,
  apiPatch,
  apiPut,
  apiPost,
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

const PROJECT = {
  id: "p1",
  name: "支付服务",
  role: "owner",
  created_at: "2026-12-20T09:00:00Z",
  repository: { owner: "octocat", repo: "demo", default_branch: "main" },
  rules_version: 3,
  task_count: 1,
  last_verdict: "yellow",
  config: {
    enabled_agents: [
      "security",
      "logic_boundary",
      "performance",
      "conformance",
    ],
    agent_prompts: {},
    arbitration_prompt: null,
    use_repository_context: true,
  },
  effective_agent_prompts: {
    security: "默认安全提示词",
    logic_boundary: "默认逻辑与边界提示词",
    performance: "默认性能提示词",
    conformance: "默认规范符合度提示词",
  },
};

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderAt(initial: string) {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/projects/:id/settings/*" element={<SettingsPage />} />
            <Route path="/projects/:id" element={<div>项目页占位</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("review.token", "tok");
  apiGet.mockReset();
  apiPatch.mockReset();
  apiPut.mockReset();
  apiPost.mockReset();
  apiGet.mockResolvedValue(PROJECT);
});

describe("SettingsPage", () => {
  it("renders general form with agent toggles and saves via patch", async () => {
    renderAt("/projects/p1/settings/general");

    // 四个 Agent 开关渲染
    expect(await screen.findByText("安全")).toBeInTheDocument();
    expect(screen.getByText("逻辑与边界")).toBeInTheDocument();
    // 关闭性能 Agent 并保存
    await userEvent.click(screen.getByRole("switch", { name: "性能 开关" }));
    await userEvent.click(screen.getByRole("button", { name: "保存配置" }));

    await waitFor(() => {
      expect(apiPatch).toHaveBeenCalledWith(
        "/api/projects/p1/config",
        expect.objectContaining({
          enabled_agents: ["security", "logic_boundary", "conformance"],
        }),
      );
    });
  });

  it("keeps all general settings read-only for members", async () => {
    apiGet.mockResolvedValue({ ...PROJECT, role: "member" });
    renderAt("/projects/p1/settings/general");

    expect(
      await screen.findByText("只读访问——成员角色不可修改项目配置"),
    ).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "安全 开关" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "保存配置" })).toBeDisabled();
  });

  it("sends pasted rules as a multipart form field", async () => {
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/rules")
        ? { documents: [], active_version: null }
        : PROJECT,
    );
    renderAt("/projects/p1/settings/rules");
    await userEvent.type(
      await screen.findByPlaceholderText(/粘贴 Markdown/),
      "# Rule",
    );
    await userEvent.click(screen.getByRole("button", { name: "保存粘贴文本" }));
    const [url, body] = apiPut.mock.calls[0];
    expect(url).toBe("/api/projects/p1/rules");
    expect(body).toBeInstanceOf(FormData);
    expect(body.get("text")).toBe("# Rule");
  });

  it("keeps schedule and webhook write actions hidden for members", async () => {
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/review-schedules") ? [] : { ...PROJECT, role: "member" },
    );
    renderAt("/projects/p1/settings/schedules");
    await screen.findByText("只读访问——成员角色不可修改项目配置");
    expect(
      screen.queryByRole("button", { name: "创建定时计划" }),
    ).not.toBeInTheDocument();
  });

  it("limits admin member controls and keeps invitations owner-only", async () => {
    apiGet.mockImplementation(async (url) => {
      if (url.endsWith("/members"))
        return [
          {
            user_id: "owner-1",
            username: "owner",
            email: "o@example.com",
            role: "owner",
          },
          {
            user_id: "admin-1",
            username: "admin",
            email: "a@example.com",
            role: "admin",
          },
          {
            user_id: "member-1",
            username: "member",
            email: "m@example.com",
            role: "member",
          },
        ];
      if (url.endsWith("/invites")) return [];
      return { ...PROJECT, role: "admin" };
    });
    renderAt("/projects/p1/settings/members");

    expect(await screen.findByText("m@example.com")).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "member 角色" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "admin 角色" }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "移除" })).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "生成邀请链接" }),
    ).not.toBeInTheDocument();
  });

  it("shows a newly generated webhook secret once", async () => {
    apiGet.mockImplementation(async (url) => {
      if (url.endsWith("/webhook"))
        return { enabled: false, callback_path: "/api/webhooks/github/p1" };
      if (url.endsWith("/deliveries")) return [];
      return PROJECT;
    });
    apiPost.mockResolvedValue({ secret: "one-time-secret" });
    renderAt("/projects/p1/settings/webhooks");

    await userEvent.click(
      await screen.findByRole("button", { name: "生成 / 重置 Secret" }),
    );
    expect(await screen.findByText("one-time-secret")).toBeInTheDocument();
    expect(apiPost).toHaveBeenCalledWith("/api/projects/p1/webhook/secret");
  });

  it("creates a schedule with target and timezone settings", async () => {
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/review-schedules") ? [] : PROJECT,
    );
    renderAt("/projects/p1/settings/schedules");
    await userEvent.click(
      await screen.findByRole("button", { name: "创建定时计划" }),
    );
    await userEvent.click(
      screen.getByRole("combobox", { name: "评审目标类型" }),
    );
    await userEvent.click(await screen.findByText("GitHub PR"));
    await userEvent.type(
      screen.getByPlaceholderText("目标分支或 PR 基准"),
      "main",
    );
    await userEvent.clear(screen.getByPlaceholderText("时区"));
    await userEvent.type(screen.getByPlaceholderText("时区"), "UTC");
    await userEvent.click(screen.getByRole("button", { name: "创建" }));

    await waitFor(() =>
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/review-schedules",
        expect.objectContaining({
          target: { kind: "pull_request", ref: "main" },
          timezone: "UTC",
          follow_project_config: true,
        }),
      ),
    );
  });

  it("edits an existing schedule through the schedule API", async () => {
    const schedule = {
      id: "sched-1",
      target: { kind: "branch", ref: "main" },
      cadence: { type: "daily", time: "09:00" },
      timezone: "Asia/Shanghai",
      follow_project_config: true,
      enabled: true,
      next_due_at: null,
    };
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/review-schedules") ? [schedule] : PROJECT,
    );
    renderAt("/projects/p1/settings/schedules");
    await userEvent.click(await screen.findByRole("button", { name: "编辑" }));
    await userEvent.click(screen.getByRole("combobox", { name: "编辑周期" }));
    await userEvent.click(
      await screen.findByText("间隔（分钟）", {
        selector: ".ant-select-item-option-content",
      }),
    );
    await userEvent.clear(screen.getByPlaceholderText("间隔分钟（≥120）"));
    await userEvent.type(
      screen.getByPlaceholderText("间隔分钟（≥120）"),
      "180",
    );
    await userEvent.clear(screen.getByPlaceholderText("时区"));
    await userEvent.type(screen.getByPlaceholderText("时区"), "UTC");
    await userEvent.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() =>
      expect(apiPatch).toHaveBeenCalledWith(
        "/api/projects/p1/review-schedules/sched-1",
        expect.objectContaining({
          timezone: "UTC",
          cadence: { type: "interval", interval_minutes: 180 },
        }),
      ),
    );
  });

  it("lets weekly schedules choose a weekday and sends it to the API", async () => {
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/review-schedules") ? [] : PROJECT,
    );
    renderAt("/projects/p1/settings/schedules");
    await userEvent.click(
      await screen.findByRole("button", { name: "创建定时计划" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "计划周期" }));
    await userEvent.click(await screen.findByText("每周"));
    await userEvent.click(screen.getByRole("combobox", { name: "执行星期" }));
    await userEvent.click(await screen.findByText("星期三"));
    await userEvent.click(screen.getByRole("button", { name: "创建" }));

    await waitFor(() =>
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/review-schedules",
        expect.objectContaining({
          cadence: { type: "weekly", time: "09:00", weekday: 2 },
        }),
      ),
    );
  });

  it("blocks schedules shorter than 120 minutes", async () => {
    apiGet.mockImplementation(async (url) =>
      url.endsWith("/review-schedules") ? [] : PROJECT,
    );
    renderAt("/projects/p1/settings/schedules");
    await userEvent.click(
      await screen.findByRole("button", { name: "创建定时计划" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "计划周期" }));
    await userEvent.click(await screen.findByText("间隔（分钟）"));
    const interval = screen.getByPlaceholderText("间隔分钟（≥120）");
    await userEvent.clear(interval);
    await userEvent.type(interval, "60");
    await userEvent.click(screen.getByRole("button", { name: "创建" }));
    expect(screen.getByText("间隔不得少于 120 分钟")).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("keeps repository settings read-only for members", async () => {
    apiGet.mockResolvedValue({ ...PROJECT, role: "member" });
    renderAt("/projects/p1/settings/repository");
    await screen.findByText("已关联：octocat/demo");
    expect(screen.getByPlaceholderText("仓库 Owner")).toBeDisabled();
    expect(screen.getByPlaceholderText("仓库名")).toBeDisabled();
    expect(screen.getByRole("button", { name: "验证连接" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "保存仓库设置" })).toBeDisabled();
  });

  it("verifies repository before saving", async () => {
    renderAt("/projects/p1/settings/repository");
    await screen.findByText("已关联：octocat/demo");

    await userEvent.clear(screen.getByPlaceholderText("仓库 Owner"));
    await userEvent.type(screen.getByPlaceholderText("仓库 Owner"), "octocat");
    await userEvent.clear(screen.getByPlaceholderText("仓库名"));
    await userEvent.type(screen.getByPlaceholderText("仓库名"), "demo");
    await userEvent.type(screen.getByPlaceholderText(/访问令牌/), "gh-token");
    await userEvent.click(screen.getByRole("button", { name: "验证连接" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/repository/verify",
        {
          repository: { owner: "octocat", repo: "demo" },
          credentials: { token: "gh-token" },
        },
      );
    });
    await userEvent.click(screen.getByRole("button", { name: "保存仓库设置" }));
    await waitFor(() => {
      expect(apiPut).toHaveBeenCalledWith("/api/projects/p1/repository", {
        repository: { owner: "octocat", repo: "demo" },
        credentials: { token: "gh-token" },
      });
    });
  });
});

it("redirects the settings index to general", async () => {
  renderSettings(<SettingsPage />);
  expect(await screen.findByText("安全")).toBeVisible();
  expect(screen.getByTestId("location")).toHaveTextContent("/settings/general");
});

it.each([
  [403, "无权访问此内容"],
  [404, "页面不存在"],
])("renders the access fallback for %s", async (status, title) => {
  apiGet.mockRejectedValue({ status, detail: "Cannot access project" });
  renderSettings(<SettingsPage />, "/projects/p1/settings/general");
  expect(await screen.findByText(String(title))).toBeVisible();
});
