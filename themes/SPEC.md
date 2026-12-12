# 作战面板 v2 · 主题系统 v2 正式规范（Theme System v2 Spec）

> **唯一正本**：本文件同时服务于 **零代码用户、外部主题贡献者、业务插件开发者与 AI 主题生成器**。
> 主题生态独立位于顶层 `themes/` 目录，零 `import app.*` 依赖；默认以 **`.zip`（或 `.paneltheme.zip`）压缩包**分发，用户可在「左下角设置 → 主题风格 → 导入主题包 (.zip)」一键导入启用。

---

## 0. 五分钟速通卡（零代码也能用）

1. **普通用户装主题**：打开面板左下角 **设置 ⚙ → 主题风格 → 点击「导入主题包 (.zip)」**，选择主题压缩包即可自动体检并启用（不满意点右上角 `✕` 一键卸载，内置 3 套永久受保护）。
2. **5 分钟做一套 L1 新主题（零 CSS / 零 JS）**：
   - 复制 `themes/templates/l1-minimal/` 为 `themes/packs/<你的英文slug>/`；
   - 只改 `theme.json` 里的 `id`、`name`、`base`、`preset` 和 `colors` 4 个核心色（`bg / card / fg / accent`）；
   - 运行一键体检：`python themes/tools/validate_theme.py --pack themes/packs/<slug>`；
   - 运行 3 秒演示预览：`python tools/start_panel.py --demo --reuse-demo`，浏览器打开 `http://127.0.0.1:8810/v2/?theme=<slug>`；
   - 打包分发：`python themes/tools/pack_theme.py themes/packs/<slug>` 生成 `.paneltheme.zip`。

---

## 1. 核心铁律与「事事有回应」原则

1. **A 股红涨绿跌铁律**：`--up` 必须偏红（涨）、`--down` 必须偏绿（跌），永不互换；涨跌停高亮只能用金/紫描边或角标，不得改红涨绿跌本体。
2. **静态数据锐利可读**：正文 `--fg` 在 `--card` 与 `--bg` 上的 WCAG 对比度必须 `>= 4.5:1`；数字列强制等宽 `tabular-nums`，严禁呼吸/抖动/模糊/3D 倾斜。
3. **60fps 性能红线**：卡片本体禁止大面积毛玻璃（`--card-blur: none`），毛玻璃仅限抽屉/弹窗/浮层（`--pop-blur`）；K 线动效跑在独立低频叠层，拖拽缩放瞬间清屏让路。
4. **事事有回应（交互反馈铁律）**：所有点击、切换、导入、删除、刷新、收藏、拖拽、K 线选点与报错都必须有清晰即时的视觉/状态回显，**严禁静默吞错或无反馈死点**。
5. **零裸色与真继承**：引擎、公共 CSS、业务插件与 L2 脚本均严禁裸写 `#hex` / `rgb()` / `rgba()`；浅色主题通过 `[data-theme-base="light"]` 真继承完整浅色基座，杜绝暗色残影。

---

## 2. 目录架构、`.zip` 分发与 4 源热插拔

```text
panel-v2/
├── app/web/themes/              # 【核心引擎 · 仅 core 维护】engine.js / derive.js / base_craft.css
└── themes/                      # 【独立主题子项目 · 未来可一键拆独立主题商店仓】
    ├── README.md                # 3 分钟上手指南
    ├── SPEC.md                  # 本规范（唯一正本）
    ├── schema/
    │   ├── theme.v2.schema.json # Draft 2020-12 JSON Schema（IDE 自动补全 + AI 结构约束）
    │   ├── tokens.catalog.json  # 官方 60+ 语义 Token 中文词典
    │   └── derive_rules.json    # 4 核心色 -> 60+ 语义色的跨语言确定性 sRGB 混色公式
    ├── templates/
    │   ├── l1-minimal/          # L1 单文件起步模板（仅 theme.json，零 CSS/JS）
    │   └── l2-full/             # L2 高定模板（+ 可选 tokens.css / fx.js）
    ├── packs/                   # 内置 3 套（dark / light / eyecare）+ 社区主题包
    └── tools/
        ├── validate_theme.py    # 纯 Python stdlib 一键体检工具（CI / 导入 / 本地共用）
        └── pack_theme.py        # 一键打包 <id>-<version>.paneltheme.zip
```

