import userEvent from "@testing-library/user-event";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import type { ReviewResult } from "../../api/types";
import { ResultPage } from "./ResultPage";

const task = {
  task_id: "t-1",
  state: "completed" as const,
  source: "pull_request",
  trigger: "manual",
  requested_by: "u1",
  project_id: "p1",
  target_kind: "pull_request",
  target_object_key: "org/repo#42",
  target_version: "8ead2a052a44",
  created_at: "2026-12-20T10:00:00Z",
  started_at: "2026-12-20T10:01:00Z",
  ended_at: "2026-12-20T10:02:00Z",
  has_result: true,
  conclusion: "yellow" as const,
  config_snapshot: {},
};

const result: ReviewResult = {
  state: "completed",
  version: "8ead2a052a44",
  merge_base: null,
  input_bytes: 100,
  input_diff: "",
  input_budget: 200000,
  input_truncated: false,
  input_ratio: 1,
  rules_used: [],
  tool_events: [],
  raw_findings: [
    {
      id: "security-1",
      agent: "security",
      location: {
        path: "src/pay/refund.py",
        side: "new",
        start_line: 41,
        end_line: 41,
      },
      kind: "risk",
      description: "安全：重试无上限",
      severity: "high",
      suggestion: "加上限",
      confidence: 0.8,
      trigger: "t",
      impact: "i",
      evidence: [],
    },
    {
      id: "logic_boundary-1",
      agent: "logic_boundary",
      location: {
        path: "src/pay/refund.py",
        side: "new",
        start_line: 41,
        end_line: 41,
      },
      kind: "risk",
      description: "逻辑：同一路径线程占用",
      severity: "high",
      suggestion: "加上限",
      confidence: 0.7,
      trigger: "t",
      impact: "i",
      evidence: [],
    },
    {
      id: "performance-1",
      agent: "performance",
      location: {
        path: "src/pay/idempotency.py",
        side: "new",
        start_line: 18,
        end_line: 18,
      },
      kind: "perf",
      description: "性能：重复计算",
      severity: "medium",
      suggestion: "缓存",
      confidence: 0.6,
      trigger: "t",
      impact: "i",
      evidence: [],
    },
  ],
  superseded_findings: [
    {
      id: "old-1",
      agent: "security",
      location: {
        path: "src/pay/refund.py",
        side: "new",
        start_line: 9,
        end_line: 9,
      },
      kind: "risk",
      description: "旧版本意见",
      severity: "low",
      suggestion: "忽略",
      confidence: 0.4,
      trigger: "t",
      impact: "i",
      evidence: [],
    },
  ],
  reloads: [],
  arbitration: [
    {
      id: "arb-1",
      kind: "merged",
      source_ids: ["security-1", "logic_boundary-1"],
      rationale: "同一根因，合并为一条",
    },
  ],
  arbitration_failures: [],
  final_findings: [
    {
      id: "final-1",
      location: {
        path: "src/pay/refund.py",
        side: "new",
        start_line: 41,
        end_line: 41,
      },
      kind: "risk",
      description: "重试无上限，失败会阻塞请求线程",
      severity: "high",
      suggestion: "加上限与退避",
      confidence: 0.8,
      source_ids: ["security-1", "logic_boundary-1"],
      decision_ids: ["arb-1"],
    },
    {
      id: "final-2",
      location: {
        path: "src/pay/idempotency.py",
        side: "new",
        start_line: 18,
        end_line: 18,
      },
      kind: "perf",
      description: "重复计算",
      severity: "medium",
      suggestion: "缓存",
      confidence: 0.6,
      source_ids: ["performance-1"],
      decision_ids: [],
    },
  ],
  coverage: {
    complete: false,
    attempted: ["security", "logic_boundary", "performance", "conformance"],
    succeeded: ["security", "logic_boundary", "performance"],
    failed: [{ agent: "conformance", reason: "模型超时" }],
    input_complete: true,
    input_files_declared: null,
    input_files_in_diff: null,
  },
  conclusion: { verdict: "yellow", rationale: "存在 high 或 critical 问题" },
  usage: { input_tokens: 12408, output_tokens: 900 },
  prompt_versions: {},
  file_snapshots: [
    { path: "src/pay/refund.py", status: "modified", changed_lines: [41] },
  ],
  file_bodies: {},
};

vi.mock("./monaco", () => ({}));
vi.mock("@monaco-editor/react", () => ({
  default: ({ value }: { value: string }) => (
    <pre data-testid="code-editor">{value}</pre>
  ),
}));

const { apiGet, apiText } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiText: vi.fn(),
}));
vi.mock("../../api/client", () => ({
  apiGet,
  apiText,
  apiPost: vi.fn(),
  setToken: vi.fn(),
  getToken: vi.fn(() => "tok"),
  ApiError: class ApiError extends Error {},
}));

