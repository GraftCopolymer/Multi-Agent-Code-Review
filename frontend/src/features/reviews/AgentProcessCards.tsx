import { Collapse, Modal } from "antd";
import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import {
  AGENT_LABELS,
  ARBITRATION_AGENT,
  TOOL_LABELS,
  agentDisplayName,
} from "./agentProcessLabels";
import { deriveAgentProcess } from "./agentProcess";
import type { AgentProcess } from "./agentProcess";
import { extractFindings } from "./findingStream";
import type { ParsedFinding } from "./findingStream";
import type { TaskEvent } from "./useTaskEvents";
import "./agentProcess.css";

const REVIEW_AGENTS = ["security", "logic_boundary", "performance", "conformance"];
/** 卡片尾部最多保留的输出块数（完整内容进对话框）。 */
const TAIL_LINES = 12;
/** 卡片尾部最多渲染的意见行数（完整内容进对话框）。 */
const TAIL_FINDINGS = 6;

const IDLE_PROCESS: AgentProcess = {
  thinkingLines: [],
  outputLines: [],
  toolCalls: [],
  maxRound: 0,
  status: "idle",
  findingsCount: null,
  decisionsCount: null,
};

const RUNNING_PLACEHOLDER: AgentProcess = { ...IDLE_PROCESS, status: "running" };

function badgeOf(agent: string, proc: AgentProcess): { text: string; tone: string } {
  if (proc.status === "failed") return { text: "失败", tone: "failed" };
  if (proc.status === "completed") {
    if (agent === ARBITRATION_AGENT) {
      return { text: `已完成 · ${proc.decisionsCount ?? 0} 条裁决`, tone: "done" };
    }
    return {
      text: proc.findingsCount !== null ? `已完成 · ${proc.findingsCount} 条意见` : "已完成",
      tone: "done",
    };
  }
  if (proc.status === "running") {
    return { text: proc.maxRound > 0 ? `评审中 · R${proc.maxRound}` : "评审中", tone: "running" };
  }
  return { text: "未触发", tone: "idle" };
}

function prettyArguments(argumentsJson: string): string {
  try {
    return JSON.stringify(JSON.parse(argumentsJson), null, 2);
  } catch {
    return argumentsJson;
  }
}

function toolLabel(tool: string): string {
  const cn = TOOL_LABELS[tool];
  return cn ? `${tool} · ${cn}` : tool;
}

function OutputBlock({ lines }: { lines: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines.length]);
  return (
    <div ref={ref} className="agent-process-output" aria-label="模型输出">
      {lines.length === 0 ? <span className="agent-process-empty">等待模型输出…</span> : lines.join("")}
    </div>
  );
}

function severityTone(severity: string): string {
  switch (severity) {
    case "critical":
    case "high":
      return severity;
    case "medium":
      return "medium";
    default:
      return "low";
  }
}

function locationText(finding: ParsedFinding): string {
  const { path, start_line, end_line } = finding.location;
  return start_line === end_line ? `${path}:${start_line}` : `${path}:${start_line}-${end_line}`;
}

/** 卡片尾部紧凑意见行：[严重程度] 路径:行 · 描述（超长省略）。 */
function FindingTailRows({ findings, running }: { findings: ParsedFinding[]; running: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [findings.length, running]);
  return (
    <span ref={ref} className="finding-tail">
      {findings.slice(-TAIL_FINDINGS).map((finding, index) => (
        <span className="finding-row" key={index}>
          <span className={`sev sev--${severityTone(finding.severity)}`}>
            {finding.severity.toUpperCase()}
          </span>
          <span className="finding-loc">{locationText(finding)}</span>
          <span className="finding-desc">{finding.description}</span>
        </span>
      ))}
      {running && (
        <span className="finding-generating">
          正在生成意见… <span className="finding-caret" />
        </span>
      )}
    </span>
  );
}

