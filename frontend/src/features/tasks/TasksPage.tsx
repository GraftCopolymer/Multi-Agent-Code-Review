import { Button, Input, Select, Space, Typography, theme } from "antd";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { apiGet } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { TaskFeed } from "../reviews/TaskFeed";
import { useTasks, type TaskFeedParams } from "../reviews/useTasks";

const STATUS_OPTIONS = [
  { value: "completed", label: "已完成" },
  { value: "unfinished", label: "未完成 / 失败" },
];
const VERDICT_OPTIONS = [
  { value: "green", label: "GREEN" },
  { value: "yellow", label: "YELLOW" },
  { value: "red", label: "RED" },
];
const LIMIT = 50;

/** 评审任务菜单：全量任务库——完整分页、项目 / 状态 / 结论 / 关键字筛选。 */
export function TasksPage() {
  const [params, setParams] = useSearchParams();
  const projectId = params.get("project_id") ?? undefined;
  const status = params.get("status") ?? undefined;
  const verdict = params.get("verdict") ?? undefined;
  const keyword = params.get("q") ?? undefined;
  const limit = Number(params.get("limit") ?? LIMIT);
  const offset = Number(params.get("offset") ?? 0);

  const feedParams: TaskFeedParams = {
    range: (params.get("range") ?? "all") as TaskFeedParams["range"],
    status: status as TaskFeedParams["status"],
    verdict: verdict as TaskFeedParams["verdict"],
    project_id: projectId,
    q: keyword,
    limit,
    offset,
  };
  const { data, isFetching } = useTasks(feedParams);

  const { data: projects } = useQuery({
    queryKey: ["projects", "for-filter"],
    queryFn: () => apiGet<ProjectOut[]>("/api/projects"),
    staleTime: 30_000,
  });

  function patch(next: Record<string, string | undefined>) {
    const search = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === undefined || value === "") {
        search.delete(key);
      } else {
        search.set(key, value);
      }
    }
    setParams(search);
  }

  const [draft, setDraft] = useState(keyword ?? "");

  useEffect(() => {
    setDraft(keyword ?? "");
  }, [keyword]);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (draft !== (keyword ?? "")) patch({ q: draft || undefined, offset: "0" });
    }, 300);
    return () => clearTimeout(timer);
  }, [draft, keyword]);

  function search() {
    patch({ q: draft || undefined, offset: "0" });
  }

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        全部任务
      </Typography.Title>
      <Space wrap style={{ marginBottom: 14 }}>
        <Select
          placeholder="全部项目"
          allowClear
          style={{ minWidth: 180 }}
          value={projectId}
          onChange={(value) => patch({ project_id: value ?? undefined, offset: "0" })}
          options={(projects ?? []).map((project) => ({
            value: project.id,
            label: project.name,
          }))}
        />
        <Select
          placeholder="全部状态"
          allowClear
          style={{ minWidth: 150 }}
          value={status}
          onChange={(value) => patch({ status: value ?? undefined, offset: "0" })}
          options={STATUS_OPTIONS}
        />
        <Select
          placeholder="全部结论"
          allowClear
          style={{ minWidth: 150 }}
          value={verdict}
          onChange={(value) => patch({ verdict: value ?? undefined, offset: "0" })}
          options={VERDICT_OPTIONS}
        />
        <Input
          placeholder="搜索目标（PR / 文件 / 片段）"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onPressEnter={search}
          style={{ width: 240 }}
          allowClear
        />
        <Button onClick={search}>搜索</Button>
      </Space>
      <TaskFeed
        items={data?.items ?? []}
        loading={isFetching}
        emptyHint={<div>没有匹配的评审任务。<Link to="/quick-reviews?new=1">发起快速评审</Link>或调整筛选。</div>}
        pagination={
          <TaskListPagination
            total={data?.total ?? 0}
            limit={limit}
            offset={offset}
            onPage={(value) => patch({ offset: String(value) })}
          />
        }
      />
    </div>
  );
}

function TaskListPagination({
  total,
  limit,
  offset,
  onPage,
}: {
  total: number;
  limit: number;
  offset: number;
  onPage: (offset: number) => void;
}) {
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  const { token } = theme.useToken();
  return (
    <div style={{ textAlign: "center", padding: 10 }}>
      <Button size="small" disabled={page <= 1} onClick={() => onPage(offset - limit)}>
        上一页
      </Button>
      <span style={{ margin: "0 12px", color: token.colorTextSecondary, fontSize: 12 }}>
        第 {page} / {pages} 页 · 共 {total} 条
      </span>
      <Button size="small" disabled={page >= pages} onClick={() => onPage(offset + limit)}>
        下一页
      </Button>
    </div>
  );
}
