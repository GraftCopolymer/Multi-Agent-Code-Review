# Dogfood Report: 多 Agent 代码评审平台前端

| Field | Value |
|-------|-------|
| **Date** | 2026-12-21 |
| **App URL** | http://localhost:5173（Vite dev，代理后端 :8000） |
| **Session** | qa-dogfood |
| **Scope** | 全应用：登录、主页、项目（创建/任务历史/发起评审/设置）、评审提交、结果页、diff 抽屉、快速评审、主题切换 |
| **账号** | qa@example.com（开发库直插验证码 + 真实 API 注册） |

## Summary

| Severity | Count |
|----------|-------|
| Critical | 1 |
| High | 5 |
| Medium | 6 |
| Low | 3 |
| 已修复（验收后新增） | 2 |
| **Total** | **17** |

## Issues

### ISSUE-001: 发起评审（项目/快速评审两条路径）按钮点击完全无响应

| Field | Value |
|-------|-------|
| **Severity** | critical |
| **Category** | functional |
| **URL** | /projects/{id}/submit 与 /quick-reviews?new=1 |
| **Repro Video** | N/A（网络请求日志为证，见下） |

**Description**

表单填写完整后点击"开始评审"/"提交评审"：无网络请求（network 面板中无任何 POST 到提交端点）、无页面跳转、无控制台报错、无任何提示。空表单提交同样无任何校验反馈（见 ISSUE-002）。刷新页面后重新输入再提交仍复现（排除 HMR 状态残留）。核心评审流程被完全阻断，只能通过 API 直接建任务。

**Repro Steps**

1. 登录后进入 项目 → 演示项目 → 发起评审 → 选"粘贴片段"并输入代码（或 /quick-reviews?new=1 粘贴片段）。
2. 点击"开始评审"（或"提交评审"）。
3. 观察三处均无反应：网络面板无 POST /api/projects/{id}/reviews；URL 不变；console 无错误。

**Evidence**

- screenshots/09-submit-noop-evidence.png（填写完整后的页面，点击无效果）
- screenshots/10-quick-review.png（快速评审同样无响应）
- 网络请求日志：整个会话仅 POST /api/auth/login 与 POST /api/projects，无任何评审提交请求


### ISSUE-002: 表单空提交无任何校验反馈（静默失败）

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | ux |
| **URL** | /projects/{id}/submit |
| **Repro Video** | N/A |

**Description**

"粘贴片段"为空时点击"开始评审"：页面无错误提示、无字段标红、无 message 提示，页面保持原样。用户无法得知为何提交不成功。两次复现均一致，且与 ISSUE-003 表现为同一模式（点击后无反馈）。

**Repro Steps**

1. 进入 发起评审，不输入任何内容。
2. 点击"开始评审"。
3. 页面无任何变化与提示（见 screenshots/07-submit-empty-validation.png）。


### ISSUE-003: 项目页双重导航 + tab 呈裸链接样式

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | visual |
| **URL** | /projects/{id}（任务历史/发起评审/设置三个子页均有） |
| **Repro Video** | N/A |

**Description**

项目页同时存在两套导航：① 顶栏面包屑（主页 / 项目 / 演示项目 / 评审任务）；② 内容区又一份面包屑（主页 / 项目 / 演示项目）+ 一行蓝色纯文本链接（任务历史 / 发起评审 / 设置）。链接无 Tabs 外观（无下划线指示器/选中态容器），与新用户对"页签"的预期不符，且与顶栏面包屑信息重复、层级混乱。

**Repro Steps**

1. 进入任一项目的 任务历史 / 发起评审 / 设置 子页。
2. 观察顶栏与内容区（见 screenshots/05-project-page.png、06-submit-review.png）。


### ISSUE-004: 结果页"查看 diff"按钮点击不打开抽屉（URL 直达可用）

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | functional |
| **URL** | /reviews/{task_id} |
| **Repro Video** | N/A |

**Description**

点击结果页"查看 diff"按钮：抽屉不出现（无遮罩、无面板）。但直接访问 `/reviews/{task_id}?diff=1` 时抽屉正常打开（dialog "评审 diff（实际输入）"）。DOM 中 Monaco diff editor 已挂载（存在 "Editor content" 文本框）但不可见——按钮点击后的状态更新失效。首次点击触发 diff 组件懒加载，多次点击均无可见效果。

