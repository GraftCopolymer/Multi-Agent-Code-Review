/** Agent 展示名与工具中文名映射（执行页卡片与对话框共用）。 */

export const ARBITRATION_AGENT = "arbitration";

export const AGENT_LABELS: Record<string, string> = {
  security: "安全",
  logic_boundary: "逻辑与边界",
  performance: "性能",
  conformance: "规范符合度",
  arbitration: "仲裁",
};

export const TOOL_LABELS: Record<string, string> = {
  read_lines: "文件读取",
  search_text: "文本搜索",
  locate_symbol: "符号定位",
  search_rules: "规范检索",
  submit_arbitration: "提交仲裁",
};

export function agentDisplayName(agent: string): string {
  const base = AGENT_LABELS[agent] ?? agent;
  return agent === ARBITRATION_AGENT ? base : `${base} Agent`;
}
