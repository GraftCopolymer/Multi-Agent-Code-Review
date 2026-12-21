import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { apiDelete, apiGet, apiPatch, apiPut } from "../../../api/client";
import { RulesSection } from "./RulesSection";
import { renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({
  apiGet: vi.fn(),
  apiDelete: vi.fn(),
  apiPatch: vi.fn(),
  apiPut: vi.fn(),
}));

it("uploads Markdown as multipart, activates a version, and deletes only after URL-addressed confirmation", async () => {
  vi.mocked(apiGet).mockResolvedValue({
    documents: [
      {
        id: "doc1",
        name: "team.md",
        version: 2,
        created_at: "2026-12-20T09:00:00Z",
      },
    ],
    active_version: null,
  });
  const user = userEvent.setup();
  const { container } = renderSettings(
    <RulesSection projectId="p1" readOnly={false} />,
  );
  const file = new File(["# Team"], "team.md", { type: "text/markdown" });
  fireEvent.change(container.querySelector('input[type="file"]')!, {
    target: { files: [file] },
  });
  await waitFor(() => expect(apiPut).toHaveBeenCalled());
  const [path, body] = vi.mocked(apiPut).mock.calls[0];
  expect(path).toBe("/api/projects/p1/rules");
  expect((body as FormData).get("file")).toBe(file);
  expect(
    await screen.findByText(
      new Date("2026-12-20T09:00:00Z").toLocaleDateString("zh-CN"),
    ),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: "切换为生效" }));
  expect(apiPatch).toHaveBeenCalledWith("/api/projects/p1/rules/active", {
    version: 2,
  });
  await user.click(screen.getByRole("button", { name: "删除" }));
  expect(screen.getByTestId("location")).toHaveTextContent("?delete=doc1");
  expect(apiDelete).not.toHaveBeenCalled();
  await user.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: /确认删除/,
    }),
  );
  expect(apiDelete).toHaveBeenCalledWith("/api/projects/p1/rules/doc1");
});
