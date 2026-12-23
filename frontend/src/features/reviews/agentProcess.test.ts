import { describe, expect, it } from "vitest";
import type { TaskEvent } from "./useTaskEvents";
import { deriveAgentProcess } from "./agentProcess";
import { ARBITRATION_AGENT } from "./agentProcessLabels";

function event(seq: number, name: string, payload: Record<string, unknown>): TaskEvent {
  return { seq, event: name, payload };
}

describe("deriveAgentProcess", () => {
  it("accumulates thinking/output lines and tool calls per agent with rounds", () => {
    const process = deriveAgentProcess([
      event(1, "agent_thinking_line", { agent: "security", round: 1, text: "先看边界" }),
      event(2, "agent_output_line", { agent: "security", round: 1, text: '{"findings":' }),
      event(3, "agent_output_line", { agent: "security", round: 1, text: " []}" }),
      event(4, "agent_tool_call", {
        agent: "security",
        round: 2,
        tool: "read_lines",
        arguments: '{"path": "a.py"}',
      }),
    ]);
    const proc = process.security;
    expect(proc.thinkingLines).toEqual(["先看边界"]);
    expect(proc.outputLines).toEqual(['{"findings":', " []}"]);
    expect(proc.toolCalls).toEqual([
      { tool: "read_lines", arguments: '{"path": "a.py"}', round: 2 },
    ]);
    expect(proc.maxRound).toBe(2);
    expect(proc.status).toBe("running");
  });

  it("marks terminal status and counts from agent_finished", () => {
    const process = deriveAgentProcess([
      event(1, "agent_output_line", { agent: "security", round: 2, text: "x" }),
      event(2, "agent_finished", { agent: "security", findings_count: 3, status: "completed" }),
      event(3, "agent_finished", { agent: "logic_boundary", status: "failed" }),
    ]);
    expect(process.security.status).toBe("completed");
    expect(process.security.findingsCount).toBe(3);
    expect(process.logic_boundary.status).toBe("failed");
    expect(process.logic_boundary.findingsCount).toBeNull();
  });

  it("tracks arbitration lifecycle from idle to started to finished", () => {
    const idle = deriveAgentProcess([]);
    expect(idle[ARBITRATION_AGENT]).toBeUndefined();

    const started = deriveAgentProcess([event(1, "arbitration_started", {})]);
    expect(started[ARBITRATION_AGENT].status).toBe("running");

    const finished = deriveAgentProcess([
      event(1, "arbitration_started", {}),
      event(2, "agent_tool_call", {
        agent: ARBITRATION_AGENT,
        round: 1,
        tool: "submit_arbitration",
        arguments: "{}",
      }),
      event(3, "agent_finished", { agent: ARBITRATION_AGENT, status: "completed", decisions_count: 2 }),
    ]);
    const arb = finished[ARBITRATION_AGENT];
    expect(arb.status).toBe("completed");
    expect(arb.decisionsCount).toBe(2);
    expect(arb.toolCalls).toHaveLength(1);
  });

  it("falls back to agentStatus for agents without line events", () => {
    const process = deriveAgentProcess(
      [],
      { security: "completed", performance: "failed" },
    );
    expect(process.security.status).toBe("completed");
    expect(process.performance.status).toBe("failed");
  });

  it("empty lines are dropped", () => {
    const process = deriveAgentProcess([
      event(1, "agent_output_line", { agent: "security", round: 1, text: "" }),
    ]);
    expect(process.security.outputLines).toEqual([]);
    // 纯空行不算活动，状态保持 idle
    expect(process.security.status).toBe("idle");
  });
});
