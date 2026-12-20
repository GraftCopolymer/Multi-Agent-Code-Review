import Editor from "@monaco-editor/react";
import { Drawer, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiText } from "../../api/client";

/** diff 视图：只读文本 + 预算截断提示（与报告口径一致）。 */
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
  const [text, setText] = useState<string | null>(null);

  useEffect(() => {
    if (!open || text !== null) return;
    apiText(`/api/reviews/${taskId}/diff`)
      .then((body) => setText(body))
      .catch((exc) => setText(`diff 读取失败：${(exc as { detail?: string })?.detail ?? ""}`));
  }, [open, taskId, text]);

  return (
    <Drawer title="评审 diff（实际输入）" open={open} onClose={onClose} size={720}>
      {truncated && (
        <Typography.Text type="warning" style={{ display: "block", marginBottom: 10 }}>
          diff 已按输入预算截断（保留 {Math.round(ratio * 100)}%），完整变更请到仓库查看。
        </Typography.Text>
      )}
      {text === null ? (
        <Typography.Text type="secondary">正在读取 diff…</Typography.Text>
      ) : (
        <Editor
          height="70vh"
          language="diff"
          value={text}
          theme={document.documentElement.dataset.theme === "dark" ? "vs-dark" : "light"}
          options={{
            readOnly: true,
            minimap: { enabled: false },
            lineNumbers: "on",
            scrollBeyondLastLine: false,
            fontFamily: '"JetBrains Mono", "SF Mono", Consolas, monospace',
          }}
        />
      )}
    </Drawer>
  );
}
