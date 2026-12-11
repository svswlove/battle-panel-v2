# panel-v2 统一实时行情中枢与 5 分钟涨速架构文档

- **日期**：2026-12-10
- **适用范围**：`projects/panel-v2`（Core / Shared / 全站行情展示插件；严格不修改 `app/plugins/kline/`、`app/plugins/news/` 与外部 `engine/`）
- **关联规范**：`docs/CONTRACT.md`、`docs/PROJECT_MAP.md`、`docs/selection_contract.md` §8、`金融数据获取.md` §4.1（`amv_pct` 与真实价格涨跌分离）
- **状态**：已完成实现与独立验证（`pytest` 2087 passed / `node --test` 15/15 passed / `cutover_gate` & `arch_guard` 0 违规；待对 `:8810` 执行一次干净重启以加载最新后端代码）

---

## 1. 问题盘点与根因总结

### 1.1 全站盘中与 15:00–16:40+ 过渡期回退 T-1 涨幅

盘后固化链（`postclose_chain.py`）于 16:10 启动并分批落盘（16:14–16:27 产出 `amv_board.db` / `all_a_latest.json` / `etf_snapshot_latest.json`；16:40–17:00+ 产出 `track_pool.db` / `amv_mainline_latest.json` / `selection_latest.json`；19:00–20:30 产出 `daxiao` / `panic_breadth` / `ops_status`）。改造前，各页面在盘中及 15:00–16:40+ 固化过渡期存在系统性 T-1 回退：

| 模块 | 症状与根因 |
|---|---|
| **`selection`** | ① `S.livePct` 仅覆盖当前视口可见 `.sel-r` 行，按 `pct`/`vol_ratio` 排序时将屏内 T 日实时涨幅与屏外 T-1 快照混排；② `quoteWindow()` 在 00:00–09:14 封锁叠加；③ 15:05+ `last===pre` 占比 `>50%` 时误丢整批回退 T-1；④ ETF `amount_yi`/`ratio` 从未实时更新。 |
| **`watchlist`** | ① 前端默认 `mode='eod'` 完全忽略 `watchlist_quotes.json`；② `LIVE_QUOTE_MAX_AGE_S=300` 在 `tick_feed` 15:00/15:30 停采 5 分钟后过期清空，强行回退 T-1；③ `watchlist_quotes.json` 仅含 44 票（无 ETF、无新加自选）；④ 自选板块/概念/指数列表永远显示 `board_flow` T-1 涨幅。 |
| **`sector`** | `/board_flow`、`/rank`、`/series`、`/card`、`/members`、`/contrib`、`/mainline` 均按 `MAX(date)=T-1` 取值；`amv_live_sector_track.json` 仅覆盖 90 个 L2 板块（缺 L3 230 个 / CONCEPT 423 个 / INDEX 12 个）；前端 `_flowCache`/`_rrCache` 在挂载周期内无自动过期。 |
| **`amv`** | ① `/research?live=1` 在 16:40 仅凭 `trade_clock.postclose()` 盲目关闭实时分支，不校验 `amv_board.db` `d1 == today`，链延迟即跌回 T-1；② `/all_a` 停留在 T-1 `all_a_latest.json`；③ `amv/plugin.json` `timeout_ms=3000` 低于 `amv_live` 首扫耗时导致反复超时。 |
| **`intraday`** | `/index-series` 在 16:40 硬切 `thermometer:index_880008_series`，不校验 `merged_last == expected_data_date8`，滞后即退回 T-1。 |
| **`dashboard` / `alert` / `paper`** | ① `app/shared/holdings.py::quotes_for` 与 `alert/backend.py`（裸 `open()`）读取 `watchlist_quotes.json`/`intraday.json` 无交易日校验，静默返回 T-1；② 不在 44 票内的预警股 `CHANGE_PCT=None` 且 `review_close` 显示「无数据」；③ `paper` 无收盘快照持久化，行情抖动即跌回 `cost_fallback`（`day_pnl=None`）。 |
| **外部数据源背景** | `engine/executor/tick_feed.py` 每 60s 拉取全市场 ~5580 股却只落盘 44 只自选其余丢弃；`amv_live` 常驻进程已退役导致 `amv_live.json` 滞留 T-1；`data/panel_v2/` 下此前不存在全市场实时/收盘缓存。 |

