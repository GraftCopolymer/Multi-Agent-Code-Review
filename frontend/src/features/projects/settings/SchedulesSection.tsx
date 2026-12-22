import {
  Alert,
  Button,
  Card,
  Drawer,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Skeleton,
  Tag,
  Typography,
} from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiDelete, apiGet, apiPatch, apiPost } from "../../../api/client";
import type { ProjectConfig } from "../../../api/types";

interface Schedule {
  id: string;
  target: { kind: "branch" | "pull_request"; ref: string };
  cadence: {
    type: "daily" | "weekly" | "interval";
    interval_minutes?: number;
    time?: string;
    weekday?: number;
  };
  timezone: string;
  follow_project_config: boolean;
  config?: ProjectConfig | null;
  enabled: boolean;
  next_due_at: string | null;
}
interface ScheduleRun {
  due_at: string;
  disposition: string;
  detail: string | null;
}
const DEFAULT_CONFIG: ProjectConfig = {
  enabled_agents: ["security", "logic_boundary", "performance", "conformance"],
  agent_prompts: {},
  arbitration_prompt: null,
  use_repository_context: true,
};
const AGENTS = [
  { key: "security", label: "安全" },
  { key: "logic_boundary", label: "逻辑与边界" },
  { key: "performance", label: "性能" },
  { key: "conformance", label: "规范符合度" },
];
const WEEKDAYS = [
  "星期一",
  "星期二",
  "星期三",
  "星期四",
  "星期五",
  "星期六",
  "星期日",
];

