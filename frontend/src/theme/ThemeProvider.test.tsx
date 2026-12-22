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

  it("follows system by default and applies the light Mint/Teal palette", () => {
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("theme").textContent).toBe("system");
    expect(screen.getByTestId("resolved").textContent).toBe("light");
    expect(cssVar("--canvas")).toBe("#F2F7F5");
    expect(cssVar("--paper")).toBe("#F2F7F5");
    expect(cssVar("--panel")).toBe("#FFFFFF");
    expect(cssVar("--sidebar")).toBe("#E8F3EE");
    expect(cssVar("--ink")).toBe("#203C35");
    expect(cssVar("--ink-2")).toBe("#586D65");
    expect(cssVar("--brand")).toBe("#117563");
    expect(cssVar("--brand-soft")).toBe("#DDF1E9");
    expect(cssVar("--cobalt")).toBe("#117563");
    expect(cssVar("--cobalt-soft")).toBe("#DDF1E9");
    expect(cssVar("--border")).toBe("#DCE7E1");
    expect(cssVar("--hero")).toBe("#FBF8F1");
    expect(cssVar("--card-mint")).toBe("#E3F3EB");
    expect(cssVar("--card-peach")).toBe("#FBEADF");
    expect(cssVar("--card-lavender")).toBe("#EEEAF7");
    expect(cssVar("--shadow-card")).toBe("0 4px 24px rgba(32, 60, 53, 0.05)");
    expect(cssVar("--app-bg")).toBe("#F2F7F5");
    expect(screen.getByTestId("container").textContent).toBe("#FFFFFF");
    expect(screen.getByTestId("layout").textContent).toBe("#F2F7F5");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.style.colorScheme).toBe("light");
  });

  it("persists explicit theme and maps AntD containers to dark panels", () => {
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
    expect(cssVar("--canvas")).toBe("#14231F");
    expect(cssVar("--paper")).toBe("#14231F");
    expect(cssVar("--panel")).toBe("#1D302A");
    expect(cssVar("--sidebar")).toBe("#182A24");
    expect(cssVar("--ink")).toBe("#E4EFE9");
    expect(cssVar("--ink-2")).toBe("#A2B9AF");
    expect(cssVar("--brand")).toBe("#79D4BB");
    expect(cssVar("--brand-soft")).toBe("#25483C");
    expect(cssVar("--cobalt")).toBe("#79D4BB");
    expect(cssVar("--cobalt-soft")).toBe("#25483C");
    expect(cssVar("--border")).toBe("#344C42");
    expect(cssVar("--hero")).toBe("#30382D");
    expect(cssVar("--card-mint")).toBe("#27483B");
    expect(cssVar("--card-peach")).toBe("#49382E");
    expect(cssVar("--card-lavender")).toBe("#39354A");
    expect(cssVar("--shadow-card")).toBe("0 4px 24px rgba(0, 0, 0, 0.16)");
    expect(cssVar("--app-bg")).toBe("#14231F");
    expect(screen.getByTestId("container").textContent).toBe("#1D302A");
    expect(screen.getByTestId("layout").textContent).toBe("#14231F");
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
    expect(cssVar("--canvas")).toBe("#F2F7F5");
    expect(cssVar("--panel")).toBe("#FFFFFF");
    expect(cssVar("--hero")).toBe("#FBF8F1");
    expect(cssVar("--code-line")).toBe("#7B8D84");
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
    expect(cssVar("--brand")).toBe("#117563");
  });
});
