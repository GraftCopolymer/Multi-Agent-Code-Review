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

it("prefills effective agent prompts and explains each agent", () => {
  const configured = {
    ...project,
    effective_agent_prompts: {
      security: "项目自定义安全提示词",
      logic_boundary: "系统逻辑默认提示词",
      performance: "系统性能默认提示词",
      conformance: "系统规范默认提示词",
    },
  };
  renderSettings(<GeneralForm projectId="p1" project={configured} />);

  expect(
    screen.getByText(
      "四个 Agent 会分别从安全、逻辑与边界、性能、规范符合度四个维度独立评审代码。关闭某个开关后，该 Agent 不会参与本项目评审。",
    ),
  ).toBeInTheDocument();
  expect(screen.getByText("安全")).toBeInTheDocument();
  expect(
    screen.getByText("检查输入校验、注入风险、敏感信息泄露以及权限与鉴权问题。"),
  ).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "安全 提示词" })).toHaveValue(
    "项目自定义安全提示词",
  );
});