### 1.2 `eltdx` 高频冲击与并发拥堵点

历史事故（2026-11-19）已证实 25s 全市场轮询叠加 `tick_feed` 60s 扫描会触发通达信限流（覆盖率跌至 23%）。改造前 8810 进程内存在多处失控调用源：

1. **进程内多 `TdxClient` 与 `feed.py` 空订阅风暴**：`quotes.py`、`feed.py`、`amvlive.py` 各自持有独立 `TdxClient`；`feed.py` 在 `_subscribed` 为空时 `_last_tick_mono` 恒为 `None`，盘中每 60s 反复 `_hard_reconnect()` 且 24/7 按 1s 轮询。
2. **`selection/etf.py::build_selection_quotes`（高危）**：零缓存、零限频，每 10s 及滚动防抖 2s 直接循环 80 码分批 `quotes.get_snapshots`（最高 15 批），冷缓存更串行逐股调用 `daily_bars(g, 21)`（高达 1200 次 RPC）。
3. **`watchlist/quotes.py` + `spark.js`（高危）**：即使 `mode=live` 也无条件执行 `_eod_quotes_for` 串行逐股 `daily_bars(glb, 2)`；`spark.js::hydrateLiveStocks` 缺少 `fresh()` 守卫，在实时卡片模式下每 5s 重拉整组 `/api/intraday/<code>`。
4. **`dashboard` + `paper` + `holdings.py`（3s/20s 风暴）**：`dashboard` 每 3s 同时轮询 `/api/ledger` 与 `/api/p/dashboard/gates`，`paper` 每 20s 双拉 `/api/paper_account` 与 `/api/ledger`；其中 `holdings.quotes_for` 对缺失持仓逐股打 `quotes.depth()`，`paper` 估值路径误复用重型 `feed.order_quote()`（每次触发 `depth` + 3 次 `stock_aux` + `order_metrics`，且存在重复 `self.quote()`）。
5. **`thermometer/breadth.py` + `ops/panic_calc.py`（高危）**：`/breadth_880` 被盘中页每 20s 轮询，16:40 前零内存缓存，单次请求打 5 次 `eltdx`（重复调用 `daily_bars("sh880005")` 两次 + `daily_bars("sh880006")` + 2 次单码 `get_snapshots`），与 `panic_calc.py`（2.8s TTL）重复拉取 `880005`/`880006`。
6. **`sector/track.py` & `sector/backend.py`（高危/中危）**：`fill_idx_chg` 因 `amv_live_sector_track.json` 缺 `idx_chg`，盘中及 15:00 后整晚每 20s 打 6 指数 × 2（`minute_bars(241)` + `daily_bars(8)`）= 12 次 RPC；`_apply_all_real_pct` 在 `/rank`、`/series?code=ALL` 每次无缓存直调 `daily_bars("sh880008", 500)`。

---

## 2. 统一核心架构

```mermaid
flowchart LR
    TDX["eltdx 3.3.2 (单一 TdxClient)"] <-->|"quotes.call(...) 唯一传输"| HUB["LiveQuoteHub (app/core/live_quotes.py)"]
    DISK["原子磁盘缓存 data/panel_v2/_cache/live_quotes/"] <-->|"30s/60s + 15:00:30 定格"| HUB
    CLOCK["五态交易时钟 (app/core/trade_clock.py)"] --> HUB
    HUB -->|"re-export 零 manifest 变更"| QFACADE["ctx.quotes (app/core/quotes.py)"]
    CLOCK --> OVERLAY["跨插件叠加与板块聚合 (app/shared/live_overlay.py)"]
    QFACADE --> OVERLAY
    QFACADE --> HOLDINGS["持仓行情 (app/shared/holdings.py)"]
    OVERLAY --> PLUGINS["selection / sector / amv / watchlist / alert / paper / intraday / thermometer / ops"]
    HOLDINGS --> PLUGINS
```

