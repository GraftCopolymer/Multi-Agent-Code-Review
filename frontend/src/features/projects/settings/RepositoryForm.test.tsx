import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { apiPost, apiPut } from "../../../api/client";
import { RepositoryForm } from "./RepositoryForm";
import { project, renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({ apiPost: vi.fn(), apiPut: vi.fn() }));

it("requires a successful verification for the current owner, repository and token", async () => {
  vi.mocked(apiPost)
    .mockRejectedValueOnce({ detail: "仓库不可访问" })
    .mockResolvedValue({});
  const user = userEvent.setup();
  renderSettings(<RepositoryForm projectId="p1" project={project} />);
  const save = screen.getByRole("button", { name: "保存仓库设置" });
  const verify = screen.getByRole("button", { name: "验证连接" });
  expect(save).toBeDisabled();
  await user.click(verify);
  expect(await screen.findByText("仓库不可访问")).toBeVisible();
  expect(save).toBeDisabled();
  for (const field of ["仓库 Owner", "仓库名", /访问令牌/]) {
    await user.click(verify);
    await waitFor(() => expect(save).toBeEnabled());
    await user.type(screen.getByPlaceholderText(field), "x");
    expect(save).toBeDisabled();
  }
});

it("shows the newly linked repository after saving", async () => {
  vi.mocked(apiPost).mockResolvedValue({});
  vi.mocked(apiPut).mockResolvedValue({
    owner: "octocat",
    repo: "new-repo",
    default_branch: "main",
  });
  const user = userEvent.setup();
  renderSettings(
    <RepositoryForm
      projectId="p1"
      project={{ ...project, repository: null }}
    />,
  );
  await user.type(screen.getByPlaceholderText("仓库 Owner"), "octocat");
  await user.type(screen.getByPlaceholderText("仓库名"), "new-repo");
  await user.click(screen.getByRole("button", { name: "验证连接" }));
  await user.click(screen.getByRole("button", { name: "保存仓库设置" }));
  expect(
    await screen.findByText("已关联：octocat/new-repo"),
  ).toBeInTheDocument();
});
