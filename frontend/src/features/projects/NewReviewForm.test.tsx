import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { NewReviewForm } from "./NewReviewForm";

const { apiPost } = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock("../../api/client", () => ({
  apiGet: vi.fn(),
  apiPost,
  apiText: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderForm(initial = "/projects/p1/new") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/reviews/:id/execution" element={<div>进度页占位</div>} />
            <Route path="*" element={<NewReviewForm projectId="p1" />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("review.token", "tok");
  apiPost.mockReset();
});

describe("NewReviewForm", () => {
  it("submits a snippet review with project config defaults", async () => {
    apiPost.mockResolvedValue({ task_id: "t1" });
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByText("粘贴片段"));
    await user.type(screen.getByPlaceholderText(/粘贴代码片段/), "VALUE = 1\n");
    await user.click(screen.getByRole("button", { name: "开始评审" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/reviews",
        expect.objectContaining({ snippet: "VALUE = 1\n" }),
      );
    });
    await waitFor(() => {
      expect(screen.getByText("进度页占位")).toBeInTheDocument();
    });
  });

  it("submits a PR link and allows context level override", async () => {
    apiPost.mockResolvedValue({ task_id: "t2" });
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByText("GitHub PR"));
    await user.type(screen.getByPlaceholderText(/https:\/\/github\.com/), "https://github.com/octocat/demo/pull/7");
    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByText("完整代码库上下文（repository）"));
    await user.click(screen.getByRole("button", { name: "开始评审" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/reviews",
        expect.objectContaining({
          pull_request: "https://github.com/octocat/demo/pull/7",
          context_level: "repository",
        }),
      );
    });
  });

  it("uploads files before submitting", async () => {
    apiPost
      .mockResolvedValueOnce({ upload_id: "up1", filename: "a.py", size: 5 })
      .mockResolvedValueOnce({ task_id: "t3" });
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByText("上传文件"));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input).not.toBeNull();
    await user.upload(input, new File(["VALUE = 1"], "a.py"));
    await user.click(screen.getByRole("button", { name: "开始评审" }));

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith("/api/uploads", expect.anything(), {
        project_id: "p1",
      });
    });
    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        "/api/projects/p1/reviews",
        expect.objectContaining({ upload_ids: ["up1"] }),
      );
    });
  });

  it("reports upload errors to the user and Ant Upload", async () => {
    apiPost.mockRejectedValueOnce(Object.assign(new Error("文件过大"), { detail: "文件过大" }));
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByText("上传文件"));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["VALUE = 1"], "a.py"));

    expect(await screen.findByText(/文件过大/)).toBeInTheDocument();
    expect(screen.getByText(/上传失败/)).toBeInTheDocument();
  });

  it("rejects submission without any source", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("button", { name: "开始评审" }));

    expect(screen.getByText(/选择一个代码来源/)).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();
  });
});