### 4 源发现优先级（高覆盖低；内置 3 套不可被用户源覆盖）
1. `env`：环境变量 `PANEL_V2_THEMES_DIR`（支持 `os.pathsep` 分隔多个外部目录，方便独立仓联调）；
2. `user`：`<OUT_DIR>/themes/`（默认 `<WS>/data/panel_v2/themes/`，设置页 `.zip` 导入落盘区，不污染 git）；
3. `repo`：`themes/packs/`（本仓库内置与官方收录主题）；
4. `legacy`：`app/web/themes/packs/`（仅 Phase 1–2 兼容回退，Phase 3 摘除）。

### `.zip` 压缩包规范（默认分发格式）
- 支持 `.zip` 与 `.paneltheme.zip`，单包 `<= 2MB`，文件数 `<= 32`，解压后 `<= 20MB` 且压缩比 `<= 20x`；
- 自动兼容 **根目录直接放 `theme.json`** 或 **单层文件夹 `<id>/theme.json`** 两种打包方式；
- 后端导入接口 `POST /api/themes/import` 经 CSRF 守卫、防 Zip Slip、自动运行 `validate_theme.py` 全量体检；含 L2 JS 脚本时首次返回 `needs_js_confirm: true`，由用户明确确认信任后再落盘。

---

## 3. 三层渐进式 `theme.json`（反配置地狱）

合并优先级从低到高：`base 基座 → 全局 preset → 分区 preset → 单键覆写 → 可选 tokens.css`。

| 层级 | 需要文件 | 必填字段 | 适用人群 |
|---|---|---|---|
| **第 1 层 · L1 极简速通** | 仅 1 个 `theme.json` | 5 顶层键：`schemaVersion`、`id`、`name`、`base`、`colors.{bg,card,fg,accent}`（`preset` 可选，默认随 `base`） | 零代码主人 / 5 分钟出主题 / AI 生成 |
| **第 2 层 · L1 按需精调** | 仍仅 1 个 `theme.json` | 在第 1 层基础上，按需加 `ui` / `motion` / `kline` 任意子字段 | 混搭材质、滚动条、等待图腾、K 线风格 |
| **第 3 层 · L2 旗舰高定** | `theme.json` + 可选 `tokens.css` / `fx.js` / `kline.js` | 声明 `tokens: "./tokens.css"` 与/或 `scripts: { fx, kline }` | 独家粒子/背景/K 线动效高定主题 |

> **跨语言确定性 sRGB 派生**：`colors` 经 `themes/schema/derive_rules.json` 的纯 sRGB 数值公式直接生成标准 `#rrggbb` 与 `rgba(...)` 写入 `<style data-theme-pack-derived>`，彻底规避 Chromium `color-mix()` 返回 `color(srgb ...)` 导致 LightweightCharts v5 解析异常的问题。

---

## 4. 七大模块完整预设清单与状态总表

> 状态徽章：`✅ P1已生效`（当前版本立即可用）｜ `🚧 P2/P3/P4待接入`（可先按规范写入 `theme.json`，底座对应阶段升级后自动点亮）

