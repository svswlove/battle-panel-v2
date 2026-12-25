---
purpose: 作战面板 panel-v2 单源视觉、动效与现代布局设计约定（供人类与各 AI Agent 协同遵守）
tags: [panel-v2, design-system, themes, motion, layout]
created: 2026-12-25
owner: panel-v2
---

# panel-v2 Design System (`DESIGN.md`)

> **权威关系**：主题包打包、JSON Schema 与 T1–T8 静态守门细则以 [`themes/SPEC.md`](../themes/SPEC.md) 为准；本文件是面向全站壳层与业务插件前端开发的**单源视觉与交互设计契约**。任何 Agent 修改前端样式或交互前必读本文件，并配合项目内置技能 `.agents/skills/modern-web-guidance/` 检索原生 Web 平台最佳实践。

## 1. Overview

`panel-v2` 是面向 **A 股高密度实盘看盘与复盘研究**的本地工作台，而非营销落地页或展示型官网。视觉设计服务于**长时间盯盘不累眼、3 秒扫视抓主线、60fps 零掉帧、事事有即时反馈**四个核心目标：

- **克制的高密度专业感**：首屏直入高信息密度数据区与操控条，禁止营销大 Hero 横幅、海报级超大标题、无交互装饰性眉标（eyebrow）或嵌套卡片笼子。
- **材质边界清晰**：实心微差表面承载高频行情表与 K 线画布，半透明毛玻璃（`--pop-blur`）仅限临时浮层/抽屉/横幅，卡片本体强制 `--card-blur: none`。
- **一套语义 Token 贯通三基座**：所有组件仅消费 `app/web/themes.css` 与 `themes/schema/tokens.catalog.json` 中的官方 CSS 变量，天然适配 `dark`（琉璃暗夜）、`light`（晴雪丝绸）、`eyecare`（松烟暖纸）及社区 L1/L2 主题包。

### 已定稿必须保留的交互与架构资产（严禁破坏）
1. **极简壳层导航**：左侧 `52px` 固定导航轨（`.rail`）+ 顶栏同组二级胶囊（`.shell-subtabs-track.is-docked` Keep-Alive `0ms` 瞬切）+ 菜单胶囊右键点亮/熄灭习惯。
2. **选股页紧凑悬浮交互**：筛选条与插槽采用互斥悬浮浮层（打开新浮层自动收起旧浮层，支持 `Esc` 与点击空白关闭，开合过程零主表布局抖动 CLS）。
3. **非阻塞延迟遮蔽**：L0 后台定时轮询静默更新不闪顶栏 `#req-pill`；慢接口采用局部静态骨架或顶栏细脉冲条，禁止全屏闪烁脉冲骨架。
4. **微内核冻结红线**：`app/core/*`、`app/web/shell*`、`app/web/shared/*` 受 `tools/core_freeze_baseline.json` 双向棘轮守门；壳层视觉与动效底座修订统一通过后置加载的 `app/web/themes.css` 与 `app/web/themes/base_craft.css` 收口。

---

## 2. Colors

配色体系建立在**色相偏移（Hue-Shifting）中性表面阶梯**与 **A 股红涨绿跌强语义色**之上：

- **确定性 sRGB 色相微偏（规避 Chromium `oklch` 中性混色偏品红缺陷）**：
  - 严禁使用 `color-mix(in oklch, ...)` 混合低彩度中性色（Chromium 已知问题会将低彩度无力色相解析为 `0deg` 品红色导致浅底发粉），且为保障 LightweightCharts v5 / Canvas 2D `getComputedStyle` 解析兼容，基础色表与 `derive.js` / `derive_rules.json` 统一输出确定性 sRGB `#rrggbb` 与 `rgba(...)`。
  - 深色基座从 `--bg` 向 `--card -> --card2 -> --card3` 抬升时微偏冷靛夜蓝（避免纯白线性插值发灰发闷）；浅色基座从 `--card` 向 `--bg / --card2 / --card3` 下沉时微偏清瓷冰蓝（避免暖灰显旧），浅红/浅绿语义底色微偏暖珊瑚/翠竹（避免白底发粉）；护眼基座维持低蓝光宣纸松烟阶梯。
