import { Alert, Button, Empty, Input, Select, Skeleton, Tooltip } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { SelectProps } from "antd";
import type { TaskViewItem } from "../../api/types";
import { TaskRow } from "./TaskRow";
import "./TaskFeed.css";

/**
 * 选中值过长被省略的 Select：hover 立即显示完整文本（mouseEnterDelay=0）。
 * Tooltip 挂在整个 Select 上（内部 input 会拦截 labelRender 元素的鼠标事件）；
 * 截断判定挂在 labelRender 的文本 span 上，随尺寸变化持续重测。
 */
export function EllipsisSelect({
  options,
  value,
  ...rest
}: SelectProps & { options: { value: string; label: string }[] }) {
  const textRef = useRef<HTMLSpanElement>(null);
  const [truncated, setTruncated] = useState(false);
  const measure = useCallback(() => {
    const el = textRef.current;
    if (el) setTruncated(el.scrollWidth > el.clientWidth);
  }, []);
  useEffect(() => {
    measure();
    const observer = new ResizeObserver(measure);
    if (textRef.current) observer.observe(textRef.current);
    return () => observer.disconnect();
  }, [measure, value]);
  const fullText = String(
    options?.find((option) => option.value === value)?.label ?? value ?? "",
  );
  return (
    <Tooltip
      title={truncated ? fullText : null}
      mouseEnterDelay={0}
      placement="top"
    >
      {/* Select 不转发鼠标事件给 Tooltip，需包一层可接收事件的 span */}
      <span className="select-ellipsis-wrap">
        <Select
          labelRender={({ label: text }) => (
            <span className="select-label-ellipsis" ref={textRef}>
              {String(text ?? "")}
            </span>
          )}
          {...rest}
          value={value}
          options={options}
        />
      </span>
    </Tooltip>
  );
}

export function FilterSelect({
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
    <label className="filter-select">
      <span className="filter-select-label">{label}</span>
      <EllipsisSelect
        size="small"
        aria-label={label}
        value={value}
        onChange={onChange}
        options={options}
        style={{ minWidth: 108 }}
      />
    </label>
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