### 4.1 全局一键风格（`preset`）
| 枚举值 | 中文气质 | 联动默认搭配 | 状态 |
|---|---|---|---|
| `obsidian` | 琉璃暗夜 | 曜石底 + 顶高光 + 星尘 + 琉璃 K 线 + 像素阵 | ✅ P1已生效（基础） / 🚧 P2全联动 |
| `silk` | 晴雪丝绸 | 瓷白底 + 柔和圆角 + 晴空光斑 + 水波涟漪 + 双环星轨 | ✅ P1已生效（基础） / 🚧 P2全联动 |
| `paper` | 松烟暖纸 | 宣纸微纹 + 双细框 + 暖尘 + 淡墨圈 + 水墨 K 线 | ✅ P1已生效（基础） / 🚧 P2全联动 |
| `cyber` | 赛博量化终端 | 切角 + 霓虹边 + 赛博格 + 雷达扫描 + 霓虹流光 K 线 | 🚧 P2待接入 |
| `gold` | 黑金私行 | 利落微方 + 鎏金倒角 + 细金滚条 + 黑金罗盘 | 🚧 P2待接入 |
| `ink` | 水墨丹青 | 宣纸肌理 + 东方衬线标题 + 印章侧栏 + 水墨筹码山峰 | 🚧 P2待接入 |
| `galaxy` | 星河巡礼（旗舰） | 闪烁星空底 + 星河均线云带 + 四象吸金黑洞 + 星空展开过场 + 超新星点击爆炸 | ✅ P2已生效 |

### 4.2 主页面、通用组件与侧边栏（`ui`）
| 字段 | 可选枚举（人话效果） | 状态 |
|---|---|---|
| `ui.surface` | `obsidian` / `silk` / `paper` / `cyber` / `matte` | ✅ 基础顶光 / 🚧 纹理预设(P2) |
| `ui.corner` | `round`(圆润) / `soft`(大圆角) / `sharp`(微方) / `chamfer`(赛博切角·零filter不裁下拉) / `double`(宣纸双框) | ✅ 圆角 / 🚧 切角双框(P2) |
| `ui.cardEdge` | `hairline`(1px顶高光) / `neon-rim`(霓虹亮边) / `ink-frame`(宣纸双线) / `gold-bevel`(黑金倒角) / `flat`(平边) | ✅ 顶高光 / 🚧 其余(P2) |
| `ui.cardHover` | `spotlight`(伪元素聚光灯·不抹纹理) / `lift`(微抬升) / `rim-glow`(边线辉光) / `tilt-lite`(KPI微3D<=2.5°·自动跳过表格/Canvas) / `none` | ✅ 聚光灯 / 🚧 其余(P2) |
| `ui.displayFont` | `sans`(现代无衬线) / `serif`(东方衬线·仅大标题) / `mono-tech`(科技等宽) | ✅ 三字栈 / 🚧 标题体(P2) |
| `ui.scrollbar` | `sleek`(极细胶囊) / `neon-line`(霓虹细轨) / `ink-bar`(方角墨条) / `gold-rod`(黑金细柱) | ✅ P1统一变量落地 / 🚧 预设切换(P2) |
| `ui.controlStyle` | `pill`(温润胶囊) / `cyber-notch`(赛博棱角) / `ink-seal`(国风方印) / `gold-bevel`(黑金圆盘) | ✅ P1基础滑块开关 / 🚧 预设切换(P2) |
| `ui.railStyle` | `solid`(实心卡底) / `glass`(柔雾玻璃) / `tinted`(主题微染) / `cyber-edge`(暗底霓虹边) | ✅ 实心底板+顶层防裁切Tip(P1) / 🚧 其余(P2) |
| `ui.railIndicator` | `pill-bar`(胶囊+左竖条) / `neon-beam`(霓虹光柱) / `ink-stamp`(印章底框) / `gold-notch`(黑金切角) / `line-only`(细轨) | ✅ `pill-bar` / 🚧 其余(P2) |
| `ui.quadrantFx` | `classic`(经典气泡) / `blackhole`(四象图吸金板块黑洞吸积盘·纯GPU CSS旋转零JS开销) | ✅ P2已生效 |

