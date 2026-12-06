# kline 插件契约（v0.1）

**插件**：`app/plugins/kline/`（id=`kline`，v0.1.0）
**挂载前缀**：`/api/p/kline`
**数据源**：`data/track_pool.db::kline` + `factor`，只读 `ctx.db_read("track_pool.db")`
**前复权**：`round(原始价 × qfq_scale + qfq_offset, 精度)`；股票/指数 2 位，ETF/场内基金 3 位。

| 新端点 | 旧 8800 | 说明 |
|---|---|---|
| `GET /bars/{ts_code}?limit=120&adjust=qfq` | `GET /api/kline/{ts_code}?period=d&limit=` | 日线 OHLCV + amount；`adjust=qfq/raw` |
| `GET /quote/{ts_code}?adjust=qfq` | `GET /api/quote5/{ts_code}`（部分） | 最新一根 bar；不含盘口五档 |

返回：

```json
{"code":"000001.SH","period":"d","adjust":"qfq","stale":false,
 "warnings":[],"bars":[{"date":"20261021","open":...,"high":...,"low":...,"close":...,"volume":...,"amount":...}],
 "intraday":false,"last_bar_date":"20261021",
 "notice":"仅历史已完成日线；不含当日未收盘 bar 与 yellow/white/AMV 指标"}
```

### 边界字段（v0.1 有意约定）

| 字段 | 类型 | 含义 |
|---|---|---|
| `intraday` | `bool` | 恒为 `false`：响应里不含当日未收盘 bar |
| `last_bar_date` | `str \| null` | `bars` 最后一根的 `date`；无 bar 时为 `null`（无 bar 走 404） |
| `notice` | `str` | 固定文案，声明历史日线子集边界，供前端与调用方展示 |

这三个字段是**追加**的：`code/period/adjust/stale/warnings/bars` 与 bar 内 7 个字段完全不变，旧调用方无需改动。

## v0.1 边界（有意为之，不是未完成的 bug）

kline 插件定位是**历史已完成日线子集**，不是旧 8800 的等价替代：

- 不含当日未收盘 bar。`track_pool.db::kline` 只有已完成日线；旧 8800 会从实时源补当日 bar。
- 不含 `yellow / white / amv / amvMa / amvWhite / chg / amp / turnover` 指标列。指标归 amv 插件所有，kline 不复制、不重算 AMV。
- 不含分时/多周期、盘口五档、板块归属、K 线图交互工具。

补齐当日 bar 需要独立实时行情源接入，属后续版本的事；在此之前，kline 用 `intraday=false` + `notice` 明确暴露边界，调用方据此决定是否切流。旧 8800 不改。

## 壳层入口（前端，2026-12-06 新增）

| 导出 | 壳层调用方 | 参数 | 说明 |
|---|---|---|---|
| `openKlineStandalone` | `shell.js::ctxOpenKline` | `{api, code, name, period, list}` | 单票 K 线弹窗（旧版原样挂载） |
| `openCompareStandalone` | `shell.js::ctxOpenCompare` | `{api, codes:[{code,name}], period?, cols?}` | 多股并列浮窗（`#klineCompare`，叠放键 `compare`） |

`ctxOpenCompare` 不自己造列表：右键那一批由壳的 `klineListOf(node)` 算（与左键开 K 线同一口径），
从点击那只起往后取、不够回绕，整批交给浮窗（防呆上限 300 只）。

同屏几只、按什么顺序取，都由**浮窗顶栏**决定（2026-12-06 主人：「放开 6 只限制，股票太多可以选排序」）：

| 控件 | 取值 | 说明 |
|---|---|---|
| 格数 | 6 / 9 / 12 / 16 | 硬上限 16（4 列 × 4 行）；`kcmp_cap` 持久化 |
| 排序 | 页面顺序 / 涨幅↑↓ / 成交额↓ / 代码↑ | 非「页面顺序」时调 `/api/selection_quotes?codes=` 拿一次批量快照排序（只排序，不当口径源）；取不到就退回页面顺序并在备注条写明 |

列数 1–4（`kcmp_cols`）、周期 7 档（`kcmp_period`）同样持久化。

### 浮窗内交互（2026-12-06）

| 动作 | 行为 | 说明 |
|---|---|---|
| 滚轮 | 缩放视窗（20 根 — 全量） | 光标下的那根保持原位；视窗是**全局**的，所有格同段 |
| 按住拖动 | 平移视窗（往前翻） | 超过 3px 算拖动，随后那一次 click 不开窗 |
| 双击 | 还原（全量、贴最新） | 分时不分与缩放 |
| 左键点格 | 开这只票的单票 K 线 | 发 `panel:open-kline`（与自选卡同一通道） |
| 右键点格 | 全局右键菜单 | 格子带 `data-ctx`，不写 `data-open-kline`（否则拖动也会开窗） |

分时视图固定三件套：价格线（按昨收分色）、均价线（黄）、成交量副图（底部分带，柱高按当日最大分钟量归一）。