export function SchedulesSection({
  projectId,
  readOnly = false,
  projectConfig = DEFAULT_CONFIG,
}: {
  projectId: string;
  readOnly?: boolean;
  projectConfig?: ProjectConfig;
}) {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = `/api/projects/${projectId}/review-schedules`;
  const schedules = useQuery({
    queryKey: ["schedules", projectId],
    queryFn: () => apiGet<Schedule[]>(base),
  });
  const runsFor = params.get("runs");
  const runs = useQuery({
    queryKey: ["schedule-runs", projectId, runsFor],
    queryFn: () =>
      apiGet<ScheduleRun[]>(`${base}/${encodeURIComponent(runsFor!)}/runs`),
    enabled: !!runsFor,
  });
  const editing = schedules.data?.find(
    (item) => item.id === params.get("edit"),
  );
  const deleting = schedules.data?.find(
    (item) => item.id === params.get("delete"),
  );
  function address(key: string, value?: string) {
    const next = new URLSearchParams(params);
    next.delete("create");
    next.delete("edit");
    next.delete("delete");
    next.delete("runs");
    if (value) next.set(key, value);
    setError("");
    setParams(next);
  }
  async function change(schedule: Schedule, remove: boolean) {
    if (readOnly) return;
    setBusy(true);
    setError("");
    try {
      if (remove) await apiDelete(`${base}/${schedule.id}`);
      else
        await apiPatch(`${base}/${schedule.id}`, {
          enabled: !schedule.enabled,
        });
      await queryClient.invalidateQueries({
        queryKey: ["schedules", projectId],
      });
      if (remove) address("delete");
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "操作失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div style={{ maxWidth: "clamp(560px, 100%, 640px)" }}>
      {readOnly ? (
        <Typography.Text type="secondary">只读访问</Typography.Text>
      ) : (
        <Button onClick={() => address("create", "1")}>创建定时计划</Button>
      )}
      {schedules.isPending && (
        <div role="status" aria-label="正在加载定时计划">
          <Skeleton active title={{ width: "25%" }} paragraph={{ rows: 3, width: ["72%", "58%", "50%"] }} />
        </div>
      )}
      {(error || schedules.error) && (
        <Alert type="error" title={error || schedules.error?.message} />
      )}
      {schedules.data?.length === 0 && (
        <Typography.Paragraph>尚无定时计划</Typography.Paragraph>
      )}
      <div className="section" style={{ marginTop: 10 }}>
        {(schedules.data ?? []).map((schedule) => (
          <Card key={schedule.id} size="small">
            <Typography.Text strong>
              {schedule.target.kind === "branch"
                ? `分支 ${schedule.target.ref}`
                : `PR ${schedule.target.ref}`}
            </Typography.Text>
            <Typography.Paragraph>
              {describeCadence(schedule.cadence)}（{schedule.timezone}）
            </Typography.Paragraph>
            <Tag color={schedule.enabled ? "success" : "default"}>
              {schedule.enabled ? "已启用" : "未启用"}
            </Tag>
            <Typography.Text>
              下次{" "}
              {schedule.next_due_at
                ? new Date(schedule.next_due_at).toLocaleString("zh-CN")
                : "—"}{" "}
              · {schedule.follow_project_config ? "跟随项目配置" : "独立配置副本"}
            </Typography.Text>
            <Space style={{ display: "flex", marginTop: 8 }}>
              {!readOnly && (
                <>
                  <Switch
                    aria-label="启用计划"
                    checked={schedule.enabled}
                    loading={busy}
                    onChange={() => void change(schedule, false)}
                  />
                  <Button onClick={() => address("edit", schedule.id)}>
                    编辑
                  </Button>
                  <Button danger onClick={() => address("delete", schedule.id)}>
                    删除
                  </Button>
                </>
              )}
              <Button onClick={() => address("runs", schedule.id)}>
                执行记录
              </Button>
            </Space>
          </Card>
        ))}
      </div>
      {!readOnly && (params.has("create") || editing) && (
        <ScheduleEditor
          key={editing?.id ?? "create"}
          projectId={projectId}
          schedule={editing}
          projectConfig={projectConfig}
          onClose={() => address("create")}
          onSaved={() => {
            void queryClient.invalidateQueries({
              queryKey: ["schedules", projectId],
            });
            address("create");
          }}
        />
      )}
      {!readOnly && params.has("edit") && !editing && !schedules.isPending && (
        <Alert type="error" title="计划不存在" />
      )}
      {!readOnly && params.has("delete") && (
        <Modal
          open
          title="删除定时计划"
          okText="确认删除"
          confirmLoading={busy}
          okButtonProps={{ disabled: !deleting }}
          onCancel={() => address("delete")}
          onOk={() => {
            if (deleting) void change(deleting, true);
          }}
        >
          <p>删除后不可恢复，确认删除此计划？</p>
          {error && <Alert type="error" title={error} />}
        </Modal>
      )}
      <Drawer
        title="到期执行记录"
        open={!!runsFor}
        onClose={() => address("runs")}
      >
        {runs.isFetching && <Skeleton active title={false} paragraph={{ rows: 2 }} />}
        {runs.error && <Alert type="error" title={runs.error.message} />}
        {!runs.isFetching && !runs.error && runs.data?.length === 0 && (
          <Typography.Text>尚无记录</Typography.Text>
        )}
        {(runs.data ?? []).map((run) => (
          <div key={run.due_at}>
            <Typography.Text>
              {new Date(run.due_at).toLocaleString("zh-CN")}
            </Typography.Text>
            <Tag
              color={
                run.disposition === "created"
                  ? "success"
                  : run.disposition === "baseline_error"
                    ? "error"
                    : "warning"
              }
            >
              {run.disposition}
            </Tag>
            {run.detail && (
              <Typography.Paragraph>{run.detail}</Typography.Paragraph>
            )}
          </div>
        ))}
      </Drawer>
    </div>
  );
}

function ScheduleEditor({
  projectId,
  schedule,
  projectConfig,
  onClose,
  onSaved,
}: {
  projectId: string;
  schedule?: Schedule;
  projectConfig: ProjectConfig;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [targetKind, setTargetKind] = useState<"branch" | "pull_request">(
    schedule?.target.kind ?? "branch",
  );
  const [targetRef, setTargetRef] = useState(schedule?.target.ref ?? "");
  const [timezone, setTimezone] = useState(
    schedule?.timezone ?? "Asia/Shanghai",
  );
  const [cadenceType, setCadenceType] = useState<Schedule["cadence"]["type"]>(
    schedule?.cadence.type ?? "daily",
  );
  const [time, setTime] = useState(schedule?.cadence.time ?? "09:00");
  const [interval, setInterval] = useState(
    String(schedule?.cadence.interval_minutes ?? 120),
  );
  const [weekday, setWeekday] = useState(schedule?.cadence.weekday ?? 0);
  const [follow, setFollow] = useState(schedule?.follow_project_config ?? true);
  const [config, setConfig] = useState<ProjectConfig>(
    schedule?.config ?? projectConfig,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setError("");
    if (
      cadenceType === "interval" &&
      (!Number.isInteger(Number(interval)) || Number(interval) < 120)
    ) {
      setError("间隔不得少于 120 分钟");
      return;
    }
    if (cadenceType !== "interval" && !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) {
      setError("请输入有效时间 HH:MM");
      return;
    }
    if (targetKind === "pull_request" && !targetRef.trim()) {
      setError("请输入 PR 基准分支");
      return;
    }
    try {
      new Intl.DateTimeFormat("en", { timeZone: timezone });
    } catch {
      setError("请输入有效时区");
      return;
    }
    setBusy(true);
    try {
      const cadence =
        cadenceType === "interval"
          ? { type: cadenceType, interval_minutes: Number(interval) }
          : cadenceType === "weekly"
            ? { type: cadenceType, time, weekday }
            : { type: cadenceType, time };
      const payload = {
        target: targetRef.trim()
          ? { kind: targetKind, ref: targetRef.trim() }
          : undefined,
        cadence,
        timezone,
        follow_project_config: follow,
        config: follow ? undefined : config,
      };
      const base = `/api/projects/${projectId}/review-schedules`;
      if (schedule) await apiPatch(`${base}/${schedule.id}`, payload);
      else await apiPost(base, payload);
      onSaved();
    } catch (exc) {
      setError((exc as { detail?: string })?.detail || "保存计划失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      title={schedule ? "编辑计划" : "新计划"}
      onCancel={onClose}
      footer={
        <>
          <Button disabled={busy} onClick={onClose}>
            {schedule ? "取消编辑" : "取消"}
          </Button>
          <Button type="primary" loading={busy} onClick={() => void save()}>
            {schedule ? "保存" : "创建"}
          </Button>
        </>
      }
    >
      <Space orientation="vertical" style={{ width: "100%" }}>
        <Select
          aria-label="评审目标类型"
          value={targetKind}
          onChange={setTargetKind}
          options={[
            { value: "branch", label: "分支" },
            { value: "pull_request", label: "GitHub PR" },
          ]}
        />
        <Input
          placeholder="目标分支或 PR 基准"
          value={targetRef}
          onChange={(e) => setTargetRef(e.target.value)}
        />
        <Input
          placeholder="时区"
          value={timezone}
          onChange={(e) => setTimezone(e.target.value)}
        />
        <Select
          aria-label={schedule ? "编辑周期" : "计划周期"}
          value={cadenceType}
          onChange={setCadenceType}
          options={[
            { value: "daily", label: "每天" },
            { value: "weekly", label: "每周" },
            { value: "interval", label: "间隔（分钟）" },
          ]}
        />
        {cadenceType === "weekly" && (
          <Select
            aria-label={schedule ? "编辑执行星期" : "执行星期"}
            value={weekday}
            onChange={setWeekday}
            options={WEEKDAYS.map((label, value) => ({ label, value }))}
          />
        )}
        {cadenceType === "interval" ? (
          <Input
            placeholder="间隔分钟（≥120）"
            value={interval}
            onChange={(e) => setInterval(e.target.value)}
          />
        ) : (
          <Input
            placeholder="HH:MM"
            value={time}
            onChange={(e) => setTime(e.target.value)}
          />
        )}
        <Typography.Text>
          跟随项目配置{" "}
          <Switch
            aria-label="跟随项目配置"
            checked={follow}
            onChange={setFollow}
          />
        </Typography.Text>
        {!follow && (
          <div>
            {AGENTS.map((agent) => (
              <div key={agent.key}>
                <Typography.Text>{agent.label}</Typography.Text>
                <Switch
                  aria-label={`${agent.label} 开关`}
                  checked={config.enabled_agents.includes(agent.key)}
                  onChange={(checked) =>
                    setConfig((current) => ({
                      ...current,
                      enabled_agents: checked
                        ? [...current.enabled_agents, agent.key]
                        : current.enabled_agents.filter(
                            (key) => key !== agent.key,
                          ),
                    }))
                  }
                />
                <Input.TextArea
                  aria-label={`${agent.label} 提示词`}
                  value={config.agent_prompts[agent.key] ?? ""}
                  onChange={(e) =>
                    setConfig((current) => ({
                      ...current,
                      agent_prompts: {
                        ...current.agent_prompts,
                        [agent.key]: e.target.value,
                      },
                    }))
                  }
                />
              </div>
            ))}
            <Typography.Text>仲裁提示词</Typography.Text>
            <Input.TextArea
              aria-label="仲裁提示词"
              value={config.arbitration_prompt ?? ""}
              onChange={(e) =>
                setConfig((current) => ({
                  ...current,
                  arbitration_prompt: e.target.value || null,
                }))
              }
            />
            <Typography.Text>
              使用仓库上下文{" "}
              <Switch
                aria-label="使用仓库上下文"
                checked={config.use_repository_context}
                onChange={(checked) =>
                  setConfig((current) => ({
                    ...current,
                    use_repository_context: checked,
                  }))
                }
              />
            </Typography.Text>
          </div>
        )}
        {error && <Alert type="error" title={error} />}
      </Space>
    </Modal>
  );
}

function describeCadence(cadence: Schedule["cadence"]): string {
  if (cadence.type === "interval") return `每 ${cadence.interval_minutes} 分钟`;
  if (cadence.type === "daily") return `每天 ${cadence.time}`;
  return `每周${WEEKDAYS[cadence.weekday ?? 0]} ${cadence.time}`;
}
