import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DiffDrawer } from "./DiffDrawer";

const { apiText } = vi.hoisted(() => ({ apiText: vi.fn() }));
vi.mock("../../api/client", () => ({ apiText }));
vi.mock("@monaco-editor/react", () => ({
  default: ({ value }: { value: string }) => <pre data-testid="diff-editor">{value}</pre>,
}));

beforeEach(() => {
  apiText.mockReset();
  apiText.mockResolvedValue("diff --git a/a.py b/a.py\n+updated");
});

describe("DiffDrawer", () => {
  it("shows the actual review diff in Monaco with truncation notice", async () => {
    render(<DiffDrawer open taskId="t1" onClose={vi.fn()} truncated ratio={0.4} />);

    expect(await screen.findByTestId("diff-editor")).toHaveTextContent("diff --git a/a.py b/a.py");
    expect(screen.getByText(/diff 已按输入预算截断（保留 40%）/)).toBeInTheDocument();
    expect(apiText).toHaveBeenCalledWith("/api/reviews/t1/diff");
  });
});
