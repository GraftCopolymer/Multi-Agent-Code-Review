/** 任务的可读显示名：面包屑、结果页标题、任务行摘要共用，杜绝 UUID/整段代码外露。 */

interface TaskDisplaySource {
  source: string;
  target_kind: string;
  target_object_key: string;
  /** 快速评审任务：标题加"快速评审"前缀（其余字段与 snippet 一致）。 */
  is_quick?: boolean;
}

const MAX_TITLE_CHARS = 48;

function truncate(text: string, max = MAX_TITLE_CHARS): string {
  const compact = text.replace(/\s+/g, " ").trim();
  return compact.length > max ? `${compact.slice(0, max)}…` : compact;
}

function firstMeaningfulLine(code: string): string {
  const line = code
    .split("\n")
    .map((entry) => entry.trim())
    .find((entry) => entry.length > 0 && !entry.startsWith("#"));
  return line ?? "（空片段）";
}

/** PR 链接 → owner/repo#编号；解析失败时退回截断原文。 */
function prTitle(url: string): string {
  const match = url.match(/github\.com\/([^/]+)\/([^/]+)\/pull\/(\d+)/i);
  if (match) return `${match[1]}/${match[2]}#${match[3]}`;
  return truncate(url);
}

export function taskDisplayTitle(item: TaskDisplaySource): string {
  const prefix = item.is_quick ? "快速评审 · " : "";
  if (item.source === "snippet" || item.target_kind === "snippet") {
    return `${prefix}片段 · ${truncate(firstMeaningfulLine(item.target_object_key))}`;
  }
  if (item.source === "pull_request") {
    return `${prefix}PR · ${prTitle(item.target_object_key)}`;
  }
  if (item.source === "files" || item.target_kind === "upload") {
    return `${prefix}上传文件评审`;
  }
  if (item.source === "branch") {
    return `${prefix}分支 · ${truncate(item.target_object_key)}`;
  }
  return `${prefix}${truncate(item.target_object_key)}`;
}