- **原生控件配色同步**：在主题基座上同步声明 `color-scheme: dark` / `color-scheme: light`，确保原生 `<select>`、日期控件、表单焦点与回退滚动条自动匹配明暗基座。
- **单模块单一主强调色**：界面操作激活态统一收敛至 `--accent` / `--accent-bg` / `--accent-ink`；非核心辅助胶囊退回中性 `--card2` + `--dim`，把高饱和色彩留给真正的涨跌（`--up` / `--down`）与风险告警（`--warn` / `--danger`）。
- **硬对比度门禁**：`--fg`、各 `*-ink`（含派生 `--warn-ink` / `--danger-ink`）在对应表面上的 WCAG AA 对比度必须 `>= 4.5:1`；组件内半透明混色一律写 `color-mix(in srgb, var(--token) N%, transparent)`，严禁裸写 `#hex` / `rgb()` / `rgba()` / `hsl()`。

```yaml
colors:
  dark:
    bg: "#0d1119"          # var(--bg) 深曜石冷夜蓝底
    card: "#141923"        # var(--card) 主卡片表面
    card2: "#1c2332"       # var(--card2) 次级控件/表头表面（色相微偏靛蓝，不发灰）
    card3: "#252f42"       # var(--card3) 悬浮/激活三级表面
    fg: "#e5eaf3"          # var(--fg) 主正文 (>= 4.5:1)
    fg-strong: "#f8fafc"   # var(--fg-strong) 核心数值与标题
    dim: "#8d98ad"         # var(--dim) 辅助说明与表头标签 (>= 4.5:1 on bg/card)
    accent: "#8ab4f8"      # var(--accent) 唯一交互主强调色
    up: "#ff6b66"          # var(--up) A股红涨（严禁与 down 互换）
    down: "#42c97e"        # var(--down) A股绿跌
    warn: "#f8cc58"        # var(--warn) 警示/偏旧/拥挤琥珀色
    danger: "#f28b82"      # var(--danger) 排雷/错误危险色
  light:
    bg: "#f2f6fc"          # var(--bg) 清朗冷瓷底
    card: "#ffffff"        # var(--card) 主卡片纯白表面
    card2: "#edf2fa"       # var(--card2) 次级表面（色相微偏冰蓝）
    card3: "#e1eaf6"       # var(--card3) 三级控件表面
    fg: "#1e293b"          # var(--fg) 深石板正文
    fg-strong: "#0f172a"   # var(--fg-strong) 强强调墨色
    dim: "#55657d"         # var(--dim) 辅助文字 (>= 4.5:1 on card & card2)
    accent: "#2563eb"      # var(--accent) 晴空蓝强调色
    up: "#d92d20"          # var(--up) 朱砂红涨（微偏暖红防白底发粉）
    down: "#15803d"        # var(--down) 翠竹绿跌（提升白底可读对比度）
    warn: "#b45309"        # var(--warn) 深琥珀警示色
    danger: "#c5221f"      # var(--danger) 危险主色
  eyecare:
    bg: "#f2ece0"          # var(--bg) 松烟宣纸底
    card: "#faf6ed"        # var(--card) 温润纸面
    card2: "#ece4d4"       # var(--card2) 次级暖纸
    card3: "#e1d7c3"       # var(--card3) 三级暖纸
    fg: "#3b3124"          # var(--fg) 松烟墨色
    accent: "#9a6324"      # var(--accent) 琥珀棕强调色
    up: "#c23b32"          # var(--up) 印泥红涨
    down: "#267347"        # var(--down) 青松绿跌
```

---

## 3. Typography

全站严格控制在 **3 套语义字栈** 与 **4 档核心字阶**，且所有业务插件必须采用 `rem` 相对单位，保证根字号三档切换（`html[data-fs="sm|md|lg"]` = `87.5% | 100% | 112.5%`）全站等比生效，禁止插件根节点写死 `font-size: 15px` 等固定像素字号。

