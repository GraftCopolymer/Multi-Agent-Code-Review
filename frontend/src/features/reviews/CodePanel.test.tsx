import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodePanel } from "./CodePanel";
import { ThemeContext } from "../../theme/context";

const { apiGet, revealLineInCenter, deltaDecorations, onFileSelected } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  revealLineInCenter: vi.fn(),
  deltaDecorations: vi.fn(() => ["decoration-1"]),
  onFileSelected: vi.fn(),
}));
vi.mock("../../api/client", () => ({ apiGet }));
vi.mock("./monaco", () => ({}));
vi.mock("@monaco-editor/react", () => ({
  default: ({
    value,
    language,
    theme,
    options,
    onMount,
  }: {
    value: string;
    language?: string;
    theme?: string;
    options: { readOnly: boolean; lineNumbers: string };
    onMount: (editor: unknown, monaco: unknown) => void;
  }) => {
    onMount(
      {
        revealLineInCenter,
        deltaDecorations,
        setPosition: vi.fn(),
        focus: vi.fn(),
      },
      {
        Range: class {
          startLineNumber: number;
          endLineNumber: number;
          constructor(start: number, _col?: number, end?: number, _endCol?: number) {
            this.startLineNumber = start;
            this.endLineNumber = end ?? start;
          }
        },
      },
    );
    return (
      <pre
        data-testid="code-editor"
        data-language={language}
        data-theme={theme}
        data-readonly={options.readOnly}
        data-lines={options.lineNumbers}
      >
        {value}
      </pre>
    );
  },
}));

const snapshots = [
  { path: "src/main.py", status: "modified", changed_lines: [3] },
];
function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ThemeContext.Provider
        value={{ theme: "dark", resolved: "dark", setTheme: vi.fn() }}
      >
        {children}
      </ThemeContext.Provider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  apiGet.mockReset();
  revealLineInCenter.mockReset();
  deltaDecorations.mockReset();
  deltaDecorations.mockReturnValue(["decoration-1"]);
  apiGet.mockResolvedValue({
    path: "src/main.py",
    content: "one\ntwo\nthree",
    status: "modified",
    changed_lines: [3],
  });
});

describe("CodePanel", () => {
  it("renders read-only language-aware code with snapshot highlights and finding navigation", async () => {
    render(
      <CodePanel
        taskId="review-1"
        snapshots={snapshots}
        selected="src/main.py"
        selectedLine={3}
        onFileSelected={vi.fn()}
      />,
      { wrapper },
    );
    expect(await screen.findByTestId("code-editor")).toHaveTextContent(
      "one two three",
    );
    expect(screen.getByTestId("code-editor")).toHaveAttribute(
      "data-language",
      "python",
    );
    expect(screen.getByTestId("code-editor")).toHaveAttribute(
      "data-theme",
      "vs-dark",
    );
    expect(screen.getByTestId("code-editor")).toHaveAttribute(
      "data-readonly",
      "true",
    );
    expect(screen.getByTestId("code-editor")).toHaveAttribute(
      "data-lines",
      "on",
    );
    // 单文件：不渲染页签条
    expect(document.querySelector(".review-file-tabs")).toBeNull();
    await waitFor(() => expect(revealLineInCenter).toHaveBeenCalledWith(3));
    expect(deltaDecorations).toHaveBeenCalledWith(
      [],
      [
        expect.objectContaining({
          range: expect.objectContaining({ startLineNumber: 3 }),
          options: { isWholeLine: true, className: "review-changed-line" },
        }),
      ],
    );
  });

  it("decorates every line of the selected range with the pulse class", async () => {
    render(
      <CodePanel
        taskId="review-1"
        snapshots={snapshots}
        selected="src/main.py"
        selectedLine={3}
        selectedLineEnd={5}
        onFileSelected={vi.fn()}
      />,
      { wrapper },
    );
    await screen.findByTestId("code-editor");
    await waitFor(() =>
      expect(deltaDecorations).toHaveBeenCalledWith(
        expect.anything(),
        [
          expect.objectContaining({
            range: expect.objectContaining({ startLineNumber: 3, endLineNumber: 5 }),
            options: { isWholeLine: true, className: "review-selected-line" },
          }),
        ],
      ),
    );
  });

  it("renders file tabs with finding badges for multiple files", async () => {
    const twoSnapshots = [
      { path: "src/pay/refund.py", status: "modified", changed_lines: [41] },
      { path: "src/pay/idempotency.py", status: "added", changed_lines: [18] },
    ];
    render(
      <CodePanel
        taskId="review-1"
        snapshots={twoSnapshots}
        selected="src/pay/refund.py"
        findingCounts={{ "src/pay/refund.py": 1, "src/pay/idempotency.py": 2 }}
        onFileSelected={onFileSelected}
      />,
      { wrapper },
    );
    await screen.findByTestId("code-editor");
    const tabs = document.querySelector(".review-file-tabs");
    expect(tabs).not.toBeNull();
    expect(tabs?.querySelectorAll(".review-file-tab").length).toBe(2);
    expect(tabs?.querySelectorAll(".review-file-tab-badge").length).toBe(2);
    expect(tabs?.textContent).toContain("2");
    await userEvent.click(within(tabs as HTMLElement).getAllByRole("listitem")[1]);
    expect(onFileSelected).toHaveBeenCalledWith("src/pay/idempotency.py");
  });

  it("keys file requests by task and path and removes stale content during navigation", async () => {
    const view = render(
      <CodePanel
        taskId="review-1"
        snapshots={snapshots}
        selected="src/main.py"
        onFileSelected={vi.fn()}
      />,
      { wrapper },
    );
    await screen.findByTestId("code-editor");
    apiGet.mockImplementation(() => new Promise(() => {}));
    view.rerender(
      <CodePanel
        taskId="review-2"
        snapshots={snapshots}
        selected="src/main.py"
        onFileSelected={vi.fn()}
      />,
    );
    await waitFor(() =>
      expect(apiGet).toHaveBeenCalledWith("/api/reviews/review-2/files", {
        path: "src/main.py",
      }),
    );
    expect(screen.queryByText("one two three")).not.toBeInTheDocument();
    expect(screen.getByText("正在读取文件…")).toBeInTheDocument();
  });

  it("shows an unavailable selected location without displaying an unrelated file", async () => {
    render(
      <CodePanel
        taskId="review-1"
        snapshots={snapshots}
        selected="missing.py"
        onFileSelected={vi.fn()}
      />,
      { wrapper },
    );
    expect(
      await screen.findByText(/文件不在本次评审变更中/),
    ).toBeInTheDocument();
    expect(apiGet).not.toHaveBeenCalled();
  });

  it("surfaces file errors and gives a retry action", async () => {
    apiGet.mockRejectedValue({ detail: "文件读取权限不足" });
    render(
      <CodePanel
        taskId="review-1"
        snapshots={snapshots}
        selected="src/main.py"
        onFileSelected={vi.fn()}
      />,
      { wrapper },
    );
    expect(await screen.findByText(/文件读取权限不足/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "重新读取文件" }),
    ).toBeInTheDocument();
  });
});
