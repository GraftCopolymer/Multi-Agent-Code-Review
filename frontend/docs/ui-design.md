# UI 设计风格：审计案卷

> 多 Agent 代码评审系统前端的视觉设计规范。设计概念、token、组件词汇与主题机制是实现界面时的唯一视觉依据。
> 设计决策背景：界面不参考 `code-review-demo/` 原型（见上级 `AGENT.md` 的"界面设计基线"）；高保真样张曾以可视化面板评审确认（2026-12-20）。

## 1. 设计概念与立场

产品本质是**判定 + 证据**：四类 Agent 独立评审 → 仲裁裁决 → 每条结论可追溯到来源与依据。视觉立场是"审计案卷"——界面近乎黑白灰，**饱和色只允许表达判定**，代码内容是一等公民，其余一切保持安静。

四条原则：

1. **颜色即结论**：GREEN / YELLOW / RED 是语义（合并前判断），不是装饰。界面中饱和色只出现在两处——判定标识与交互态（链接 / 当前菜单 / 进度条）。任何装饰性用色都不合格。
2. **证据链优先**：任何结论旁可展开其来源（Agent 意见 → 仲裁决策 → 最终问题）。结果页的记忆点是判定印章 + 垂直证据轨道。
3. **代码是一等内容**：等宽字体只用于代码、SHA、行号；代码面板按行渲染、变更行有底纹标记。
4. **安静的骨架**：侧边栏与框架低对比，内容区是唯一焦点；折叠态仅图标。

### 刻意避免的生成感默认

- 奶油底 + 赤陶色强调（Claude 系默认）
- 暗底 + 单一荧光绿 / 朱红强调
- 同质圆角卡片阵列 + 统一柔和阴影（SaaS 卡片套路）
- 等宽字体做数据标签；全大写眉标；'A · B · C' 中点连接；链接文案后缀 '→'
- 纯黑 #0B0B0B / #111 冒充墨色

## 2. 亮色 token

| token | 值 | 用途 |
| --- | --- | --- |
| 纸面 paper | `#F7F8FA` | 应用画布 |
| 面板 panel | `#FFFFFF` | 卡片 / 表格 / 面板底 |
| 墨 ink | `#1C2430` | 正文（蓝黑，非纯黑） |
| 墨次 ink-2 | `#5A6472` | 次级文字、说明 |
| 界线 hairline | `#E2E6EB` | 分隔线、边框 |
| 靛蓝 cobalt | `#2C4FC4` | 交互态：链接、当前菜单、主按钮、进度条 |
| 靛蓝底 cobalt-soft | `#EEF1FB` | 交互态底色（当前菜单、选中筛选） |
| GREEN | `#2E7D44`（底 `#EAF3EC`，线 `#BFDCC8`） | 判定 GREEN |
| YELLOW | `#B7791F`（底 `#FBF3E4`，线 `#E7D3A8`） | 判定 YELLOW |
| RED | `#C0392B`（底 `#FBECEA`，线 `#EFC4BF`） | 判定 RED |
| 代码底 code-bg | `#F0F2F5` | 代码面板、小标签底 |
| 圆角 radius | `6px`（交互件）/ `8px`（面板）/ `10px`（应用外框） | — |

## 3. 深色 token

主题三态：**浅色 / 深色 / 跟随系统**。顶栏右上分段控件切换，偏好持久化到本地；映射 AntD `theme.algorithm`（default / dark）切换 + 下方 token 作为 `theme.token` 覆盖。

| token | 值 | 用途 |
| --- | --- | --- |
| 画布 canvas | `#14181F` | 应用画布 |
| 面板 panel | `#1B222C` | 卡片 / 表格 / 面板底 |
| 侧栏 sidebar | `#171C24` | 侧边栏底（比面板深半档） |
| 墨 ink | `#E3E7EE` | 正文 |
| 墨次 ink-2 | `#98A2B3` | 次级文字 |
| 界线 hairline | `#2A323E` | 分隔线、边框 |
| 靛蓝 cobalt | `#7C93F0` | 交互态 |
| 靛蓝底 cobalt-soft | `#232C44` | 交互态底色 |
| GREEN | `#6FC28B`（底 `#1D2B23`，线 `#2E4A3A`） | 判定 GREEN |
| YELLOW | `#E0B35C`（底 `#2B2519`，线 `#4A3F22`） | 判定 YELLOW |
| RED | `#E57368`（底 `#2E1F1E`，线 `#54302D`） | 判定 RED |
| 代码底 code-bg | `#10141A` | 代码面板（比画布更深，终端质感） |
| 代码字 code-text | `#C4CDD8` | 代码正文；行号 `#566070` |

深色不是简单反色：判定色按深底对比度重新校准；主按钮为靛蓝底 + 墨色文字（`#14181F`）保对比度。

## 4. 字体规范

