import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodePanel } from "./CodePanel";

const { apiGet, revealLineInCenter, deltaDecorations } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  revealLineInCenter: vi.fn(),
  deltaDecorations: vi.fn(() => ["decoration-1"]),
}));
vi.mock("../../api/client", () => ({ apiGet }));
vi.mock("@monaco-editor/react", () => ({
  default: ({
    value,
    onMount,
  }: {
    value: string;
    onMount?: (
      editor: {
        revealLineInCenter: (line: number) => void;
        setPosition: (position: { lineNumber: number; column: number }) => void;
        focus: () => void;
        deltaDecorations: (
          oldDecorations: string[],
          newDecorations: Array<{
            range: unknown;
            options: { isWholeLine: boolean; className: string };
          }>,
        ) => string[];
      },
      monaco: {
        Range: new (
          startLineNumber: number,
          startColumn: number,
          endLineNumber: number,
          endColumn: number,
        ) => unknown;
      },
    ) => void;
  }) => {
    onMount?.(
      { revealLineInCenter, deltaDecorations, setPosition: vi.fn(), focus: vi.fn() },
      {
        Range: class {
          startLineNumber: number;
          startColumn: number;
          endLineNumber: number;
          endColumn: number;
          constructor(startLineNumber: number, startColumn: number, endLineNumber: number, endColumn: number) {
            this.startLineNumber = startLineNumber;
            this.startColumn = startColumn;
            this.endLineNumber = endLineNumber;
            this.endColumn = endColumn;
          }
        },
      },
    );
    return <pre data-testid="code-editor">{value}</pre>;
  },
}));

beforeEach(() => {
  apiGet.mockReset();
  revealLineInCenter.mockReset();
  deltaDecorations.mockReset();
  deltaDecorations.mockReturnValue(["decoration-1"]);
  apiGet.mockResolvedValue({ path: "src/main.py", content: "one\ntwo\nthree", status: "modified", changed_lines: [3] });
});

describe("CodePanel", () => {
  it("renders file contents in Monaco, highlights changed lines, and reveals findings", async () => {
    render(
      <CodePanel
        taskId="review-1"
        snapshots={[{ path: "src/main.py", status: "modified", changed_lines: [3] }]}
        selected="src/main.py"
        selectedLine={3}
        onFileSelected={vi.fn()}
      />,
    );

    expect(await screen.findByTestId("code-editor")).toHaveTextContent("one two three");
    await waitFor(() => expect(revealLineInCenter).toHaveBeenCalledWith(3));
    expect(deltaDecorations).toHaveBeenCalledWith(
      [],
      [expect.objectContaining({ options: { isWholeLine: true, className: "review-changed-line" } })],
    );
  });
});
