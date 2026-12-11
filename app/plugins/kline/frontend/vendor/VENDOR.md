# K 线弹窗静态资源清单（VENDOR.md）

> 批 2b · 2026-12-03：自 `engine/web` 收编入 `app/plugins/kline/frontend/`（8810 不再挂载 `/legacy` 与根静态）。
> 2026-12-11：旧版 K 线引擎（`jquery.min.js`、`hqchart.umychart.min.js`、`frontend/legacy/*` 与 `legacy_modal.js` / `legacy_panels.js` / `labels_layer.js` / `score_strip.js`）已彻底退役并物理删除；工作台统一运行 `frontend/v2/`，仅保留以下 2 个 LightweightCharts 静态库。

## 一、现役第三方库（`frontend/vendor/`）

| 文件名 | 库与版本 | 许可证 | 大小 | SHA-256 | 本地补丁说明 |
|---|---|---|---|---|---|
| `lightweight-charts.standalone.production.js` | TradingView Lightweight Charts v5.2.1 | Apache-2.0 | 197,922 B | `e21cc5caa0226ef30bd8549c50b9ef926615f2a4ee6b4e486353477a55f598cf` | 无（上游原版） |
| `lightweight-charts-drawing.umd.js` | lightweight-charts-drawing（UMD 定制构建） | Apache-2.0 衍生 | 217,474 B | `d9874ad730f5193d5c2baedcf01d4bbd74aebcb944b1bc8db1f375fe4858dee4` | **有 2026-11-11 / 2026-11-12 本地补丁**：① `DrawingManager` options 新增 `volumeProfileBars`（`coords.vpBars`）供区间筹码用 1m 精细分档；② 价值区价格范围只统计有成交量 bars，防零量极值撑高背景框 |

## 二、已退役资产说明（2026-12-11）

- 已移除 `jquery.min.js`（87,533 B）、`hqchart.umychart.min.js`（3,815,736 B）、`frontend/legacy/{kline_lc,kline_quote5,kline_f10,kline_order}.js`、`frontend/legacy/modal.{html,css}` 及 `frontend/{legacy_modal,legacy_panels,labels_layer,score_strip}.js`（合计 12 文件、4.49 MiB）。
- `v2/index.js` 按需加载上述 2 份 LightweightCharts 脚本，分时图由自研零依赖 2D Canvas 引擎 `v2/chart_intraday.js` 渲染；工作区外部 `engine/web/` 原档保持只读不动。
