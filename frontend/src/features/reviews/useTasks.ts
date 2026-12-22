import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiGet } from "../../api/client";
import type { Paginated, TaskViewItem } from "../../api/types";

export interface TaskFeedParams {
  range?: "1d" | "3d" | "7d" | "all";
  status?: "completed" | "unfinished";
  verdict?: "green" | "yellow" | "red";
  project_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export function useTasks(params: TaskFeedParams) {
  return useQuery({
    queryKey: ["tasks", params],
    queryFn: () => apiGet<Paginated<TaskViewItem>>("/api/tasks", { ...params }),
    placeholderData: keepPreviousData,
    // 列表里有进行中的任务时轻量轮询（5s），全部结束后停止
    refetchInterval: (query) => {
      const items = query.state.data?.items;
      return items?.some(
        (item) =>
          item.state === "running" ||
          item.state === "queued" ||
          item.state === "cancelling",
      )
        ? 5000
        : false;
    },
  });
}