### 2.1 零契约破坏集成与门面导出

- **单传输与零 manifest 升级**：`app/core/live_quotes.py` 经由 `app/core/quotes.py` 重导出 `live_snapshot`、`live_quotes_map`、`live_quote`、`live_indices`、`live_status`、`live_reset`（与 `quotes_f10.py`/`quotes_order.py` 同构），全站 13 个已声明 `data.quotes: true` 的插件开箱即用，**无需修改 `plugin.json` manifest 契约或升级 `CORE_VERSION`**。
- **`kline` 完全向后兼容**：`app/core/quotes.py` 100% 保留既有公开符号与内部测试缝隙（`f10_call`、`free_float`、`today_ticks`、`_client`、`_LOCK`、`_bars_cache` 等）。
- **生命周期与可观测性**：`app/core/main.py` 在 `_lifespan` 按环境变量启停 `LiveQuoteHub`（`PANEL_V2_LIVE_QUOTES=1` 或 `PANEL_V2_FEED=1` 且 `PANEL_V2_LIVE_QUOTES!=0`；测试默认关闭），暴露 `GET /api/live_quotes/status` 并登记至 `tools/shadow_check.py::DECLARED_NEW_ROUTES`；同步保持 `main.py` 零业务硬编码（不含 `"amv"`/`"kline"`/`"battle_plan"`/`"ths_board"`）。
- **`app/core/feed.py` 降噪**：修复空 `_subscribed` 时每 60s `_hard_reconnect()` 风暴、移除 `order_quote()` 中重复 `self.quote(ts_code)` 调用，并将空闲/盘外 `_poll_loop` 休眠从 1s 调至 5s。

### 2.2 分组单飞与限频预算

所有分组共享 `app.core.quotes.call(...)` 唯一 `TdxClient`，每组独立 `singleflight` 合并并发请求，并对读取端保证**内存热读 `<1ms` 非阻塞**（仅冷启动空缓存时有界等待 `min(wait_s, 2.0s)` 且多组并发共享截止时间，同时允许从当日 `intraday.json` / `watchlist_quotes.json` 被动种入冷启动初值）：

| 分组 | 覆盖范围与 `eltdx 3.3.2` 调用方式 | 盘中最小间隔 | 错峰 / 冻结与保护策略 |
|---|---|---|---|
| **`ashares`** | 全市场沪深 A 股（~5582 只），`quotes.list_by_category("沪深A股")`（80/页，约 1.3s/轮） | **60s** | 午休 `11:33–12:57`（已采 `>=11:30`）0 RPC；`>=15:00:30` 单次终扫后 `frozen_close=True` 当日余下 0 RPC |
| **`etfs`** | 活跃 ETF 池（`etf_snapshot_latest ∪ watchlist ∪ real_positions`，兜底 `codes.etfs`，~1550 只），80 码分批 `quotes.get_snapshots(..., on_missing="skip")` | **60s** | 与 `ashares` **错峰 15s**（`ETF_STAGGER_S=15.0`）；午休冻结；`>=15:00:30` 单次终扫定格 |
| **`indices`** | **14 只**核心指数与广度伪指数单批 1 次 `get_snapshots`（`000001.SH`, `399001.SZ`, `399006.SZ`, `000688.SH`, `000016.SH`, `000300.SH`, `000905.SH`, `000852.SH`, `399106.SZ`, `399303.SZ`, `880008.SH` + `880005.SH`/`880006.SH`/`880009.SH`；已移除不支持的 `sh932000`） | **15s** | 广度伪指数（`BREADTH_PSEUDO_CODES`）跳过常规零价拒收并保留原始涨跌/停板家数；午休冻结；`>=15:00:30` 定格 |
| **`adhoc`** | 未命中上述分组的零散代码（如北交所/冷门 ETF），合并 80 码单飞批查 `get_snapshots(..., on_missing="skip")` | **15s / 码** | 盘前（`<09:25`）与非交易日 0 RPC；失败 30s 退避（`FAIL_BACKOFF_S=30.0`），非破坏性更新（绝不清空已有有效数据） |

