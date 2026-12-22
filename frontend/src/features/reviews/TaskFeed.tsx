import { Alert, Button, Empty, Input, Skeleton, theme } from "antd";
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
  const { token } = theme.useToken();
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <span style={{ color: token.colorTextSecondary, fontSize: 12.5 }}>{label}</span>
      {options.map((option) => (
        <Button
          key={option.value}
          size="small"
          type={value === option.value ? "primary" : "text"}
          onClick={() => onChange(option.value)}
          style={{ borderRadius: 999 }}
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
      placeholder={placeholder}
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
      onPressEnter={() => onChange(draft)}
      onBlur={() => onChange(draft)}
      style={{ marginLeft: "auto", width: 240 }}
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
  const { token } = theme.useToken();
  // 单页容量以内：分页条没有信息价值，直接隐藏（I-14）
  if (total <= limit) return null;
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

/** 加载骨架：模拟账目行（印章块 + 标题 + 次级行），避免加载时版面跳动 */
function TaskFeedSkeleton({ count = 3 }: { count?: number }) {
  const { token } = theme.useToken();
  return (
    <div
      role="status"
      aria-label="正在加载评审任务"
      style={{
        border: `1px solid ${token.colorBorderSecondary}`,
        borderRadius: 8,
        padding: "2px 16px",
      }}
    >
      {Array.from({ length: count }, (_, index) => (
        <div
          key={index}
          style={{
            padding: "14px 0",
            borderBottom:
              index < count - 1 ? `1px solid ${token.colorBorderSecondary}` : undefined,
          }}
        >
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
  const { token } = theme.useToken();
  if (loading) {
    return <TaskFeedSkeleton />;
  }
  // 首屏加载失败不再静默渲染成空列表（error-recovery：给明确原因 + 重试路径）
  if (error && items.length === 0) {
    return (
      <Alert
        type="error"
        showIcon
        title="评审任务读取失败"
        description="可能是网络或服务暂时不可用，稍后可重试。"
        style={{ margin: "24px 0" }}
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
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={<span style={{ color: token.colorTextSecondary }}>{emptyHint}</span>}
        style={{ padding: "24px 0" }}
      />
    );
  }
  return (
    <div>
      <div style={{ border: `1px solid ${token.colorBorderSecondary}`, borderRadius: 8, overflow: "hidden" }}>
        {items.map((item) => (
          <TaskRow key={item.task_id} item={item} />
        ))}
      </div>
      {pagination}
    </div>
  );
}
