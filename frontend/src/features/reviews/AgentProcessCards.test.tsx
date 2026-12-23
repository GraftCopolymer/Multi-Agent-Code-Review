import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { TaskEvent } from "./useTaskEvents";
import { AgentProcessCards } from "./AgentProcessCards";

function event(seq: number, name: string, payload: Record<string, unknown>): TaskEvent {
  return { seq, event: name, payload };
}

const FINDING_CHUNKS = [
  '{"findings": [{"location": {"path": "src/app.py", "side": "new", "start_line": 3, "end_line": 4}, ',
  '"kind": "sql_injection", "severity": "critical", "description": "SQL 注入：未参数化", ',
  '"suggestion": "改用参数化查询", "trigger": "外部输入", "impact": "数据泄露", "confidence": 0.95, "evidence": [{"path": "src/app.py", "start_line": 3}]}]}',
];

function baseEvents(): TaskEvent[] {
  return [
    event(1, "agents_started", { agents: ["security", "logic_boundary", "performance", "conformance"] }),
    event(2, "agent_thinking_line", { agent: "security", round: 1, text: "先看边界" }),
    event(3, "agent_output_line", { agent: "security", round: 1, text: FINDING_CHUNKS[0] }),
    event(4, "agent_output_line", { agent: "security", round: 1, text: FINDING_CHUNKS[1] }),
    event(5, "agent_output_line", { agent: "security", round: 1, text: FINDING_CHUNKS[2] }),
    event(6, "agent_tool_call", {
      agent: "security",
      round: 2,
      tool: "read_lines",
      arguments: '{"path": "src/app.py", "start_line": 1}',
    }),
  ];
}

describe("AgentProcessCards", () => {
  it("renders running card with structured finding rows and 已调用工具 prefix", () => {
    const { rerender } = render(
      <AgentProcessCards events={baseEvents()} agentStatus={{}} enabledAgents={null} />,
    );
    expect(screen.getByText("评审中 · R2")).toBeInTheDocument();
    // 卡片显示 Agent 名称与工具元信息
    expect(screen.getByText("安全 Agent")).toBeInTheDocument();
    expect(screen.getByText("仲裁")).toBeInTheDocument();
    expect(screen.getByText("1 次工具调用")).toBeInTheDocument();
    // 意见以结构化 Row 呈现（不再显示 JSON 原文）
    expect(screen.getAllByText("CRITICAL").length).toBe(1);
    expect(screen.getByText("src/app.py:3-4")).toBeInTheDocument();
    expect(screen.getByText("SQL 注入：未参数化")).toBeInTheDocument();
    expect(screen.getAllByText(/正在生成意见/).length).toBe(1);
    expect(screen.getAllByText(/已调用工具/).length).toBe(5);
    expect(screen.getAllByText("read_lines").length).toBeGreaterThan(0);
    expect(screen.queryByText(/"findings": \[/)).not.toBeInTheDocument();

    rerender(
      <AgentProcessCards
        events={[
          ...baseEvents(),
          event(7, "agent_finished", { agent: "security", findings_count: 3, status: "completed" }),
        ]}
        agentStatus={{}}
        enabledAgents={null}
      />,
    );
    expect(screen.getByText("已完成 · 3 条意见")).toBeInTheDocument();
  });

  it("opens the dialog with thinking collapsed, structured findings and raw JSON toggle", async () => {
    const user = userEvent.setup();
    render(<AgentProcessCards events={baseEvents()} agentStatus={{}} enabledAgents={null} />);
    await user.click(screen.getByRole("button", { name: "安全 执行过程" }));

    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/思考过程 · 共 1 行/)).toBeInTheDocument();
    // 默认折叠：思考正文不可见
    expect(within(dialog).queryByText("先看边界")).not.toBeInTheDocument();
    // 输出区为结构化意见卡
    expect(within(dialog).getByText("sql_injection")).toBeInTheDocument();
    expect(within(dialog).getByText("src/app.py:3-4")).toBeInTheDocument();
    expect(within(dialog).getByText("改用参数化查询")).toBeInTheDocument();
    expect(within(dialog).getByText("src/app.py:3")).toBeInTheDocument();
    // 原始 JSON 默认折叠
    expect(within(dialog).queryByText(/"findings": \[/)).not.toBeInTheDocument();

    await user.click(within(dialog).getByText(/思考过程 · 共 1 行/));
    expect(within(dialog).getByText("先看边界")).toBeInTheDocument();

    await user.click(within(dialog).getByText(/查看原始输出/));
    expect(within(dialog).getByText(/"findings": \[/)).toBeInTheDocument();

    await user.click(within(dialog).getByText(/read_lines · 文件读取/));
    expect(within(dialog).getByText(/"start_line": 1/)).toBeInTheDocument();
  });

  it("shows arbitration card idle then completed after lifecycle events", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <AgentProcessCards events={baseEvents()} agentStatus={{}} enabledAgents={null} />,
    );
    const idle = screen.getByRole("button", { name: "仲裁 执行过程" });
    expect(idle.className).toContain("is-idle");
    expect(idle).toBeDisabled();

    rerender(
      <AgentProcessCards
        events={[
          ...baseEvents(),
          event(7, "arbitration_started", {}),
          event(8, "agent_tool_call", {
            agent: "arbitration",
            round: 1,
            tool: "submit_arbitration",
            arguments: '{"decisions": []}',
          }),
          event(9, "agent_finished", {
            agent: "arbitration",
            status: "completed",
            decisions_count: 2,
          }),
        ]}
        agentStatus={{}}
        enabledAgents={null}
      />,
    );
    expect(screen.getByText("已完成 · 2 条裁决")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "仲裁 执行过程" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByText(/submit_arbitration · 提交仲裁/));
    expect(within(dialog).getByText(/"decisions": \[\]/)).toBeInTheDocument();
  });

  it("honors enabledAgents from agents_started", () => {
    render(
      <AgentProcessCards
        events={[event(1, "agents_started", { agents: ["security"] })]}
        agentStatus={{}}
        enabledAgents={["security"]}
      />,
    );
    expect(screen.getByRole("button", { name: "安全 执行过程" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "逻辑与边界 执行过程" })).not.toBeInTheDocument();
  });

  it("hides the thinking section when no thinking lines exist", async () => {
    const user = userEvent.setup();
    render(
      <AgentProcessCards
        events={[
          event(1, "agents_started", { agents: ["security"] }),
          event(2, "agent_output_line", { agent: "security", round: 1, text: "只有输出" }),
          event(3, "agent_finished", { agent: "security", findings_count: 1, status: "completed" }),
        ]}
        agentStatus={{}}
        enabledAgents={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: "安全 执行过程" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByText(/思考过程/)).not.toBeInTheDocument();
    expect(within(dialog).getByText("只有输出")).toBeInTheDocument();
  });

  it("failed agent keeps collected output and shows 失败 badge", () => {
    render(
      <AgentProcessCards
        events={[
          event(1, "agent_output_line", { agent: "performance", round: 1, text: "部分分析" }),
          event(2, "agent_finished", { agent: "performance", status: "failed" }),
        ]}
        agentStatus={{ performance: "failed" }}
        enabledAgents={null}
      />,
    );
    expect(screen.getByText("失败")).toBeInTheDocument();
    expect(screen.getByText(/部分分析/)).toBeInTheDocument();
  });
});
