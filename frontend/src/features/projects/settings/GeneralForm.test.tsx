import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { apiPatch } from "../../../api/client";
import { GeneralForm } from "./GeneralForm";
import { project, renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({ apiPatch: vi.fn() }));

it("submits arbitration prompt changes and reports a failed save", async () => {
  vi.mocked(apiPatch).mockRejectedValueOnce({ detail: "配置不合法" });
  const user = userEvent.setup();
  renderSettings(<GeneralForm projectId="p1" project={project} />);
  await user.type(
    screen.getByRole("textbox", { name: "仲裁提示词" }),
    "Use evidence",
  );
  await user.click(screen.getByRole("button", { name: "保存配置" }));
  expect(await screen.findByText("配置不合法")).toBeVisible();
  expect(apiPatch).toHaveBeenCalledWith("/api/projects/p1/config", {
    ...project.config,
    arbitration_prompt: "Use evidence",
  });
});
