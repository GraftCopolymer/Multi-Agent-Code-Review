import Editor from "@monaco-editor/react";
import type { editor } from "monaco-editor";
import { Select, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { apiGet } from "../../api/client";
import type { FileSnapshotMeta } from "../../api/types";

/** 按需拉取单个文件内容，带行号与变更行底纹；点击问题条目联动定位。 */
export function CodePanel({
  taskId,
  snapshots,
  selected,
  selectedLine,
  onFileSelected,
}: {
  taskId: string;
  snapshots: FileSnapshotMeta[];
  selected: string | null;
  selectedLine?: number | null;
  onFileSelected: (path: string) => void;
}) {
  const initial = selected ?? snapshots[0]?.path ?? null;
  const editorRef = useRef<editor.IStandaloneCodeEditor | null>(null);
  const [content, setContent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!initial) return;
    let cancelled = false;
    setContent(null);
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

  useEffect(() => {
    if (selectedLine && editorRef.current) {
      editorRef.current.revealLineInCenter(selectedLine);
      editorRef.current.setPosition({ lineNumber: selectedLine, column: 1 });
      editorRef.current.focus();
    }
  }, [selectedLine, content]);

  if (snapshots.length === 0) {
    return <Typography.Text type="secondary">本次评审没有变更文件。</Typography.Text>;
  }
  const current = snapshots.find((item) => item.path === initial) ?? snapshots[0];

  return (
    <div>
      <style>{`.review-changed-line { background-color: rgba(183, 121, 31, 0.12); box-shadow: inset 2px 0 0 #B7791F; }`}</style>
      <Select
        value={current.path}
        style={{ width: "100%", marginBottom: 8 }}
        onChange={(value) => onFileSelected(value)}
        options={snapshots.map((item) => ({ value: item.path, label: item.path }))}
      />
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
      {content === null && !error ? (
        <Typography.Text type="secondary">正在读取文件…</Typography.Text>
      ) : content !== null ? (
        <Editor
          key={current.path}
          height="420px"
          language="plaintext"
          value={content}
          onMount={(mounted, monaco) => {
            editorRef.current = mounted;
            mounted.deltaDecorations(
              [],
              current.changed_lines.map((line) => ({
                range: new monaco.Range(line, 1, line, 1),
                options: { isWholeLine: true, className: "review-changed-line" },
              })),
            );
            if (selectedLine) {
              mounted.revealLineInCenter(selectedLine);
              mounted.setPosition({ lineNumber: selectedLine, column: 1 });
            }
          }}
          options={{
            readOnly: true,
            minimap: { enabled: false },
            lineNumbers: "on",
            scrollBeyondLastLine: false,
            fontFamily: '"JetBrains Mono", "SF Mono", Consolas, monospace',
            glyphMargin: false,
          }}
          theme={document.documentElement.dataset.theme === "dark" ? "vs-dark" : "light"}
        />
      ) : null}
    </div>
  );
}
