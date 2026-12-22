import {
  DesktopOutlined,
  FileDoneOutlined,
  HomeOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  ProjectOutlined,
  SunOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Avatar, Button, Dropdown, Layout, Menu } from "antd";
import { useState } from "react";
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { apiGet, apiPost, setToken } from "../api/client";
import { taskDisplayTitle } from "../features/reviews/taskDisplay";
import { useSession } from "./auth";
import { useTheme } from "../theme/context";

const MENU_ITEMS = [
  { key: "/home", icon: <HomeOutlined />, label: "主页" },
  { key: "/projects", icon: <ProjectOutlined />, label: "项目" },
  { key: "/tasks", icon: <FileDoneOutlined />, label: "评审任务" },
  { key: "/quick-reviews", icon: <ThunderboltOutlined />, label: "快速评审" },
];

const CRUMB_LABELS: Record<string, string> = {
  projects: "项目",
  tasks: "评审任务",
  "quick-reviews": "快速评审",
  settings: "设置",
  new: "发起评审",
  general: "评审配置",
  repository: "代码仓库",
  rules: "团队规范",
  members: "成员与邀请",
  schedules: "定时计划",
  webhooks: "Webhook",
  reviews: "评审任务",
  execution: "执行进度",
};

/** 面包屑逐级链接：路径前缀必须命中真实路由；评审任务库在 /tasks 而非 /reviews */
function crumbHref(prefix: string[]): string {
  if (prefix[0] === "reviews") return "/tasks";
  return `/${prefix.join("/")}`;
}

