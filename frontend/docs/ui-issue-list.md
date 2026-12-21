# 前端 UI/UX 问题清单

> 来源：2026-12-21 dogfood 探索性验收（agent-browser 实机遍历，账号 qa@example.com）。
> 逐条截图与复现步骤见 [`ui-audit/report.md`](./ui-audit/report.md)，截图在 [`ui-audit/screenshots/`](./ui-audit/screenshots/)。
> 修复优先级与整体方案见 [`ui-refactor-plan.md`](./ui-refactor-plan.md)。

## 汇总

| 严重度 | 数量 | 编号 |
| --- | --- | --- |
| Critical | 1 | I-01 |
| High | 5 | I-02, I-03, I-04, I-08, I-09 |
| Medium | 6 | I-05, I-06, I-07, I-10, I-11, I-12 |
| Low | 3 | I-13, I-14, I-15 |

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

### I-03 项目页双重导航 + tab 呈裸链接样式

- **现象**：项目页（任务历史/发起评审/设置/设置六个子页）同时渲染 ① 顶栏面包屑、② 内容区又一份面包屑、③ 以蓝色纯文本链接呈现的子页导航（无 Tabs 选中态），设置区还有第 4 行子导航。信息重复、层级混乱。
- **证据**：`ui-audit/screenshots/05-project-page.png`、`20-rules.png`（四层导航堆叠最明显）。
- **定位线索**：`src/app/AppShell.tsx`（顶栏面包屑）与 `src/features/projects/ProjectPage.tsx`（内容区导航）。

### I-04 结果页"查看 diff"按钮点击不打开抽屉（URL 直达可用）

- **现象**：点击后抽屉不出现（DOM 中已挂载 Monaco diff editor 但不可见）；直接访问 `?diff=1` 抽屉正常打开。首次点击触发懒加载，之后多次点击仍无可见效果。
- **证据**：`ui-audit/screenshots/14-diff-drawer.png`（点击后无变化）vs `16-diff-url-param.png`（URL 直达正常）。
- **定位线索**：`src/features/reviews/ResultPage.tsx`（按钮状态更新）、`DiffDrawer.tsx`。

### I-05 结果页/主页用原始代码截断当标题与摘要、面包屑用 UUID

- **现象**：① 结果页主标题直接渲染粘贴片段原始代码并硬截断（`…cur.execute("SEL`）；② 顶栏面包屑最后一级是任务 UUID；③ 主页任务行摘要把整段代码平铺一行。用户无法识别"这是哪次评审"。
- **证据**：`ui-audit/screenshots/12-result-page.png`、`11-home-with-task.png`。
- **定位线索**：`src/features/reviews/ResultPage.tsx`（sectionheader）、`TaskRow.tsx`（行摘要）、`src/app/AppShell.tsx`（面包屑）。

### I-08 深色主题下代码定位面板仍为浅色米黄底

- **现象**：深色主题下"代码定位"代码块保持浅色配色（底色、高亮均未切换），与深色画布强烈割裂。
- **证据**：`ui-audit/screenshots/29-result-dark.png`、`30-user-menu.png`。
- **定位线索**：`src/features/reviews/CodePanel.tsx`（Monaco theme 未随主题切换）。

## Medium

### I-06 主页默认时间筛选"一周内"使新用户首屏永远空态；空态引导链路断级

- **现象**：新用户首屏即"该范围内没有评审任务"；空态只有"进入项目"链接，点进去是空项目列表，未直接引导"创建项目/发起第一次评审"。
- **证据**：`ui-audit/screenshots/01-home-after-login.png`、`02-home-light.png`。

### I-07 深色主题下筛选标签与空态文字对比度过低

- **现象**："时间/状态/结果"标签与空态正文在深色画布上几乎不可读；浅色下同样偏弱。
- **证据**：`ui-audit/screenshots/01-home-after-login.png`。

### I-09 发起评审表单"本次策略覆盖（可选）"默认全展开，信息过载

- **现象**：4 个 Agent 开关 + 4 个提示词输入框默认平铺；开关为"安全 开"文字按钮，与设置页的标准 Switch（`switch "安全 开关"`）形态不一致。表单无分组卡片、右侧大片空白。
- **证据**：`ui-audit/screenshots/06-submit-review.png`。

### I-10 响应式缺失：375px 视口布局完全崩溃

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

### I-13 主题切换器以三个文字按钮常驻顶栏

- **现象**：占顶栏空间、视觉噪音大；常见模式是单图标切换。
- **证据**：`ui-audit/screenshots/02-home-light.png`。

### I-14 单条数据也渲染完整分页条

- **现象**：1 条数据显示"上一页 / 第 1/1 页 · 共 1 条 / 下一页"（两端 disabled）。
- **证据**：`ui-audit/screenshots/11-home-with-task.png`。

### I-15 筛选交互模式不统一；"任务详情"自引用；用户菜单只有登出

- **现象**：主页=按钮组筛选，任务库=下拉+独立搜索按钮，两套心智；结果页"任务详情"与"查看报告"同路由（点击无变化）；用户菜单仅"登出"。
- **证据**：`ui-audit/screenshots/24-tasks-library.png`、`25-task-detail.png`、`30-user-menu.png`。

## 附注（非 UI 问题，评审质量观察）

dogfood 中提交的片段含明显 SQL 注入与除零 bug，评审结论为 **GREEN"无需处理"**（0 findings，diff 上下文等级）。该结果削弱用户对产品的信任，属于评审引擎召回/上下文等级问题，不列入 UI 清单，但建议实验任务 14–15 或评审质量专项一并排查。

## 表现良好的部分（保持）

- 404 页（插图+返回主页）、邀请页无令牌提示、创建项目对话框与 URL `?create=1` 直达、仓库验证的行内错误反馈、Webhook 回调地址展示、设置区标准 Switch、登出菜单、深浅主题切换本身生效。