- **金融数字铁律**：价格、涨跌幅、金额、打分、排名、时间戳强制开启 `font-variant-numeric: tabular-nums`（右对齐数字列配合 `--font-num` 或 `--font-mono`），杜绝盘中跳价引起水平抖动。
- **最小可读字号底线**：主屏数据与徽章目标不低于 `0.6875rem`（标准档 `11px`）；清理存量 `0.5rem–0.58rem`（`8px–9.3px`）超微字号，严禁在任何新增或重构代码中写 `< 0.6875rem`。

```yaml
typography:
  families:
    ui: "var(--font-ui)"       # Google Sans, Roboto, Segoe UI, PingFang SC, Microsoft YaHei
    num: "var(--font-num)"     # Roboto, Google Sans, Microsoft YaHei (tabular-nums)
    mono: "var(--font-mono)"   # Roboto Mono, JetBrains Mono, Cascadia Code, Consolas
  scale:
    kpi-hero:
      fontSize: "1.5rem"       # 24px（盘中恐慌分/大霄温度等核心单值可至 2.15rem-2.55rem）
      fontWeight: 700
      lineHeight: 1.15
      fontFeature: "tabular-nums"
    section-title:
      fontSize: "0.9375rem"    # 15px 卡片/分区主标题
      fontWeight: 700
      lineHeight: 1.35
    body-data:
      fontSize: "0.8125rem"    # 13px 表格数据、正文与标准控件（壳默认 0.875rem）
      fontWeight: 400
      lineHeight: 1.5
    meta-badge:
      fontSize: "0.6875rem"    # 11px 表头列名、胶囊徽章、时间戳（全站字号底线）
      fontWeight: 600
      lineHeight: 1.35
```

---

## 4. Layout & Spacing

- **密度联动间距**：优先消费 `--d-gap`（紧凑 `8px` / 标准 `12px` / 舒适 `14px`）、`--d-pad`、`--d-pad-sm`、`--d-cellpad`。
- **容器查询优先（Container Queries First，Baseline Widely Available）**：由于右侧 AI 抽屉（`400px`）与分屏模式会大幅压缩主舞台宽度而视口 `100vw` 不变，各插件顶层舞台容器（如 `.sel-card`、`.rv-card-root`、`.it-card`、`.dx-root`、`.val-root`、`.cp-wb`、`.sector-card`）应声明 `container-type: inline-size`（注意：仅在不含 `position: fixed` 全屏子模态框或已将模态框挂载到 `body`/独立层的容器上开启，避免创建 fixed 包含块），内部多列 KPI 与左右双栏优先按 `@container (max-width: ...)` 折行。
- **单一纵向滚动与零 CLS**：普通分析页遵循 `#stage` 外层单一滚动，避免卡片内嵌套双滚动条（虚拟列表与主从分栏工作台除外）；异步块必须给最小高度或静态骨架占位，严禁加载前后高度塌陷跳动。

```yaml
layout:
  rail-width: "52px"           # var(--rail)
  ai-dock-width: "400px"       # var(--ai-dock-w)
  topbar-min-height: "44px"    # 同壳子标签停靠顶栏统一高度
  container-breakpoints:
    wide-split: "1080px"       # 双栏主从/双图并排折行阈值
    medium-grid: "840px"       # 5-6 列 KPI 折为 3 列阈值
    compact-stack: "640px"     # 全面单列堆叠阈值
```

---

## 5. Elevation & Depth

层级通过“表面色阶差 + `1px` 细描边 + 顶部 `1px` 微高光（`--card-hairline`）”表达，阴影克制，严禁嵌套重投影：

- **L0 舞台底（`--bg`）**：承载顶层环境微光 `--page-glow`。
- **L1 业务卡片（`--card`）**：`border: 1px solid var(--line)` + `box-shadow: var(--shadow-card), var(--card-hairline)`，强制 `--card-blur: none`（禁止在卡片本体写 `backdrop-filter` 或低于 `92%` 不透明度的漏底背景）。
- **L2 卡内嵌块/表头（`--card2` / `--card3`）**：用于分段开关底槽、吸顶表头、KPI 子块，零外部阴影。
- **L3 临时浮层/抽屉/横幅（`--surface-glass`）**：使用 `--shadow-pop` + `backdrop-filter: var(--pop-blur)`（护眼主题自动解析为 `none`）；插件卡片内部 `z-index <= 200`，全站浮层严格使用 `--z-*` 官方层级变量。

