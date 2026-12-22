import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import type { TaskViewItem } from "../../api/types";
import { TaskRow } from "./TaskRow";

function item(overrides: Partial<TaskViewItem>): TaskViewItem {
  return {
    task_id: "11111111-1111-4111-8111-111111111111",
    project_id: "22222222-2222-4222-8222-222222222222",
    project_name: "支付服务",
    is_quick: false,
    trigger: "manual",
    source: "snippet",
    target_kind: "snippet",
    target_object_key: "片段 def refund(order): …",
    target_version: "local",
    state: "completed",
    conclusion: "yellow",
    created_at: "2026-12-20T10:00:00Z",
    started_at: null,
    ended_at: null,
    progress: null,
    report_url: null,
    ...overrides,
  };
}

function renderRow(item: TaskViewItem) {
  return render(
    <MemoryRouter>
      <TaskRow item={item} />
    </MemoryRouter>,
  );
}

describe("TaskRow", () => {
  it("renders verdict stamp and report link for completed tasks", () => {
    renderRow(item({ report_url: "/reviews/11111111-1111-4111-8111-111111111111" }));
    expect(screen.getByText("YELLOW")).toBeInTheDocument();
    expect(screen.getByText("查看报告")).toBeInTheDocument();
    // 报告链接使用后端下发的 report_url
    expect(screen.getByText("查看报告").getAttribute("href")).toBe(
      "/reviews/11111111-1111-4111-8111-111111111111",
    );
    // 项目名可点进项目页
    expect(screen.getByText("支付服务").getAttribute("href")).toBe("/projects/22222222-2222-4222-8222-222222222222");
    // 原始意见 → 最终结论的说明位置
    expect(screen.getByText(/片段 def refund/)).toBeInTheDocument();
  });

  it("renders progress for running tasks", () => {
    renderRow(item({ state: "running", conclusion: null, progress: { done: 3, total: 4, percent: 75 } }));
    expect(screen.getByText("进行中")).toBeInTheDocument();
    expect(screen.getByText("3 / 4 Agent 已完成")).toBeInTheDocument();
    expect(screen.getByText("查看进度")).toBeInTheDocument();
    expect(screen.queryByText("查看报告")).not.toBeInTheDocument();
  });

  it("marks failed tasks without progress", () => {
    renderRow(item({ state: "failed", conclusion: null }));
    expect(screen.getByText("已失败")).toBeInTheDocument();
    expect(screen.getByText("查看进度")).toBeInTheDocument();
  });

  it("renders quick review rows without project link", () => {
    renderRow(
      item({
        is_quick: true,
        project_id: null,
        project_name: null,
        target_object_key: "快速评审 · 片段 SELECT * FROM …",
      }),
    );
    expect(screen.getByText(/快速评审 · 片段/)).toBeInTheDocument();
    expect(screen.queryByText("支付服务")).not.toBeInTheDocument();
  });
});