| 用途 | 字体栈 | 规则 |
| --- | --- | --- |
| UI 文字 | `-apple-system, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif` | 层级靠字重（400 / 600 / 650）与字号，不靠颜色 |
| 代码 / SHA / 行号 | `"JetBrains Mono", "SF Mono", "Cascadia Mono", Consolas, monospace` | **只**用于代码内容、commit SHA、行号；禁止用作数据标签 |

字号阶梯：正文 14px、次级 12.5px、辅助 12px、页标题 18px、区块标题 13.5px、印章大字 24px。行高正文 1.55。列表行内主文字 13.5px 加粗 600。

## 5. 布局与组件词汇

- **应用壳**：左侧可折叠侧边栏（展开 168px / 折叠 48px 仅图标，悬停出菜单名）+ 右侧内容区；页面左上角面包屑（`主页 / 项目 / 支付服务`，可逐级点击）。侧边栏菜单：主页、项目、评审任务、快速评审；底部用户菜单（含登出）。
- **账目行（ledger）**：任务列表用细线分隔的全宽行，**不用**圆角卡片阵列。行首固定判定印章，扫一眼即得结论。
- **判定印章（stamp）**：74px 宽色块徽标（判定词 + 染色底 + 同色系边线）。结果页升级为 92px **盖章（seal）**——旋转 2° 模拟审核盖章，附一句处置说明（如"建议处理后合并"）。
- **严重度（severity）**：HIGH / MEDIUM / LOW 小圆角标签，同样取判定三色。
- **证据轨道（rail）**：垂直链——实心节点 = 已合并、空心 = 保留、灰节点 = 意见被并入；节点上标 Agent 名与裁决标签，下附依据摘要。
- **筛选 pill**：圆角胶囊筛选组（时间 / 状态 / 结果），选中态靛蓝描边 + 靛蓝底。筛选条件**必须进 URL query**。
- **代码面板**：行号右对齐列（禁选中）、变更行底纹 + 左侧 2px 判定黄线、行高 1.7。
- **Agent 状态条**：四类 Agent 的名称 + 状态（"已完成 · N 条意见" / "进行中" / "检索规范 N 片段"）。
- **URL 直达**：每个页面、对话框、抽屉、筛选状态都可经 URL 复现（对话框用 query 如 `?create=1`、`?new=1`；tab 为子路由）。

## 6. 动效原则

非用户触发的动效只保留一处：进入结果页时判定印章的盖印动画（缩放落章，200ms，`prefers-reduced-motion` 时禁用）。其余动效仅响应用户操作（侧栏折叠、抽屉开合、展开证据链），不做卡片悬停浮起、逐段上滑入场。

## 7. 文案原则

从使用者视角命名（用户管理的是"通知"不是"Webhook 配置"）；按钮写明结果（"保存配置"而非"提交"）；动作在全程同名（按钮"下载 Markdown 报告"→ 完成"已下载"）。错误说明发生了什么与怎么改，不道歉不含糊；空态给下一步动作（"还没有评审任务——发起第一评审"）。

## 8. 实现映射

- token 全部映射到 AntD 6 `theme.token` / `theme.components`（colorPrimary、colorBgLayout、colorBorder、borderRadius 等）；主题三态 = `theme.algorithm` 切换 + 本文件 token 覆盖，封装为单一 `ThemeProvider`。
- CSS 变量沿用本文件命名（`--paper/--ink/--hairline/--cobalt/...`），供 AntD 之外的自绘部分（代码面板、证据轨道）使用。
- 高保真样张：`.superpowers/brainstorm/78586-1797741927/content/{visual-style,visual-style-dark}.html`（本地留存，已 gitignore）。

## 9. 落地补记（2026-12-22 全面优化轮）

规范已写但此前未实现的条目，本轮全部落地（分支 `feat/ui-polish`）：

- **语义色接入 AntD**：`colorSuccess/colorWarning/colorError` = 判定三色，Tag/Alert/Popconfirm 不再出现 AntD 默认红绿。
- **暗色主按钮墨字**：`colorTextLightSolid: #14181F`（§3 规定），白字 3.2:1 不达标已弃用。
- **侧栏/代码色**：`--sidebar`（亮 `#FFFFFF` / 暗 `#171C24`）、`--code-text`（暗 `#C4CDD8`）、`--code-line`（暗 `#566070`，行号色待 Monaco 自定义主题时接入）。
- **Menu 选中态**：cobalt-soft 底 + cobalt 字（§5），经 `components.Menu.itemSelectedBg/itemSelectedColor`。
- **圆角三档**：交互件 6（token `borderRadius`）、面板 8（Card/Table/Modal/Drawer `borderRadiusLG`）。
- **动效 token**：`--motion-fast: 150ms` / `--motion-base: 220ms`；ledger 行 hover 用 `--hover-tint`（§6 允许的交互态反馈，无浮起无入场）。
- **等宽栈常量**：`tokens.ts monoFontStack`（补 `Cascadia Mono`），TSX 与 CSS 单一来源。
- **全局可达性**：`:focus-visible` 2px cobalt 焦点环、`::selection`、`prefers-reduced-motion` 全局降级（index.css）。
- **面包屑可逐级点击**（§5），末级为当前页纯文本。
- 深浅实测对比度：ink-2 6.22:1 / ink 12.91:1 / cobalt 链接 6.18:1 / 主按钮墨字 6.18:1（均 ≥4.5 AA）。

