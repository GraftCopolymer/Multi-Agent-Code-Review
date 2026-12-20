/**
 * 视觉 token（唯一依据：frontend/docs/ui-design.md）。
 * cssVariables 供 AntD 之外的自绘部分使用；antd 部分进 ConfigProvider theme.token。
 */

interface Palette {
  cssVariables: Record<string, string>;
  antd: Record<string, string | number>;
}

export const lightTokens: Palette = {
  cssVariables: {
    "--paper": "#F7F8FA",
    "--panel": "#FFFFFF",
    "--ink": "#1C2430",
    "--ink-2": "#5A6472",
    "--hairline": "#E2E6EB",
    "--cobalt": "#2C4FC4",
    "--cobalt-soft": "#EEF1FB",
    "--green": "#2E7D44",
    "--green-bg": "#EAF3EC",
    "--yellow": "#B7791F",
    "--yellow-bg": "#FBF3E4",
    "--red": "#C0392B",
    "--red-bg": "#FBECEA",
    "--code-bg": "#F0F2F5",
  },
  antd: {
    colorPrimary: "#2C4FC4",
    colorInfo: "#2C4FC4",
    colorBgLayout: "#F7F8FA",
    colorText: "#1C2430",
    colorTextSecondary: "#5A6472",
    colorBorder: "#E2E6EB",
    colorBorderSecondary: "#E2E6EB",
    borderRadius: 6,
    fontFamily:
      '-apple-system, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif',
  },
};

export const darkTokens: Palette = {
  cssVariables: {
    "--canvas": "#14181F",
    "--panel": "#1B222C",
    "--ink": "#E3E7EE",
    "--ink-2": "#98A2B3",
    "--hairline": "#2A323E",
    "--cobalt": "#7C93F0",
    "--cobalt-soft": "#232C44",
    "--green": "#6FC28B",
    "--green-bg": "#1D2B23",
    "--yellow": "#E0B35C",
    "--yellow-bg": "#2B2519",
    "--red": "#E57368",
    "--red-bg": "#2E1F1E",
    "--code-bg": "#10141A",
  },
  antd: {
    colorPrimary: "#7C93F0",
    colorInfo: "#7C93F0",
    colorBgLayout: "#14181F",
    colorText: "#E3E7EE",
    colorTextSecondary: "#98A2B3",
    colorBorder: "#2A323E",
    colorBorderSecondary: "#2A323E",
    borderRadius: 6,
    fontFamily:
      '-apple-system, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif',
  },
};

/** 判定三色（亮/暗都取语义色，印章与徽标用） */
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