function qc() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function LocationSearch() {
  const location = useLocation();
  return <output data-testid="location-search">{location.search}</output>;
}

function renderResult(id = "t-1", search = "") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[`/reviews/${id}${search}`]}>
          <Routes>
            <Route
              path="/reviews/:id"
              element={
                <>
                  <ResultPage />
                  <LocationSearch />
                </>
              }
            />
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
  apiText.mockReset();
  apiGet.mockImplementation((path: string) => {
    if (path.endsWith("/result")) return Promise.resolve(result);
    if (path.endsWith("/report.md")) return Promise.resolve("# 报告");
    if (path === "/api/reviews/t-1")
      return Promise.resolve({ ...task, task_id: "t-1" });
    if (path === "/api/reviews/t-1/files")
      return Promise.resolve({
        path: "src/pay/refund.py",
        content: "line",
        status: "modified",
        changed_lines: [41],
      });
    return Promise.resolve({});
  });
  apiText.mockResolvedValue("# 报告");
});

afterEach(() => vi.restoreAllMocks());

describe("ResultPage", () => {
  it("shows coverage failure reasons, finding source agents, and arbitration rationale", async () => {
    const user = userEvent.setup();
    renderResult();

    // Agent 覆盖默认折叠：失败原因不可见
    expect(
      await screen.findByText(/Agent 覆盖 · 3\/4 已完成 · 原始意见 3 条 · 1 个失败维度/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/失败：模型超时/)).not.toBeInTheDocument();
    await user.click(screen.getByText(/Agent 覆盖 · 3\/4 已完成/));
    expect(await screen.findByText(/失败：模型超时/)).toBeInTheDocument();
    const sources = screen.getAllByLabelText("来源 Agent")[0];
    expect(sources).toHaveTextContent("安全");
    expect(sources).toHaveTextContent("逻辑与边界");
    expect(
      screen.getByText(/仲裁依据：同一根因，合并为一条/),
    ).toBeInTheDocument();
  });

  it("distinguishes disabled agents from agents that failed", async () => {
    apiGet.mockImplementation((path: string) =>
      Promise.resolve(
        path.endsWith("/result")
          ? {
              ...result,
              coverage: {
                ...result.coverage,
                attempted: ["security", "conformance"],
                succeeded: ["security"],
              },
            }
          : task,
      ),
    );
    const user = userEvent.setup();
    renderResult();
    await user.click(
      await screen.findByText(/Agent 覆盖 · 1\/2 已完成 · 原始意见 3 条 · 1 个失败维度/),
    );
    expect(await screen.findAllByText("未启用")).toHaveLength(2);
    expect(screen.getByText("失败：模型超时")).toBeInTheDocument();
  });

  it("addresses the diff and task detail drawers in the URL", async () => {
    renderResult();

    await userEvent.click(
      await screen.findByRole("button", { name: "查看 diff" }),
    );
    expect(screen.getByTestId("location-search")).toHaveTextContent("diff=1");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await userEvent.click(screen.getByRole("link", { name: "任务详情" }));
    expect(screen.getByTestId("location-search")).toHaveTextContent("detail=1");
    expect(await screen.findByText("u1")).toBeInTheDocument();
  });

  it("reopens a shared diff and selected file without requiring clicks", async () => {
    renderResult(
      "t-1",
      "?diff=1&file=src%2Fpay%2Frefund.py&line=41&evidence=superseded",
    );
    await waitFor(() =>
      expect(apiText).toHaveBeenCalledWith("/api/reviews/t-1/diff"),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(await screen.findByText("旧版本意见")).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith("/api/reviews/t-1/files", {
      path: "src/pay/refund.py",
    });
  });

  it("surfaces a report download failure", async () => {
    apiText.mockRejectedValueOnce({ detail: "报告不可用" });
    renderResult();
    await userEvent.click(
      await screen.findByRole("button", { name: "下载 Markdown 报告" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("报告不可用");
  });

  it("downloads the report and releases the object URL", async () => {
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    const createObjectURL = vi.fn(() => "blob:report");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: createObjectURL,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: revokeObjectURL,
    });
    renderResult();
    await userEvent.click(
      await screen.findByRole("button", { name: "下载 Markdown 报告" }),
    );
    await waitFor(() =>
      expect(revokeObjectURL).toHaveBeenCalledWith("blob:report"),
    );
    expect(createObjectURL).toHaveBeenCalledWith(
      expect.objectContaining({ type: "text/markdown;charset=utf-8" }),
    );
    expect(click.mock.instances[0]).toHaveAttribute(
      "download",
      "review-t-1.md",
    );
    expect(click.mock.instances[0]).not.toBeInTheDocument();
  });

  it("renders verdict seal, meta and final findings", async () => {
    renderResult();

    expect(await screen.findByText("YELLOW")).toBeInTheDocument();
    expect(screen.getAllByText(/建议/).length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getByText("重试无上限，失败会阻塞请求线程"),
    ).toBeInTheDocument();
    expect(screen.getByText("重复计算")).toBeInTheDocument();
    // 来源意见追溯（合并后两个来源都出现）
    expect(screen.getAllByText(/security-1/).length).toBeGreaterThanOrEqual(1);
    // 元信息
    expect(screen.getByText(/8ead2a052a44/)).toBeInTheDocument();
    expect(screen.getByText(/12,?408|12408/)).toBeInTheDocument();
  });

  it("opens the finding location in the code panel", async () => {
    renderResult();
    await screen.findByText("重试无上限，失败会阻塞请求线程");

    await userEvent.click(
      screen.getByRole("button", { name: "重试无上限，失败会阻塞请求线程" }),
    );
    expect(screen.getByTestId("location-search")).toHaveTextContent(
      "file=src%2Fpay%2Frefund.py&line=41",
    );
    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith("/api/reviews/t-1/files", {
        path: "src/pay/refund.py",
      });
    });
  });

  it("renders the evidence rail with arbitration decisions", async () => {
    renderResult();

    expect(await screen.findByText(/已合并/)).toBeInTheDocument();
    expect(screen.getAllByText(/同一根因，合并为一条/)[0]).toBeInTheDocument();
  });

  it("locks the viewport into three columns with the coverage section collapsed", async () => {
    renderResult();
    expect(await screen.findByText(/最终问题（2）/)).toBeInTheDocument();
    expect(screen.getByText("代码定位")).toBeInTheDocument();
    expect(screen.getByText("来源与仲裁")).toBeInTheDocument();
    const columns = document.querySelector(".review-report-columns");
    expect(columns?.children.length).toBe(3);
    expect(document.querySelector(".review-report-fixed")).not.toBeNull();
    expect(document.querySelector(".review-agents-collapse")).not.toBeNull();
  });

  it("groups findings by file with counts and switches file via group header", async () => {
    const user = userEvent.setup();
    apiGet.mockImplementation((path: string) => {
      if (path.endsWith("/result"))
        return Promise.resolve({
          ...result,
          file_snapshots: [
            { path: "src/pay/refund.py", status: "modified", changed_lines: [41] },
            { path: "src/pay/idempotency.py", status: "added", changed_lines: [18] },
          ],
        });
      if (path.endsWith("/files"))
        return Promise.resolve({
          path: "src/pay/idempotency.py",
          content: "idem",
          status: "added",
          changed_lines: [18],
        });
      if (path === "/api/reviews/t-1")
        return Promise.resolve({ ...task, task_id: "t-1" });
      if (path.endsWith("/report.md")) return Promise.resolve("# 报告");
      return Promise.resolve({});
    });
    renderResult();

    expect(await screen.findByText(/最终问题（2）/)).toBeInTheDocument();
    // 按文件分组：组头含路径、状态与意见数
    expect(screen.getAllByText("src/pay/refund.py").length).toBeGreaterThan(0);
    expect(screen.getAllByText("src/pay/idempotency.py").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/1 条/).length).toBe(2);
    // 页签渲染两文件并带徽标
    expect(screen.getAllByText(/修改 1 行/).length).toBe(2);
    // 点击组头 → 中栏切换文件
    const groupPath = screen
      .getAllByText("src/pay/idempotency.py")
      .find((el) => el.className.includes("review-fgroup-path"));
    expect(groupPath).toBeDefined();
    await user.click(groupPath as HTMLElement);
    expect(screen.getByTestId("location-search")).toHaveTextContent(
      "file=src%2Fpay%2Fidempotency.py",
    );
  });

  it("keeps a flat finding list and hides tabs for a single file", async () => {
    renderResult();
    expect(await screen.findByText(/最终问题（2）/)).toBeInTheDocument();
    expect(document.querySelector(".review-file-tabs")).toBeNull();
    expect(document.querySelector(".review-fgroup")).toBeNull();
    expect(document.querySelectorAll(".review-finding").length).toBe(2);
  });

  it("handles 404 with fallback message", async () => {
    apiGet.mockImplementation((path: string) => {
      if (path.endsWith("/result")) {
        return Promise.reject(
          Object.assign(new Error("x"), {
            status: 404,
            detail: "评审结果尚未生成",
          }),
        );
      }
      return Promise.reject(
        Object.assign(new Error("x"), {
          status: 404,
          detail: "评审结果尚未生成",
        }),
      );
    });
    renderResult();

    expect(await screen.findByText(/评审结果尚未生成/)).toBeInTheDocument();
  });
});
