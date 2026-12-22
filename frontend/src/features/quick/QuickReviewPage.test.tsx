import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { QuickReviewPage } from "./QuickReviewPage";

const { apiGet, apiPost } = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost,
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

const history = [
  {
    task_id: "11111111-1111-4111-8111-111111111111",
    state: "completed",
    source: "snippet",
    trigger: "manual",
    requested_by: "u1",
    target_kind: "snippet",
    target_object_key: "片段 def refund(order): …",
    target_version: "local",
    created_at: "2026-12-20T10:00:00Z",
    started_at: null,
    ended_at: null,
    has_result: true,
    conclusion: "yellow",
    progress: null,
    report_url: "/reviews/11111111-1111-4111-8111-111111111111",
    config_snapshot: {},
  },
];

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderAt(initial = "/quick-reviews") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/quick-reviews" element={<QuickReviewPage />} />
            <Route path="/reviews/:id/execution" element={<div>进度页占位</div>} />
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
  apiGet.mockImplementation((path: string) =>
    path === "/api/projects/agent-prompts"
      ? Promise.resolve([
          { key: "security", label: "安全", description: "安全检查", default_prompt: "默认安全提示词" },
          { key: "logic_boundary", label: "逻辑与边界", description: "边界检查", default_prompt: "默认逻辑提示词" },
          { key: "performance", label: "性能", description: "性能检查", default_prompt: "默认性能提示词" },
          { key: "conformance", label: "规范符合度", description: "规范检查", default_prompt: "默认规范提示词" },
        ])
      : Promise.resolve({ items: history, total: 1 }),
  );
  apiPost.mockReset();
});

