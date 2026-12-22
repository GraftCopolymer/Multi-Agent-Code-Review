import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { ProjectPage, ProjectTasksTab } from "./ProjectPage";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost: vi.fn(),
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

function renderAt(initial = "/projects/p1") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/projects/:id" element={<ProjectPage />}>
              <Route path="tasks" element={<ProjectTasksTab />} />
              <Route path="new" element={<div>发起评审表单</div>} />
              <Route path="settings/*" element={<div>项目设置</div>} />
            </Route>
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
  apiGet.mockImplementation((path: string) => {
    if (path.includes("/config") || path.match(/\/api\/projects\/[^/]+$/)) {
      return Promise.resolve(PROJECT);
    }
    if (path.includes("/reviews")) {
      return Promise.resolve({
        items: [
          {
            task_id: "11111111-1111-4111-8111-111111111111",
            project_id: "p1",
            project_name: "支付服务",
            is_quick: false,
            trigger: "manual",
            source: "snippet",
            target_kind: "snippet",
            target_object_key: "def refund(order):\n    return charge(order)",
            target_version: "local",
            state: "completed",
            conclusion: "yellow",
            created_at: "2026-12-20T10:00:00Z",
            started_at: null,
            ended_at: null,
            progress: null,
          },
        ],
        total: 1,
      });
    }
    return Promise.resolve({});
  });
});

describe("ProjectPage", () => {
  it("switches tabs via URL and updates the URL on tab click", async () => {
    const user = userEvent.setup();
    renderAt("/projects/p1/new");
    await screen.findByText("发起评审表单", {}, { timeout: 3000 });
    expect(screen.getByRole("tab", { name: "发起评审" })).toHaveAttribute("aria-selected", "true");

    await user.click(screen.getByRole("tab", { name: "任务历史" }));
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "任务历史" })).toHaveAttribute("aria-selected", "true");
    });
  });

  it("renders project tabs with active task-history tab", async () => {
    renderAt("/projects/p1/tasks");

    // Tabs：任务历史 / 发起评审 / 设置（顶栏面包屑由 AppShell 承载，此处不再重复）
    expect(await screen.findByRole("tab", { name: "任务历史" }, { timeout: 3000 })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "发起评审" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "设置" })).toBeInTheDocument();
    // 任务历史内容
    expect(await screen.findByText("片段 · def refund(order):")).toBeInTheDocument();
  });

  it("requests the task history page named by the URL", async () => {
    renderAt("/projects/p1/tasks?limit=10&offset=20");
    await screen.findByText("片段 · def refund(order):");

    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith("/api/projects/p1/reviews", { limit: 10, offset: 20 });
    });
  });

  it("shows 404 fallback when the project is not found", async () => {
    apiGet.mockImplementation((path: string) => {
      if (path.match(/\/api\/projects\/[^/]+$/)) {
        return Promise.reject(Object.assign(new Error("x"), { status: 404, detail: "项目不存在" }));
      }
      return Promise.resolve({ items: [], total: 0 });
    });
    renderAt("/projects/missing");

    expect(await screen.findByText(/项目不存在/)).toBeInTheDocument();
  });
});
