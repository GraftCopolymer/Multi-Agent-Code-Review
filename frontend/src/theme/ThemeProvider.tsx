import { theme as antdTheme, App as AntdApp, ConfigProvider } from "antd";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ThemeContext, type ResolvedTheme, type ThemeMode } from "./context";
import { darkTokens, lightTokens } from "./tokens";

const THEME_KEY = "review.theme";
const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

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
  // 同步滚动条、表单控件等浏览器原生 UI。
  root.style.colorScheme = resolved;
  root.dataset.theme = resolved;
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(readPersisted);
  const [systemDark, setSystemDark] = useState(systemTheme);
  const [reduceMotion, setReduceMotion] = useState(
    () => window.matchMedia(REDUCED_MOTION).matches,
  );

  useEffect(() => {
    const media = window.matchMedia(REDUCED_MOTION);
    const listener = (event: MediaQueryListEvent) =>
      setReduceMotion(event.matches);
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);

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

  const { antd: tokens, cssVariables: vars } =
    resolved === "dark" ? darkTokens : lightTokens;

  return (
    <ThemeContext.Provider value={value}>
      <ConfigProvider
        button={{ autoInsertSpace: false }}
        theme={{
          algorithm:
            resolved === "dark"
              ? antdTheme.darkAlgorithm
              : antdTheme.defaultAlgorithm,
          token: { ...tokens, motion: !reduceMotion },
          // 圆角三档：交互件 8 / 面板 12 / 浮层 16（IDE 利落感）
          components: {
            Card: { borderRadiusLG: 12 },
            Table: { borderRadiusLG: 12 },
            Modal: { borderRadiusLG: 16 },
            Drawer: { borderRadiusLG: 16 },
            Menu: {
              itemSelectedBg: vars["--brand-soft"],
              itemSelectedColor: vars["--brand"],
              itemHoverBg: vars["--hover-tint"],
              itemBorderRadius: 8,
              itemHeight: 40,
              itemMarginInline: 8,
              collapsedWidth: 56,
              collapsedIconSize: 18,
            },
          },
        }}
      >
        {/* antd App：全局 message/Modal 上下文（App.useApp） */}
        <AntdApp>{children}</AntdApp>
      </ConfigProvider>
    </ThemeContext.Provider>
  );
}
