import "./ResultPage.css";
import type { editor } from "monaco-editor";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Typography } from "antd";
import { lazy, Suspense, useEffect, useRef } from "react";
import { apiGet } from "../../api/client";
import { monoFontStack } from "../../theme/tokens";
import { ThinHScroll } from "./ThinHScroll";
import type { FileSnapshotMeta, FileSnapshotOut } from "../../api/types";
import { useTheme } from "../../theme/context";

const Editor = lazy(async () => {
  await import("./monaco");
  return import("@monaco-editor/react");
});

const languages: Record<string, string> = {
  py: "python",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  tsx: "typescript",
  json: "json",
  css: "css",
  scss: "scss",
  less: "less",
  html: "html",
  htm: "html",
  xml: "xml",
  svg: "xml",
  md: "markdown",
  mdx: "markdown",
  yml: "yaml",
  yaml: "yaml",
  sh: "shell",
  bash: "shell",
  zsh: "shell",
  sql: "sql",
  go: "go",
  rs: "rust",
  java: "java",
  kt: "kotlin",
  c: "c",
  h: "c",
  cpp: "cpp",
  hpp: "cpp",
  cs: "csharp",
  rb: "ruby",
  php: "php",
  swift: "swift",
  toml: "ini",
  ini: "ini",
  diff: "diff",
  patch: "diff",
};
const statusLabels: Record<string, string> = {
  added: "新增",
  modified: "已变更",
  deleted: "已删除",
  removed: "已删除",
  renamed: "已重命名",
  copied: "已复制",
};

export function CodePanel({
  taskId,
  snapshots,
  selected,
  selectedLine,
  selectedLineEnd,
  selectedSide = "new",
  findingCounts,
  onFileSelected,
}: {
  taskId: string;
  snapshots: FileSnapshotMeta[];
  selected: string | null;
  selectedLine?: number | null;
  selectedLineEnd?: number | null;
  selectedSide?: "old" | "new";
  /** 每个文件的最终意见数（页签徽标）；未传时不显示徽标 */
  findingCounts?: Record<string, number>;
  onFileSelected: (path: string) => void;
}) {
  const { resolved } = useTheme();
  const currentPath = selected ?? snapshots[0]?.path ?? null;
  const current = snapshots.find((item) => item.path === currentPath);
  const editorRef = useRef<editor.IStandaloneCodeEditor | null>(null);
  const monacoRef = useRef<typeof import("monaco-editor") | null>(null);
  const selectedDecorationRef = useRef<string[]>([]);
  const fileQuery = useQuery({
    queryKey: ["review-file", taskId, currentPath],
    queryFn: () =>
      apiGet<FileSnapshotOut>(`/api/reviews/${taskId}/files`, {
        path: currentPath ?? undefined,
      }),
    enabled: Boolean(taskId && current && selectedSide === "new"),
    retry: false,
  });

  useEffect(() => {
    if (selectedLine && fileQuery.data && editorRef.current) {
      editorRef.current.revealLineInCenter(selectedLine);
      editorRef.current.setPosition({ lineNumber: selectedLine, column: 1 });
      editorRef.current.focus();
    }
  }, [taskId, currentPath, selectedLine, fileQuery.data]);

  // 选中意见的行区间装饰：覆盖范围内每一行，脉冲动画由 CSS 承担
  const applySelectionDecoration = () => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    if (!editor || !monaco || !fileQuery.data) return;
    if (!selectedLine) {
      selectedDecorationRef.current = editor.deltaDecorations(selectedDecorationRef.current, []);
      return;
    }
    const end = Math.max(selectedLineEnd ?? selectedLine, selectedLine);
    selectedDecorationRef.current = editor.deltaDecorations(selectedDecorationRef.current, [
      {
        range: new monaco.Range(selectedLine, 1, end, 1),
        options: { isWholeLine: true, className: "review-selected-line" },
      },
    ]);
  };

  useEffect(() => {
    // Monaco 异步挂载：data 先就绪时 effect 会空跑，onMount 需再应用一次
    applySelectionDecoration();
  }, [taskId, currentPath, selectedLine, selectedLineEnd, fileQuery.data]);

  if (snapshots.length === 0)
    return (
      <Typography.Text type="secondary">本次评审没有变更文件。</Typography.Text>
    );
  const filename = currentPath?.split("/").pop()?.toLowerCase() ?? "";
  const language =
    filename === "dockerfile"
      ? "dockerfile"
      : (languages[filename.split(".").pop() ?? ""] ?? "plaintext");
  return (
    <div className="review-code-panel">
      {snapshots.length > 1 && (
        <ThinHScroll className="review-file-tabs" ariaLabel="选择变更文件">
          {snapshots.map((item) => (
            <button
              type="button"
              role="listitem"
              key={item.path}
              className={`review-file-tab${item.path === currentPath ? " is-active" : ""}`}
              aria-current={item.path === currentPath || undefined}
              onClick={() => onFileSelected(item.path)}
            >
              <code>{item.path}</code>
              {findingCounts?.[item.path] ? (
                <span className="review-file-tab-badge">{findingCounts[item.path]}</span>
              ) : null}
              <span className="review-file-tab-status">
                {statusLabels[item.status] ?? item.status} · 修改{" "}
                {new Set(item.changed_lines).size} 行
              </span>
            </button>
          ))}
        </ThinHScroll>
      )}
      {!current ? (
        <Alert
          type="warning"
          showIcon
          title="文件不在本次评审变更中，请选择变更文件或查看 diff。"
        />
      ) : selectedSide === "old" ? (
        <Alert
          type="info"
          showIcon
          title="此位置位于旧侧，文件快照仅包含新侧内容，请查看 diff 中的旧侧行号。"
        />
      ) : (
        <>
          {fileQuery.isPending && (
            <Typography.Text type="secondary">正在读取文件…</Typography.Text>
          )}
          {fileQuery.isError && (
            <Alert
              type="error"
              showIcon
              title={
                (fileQuery.error as { detail?: string }).detail ??
                "文件读取失败，请重试。"
              }
              action={
                <Button onClick={() => void fileQuery.refetch()}>
                  重新读取文件
                </Button>
              }
            />
          )}
          {fileQuery.data && (
            <Suspense fallback={<p role="status">正在加载编辑器…</p>}>
              <div className="review-code-editor-holder">
              <Editor
                key={`${taskId}:${current.path}`}
                height="100%"
                language={language}
                value={fileQuery.data.content}
                theme={resolved === "dark" ? "vs-dark" : "light"}
                onMount={(mounted, monaco) => {
                  editorRef.current = mounted;
                  monacoRef.current = monaco;
                  mounted.deltaDecorations(
                    [],
                    [...new Set(current.changed_lines)].map((line) => ({
                      range: new monaco.Range(line, 1, line, 1),
                      options: {
                        isWholeLine: true,
                        className: "review-changed-line",
                      },
                    })),
                  );
                  applySelectionDecoration();
                  if (selectedLine) {
                    mounted.revealLineInCenter(selectedLine);
                    mounted.setPosition({
                      lineNumber: selectedLine,
                      column: 1,
                    });
                  }
                }}
                options={{
                  readOnly: true,
                  minimap: { enabled: false },
                  lineNumbers: "on",
                  scrollBeyondLastLine: false,
                  wordWrap: "on",
                  fontFamily: monoFontStack,
                  glyphMargin: false,
                }}
              />
              </div>
            </Suspense>
          )}
        </>
      )}
    </div>
  );
}