### 4.3 切换动画、等待图腾与全域交互（`motion`）
| 字段 | 可选枚举（人话效果） | 状态 |
|---|---|---|
| `motion.pageTransition` | `rise`(上浮5px) / `fade`(纯淡入) / `scale-pop`(微缩弹入) / `slide-x`(轻侧滑8px) / `cyber-scan`(冷光扫入) / `starfield-warp`(星空展开0.58s) | ✅ `rise` / `starfield-warp`(P2已生效) |
| `motion.themeSwitch` | `circle-reveal`(View Transitions 鼠标圆心扩散) / `diagonal-wipe`(斜切扫幕) / `crossfade`(柔和淡切) / `none`(瞬切) | 🚧 P2待接入 |
| `motion.loaderTotem` | `px-matrix`(像素阵) / `kline-bars`(K线律动) / `orbital-ring`(双环星轨) / `radar-sweep`(量化雷达) / `ink-ripple`(淡墨晕) / `gold-compass`(黑金罗盘) | ✅ `px-matrix` / 🚧 6图腾库(P2) |
| `motion.pulseBar` | `comet`(渐变彗星) / `laser`(霓虹激光) / `ink-brush`(水墨笔锋) / `gold-shimmer`(流金扫光) / `minimal`(极简细线) | ✅ `comet` / 🚧 其余(P2) |
| `motion.bgFx` | `stardust`(星尘) / `pixel-lattice`(磁力点阵) / `silk-orbs`(晴空光斑) / `paper-dust`(暖纸微尘) / `cyber-grid`(赛博雷达格) / `starfield`(闪烁星空) / `none`(纯静底) | ✅ 双画布引擎 + `starfield`(P2已生效) |
| `motion.clickFx` | `spark-ripple`(星屑波纹) / `water-double`(双层水波) / `ink-ring`(淡墨单圈) / `pixel-burst`(像素迸射) / `cyber-spark`(赛博火花) / `supernova`(超新星爆炸) / `none` | ✅ 全视口点击+估值iframe桥 + `supernova`(P2已生效) |
| `motion.cursorFx` | `default`(系统原生光标) / `comet`(星芒彗核针尖 + 彗星尾迹，悬停按钮变旋转星芒，进输入框/K线画布自动退回系统光标) | ✅ `comet`(P2已生效) |
| `motion.soundPack` | `off`(默认强制静音) / `glass-tap` / `cyber-tick` / `ink-wood` / `gold-chime`（纯 Web Audio 合成，需用户手动开启） | 🚧 P3预留口 |

### 4.4 K 线与分时 7 大分支（`kline`）
> **跟随主题 vs 手动覆盖**：K 线面板视觉选项默认 `'auto'`（随主题联动）；用户主动在 K 线「图层」选定具体样式时锁定个人选择不被换肤冲掉，面板顶部提供一键「全部恢复随主题」。主题**严禁修改** MA 周期、指标开关、复权等业务配置。