/** 对话框完整意见卡：字段全展开。 */
function FindingCard({ finding }: { finding: ParsedFinding }) {
  return (
    <div className="finding-card">
      <div className="finding-head">
        <span className={`sev sev--${severityTone(finding.severity)}`}>
          {finding.severity.toUpperCase()}
        </span>
        {finding.kind && <code className="finding-kind">{finding.kind}</code>}
        {finding.confidence !== undefined && (
          <span className="finding-conf">
            置信度 <b>{finding.confidence}</b>
          </span>
        )}
      </div>
      <code className="finding-path">{locationText(finding)}</code>
      <div className="finding-desc">{finding.description}</div>
      {finding.suggestion && (
        <div className="finding-field">
          <span className="k">建议</span>
          <span className="v">{finding.suggestion}</span>
        </div>
      )}
      {(finding.trigger || finding.impact) && (
        <div className="finding-field">
          {finding.trigger && <span className="k">触发</span>}
          {finding.trigger && <span className="v dim">{finding.trigger}</span>}
          {finding.impact && <span className="k">影响</span>}
          {finding.impact && <span className="v dim">{finding.impact}</span>}
        </div>
      )}
      {finding.evidence !== undefined && finding.evidence.length > 0 && (
        <div className="finding-evidence">
          {finding.evidence.map((item, index) => (
            <span className="chip" key={index}>
              {item.path}
              {item.start_line !== undefined ? `:${item.start_line}` : ""}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function AgentDialogBody({ proc }: { proc: AgentProcess }) {
  const hasThinking = proc.thinkingLines.length > 0;
  const parsed = extractFindings(proc.outputLines);
  return (
    <div className="agent-process-body">
      {hasThinking && (
        <section className="agent-process-section">
          <div className="agent-process-heading">
            <b>思考</b>
            <span>模型 reasoning · 默认折叠</span>
          </div>
          <Collapse
            ghost
            items={[
              {
                key: "thinking",
                label: `思考过程 · 共 ${proc.thinkingLines.length} 行`,
                children: (
                  <div className="agent-process-thinking">{proc.thinkingLines.join("\n")}</div>
                ),
              },
            ]}
          />
        </section>
      )}
      <section className="agent-process-section">
        <div className="agent-process-heading">
          <b>输出</b>
          <span>
            {parsed.findings.length > 0 ? "逐条结构化 · 原始 JSON 折叠保留" : "逐块流式 · 原始文本"}
          </span>
        </div>
        {parsed.findings.length > 0 ? (
          <>
            <div className="finding-list">
              {parsed.findings.map((finding, index) => (
                <FindingCard finding={finding} key={index} />
              ))}
            </div>
            <Collapse
              ghost
              items={[
                {
                  key: "raw",
                  label: "查看原始输出（模型 JSON 原文）",
                  children: (
                    <div className="agent-process-raw">{proc.outputLines.join("")}</div>
                  ),
                },
              ]}
            />
          </>
        ) : (
          <OutputBlock lines={proc.outputLines} />
        )}
      </section>
      <section className="agent-process-section">
        <div className="agent-process-heading">
          <b>工具调用</b>
          <span>{proc.toolCalls.length} 次 · 点击展开参数 JSON</span>
        </div>
        {proc.toolCalls.length === 0 ? (
          <span className="agent-process-empty">尚未调用工具</span>
        ) : (
          <Collapse
            ghost
            items={proc.toolCalls.map((call, index) => ({
              key: String(index),
              label: (
                <span className="agent-process-tool-label">
                  <code>{toolLabel(call.tool)}</code>
                  <span className="agent-process-tool-round">R{call.round}</span>
                </span>
              ),
              children: (
                <div className="agent-process-args">{prettyArguments(call.arguments)}</div>
              ),
            }))}
          />
        )}
      </section>
    </div>
  );
}

/** 执行页 Agent 行卡带：四个评审 Agent + 仲裁卡（灰置占位），点击卡片打开过程对话框。 */
export function AgentProcessCards({
  events,
  agentStatus,
  enabledAgents,
}: {
  events: TaskEvent[];
  agentStatus: Record<string, string>;
  enabledAgents: string[] | null;
}) {
  const [openAgent, setOpenAgent] = useState<string | null>(null);
  const process = deriveAgentProcess(events, agentStatus);
  const reviewAgents =
    enabledAgents === null
      ? REVIEW_AGENTS
      : REVIEW_AGENTS.filter((agent) => enabledAgents.includes(agent));
  const cards = [...reviewAgents, ARBITRATION_AGENT];

  return (
    <>
      <div className="agent-cards">
        {cards.map((agent, index) => {
          const proc = process[agent] ?? (agent === ARBITRATION_AGENT ? IDLE_PROCESS : RUNNING_PLACEHOLDER);
          const badge = badgeOf(agent, proc);
          const clickable = proc.status !== "idle";
          const tail = proc.outputLines.slice(-TAIL_LINES);
          const parsed = extractFindings(proc.outputLines);
          return (
            <button
              key={agent}
              type="button"
              className={`agent-card${clickable ? "" : " is-idle"}`}
              disabled={!clickable}
              style={{ ["--stagger-i"]: index } as CSSProperties}
              aria-label={`${AGENT_LABELS[agent] ?? agent} 执行过程`}
              onClick={clickable ? () => setOpenAgent(agent) : undefined}
            >
              <span className="agent-card-head">
                <span className="agent-card-name">{agentDisplayName(agent)}</span>
                <span className={`agent-card-badge agent-card-badge--${badge.tone}`}>
                  {badge.text}
                </span>
                {proc.toolCalls.length > 0 && (
                  <span className="agent-card-meta">{proc.toolCalls.length} 次工具调用</span>
                )}
              </span>
              <span className="agent-card-main">
                <span className="agent-card-tail" aria-hidden>
                  {parsed.findings.length > 0 ? (
                    <FindingTailRows findings={parsed.findings} running={proc.status === "running"} />
                  ) : tail.length === 0 ? (
                    <span className="agent-process-empty">
                      {agent === ARBITRATION_AGENT && proc.status === "idle"
                        ? "等待评审 Agent 全部完成后聚合意见——本任务未满足触发条件"
                        : "等待模型输出…"}
                    </span>
                  ) : (
                    tail.join("")
                  )}
                </span>
                <span className="agent-card-chips">
                  <span className="agent-card-chips-label">已调用工具</span>
                  {proc.toolCalls.length === 0 ? (
                    <span className="agent-process-empty">尚未调用工具</span>
                  ) : (
                    proc.toolCalls.map((call, chipIndex) => (
                      <span
                        key={`${call.tool}-${chipIndex}`}
                        className={`agent-card-chip${chipIndex === proc.toolCalls.length - 1 ? " is-latest" : ""}`}
                      >
                        {call.tool}
                      </span>
                    ))
                  )}
                </span>
              </span>
            </button>
          );
        })}
      </div>
      <Modal
        open={openAgent !== null}
        onCancel={() => setOpenAgent(null)}
        footer={null}
        width={720}
        title={openAgent !== null ? agentDisplayName(openAgent) : null}
        className="agent-process-modal"
      >
        {openAgent !== null && (
          <AgentDialogBody
            proc={
              process[openAgent] ??
              (openAgent === ARBITRATION_AGENT ? IDLE_PROCESS : RUNNING_PLACEHOLDER)
            }
          />
        )}
      </Modal>
    </>
  );
}