> 注：`eltdx 3.3.2` 实测确认 `list_by_category` 仅接受 `"沪深A股"`/`"A股"`（拒收 `"沪深京A股"`），返回 `CategoryQuotePage.records`；`get_snapshots` 直接返回 `list[QuoteSnapshot]`。常规标的严格拒收 `last_price <= 0` 或 `pre_close_price <= 0`。

### 2.3 原子磁盘持久化（15:00–18:30 重启不丢数）

- **落盘位置与格式**：写入 `data/panel_v2/_cache/live_quotes/`（已在 `arch_guard._OUT_INFRA_DIRS` 白名单内，绝不写生产 `data/panel/`）：
  - `live_quotes_YYYYMMDD.json`：盘中 `>=30s` 节流落盘、`frozen_close=True` 强制落盘；采用紧凑 15 元数组行编码（`orjson` 优先，约 7146 码仅 ~450KB、`<15ms` 加载），含 `version / trade_date / asof / phase / frozen_close / groups / quotes`。
  - `live_ring_YYYYMMDD.json`：盘中 `>=60s` 节流落盘、`frozen_close=True` 强制落盘，每组保存末 8 帧（`RING_DISK_FRAMES=8`）价格历史以跨重启延续 5 分钟涨速。
- **并发与 Windows 锁安全**：
  - 严格锁序 `_disk_lock -> _lock`（仅在 `_lock` 内提取最新快照，文件 I/O 在 `_lock` 外串行执行）；
  - 单飞扫描先执行 `_persist_disk_if_due` 完成落盘再 `ev.set()`（`finally` 兜底释放 `inflight`），确保等待方唤醒或新实例 `for_date` 读盘立即可见；
  - `_atomic_write_json` 针对 Windows `[WinError 5]` 重试 `os.replace` 5 次（`20ms × (attempt + 1)`），失败时强制 `unlink(missing_ok=True)` 消除孤儿 `.tmp`；
  - 每日自动清理 7 天前历史缓存（`CACHE_KEEP_DAYS=7`）。
- **重启无缝恢复**：`:8810` 在 15:00–18:30 重启后自动加载当日 `live_quotes_YYYYMMDD.json`，若已标 `frozen_close=True` 则 0 RPC 直接服务收盘价与尾盘 5m 涨速；若当日无缓存文件（冷启动），单次终扫即落盘定格；盘后固化或非交易日支持 `for_date=YYYYMMDD, allow_fetch=False` 只读历史磁盘。

### 2.4 五态双阶段交易时钟（按产物独立防回退）

`app/core/trade_clock.py` 新增 `market_phase`、`in_continuous_session`、`normalize_date8`、`session_elapsed_seconds`、`should_overlay_live`，并由 `app/shared/live_overlay.py::should_overlay(ctx, solidified_date, now=None)` 向全插件提供统一五态判定（按**各自产物/库表的真实 `solidified_date`** 独立切换，彻底消灭 16:40 一刀切导致滞后产物回退 T-1 的问题）：

| 状态 (`phase_label`) | 触发条件 | `use_live` | 行为约定 |
|---|---|---|---|
| `non_trading` | 非交易日 | `False` | 直接展示固化盘后数据，0 RPC |
| `pre_open` | 交易日 `< 09:25` | `False` | 拒绝盘前零价噪声，展示 T-1 固化数据，0 RPC |
| `intraday` | 交易日 `09:25–14:59` 且 `solidified_date < today8` | `True` | 叠加盘中实时快照，按分组间隔刷新 |
| `post_close_transition` | 交易日 `>= 15:00` 且 `solidified_date < today8` | `True` | 叠加 `>=15:00:30` 收盘定格快照（0 RPC），**即便过了 16:40 只要该产物尚未固化也绝不回退 T-1** |
| `post_close_solidified` | 交易日 `>= 15:00` 且 `solidified_date >= today8` | `False` | 该产物已落地 T 日数据，无缝切换回纯固化数据（`selection` 仅只读磁盘附着尾盘 `pct_5m`） |

