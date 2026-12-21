import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { JoinPage } from "./JoinPage";

const { apiGet, apiPost, setToken } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPost: vi.fn(),
  setToken: vi.fn(),
}));
vi.mock("../../api/client", () => ({
  apiGet,
  apiPost,
  apiText: vi.fn(),
  apiPut: vi.fn(),
  apiPatch: vi.fn(),
  apiDelete: vi.fn(),
  setToken,
  getToken: () => localStorage.getItem("review.token"),
  ApiError: class ApiError extends Error {
    status: number;
    detail: string;
    constructor(status: number, detail: string) {
      super(detail);
      this.status = status;
      this.detail = detail;
    }
  },
}));

function renderAt(initial: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/join" element={<JoinPage />} />
            <Route path="/login" element={<div>登录页占位</div>} />
            <Route path="/projects/:id" element={<div>项目页占位</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  apiGet.mockReset();
  apiPost.mockReset();
});

describe("JoinPage", () => {
  it("asks to log in first when unauthenticated, preserving the token", async () => {
    apiGet.mockRejectedValue(Object.assign(new Error("x"), { status: 401, detail: "未登录" }));
    renderAt("/join?token=abc123");

    // 页面出现引导文案后由用户点击跳登录
    const guide = await screen.findByText(/加入项目需要先登录/);
    expect(guide).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "去登录 / 注册" }));
    await waitFor(() => {
      expect(screen.getByText("登录页占位")).toBeInTheDocument();
    });
  });

  it("shows sign-in guidance without calling the session endpoint when there is no token", async () => {
    apiGet.mockRejectedValue(Object.assign(new Error("x"), { status: 401, detail: "未登录" }));
    renderAt("/join?token=abc123");

    expect(await screen.findByText(/加入项目需要先登录/)).toBeInTheDocument();
    expect(apiGet).not.toHaveBeenCalled();
  });

  it("auto-redeems when authenticated and navigates to the project", async () => {
    localStorage.setItem("review.token", "session");
    apiGet.mockResolvedValue({ id: "u1", email: "dev@example.com", username: "dev" });
    apiPost.mockResolvedValue({ project_id: "p1", role: "member" });
    renderAt("/join?token=abc123");

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/invites/redeem", { token: "abc123" });
    });
    await waitFor(() => {
      expect(screen.getByText("项目页占位")).toBeInTheDocument();
    });
  });

  it("shows the backend reason when redemption fails", async () => {
    localStorage.setItem("review.token", "session");
    apiGet.mockResolvedValue({ id: "u1", email: "dev@example.com", username: "dev" });
    apiPost.mockRejectedValue(Object.assign(new Error("x"), { status: 400, detail: "邀请链接无效或已过期" }));
    renderAt("/join?token=abc123");

    await waitFor(() => {
      expect(screen.getByText("邀请链接无效或已过期")).toBeInTheDocument();
    });
  });
});
