import { Button, Input, Spin, theme } from "antd";
import { useState } from "react";
import type { ReactNode } from "react";
import type { TaskViewItem } from "../../api/types";
import { TaskRow } from "./TaskRow";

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
      style={{ marginLeft: "auto", width: 220 }}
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

export function TaskFeed({
  items,
  loading,
  emptyHint,
  pagination,
}: {
  items: TaskViewItem[];
  loading: boolean;
  emptyHint: ReactNode;
  pagination: ReactNode;
}) {
  const { token } = theme.useToken();
  if (loading) {
    return <Spin style={{ display: "block", margin: "40px auto" }} />;
  }
  if (items.length === 0) {
    return (
      <div style={{ padding: "32px 0", color: token.colorTextSecondary, textAlign: "center" }}>
        {emptyHint}
      </div>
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
