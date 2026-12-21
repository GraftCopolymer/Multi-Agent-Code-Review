import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { buildRoutes } from "./router";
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
  it("renders the fallback through the actual unknown route", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/unknown-page"] });
    render(<QueryClientProvider client={new QueryClient()}><RouterProvider router={router} /></QueryClientProvider>);
    expect(await screen.findByText("页面不存在")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回主页" })).toHaveAttribute("href", "/home");
  });

  it("proxies API and SSE requests to the development backend", () => {
    const config = readFileSync(`${process.cwd()}/vite.config.ts`, "utf8");
    expect(config).toContain('"/api": "http://localhost:8000"');
  });

});
