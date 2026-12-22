import { Alert, Button, Empty, Input, Skeleton } from "antd";
import { useState } from "react";
import type { ReactNode } from "react";
import type { TaskViewItem } from "../../api/types";
import { TaskRow } from "./TaskRow";
import "./TaskFeed.css";

export function FilterPills({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: string; label: string }[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <span className="feed-filter">
      <span className="feed-filter-label">{label}</span>
      {options.map((option) => (
        <Button
          key={option.value}
          size="small"
          className="feed-filter-pill"
          type={value === option.value ? "primary" : "text"}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </span>
  );
}

export function SearchBox({
  placeholder,
  value,
  onChange,
}: {
  placeholder: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  return (
    <Input
      className="feed-search"
      placeholder={placeholder}
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
      onPressEnter={() => onChange(draft)}
      onBlur={() => onChange(draft)}
      allowClear
    />
  );
}

export function TaskListPagination({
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
  // 单页容量以内：分页条没有信息价值，直接隐藏（I-14）
  if (total <= limit) return null;
  return (
    <div className="feed-pagination">
      <Button size="small" disabled={page <= 1} onClick={() => onPage(offset - limit)}>
        上一页
      </Button>
      <span className="feed-pagination-status">
        第 {page} / {pages} 页 · 共 {total} 条
      </span>
      <Button size="small" disabled={page >= pages} onClick={() => onPage(offset + limit)}>
        下一页
      </Button>
    </div>
  );
}

/** 加载骨架：模拟账目行（印章块 + 标题 + 次级行），避免加载时版面跳动 */
function TaskFeedSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div
      className="panel task-feed-skeleton"
      role="status"
      aria-label="正在加载评审任务"
    >
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="task-feed-skeleton-row">
          <Skeleton
            active
            title={false}
            avatar={{ shape: "square", size: 36 }}
            paragraph={{ rows: 2, width: ["45%", "30%"] }}
          />
        </div>
      ))}
    </div>
  );
}

export function TaskFeed({
  items,
  loading,
  error,
  onRetry,
  emptyHint,
  pagination,
}: {
  items: TaskViewItem[];
  loading: boolean;
  error?: boolean;
  onRetry?: () => void;
  emptyHint: ReactNode;
  pagination: ReactNode;
}) {
  if (loading) {
    return <TaskFeedSkeleton />;
  }
  // 首屏加载失败不再静默渲染成空列表（error-recovery：给明确原因 + 重试路径）
  if (error && items.length === 0) {
    return (
      <Alert
        className="task-feed-error"
        type="error"
        showIcon
        title="评审任务读取失败"
        description="可能是网络或服务暂时不可用，稍后可重试。"
        action={
          onRetry ? (
            <Button size="small" onClick={onRetry}>
              重试
            </Button>
          ) : undefined
        }
      />
    );
  }
  if (items.length === 0) {
    return (
      <Empty
        className="task-feed-empty"
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={<span className="task-feed-empty-hint">{emptyHint}</span>}
      />
    );
  }
  return (
    <div className="task-feed">
      <div className="panel task-feed-surface">
        {items.map((item, index) => (
          <TaskRow key={item.task_id} item={item} index={index} />
        ))}
      </div>
      {pagination}
    </div>
  );
}