**Repro Steps**

1. 打开任一已完成评审的结果页。
2. 点击"查看 diff"——无抽屉出现。
3. 改为访问 `/reviews/{task_id}?diff=1`——抽屉正常打开（见 screenshots/16-diff-url-param.png）。


### ISSUE-005: 结果页标题与面包屑直接使用原始代码截断 / UUID

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | ux |
| **URL** | /reviews/{task_id} |
| **Repro Video** | N/A |

**Description**

① 页面主标题（heading）直接渲染粘贴片段的原始代码并生硬截断（`import sqlite3 def get_user(user_id): conn = sqlite3.connect("app.db") cur = conn.cursor() cur.execute("SEL`），三行标题全是代码，无文件名/摘要概念；② 顶栏面包屑最后一级为任务 UUID（`主页 / 评审任务 / 01fbba34-b694-44bc-92a9-56cc71292c5f`），不可读；③ 主页任务行摘要同样把整段代码平铺在一行（见 screenshots/11-home-with-task.png）。用户无法快速识别"这是哪次评审"。

**Evidence**

- screenshots/12-result-page.png（标题为代码截断、面包屑为 UUID）
- screenshots/11-home-with-task.png（主页行摘要平铺代码）


### ISSUE-006: 主页默认时间筛选"一周内"导致新用户首屏永远为空态

| Field | Value |
|-------|-------|
| **Severity** | medium |
| **Category** | ux |
| **URL** | / |
| **Repro Video** | N/A |

**Description**

新注册用户第一次进入主页，时间筛选默认"一周内"且无历史数据，首屏即空态"该范围内没有评审任务"。默认值应更接近"全部"或空态直接引导"创建项目 / 发起第一次评审"（当前空态只有"进入项目"链接，点击进入的是空项目列表，引导链路断级）。

**Evidence**

- screenshots/01-home-after-login.png（深色首屏空态）、02-home-light.png（浅色）


### ISSUE-007: 深色主题下筛选标签与空态文字对比度过低

| Field | Value |
|-------|-------|
| **Severity** | medium |
| **Category** | visual |
| **URL** | /（深色主题） |
| **Repro Video** | N/A |

**Description**

默认"跟随系统"进入深色主题：筛选组标签（时间/状态/结果）与空态正文（该范围内没有评审任务 / 调整筛选…）均为极低对比度的深灰文字，几乎不可读（见 screenshots/00-login-initial.png、01-home-after-login.png）。浅色主题下同样偏弱（灰 400 级文字直接放在纸面底色上）。


### ISSUE-008: 发起评审表单"本次策略覆盖（可选）"默认全展开，信息过载

| Field | Value |
|-------|-------|
| **Severity** | medium |
| **Category** | ux |
| **URL** | /projects/{id}/submit |
| **Repro Video** | N/A |

**Description**

标注"（可选）"的策略覆盖区默认展开 4 个 Agent 开关按钮 + 4 个临时提示词输入框，新用户首屏被高阶选项淹没；且开关以"安全 开"文字按钮呈现（蓝色实心=开），与常见 Switch 心智不符，也无法一眼看出"关"长什么样。应默认折叠（点击展开），开关改用 Switch 组件。表单整体也没有分组卡片与次级说明。

**Evidence**

- screenshots/06-submit-review.png（策略覆盖全量平铺）


### ISSUE-009: 主题切换器以三个文字按钮常驻顶栏

| Field | Value |
|-------|-------|
| **Severity** | low |
| **Category** | visual |
| **URL** | 全站顶栏 |
| **Repro Video** | N/A |

**Description**

"浅色 / 深色 / 跟随系统"三个文字按钮横排占顶栏右侧空间，视觉噪音大且与用户习惯（单个主题切换图标）不符。建议收敛为一个图标切换按钮 + 下拉，或收入用户菜单。

**Evidence**

- screenshots/02-home-light.png（右上角三按钮）


### ISSUE-010: 单条数据也渲染完整分页条

| Field | Value |
|-------|-------|
| **Severity** | low |
| **Category** | ux |
| **URL** | / 主页 feed、项目任务历史 |
| **Repro Video** | N/A |

**Description**