### 2.5 `amv_pct` vs `pct`/`real_pct` 严格分离与零 RPC 板块聚合

- **口径红线（`金融数据获取.md §4.1`）**：`amv_pct` 为活跃市值变化，`pct`/`real_pct` 为真实价格涨跌幅，两者在后端模型、缓存与前端视图中**严格分离、永不混写**：
  - `sector/frontend/views.js`（纯 AMV 视图）、`amv/summary`、`amv/indices` 均零叠加价格涨跌；
  - `sector/backend.py` 的 `_FLOW_CACHE` 与盘后磁盘缓存严格保留纯 EOD 基底（`build_board_flow` 传 `allow_live=False` 落缓存，随后在浅拷贝副本上按日度窗口叠加实时 `real_pct` 并同口径重算 `diverge`/`cmp`）。
- **零 RPC 全层级板块聚合（`app/shared/live_overlay.py`）**：
  - `build_quote_index` / `lookup_quote`：O(1) 多键查找（支持 `600519.SH` / `sh600519` / `600519`），对裸 6 位代码内置防串台规则（如 `000001.SH` 上证指数与 `000001.SZ` 平安银行共存时裸 `"000001"` 优先绑定 `suffix_of` 一致的 `000001.SZ`，显式带交易所后缀永不跨市误命中）。
  - `load_l2_track_live_pct`：从 `amv_live_sector_track.json` 目标日末帧按 `chg_w → change_pct → chg_e` 读取 L2 板块真实涨幅（绝不使用 `amv_pct`）。
  - `aggregate_board_pct`：零额外 RPC 覆盖全部板块层级——优先级：`ALL` → `880008.SH`、`INDEX` → `index_quotes`、`L2` → `l2_track_pct`，其余（`L3` / `CONCEPT` / 自定义 `999xxx.TI` / 缺轨道 L2）结合 `ths_board.db`（`board_member` / `concept_member` / `broad_index_member`）取有效成分股实时涨幅算术均值；无有效成分则省略键，绝不伪造 `0.0`。

### 2.6 「5分钟涨速」（`pct_5m`）交易连续秒数环形缓存

- **跨午休连续时间轴**：`trade_clock.session_elapsed_seconds(now)` 将交易日映射为连续开市秒数：`<=09:30` 为 `0.0`、`09:30–11:30` 为 `0..7200s`、午休 `11:30–13:00` 折叠在 `7200.0s`、`13:00–15:00` 为 `7200..14400s`、`>=15:00` 封顶 `14400.0s`。因此 `13:01`（`7260s`）回溯 300s 精确落在 `11:26`（`6960s`），跨午休计算无断层。
- **插值算法**：每组独立内存环形缓冲（个股/ETF 保留 16 帧、指数保留 40 帧）。对目标参考时刻 `t_target = t_now - 300s`，在 `[t_now - 390s, t_now - 210s]` 窗口内检索左右最近有效价格并线性插值 `ref_price`（仅单侧存在时取最近帧），计算 `pct_5m = round((price - ref_price) / ref_price * 100.0, 2)`，标注 `pct_5m_source = "ring_5m"`。
- **冷启动兜底与边界**：
  - 开盘/进程冷启动前 5 分钟环形历史不足时，A 股可降级采用 `CategoryQuoteRecord.rise_speed`（仅当 `|v| < 35.0`，标注 `pct_5m_source = "tdx_rise_speed"`）；
  - 收盘定格保留尾盘（14:55 → 15:00）最终 `pct_5m` 并原子写入 `live_quotes_YYYYMMDD.json`，盘后固化期及非交易日可通过 `for_date` 只读磁盘展示；
  - 缺乏有效参考价时一律返回 `None`，前端统一渲染 `—`，**严禁伪造 `0.0`**。

