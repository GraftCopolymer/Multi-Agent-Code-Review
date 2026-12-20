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
  });
}
