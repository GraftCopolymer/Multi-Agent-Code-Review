import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { ProjectDetail } from "../../../api/types";

export const project: ProjectDetail = {
  id: "p1",
  name: "Demo",
  role: "owner",
  created_at: "2026-12-20",
  repository: { owner: "octocat", repo: "demo", default_branch: "main" },
  config: {
    enabled_agents: ["security"],
    agent_prompts: {},
    arbitration_prompt: null,
    use_repository_context: true,
  },
  effective_agent_prompts: {
    security: "默认安全提示词",
    logic_boundary: "默认逻辑与边界提示词",
    performance: "默认性能提示词",
    conformance: "默认规范符合度提示词",
  },
};

function LocationDisplay() {
  const { pathname, search } = useLocation();
  return (
    <output data-testid="location">
      {pathname}
      {search}
    </output>
  );
}

export function renderSettings(
  ui: React.ReactNode,
  url = "/projects/p1/settings",
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[url]}>
          <LocationDisplay />
          <Routes>
            <Route path="/projects/:id/settings/*" element={ui} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}
