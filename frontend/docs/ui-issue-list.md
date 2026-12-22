# 前端 UI/UX 问题清单

> 来源：2026-12-21 dogfood 探索性验收（agent-browser 实机遍历，账号 qa@example.com）。
> 逐条截图与复现步骤见 [`ui-audit/report.md`](./ui-audit/report.md)，截图在 [`ui-audit/screenshots/`](./ui-audit/screenshots/)。
> **⚠ 2026-12-22 复测勘误（I-01/I-02/I-04）**：三个"死按钮"问题经严格 fresh-ref 复测与单元测试（`NewReviewForm.test.tsx` 的提交/校验/导航用例、`QuickReviewPage.test.tsx` 防重复提交用例）证实为 **自动化工具假象**——CDP `fill/type` 与 React 受控组件的值同步存在缺陷（DOM 值更新但 onChange 未触发），且 DOM 重渲染后先前捕获的元素 ref 失效导致点击落空。真实用户交互不受影响：空提交有校验反馈、填写后提交正常发起请求并跳转、diff 抽屉点击可正常打开（也可 `?diff=1` 直达）。原记录保留供方法论复盘，重构计划相应调整（见 ui-refactor-plan.md P0 结论）。

> 修复优先级与整体方案见 [`ui-refactor-plan.md`](./ui-refactor-plan.md)。

## 汇总

| 严重度 | 数量 | 编号 |
| --- | --- | --- |
| Critical | 1 | I-01 |
| High | 5 | I-02, I-03, I-04, I-08, I-09 |
| Medium | 6 | I-05, I-06, I-07, I-10, I-11, I-12 |
| Low | 3 | I-13, I-14, I-15 |
| 已修复（验收后新增） | 2 | I-16, I-17（2026-12-21 当轮修复，见下） |
| 重构计划已修复 | 10 | I-03/05/06/07/08/09/10/11/13/14/15 按 P1–P3 修复（2026-12-22，feat/ui-refactor） |

## Critical

### I-01 发起评审提交按钮完全无响应（两条路径均复现）

- **现象**：项目"发起评审"与快速评审的提交按钮，表单填写完整后点击无任何反应——无网络请求、无跳转、无 console 报错；刷新后重新输入仍复现。核心评审流程被完全阻断（dogfood 会话中仅能靠 API 直建任务推进后续页面测试）。
- **关联**：空表单点击同样无校验反馈（I-02），疑似同一 handler 静默失败。
- **证据**：`ui-audit/screenshots/09-submit-noop-evidence.png`、`10-quick-review.png`；network 日志全session 无评审提交 POST。
- **定位线索**：`src/features/projects/NewReviewForm.tsx`、`src/features/quick/QuickReviewPage.tsx`、`src/api/client.ts`（apiPost 提交链路）。

## High

### I-02 空表单提交无任何校验反馈（静默失败）

- **现象**："粘贴片段"为空时点击"开始评审"，无字段标红、无 message、无提示，页面原样。用户不知道哪里错了。
- **证据**：`ui-audit/screenshots/07-submit-empty-validation.png`（点击后 0 反馈）。

### I-03 项目页双重导航 + tab 呈裸链接样式 ✅ 已修复（P1：内容区改 AntD Tabs，仅保留顶栏面包屑）

- **现象**：项目页（任务历史/发起评审/设置/设置六个子页）同时渲染 ① 顶栏面包屑、② 内容区又一份面包屑、③ 以蓝色纯文本链接呈现的子页导航（无 Tabs 选中态），设置区还有第 4 行子导航。信息重复、层级混乱。
- **证据**：`ui-audit/screenshots/05-project-page.png`、`20-rules.png`（四层导航堆叠最明显）。
- **定位线索**：`src/app/AppShell.tsx`（顶栏面包屑）与 `src/features/projects/ProjectPage.tsx`（内容区导航）。

### I-04 结果页"查看 diff"按钮点击不打开抽屉（URL 直达可用）

