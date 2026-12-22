import userEvent from "@testing-library/user-event";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import type { ProjectOut } from "../../api/types";
import { TasksPage } from "./TasksPage";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost: vi.fn(),
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

const projects: ProjectOut[] = [
  {
    id: "22222222-2222-4222-8222-222222222222",
    name: "支付服务",
    role: "owner",
    created_at: "2026-12-20T09:00:00Z",
    repository: null,
    rules_version: null,
    task_count: 2,
    last_verdict: "yellow",
  },
];

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderTasks(initial = "/tasks") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/tasks" element={<TasksPage />} />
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
    if (path.startsWith("/api/projects")) {
      return Promise.resolve(projects);
    }
    // /api/tasks
    return Promise.resolve({
      items: [
        {
          task_id: "11111111-1111-4111-8111-111111111111",
          project_id: "22222222-2222-4222-8222-222222222222",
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
  });
});

describe("TasksPage", () => {
  it("renders the full task library with project filter", async () => {
    renderTasks();

    expect(await screen.findByText("片段 · def refund(order):")).toBeInTheDocument();
    expect(screen.getByText("全部任务")).toBeInTheDocument();
    // 项目下拉可筛选
    expect(screen.getAllByText("全部项目").length).toBeGreaterThanOrEqual(1);
  });

  it("passes project and keyword filters into the query", async () => {
    renderTasks("/tasks?project_id=22222222-2222-4222-8222-222222222222&q=refund");
    await screen.findByText("片段 · def refund(order):");

    await waitFor(() => {
      const taskCalls = apiGet.mock.calls.filter(([p]) => p === "/api/tasks");
      expect(taskCalls[taskCalls.length - 1][1]).toEqual(
        expect.objectContaining({
          project_id: "22222222-2222-4222-8222-222222222222",
          q: "refund",
        }),
      );
    });
  });

  it("debounces keyword input into the URL and API query", async () => {
    const user = userEvent.setup();
    renderTasks();
    const input = screen.getByPlaceholderText("搜索目标（PR / 文件 / 片段）");
    await user.type(input, "refund");
    await waitFor(() => {
      const taskCalls = apiGet.mock.calls.filter(([path]) => path === "/api/tasks");
      expect(taskCalls.at(-1)?.[1]).toEqual(expect.objectContaining({ q: "refund" }));
    }, { timeout: 1000 });
  });

  it("defaults to all time ranges", async () => {
    renderTasks();
    await screen.findByText("片段 · def refund(order):");

    await waitFor(() => {
      const taskCalls = apiGet.mock.calls.filter(([p]) => p === "/api/tasks");
      const last = taskCalls[taskCalls.length - 1][1];
      expect(last).toEqual(expect.objectContaining({ range: "all" }));
    });
  });
});