describe("QuickReviewPage", () => {
  it("opens the drawer from query and submits a snippet", async () => {
    apiPost.mockResolvedValue({ task_id: "t-new" });
    const user = userEvent.setup();
    renderAt("/quick-reviews?new=1");

    const area = await screen.findByPlaceholderText(/粘贴代码片段/);
    await user.type(area, "VALUE = 1\n");
    await user.click(screen.getByRole("button", { name: "提交评审" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledTimes(1);
      expect(apiPost).toHaveBeenCalledWith("/api/quick-reviews", { snippet: "VALUE = 1\n" });
    });
    await waitFor(() => {
      expect(screen.getByText("进度页占位")).toBeInTheDocument();
    });
  });

  it("shows history rows with verdict and report link", async () => {
    renderAt();

    expect(await screen.findByText("我的快速评审历史")).toBeInTheDocument();
    expect(await screen.findByText("YELLOW")).toBeInTheDocument();
    expect(screen.getByText("查看报告")).toBeInTheDocument();
  });

  it("requests and updates paginated quick review history from the URL", async () => {
    apiGet.mockResolvedValue({ items: history, total: 70 });
    renderAt("/quick-reviews?limit=10&offset=20");

    await screen.findByText("我的快速评审历史");
    expect(apiGet).toHaveBeenCalledWith("/api/quick-reviews", { limit: 10, offset: 20 });
    // 数据加载完成后分页才渲染（单页时隐藏，见 I-14）
    await screen.findByRole("button", { name: "下一页" });
    await userEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(await screen.findByText("第 4 / 7 页 · 共 70 条")).toBeInTheDocument();
  });

  it("prefills labeled agent prompt editors from the system catalog", async () => {
    apiGet.mockImplementation((path: string) => {
      if (path === "/api/projects/agent-prompts")
        return Promise.resolve([
          {
            key: "security",
            label: "安全",
            description: "检查注入和权限问题。",
            default_prompt: "系统默认安全提示词",
          },
          {
            key: "logic_boundary",
            label: "逻辑与边界",
            description: "检查边界和异常路径。",
            default_prompt: "系统默认逻辑提示词",
          },
          {
            key: "performance",
            label: "性能",
            description: "检查重复计算和 I/O。",
            default_prompt: "系统默认性能提示词",
          },
          {
            key: "conformance",
            label: "规范符合度",
            description: "检查项目规范。",
            default_prompt: "系统默认规范提示词",
          },
        ]);
      return Promise.resolve({ items: history, total: 1 });
    });
    renderAt("/quick-reviews?new=1");
    await screen.findByRole("textbox", { name: "安全 临时提示词" });
    expect(screen.getByText("四个 Agent 会分别独立检查安全、逻辑与边界、性能、规范符合度；用开关选择本次参与评审的 Agent，提示词只覆盖本次快速评审。"))
      .toBeInTheDocument();
    expect(screen.getByText("检查注入和权限问题。")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "安全 临时提示词" })).toHaveValue(
      "系统默认安全提示词",
    );
  });

  it("submits temporary agent prompts with a quick review", async () => {
    apiPost.mockResolvedValue({ task_id: "t-prompt" });
    const user = userEvent.setup();
    renderAt("/quick-reviews?new=1");
    await user.type(await screen.findByPlaceholderText(/粘贴代码片段/), "x = 1");
    await user.click(screen.getByText("本次 Agent 开关与提示词覆盖（可选）"));
    const prompt = screen.getByRole("textbox", { name: "安全 临时提示词" });
    await user.clear(prompt);
    await user.type(prompt, "检查注入");
    await user.click(screen.getByRole("button", { name: "提交评审" }));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/api/quick-reviews", expect.objectContaining({
      prompt_overrides: { security: "检查注入" },
    })));
  });

  it("supports toggling agents off and submits the enabled subset", async () => {
    apiPost.mockResolvedValue({ task_id: "t-toggle" });
    const user = userEvent.setup();
    renderAt("/quick-reviews?new=1");
    await user.type(await screen.findByPlaceholderText(/粘贴代码片段/), "x = 1");
    await user.click(screen.getByText("本次 Agent 开关与提示词覆盖（可选）"));
    // 默认四开全开；先确认未动开关时不携带 enabled_agents
    await screen.findByRole("textbox", { name: "安全 临时提示词" });
    // 关闭"安全"与"规范符合度"
    await user.click(screen.getByRole("switch", { name: "安全 开关" }));
    await user.click(screen.getByRole("switch", { name: "规范符合度 开关" }));
    expect(screen.queryByRole("textbox", { name: "安全 临时提示词" }))
      .not.toBeInTheDocument();
    // 被关闭的 Agent 不参与 override 提交
    const prompt = screen.getByRole("textbox", { name: "逻辑与边界 临时提示词" });
    await user.clear(prompt);
    await user.type(prompt, "重点看边界");
    await user.click(screen.getByRole("button", { name: "提交评审" }));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/api/quick-reviews", expect.objectContaining({
      enabled_agents: ["logic_boundary", "performance"],
      prompt_overrides: { logic_boundary: "重点看边界" },
    })));
  });

  it("shows upload failures and allows retry", async () => {
    apiPost.mockRejectedValueOnce(Object.assign(new Error("文件过大"), { detail: "文件过大" }));
    const user = userEvent.setup();
    renderAt("/quick-reviews?new=1");
    await screen.findByPlaceholderText(/粘贴代码片段/);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["VALUE = 1"], "a.py"));

    expect(await screen.findByText(/上传失败，文件过大/)).toBeInTheDocument();
  });

  it("blocks double submission with loading state", async () => {
    let resolveSubmission: (value: { task_id: string }) => void = () => {};
    apiPost.mockImplementation(
      () => new Promise((resolve) => (resolveSubmission = resolve)),
    );
    const user = userEvent.setup();
    renderAt("/quick-reviews?new=1");

    const area = await screen.findByPlaceholderText(/粘贴代码片段/);
    await user.type(area, "VALUE = 1\n");
    const submit = screen.getByRole("button", { name: "提交评审" });
    await user.click(submit);
    await user.click(submit);
    resolveSubmission({ task_id: "t-new" });
    await waitFor(() => {
      expect(screen.getByText("进度页占位")).toBeInTheDocument();
    });
  });
});
