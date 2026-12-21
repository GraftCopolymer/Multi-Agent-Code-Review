import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { apiGet, apiPatch, apiPost } from "../../../api/client";
import { SchedulesSection } from "./SchedulesSection";
import { project, renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({
  apiGet: vi.fn(),
  apiDelete: vi.fn(),
  apiPatch: vi.fn(),
  apiPost: vi.fn(),
}));

const schedule = {
  id: "s1",
  target: { kind: "branch", ref: "main" },
  cadence: { type: "interval", interval_minutes: 180 },
  timezone: "UTC",
  follow_project_config: true,
  enabled: true,
  next_due_at: null,
};

it("opens an addressable runs drawer for members and displays status badges", async () => {
  vi.mocked(apiGet).mockImplementation(async (path) =>
    path.endsWith("/runs")
      ? [{ due_at: "2026-12-20", disposition: "skipped_running", detail: null }]
      : [schedule],
  );
  renderSettings(
    <SchedulesSection projectId="p1" readOnly />,
    "/projects/p1/settings/schedules?runs=s1",
  );
  const drawer = await screen.findByRole("dialog");
  expect(await within(drawer).findByText("skipped_running")).toHaveClass(
    "ant-tag",
  );
  expect(
    screen.queryByRole("button", { name: "编辑" }),
  ).not.toBeInTheDocument();
});

it("creates a schedule with an editable project configuration snapshot", async () => {
  vi.mocked(apiGet).mockResolvedValue([]);
  const user = userEvent.setup();
  renderSettings(
    <SchedulesSection projectId="p1" projectConfig={project.config} />,
    "/projects/p1/settings/schedules?create=1",
  );
  const modal = await screen.findByRole("dialog");
  await user.click(within(modal).getByRole("switch", { name: "跟随项目配置" }));
  await user.type(
    within(modal).getByRole("textbox", { name: "仲裁提示词" }),
    "Schedule override",
  );
  await user.click(within(modal).getByRole("button", { name: "创建" }));
  expect(apiPost).toHaveBeenCalledWith(
    "/api/projects/p1/review-schedules",
    expect.objectContaining({
      follow_project_config: false,
      config: { ...project.config, arbitration_prompt: "Schedule override" },
    }),
  );
});

it("blocks too-short edits and uses a switch to patch enabled state", async () => {
  vi.mocked(apiGet).mockResolvedValue([schedule]);
  const user = userEvent.setup();
  renderSettings(
    <SchedulesSection projectId="p1" />,
    "/projects/p1/settings/schedules?edit=s1",
  );
  const modal = await screen.findByRole("dialog");
  const interval = within(modal).getByPlaceholderText("间隔分钟（≥120）");
  await user.clear(interval);
  await user.type(interval, "119");
  await user.click(within(modal).getByRole("button", { name: "保存" }));
  await waitFor(() =>
    expect(
      within(modal).getByText("间隔不得少于 120 分钟"),
    ).toBeInTheDocument(),
  );
  expect(apiPatch).not.toHaveBeenCalled();
  await user.click(within(modal).getByRole("button", { name: "取消编辑" }));
  await user.click(screen.getByRole("switch", { name: "启用计划" }));
  expect(apiPatch).toHaveBeenCalledWith(
    "/api/projects/p1/review-schedules/s1",
    { enabled: false },
  );
});
