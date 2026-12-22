/** 后端契约的 TS 映射（与 code_review.review.contracts / API 序列化对齐）。 */

export type TaskState =
  | "queued"
  | "running"
  | "cancelling"
  | "cancelled"
  | "completed"
  | "partial"
  | "failed";

export interface ProgressInfo {
  done: number;
  total: number;
  percent: number;
}

export interface TaskViewItem {
  task_id: string;
  project_id: string | null;
  project_name: string | null;
  is_quick: boolean;
  trigger: string;
  source: string;
  target_kind: string;
  target_object_key: string;
  target_version: string;
  state: TaskState;
  conclusion: "green" | "yellow" | "red" | null;
  created_at: string | null;
  started_at: string | null;
  ended_at: string | null;
  progress: ProgressInfo | null;
  /** 有结果时后端下发的报告链接（/reviews/{task_id}），未完成为 null */
  report_url: string | null;
}

export interface Paginated<T> {
  items: T[];
  total: number;
}

export interface TaskOut {
  task_id: string;
  state: TaskState;
  source: string;
  trigger: string;
  requested_by: string | null;
  target_kind: string;
  target_object_key: string;
  target_version: string;
  created_at: string | null;
  started_at: string | null;
  ended_at: string | null;
  has_result: boolean;
  conclusion: "green" | "yellow" | "red" | null;
  progress: ProgressInfo | null;
  report_url: string | null;
  config_snapshot: Record<string, unknown>;
}

export interface TaskDetailOut extends TaskOut {
  project_id: string | null;
}

export interface FindingLocation {
  path: string;
  side: "old" | "new";
  start_line: number;
  end_line: number;
}

export interface FinalFinding {
  id: string;
  location: FindingLocation;
  kind: string;
  description: string;
  severity: "critical" | "high" | "medium" | "low";
  suggestion: string;
  confidence: number;
  source_ids: string[];
  decision_ids: string[];
}

export interface RawFinding {
  id: string;
  agent: string;
  location: FindingLocation;
  kind: string;
  description: string;
  severity: FinalFinding["severity"];
  suggestion: string;
  confidence: number;
  trigger: string;
  impact: string;
  evidence: FindingLocation[];
}

export interface ArbitrationDecision {
  id: string;
  kind: "merged" | "conflict_resolved" | "dismissed" | "kept" | "needs_review";
  source_ids: string[];
  rationale: string;
}

export interface FileSnapshotMeta {
  path: string;
  status: string;
  changed_lines: number[];
}

export interface FileSnapshotOut extends FileSnapshotMeta {
  content: string;
}

export interface ToolEvent {
  agent: string;
  round: number;
  tool: string;
  arguments: string;
  status: string;
  truncated: boolean;
  duration_ms: number;
}

export interface ReviewResult {
  state: "completed" | "partial" | "failed";
  version: string;
  merge_base: string | null;
  input_bytes: number;
  input_budget: number;
  input_truncated: boolean;
  input_ratio: number;
  rules_used: string[];
  input_diff: string;
  tool_events: ToolEvent[];
  raw_findings: RawFinding[];
  superseded_findings: RawFinding[];
  reloads: {
    from_head: string;
    to_head: string;
    status: "applied" | "failed";
    reason: string | null;
  }[];
  arbitration: ArbitrationDecision[];
  arbitration_failures: string[];
  final_findings: FinalFinding[];
  coverage: {
    complete: boolean;
    attempted: string[];
    succeeded: string[];
    failed: { agent: string; reason: string }[];
    input_complete: boolean;
    input_files_declared: number | null;
    input_files_in_diff: number | null;
  };
  conclusion: { verdict: "red" | "yellow" | "green"; rationale: string };
  usage: { input_tokens: number; output_tokens: number };
  prompt_versions: Record<string, string>;
  file_snapshots: FileSnapshotMeta[];
  file_bodies: Record<string, string>;
}

export interface RepositoryLink {
  owner: string;
  repo: string;
  default_branch: string;
}

export interface ProjectOut {
  id: string;
  name: string;
  role: "owner" | "admin" | "member";
  created_at: string;
  repository: RepositoryLink | null;
  rules_version: number | null;
  task_count: number;
  last_verdict: "green" | "yellow" | "red" | null;
}

export interface ProjectConfig {
  enabled_agents: string[];
  agent_prompts: Record<string, string>;
  arbitration_prompt: string | null;
  use_repository_context: boolean;
}

export interface AgentPromptInfo {
  key: string;
  label: string;
  description: string;
  default_prompt: string;
}

export interface ProjectDetail extends Pick<
  ProjectOut,
  "id" | "name" | "role" | "created_at" | "repository"
> {
  config: ProjectConfig;
  effective_agent_prompts: Record<string, string>;
}

export interface InviteOut {
  id: string;
  role: "admin" | "member";
  status: "pending" | "redeemed";
  created_at: string;
  expires_at: string;
  consumed_at: string | null;
  token_prefix: string;
  redeemed_by: Me | null;
}

export interface Me {
  id: string;
  email: string;
  username: string;
}
