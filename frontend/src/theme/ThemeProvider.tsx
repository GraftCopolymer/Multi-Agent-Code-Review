import { theme as antdTheme, ConfigProvider } from "antd";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ThemeContext, type ResolvedTheme, type ThemeMode } from "./context";
import { darkTokens, lightTokens } from "./tokens";

const THEME_KEY = "review.theme";

function readPersisted(): ThemeMode {
  const stored = localStorage.getItem(THEME_KEY);
  return stored === "light" || stored === "dark" || stored === "system"
    ? stored
    : "system";
}

function systemTheme(): ResolvedTheme {
  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function applyVariables(resolved: ResolvedTheme): void {
  const tokens = resolved === "dark" ? darkTokens : lightTokens;
  const root = document.documentElement;
  for (const [name, value] of Object.entries(tokens.cssVariables)) {
    root.style.setProperty(name, value);
  }
  // 画布底色贯通到 body（防止视口边缘/回弹露出 UA 白底），并让 UA 组件
  // （滚动条、表单控件）随主题渲染
  root.style.setProperty("--app-bg", String(tokens.antd.colorBgLayout));
  root.style.colorScheme = resolved;
  root.dataset.theme = resolved;
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(readPersisted);
  const [systemDark, setSystemDark] = useState(systemTheme);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = (event: MediaQueryListEvent) => {
      setSystemDark(event.matches ? "dark" : "light");
    };
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);

  const resolved: ResolvedTheme = mode === "system" ? systemDark : mode;

  useEffect(() => {
    applyVariables(resolved);
  }, [resolved]);

  const value = useMemo(
    () => ({
      theme: mode,
      resolved,
      setTheme(next: ThemeMode) {
        localStorage.setItem(THEME_KEY, next);
        setMode(next);
      },
    }),
    [mode, resolved],
  );

  const tokens = resolved === "dark" ? darkTokens.antd : lightTokens.antd;

  return (
    <ThemeContext.Provider value={value}>
      <ConfigProvider
        button={{ autoInsertSpace: false }}
        theme={{
          algorithm:
            resolved === "dark" ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
          token: tokens,
        }}
      >
        {children}
      </ConfigProvider>
    </ThemeContext.Provider>
  );
}