---

## 3. 全局插件改动清单

### 3.1 Core / Shared / Tools（3 新建 + 10 修改）

- **新建**：`app/core/live_quotes.py`（`LiveQuoteHub` 中枢）、`app/shared/live_overlay.py`（跨插件五态叠加与板块聚合纯函数层）、`app/core/tests/test_live_quotes.py`（含冷启动并发落盘、Windows `PermissionError` 重试、跨午休 5m 插值、`CORE_INDICES` 契约等单测）。
- **修改**：`app/core/trade_clock.py`、`app/core/quotes.py`、`app/core/feed.py`、`app/core/main.py`、`app/shared/holdings.py`（Tier 1 走统一中枢 `live_quotes_map` + 盘后 `for_date` 磁盘读，Tier 2 校日期兜底 `watchlist_quotes.json`，生产彻底消除逐股 `depth()` 循环）、`tools/shadow_check.py`（登记 `/api/live_quotes/status`），以及 `app/tests/{test_trade_clock,test_feed,test_quotes_facade}.py`、`app/shared/tests/test_shared_kit.py`。

### 3.2 `selection`（12 修改：统一全表实时水合 + 个股 12 列 / ETF 11 列「5分涨速」）

- **后端（`etf.py`, `backend.py`）**：`build_selection()` 与 `build_selection_etf()` 在 `intraday` / `post_close_transition` 阶段服务端一次性水合全部策略分组（含 `leader_pullback_watch`）的 `pct`、`pct_5m`、量比（ETF 同步动态更新 `close`/`amount_yi`/`ratio`，零额外 RPC），彻底消除视口局部覆盖导致的排序 T/T-1 混杂；`post_close_solidified` 保持固化 `pct` 不动并只读磁盘附着尾盘 `pct_5m`；`build_selection_quotes()` 切换至 `live_snapshot` 彻底消除 80 码直连与 1200 次串行 `daily_bars` 风暴；附加 `meta.{live_phase, live_asof, live_trade_date, live_pct_applied, frozen_close}`。
- **前端（`frontend.js`, `frontend/{css,cells,live,etf,toolbar}.js`）**：均严守 `<= 600` 行、零裸色、零裸 `fetch()`。个股表 `COLS` 扩至 **12 列**（`.sel-grid` `min-width:1132px`）、ETF 表 `COLS_ETF` 扩至 **11 列**（`.sel-grid.is-etf` `min-width:932px`），均在 `涨幅`（index 2，保持 `.c[2]` 兼容）右侧新增 `5分涨速`（`pct_5m`，支持排序、空值置底与 `—` 展示）；移除 `quoteWindow()` 09:15 锁与 `last===pre >50%` 误丢逻辑；新增三态徽章（`盘中实时 HH:MM` / `收盘实时(待固化)` / `盘后固化`），并在 `frozen_close` 或固化态降频至 `LIVE_IDLE_MS` 且停用滚动 `kickLive`。
- **文档与测试**：更新 `docs/selection_contract.md` §8、`test_selection_compat.py`、`test_selection_frontend.py`、`test_selection_ui.mjs`（扩至 17/17 JSDOM 用例）。

### 3.3 `sector` & `amv`（3 新建 + 17 修改）

- **`sector`**：新建 `app/plugins/sector/live_pct.py` 与 `tests/test_sector_live_overlay.py`；修改 `backend.py`、`cards.py`、`members.py`、`flow.py`、`mainline.py`、`track.py`、`frontend.js`、`frontend/{board,board_ui,detail,detail_render,mainline_view}.js`、`tests/js/sector_index.test.mjs`。
  - `/board_flow`、`/rank`、`/series`、`/card`、`/members`、`/contrib`、`/mainline` 全链路接入 `live_overlay` 零 RPC 叠加 `real_pct`/`px_pct`/`pct` 并重算 `diverge`/`cmp`；`_FLOW_CACHE` 与盘后磁盘缓存严保纯 EOD 基底（`allow_live=False`）不污染；
  - `track.py` 将 `IDX_CACHE_TTL` 提至 60s 并在 `>=15:01` 冻结 12h（`IDX_POSTCLOSE_TTL`），彻底消除盘后整晚 12-RPC 风暴；
  - 前端为缓存增加 TTL 与 `refresh()` 清理，展示实时/收盘实时徽章（全部 `<= 561` 行）；`views.js` 严格不触碰。
