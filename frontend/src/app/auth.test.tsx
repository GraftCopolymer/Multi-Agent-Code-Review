import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { RequireAuth, SessionProvider, useSession } from "./auth";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("../api/client", () => ({ apiGet }));

function LocationText() {
  const location = useLocation();
  return <span data-testid="location">{location.pathname + location.search}</span>;
}

function SessionName() {
  const { user } = useSession();
  return <span>{user?.username ?? "无用户"}</span>;
}

function renderAt(initial: string, token: string | null) {
  if (token) {
    localStorage.setItem("review.token", token);
  } else {
    localStorage.removeItem("review.token");
  }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SessionProvider>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route
              path="/"
              element={
                <RequireAuth>
                  <div data-testid="secure">
                    受保护内容
                    <SessionName />
                  </div>
                </RequireAuth>
              }
            >
              <Route path="home" element={<div>home</div>} />
            </Route>
            <Route path="/login" element={<LocationText />} />
          </Routes>
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  apiGet.mockReset();
});

describe("RequireAuth", () => {
  it("redirects to login and preserves the requested location", () => {
    renderAt("/home?filter=red", null);
    expect(screen.getByTestId("location")).toHaveTextContent(
      "/login?next=%2Fhome%3Ffilter%3Dred",
    );
  });

  it("loads the current user for an authenticated session", async () => {
    apiGet.mockResolvedValue({ id: "u1", email: "dev@example.com", username: "dev" });
    renderAt("/home", "tok");

    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith("/api/auth/me");
    });
    expect(await screen.findByText("dev")).toBeInTheDocument();
  });
});