| 分支 | 字段与可选枚举 | 状态 |
|---|---|---|
| **一键预设** | `kline.preset`: `glass` / `vol` / `cyber` / `gold` / `ink` / `classic` | 🚧 P2待接入 |
| **画布 `canvas`** | `bg`: `horz`/`dots`/`grid`/`none`/`blueprint`/`scanline`/`starfield`；`glow`: `soft`/`off`/`aurora`/`vignette`；`crosshair`: `subtle`/`sharp`/`accent`/`dynamic`；`splitter`: `hairline`/`glow`/`neon` | ✅ 前4背景 + `starfield`(P2已生效) |
| **蜡烛 `candles`** | `style`: `glass`/`vol`/`classic`/`neon`/`lux`/`ink`；`radius`: `none`/`sm`/`md`/`capsule`；`volBreath`: `true`/`false`；`limitMark`: `off`/`rim`/`glow`/`badge`；`lastPrice`: `line`/`orb`/`pulse`/`off` | ✅ 琉璃/量能/经典图元 / 🚧 接线与增强(P2-P3) |
| **成交量 `volume`** | `barShape`: `capsule`/`rect`/`pillar`/`needle`；`doubleVol`: `band`/`halo`/`both`/`off`；`virtualVol`: `dashed`/`breathe`/`off`；`maLines`: `smooth`/`orb`/`straight` | ✅ 胶囊/方柱/倍量带 / 🚧 增强(P2-P3) |
| **均线与云带 `trends`** | `lineStyle`: `depth`/`slope`/`classic`/`neon`；`cloud`: `silk`/`vgrad`/`hatch`/`ink`/`aurora`/`galaxy`/`off`；`cloudMotion`: `off`/`shimmer`(柔和流光)/`stream`(动态星河<=44星粒·24fps)；`crossPulse`: `off`/`ring`；`bollSqueeze`: `static`/`breathe`/`off` | ✅ 静态云带 + `galaxy`动态星河(P2已生效) |
| **筹码峰 `chips`** | `style`: `spline`/`bars`/`step-glow`/`neon`/`ink`；`ghost`: `dashed`/`silhouette`/`off`；`poc`: `orb`/`beam`/`line`；`coreRail`: `solid`/`glow`/`off`；`morph`: `off`/`fast`/`smooth`；`capsule`: `glass`/`classic`/`minimal` | ✅ 样条/方柱/10日幽灵 / 🚧 多形态(P2)+Morphing(P3) |
| **分时与副图 `intraday`** | `areaFill`: `off`/`soft`/`aurora`；`lineGlow`: `off`/`soft`/`neon`；`livePulse`: `off`/`orb`/`pulse`；`volDiff`: `normal`/`subtle`/`vivid`；`subStyle`: `follow`/`glass`/`neon`/`ink`/`classic` | 🚧 P2静态 / P3脉搏 |
| **K 线交互 `interaction`** | `candleClick`: `off`/`highlight`/`ring`/`spark`；`magnetSnap`: `off`/`ring`；`rangeMeasure`: `glass`/`neon-corners`/`classic`；`transition`: `none`/`fade`/`scan`/`shutter`（壳层永不对 Canvas 盲放烟花，由 K 线语义精准触发） | 🚧 P3待接入 |

---

## 5. 四档动效降级与 L2 安全双熔断

| 维度 | `off` / 系统减少动态 | `light`（轻） | `mid`（标准·默认） | `vivid`（粒子+） |
|---|---|---|---|---|
| 过渡时长 `--fx-*` | `0ms` | `90/110/120ms` | `120/170/200ms` | `120/170/200ms` |
| 静态主题材质/滚动条/K线静态风格 | 全保留 | 全保留 | 全保留 | 全保留 |
| 背景场 `#fx-bg` 与点击粒子 `#fx-burst` | 关闭清屏 | 关闭清屏 | 开启（粒子<=24） | 全开（粒子<=48） |
| K 线云带流光 / 筹码 Morphing / 点击脉冲 | 关（纯静态高亮） | 关（轻收放环） | 流光15fps + 90ms形变 | 微粒20fps + 150ms形变 + 拖拽瞬间让路 |

- **L2 脚本安全边界**：`scripts.fx`（导出 `createThemeFx`）与 `scripts.kline`（导出 `createKlineFx`，Phase 4 开放）单文件 `<= 400` 行，零裸色、必须实现 `destroy()`、禁止网络/存储/DOM 注入危险 API，运行期实行 **双熔断（累计抛错 >= 3 次 OR 连续 3 帧 > 4ms 自动卸载回退 L1 并弹中文提示）**。

---

## 6. 《新页面/新功能出生即主题合规契约》（8 条硬规矩）

所有新建业务插件及页面重构（如 `news`、以及已清零整改的 `valuation` / `daxiao`）从第一行代码起必须遵守，由 `app/core/theme_guard.py` + `tools/theme_guard_baseline.json` 双向棘轮自动守门（**新插件零豁免**）：

