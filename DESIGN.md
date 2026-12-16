# CRA-ssistant 设计规范

更新：2026-12-07

## 方向
以现代医疗 LIS 与高密度临床数据工作站为参照：左侧保留 `64px` 深岩蓝图标窄导轨，主区采用冷霜灰画布、纯白数据表格与钴蓝主操作色，确保桌面 `1440×900` 首屏同时呈现原始病历/化验单、逐条入排核查表与改判动作。（用户确认）

## 品牌资产（不动）
- 品牌徽标：左上角 `34×34` 钴蓝圆角方块配白色 `CR` 字标，文字名 `CRA-ssistant`。（用户确认）
- 主操作色：钴蓝 `--brand`，左侧深岩蓝导轨 `--rail-bg` 配亮蓝激活竖条 `--rail-active-bar`。（用户确认）

## 语义角色
变量全部定义在 `frontend/src/app/globals.css`，新页面一律引用变量，禁止在页面内写死色值。（Agent 推断）
- `--bg-canvas` / `--bg-surface` / `--bg-toolbar` / `--bg-reader`：分别用于页面底布、数据表与卡片表面、工具栏/表头底色、左栏病历/报告阅读区衬底。（用户确认）
- `--rail-bg` / `--rail-muted` / `--rail-active-bg` / `--rail-active-bar`：仅用于左侧 `64px` 全局导轨与登录页品牌侧栏。（用户确认）
- `--brand` / `--brand-hover` / `--brand-soft`：只用于每屏唯一主按钮、当前激活 Tab 下划线、选中核查行左侧 3px 指示条、页码溯源链接与关键计算数值高亮。（用户确认）
- `--pass-ink` / `--pass-bg` / `--warn-ink` / `--warn-bg` / `--fail-ink` / `--fail-bg` / `--neutral-ink` / `--neutral-bg`：严格对应临床业务入组语义（符合入选/未触发排除=绿，待人工确认/信息不足=琥珀，不符合入选/触发排除=红，待PI问诊/不适用=中性灰）。（Agent 推断）
- `--alert-ink` / `--alert-bg` / `--alert-border`：仅用于“源文档口径矛盾（Source Data Discrepancy）”横幅提示。（Agent 推断）
- 字体：界面正文与标题统一用 `--font-sans`（正文 `13px`，辅助/表格表头 `12px`，筛选号与页标题 `15px–20px`）；筛选号、日期、检验数值、ULN/eGFR 算式与审计编号统一用 `--font-mono` 并启用等宽数字 `.font-mono-num` / `.tabular-num`。（Agent 推断）
- 形状与阴影：状态标签圆角 `--radius-sm`，按钮与输入框 `--radius-md`，面板与报告纸张 `--radius-lg`；仅纸面文档/浮起卡片使用 `--shadow-sheet`，普通区块优先靠留白与 `1px` `--border` 分隔。（Agent 推断）
- 动效：悬停与选中过渡统一使用 `--dur-fast` 与 `--ease-std`，内容就绪平滑入场使用 `--dur-enter`（200ms / 4px 位移 / 零过冲）与 `--ease-enter`；页面与面板载入禁用纯文字占位与旋转菊花，统一采用 `--skeleton-base` / `--skeleton-subtle` / `--skeleton-brand` 骨架微光扫过（`--dur-shimmer`）配顶部 2px 钴蓝细进度条（`--dur-progress`），并在 `prefers-reduced-motion: reduce` 下自动降级为静态占位。（Agent 推断）

## 可用组件
- 样式体系：Tailwind CSS v4 + CSS 变量（入口 `frontend/src/app/globals.css`），图标统一使用 `frontend/src/components/ui/icons.tsx`（1.75px 线宽线性 SVG，禁止混用 Emoji）。（Agent 推断）
- `frontend/src/components/shell/app-shell.tsx`：全站登录后的统一外壳（`64px` 左侧导轨 + `52px` 单排顶栏插槽），新增业务页一律包裹此组件。（用户确认）
- `frontend/src/components/ui/button.tsx`：标准按钮（`primary` / `secondary` / `ghost`，高 `32px` 或 `34px`），同一工具栏只保留一个 `primary` 主动作。（Agent 推断）
- `frontend/src/components/ui/status-badge.tsx`：无歧义临床入组结论标签（`ImpactBadge`）与案例状态标签（`CaseStateBadge`），禁止在页面手写“符合/不符合”模糊文案。（Agent 推断）
- `frontend/src/components/review-workbench/document-reader.tsx` 与 `frontend/src/components/review-workbench/audit-table.tsx`：双栏溯源复核核心组件。（用户确认）
- `frontend/src/components/ui/skeleton.tsx`、`frontend/src/components/ui/page-loading.tsx`、`frontend/src/components/ui/workbench-loading.tsx` 与 `frontend/src/components/ui/admin-loading.tsx`：全站载入过渡动画与 1:1 版面贴合骨架屏原语（含 `sr-only` 无障碍语义播报）。（Agent 推断）

## 样板页面
- `frontend/src/app/cases/[caseId]/page.tsx`：代表性样板页（双栏溯源复核工作台），完全按本规范实现，取值与比例以该页为准。（用户确认）
- `frontend/src/app/cases/page.tsx`、`frontend/src/app/studies/page.tsx`、`frontend/src/app/reports/page.tsx`、`frontend/src/app/audit/page.tsx`、`frontend/src/app/login/page.tsx`：已按同一套外壳与令牌铺开。（Agent 推断）

## 用户取舍
- 2026-12-07：选定「02 精密仪器工作站（冷霜灰 × 钴蓝）」视觉风格，并融入「01 左侧 `64px` 窄导轨」；导轨底色统一为深岩蓝 `#0F172A` 配钴蓝激活态，不采用暖纸白或深松绿配色。（用户确认）

## 不要做
- 禁止在界面或报告中使用模糊的“符合/不符合”单独评价排除标准，必须使用 `未触发排除 / 触发排除 / 待人工确认 / 待PI问诊确认 / 不适用`。（Agent 推断）
- 禁止在列表、报告预览或未获 `unredacted_pii_view` 权限的界面展示患者真实姓名或身份证号，一律以筛选号（Screening ID）标识。（Agent 推断）
- 禁止在工作台顶栏叠加两层大标题与口号横幅，也不在加框表格里再层层套框。（Agent 推断）
- 禁止在项目代码或样式中引用 `.oil-ui/` 目录内的过程文件。（Agent 推断）