- **现象**：点击后抽屉不出现（DOM 中已挂载 Monaco diff editor 但不可见）；直接访问 `?diff=1` 抽屉正常打开。首次点击触发懒加载，之后多次点击仍无可见效果。
- **证据**：`ui-audit/screenshots/14-diff-drawer.png`（点击后无变化）vs `16-diff-url-param.png`（URL 直达正常）。
- **定位线索**：`src/features/reviews/ResultPage.tsx`（按钮状态更新）、`DiffDrawer.tsx`。

### I-05 结果页/主页用原始代码截断当标题与摘要、面包屑用 UUID ✅ 已修复（P1：taskDisplay 统一显示名，面包屑/标题/行摘要复用）

- **现象**：① 结果页主标题直接渲染粘贴片段原始代码并硬截断（`…cur.execute("SEL`）；② 顶栏面包屑最后一级是任务 UUID；③ 主页任务行摘要把整段代码平铺一行。用户无法识别"这是哪次评审"。
- **证据**：`ui-audit/screenshots/12-result-page.png`、`11-home-with-task.png`。
- **定位线索**：`src/features/reviews/ResultPage.tsx`（sectionheader）、`TaskRow.tsx`（行摘要）、`src/app/AppShell.tsx`（面包屑）。

### I-08 深色主题下代码定位面板仍为浅色米黄底 ✅ 已修复（主题贯通后 vs-dark 生效，截图 33）

- **现象**：深色主题下"代码定位"代码块保持浅色配色（底色、高亮均未切换），与深色画布强烈割裂。
- **证据**：`ui-audit/screenshots/29-result-dark.png`、`30-user-menu.png`。
- **定位线索**：`src/features/reviews/CodePanel.tsx`（Monaco theme 未随主题切换）。

## Medium

### I-06 主页默认时间筛选"一周内"使新用户首屏永远空态；空态引导链路断级

- **现象**：新用户首屏即"该范围内没有评审任务"；空态只有"进入项目"链接，点进去是空项目列表，未直接引导"创建项目/发起第一次评审"。
- **证据**：`ui-audit/screenshots/01-home-after-login.png`、`02-home-light.png`。

### I-07 深色主题下筛选标签与空态文字对比度过低 ✅ 已修复（I-16/17 修复中 token 化；剩余弱对比随 P2 体系收敛）

- **现象**："时间/状态/结果"标签与空态正文在深色画布上几乎不可读；浅色下同样偏弱。
- **证据**：`ui-audit/screenshots/01-home-after-login.png`。

### I-09 发起评审表单"本次策略覆盖（可选）"默认全展开，信息过载

- **现象**：4 个 Agent 开关 + 4 个提示词输入框默认平铺；开关为"安全 开"文字按钮，与设置页的标准 Switch（`switch "安全 开关"`）形态不一致。表单无分组卡片、右侧大片空白。
- **证据**：`ui-audit/screenshots/06-submit-review.png`。

### I-10 响应式缺失：375px 视口布局完全崩溃 ✅ 已修复（P3：Sider lg 断点自动折叠 + 任务行折行，375px 可读）

- **现象**：任务行文字竖排、侧边栏占固定宽度、顶栏标题换行截断、筛选溢出屏幕。窄视口下可读性完全丧失。
- **证据**：`ui-audit/screenshots/28-mobile-375.png`。

### I-11 代码定位面板长行截断、折行错位

- **现象**：长行（`…WHERE id = " + user_id)`）被硬截断且无横向滚动/换行提示，行号间距不均（折行渲染错位）。diff 抽屉内同一内容显示正常，两处渲染行为不一致。
- **证据**：`ui-audit/screenshots/15-code-panel.png`、`13-result-bottom.png` vs `16-diff-url-param.png`。
- **定位线索**：`src/features/reviews/CodePanel.tsx`（与 DiffDrawer 的 Monaco 配置不一致）。

### I-12 深浅主题视觉不一致（体系性问题）

- **现象**：主题三态按钮切换后，页面整体底色切换，但个别部件不跟随（见 I-08）；深色下文字层级（标签/正文/弱化文案）没有成体系的灰阶映射，导致 I-07 类问题多处出现。
- **定位线索**：`src/theme/ThemeProvider.tsx`、`tokens.ts`（token 未覆盖全部 AntD 变量/自定义面板）。