- **`amv`**：新建 `tests/test_amv_live_overlay.py`；修改 `research.py`（`should_overlay(ctx, db_d1)` 替代 16:40 硬切）、`plugin.json`（`timeout_ms` `3000 -> 8000`）、`backend.py`（`/all_a` 叠加 `880008.SH` 与 `880005.SH` 涨跌家数并重算 `dist5/10/20_pct`，固化期精确透传）、`frontend.js`（展示实时标识并实现 `refresh()`）。

### 3.4 `watchlist`（5 修改）

- `quotes.py`：`mode=live` 与默认 `mode=eod` 在 `intraday`/`post_close_transition` 统一走 `ctx.quotes.live_quotes_map(..., include_etf=True)`；消除无条件 `_eod_quotes_for` 串行 `daily_bars` 风暴；废除 `LIVE_QUOTE_MAX_AGE_S=300` 墙钟过期改按交易日校验（保住 15:05+ 收盘价）。
- `enrich.py`：`_sector_members_map` 完整覆盖 `ths_board.db` 的 `board_member` / `concept_member` / `broad_index_member`，通过 `aggregate_board_pct` 为自选行业/概念/宽基板块提供实时涨幅（绝不取 `amv_pct`）。
- `frontend/spark.js`：为 `hydrateLiveStocks` 与板块分时补齐 `fresh()` 守卫，终止实时卡片模式每 5s 重拉 `/api/intraday/<code>` 风暴。
- 同步更新 `test_watchlist_compat.py`、`test_watchlist_frontend.py`。

### 3.5 `dashboard` / `alert` / `paper`（7 修改）

- **`dashboard`**：`gates.py` 复用升级后的 `app.shared.holdings.quotes_for`，消除 3s 逐股 `depth()` 风暴与过期价格止损误判；新增 `test_dashboard_compat.py` 回归用例。
- **`alert`**：`backend.py` 新增 `_resolve_quotes` / `_resolve_index_pct` 优先消费统一中枢（含 `for_date` 盘后读盘，保留 `B.QUOTES` 测试缝隙与日期校验），全面覆盖未在自选中的预警股、`INDEX_PCT_BELOW` 与 `review_close`；`frontend.js` 为 15s 刷新补齐 `st.loading` 防重入锁；更新 `test_alert_page.py`。
- **`paper`**：`service.py` / `backend.py` 新增 `PaperOrderService.valuation_quote_map(codes)`（消费统一中枢 + `<=5s` `feed.snapshot`），将 `/api/paper_account` 与 `/api/ledger` 的估值查询与重型下单 `order_quote` 彻底解耦，100% 切断 3s/20s `depth+stock_aux+order_metrics` 连锁风暴；更新 `test_paper_api.py`。

### 3.6 `intraday` / `thermometer` / `ops`（6 修改）

- **`intraday`**：`backend.py` 在 `_thermometer_bars`/`_all_a_series` 增加 `expected_data_date8` 滞后守卫，并在过渡期叠加 `live_indices()["880008.SH"]` 防止 `/index-series` 16:40 后退回 T-1；更新 `test_intraday.py`（`frontend/*` 保持字节级不动）。
- **`thermometer`**：`breadth.py` 增加可重置内存缓存（盘中 15s TTL、15:01 收盘冻结、盘中 0 写盘），去重重复的 `daily_bars("sh880005")`，并将 `880005`/`880006` 快照切至 `ctx.quotes.live_indices()`；更新 `test_breadth_temperature.py`。
- **`ops`**：`panic_calc.py::_fetch_snapshot` 优先消费 `quotes.live_indices()` 与 `thermometer` 共享同一缓存（消除重复 2.8s 拉取）；隔离 `test_ops_m1_endpoints.py` 离线单测避免触发实网调用。