---

## 6. Shapes

圆角随主题性格与字号密度档（`--d-radius-scale`）自动派生，组件严禁硬编码 `border-radius: 12px` 等裸像素：

```yaml
shapes:
  radius-sm: "var(--radius-sm)"     # 6px(dark) / 7px(light) / 5px(eyecare) · 按钮、输入框、小标签
  radius-md: "var(--radius-md)"     # 12px / 13px / 10px · 标准数据卡片、下拉菜单、浮层
  radius-lg: "var(--radius-lg)"     # 16px / 18px / 14px · 顶栏横幅、模态框、主分区大卡
  radius-pill: "var(--radius-pill)" # 999px · 子标签胶囊、状态徽章、分段切换器
```

---

## 7. Motion & Micro-interaction

动效服务于**空间方位感与操作确认**，严守 `140ms–240ms` 与合成层性能红线：

1. **标准时长与减速曲线**：微交互统一走 `--fx-fast`（`140ms`），面板/浮层/切页过渡走 `--fx-base`（`200ms`），抽屉与指示条滑移走 `--fx-slow`（`240ms`）；入场与状态切换统一采用平滑减速曲线 `--ease-out: cubic-bezier(0.22, 1, 0.36, 1)`，严禁 `ease-in` 与散落硬编码 `ms/s`。
2. **仅动画合成层属性**：只允许对 `transform`、`opacity`、`clip-path`（及轻量描边/底色反馈）做过渡；**严禁 `transition: all`**，严禁对 `width`、`height`、`left`、`top`、`margin` 做过渡（进度条/评分条/热度条律动统一改用 `transform: scaleX(...)` + `transform-origin: left center`，或直接即时更新无布局过渡）。
3. **禁无意义空转动画**：除明确处于加载中的 Spinner（`760ms–880ms`）与实盘采集中状态点外，禁止常驻无限呼吸、弹跳或闪烁循环。
4. **双通道彻底降级**：所有动画与位移/缩放过渡必须在 `html[data-userfx="off"]` 与 `@media (prefers-reduced-motion: reduce)` 下彻底归零（`animation: none; transition: none`），包括顶栏快讯与龙队异动横幅，不留漏网选择器。

```yaml
motion:
  fx-fast:
    duration: "140ms"
    timingFunction: "cubic-bezier(0.22, 1, 0.36, 1)"
  fx-base:
    duration: "200ms"
    timingFunction: "cubic-bezier(0.22, 1, 0.36, 1)"
  fx-slow:
    duration: "240ms"
    timingFunction: "cubic-bezier(0.32, 0.72, 0.24, 1)"
```

---

## 8. Voice & Content Strategy

- **直给结论与口径**：标题与标签用平实中文直指业务含义（如「入选至今」「5分涨速」「去头广度」），不写自夸修饰词或英文大写眉标。
- **缺数诚实显缺**：无数据统一显示 `—` 并置 `--dim`，数据偏旧显式挂琥珀色 `stale` 时间戳胶囊，禁止用 `0.00%` 混淆缺数。
- **操作必有回显**：异步刷新、切换插槽、保存配置、复制提示词均须有按钮 `:active` 反馈与 `panel:toast` 或内联状态回显，禁用 `window.confirm()`（破坏性小操作采用二次点击 `armed` 确认态）。

---

## 9. Components

