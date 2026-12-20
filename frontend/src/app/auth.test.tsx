import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RequireAuth } from "./auth";

function renderAt(initial: string, token: string | null) {
  if (token) {
    localStorage.setItem("review.token", token);
  } else {
    localStorage.removeItem("review.token");
  }
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route
            path="/"
            element={
              <RequireAuth>
                <div data-testid="secure">受保护内容</div>
              </RequireAuth>
            }
          >
            <Route path="home" element={<div>home</div>} />
          </Route>
          <Route path="/login" element={<div data-testid="login">登录页</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("RequireAuth", () => {
  it("redirects to login when no token", () => {
    renderAt("/home", null);
    expect(screen.getByTestId("login")).toBeInTheDocument();
  });

  it("renders protected content with a token", () => {
    renderAt("/home", "tok");
    expect(screen.getByTestId("secure")).toBeInTheDocument();
  });
});