### 3.7 明确未触碰模块（零干扰边界）

- **`app/plugins/kline/`**：0 改动（由独立并行分支演进；`quotes.py` 100% 兼容其既有接口）。
- **`app/plugins/news/`**：0 改动（保留原状待专项分类与星级重构）。
- **其余无实时叠加需求的域**：`app/plugins/sector/frontend/views.js`（纯 AMV）、`app/plugins/intraday/frontend/*`（字节对齐旧版测试）、离线/历史插件（`daxiao`、`review`、`score`、`concept`、`emotion`、`event`、`valuation`）及 `app/web/` 壳层均 0 改动。

---

## 4. 验收与回归结果

独立复核（含首轮审查 #18 发现并闭环的 3 项修复：Windows `[WinError 5]` 并发落盘竞态与 `sh932000` 清理、`sector` `_FLOW_CACHE` 纯 EOD 基底隔离、`watchlist` 概念/宽基成分表补全及 `ops` 离线测试隔离）全部通过：

| 验收项 | 执行命令 / 检查对象 | 结果 |
|---|---|---|
| **全量 Pytest（排除 `kline`）** | `..\..\envs\qmt312\Scripts\python.exe -m pytest app tools --ignore=app/plugins/kline -q` | **2087 passed, 6 skipped, 0 failed**（195.22s，0 `MissingCodesWarning` / 0 实网告警） |
| **全量 JS 单测（排除 `kline`）** | `node --test app/tests/js/*.test.mjs app/plugins/selection/tests/test_selection_ui.mjs app/plugins/sector/tests/js/*.test.mjs app/plugins/ops/tests/js/ops_graph.test.mjs` | **15/15 passed, 0 failed**（4.9s；内含 `selection` JSDOM 17/17、`v2_notes_panel` 19/19、`sector_index`、`shared_utils`、`ops_graph` 11/11） |
| **选股实服虚拟滚动探针** | `node app/plugins/selection/tests/harness_virtualscroll.mjs`（对 `:8810`） | **PASS（19/19 checks，首绘 406ms，偏好与自选池已复原）** |
| **静态 Cutover 门禁** | `..\..\envs\qmt312\Scripts\python.exe tools\cutover_gate.py --skip-pytest --skip-shadow` | **PASS（exit 0，0 违规）** |
| **产物注册表审计** | `..\..\envs\qmt312\Scripts\python.exe tools\panel_artifacts_audit.py` | **PASS（exit 0，39 项注册全过：26 panel / 5 db / 3 direct / 5 json）** |
| **架构守卫基线** | `tools/arch_guard_baseline.json` | **`"entries": []`（0 违规）** |
| **前端与文件卫生** | 全部改动 JS 模块与全仓残留扫描 | 全部 JS `<= 600` 行（最大 `561` 行），0 裸 `#hex`，0 裸 `fetch()`；`.bak`/`.pre-*`/`.tmp` 残留 **0** |
| **核心与 E2E 行为核验** | 五态时钟、单飞限频、午休冻结、15:00:30 定格、跨午休 `11:26→13:01` `pct_5m`、重启 `for_date` 读盘 | 全部通过（冷启动 `post_close` 仅 5 次 RPC 即 `frozen_close=True`、0 `.tmp`、17:30 复查 0 追加 RPC） |

> **上线提示**：只读巡检确认当前 `:8810`（PID `52440`）启动于 `2026-12-10 16:10:05`（无 `--reload`），`/api/live_quotes/status` 已返回 `running=true, all_frozen=true, counts={total: 7146, ashares: 5582, etfs: 1550, indices: 14}, sweeps=1, errors=0`；因各插件后端更新及 `live_quotes.py` 并发落盘修复落盘于 `16:10` 之后，需对 `:8810` 执行**一次干净重启**以加载全部最新代码。