只有 1 条数据时仍显示"上一页 / 第 1 / 1 页 · 共 1 条 / 下一页"完整分页条（两端 disabled），占用空间且无信息价值。总数 ≤ 单页容量时应隐藏分页条。

**Evidence**

- screenshots/11-home-with-task.png（底部分页条）


### ISSUE-011: 代码定位面板长行被截断、行距异常

| Field | Value |
|-------|-------|
| **Severity** | medium |
| **Category** | visual |
| **URL** | /reviews/{task_id}（右侧代码定位卡） |
| **Repro Video** | N/A |

**Description**

右侧"代码定位"只读代码面板：长行（如 `cur.execute("SELECT * FROM users WHERE id = " + user_id)`）在容器边界被硬截断，无横向滚动条提示也无可用的换行/展开交互，行内容不可读；同时行号间距不均（部分行之间出现异常空隙），疑似行高/折行渲染错位。对比：diff 抽屉内同一份内容可完整显示（screenshots/16-diff-url-param.png）。

**Evidence**

- screenshots/15-code-panel.png、13-result-bottom.png（截断与间距）

### ISSUE-012: 375px 视口布局完全崩溃

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | visual |
| **URL** | /（及其他所有页） |
| **Repro Video** | N/A |

**Description**

375×812 视口下：任务行文字竖排（每行 1-2 个字）、侧边栏仍占固定宽度把内容挤到不足 200px、顶栏标题"主页"换行截断、筛选按钮溢出屏幕右缘。桌面优先可以接受，但当前窄视口下内容可读性完全丧失，没有任何降级处理（无折叠导航/无横向滚动兜底）。

**Evidence**

- screenshots/28-mobile-375.png


### ISSUE-013: 深色主题下代码定位面板仍为浅色底

| Field | Value |
|-------|-------|
| **Severity** | high |
| **Category** | visual |
| **URL** | /reviews/{task_id}（深色主题） |
| **Repro Video** | N/A |

**Description**

深色主题下结果页右侧"代码定位"代码块保持米黄/浅色底（浅色主题配色），与深色画布形成强烈割裂，视觉极其刺眼；代码高亮配色也未随主题切换。同时长行折行错位在深色下更明显（行号与内容错位、续行缺失）。

**Evidence**

- screenshots/29-result-dark.png（米黄代码块嵌在深色页面中）
- screenshots/30-user-menu.png（同页全景）


### ISSUE-014: 主页与任务库筛选交互模式不一致；"任务详情"为自引用链接

| Field | Value |
|-------|-------|
| **Severity** | low |
| **Category** | ux |
| **URL** | / 与 /tasks |
| **Repro Video** | N/A |

**Description**

① 主页筛选用按钮组（时间/状态/结果三组平铺），任务库用下拉框+独立"搜索"按钮——两个任务列表页交互模式不统一，用户需要重学；② 结果页"任务详情"链接与"查看报告"指向同一路由，点击后页面不变（自引用冗余链接）；③ 用户菜单仅含"登出"一项，无个人设置/账号信息入口（信息架构过简）。

### ISSUE-016: 视口四周 8px 边框（深色下白框）— 已修复

| Field | Value |
|-------|-------|
| **Severity** | high（用户反馈） |
| **Category** | visual |
| **URL** | 全站 |
| **Repro Video** | N/A |

body 保留浏览器默认 `margin: 8px`，无全局 reset；深色下露出 UA 白底形成白框。修复：`src/index.css` 全局 reset + `ThemeProvider` 注入 `--app-bg` 与 `color-scheme`。证据：`31-dark-no-frame.png`（修复后）、计算样式 bodyMargin 0 / bodyBg 随主题。

### ISSUE-017: 深色下次级文字/边框硬编码半透明黑 — 已修复

| Field | Value |
|-------|-------|
| **Severity** | high（用户反馈） |
| **Category** | visual |
| **URL** | 主页/任务库/项目列表/快速评审/执行页 |
| **Repro Video** | N/A |

13 处 `rgba(0,0,0,0.45)` 文字与 `rgba(0,0,0,0.1)` 边框硬编码，深色下不可见。修复：全部 token 化（colorTextSecondary/colorBorderSecondary/colorPrimary）。证据：`32-dark-fixed.png`（修复后标签可读，计算色 rgb(152,162,179)）。
