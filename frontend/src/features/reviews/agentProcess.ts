/** 执行页 Agent 过程状态：从 SSE 事件流派生各 Agent 的行/工具/生命周期（纯函数）。 */

import { ARBITRATION_AGENT } from "./agentProcessLabels";
import type { TaskEvent } from "./useTaskEvents";

export interface AgentToolCall {
  tool: string;
  arguments: string;
  round: number;
}

export interface AgentProcess {
  thinkingLines: string[];
  outputLines: string[];
  toolCalls: AgentToolCall[];
  maxRound: number;
  status: "idle" | "running" | "completed" | "failed";
  findingsCount: number | null;
  decisionsCount: number | null;
}

export type AgentProcessMap = Record<string, AgentProcess>;

function ensure(map: AgentProcessMap, agent: string): AgentProcess {
  const existing = map[agent];
  if (existing) return existing;
  const created: AgentProcess = {
    thinkingLines: [],
    outputLines: [],
    toolCalls: [],
    maxRound: 0,
    status: "idle",
    findingsCount: null,
    decisionsCount: null,
  };
  map[agent] = created;
  return created;
}

/**
 * 事件 → 过程状态。agentStatus（hook 从 agent_finished 聚合）作为无行事件
 * Agent 的状态兜底；仲裁卡由 arbitration_started 显式唤醒，否则保持 idle。
 */
export function deriveAgentProcess(
  events: TaskEvent[],
  agentStatus: Record<string, string> = {},
): AgentProcessMap {
  const map: AgentProcessMap = {};
  for (const { event, payload } of events) {
    if (event === "arbitration_started") {
      // 该事件无 agent 字段，隐式指向仲裁 Agent
      const arb = ensure(map, ARBITRATION_AGENT);
      arb.status = arb.status === "idle" ? "running" : arb.status;
      continue;
    }
    const agent = String(payload.agent ?? "");
    if (!agent) continue;
    const proc = ensure(map, agent);
    if (event === "agent_thinking_line" || event === "agent_output_line") {
      const text = String(payload.text ?? "");
      if (text) {
        (event === "agent_thinking_line" ? proc.thinkingLines : proc.outputLines).push(text);
      }
      proc.maxRound = Math.max(proc.maxRound, Number(payload.round ?? 0) || 0);
      if (proc.status === "idle" && text) proc.status = "running";
    } else if (event === "agent_tool_call") {
      proc.toolCalls.push({
        tool: String(payload.tool ?? ""),
        arguments: String(payload.arguments ?? ""),
        round: Number(payload.round ?? 0) || 0,
      });
      proc.maxRound = Math.max(proc.maxRound, Number(payload.round ?? 0) || 0);
      proc.status = proc.status === "idle" ? "running" : proc.status;
    } else if (event === "agent_finished") {
      proc.status = String(payload.status ?? "") === "failed" ? "failed" : "completed";
      if (agent === ARBITRATION_AGENT) {
        proc.decisionsCount = typeof payload.decisions_count === "number" ? payload.decisions_count : 0;
      } else if (typeof payload.findings_count === "number") {
        proc.findingsCount = payload.findings_count;
      }
    } else if (event === "arbitration_started") {
      proc.status = proc.status === "idle" ? "running" : proc.status;
    }
  }
  for (const [agent, status] of Object.entries(agentStatus)) {
    const proc = ensure(map, agent);
    if (proc.status === "idle" || proc.status === "running") {
      if (status === "failed") proc.status = "failed";
      else if (status === "completed") proc.status = "completed";
    }
  }
  return map;
}