- **同壳顶栏（Docked Topbar）**：支持二级子标签停靠的页面顶栏保持 `min-height: 44px`、`padding: 6px 12px`、胶囊控件高 `26px–28px`，左右功能区对齐不跳行。
- **按钮与分段开关（Buttons & Segmented Controls）**：一个功能区最多 1 个主强调按钮（`--accent-bg` + `--accent-ink`）；模式/周期/池子切换使用连体分段槽（`.seg` / `.pv-tabs`），避免散落一排独立描边按钮墙。
- **浮层与菜单（Popovers & Anchor Positioning）**：
  - 渐进增强接入原生 Popover API 与 CSS Anchor Positioning：由于 CSS Anchor Positioning 属于较新特性，**严禁无条件对浮层写 `inset: auto; margin: 0`**（在不支持锚点定位的环境中会导致浮层飞到 `(0,0)`）；所有锚点定位规则必须包裹在 `@supports (position-area: block-end)` 或 `@supports (top: anchor(bottom))` 内，并保留轻量坐标回退与现有互斥关闭、`Esc`/点空白关闭契约。
  - 无完整键盘方向键导航实现的按钮组浮层不得滥标 `role="menu"` / `aria-haspopup="menu"`。
- **徽章与标签（Badges & Pills）**：同一表格行内高饱和彩色徽章控制在核心评级/主线阶段与关键排雷警示两类以内，其余辅助说明退回中性 `--card2` 弱描边样式。
- **原生表单控件**：复选框、单选框与滑块优先使用原生语义元素配合 `accent-color: var(--accent)` 或 `.pv-range` / `.pv-switch` 公共样式，保证键盘可达与 `:focus-visible` 外环清晰。

---

## 10. Do's and Don'ts

### Do's
- 全部颜色走 `themes.css` 语义变量，半透明一律用 `color-mix(in srgb, var(--token) N%, transparent)`。
- 多列卡片与双栏工作台在安全容器上开启 `container-type: inline-size`，用 `@container` 适配 AI 抽屉开合与窄分屏。
- 条形进度/评分填充若需平滑过渡，统一用 `transform: scaleX()` 替代 `transition: width`。
- 新增 Canvas / SVG 图表必订 `subscribeTheme()` / `panel:theme-change` 并在 `unmount()` 清理。

### Don'ts
- **严禁**裸写 `#hex`、`rgb()`、`rgba()`、`hsl()`，严禁用 `in oklch` 动态混中性色，或写 `[data-theme="dark|light|eyecare"]` 分支。
- **严禁**写 `transition: all`、硬编码非零 `ms/s`，或在卡片本体开启 `backdrop-filter` 毛玻璃。
- **严禁**私自覆写 `::-webkit-scrollbar` / `scrollbar-color`、写死卡片内 `z-index > 200`、跨插件 `import` 或使单文件超过 `600` 行。
- **严禁**新增 `< 11px`（`0.6875rem`）的超微字号，或在插件根节点写死像素字号阻断全站字阶缩放。

---

## 11. 本轮四阶段改造路线与验收门禁

1. **阶段 0（基线盘点与设计契约落盘）**：接入项目技能 `.agents/skills/modern-web-guidance/`，落盘本 `docs/DESIGN.md`。
2. **阶段 1（配色与层级 Token 微调）**：在 `app/web/themes.css`、`app/web/themes/derive.js`、`themes/schema/derive_rules.json`、`themes/tools/validate_theme.py` 同步引入色相偏移阶梯、`color-scheme` 与 `--warn-ink / --danger-ink` 对比度增强，并在 `base_craft.css` 无损覆盖壳层 `.scrim` 裸色；通过 `validate_theme.py --all --strict` 与主题守门全套单测。
3. **阶段 2（动效系统收敛）**：在 `themes.css` 与 `base_craft.css` 统一 `--fx-fast(140ms) / --fx-base(200ms) / --fx-slow(240ms)` 与 `cubic-bezier(0.22, 1, 0.36, 1)`，补齐龙队横幅 `userfx="off"` / `prefers-reduced-motion` 降级；清理高频页硬编码过渡时长与布局属性（`width/left`）过渡，收紧 `tools/theme_guard_baseline.json` 棘轮。
4. **阶段 3 & 4（高频页按批布局现代化与实机验收）**：按 `selection -> review -> intraday -> daxiao/valuation -> concept/sector` 分批接入 `@container` 容器查询、修复 `.it-sec` 错误嵌套模糊与 `sector` 固定像素字阶、渐进升级浮层锚点定位；每批独立测试与本地提交，最后重启 `:8810` 实机多态验收。
