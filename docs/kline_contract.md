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
| `openKlineStandalone` | `shell.js::ctxOpenKline` | `{api, code, name, period, list}` | 单票 K 线弹窗（v2 全视口工作台） |
| `openCompareStandalone` | `shell.js::ctxOpenCompare` | `{api, codes:[{code,name}], period?, cols?}` | 多股并列浮窗（`#klineCompare`，叠放键 `compare`） |

`ctxOpenCompare` 不自己造列表：右键那一批由壳的 `klineListOf(node)` 算（与左键开 K 线同一口径），
从点击那只起往后取、不够回绕，整批交给浮窗（防呆上限 300 只）。

同屏几只、按什么顺序取，都由**浮窗顶栏**决定（2026-12-06 主人：「放开 6 只限制，股票太多可以选排序」）：

| 控件 | 取值 | 说明 |
|---|---|---|
| 组合（行×列） | 拖 4×4 矩阵选，如 `2行×3列` = 6 只 | 2026-12-07 主人照通达信「组合」定的形态；上限 4 行 × 4 列 = 16 只；`kcmp_cols` + `kcmp_cap` 一起落盘 |
| 排序 | 页面顺序 / 涨幅↑↓ / 成交额↓ / 代码↑ | 非「页面顺序」时调 `/api/selection_quotes?codes=` 拿一次批量快照排序（只排序，不当口径源）；取不到就退回页面顺序并在备注条写明 |

组合弹层：按住从一格拖到另一格（算覆盖几行几列，反向拖一样），松手才提交；方向键改行列、回车确定、Esc 只收弹层不关浮窗。只数变了才重拉数据，只换形状（如 2行×2列 → 1行×4列，都是 4 只）只重排。

周期 7 档（`kcmp_period`）、排序（`kcmp_sort`）同样持久化。旧状态 `kcmp_cap=16` + `kcmp_cols=3`（等于 5.33 行）放不进矩阵，读入时收敛成 4 行 3 列 = 12 只。

### 浮窗内交互（2026-12-06）

| 动作 | 行为 | 说明 |
|---|---|---|
| 滚轮 | 缩放视窗（20 根 — 全量） | 光标下的那根保持原位；视窗是**全局**的，所有格同段 |
| 按住拖动 | 平移视窗（往前翻） | 超过 3px 算拖动，随后那一次 click 不开窗 |
| 双击 | 还原（全量、贴最新） | 分时不分与缩放 |
| 左键点格 | 开这只票的单票 K 线 | 发 `panel:open-kline`（与自选卡同一通道） |
| 右键点格 | 全局右键菜单 | 格子带 `data-ctx`，不写 `data-open-kline`（否则拖动也会开窗） |

分时视图固定三件套：价格线（按昨收分色）、均价线（黄）、成交量副图（底部分带，柱高按当日最大分钟量归一）。

## 因子健康与本地日线门禁（2026-12-07）

盘后对账（`夏天-activity/工具/track_factor_reconcile.py`）把每票「本地 vs eltdx 前复权价」
的比对结果写进 `track_pool.db::factor_health`。面板据此做两件事：

**① 取数门禁**（`_local_daily_bars` 前置判断，任一命中就走 eltdx）：

| 条件 | 原因 |
|---|---|
| `factor_health.status ∈ {known_diff, mismatch}` | 对账判过本地价格不可信；即使盘后链漏检，看盘也不会看到错价 |
| 指数码（SH 000/880/999、SZ 399） | 6 位数字与个股撞码；本地指数序列与 eltdx 有 0.6 点级差异 |
| 场内基金（SH 5xxxxx、SZ 15/16/18） | vipdoc 不下载基金日线（实测 `sh510300.day` 只有 4 根、停在 2026-11-06） |
| 本地落后 > 3 根 | 只补最后几根会拼出断档序列，比慢更糟 → 整段走 eltdx |

**② 状态灯** `GET /api/health/factor`（根路径，挂到 `/api`）：

```json
{"ok":true,"mode":"LOCAL|ELTDX","lamp":"green|yellow|red|unknown",
 "total":5573,"by_status":{"ok":5227,"auto_healed":346},
 "healed":346,"unexplained_count":0,"unexplained":[],"checked_at":"20261206 23:37:49"}
```

- 绿：未解释差异 0（自愈是正常工作，只在文字里报数）；黄：1–5 只；红：>5 只或有 `mismatch`；
- 库不可读 → `ok=false` + `lamp=unknown`（不编数据）；
- 壳层顶栏「因子 LOCAL ✓ · 自愈 346」即此端点的渲染，5 秒随 `/api/health` 一起刷。


## v2 全视口工作台（2026-12-10）

- **引擎路由**：`frontend.js::openKline` 直连 `frontend/v2/`（LightweightCharts v5 + 自研零依赖 2D Canvas 分时引擎，零 HQChart/jQuery 依赖）；旧版弹窗（`legacy_modal.js`、`frontend/legacy/*`、`hqchart`/`jquery`）已于 2026-12-11 彻底退役并物理清理，`v2/index.js` 打开时自动清理浏览器遗留的 `v2.kline.engine` / `kline_engine` 键。
- **三视图与零跳动**：单图（`Space` 在 K 线↔分时瞬切）、分屏（左 K 线 + 右上「概览/盘口/体检/F10/下单」+ 右下分时，单击左 K 联动历史分时并支持锁日期）、多股并列（4×4 矩阵 + `↑/↓` 翻页 + 显式行轨防末页拉伸）。
- **指标体系独立**：K 线指标（双模板 `①/②` + 纯净、黄白线固定随主题色、副图拖拽排序、每副图左上角实时彩色图例 `sub_legend.js`）与分时指标（`分时指标 ▾`：成交量/MACD/KDJ 副图 + 同刻量比背景 + 分时筹码峰）完全拆离。
- **契约守卫**：`tests/test_kline_v2_contract.py` + `tests/js/v2_{core,intraday}.test.mjs` 强制单文件行数上限（≤600L / 核心模块 ≤550L）、零裸 hex/rgba、全量相对 import 携带 `?v=<manifest.version>` 与三主题（dark/light/eyecare）token 覆盖。
