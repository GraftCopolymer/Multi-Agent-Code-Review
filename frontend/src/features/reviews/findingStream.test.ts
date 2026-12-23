import { describe, expect, it } from "vitest";
import { extractFindings } from "./findingStream";

const FINDING_A = {
  location: { path: "input.txt", side: "new", start_line: 3, end_line: 4 },
  kind: "sql_injection",
  severity: "critical",
  description: "SQL 注入：未参数化",
  suggestion: "改用参数化查询",
  confidence: 0.95,
  trigger: "外部输入",
  impact: "数据泄露",
  evidence: [{ path: "input.txt", side: "new", start_line: 3, end_line: 3 }],
};

function findingJson(finding: object): string {
  return JSON.stringify({ findings: [finding] });
}

describe("extractFindings", () => {
  it("extracts complete findings and keeps the trailing partial as rest", () => {
    const text = findingJson(FINDING_A).slice(0, -2); // 去掉数组/根收口：意见对象已完整
    const result = extractFindings([text]);
    expect(result.findings).toHaveLength(1);
    expect(result.findings[0].kind).toBe("sql_injection");
    expect(result.findings[0].severity).toBe("critical");
    expect(result.findings[0].location.path).toBe("input.txt");
    expect(result.rest).toBe(""); // 截去 ]} 后对象恰好收口
  });

  it("reassembles chunks joined with empty separator", () => {
    const full = findingJson(FINDING_A);
    const cut = full.lastIndexOf("}");
    const result = extractFindings([full.slice(0, cut), full.slice(cut)]);
    expect(result.findings).toHaveLength(1);
    expect(result.rest).toBe("]}");
  });

  it("handles braces inside strings without breaking the scan", () => {
    const tricky = FINDING_A as unknown as Record<string, unknown>;
    tricky.description = '包含 } 和 "] 的描述';
    const result = extractFindings([findingJson(tricky)]);
    expect(result.findings).toHaveLength(1);
    expect(result.findings[0].description).toContain("}");
  });

  it("extracts several findings one by one", () => {
    const full = JSON.stringify({
      findings: [FINDING_A, { ...FINDING_A, kind: "zero_division", severity: "high" }],
    });
    const result = extractFindings([full]);
    expect(result.findings.map((finding) => finding.severity)).toEqual(["critical", "high"]);
    expect(result.rest).toBe("]}");
  });

  it("falls back to raw text for non-JSON output", () => {
    const text = "评审结论：代码整体健康，无需处理。";
    const result = extractFindings([text]);
    expect(result.findings).toEqual([]);
    expect(result.rest).toBe(text);
  });

  it("finds the findings array even with prose prefix", () => {
    const text = `评审结论如下：\n${findingJson(FINDING_A)}`;
    const result = extractFindings([text]);
    expect(result.findings).toHaveLength(1);
  });

  it("handles pretty-printed multi-line JSON", () => {
    const result = extractFindings([JSON.stringify({ findings: [FINDING_A] }, null, 2)]);
    expect(result.findings).toHaveLength(1);
  });

  it("invalid objects are skipped and parsing keeps going", () => {
    const text = '{"findings": [{"severity": 1}, ' + JSON.stringify(FINDING_A) + "]}";
    const result = extractFindings([text]);
    expect(result.findings).toHaveLength(1);
    expect(result.findings[0].kind).toBe("sql_injection");
  });
});
