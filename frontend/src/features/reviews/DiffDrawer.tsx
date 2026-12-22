import { lazy, Suspense } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Drawer, Typography } from "antd";
import { apiText } from "../../api/client";
import { monoFontStack } from "../../theme/tokens";
import { useTheme } from "../../theme/context";

const Editor = lazy(async () => {
  await import("./monaco");
  return import("@monaco-editor/react");
});

/** 后端返回实际输入的统一 diff，使用只读 diff 语法编辑器。 */
export function DiffDrawer({
  open,
  taskId,
  onClose,
  truncated,
  ratio,
}: {
  open: boolean;
  taskId: string;
  onClose: () => void;
  truncated: boolean;
  ratio: number;
}) {
  const { resolved } = useTheme();
  const diffQuery = useQuery({
    queryKey: ["review-diff", taskId],
    queryFn: () => apiText(`/api/reviews/${taskId}/diff`),
    enabled: open && Boolean(taskId),
    retry: false,
  });
  return (
    <Drawer
      title="评审 diff（实际输入）"
      open={open}
      onClose={onClose}
      size="min(720px, 100vw)"
    >
      {truncated && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title={`diff 已按输入预算截断（保留 ${Math.round(ratio * 100)}%），完整变更请到仓库查看。`}
        />
      )}
      {open && diffQuery.isPending && (
        <Typography.Text type="secondary">正在读取 diff…</Typography.Text>
      )}
      {open && diffQuery.isError && (
        <Alert
          type="error"
          showIcon
          title={`diff 读取失败：${(diffQuery.error as { detail?: string }).detail ?? "请重试"}`}
          action={
            <Button onClick={() => void diffQuery.refetch()}>
              重新读取 diff
            </Button>
          }
        />
      )}
      {open && diffQuery.data !== undefined && (
        <Suspense fallback={<p role="status">正在加载编辑器…</p>}>
          <Editor
            key={taskId}
            height="70vh"
            language="diff"
            value={diffQuery.data}
            theme={resolved === "dark" ? "vs-dark" : "light"}
            options={{
              readOnly: true,
              minimap: { enabled: false },
              lineNumbers: "on",
              scrollBeyondLastLine: false,
              fontFamily: monoFontStack,
            }}
          />
        </Suspense>
      )}
    </Drawer>
  );
}
