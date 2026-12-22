/** Mint/Teal dashboard palette shared by CSS and AntD. */
import type { ThemeConfig } from "antd";

/** 代码 / SHA / 行号专用等宽栈。 */
export const monoFontStack =
  '"JetBrains Mono", "SF Mono", "Cascadia Mono", Consolas, monospace';

const fontStack =
  '"Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif';

const lightVariables = {
  "--canvas": "#F2F7F5",
  "--panel": "#FFFFFF",
  "--sidebar": "#E8F3EE",
  "--ink": "#203C35",
  "--ink-2": "#586D65",
  "--brand": "#117563",
  "--brand-hover": "#116C5C",
  "--brand-contrast": "#FFFFFF",
  "--brand-soft": "#DDF1E9",
  "--brand-border": "#B6DCD0",
  "--border": "#DCE7E1",
  "--border-control": "#B7CAC0",
  "--hero": "#FBF8F1",
  "--hero-border": "#E9E2D6",
  "--card-mint": "#E3F3EB",
  "--card-peach": "#FBEADF",
  "--card-lavender": "#EEEAF7",
  "--shadow-card": "0 4px 24px rgba(32, 60, 53, 0.05)",
  "--shadow-elevated": "0 16px 48px rgba(32, 60, 53, 0.10)",
  "--green": "#2E7D44",
  "--green-bg": "#EAF3EC",
  "--yellow": "#B7791F",
  "--yellow-bg": "#FBF3E4",
  "--red": "#C0392B",
  "--red-bg": "#FBECEA",
  "--code-bg": "#EBF1EE",
  "--code-text": "#203C35",
  "--code-line": "#7B8D84",
  "--hover-tint": "rgba(32, 60, 53, 0.05)",
};

const darkVariables: typeof lightVariables = {
  "--canvas": "#14231F",
  "--panel": "#1D302A",
  "--sidebar": "#182A24",
  "--ink": "#E4EFE9",
  "--ink-2": "#A2B9AF",
  "--brand": "#79D4BB",
  "--brand-hover": "#94E1CB",
  "--brand-contrast": "#14231F",
  "--brand-soft": "#25483C",
  "--brand-border": "#386655",
  "--border": "#344C42",
  "--border-control": "#546F63",
  "--hero": "#30382D",
  "--hero-border": "#485040",
  "--card-mint": "#27483B",
  "--card-peach": "#49382E",
  "--card-lavender": "#39354A",
  "--shadow-card": "0 4px 24px rgba(0, 0, 0, 0.16)",
  "--shadow-elevated": "0 16px 48px rgba(0, 0, 0, 0.25)",
  "--green": "#6FC28B",
  "--green-bg": "#1D2B23",
  "--yellow": "#E0B35C",
  "--yellow-bg": "#2B2519",
  "--red": "#E57368",
  "--red-bg": "#2E1F1E",
  "--code-bg": "#101D19",
  "--code-text": "#C8D9D0",
  "--code-line": "#819A8D",
  "--hover-tint": "rgba(228, 239, 233, 0.07)",
};

function palette(variables: typeof lightVariables) {
  const antd: NonNullable<ThemeConfig["token"]> = {
    colorPrimary: variables["--brand"],
    colorPrimaryHover: variables["--brand-hover"],
    colorPrimaryBg: variables["--brand-soft"],
    colorInfo: variables["--brand"],
    colorLink: variables["--brand"],
    colorLinkHover: variables["--brand-hover"],
    colorSuccess: variables["--green"],
    colorWarning: variables["--yellow"],
    colorError: variables["--red"],
    colorBgLayout: variables["--canvas"],
    colorBgContainer: variables["--panel"],
    colorBgElevated: variables["--panel"],
    colorTextLightSolid: variables["--brand-contrast"],
    colorText: variables["--ink"],
    colorTextSecondary: variables["--ink-2"],
    colorBorder: variables["--border-control"],
    colorBorderSecondary: variables["--border"],
    boxShadowSecondary: variables["--shadow-elevated"],
    borderRadius: 10,
    fontFamily: fontStack,
  };
  return {
    cssVariables: {
      ...variables,
      "--font-sans": fontStack,
      "--font-mono": monoFontStack,
      // Compatibility with reports and existing shared styles.
      "--app-bg": variables["--canvas"],
      "--paper": variables["--canvas"],
      "--hairline": variables["--border"],
      "--cobalt": variables["--brand"],
      "--cobalt-soft": variables["--brand-soft"],
    },
    antd,
  };
}

export const lightTokens = palette(lightVariables);
export const darkTokens = palette(darkVariables);

/** 判定三色（亮/暗都取语义色，印章与徽标用）。 */
export const verdictStyles = {
  light: {
    green: { color: "#2E7D44", background: "#EAF3EC", border: "#BFDCC8" },
    yellow: { color: "#B7791F", background: "#FBF3E4", border: "#E7D3A8" },
    red: { color: "#C0392B", background: "#FBECEA", border: "#EFC4BF" },
  },
  dark: {
    green: { color: "#6FC28B", background: "#1D2B23", border: "#2E4A3A" },
    yellow: { color: "#E0B35C", background: "#2B2519", border: "#4A3F22" },
    red: { color: "#E57368", background: "#2E1F1E", border: "#54302D" },
  },
} as const;

function accent(variables: typeof lightVariables) {
  return {
    color: variables["--brand"],
    background: variables["--brand-soft"],
    border: variables["--brand-border"],
  };
}

/** 交互态三件套（进行中徽标 / 进度条 / 链接强调底色）。 */
export const accentStyles = {
  light: accent(lightVariables),
  dark: accent(darkVariables),
} as const;
