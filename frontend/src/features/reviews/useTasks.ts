import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiGet } from "../../api/client";
import type { Paginated, TaskViewItem } from "../../api/types";

export interface TaskFeedParams {
  days?: number;
  status?: "completed" | "unfinished";
  verdict?: "green" | "yellow" | "red";
  project_id?: string;
  keyword?: string;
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
