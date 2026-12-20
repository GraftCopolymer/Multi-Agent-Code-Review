import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { SettingsPage } from "./SettingsPage";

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
    enabled_agents: ["security", "logic_boundary", "performance", "conformance"],
    agent_prompts: {},
    arbitration_prompt: null,
    use_repository_context: true,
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
      expect(apiPost).toHaveBeenCalledWith("/api/projects/p1/repository/verify", {
        repository: { owner: "octocat", repo: "demo" },
        credentials: { token: "gh-token" },
      });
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
