import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { ForbiddenPage, NotFoundPage } from "./FallbackPages";

describe("fallback pages", () => {
  it("offers a route back home for missing pages", () => {
    render(
      <MemoryRouter>
        <NotFoundPage />
      </MemoryRouter>,
    );

    expect(screen.getByText("页面不存在")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回主页" })).toHaveAttribute("href", "/home");
  });

  it("explains forbidden access and offers a route back", () => {
    render(
      <MemoryRouter>
        <ForbiddenPage />
      </MemoryRouter>,
    );

    expect(screen.getByText("无权访问此内容")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回主页" })).toHaveAttribute("href", "/home");
  });
});
