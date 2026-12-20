import userEvent from "@testing-library/user-event";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "../../theme/ThemeProvider";
import type { ReviewResult } from "../../api/types";
import { ResultPage } from "./ResultPage";

const result: ReviewResult = {
  state: "completed",
  version: "8ead2a052a44",
  merge_base: null,
  input_bytes: 100,
  input_budget: 200000,
  input_truncated: false,
  input_ratio: 1,
  rules_used: [],
  tool_events: [],
  raw_findings: [
    {
      id: "security-1",
      agent: "security",
      location: { path: "src/pay/refund.py", side: "new", start_line: 41, end_line: 41 },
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
      location: { path: "src/pay/refund.py", side: "new", start_line: 41, end_line: 41 },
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
      location: { path: "src/pay/idempotency.py", side: "new", start_line: 18, end_line: 18 },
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
  superseded_findings: [],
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
      location: { path: "src/pay/refund.py", side: "new", start_line: 41, end_line: 41 },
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
      location: { path: "src/pay/idempotency.py", side: "new", start_line: 18, end_line: 18 },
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
    complete: true,
    attempted: ["security", "logic_boundary", "performance", "conformance"],
    succeeded: ["security", "logic_boundary", "performance", "conformance"],
    failed: [],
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

function renderResult(id = "t-1") {
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc()}>
        <MemoryRouter initialEntries={[`/reviews/${id}`]}>
          <Routes>
            <Route path="/reviews/:id" element={<ResultPage />} />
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
    return Promise.resolve({});
  });
  apiText.mockResolvedValue("# 报告");
});

describe("ResultPage", () => {
  it("renders verdict seal, meta and final findings", async () => {
    renderResult();

    expect(await screen.findByText("YELLOW")).toBeInTheDocument();
    expect(screen.getAllByText(/建议/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("重试无上限，失败会阻塞请求线程")).toBeInTheDocument();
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

    await userEvent.click(screen.getByRole("button", { name: "重试无上限，失败会阻塞请求线程" }));
    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith("/api/reviews/t-1/files", { path: "src/pay/refund.py" });
    });
  });

  it("renders the evidence rail with arbitration decisions", async () => {
    renderResult();

    expect(await screen.findByText(/已合并/)).toBeInTheDocument();
    expect(screen.getByText(/同一根因，合并为一条/)).toBeInTheDocument();
  });

  it("handles 404 with fallback message", async () => {
    apiGet.mockImplementation((path: string) => {
      if (path.endsWith("/result")) {
        return Promise.reject(
          Object.assign(new Error("x"), { status: 404, detail: "评审结果尚未生成" }),
        );
      }
      return Promise.reject(Object.assign(new Error("x"), { status: 404, detail: "评审结果尚未生成" }));
    });
    renderResult();

    expect(await screen.findByText(/评审结果尚未生成/)).toBeInTheDocument();
  });
});
