import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../theme/ThemeProvider";
import { AppShell } from "./AppShell";
import { SessionProvider } from "./auth";

const { apiGet, apiPost } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPost: vi.fn(),
}));
vi.mock("../api/client", () => ({
  apiGet,
  apiPost,
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderAt(initial: string) {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <SessionProvider>
            <Routes>
              <Route path="*" element={<AppShell><div data-testid="outlet">内容</div></AppShell>} />
            </Routes>
          </SessionProvider>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("review.token", "tok");
  apiGet.mockReset();
  apiPost.mockReset();
  apiGet.mockRejectedValue(Object.assign(new Error("x"), { status: 401, detail: "未登录" }));
});

describe("AppShell", () => {
  it("renders the four menu links with active highlight", async () => {
    renderAt("/home");
    await waitFor(() => {
      expect(screen.getByRole("link", { name: "主页" })).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: "项目" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "评审任务" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "快速评审" })).toBeInTheDocument();
    // 当前菜单高亮
    expect(screen.getByRole("link", { name: "主页" }).className).toContain("active");
    expect(screen.getByRole("link", { name: "项目" }).className).not.toContain("active");
  });

  it("keeps the projects menu selected on nested project routes", async () => {
    apiGet.mockResolvedValue({ id: "u1", email: "e@example.com", username: "dev" });
    renderAt("/projects/p1/tasks");
    // 面包屑与侧栏菜单都有"项目"链接；菜单选中态断言限定在侧栏菜单内
    const menu = screen.getByRole("menu");
    await waitFor(() => {
      expect(within(menu).getByRole("link", { name: "项目" }).className).toContain("active");
    });
  });

  it("collapses to icon-only sidebar and persists", async () => {
    renderAt("/home");
    const collapse = await screen.findByRole("button", { name: "折叠侧边栏" });
    await userEvent.click(collapse);
    expect(localStorage.getItem("review.sidebar")).toBe("collapsed");
    expect(screen.getByTestId("outlet")).toBeInTheDocument();
    // 折叠后标签由 CSS 隐藏，DOM 保留文本属 AntD 正常行为
  });

  it("renders breadcrumb from route", async () => {
    renderAt("/projects/abc/settings");
    await waitFor(() => {
      expect(screen.getAllByText("主页").length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText("项目").length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText("设置").length).toBeGreaterThanOrEqual(1);
    });
  });

  it("links the result-page breadcrumb 评审任务 back to /tasks", async () => {
    renderAt("/reviews/r1");
    // /reviews 不是真实路由；该前缀的面包屑必须跳任务库（侧栏菜单也有同名链接，限定面包屑）
    const crumb = (await screen.findAllByText("评审任务")).find((el) =>
      el.className.includes("shell-crumb-link"),
    );
    expect(crumb?.getAttribute("href")).toBe("/tasks");
  });

  it("shows username and logs out", async () => {
    apiGet.mockResolvedValue({ id: "u1", email: "dev@example.com", username: "林墨" });
    renderAt("/home");
    const menus = await screen.findAllByText("林墨");
    // AntD Dropdown 的菜单挂在 body 上，点击触发器后异步出现
    await userEvent.click(menus[menus.length - 1]);
    const logoutItem = await screen.findByText("登出", {}, { timeout: 3000 });
    await userEvent.click(logoutItem);
    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/auth/logout");
    });
  });
});