## 10. Mint/Teal dashboard 视觉迁移（2026-12-22）

本轮参考 To-Tokens dashboard 的可观察风格特征，完成界面视觉迁移：

- **画布**：浅色使用柔和薄荷灰绿 `#F2F7F5`，深色使用低亮度 green-gray `#14231F`；主内容仍保持足够留白。
- **品牌交互色**：teal `#117563`（深色 `#79D4BB`）用于主按钮、链接、导航选中态和焦点，不替代 GREEN/YELLOW/RED 判定语义色。
- **Surface**：白色/深色面板使用 10–16px 圆角和柔和阴影；hero 使用暖白/深橄榄表面；指标/Agent 卡支持 mint、peach、lavender 三种低饱和辅助面。
- **应用壳**：侧栏 224/56px、顶栏 64px、响应式内容 gutter；用户菜单改为原生 button 语义，品牌 favicon 作为侧栏标识。
- **页面层级**：共享 `.page-heading`、`.page-description`、`.page-hero`、`.page-surface`、`.page-toolbar`、`.metric-card`、`.auth-card` 和 `.agent-editor` 类统一页面节奏；任务列表仍保持 ledger 行，结果页保留证据轨道和代码优先层级。
- **约束**：不复制参考站源码、品牌或业务数据；不改变 API、路由、提交逻辑、权限和评审语义。暗色、键盘焦点、reduced-motion 与 375px 布局继续按原规范验收。

## 11. 开发者 IDE 双主题（2026-12-22 全量重写）

经 ui-ux-pro-max `--design-system`（variance 7 / motion 6 / density 7）对「开发者工具 / 代码评审」的验证匹配，全站视觉层从零重写；本节取代 §2–§6 的薄荷绿基线，§1 的领域语义（颜色即结论 / 证据链优先 / 代码一等内容 / 安静骨架）继续有效。

### 双主题（等权重，默认跟随系统）
- **深色（主推）**：画布 `#0F172A`、面板 `#1B2336`、侧栏 `#111B2E`、墨 `#F8FAFC`/`#94A3B8`、边线 `#263048`/`#3B4A63`、品牌执行绿 `#22C55E`（on-brand 墨 `#0F172A`）、hero `#16203A`、代码底 `#0B1220`；判定三色重校准：`#4ADE80`/`#FBBF24`/`#F87171`
- **浅色（冷 slate 孪生）**：画布 `#F1F5F9`、面板 `#FFFFFF`、侧栏 `#F8FAFC`、墨 `#0F172A`/`#475569`、边线 `#E2E8F0`/`#CBD5E1`、品牌 `#15803D`、hero `#F8FAFC`、代码底 `#EEF2F7`
- 实测对比度全过 AA：浅 ink 16.3:1 / brand 5.02:1；深 ink 14.98:1 / brand 7.83:1 / 判定色 ≥5.7:1

### 字体
- Google Fonts：**IBM Plex Sans**（正文）+ **JetBrains Mono**（标题/数据/印章，`--font-heading`），中文回落 PingFang SC / Noto Sans SC；等宽栈仍只用于代码/SHA/行号

### 形态
- 圆角三档：交互件 8 / 面板 12 / hero 16；crisp 1px 边线 + 高对比中性 surface；深色以边框分层为主、阴影弱化

### 动效（标准档，纯 CSS 零依赖）
- `rise-in`（opacity+translateY 10px，320ms ease-out）+ `.stagger` 类配内联 `--stagger-i` 索引 45ms 交错入场；hover/按压 150/220ms；密集数据区禁用弹性曲线；`prefers-reduced-motion` 全局降级（含 AntD motion 开关）

### 布局（App Shell 重排）
- 侧栏 232/56 + 顶栏 56 + 内容 gutter；主页 = 问候 hero → KPI strip（只用真实加载数据并注明统计口径）→ 筛选 → 任务 ledger；项目列表 = 响应式卡片网格；执行页 = 连接线阶段时间线 + Agent KPI 卡；结果页保留判定印章 + 证据轨道记忆点；发起评审 = `.section` 三分组；设置 = `.panel--pad` 容器 + `.section` 分组

### 类词汇契约
`.shell-*` / `.page-*` / `.panel-*` / `.kpi-*` / `.auth-*` / `.section-*` / `.stagger`（定义于 `src/index.css`）；ResultPage 的 `.review-*` 域类保留命名、样式全部重写。全部 21 个页面文件消费新契约，旧薄荷类不复存在。
