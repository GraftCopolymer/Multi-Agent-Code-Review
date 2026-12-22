import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { apiDelete, apiGet, apiPost } from "../../../api/client";
import { MembersSection } from "./MembersSection";
import { renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({
  apiGet: vi.fn(),
  apiDelete: vi.fn(),
  apiPatch: vi.fn(),
  apiPost: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(apiGet).mockImplementation(async (path) =>
    path.endsWith("/members")
      ? [
          {
            user_id: "u1",
            role: "member",
            username: "dev",
            email: "dev@example.com",
          },
        ]
      : [
          {
            id: "i1",
            role: "member",
            status: "redeemed",
            redeemed_by: { username: "joined-dev" },
            expires_at: "2026-12-27",
          },
          {
            id: "i2",
            role: "admin",
            status: "pending",
            expires_at: "2026-12-27",
          },
        ],
  );
});

it.each(["admin", "member"] as const)(
  "shows %s invite history without role or invitation controls",
  async (actorRole) => {
    renderSettings(
      <MembersSection
        projectId="p1"
        actorRole={actorRole}
        readOnly={actorRole === "member"}
      />,
    );
    expect(await screen.findByText(/joined-dev/)).toBeVisible();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "撤销" }),
    ).not.toBeInTheDocument();
  },
);

it("reveals a new invite token once, keeps it out of the current URL, and revokes pending invites", async () => {
  vi.mocked(apiPost).mockResolvedValue({
    invite_id: "i3",
    token: "ephemeral-token",
  });
  const user = userEvent.setup();
  renderSettings(
    <MembersSection projectId="p1" actorRole="owner" readOnly={false} />,
  );
  expect(
    await screen.findByRole("combobox", { name: "dev 角色" }),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: "生成邀请链接" }));
  const modal = await screen.findByRole("dialog");
  await waitFor(() =>
    expect(within(modal).getByText("ephemeral-token")).toBeInTheDocument(),
  );
  expect(within(modal).getAllByRole("button").length).toBeGreaterThan(2);
  expect(screen.getByTestId("location")).toHaveTextContent("?invite=token");
  expect(screen.getByTestId("location")).not.toHaveTextContent(
    "ephemeral-token",
  );
  await user.click(within(modal).getByRole("button", { name: "我已复制" }));
  await waitFor(() =>
    expect(screen.queryByText("ephemeral-token")).not.toBeInTheDocument(),
  );
  await user.click(screen.getByRole("button", { name: "撤销" }));
  // 危险操作需二次确认（Popconfirm）
  await user.click(await screen.findByRole("button", { name: "确认撤销" }));
  expect(apiDelete).toHaveBeenCalledWith("/api/projects/p1/invites/i2");
});
