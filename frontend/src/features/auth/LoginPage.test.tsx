import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { LoginPage } from "./LoginPage";

const { apiPost } = vi.hoisted(() => ({
  apiPost: vi.fn(),
}));
vi.mock("../../api/client", () => ({
  apiPost,
  setToken: vi.fn(),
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

function renderAt(initial: string, onNext?: () => void) {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/home" element={<div>主页占位</div>} />
          <Route path="*" element={<div data-testid="missing">missing</div>} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );
  void onNext;
}

beforeEach(() => {
  localStorage.clear();
  apiPost.mockReset();
});

describe("LoginPage", () => {
  it("logs in and follows the next parameter", async () => {
    apiPost.mockResolvedValue({ token: "tok", expires_at: "x", user: { id: "u", email: "e", username: "n" } });
    const user = userEvent.setup();
    renderAt("/login?next=%2Fhome");

    await user.type(screen.getByPlaceholderText("邮箱"), "dev@example.com");
    await user.type(screen.getByPlaceholderText("密码"), "password-8");
    await user.click(screen.getByRole("button", { name: "登录" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/auth/login", {
        email: "dev@example.com",
        password: "password-8",
      });
    });
    await waitFor(() => {
      expect(screen.getByText("主页占位")).toBeInTheDocument();
    });
  });

  it("register mode requires username and calls register", async () => {
    apiPost.mockResolvedValue({ token: "tok", expires_at: "x", user: { id: "u", email: "e", username: "n" } });
    const user = userEvent.setup();
    renderAt("/login?mode=register");

    await user.type(screen.getByPlaceholderText("邮箱"), "dev@example.com");
    await user.type(screen.getByPlaceholderText("用户名"), "dev");
    await user.type(screen.getByPlaceholderText("密码"), "password-8");
    await user.type(screen.getByPlaceholderText("验证码"), "123456");
    await user.click(screen.getByRole("button", { name: "注册并登录" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/auth/register", {
        email: "dev@example.com",
        username: "dev",
        password: "password-8",
        code: "123456",
      });
    });
  });

  it("shows backend error detail on failure", async () => {
    apiPost.mockRejectedValue(Object.assign(new Error("口令错误"), { status: 400, detail: "口令错误" }));
    const user = userEvent.setup();
    renderAt("/login");

    await user.type(screen.getByPlaceholderText("邮箱"), "dev@example.com");
    await user.type(screen.getByPlaceholderText("密码"), "wrong");
    await user.click(screen.getByRole("button", { name: "登录" }));

    await waitFor(() => {
      expect(screen.getByText("口令错误")).toBeInTheDocument();
    });
  });
});
