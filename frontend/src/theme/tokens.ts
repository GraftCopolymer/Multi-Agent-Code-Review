/**
 * 视觉 token（唯一依据：frontend/docs/ui-design.md §11 开发者 IDE 双主题）。
 * 浅色 = 冷 slate 孪生；深色 = 深夜蓝 IDE（技能库对"代码评审工具"的验证匹配）。
 * cssVariables 供 AntD 之外的自绘部分使用；antd 部分进 ConfigProvider theme.token。
 */

/** 正文：IBM Plex Sans + 中文系统栈（index.html 加载 webfont，失败回落系统） */
const fontStack =
  '"IBM Plex Sans", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif';

/** 标题/数据：JetBrains Mono（拉丁）→ Plex/中文栈（汉字回落） */
export const headingFontStack =
  '"JetBrains Mono", "IBM Plex Sans", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif';

/** 代码 / SHA / 行号专用等宽栈（只用于代码内容，禁止作数据标签） */
export const monoFontStack =
  '"JetBrains Mono", "SF Mono", "Cascadia Mono", Consolas, monospace';

export const lightTokens = {
  cssVariables: {
    "--canvas": "#F1F5F9",
    "--panel": "#FFFFFF",
    "--sidebar": "#F8FAFC",
    "--ink": "#0F172A",
    "--ink-2": "#475569",
    "--border": "#E2E8F0",
    "--border-control": "#CBD5E1",
    "--brand": "#15803D",
    "--brand-hover": "#166534",
    "--brand-contrast": "#FFFFFF",
    "--brand-soft": "#E5F4EB",
    "--brand-border": "#B9D8C4",
    "--hero": "#F8FAFC",
    "--hero-border": "#E2E8F0",
    "--shadow-card":
      "0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 16px rgba(15, 23, 42, 0.05)",
    "--shadow-elevated": "0 12px 40px rgba(15, 23, 42, 0.14)",
    "--green": "#2E7D44",
    "--green-bg": "#E7F3EB",
    "--yellow": "#B7791F",
    "--yellow-bg": "#FBF3E4",
    "--red": "#C0392B",
    "--red-bg": "#FBECEA",
    "--code-bg": "#EEF2F7",
    "--code-text": "#0F172A",
    "--code-line": "#94A3B8",
    "--hover-tint": "rgba(15, 23, 42, 0.04)",
  },
  antd: {
    colorPrimary: "#15803D",
    colorPrimaryHover: "#166534",
    colorPrimaryBg: "#E5F4EB",
    colorInfo: "#15803D",
    colorLink: "#15803D",
    colorLinkHover: "#166534",
    // 语义色 = 判定三色（"颜色即结论"，禁用 AntD 默认红绿）
    colorSuccess: "#2E7D44",
    colorWarning: "#B7791F",
    colorError: "#C0392B",
    colorBgLayout: "#F1F5F9",
    colorBgContainer: "#FFFFFF",
    colorBgElevated: "#FFFFFF",
    colorText: "#0F172A",
    colorTextSecondary: "#475569",
    colorBorder: "#CBD5E1",
    colorBorderSecondary: "#E2E8F0",
    boxShadowSecondary: "0 12px 40px rgba(15, 23, 42, 0.14)",
    borderRadius: 8,
    fontFamily: fontStack,
  },
};

export const darkTokens = {
  cssVariables: {
    "--canvas": "#0F172A",
    "--panel": "#1B2336",
    "--sidebar": "#111B2E",
    "--ink": "#F8FAFC",
    "--ink-2": "#94A3B8",
    "--border": "#263048",
    "--border-control": "#3B4A63",
    "--brand": "#22C55E",
    "--brand-hover": "#4ADE80",
    "--brand-contrast": "#0F172A",
    "--brand-soft": "#1A2E24",
    "--brand-border": "#2E5C43",
    "--hero": "#16203A",
    "--hero-border": "#263048",
    "--shadow-card": "0 1px 2px rgba(0, 0, 0, 0.24)",
    "--shadow-elevated": "0 12px 40px rgba(0, 0, 0, 0.4)",
    "--green": "#4ADE80",
    "--green-bg": "#12291D",
    "--yellow": "#FBBF24",
    "--yellow-bg": "#2B2519",
    "--red": "#F87171",
    "--red-bg": "#2E1F1E",
    "--code-bg": "#0B1220",
    "--code-text": "#C9D6E3",
    "--code-line": "#5B6B85",
    "--hover-tint": "rgba(248, 250, 252, 0.05)",
  },
  antd: {
    colorPrimary: "#22C55E",
    colorPrimaryHover: "#4ADE80",
    colorPrimaryBg: "#1A2E24",
    colorInfo: "#22C55E",
    colorLink: "#22C55E",
    colorLinkHover: "#4ADE80",
    colorSuccess: "#4ADE80",
    colorWarning: "#FBBF24",
    colorError: "#F87171",
    colorBgLayout: "#0F172A",
    colorBgContainer: "#1B2336",
    colorBgElevated: "#1E2A44",
    // IDE 惯例：品牌绿底 + 深墨字（白字在 #22C55E 上对比度不足）
    colorTextLightSolid: "#0F172A",
    colorText: "#F8FAFC",
    colorTextSecondary: "#94A3B8",
    colorBorder: "#3B4A63",
    colorBorderSecondary: "#263048",
    boxShadowSecondary: "0 12px 40px rgba(0, 0, 0, 0.4)",
    borderRadius: 8,
    fontFamily: fontStack,
  },
};

/** 判定三色（亮/暗都取语义色，印章与徽标用） */
export const verdictStyles = {
  light: {
    green: { color: "#2E7D44", background: "#E7F3EB", border: "#B9D8C4" },
    yellow: { color: "#B7791F", background: "#FBF3E4", border: "#E7D3A8" },
    red: { color: "#C0392B", background: "#FBECEA", border: "#EFC4BF" },
  },
  dark: {
    green: { color: "#4ADE80", background: "#12291D", border: "#1F4632" },
    yellow: { color: "#FBBF24", background: "#2B2519", border: "#4A3F22" },
    red: { color: "#F87171", background: "#2E1F1E", border: "#54302D" },
  },
} as const;

/** 交互态三件套（进行中徽标 / 进度条 / 链接强调底色），取品牌绿系 */
export const accentStyles = {
  light: { color: "#15803D", background: "#E5F4EB", border: "#B9D8C4" },
  dark: { color: "#22C55E", background: "#1A2E24", border: "#2E5C43" },
} as const;
