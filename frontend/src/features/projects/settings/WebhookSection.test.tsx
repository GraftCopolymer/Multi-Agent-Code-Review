import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useNavigate } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { apiGet, apiPost } from "../../../api/client";
import { WebhookSection } from "./WebhookSection";
import { renderSettings } from "./settingsTestUtils";

vi.mock("../../../api/client", () => ({
  apiGet: vi.fn(),
  apiDelete: vi.fn(),
  apiPost: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(apiGet).mockImplementation(async (path) =>
    path.endsWith("/deliveries")
      ? [
          {
            id: "d1",
            pr_number: 42,
            head_sha: "abcdef123",
            action: "opened",
            status: "accepted",
          },
        ]
      : { enabled: false, callback_path: "/api/webhooks/github/p1" },
  );
});

it("shows callback and delivery status even when disabled and viewed by a member", async () => {
  renderSettings(<WebhookSection projectId="p1" readOnly />);
  expect(
    await screen.findByText(`${window.location.origin}/api/webhooks/github/p1`),
  ).toBeVisible();
  expect(await screen.findByText("accepted")).toHaveClass("ant-tag");
  expect(
    screen.queryByRole("button", { name: "生成 / 重置 Secret" }),
  ).not.toBeInTheDocument();
});

it("only shows a newly generated secret in a dismissible modal without adding it to the URL", async () => {
  vi.mocked(apiPost).mockResolvedValue({ secret: "ephemeral-secret" });
  const user = userEvent.setup();
  renderSettings(<WebhookSection projectId="p1" />);
  await user.click(
    await screen.findByRole("button", { name: "生成 / 重置 Secret" }),
  );
  const modal = await screen.findByRole("dialog");
  await waitFor(() =>
    expect(within(modal).getByText("ephemeral-secret")).toBeInTheDocument(),
  );
  expect(screen.getByTestId("location")).toHaveTextContent("?secret=1");
  expect(screen.getByTestId("location")).not.toHaveTextContent(
    "ephemeral-secret",
  );
  await user.click(within(modal).getByRole("button", { name: "我已复制" }));
  await waitFor(() =>
    expect(screen.queryByText("ephemeral-secret")).not.toBeInTheDocument(),
  );
});

it("does not reveal the secret again on browser forward navigation", async () => {
  vi.mocked(apiPost).mockResolvedValue({ secret: "back-forward-secret" });
  function Navigation() {
    const navigate = useNavigate();
    return (
      <>
        <button onClick={() => void navigate(-1)}>Back</button>
        <button onClick={() => void navigate(1)}>Forward</button>
      </>
    );
  }
  const user = userEvent.setup();
  renderSettings(
    <>
      <Navigation />
      <WebhookSection projectId="p1" />
    </>,
  );
  await user.click(
    await screen.findByRole("button", { name: "生成 / 重置 Secret" }),
  );
  expect(await screen.findByText("back-forward-secret")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Back" }));
  await waitFor(() =>
    expect(screen.queryByText("back-forward-secret")).not.toBeInTheDocument(),
  );
  await user.click(screen.getByRole("button", { name: "Forward" }));
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
  expect(screen.queryByText("back-forward-secret")).not.toBeInTheDocument();
});