## Low

### I-13 主题切换器以三个文字按钮常驻顶栏 ✅ 已修复（P2：单图标按钮 + 下拉菜单）

- **现象**：占顶栏空间、视觉噪音大；常见模式是单图标切换。
- **证据**：`ui-audit/screenshots/02-home-light.png`。

### I-14 单条数据也渲染完整分页条 ✅ 已修复（P1：total ≤ limit 隐藏分页条）

- **现象**：1 条数据显示"上一页 / 第 1/1 页 · 共 1 条 / 下一页"（两端 disabled）。
- **证据**：`ui-audit/screenshots/11-home-with-task.png`。

### I-15 筛选交互模式不统一；"任务详情"自引用；用户菜单只有登出

- **现象**：主页=按钮组筛选，任务库=下拉+独立搜索按钮，两套心智；结果页"任务详情"与"查看报告"同路由（点击无变化）；用户菜单仅"登出"。
- **证据**：`ui-audit/screenshots/24-tasks-library.png`、`25-task-detail.png`、`30-user-menu.png`。

## 附注（非 UI 问题，评审质量观察）

dogfood 中提交的片段含明显 SQL 注入与除零 bug，评审结论为 **GREEN"无需处理"**（0 findings，diff 上下文等级）。该结果削弱用户对产品的信任，属于评审引擎召回/上下文等级问题，不列入 UI 清单，但建议实验任务 14–15 或评审质量专项一并排查。

## 表现良好的部分（保持）

- 404 页（插图+返回主页）、邀请页无令牌提示、创建项目对话框与 URL `?create=1` 直达、仓库验证的行内错误反馈、Webhook 回调地址展示、设置区标准 Switch、登出菜单、深浅主题切换本身生效。

## 验收后新增（2026-12-21 用户反馈，已当轮修复）

### I-16 视口四周 8px 边框（深色下为白框）— 已修复

- **现象**：整页上下左右距浏览器视口一圈边距；深色模式下露出 UA 白色画布，形成刺眼白框，且 `100vh` 布局溢出视口产生滚动条。
- **根因**：项目没有任何全局 CSS reset，`body` 保留浏览器默认 `margin: 8px`；body/html 背景透明，未随主题着色。
- **修复**：新增 `src/index.css` 全局 reset（margin 归零 + `#root`/body 满幅）并在 `main.tsx` 引入；`ThemeProvider.applyVariables` 注入 `--app-bg`（取主题 `colorBgLayout`）同步 body 背景，并设置 `color-scheme` 让 UA 组件（滚动条/控件）随主题。
- **验证**：计算样式 `bodyMargin: 0px`、`bodyBg` 深色 `rgb(20,24,31)`/浅色 `rgb(247,248,250)`、`scrollWidth == innerWidth`（无溢出）；截图 `ui-audit/screenshots/31-dark-no-frame.png`、`32-dark-fixed.png`。

### I-17 深色下大量次级文字/边框硬编码为半透明黑 — 已修复

- **现象**：主页筛选标签、任务库分页文字、项目卡元信息、执行页阶段/Agent 卡等在深色主题下**几乎不可见**——计算样式为 `rgba(0, 0, 0, 0.45)`（黑上黑）；边框 `rgba(0,0,0,0.1)` 同样不可见。
- **根因**：6 个文件共 13 处硬编码（`TaskFeed`×4、`TasksPage`、`ProjectListPage`×2、`QuickReviewPage`×2、`ExecutionPage`×4，含 `#2C4FC4` 亮色主色硬编码）。
- **修复**：全部替换为 AntD 主题 token（`colorTextSecondary` / `colorBorderSecondary` / `colorPrimary`），随深浅主题自动切换；清点后全仓组件内硬编码 rgba 归零。
- **验证**：深色下标签计算色 `rgb(152,162,179)`；114 项测试 + lint + build 全绿。

> 以上两条的修复先行合入（`fix(frontend): global reset + theme-following colors`），其余问题按 `ui-refactor-plan.md` 阶段推进。
