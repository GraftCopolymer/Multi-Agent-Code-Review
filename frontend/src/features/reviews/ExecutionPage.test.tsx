import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ExecutionPage } from "./ExecutionPage";

const { useTaskEvents, apiGet, apiPost } = vi.hoisted(() => ({ useTaskEvents: vi.fn(), apiGet: vi.fn(), apiPost: vi.fn() }));

beforeEach(() => {
  apiGet.mockReset();
  apiGet.mockResolvedValue({ task_id: "t1", state: "running" });
});
vi.mock("../../api/client", () => ({ apiGet, apiPost }));
vi.mock("./useTaskEvents", () => ({ useTaskEvents }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/reviews/t1/execution"]}>
      <Routes>
        <Route path="/reviews/:id/execution" element={<ExecutionPage />} />
        <Route path="/reviews/:id" element={<div>报告已打开</div>} />
        <Route path="/home" element={<div>主页</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ExecutionPage stream failure", () => {
  it("keeps the latest event visible and lets the user return home after disconnect", async () => {
    useTaskEvents.mockReturnValue({
      events: [{ seq: 1, event: "running", payload: { state: "running" } }],
      status: "error",
      agentStatus: { security: "completed" },
      retry: vi.fn(),
    });
    renderPage();

    expect(screen.getByText("已完成")).toBeInTheDocument();
    expect(screen.getByText(/进度流中断/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "返回主页" }));
    expect(screen.getByText("主页")).toBeInTheDocument();
  });
  it("shows finding counts and version updates, and requests cancellation", async () => {
    apiPost.mockResolvedValue({ state: "cancelling" });
    useTaskEvents.mockReturnValue({
      events: [
        { seq: 1, event: "agents_started", payload: { agents: ["security"] } },
        { seq: 2, event: "target_version_changed", payload: { from: "abc123", to: "def456" } },
        { seq: 3, event: "agent_finished", payload: { agent: "security", findings_count: 3, status: "completed" } },
      ],
      status: "open", agentStatus: { security: "completed" }, retry: vi.fn(),
    });
    renderPage();
    expect(screen.getByText("已完成 · 3 条意见")).toBeInTheDocument();
    expect(screen.getByText(/abc123/)).toBeInTheDocument();
    expect(screen.getByText(/def456/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "终止评审" }));
    expect(apiPost).toHaveBeenCalledWith("/api/reviews/t1/cancel");
    expect(await screen.findByRole("button", { name: "正在取消…" })).toBeDisabled();
  });

  it("opens the report after a completed terminal event", async () => {
    useTaskEvents.mockReturnValue({
      events: [{ seq: 1, event: "completed", payload: {} }],
      status: "done", agentStatus: {}, retry: vi.fn(),
    });
    renderPage();
    expect(await screen.findByText("报告已打开", {}, { timeout: 2500 })).toBeInTheDocument();
  });

});

describe("ExecutionPage historical mode", () => {
  it("does not auto-redirect for an already-terminal task and offers a report button", async () => {
    apiGet.mockResolvedValue({ task_id: "t1", state: "completed" });
    useTaskEvents.mockReturnValue({
      events: [
        { seq: 1, event: "agents_started", payload: { agents: ["security"] } },
        { seq: 2, event: "agent_thinking_line", payload: { agent: "security", round: 1, text: "历史思考" } },
        { seq: 3, event: "agent_output_line", payload: { agent: "security", round: 1, text: "历史输出" } },
        { seq: 4, event: "completed", payload: { conclusion: "yellow", findings: 1 } },
      ],
      status: "done", agentStatus: { security: "completed" }, retry: vi.fn(),
    });
    renderPage();

    // 历史回放可见（输出尾部）
    expect(await screen.findByText(/历史输出/)).toBeInTheDocument();
    // 不自动跳报告
    await new Promise((resolve) => setTimeout(resolve, 1800));
    expect(screen.queryByText("报告已打开")).not.toBeInTheDocument();
    // 过程内容经对话框回放（思考默认折叠，展开后可见）
    await userEvent.click(screen.getByRole("button", { name: "安全 执行过程" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByText(/思考过程 · 共 1 行/));
    expect(within(dialog).getByText("历史思考")).toBeInTheDocument();
    // 提供手动入口
    await userEvent.click(screen.getByRole("button", { name: "打开报告" }));
    expect(screen.getByText("报告已打开")).toBeInTheDocument();
  });

  it("still auto-redirects when terminal arrives while watching live", async () => {
    apiGet.mockResolvedValue({ task_id: "t1", state: "running" });
    useTaskEvents.mockReturnValue({
      events: [
        { seq: 1, event: "running", payload: {} },
        { seq: 2, event: "completed", payload: {} },
      ],
      status: "done", agentStatus: {}, retry: vi.fn(),
    });
    renderPage();
    expect(await screen.findByText("报告已打开", {}, { timeout: 2500 })).toBeInTheDocument();
  });
});