export function AppShell({ children }: { children?: React.ReactNode }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { theme, setTheme } = useTheme();
  const { user: me } = useSession();
  const queryClient = useQueryClient();
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(
    localStorage.getItem("review.sidebar") === "collapsed",
  );

  const projectId = location.pathname.match(/^\/projects\/([^/]+)/)?.[1];
  const { data: project } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => apiGet<{ name: string }>(`/api/projects/${projectId}`),
    enabled: Boolean(projectId),
    retry: false,
  });

  // 评审页面包屑：用任务显示名替换 UUID（与结果页共享查询缓存）
  const reviewId = location.pathname.match(/^\/reviews\/([^/]+)/)?.[1];
  const { data: reviewTask } = useQuery({
    queryKey: ["review-task", reviewId],
    queryFn: () =>
      apiGet<import("../api/types").TaskDetailOut>(`/api/reviews/${reviewId}`),
    enabled: Boolean(reviewId),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  function toggleCollapsed() {
    const next = collapsed ? "expanded" : "collapsed";
    localStorage.setItem("review.sidebar", next);
    setCollapsed(!collapsed);
  }

  async function logout() {
    try {
      await apiPost("/api/auth/logout");
    } catch {
      // 令牌已在本地清除，登出接口失败不阻断
    }
    setToken(null);
    queryClient.clear();
    navigate("/login");
  }

  const segments = location.pathname
    .split("/")
    .filter(Boolean)
    .map((segment, index) => {
      if (index === 1 && projectId === segment)
        return project?.name ?? "项目详情";
      if (index === 1 && reviewId === segment)
        return reviewTask ? taskDisplayTitle(reviewTask) : "评审报告";
      return CRUMB_LABELS[segment] ?? decodeURIComponent(segment);
    });
  const parts = location.pathname.split("/").filter(Boolean);
  const crumbs: { label: string; to?: string }[] =
    location.pathname === "/home" || location.pathname === "/"
      ? [{ label: "主页" }]
      : [
          { label: "主页", to: "/home" },
          ...segments.map((label, index) => ({
            label,
            to:
              index === segments.length - 1
                ? undefined
                : crumbHref(parts.slice(0, index + 1)),
          })),
        ];

  return (
    <Layout className="shell" hasSider>
      <Layout.Sider
        className="shell-sidebar"
        classNames={{ body: "shell-sidebar-body" }}
        collapsible
        collapsed={collapsed}
        trigger={null}
        theme="light"
        width={232}
        collapsedWidth={56}
        breakpoint="lg"
        onBreakpoint={(broken) => setCollapsed(broken)}
      >
        <div
          className={`shell-brand${collapsed ? " shell-brand--collapsed" : ""}`}
        >
          {!collapsed && (
            <span className="shell-brand-label">
              <img src="/favicon.svg" alt="" width={30} height={30} />
              评审台
            </span>
          )}
          <Button
            className="shell-sidebar-toggle"
            type="text"
            aria-label="折叠侧边栏"
            aria-expanded={!collapsed}
            aria-controls="shell-navigation"
            icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={toggleCollapsed}
          />
        </div>
        <Menu
          id="shell-navigation"
          className="shell-nav"
          mode="inline"
          inlineCollapsed={collapsed}
          selectedKeys={[
            MENU_ITEMS.find(
              (item) =>
                location.pathname === item.key ||
                location.pathname.startsWith(`${item.key}/`),
            )?.key ?? "/tasks",
          ]}
          items={MENU_ITEMS.map((item) => ({
            key: item.key,
            icon: item.icon,
            label: (
              <NavLink
                to={item.key}
                className={({ isActive }) => (isActive ? "active" : "")}
              >
                {item.label}
              </NavLink>
            ),
            onClick: () => navigate(item.key),
          }))}
        />
        <div
          className={`shell-user${collapsed ? " shell-user--collapsed" : ""}`}
        >
          <Avatar
            className="shell-avatar"
            size="small"
            icon={<UserOutlined />}
            aria-hidden="true"
          />
          {!collapsed && (
            <span className="shell-user-name">{me?.username}</span>
          )}
        </div>
      </Layout.Sider>
      <Layout className="shell-main">
        <Layout.Header className="shell-header">
          <div className="shell-crumbs">
            {crumbs.map((crumb, index) => {
              const isLast = index === crumbs.length - 1;
              return (
                <span className="shell-crumb" key={`${crumb.label}-${index}`}>
                  {index > 0 && (
                    <span
                      className="shell-crumb-divider"
                      aria-hidden="true"
                    >
                      /
                    </span>
                  )}
                  {crumb.to && !isLast ? (
                    <Link to={crumb.to} className="shell-crumb-link">
                      {crumb.label}
                    </Link>
                  ) : (
                    <span
                      className="shell-crumb-current"
                      aria-current="page"
                    >
                      {crumb.label}
                    </span>
                  )}
                </span>
              );
            })}
          </div>
          <div className="shell-actions">
            <ThemeSwitcher theme={theme} setTheme={setTheme} />
            <Dropdown
              trigger={["click"]}
              open={userMenuOpen}
              onOpenChange={setUserMenuOpen}
              menu={{
                items: [
                  {
                    key: "logout",
                    label: "登出",
                    onClick: () => void logout(),
                  },
                ],
              }}
            >
              <button
                className="shell-user-trigger"
                type="button"
                aria-haspopup="menu"
                aria-expanded={userMenuOpen}
                aria-label={me?.username || "用户菜单"}
              >
                <Avatar
                  className="shell-avatar"
                  size="small"
                  icon={<UserOutlined />}
                  aria-hidden="true"
                />
                <span className="shell-user-name">{me?.username}</span>
              </button>
            </Dropdown>
          </div>
        </Layout.Header>
        <Layout.Content className="shell-content">
          <Outlet />
          {children}
        </Layout.Content>
      </Layout>
    </Layout>
  );
}

function ThemeSwitcher({
  theme,
  setTheme,
}: {
  theme: string;
  setTheme: (t: "light" | "dark" | "system") => void;
}) {
  const LABELS = { light: "浅色", dark: "深色", system: "跟随系统" } as const;
  const icons = {
    light: <SunOutlined />,
    dark: <MoonOutlined />,
    system: <DesktopOutlined />,
  };
  return (
    <Dropdown
      trigger={["click"]}
      menu={{
        items: (Object.keys(LABELS) as (keyof typeof LABELS)[]).map(
          (value) => ({
            key: value,
            icon: icons[value],
            label: LABELS[value],
          }),
        ),
        selectable: true,
        selectedKeys: [theme],
        onClick: ({ key }) => setTheme(key as "light" | "dark" | "system"),
      }}
    >
      <Button size="small" icon={icons[theme as keyof typeof icons]}>
        {LABELS[theme as keyof typeof LABELS]}
      </Button>
    </Dropdown>
  );
}
