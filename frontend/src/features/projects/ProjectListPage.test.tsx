import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { ProjectListPage } from "./ProjectListPage";

const { apiGet, apiPost } = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost,
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

const projects = [
  {
    id: "p1",
    name: "支付服务",
    role: "owner",
    created_at: "2026-12-20T09:00:00Z",
    repository: { owner: "octocat", repo: "demo", default_branch: "main" },
    rules_version: 3,
    task_count: 2,
    last_verdict: "yellow",
  },
  {
    id: "p2",
    name: "网关服务",
    role: "member",
    created_at: "2026-12-19T09:00:00Z",
    repository: null,
    rules_version: null,
    task_count: 0,
    last_verdict: null,
  },
];

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderList(initial = "/projects") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/projects" element={<ProjectListPage />} />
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
  apiGet.mockResolvedValue(projects);
  apiPost.mockReset();
});

describe("ProjectListPage", () => {
  it("renders project cards with enriched fields", async () => {
    renderList();

    expect(await screen.findByText("支付服务")).toBeInTheDocument();
    expect(screen.getByText("网关服务")).toBeInTheDocument();
    // 仓库 / 规范版本 / 任务数 / 最近结论 / 角色
    expect(screen.getByText(/octocat\/demo/)).toBeInTheDocument();
    expect(screen.getByText(/规范 v3/)).toBeInTheDocument();
    expect(screen.getByText(/2 个任务/)).toBeInTheDocument();
    expect(screen.getAllByText(/最近任务：/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByLabelText(/最近判定 YELLOW/)).toBeInTheDocument();
    expect(screen.getByText(/Owner/)).toBeInTheDocument();
  });

  it("filters managed scope and keyword via url", async () => {
    renderList("/projects?scope=managed");

    // 初始加载完成后：managed 过滤掉 member 角色的"网关服务"
    expect(await screen.findByText("支付服务")).toBeInTheDocument();
    expect(screen.queryByText("网关服务")).not.toBeInTheDocument();

    // 关键字搜索进 URL 并过滤（回车触发 onSearch）
    const search = screen.getByPlaceholderText(/搜索项目名/);
    await userEvent.type(search, "支付{enter}");
    await waitFor(() => {
      expect(screen.getByText("支付服务")).toBeInTheDocument();
    });
  });

  it("debounces project keywords into the shared URL", async () => {
    const user = userEvent.setup();
    renderList();
    const search = await screen.findByPlaceholderText(/搜索项目名/);
    await user.type(search, "网关");
    await waitFor(() => {
      expect(screen.queryByText("支付服务")).not.toBeInTheDocument();
      expect(screen.getByText("网关服务")).toBeInTheDocument();
    }, { timeout: 1000 });
  });

  it("opens the create dialog from query and creates a project", async () => {
    apiPost.mockResolvedValue({ id: "p3", name: "新项目", role: "owner", created_at: "x" });
    renderList("/projects?create=1");

    expect(await screen.findByText("创建项目")).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText("项目名称"), "新项目");
    await userEvent.click(screen.getByRole("button", { name: "创建并进入项目" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/projects", { name: "新项目" });
    });
    await waitFor(() => {
      expect(screen.getByText("项目页占位")).toBeInTheDocument();
    });
  });
});
