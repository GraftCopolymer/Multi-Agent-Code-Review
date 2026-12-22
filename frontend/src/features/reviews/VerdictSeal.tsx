import { useTheme } from "../../theme/context";
import { verdictStyles } from "../../theme/tokens";

const verdictCopy = {
  red: "需要处理后才能合并",
  yellow: "建议评估后合并",
  green: "评审完整，无需处理",
} as const;

export function VerdictSeal({
  verdict,
}: {
  verdict: "red" | "yellow" | "green";
}) {
  const { resolved } = useTheme();
  const colors = verdictStyles[resolved][verdict];
  return (
    <div
      className="review-verdict-seal"
      data-testid="verdict-seal"
      style={{
        borderColor: colors.border,
        background: colors.background,
        color: colors.color,
        fontFamily: "var(--font-heading)",
      }}
    >
      <div className="review-verdict-word">{verdict.toUpperCase()}</div>
      <div className="review-verdict-copy">{verdictCopy[verdict]}</div>
    </div>
  );
}
