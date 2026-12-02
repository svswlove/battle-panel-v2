# K 线弹窗静态资源清单（VENDOR.md）

> 批 2b · 2026-12-03：自 `engine/web` 收编入 `app/plugins/kline/frontend/`（正本仍保留于工作区外 `engine/web`，8810 不再挂载 `/legacy` 与根静态）。

## 一、收编范围决策与文件清单

**决策方案**：仅收编弹窗运行期按固定顺序加载的 **8 个活跃文件（4,997,744 B / 4.77 MiB）**，跳过 `engine/web/vendor/` 中零引用的 3 个历史死文件（`klinecharts.min.js` [KLineChart 9.6.0 Apache-2.0]、`hqchart.main.js`、`hqchart.stock.js`），节省约 2+ MiB 无效体积。

### 1. 第三方库（`frontend/vendor/`）

| 文件名 | 库与版本 | 许可证 | 大小 | SHA-256 | 本地补丁说明 |
|---|---|---|---|---|---|
| `lightweight-charts.standalone.production.js` | TradingView Lightweight Charts v5.2.1 | Apache-2.0 | 197,922 B | `e21cc5caa0226ef30bd8549c50b9ef926615f2a4ee6b4e486353477a55f598cf` | 无（上游原版） |
| `lightweight-charts-drawing.umd.js` | lightweight-charts-drawing（UMD 定制构建） | Apache-2.0 衍生 | 217,474 B | `d9874ad730f5193d5c2baedcf01d4bbd74aebcb944b1bc8db1f375fe4858dee4` | **有 2026-11-11 / 2026-11-12 本地补丁**：① `DrawingManager` options 新增 `volumeProfileBars`（`coords.vpBars`）供区间筹码用 1m 精细分档；② 价值区价格范围只统计有成交量 bars，防零量极值撑高背景框 |
| `jquery.min.js` | jQuery v3.7.1 | MIT | 87,533 B | `fc9a93dd241f6b045cbff0481cf4e1901becd0e12fb45166a8f17f95823f0b1a` | 无（`hqchart.umychart.min.js` 的 `JSNetwork.HttpRequest` 依赖 `$.ajax`） |
| `hqchart.umychart.min.js` | HQChart (`umychart`) | Apache-2.0 | 3,815,736 B | `3961d1851b1e27feff4743ed399208357554ffe31c59104d41b27dc34d2cb7d9` | 无（分时图画布 `#hq_minute` 使用） |

*注：`klinecharts.min.js`（KLineChart v9.6.0, Apache-2.0）仅服务于旧页已停用的 v9 文本块，未收编。*

### 2. 业务弹窗模块（`frontend/legacy/`）

| 文件名 | 大小 | SHA-256 | 职责 |
|---|---|---|---|
| `kline_lc.js` | 512,077 B | `c9829d966adc37ee5487fdcee8fb27ce8bbae4df9ae9a9d9ce241dfe5be12566` | K 线主图、指标、画线、筹码分布与 `window.KLineApp` 主控 |
| `kline_quote5.js` | 28,572 B | `b827815f309fcc99835b83b6dcb87946d2f652a27e839a666f5bbd5bcac4d7e3` | 分时五档盘口与逐笔面板（`#kQuotePanel`） |
| `kline_f10.js` | 47,920 B | `caca87fe85e2517c0a10d4d28151cb3c7c56db0090921b7eabf39d4a47165800` | F10 基本面与公司资料卡（`#kF10Panel`） |
| `kline_order.js` | 90,510 B | `092696b5122b302fdba904d32faddd30109e736179abd8e0f663fd076af018d5` | 弹窗内纸面下单、条件单与标记菜单（`#koMenu`） |

---

## 二、五处已知隐式依赖审查与保留说明

1. **`window.fetch` 全局拦截（`legacy_modal.js`）**：保留并限域。仅在 URL 命中 `/api/(intraday|bars|quote5|volume_profile|kline)/null|undefined`（或 `cur.code=null`）且未带允许后缀时直接返回空 200 JSON 防止报错弹窗；其余请求透明转发 `origFetch`，对其它插件无副作用。
2. **`#klineTitle` 文本观察（`legacy_modal.js` / `labels_layer.js`）**：保留。旧模块 `navList` 切票时固定重写 `#klineTitle` 文本为「名称 代码」，MutationObserver 据此同步高亮列表项与重绘标签层，无需修改旧模块代码。
3. **`panel_theme` / `shell_*` 双套 localStorage（`shell.js`）**：保留。`shell.js` 通过 `lsSetAll` 同步写入两套键，确保插件自绘弹窗与 legacy 弹窗切换主题时颜色一致，互不覆盖业务数据。
4. **`window.KLineApp` 全局对象**：保留。4 个经典 `<script>` 模块之间与 `legacy_modal.js`、`overlay.js`、`labels_layer.js` 的控制流与生命周期强依赖 `window.KLineApp`，`legacy_modal.js` 采用 `async=false` 经典脚本按固定顺序串行装载以保证就绪。
5. **`window.$`（jQuery）与 `window.RVC`（复盘图表）全局**：保留。`$` 仅由 `hqchart.umychart.min.js` 内部 `JSNetwork.HttpRequest` 调用；`window.RVC` 已同步收编至 `app/plugins/review/frontend/vendor/review_chart.js`（懒加载一次并挂全局，卸载只清空挂载容器不冲突）。
