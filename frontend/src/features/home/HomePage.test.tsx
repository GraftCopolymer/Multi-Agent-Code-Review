import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import type { TaskViewItem } from "../../api/types";
import { HomePage } from "./HomePage";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost: vi.fn(),
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

function row(overrides: Partial<TaskViewItem>): TaskViewItem {
  return {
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
    report_url: null,
    ...overrides,
  };
}

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderHome(initial = "/home") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/home" element={<HomePage />} />
            <Route path="/projects/:id" element={<div>项目页占位</div>} />
            <Route
              path="/reviews/:id/execution"
              element={<div>进度页占位</div>}
            />
            <Route path="/reviews/:id" element={<div>报告页占位</div>} />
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
});

describe("HomePage", () => {
  it("renders aggregated task rows from the feed", async () => {
    apiGet.mockResolvedValue({
      items: [row({}), row({ task_id: "2", target_object_key: "upload.py", conclusion: "green", state: "completed" })],
      total: 2,
    });
    renderHome();
    expect(await screen.findByText("片段 · def refund(order):")).toBeInTheDocument();
    expect(screen.getByText("片段 · upload.py")).toBeInTheDocument();
    const stamps = screen.getAllByTestId("verdict-stamp").map((s) => s.textContent);
    expect(stamps).toEqual(["YELLOW", "GREEN"]);
  });

  it("writes time filter into the url and refetches", async () => {
    apiGet.mockResolvedValue({ items: [], total: 0 });
    renderHome();
    await screen.findByText(/该范围内没有评审任务/);

    // 筛选器为下拉选择框：打开"时间"选择器并选择"三天内"
    const user = userEvent.setup();
    const timeFilter = screen.getByText("时间").closest("label");
    expect(timeFilter).not.toBeNull();
    await user.click(within(timeFilter as HTMLElement).getByRole("combobox"));
    await user.click(await screen.findByText("三天内"));

    await waitFor(() => {
      expect(apiGet).toHaveBeenLastCalledWith(
        "/api/tasks",
        expect.objectContaining({ range: "3d" }),
      );
    });
  });

  it("shows empty state with guidance when no tasks match", async () => {
    apiGet.mockResolvedValue({ items: [], total: 0 });
    renderHome();

    expect(await screen.findByText(/该范围内没有评审任务/)).toBeInTheDocument();
    expect(screen.getByText(/进入项目/)).toBeInTheDocument();
    expect(screen.getByText(/发起一次快速评审/)).toBeInTheDocument();
  });

  it("paginates with offset in the url", async () => {
    apiGet.mockResolvedValue({
      items: [row({}), row({ task_id: "2" })],
      total: 5,
    });
    renderHome("/home?limit=2&offset=2");

    await screen.findAllByText("片段 · def refund(order):");
    // offset=2 且 limit=2 → 第三页按钮可点；直接从 URL 参数验证查询
    const prev = screen.getByText("上一页").closest("button");
    expect(prev?.disabled).toBe(false);

    await waitFor(() => {
      expect(apiGet).toHaveBeenLastCalledWith(
        "/api/tasks",
        expect.objectContaining({ limit: 2, offset: 2 }),
      );
    });
  });

  it("passes filter params into the query", async () => {
    apiGet.mockResolvedValue({ items: [], total: 0 });
    renderHome("/home?status=unfinished&verdict=red&range=1d");

    await waitFor(() => {
      expect(apiGet).toHaveBeenLastCalledWith(
        "/api/tasks",
        expect.objectContaining({ range: "1d", status: "unfinished", verdict: "red" }),
      );
    });
    await screen.findByText(/该范围内没有评审任务/);
  });
});
