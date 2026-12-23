/**
 * 意见流增量解析：从 output 分块（拼接后 = 模型原始文本）中提取已收口的
 * finding 对象。括号扫描带字符串/转义状态，一个对象完整出现即解析一条；
 * 非 JSON / 前后缀散文 / 解析失败一律回落原文（rest），不影响展示。
 */

export interface ParsedFindingLocation {
  path: string;
  side?: string;
  start_line: number;
  end_line: number;
}

export interface ParsedFindingEvidence {
  path?: string;
  side?: string;
  start_line?: number;
  end_line?: number;
}

export interface ParsedFinding {
  location: ParsedFindingLocation;
  kind: string;
  severity: string;
  description: string;
  suggestion?: string;
  confidence?: number;
  trigger?: string;
  impact?: string;
  evidence?: ParsedFindingEvidence[];
}

export interface FindingStreamResult {
  findings: ParsedFinding[];
  /** 未能解析为意见的剩余文本（含散文前后缀、残缺对象），供原文展示 */
  rest: string;
}

/** 从累积文本中定位 `"findings": [` 数组的起点；找不到返回 -1。 */
function findingsArrayStart(text: string): number {
  const key = text.indexOf('"findings"');
  if (key === -1) return -1;
  const bracket = text.indexOf("[", key + '"findings"'.length);
  return bracket === -1 ? -1 : bracket + 1;
}

/** 从 `from` 起跳过空白与逗号，返回首个非空白字符位置（或 -1）。 */
function skipGaps(text: string, from: number): number {
  let index = from;
  while (index < text.length && (text[index] === " " || text[index] === "\n" || text[index] === "\t" || text[index] === "\r" || text[index] === ",")) {
    index += 1;
  }
  return index;
}

/** 扫描一个完整 `{...}` 对象（字符串/转义感知），返回 [对象文本, 结束位置]；未收口返回 null。 */
function scanObject(text: string, start: number): [string, number] | null {
  if (text[start] !== "{") return null;
  let depth = 0;
  let inString = false;
  let escaped = false;
  for (let index = start; index < text.length; index += 1) {
    const char = text[index];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (inString) {
      if (char === "\\") escaped = true;
      else if (char === '"') inString = false;
      continue;
    }
    if (char === '"') inString = true;
    else if (char === "{") depth += 1;
    else if (char === "}") {
      depth -= 1;
      if (depth === 0) return [text.slice(start, index + 1), index + 1];
    }
  }
  return null;
}

function parseFinding(raw: string): ParsedFinding | null {
  try {
    const value = JSON.parse(raw) as Record<string, unknown>;
    const location = value.location as ParsedFindingLocation | undefined;
    if (!location || typeof location.path !== "string") return null;
    return {
      location,
      kind: String(value.kind ?? ""),
      severity: String(value.severity ?? "low").toLowerCase(),
      description: String(value.description ?? ""),
      suggestion: typeof value.suggestion === "string" ? value.suggestion : undefined,
      confidence: typeof value.confidence === "number" ? value.confidence : undefined,
      trigger: typeof value.trigger === "string" ? value.trigger : undefined,
      impact: typeof value.impact === "string" ? value.impact : undefined,
      evidence: Array.isArray(value.evidence)
        ? (value.evidence as ParsedFindingEvidence[])
        : undefined,
    };
  } catch {
    return null;
  }
}

/** 分块拼接即模型原始文本；提取已收口的意见对象，rest 为剩余文本。 */
export function extractFindings(chunks: string[]): FindingStreamResult {
  const text = chunks.join("");
  const start = findingsArrayStart(text);
  if (start === -1) return { findings: [], rest: text };
  const findings: ParsedFinding[] = [];
  let cursor = start;
  for (;;) {
    cursor = skipGaps(text, cursor);
    if (cursor >= text.length || text[cursor] === "]") break;
    const scanned = scanObject(text, cursor);
    if (scanned === null) break;
    const finding = parseFinding(scanned[0]);
    if (finding !== null) findings.push(finding);
    cursor = scanned[1];
  }
  if (findings.length === 0) return { findings: [], rest: text };
  return { findings, rest: text.slice(cursor) };
}
