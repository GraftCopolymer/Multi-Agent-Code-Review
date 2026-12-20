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
    <Drawer title="评审 diff（实际输入）" open={open} onClose={onClose} width={720}>
      {truncated && (
        <Typography.Text type="warning">
          diff 已按输入预算截断（保留 {Math.round(ratio * 100)}%），完整变更请到仓库查看。
        </Typography.Text>
      )}
      <pre
        style={{
          background: document.documentElement.dataset.theme === "dark" ? "#10141A" : "#F0F2F5",
          fontFamily: '"JetBrains Mono", "SF Mono", Consolas, monospace',
          fontSize: 12,
          padding: 12,
          whiteSpace: "pre-wrap",
          maxHeight: "70vh",
          overflow: "auto",
        }}
      >
        {text ?? "加载中…"}
      </pre>
    </Drawer>
  );
}
