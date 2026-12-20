import { Select, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiGet } from "../../api/client";
import type { FileSnapshotMeta } from "../../api/types";

/** 按需拉取单个文件内容，带行号与变更行底纹；点击问题条目联动定位。 */
export function CodePanel({
  taskId,
  snapshots,
  selected,
  onFileSelected,
}: {
  taskId: string;
  snapshots: FileSnapshotMeta[];
  selected: string | null;
  onFileSelected: (path: string) => void;
}) {
  const initial = selected ?? snapshots[0]?.path ?? null;
  const [content, setContent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!initial) return;
    let cancelled = false;
    apiGet<{ path: string; content: string; status: string; changed_lines: number[] }>(
      `/api/reviews/${taskId}/files`,
      { path: initial },
    )
      .then((file) => {
        if (!cancelled) {
          setContent(file.content ?? "");
          setError(null);
        }
      })
      .catch((exc) => {
        if (!cancelled) {
          setContent(null);
          setError((exc as { detail?: string })?.detail ?? "文件读取失败");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [taskId, initial]);

  if (snapshots.length === 0) {
    return <Typography.Text type="secondary">本次评审没有变更文件。</Typography.Text>;
  }
  const current = snapshots.find((item) => item.path === initial) ?? snapshots[0];

  return (
    <div>
      <Select
        value={current.path}
        style={{ width: "100%", marginBottom: 8 }}
        onChange={(value) => onFileSelected(value)}
        options={snapshots.map((item) => ({ value: item.path, label: item.path }))}
      />
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
      {content !== null && (
        <div
          style={{
            background: codeBackground(),
            fontFamily: '"JetBrains Mono", "SF Mono", Consolas, monospace',
            fontSize: 12,
            lineHeight: 1.7,
            overflow: "auto",
            borderRadius: 6,
          }}
        >
          {content.split("\n").map((line, index) => {
            const number = index + 1;
            const changed = current.changed_lines.includes(number);
            return (
              <div
                key={number}
                style={{
                  whiteSpace: "pre",
                  padding: "0 14px",
                  background: changed ? "rgba(183,121,31,0.12)" : undefined,
                  boxShadow: changed ? "inset 2px 0 0 #B7791F" : undefined,
                }}
              >
                <span
                  style={{
                    display: "inline-block",
                    width: 26,
                    textAlign: "right",
                    marginRight: 12,
                    color: "rgba(0,0,0,0.35)",
                    userSelect: "none",
                  }}
                >
                  {number}
                </span>
                {line}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function codeBackground(): string {
  return document.documentElement.dataset.theme === "dark" ? "#10141A" : "#F0F2F5";
}
