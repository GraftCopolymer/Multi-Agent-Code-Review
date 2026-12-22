import { act, render, screen } from "@testing-library/react";
import { theme as antdTheme } from "antd";
import { beforeEach, describe, expect, it } from "vitest";
import { ThemeProvider } from "./ThemeProvider";
import { useTheme } from "./context";

function Probe() {
  const { theme, resolved, setTheme } = useTheme();
  const { token } = antdTheme.useToken();
  return (
    <div>
      <span data-testid="theme">{theme}</span>
      <span data-testid="resolved">{resolved}</span>
      <span data-testid="container">{token.colorBgContainer}</span>
      <span data-testid="layout">{token.colorBgLayout}</span>
      <button onClick={() => setTheme("dark")}>dark</button>
      <button onClick={() => setTheme("light")}>light</button>
      <button onClick={() => setTheme("system")}>system</button>
    </div>
  );
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
}

describe("ThemeProvider", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("follows system by default and applies the light slate palette", () => {
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("theme").textContent).toBe("system");
    expect(screen.getByTestId("resolved").textContent).toBe("light");
    expect(cssVar("--canvas")).toBe("#F1F5F9");
    expect(cssVar("--panel")).toBe("#FFFFFF");
    expect(cssVar("--sidebar")).toBe("#F8FAFC");
    expect(cssVar("--ink")).toBe("#0F172A");
    expect(cssVar("--ink-2")).toBe("#475569");
    expect(cssVar("--brand")).toBe("#15803D");
    expect(cssVar("--brand-soft")).toBe("#E5F4EB");
    expect(cssVar("--border")).toBe("#E2E8F0");
    expect(cssVar("--hero")).toBe("#F8FAFC");
    expect(cssVar("--shadow-card")).toBe(
      "0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 16px rgba(15, 23, 42, 0.05)",
    );
    expect(screen.getByTestId("container").textContent).toBe("#FFFFFF");
    expect(screen.getByTestId("layout").textContent).toBe("#F1F5F9");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.style.colorScheme).toBe("light");
  });

  it("persists explicit theme and maps AntD containers to dark IDE panels", () => {
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    act(() => {
      screen.getByText("dark").click();
    });
    expect(screen.getByTestId("resolved").textContent).toBe("dark");
    expect(localStorage.getItem("review.theme")).toBe("dark");
    expect(cssVar("--canvas")).toBe("#0F172A");
    expect(cssVar("--panel")).toBe("#1B2336");
    expect(cssVar("--sidebar")).toBe("#111B2E");
    expect(cssVar("--ink")).toBe("#F8FAFC");
    expect(cssVar("--ink-2")).toBe("#94A3B8");
    expect(cssVar("--brand")).toBe("#22C55E");
    expect(cssVar("--brand-soft")).toBe("#1A2E24");
    expect(cssVar("--border")).toBe("#263048");
    expect(cssVar("--hero")).toBe("#16203A");
    expect(cssVar("--shadow-card")).toBe("0 1px 2px rgba(0, 0, 0, 0.24)");
    expect(screen.getByTestId("container").textContent).toBe("#1B2336");
    expect(screen.getByTestId("layout").textContent).toBe("#0F172A");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.style.colorScheme).toBe("dark");
  });

  it("restores persisted theme on mount", () => {
    localStorage.setItem("review.theme", "dark");
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("theme").textContent).toBe("dark");
    expect(screen.getByTestId("resolved").textContent).toBe("dark");
  });

  it("replaces dark surface variables when switching back to light", () => {
    localStorage.setItem("review.theme", "dark");
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    act(() => {
      screen.getByText("light").click();
    });
    expect(localStorage.getItem("review.theme")).toBe("light");
    expect(cssVar("--canvas")).toBe("#F1F5F9");
    expect(cssVar("--panel")).toBe("#FFFFFF");
    expect(cssVar("--hero")).toBe("#F8FAFC");
    expect(cssVar("--code-line")).toBe("#94A3B8");
    expect(screen.getByTestId("container").textContent).toBe("#FFFFFF");
  });

  it("persists system mode and resolves the current system palette", () => {
    localStorage.setItem("review.theme", "dark");
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    act(() => {
      screen.getByText("system").click();
    });
    expect(localStorage.getItem("review.theme")).toBe("system");
    expect(screen.getByTestId("resolved").textContent).toBe("light");
    expect(cssVar("--brand")).toBe("#15803D");
  });
});
