import { Button, Card, Input, Modal, Select, Space, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiDelete, apiGet, apiPatch, apiPost } from "../../../api/client";

interface Schedule {
  id: string;
  target: { kind: string; ref: string };
  cadence: { type: string; interval_minutes?: number; time?: string; weekday?: number };
  timezone: string;
  follow_project_config: boolean;
  enabled: boolean;
  next_due_at: string | null;
}

interface ScheduleRun {
  due_at: string;
  disposition: string;
  detail: string | null;
}

/** 定时计划：创建（缺省仓库默认分支）、启停、删除与到期执行记录。 */
export function SchedulesSection({ projectId, readOnly = false }: { projectId: string; readOnly?: boolean }) {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [editingSchedule, setEditingSchedule] = useState<Schedule | null>(null);
  const [cadenceType, setCadenceType] = useState<"daily" | "weekly" | "interval">("daily");
  const [cadenceTime, setCadenceTime] = useState("09:00");
  const [targetKind, setTargetKind] = useState<"branch" | "pull_request">("branch");
  const [targetRef, setTargetRef] = useState("");
  const [timezone, setTimezone] = useState("Asia/Shanghai");
  const [runsFor, setRunsFor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const schedules = useQuery({
    queryKey: ["schedules", projectId],
    queryFn: () => apiGet<Schedule[]>(`/api/projects/${projectId}/review-schedules`),
  });

  const runs = useQuery({
    queryKey: ["schedule-runs", runsFor],
    queryFn: () => apiGet<ScheduleRun[]>(`/api/projects/${projectId}/review-schedules/${runsFor}/runs`),
    enabled: runsFor !== null,
  });

  async function createDefault() {
    if (cadenceType === "interval" && Number(cadenceTime) < 120) {
      setError("间隔不得少于 120 分钟");
      return;
    }
    if (targetKind === "pull_request" && !targetRef.trim()) {
      setError("请输入 PR 基准分支");
      return;
    }
    try {
      const cadence =
        cadenceType === "interval"
          ? { type: "interval", interval_minutes: Number(cadenceTime) || 120 }
          : cadenceType === "daily"
            ? { type: "daily", time: cadenceTime }
            : { type: "weekly", time: cadenceTime, weekday: 0 };
      await apiPost(`/api/projects/${projectId}/review-schedules`, {
        target: targetRef.trim() ? { kind: targetKind, ref: targetRef.trim() } : undefined,
        cadence,
        timezone,
        follow_project_config: true,
      });
      void queryClient.invalidateQueries({ queryKey: ["schedules", projectId] });
      setCreating(false);
      setEditingSchedule(null);
    } catch (exc) {
      const detail = (exc as { detail?: string })?.detail;
      setError(typeof detail === "string" && detail ? detail : "创建失败");
    }
  }

  async function edit(schedule: Schedule) {
    const payload = {
      target: { kind: targetKind, ref: targetRef.trim() || schedule.target.ref },
      cadence: schedule.cadence,
      timezone,
      follow_project_config: schedule.follow_project_config,
    };
    await apiPatch(`/api/projects/${projectId}/review-schedules/${schedule.id}`, payload);
    void queryClient.invalidateQueries({ queryKey: ["schedules", projectId] });
    setEditingSchedule(null);
  }

  async function toggle(schedule: Schedule) {
    await apiPatch(`/api/projects/${projectId}/review-schedules/${schedule.id}`, {
      enabled: !schedule.enabled,
    });
    void queryClient.invalidateQueries({ queryKey: ["schedules", projectId] });
  }

  async function remove(schedule: Schedule) {
    await apiDelete(`/api/projects/${projectId}/review-schedules/${schedule.id}`);
    void queryClient.invalidateQueries({ queryKey: ["schedules", projectId] });
  }

  return (
    <div style={{ maxWidth: 560 }}>
      {!readOnly && (
        <Button
          onClick={() => {
            setError(null);
            setCreating(true);
          }}
        >
          创建定时计划
        </Button>
      )}
      {readOnly && <Typography.Text type="secondary">只读访问</Typography.Text>}
      {creating && (
        <Card size="small" style={{ marginTop: 10 }} title="新计划">
          <Space direction="vertical" style={{ width: "100%" }}>
            <Select
              aria-label="评审目标类型"
              value={targetKind}
              onChange={(value: "branch" | "pull_request") => setTargetKind(value)}
              options={[
                { value: "branch", label: "分支" },
                { value: "pull_request", label: "GitHub PR" },
              ]}
            />
            <Input
              placeholder="目标分支或 PR 基准"
              value={targetRef}
              onChange={(event) => setTargetRef(event.target.value)}
            />
            <Input
              placeholder="时区"
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
            />
            <Select
              aria-label="计划周期"
              value={cadenceType}
              onChange={(value) => setCadenceType(value)}
              options={[
                { value: "daily", label: "每天" },
                { value: "weekly", label: "每周" },
                { value: "interval", label: "间隔（分钟）" },
              ]}
              style={{ width: 160 }}
            />
            {cadenceType === "interval" && (
              <Input placeholder="间隔分钟（≥120）" value={String(cadenceTime)} onChange={(event) => setCadenceTime(event.target.value)} />
            )}
            {cadenceType !== "interval" && (
              <Input placeholder="HH:MM" value={cadenceTime} onChange={(event) => setCadenceTime(event.target.value)} />
            )}
            <Button type="primary" onClick={() => void createDefault()}>
              创建
            </Button>
          </Space>
        </Card>
      )}
      {error && (
        <Typography.Text type="danger" style={{ marginLeft: 10 }}>
          {error}
        </Typography.Text>
      )}
      {(schedules.data ?? []).map((schedule) => (
        <Card key={schedule.id} size="small" style={{ marginTop: 10 }}>
          <Space>
            <Typography.Text strong>
              {schedule.target.kind === "branch" ? `分支 ${schedule.target.ref}` : schedule.target.ref}
            </Typography.Text>
            <Typography.Text>
              {describeCadence(schedule.cadence)}（{schedule.timezone}）
            </Typography.Text>
          </Space>
          <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12, marginTop: 4 }}>
            {schedule.enabled
              ? `已启用 · 下次 ${schedule.next_due_at ? new Date(schedule.next_due_at).toLocaleString("zh-CN") : "—"}`
              : "未启用"}
            {" · "}
            {schedule.follow_project_config ? "跟随项目配置" : "独立配置副本"}
          </div>
          {!readOnly && (
            <Space style={{ marginTop: 8 }}>
              <Button
                size="small"
                onClick={() => {
                  setTargetKind(schedule.target.kind === "pull_request" ? "pull_request" : "branch");
                  setTargetRef(schedule.target.ref);
                  setTimezone(schedule.timezone);
                  setEditingSchedule(schedule);
                }}
              >
                编辑
              </Button>
              <Button size="small" onClick={() => void toggle(schedule)}>
                {schedule.enabled ? "停用" : "启用"}
              </Button>
              <Button size="small" onClick={() => setRunsFor(schedule.id)}>
                执行记录
              </Button>
              <Button size="small" danger onClick={() => void remove(schedule)}>
                删除
              </Button>
            </Space>
          )}
        </Card>
      ))}
      {editingSchedule && (
        <Card size="small" style={{ marginTop: 10 }} title="编辑计划">
          <Space direction="vertical" style={{ width: "100%" }}>
            <Input
              placeholder="目标分支或 PR 基准"
              value={targetRef}
              onChange={(event) => setTargetRef(event.target.value)}
            />
            <Input
              placeholder="时区"
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
            />
            <Button type="primary" onClick={() => void edit(editingSchedule)}>保存</Button>
            <Button onClick={() => setEditingSchedule(null)}>取消编辑</Button>
          </Space>
        </Card>
      )}
      {runsFor && (
        <Modal
          title="到期执行记录"
          open
          onCancel={() => setRunsFor(null)}
          footer={<Button onClick={() => setRunsFor(null)}>关闭</Button>}
        >
          {(runs.data ?? []).length === 0 ? (
            <Typography.Text type="secondary">尚无记录</Typography.Text>
          ) : (
            (runs.data ?? []).map((run) => (
              <div key={run.due_at}>
                <Typography.Text>
                  {new Date(run.due_at).toLocaleString("zh-CN")} · {run.disposition}
                </Typography.Text>
                {run.detail && (
                  <div style={{ color: "rgba(0,0,0,0.45)", fontSize: 12 }}>{run.detail}</div>
                )}
              </div>
            ))
          )}
        </Modal>
      )}
    </div>
  );
}

function describeCadence(cadence: Schedule["cadence"]): string {
  if (cadence.type === "interval") return `每 ${cadence.interval_minutes} 分钟`;
  if (cadence.type === "daily") return `每天 ${cadence.time}`;
  return `每周${["一", "二", "三", "四", "五", "六", "日"][(cadence.weekday ?? 0)]} ${cadence.time}`;
}

// 保留 POST 引用