1. **零裸 `#hex`**：颜色一律走 `themes.css` 语义变量（仅允许极少数登记的固定多序列图表调色板）。
2. **零裸 `rgb()/rgba()/hsl()`**：半透明一律用 `color-mix(in srgb, var(--token) N%, transparent)` 或语义 `-bg` token。
3. **禁私造滚动条**：全站由 `base_craft.css` 统一提供主题化滚动条，插件内禁写 `::-webkit-scrollbar` / `scrollbar-color`（同源独立 iframe 皮肤桥如 `valuation/frontend/skin.js` 除外，且必须引用 `var(--sb-*)`）。
4. **动效时长与阴影走变量**：`transition` 走 `var(--fx-fast|base|slow)` + `var(--ease-*)`，卡片阴影走 `var(--shadow-card), var(--card-hairline)`，浮层走 `var(--shadow-pop)` + `var(--pop-blur)`。
5. **禁写死具体主题名**：严禁写 `[data-theme="light|dark|eyecare"]`，明暗分流统一用 `[data-theme-base="light|dark"]`。
6. **变量全部有定义**：引用无兜底 `var(--xxx)` 必须登记在 `themes.css` / `shell.css` / `tokens.catalog.json` 或本文件定义。
7. **Canvas / 图表必订主题事件**：含 `<canvas>` 或图表库的插件必须订阅 `panel:theme-change`（常规插件推荐 `import { subscribeTheme } from '/web/shared/theme.js'`，Node 直测模块可直接监听 `document.addEventListener('panel:theme-change', ...)`）并在 `unmount()` 退订。
8. **受控层级与公共反馈**：插件内禁裸写 `z-index > 200` 压过壳层特效/抽屉；操作反馈可一行派发 `document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: '...' } }))` 弹出全站统一 Toast。

---

## 7. Copy-Paste 完整 L1 示例 & AI 主题生成提示词

### 深色 L1 示例（单文件 `theme.json`）
```json
{
  "$schema": "../../schema/theme.v2.schema.json",
  "schemaVersion": 2,
  "id": "cyber-quant",
  "name": "赛博量化终端",
  "base": "dark",
  "preset": "cyber",
  "author": "your-name",
  "version": "1.0.0",
  "badge": "高反差深色",
  "description": "深空夜蓝底、霓虹青强调与高对比红涨绿跌。",
  "colors": {
    "bg": "#070b14",
    "card": "#0d1526",
    "fg": "#e2f1ff",
    "accent": "#22d3ee",
    "up": "#ff5c72",
    "down": "#2ce68a"
  }
}
```

### 浅色 L1 示例（单文件 `theme.json`）
```json
{
  "$schema": "../../schema/theme.v2.schema.json",
  "schemaVersion": 2,
  "id": "ink-celadon",
  "name": "水墨丹青",
  "base": "light",
  "preset": "ink",
  "author": "your-name",
  "version": "1.0.0",
  "badge": "东方浅色",
  "description": "宣青底色、松墨文字、石青强调与朱砂红涨竹青绿跌。",
  "colors": {
    "bg": "#eef2ee",
    "card": "#f8faf7",
    "fg": "#1f2b2a",
    "accent": "#2c6e78",
    "up": "#c83e37",
    "down": "#2b7a5b"
  }
}
```

### AI 主题生成标准提示词（可直接复制喂给任意 AI）
> 请按 `themes/SPEC.md` 与 `themes/schema/theme.v2.schema.json` 为作战面板 v2 生成一套 L1 单文件 `theme.json` 主题包：
> 1. 仅输出符合 `schemaVersion: 2` 的合法 JSON，不手写 `tokens.css` 或 `fx.js`；
> 2. 严守 A 股红涨（`colors.up` 偏红）绿跌（`colors.down` 偏绿），确保 `colors.fg` 在 `colors.card` 与 `colors.bg` 上 WCAG 对比度 `>= 4.5:1`；
> 3. 所有 `preset / ui / motion / kline` 枚举严格取自 `theme.v2.schema.json`，不编造字段名；
> 4. 生成后用 `python themes/tools/validate_theme.py --pack <目录> --strict` 校验并 `pack_theme.py` 打包为 `.paneltheme.zip`。
