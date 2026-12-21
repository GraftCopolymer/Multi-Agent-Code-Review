import { render as rtlRender, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DiffDrawer } from "./DiffDrawer";

const { apiText } = vi.hoisted(() => ({ apiText: vi.fn() }));
vi.mock("../../api/client", () => ({ apiText }));
vi.mock("./monaco", () => ({}));
vi.mock("@monaco-editor/react", () => ({
  default: ({ value }: { value: string }) => (
    <pre data-testid="diff-editor">{value}</pre>
  ),
}));

function render(ui: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return rtlRender(ui, { wrapper });
}

beforeEach(() => {
  apiText.mockReset();
  apiText.mockResolvedValue("diff --git a/a.py b/a.py\n+updated");
});

describe("DiffDrawer", () => {
  it("does not fetch until opened and refetches for a new task", async () => {
    const view = render(
      <DiffDrawer
        open={false}
        taskId="t1"
        onClose={vi.fn()}
        truncated={false}
        ratio={1}
      />,
    );
    expect(apiText).not.toHaveBeenCalled();
    view.rerender(
      <DiffDrawer
        open
        taskId="t1"
        onClose={vi.fn()}
        truncated={false}
        ratio={1}
      />,
    );
    await waitFor(() =>
      expect(apiText).toHaveBeenCalledWith("/api/reviews/t1/diff"),
    );
    view.rerender(
      <DiffDrawer
        open
        taskId="t2"
        onClose={vi.fn()}
        truncated={false}
        ratio={1}
      />,
    );
    await waitFor(() =>
      expect(apiText).toHaveBeenCalledWith("/api/reviews/t2/diff"),
    );
  });

  it("surfaces diff errors", async () => {
    apiText.mockRejectedValueOnce({ detail: "diff 不可用" });
    render(
      <DiffDrawer
        open
        taskId="t1"
        onClose={vi.fn()}
        truncated={false}
        ratio={1}
      />,
    );
    expect(await screen.findByText(/diff 不可用/)).toBeInTheDocument();
  });

  it("shows the actual review diff in Monaco with truncation notice", async () => {
    render(
      <DiffDrawer open taskId="t1" onClose={vi.fn()} truncated ratio={0.4} />,
    );

    expect(await screen.findByTestId("diff-editor")).toHaveTextContent(
      "diff --git a/a.py b/a.py",
    );
    expect(
      screen.getByText(/diff 已按输入预算截断（保留 40%）/),
    ).toBeInTheDocument();
    expect(apiText).toHaveBeenCalledWith("/api/reviews/t1/diff");
  });
});
