# 面板 v2 插件总线契约（唯一权威）

**版本**：2.4（2026-12-16，可插拔 Provider 插件协议与微内核冻结契约）｜ **core**：0.5.0
**原则**：manifest 是纯数据；核心只做加载/路由/生命周期/健康；插件按域，不按小卡片拆；架构总纲见 `docs/ARCHITECTURE.md`。

> 2.4 变更（2026-12-16，core `0.4.0 -> 0.5.0`）：正式确立三类插件 `kind`（`domain` / `provider` / `extension`）、`provider` 能力声明字段 `provides` 与重复能力冲突校验、确定性 `provider`-before-`domain` 加载顺序、Core 回放门面到 `*.provider` 钩子分派及 `NullProvider` 降级，以及受控 SDK 导入 `ctx.import_provider_sdk(module_name)`（§4.14）。现有 `domain` 插件零改动、100% 向后兼容。

> 2.3 变更（2026-12-13，core `0.3.2 -> 0.4.0`）：新增只读 Parquet 目录白名单 `data.parquet` / `ctx.parquet_dir(name)`（§4.12）与极薄可插拔时光机底座 `app/core/sim_clock.py` / `ctx.sim`（§4.13）。`sim` 插件完全可插拔：禁用或删除（无 `sim.*` 钩子注册）时 Core 100% 退回原实盘行为，零报错、零副作用、旧插件零改动。

> 2.2 变更（2026-12-05）：读白名单不再手写，改由 `config/panel_artifacts.json` 派生（§4.11）；
> manifest 字段未变，旧插件无需改。回退开关 `PANEL_ARTIFACTS_CONTRACT=0`。

> 1.1 变更：新增 `data.json`（非 `data/panel` 的生产 JSON 只读白名单）与 `ctx.json_read(name)`；
> `data.read` 白名单新增 `buy_signal.db`（买点徽标）、`amv_minute.db`。旧插件不用改：
> 未写 `data.json` 等价于空数组。
>
> 1.2 变更：新增 `data.lib` 与 `ctx.lib(name)`——**口径库白名单**（见 §8.1）。
> 解决「指标口径唯一源在工具目录、插件不许重写也不许 import」的矛盾。
> 旧插件不用改：未写 `data.lib` 等价于空数组。
>
> 2.0 变更（2026-10-23 纸面交易迁移）：新增 `data.feed` / `ctx.feed`（core 唯一 QMT 只读订阅）与
> `data.paper` / `ctx.paper`（core 纸面交易服务）；纸面账本独立在 `data/panel_v2/paper/`，
> 不再双写旧 `engine/state` 或 `data/panel`。插件仍**禁止**出现 `xtquant/xtdata/TdxClient/from eltdx`。

---

## 1. 插件目录

```
app/plugins/<id>/
  plugin.json       # 纯数据 manifest
  backend.py        # def register(ctx) -> APIRouter
  frontend.js       # export default { cards: [...] }
  tests/            # 契约测试 + 业务测试
```

`<id>` 必须与目录名一致；只允许 `[a-z][a-z0-9_]*`。

## 2. manifest 字段

```json
{
  "manifest_version": 1,
  "id": "sector",
  "name": "板块",
  "version": "0.1.0",
  "min_core_version": "0.1.0",
  "enabled": true,
  "kind": "domain",
  "backend": {
    "module": "backend",
    "entry": "register",
    "timeout_ms": 5000,
    "permissions": ["read:amv_board", "read:ths_board"]
  },
  "frontend": {
    "module": "frontend.js",
    "cards": [
      {"id": "sector.board", "title": "板块", "slot": "main", "order": 10}
    ]
  },
  "data": {
    "read": ["amv_board.db", "ths_board.db"],
    "panel": ["amv_regime_latest"],
    "json": ["stock_names"],
    "lib": ["amv_contrib"],
    "quotes": false,
    "write": []
  },
  "config": {},
  "depends": []
}
```

## 3. 生命周期

```
discover → validate → import backend → register(ctx) → mount router → start? → health → stop?
```

- `register(ctx)` 必须返回一个 `fastapi.APIRouter`；核心统一挂到 `/api/p/<id>`。
- 插件不得自己调用 `app.include_router` 或注册全局路由。
- 可选 `start(ctx)` / `stop(ctx)`；v1 先不做后台任务。
- 加载/注册失败：记录到 `/_plugins/health`，只禁用该插件，不影响核心与其他插件。

## 4. 数据访问

- 数据库：只允许通过 `ctx.db_read("amv_board.db")` 获得只读连接：
  - `sqlite3.connect("file:...?mode=ro", uri=True)`
  - `PRAGMA query_only=ON`
  - 白名单（`app/core/paths.py::READABLE_DB`）：`amv_board.db` / `ths_board.db` / `track_pool.db` / `buy_signal.db` / `amv_minute.db` / `news.db`（2026-11-21 消息页新增，只读）
- 生产 JSON（`data/panel/*.json`）：只允许通过 `ctx.panel_json("amv_regime_latest")` 读取；名字必须同时出现在 `data.panel` 与核心白名单。
  **2026-12-05（v2.2）起白名单不再手写**：`paths.READABLE_PANEL` 由 `config/panel_artifacts.json` 的 `whitelist_group=panel` 条目派生，见 §4.11；新增名字只需改契约一条。
- 其他生产 JSON（不在 `data/panel`）：只允许通过 `ctx.json_read("stock_names")` 读取；名字必须同时出现在 `data.json` 与 `READABLE_JSON`。**只登记已有生产脚本在写的文件，不新造产物**；`READABLE_JSON` 同样由契约的 `whitelist_group=json` 派生。

### 4.11 产物契约（v2.2 新增，2026-12-05）

**背景**：`data/panel` 有 409 个 json、约 85 个写盘脚本，但后台监控的 freshness 只认 12 项，"谁产、谁消费、几点前必须就位"没有任何一处写清。链某一步返回 0 却写的是旧数据，面板要等人自己发现。

**唯一真源**：`projects/panel-v2/config/panel_artifacts.json`（随仓库走版本），一份文件同时当三件事用：读白名单、体检清单、归属台账。

1. 派生：core `paths.py` 在 import 期读契约，按 `whitelist_group` 分成 `READABLE_PANEL`（panel）/ `READABLE_JSON`（json）；`direct`（插件直读的 `data/panel_v2` 产物）与 `db`（体检用库）只进体检，不进这两份白名单。
2. 消费者列表**不写进契约**，由扫 `app/plugins/*/plugin.json` 的 `data.panel` / `data.json` 反算。
3. 体检：链尾 `postclose_chain`（`--health-only` 可单跑）按契约逐条对账，**只读、只告警，不写 `ops_status.json`**；freshness 段仍由 `engine/ops/ops_status.py` 唯一写。
4. 口径铁律：`date_field` 取不到**不退回 mtime**，直接判陈旧；文件缺失/损坏/缺必填键一律陈旧（不落未知）；人工维护物只能 `exists_only`；状态锚定最近交易日而非自然日。
5. 回退：`PANEL_ARTIFACTS_CONTRACT=0`（panel 侧需重启 8810），两侧同时退回原硬编码白名单与旧 12 项体检。默认模式**不静默降级**：契约缺失或不合格直接报错阻断。
- v1 插件 `data.write` 必须为空；需要写的数据写 `ctx.data_dir`（`data/panel_v2/<id>/`）。
- 插件代码中禁止出现 `sqlite3.connect` / `pymysql` / `psycopg` 等直连；契约测试静态扫描。
- 公共指标（AMV/板块/指数）只读生产库；不复制计算。

### 4.1 行情源白名单（v1.3 新增，2026-10-23）

**问题**：分时图、五档盘口、逐笔筹码这三项没有现成生产文件可读，只能实时向行情源要。
如果每个插件各自 `TdxClient()`，就是 **N 个连接、N 套重连逻辑、N 套降级分支**；
行情源换地址/换协议时要改 N 处。这与“一个指标一个 owner”同一条理由。

**规则**：

1. 行情源只能通过 core 的 `ctx.quotes` 用（`app/core/quotes.py`），插件在
   `manifest.data.quotes: true` 里显式声明。未声明 → `PermissionError`。
2. 插件源码禁止出现 `from eltdx` / `import eltdx` / `TdxClient` / `xtquant` / `xtdata`；
   契约测试用 `find_forbidden_quote_usage()` 静态扫描。
3. 门面只做三件事：**单例连接**（全进程一个，懒建、断线重建一次）、
   **短 TTL 缓存**（分时/五档 3s、逐笔 20s、aux 60s）、**代码归一**（`600519.SH` ⇄ `sh600519`）。
   它不算任何指标——均价线、换手、量比、筹码分桶全部在插件里算（口径可见、可测）。
4. **不可用一律返回 None / 空列表，不抛**。调用方据此降级（`ok=false` + `reason`），**不补零、不编造**。
5. **这不是“新版接 QMT”**：§8 禁的是写 `data/panel`、下单、接 QMT 的写链路。
   eltdx 是**只读行情源**，与 `ctx.db_read` 同级；旧 8800 的分时/五档/筹码也全部走它，
   同源才谈得上双跑比对。

**当前使用**：`kline`（`/intraday` 分时 · `/quote5` 五档 · `/volume_profile` 筹码）。

**分时口径的关键细节（三个实测坑，都已收进门面）**：

1. **`count` 是跨日的“最近 N 根”**，不是“当日全量”。2026-10-23 实测 `count=241` 取回的是
   「昨日 11:30 → 今日 13:00」跨两天 241 根；直接当当日分时用会得到错位时间轴
   （缺 09:30–11:29、多出昨天下午）。`minute_bars()` 已统一处理：先多取（2 倍），
   再按**末根所在日期**过滤、升序。
2. **单次 `count` 上限约 800**：实测 `count=800` 正常、`count=900` 直接返回 `None`（无异常）。
3. **翻页必须用 `start` 偏移**，不能只改 `count`——后者每次返回同一段。
   实测 `start=0/241/482` 分别返回相邻三段。`_bars_page()` 负责按 `start` 翻页拼。
   （早期版本用“多次 count”拼多日，只拿到 4 天且首日半天，就是这个原因。）

另：`minutes.history(code, date)`（协议 0x0FB4）虽然能取更深历史，但**无 `amount`、无 09:30、无 `open`**，
均价线只能价×量推，与当日分时（走 1m bars，有真 amount）口径不一致 —— 所以多日分时也统一走 `bars.get` + start 翻页。

**只读历史白名单通道 `hist_call(fn_name, *args, **kwargs)`（2026-12-13 增补）**：

- 面向时光机回放与道场训练的纯在线历史按需拉取，在 `app/core/quotes.py` 懒建独立连接池
  `TdxClient(timeout=8, probe_hosts=False, pool_size=4)`（与实盘单例隔离，插件仍零直导 `eltdx`）。
- **严格白名单（`HIST_ALLOWED_METHODS`）**：仅放行历史/静态只读 RPC：
  `bars.get`、`minutes.history`、`trades.history`、`auctions.series`、
  `corporate.adjustment_factors`、`corporate.capital_changes`、
  `codes.all_a_shares`、`codes.all_etfs`、`codes.all_indices`、`codes.etfs`、`codes.latest_stock_list`、
  `helpers.index_members`、`helpers.board_quotes`、`helpers.board_members`、
  `workdays.{is_trading_day,trading_days,prev_trading_day,next_trading_day,is_workday,range,previous_workday,next_workday,iter_days,today,today_is_workday}`。
- **硬拦截实时 RPC**：任何不在白名单内的方法（如 `quotes.get_depth` / `quotes.get_snapshots` / `quotes.list_by_category` / `minutes.today` / `trades.today`）一律抛 `PermissionError`。当 `sim` 禁用/移除时该连接池永不初始化，对实盘 100% 零影响。

**扩展行情只读门面（`app/core/quotes_ex.py` 经 `ctx.quotes` 导出，向后兼容增量能力）**：

- 通过独立 `eltdx.MacExClient`（7727 端口 + 独立 `_EX_LOCK`/目录单飞锁）与 A 股 7709 通道物理隔离，全量异常兜底、绝不抛错：
  - **零冲突规范代码与 `resolve_global_index(code) -> dict | None`**：纯函数，支持大小写不敏感与 URL 编码还原（`%5E`/`%3D`），统一覆盖三类外盘标的并返回 `{code, market, ex_code, fallbacks, name, decimals, kind, is_stock}`：
    1. 美股（`market=74`, `kind="美股"`, `is_stock=True`）：规范码 `<TICKER>.US`（如 `NVDA.US`、`AMD.US`、`BRK.B.US`、`ALL.US`，兼容 `US:<TICKER>` 归一为 `<TICKER>.US`）；
    2. 港股（`market=31|48`, `kind="港股"`, `is_stock=True`）：规范码 `<5位数字>.HK`（如 `00700.HK`、`08017.HK`；4 位如 `0700.HK` 自动左补零，`08` 开头路由创业板 `48`，其余主板 `31`）；
    3. 外盘/港股指数（`market=12|27`, `kind="外盘"`, `is_stock=False`）：`GLOBAL_INDEX_SPECS`（`^IXIC`/`^GSPC`/`^DJI`/`^N225`/`^KS11`/`NQ=F`/`^HSI` 及 `A_IXIC`/`A_SPX`/`A_DJI`/`A_NDX`/`NK0Y`/`C_NQJP`/`D_NQKR`/`A_SOX`/`A_HXC`/`CNY0`/`HSI`/`HZ5017`/`B_DAX` 等）与已加载目录指数。
  - `global_ex_kline(code, *, period="d", count=240, start=0, timeout=5.0) -> dict`：支持 7 周期（`d`/`w`/`m60`/`m30`/`m15`/`m5`/`m1`）、按 `start` 翻页、`fallbacks` 兜底与 30s TTL 缓存；港股（`market in (31, 48)`）每根 K 线 `v` 自动乘 `100.0` 归一为「股」，顶层附带 `float_shares`（末根有效 `MacBar.float_shares * 10000.0` 归一为「股」，无则为 `None`），返回 `{ok, code, ex_code, name, period, bars, float_shares}`。
  - `global_ex_intraday(code, *, query_date=None, timeout=5.0) -> dict`：拉取单日/历史分时（支持跨午夜时段按真实返回顺序去重构造 `slots` 与 `points`），带 15s TTL 缓存。
  - `global_ex_quote(codes, *, timeout=4.0) -> dict`：批量拉取外盘报价，单只缺失 `pre_close`/`close` 时自动用日线兜底补齐，带 15s TTL 缓存（同时保留 `global_ex_ticks` 原样兼容）。
  - `search_global_symbols(q, *, limit=12) -> list[dict]` 与 `warm_global_catalog(*, blocking=False) -> int`：双层零等待全域外盘搜索引擎（Tier 0 内置 120+ 热门美股/ETF/港股龙头/外盘指数含中英文与拼音别名 0ms 瞬时命中；Tier 1 全量 ~17,000 标的落盘 `data/panel_v2/cache/global_ex_catalog_v1.json`，24h TTL，未命中时单飞 `daemon=True` 后台异步热身不阻塞请求），每条返回 `{code, name, kind, market, ex_code, exact}`。
- **回放态封存**：除纯函数 `resolve_global_index` 外，`global_ex_kline` / `global_ex_intraday` / `global_ex_quote` / `global_ex_ticks` / `search_global_symbols` / `warm_global_catalog` 均经 `_sim_quotes_dispatch` 拦截；回放态未注册钩子时返回安全空值（`ok=False` / `{}` / `[]` / `0`），物理阻断 7727 外盘实盘连接与现代新股剧透。

### 4.2 受控写（v1.4 新增，2026-10-23）

**背景**：迁移旧后端全部端点时，自选池增删改、签收、急停、下单这些**写操作**必须能落盘。
旧的「插件零写入」在这个前提下不可能保留。于是从“禁止写”改成“**受控写**”。

**规则**：

1. 只能写 `paths.WRITABLE_PANEL` 里登记的文件（当前：`watchlist` / `selection_filter` / `selection_pool`），且插件必须在
   `manifest.data.write` 里显式声明；两边对不上 → 拒绝加载。
2. 写一律走 `ctx.panel_write(name, payload)`，它内部做三件事：
   - **备份**：把当前文件拷到 `data/panel_v2/backups/<name>/<时间戳>.json`
   - **原子替换**：先写同目录 `.tmp` 再 `os.replace`，不会产生半个文件
   - **审计**：`backups/<name>/audit.log` 追加一行（时间 / 插件 / 文件 / 字节数）
3. 插件仍**不得**自己 `open(...,"w")` / `.write_text()` / `os.replace()` —— 静态扫描拦。
4. 新增一个可写文件要改两处（`paths.WRITABLE_PANEL` + 插件 manifest），并在这里登记原因。

**当前登记**：`watchlist`（自选池条目/分组增删改）、`selection_filter`（选股页筛选偏好）、`selection_pool`（选股池 add/remove，v2 快照结构）。

**对回退的影响**：旧版「停 8810 即回到原样」的前提是**新版零写入**。现在有了写通道，
回退时要多一步：确认 `data/panel/watchlist.json` / `selection_filter.json` / `selection_pool.json` 是否被新面板改过，改过则从备份恢复。
具体步骤见 `docs/CUTOVER_RUNBOOK.md` §3.3。

### 4.3 QMT 整推行情（v2.0 新增，2026-10-23）

**背景**：纸面交易是 tick 事件驱动，旧 8800 的 `subscribe_whole_quote` 回调在每个 tick 上调
`evaluate()` + `match_pending()`；没有 tick 就没有撮合。新版必须在 8810 进程里有常驻订阅。

**规则**：

1. **只有 `app/core/feed.py` 可以 import `xtquant/xtdata`**。插件通过 `ctx.feed` 使用；
   `ctx.feed` 需要 `manifest.data.feed: true`，未声明 → `PermissionError`。
2. `QuoteFeed` 是进程单例：单订阅 owner + 内存快照 + `queue.Queue` 派发 + 60s 断流自愈。
   QMT 未启动时 `status.state` 为 `ERROR`，supervisor 每 60s 重试；**不阻塞 8810 启动**。
3. 订阅清单由 `ctx.feed.set_interest_provider(fn)` 每 15s 拉取（持仓 + 活跃条件单 + 挂单）；
   `ensure()` 只增不减，增量订阅不重复订阅旧代码。
4. 开关：`PANEL_V2_FEED=1`（`run.ps1` / `ensure_8810.ps1` 设）；测试默认 0，不得连 58610。
5. 插件仍禁止 `TdxClient` / `from eltdx` / `xtquant` / `xtdata`；`cutover_gate.py` 静态扫描。

### 4.4 纸面交易服务（v2.0 新增，2026-10-23）

**规则**：

1. 纸面交易业务唯一源 = `app/core/paper/`（broker / orders / state / service）；
   `app/plugins/paper/` 只做 HTTP 参数校验与 JSON 装配，**不含业务规则、不写文件**。
2. 插件通过 `ctx.paper` 拿 `PaperOrderService`；需 `manifest.data.paper: true`。
3. `trade_mode()` 恒 `"paper"`、`live_order_enabled()` 恒 `False`；纸面包内**零** `xtquant/xttrader/qmt_trader`
   字符串，静态扫描 + 单测双重守门。
4. 账本目录 = `paths.PAPER_STATE_DIR`（默认 `panel-v2/data/panel_v2/paper/`，`PANEL_V2_PAPER_DIR` 覆盖）；
   **不登记进 `WRITABLE_PANEL`**，旧 `data/panel` 一字节不写。
5. 写账本只能走 `app/core/paper/state.py`：文件锁 + 原子替换 + 写前备份（60s 节流）+ `audit.log`。
6. 一键回初始态：`tools/paper_reset.py --yes`；旧账本迁移：`tools/paper_import_legacy.py`。
7. `signal_buy` 条件单依赖 `signals/library.py`，本版**未接**（`signal_provider=None`，不触发）；
   其余 8 类条件单全部可用。

### 4.5 文本目录白名单（v2.1 新增，2026-10-23）

**背景**：`/api/concept.json` 的数据源是 `夏天-activity/概念追踪/` 的 Markdown 知识库
（总表 + 每个概念的 `概况.md`），不是 JSON 文件。

**规则**：

1. 目录登记在 `paths.READABLE_TEXT_DIR`（当前 `concept_tracking` / `daily_review` / `event_ledger`），
   插件在 `manifest.data.text` 声明；未声明/未登记 → `ctx.text_dir(name)` 抛 `PermissionError`。
2. `ctx.text_dir(name)` 只返回目录 Path，**只读**；插件自行读文件，但不得写。
3. 仍然禁止 `open(...,"w")` / `write_text` / `os.replace` 等写操作（`cutover_gate` 静态扫描）。
4. 当前使用：`concept` 插件（`/api/concept.json`）、`review` 插件（`daily_review`）、
   `event` 插件（`event_ledger`，事件台账，2026-11-21 新增）。

### 4.6 实时活跃市值快照（`data.amv_live`，2026-10-24 新增）

**背景**：旧 8800 `/api/amv_research.json?live=1` 的分子是「现在这一刻的逐股活跃市值」，
数据源 `engine/executor/amv_live.py::stocks_snapshot()`（内部是 `amv_store.step_one_day`
v9 递推，与 tick_feed 同一条算路）。这是**重模块 + 读 QMT** 的组合，插件两样都拿不到：
`amv_live` 顶层 `import numpy` / `amv_store`，且要连 QMT `get_full_tick`。
若让插件自己 import，就是 N 套连接与降级分支（理由同 §4.1 `ctx.quotes` / §4.3 `ctx.feed`）。

**规则**：

1. 门面是 `app/core/amvlive.py`，插件经 `ctx.amv_live` 用，**必须**在 `manifest.data.amv_live`
   声明 `true`；未声明 → `ctx.amv_live` 抛 `PermissionError`。非布尔值 → `ContractError`。
2. 接口只有两个：
   - `ctx.amv_live.snapshot() -> dict | None`，形状同旧仓
     `{date, asof, state_date, all_amv, base_all, stocks:{code6:[amv,alive,sh,chg,amt]}}`；
   - `ctx.amv_live.last_error() -> str | None`，失败原因（`timeout` / `<ExcType>: <msg>` /
     `empty` / `bad_snapshot`），供上层填 `live_err`。
3. 缓存：盘中 25s / 盘外 300s（旧端 `_RS_LIVE_TTL_ON/OFF` 同值）；**失败也写缓存**，防连点打穿 QMT。
   并发：非阻塞锁 + 线程 `join(6s)`，上一轮还在算就返回旧帧，超时不 kill。
4. core 启动期**不 import** 本模块（`main.py` 不引用），只在首次调用时动态 import；
   旧仓 import 根 `<WS>/engine` 临时插进 `sys.path`，**只删本次新增条目**，不留残留。
5. **口径零复制**：本门面不算任何指标，只说「何时调、多久缓存、失败怎么报」；
   算路唯一源仍在 `engine/executor/amv_live.py`。
6. 当前使用：`compat` 插件（`/api/amv_research.json?live=1` 的分子）。

### 4.7 盘后落盘缓存（`ctx.cache_read` / `ctx.cache_write`，2026-11-07 新增）

**背景**：收盘数据是算好的，面板重启/重开后不该再重算。内存 TTL 只在进程内有效，
所以给插件一个「算一次、存下来」的口子：路径由 core 管（`data/panel_v2/_cache/<plugin>/<name>.json`），
插件不自己 open/建目录。

**规则**：

1. 名字只允许 `[A-Za-z0-9_.-]`（≤64），防路径穿越；路径由 `paths.plugin_cache_path` 拼。
2. `cache_read(name)`：不存在 → `FileNotFoundError`；损坏/非对象 → `ValueError`。
3. `cache_write(name, payload)`：原子写（tmp → replace），**无备份/审计**（缓存可重算）。
4. **三条铁律（调用方守，core 不做业务判断）**：
   - 空数据不写：榜单/序列 0 条、`ok=false` 不得写入；
   - 失败不写：取数失败/超时/降级回上一交易日的结果不得写入；
   - 日期对齐：读时 payload 数据日必须等于当前应有交易日，不等当 miss。
5. 当前使用：`compat_watchlist`（日更富化）、`compat`（amv_research）、`compat_kline`/`kline`（当日分时）。

### 4.8 交易日时钟（`ctx.trade_clock`，2026-11-07 新增）

**背景**：盘后落盘、预热、页面「数据日」三处都要判「今天是不是交易日、该看哪一天」。
此前三个插件各写一份 16:10 时钟，只看周末不判节假日。

**接口**（`app/core/trade_clock.py`，唯一日历源 = `engine/common/trading_calendar`）：

| 方法 | 语义 |
|---|---|
| `is_trading_day(d)` | 交易日；日历不可用 → 工作日兜底并标 `degraded()` |
| `expected_data_date8(now)` | 该看的数据日：交易日 15:00 后=当天，之前/非交易日=最近交易日 |
| `postclose(now)` | 数据固定窗口：非交易日，或交易日 ≥ **16:40**（链 READY_DEADLINE；16:10 只是启动） |
| `prev_trading_date(d)` / `latest_trading_date(d)` / `status(now)` | 辅助 |

插件**不得**再自建时段常量；需要注入时间时传 `now=`。

### 4.9 跨插件产物只读（`ctx.output_read`，2026-11-07 新增）

一个指标一个 owner：产物归生产插件，消费方只读、不重算。
`ctx.output_read(plugin_id, name, default=None)` 读另一个插件输出目录的 JSON（`data/panel_v2/<plugin>/<name>.json`），
缺失/损坏 → `default`。当前使用：`intraday` 读 `thermometer/index_880008_series.json`。

### 4.10 盘后预热（`app/core/prewarm.py`，2026-11-07 新增，非插件接口）

后台线程每 60s 读后台看板（`data/panel/ops_status.json`）：
看板 `meta.trade_date` == `trade_clock.expected_data_date8()` 且清单 `ready_sources` 全部「新鲜」→
按 `data/panel_v2/prewarm_plan.json` 并行 GET 首屏端点，让落盘缓存先热。
未就绪不预热；单任务失败只记录，同一数据日最多重试 3 次。
清单条目支持 `{codes}` + `codes_from`（从 panel JSON 按字段/过滤条件取代码，core 不含业务常量）。
**只用于「知不知道数据好了」，绝不参与链自己判断跑不跑。**

### 4.12 只读 Parquet 目录白名单（`data.parquet` / `ctx.parquet_dir`，v2.3 / core 0.4.0 新增）

**背景**：本地离线分钟行情以按标的切分的 Parquet 文件存放在 `data/cache/tdx_5m/` 与 `data/cache/tdx_1m/`。插件禁止硬拼 `DATA_DIR / "cache"` 绕过白名单，也不允许对 Parquet 目录执行任何写操作。

**规则**：

1. 白名单登记在 `app/core/paths.py::READABLE_PARQUET_DIR`（当前：`tdx_5m` → `<DATA_DIR>/cache/tdx_5m`，`tdx_1m` → `<DATA_DIR>/cache/tdx_1m`），并提供查询函数 `paths.parquet_dir(name) -> Path | None`。另在 `paths.py` 定义只读历史归档根常量 `PANEL_HISTORY_DIR = OUT_DIR / "panel_history"`。
2. 插件必须在 `manifest.data.parquet` 中显式声明所需目录名（字符串数组），加载期由 `validate_manifest()` 校验均在 `READABLE_PARQUET_DIR` 内；`Manifest.public()["data"]["parquet"]` 对外暴露已声明列表。
3. 运行时通过 `ctx.parquet_dir(name) -> Path` 获取目录路径：未声明或不在核心白名单抛 `PermissionError`，目录缺失抛 `FileNotFoundError`。
4. **严格只读**：插件仅可读取目录内已有 `.parquet` 文件（如 `pyarrow.parquet`），严禁写入或调用 `.to_parquet(`（由 `cutover_gate.py` 静态拦截）。

### 4.13 可插拔时光机上下文与钩子契约（`ctx.sim` / `sim.*`，v2.3 / core 0.4.0 新增）

**最高铁律（可插拔零残留）**：Core 只提供极薄的请求级虚拟时钟与隔离接缝（`app/core/sim_clock.py`），**不含任何策略、撮合或账本业务逻辑**。所有时光机/模拟盘业务均由独立插件 `sim` 通过 `ctx.register_hook("sim.*", ...)` 挂载；当 `sim` 被禁用或删除（无 `sim.*` 钩子注册）时，Core 100% 退回原实盘行为，零报错、零副作用、零破坏任何现有功能与门禁。

**1. 上下文与门面（`app/core/sim_clock.py` / `ctx.sim`）**：

- `SimContext`（frozen dataclass）：`mode`（`"live" | "replay"`）、`session_id`、`as_of_date`（`YYYYMMDD`）、`as_of_time`（`HH:MM:SS`）、`reveal: bool`、`blind: bool`、`daily_watermark`（$T < 15:00$ 为 `prev_trading_date(D)`，否则为 $D$）、`stream_ts`（东八区 Unix 秒级时间戳）。
- 门面函数：`get_sim_context()` / `set_sim_context(ctx)` / `reset_sim_context(token)` / `is_replay()` / `effective_now()` / `daily_watermark()` / `stream_ts()` / `cache_scope(granularity="stream")` / `is_revealed()`（实盘态无迷雾恒 `True`，回放态返回 `ctx.reveal`）。
- 合法导入路径：插件通过 `ctx.sim` 访问完整门面，或从 `app.core.contract` 导入转口的 `SimContext` / `get_sim_context` / `is_replay`（**不放宽** `arch_guard.py::ALLOWED_CORE_MODULES`）。

**2. HTTP 中间件与控制面硬拦截（`app/core/main.py::_sim_clock_middleware`）**：

- 仅当 `get_hook("sim.clock_resolve")` 已注册且非 `/api/p/sim/*` 的 `/api/*` 请求携带 `X-Sim-Session` / `X-Sim-Date` 请求头或 `sim_session` / `sim_date` 查询参数时触发解析并绑定 `ContextVar`，请求结束在 `finally` 中无条件 `reset_sim_context(token)`；若实盘态（无 `X-Sim-Session`/`X-Sim-Date`）携带 `X-Sim-Universe` 头或 `sim_universe` 查询参数，则仅绑定 `SimContext(mode="live", session_id=<uid>)`（`is_replay()` 仍恒 `False`，零时间帷幕、零写闸门），供 `paper.service` 钩子按用户主动选择路由至对应实验宇宙。
- `/api/p/sim/` 自身的会话控制请求**豁免**时间帷幕与写闸门，允许 `sim` 插件自由管理会话与读取历史数据。
- 回放态下硬拦截 `/api/notify/enqueue`、`/api/notify/test`、`/api/news/ingest`、`/api/shell/run-script`、`/api/shell/restart`，直接返回 `409 {"ok": false, "error": "sim_read_only", "detail": "回放态禁止触发实盘控制面操作"}`。

**3. 透明拦截接缝与钩子表（`sim.*`）**：

| 钩子名 | 签名与返回值 | Core 消费位置与无钩子默认行为 |
|---|---|---|
| `sim.clock_resolve` | `(params: dict) -> SimContext \| dict \| None` | `main.py::_sim_clock_middleware`；未注册时中间件完全透传实盘 |
| `sim.panel_json` | `(name: str, sim_ctx: SimContext) -> dict \| None` | `ctx.panel_json(name)`；回放态未命中或无钩子时 **Fail-Closed 抛 `FileNotFoundError("回放态禁读实时快照: <name>")`** |
| `sim.write_sandbox` | `(op: str, name: str, payload: Any, sim_ctx: SimContext) -> Any` | `ctx.panel_write` / `panel_lock` / `state_write` / `misc_write` / `jsonl_append` / `ops_run` / `ops_action` / `run_subprocess`；未放行（返回 `None`/`False` 或无钩子）一律抛 `PermissionError("SimReadOnly: 回放态禁止写入生产数据")` |
| `sim.quotes` | `(method: str, sim_ctx: SimContext, *args, **kwargs) -> Any` | `app/core/quotes.py` 与 `live_quotes.py` 全部对外实时入口；回放态物理断绝 eltdx/外网，无钩子返回安全空值（`None`/`[]`/`{}`/空快照） |
| `sim.amv_live` | `(sim_ctx: SimContext) -> dict \| None` | `app/core/amvlive.py::snapshot()`；回放态物理断绝 QMT 与后台线程，无钩子返回 `None` |

- `ctx.trade_clock`：调用方未显式传 `now` / `d` 时，内部统一读取 `sim_clock.effective_now()`（实盘态 100% 等价于 `datetime.now()`）。
- `ctx.cache_read` / `ctx.cache_write`：回放态下 `cache_read` 直接抛 `FileNotFoundError`，`cache_write` 静默跳过不落盘，彻底杜绝污染实盘盘后缓存。

**4. SQLite `TEMP VIEW` 时间帷幕（`apply_sqlite_time_veil`）**：

回放态下 `ctx.db_read(name)` 在施加 `PRAGMA query_only=ON` 前按 `main.sqlite_master` 与 `PRAGMA main.table_info` 核验真实表与列后动态建内存 `TEMP VIEW`（实盘态零调用）：

| 数据库 | 表名 | 过滤条件（已核验实盘列与格式） |
|---|---|---|
| `track_pool.db` | `kline` / `factor` / `sentiment` / `signal` / `fundamental_extra` / `trades` | `trade_date <= '<W_daily>'`（`TEXT YYYYMMDD`） |
| `track_pool.db` | `corp_action` | `event_date <= <int(W_daily)>`（实盘为 `INTEGER YYYYMMDD`；自动兼容 `TEXT`/`ex_date`） |
| `track_pool.db` | `float_shares_events` / `fundamental` | `eff_date <= '<W_daily>'` / `COALESCE(NULLIF(announce_time,''), report_date) <= '<W_daily>'` |
| `amv_board.db` | `daily_total` / `sector_daily` / `board_flow` / `stock_amv` / `stock_top` / `stock_flow` / `stock_state` | `date <= '<YYYY-MM-DD>'`（实盘均为 `TEXT YYYY-MM-DD`） |
| `ths_index.db` | `index_daily` | `date <= '<W_daily>'`（实盘为 `TEXT YYYYMMDD`） |
| `news.db` | `news_raw` / `news_group` | `source_ts <= <stream_ts>` / `first_source_ts <= <stream_ts>`（`INTEGER` 秒级时间戳） |
| `buy_signal.db` | 全部业务表（`stock_signal` / `etf_signal`） | `WHERE 1=0`（空视图屏蔽单日覆写剧透） |

### 4.14 可插拔 Provider 插件协议（`kind` / `provides` / `ctx.import_provider_sdk`，v2.4 / core 0.5.0 新增）

**背景**：为贯彻 `docs/ARCHITECTURE.md`「微内核冻结 + 一切数据源可插拔替换」原则，行情、实时推送与活跃市值快照驱动不再焊死在 `app/core/`，而是通过标准 `kind: "provider"` 插件挂载；卸载或替换任意数据源插件无需改动核心代码或任何域插件。

**1. 插件类型（`kind`）与能力声明（`provides`）**：

- `manifest.kind` 必须属于 `KNOWN_PLUGIN_KINDS = {"domain", "provider", "extension"}`（默认 `"domain"`，未知值抛 `ContractError`）：
  - `"domain"`：自包含业务域插件（默认，严格 R1–R6 零豁免）。
  - `"provider"`：可替换数据源/行情/推送驱动插件。
  - `"extension"`：可选壳级 UI 扩展插件（挂入壳标准插槽或根路由，可随时拆卸）。
- 可选字段 `manifest.provides: list[str]`：
  - **仅当 `kind == "provider"` 时允许非空**；`domain` / `extension` 若声明非空 `provides`，加载期直接抛 `ContractError`。
  - 允许的能力白名单 `KNOWN_PROVIDER_CAPABILITIES`（自动去重保序，未知能力抛 `ContractError`）：
    `quotes`、`quotes_ex`、`quotes_f10`、`live_quotes`、`feed`、`amv_live`。
  - `Manifest.public()` 仅在 `provides` 非空时包含 `"provides": [...]`，确保既有 `domain` 插件 `public()` 输出 100% 向后兼容。
- **能力冲突拦截**：在 `resolve_plugin_order()` 中对所有已启用插件做能力唯一性校验；若两个已启用 `provider` 声明同一能力 `cap`，按插件 `id` 字典序拒绝后者并在 `errors[m.id]` 记入 `"能力冲突: ..."`，阻止冲突插件加载。

**2. 确定性 Provider-Before-Domain 加载顺序**：

- `resolve_plugin_order()` 在 Kahn 拓扑排序的就绪队列中按 `(0 if kind == "provider" else 1, id)` 排序：
  - 在完整满足所有显式 `depends` 依赖的前提下，所有 `kind == "provider"` 插件**严格先于** `domain` / `extension` 插件完成 `register(ctx)` 与钩子注册。

**3. Core 薄门面、钩子分派与 `NullProvider` 降级**：

- `ctx.quotes` / `ctx.feed` / `ctx.amv_live` 经由 Core 的回放态 Fail-Closed 门面，分派至已注册的 provider 钩子：
  - `quotes.provider`（覆盖 `quotes` / `quotes_ex` / `quotes_f10`）
  - `live_quotes.provider`（覆盖 `live_quotes`）
  - `feed.provider`（覆盖 `feed`）
  - `amv_live.provider`（覆盖 `amv_live`）
- **安全降级（`NullProvider`）**：若无对应 `provider` 启用、钩子未注册或底层驱动不可用，Core 门面自动退化为 `NullProvider`（返回 `None` / 空列表 / 空字典 / 空快照），绝不抛错、不阻塞宿主启动、不造假数据；在时光机回放态下，Core 门面先于 provider 执行 Fail-Closed 拦截。

**4. 受控 SDK 导入（`ctx.import_provider_sdk(module_name)`）与沙箱边界**：

- `provider` 插件**严禁**修改 `sys.path`（R2 维持零豁免）；导入环境/工作区底层 SDK 必须统一调用 `ctx.import_provider_sdk(module_name)`：
  - 仅 `manifest.kind == "provider"` 且声明了匹配能力时放行，否则抛 `PermissionError`：
    - `"eltdx"` → 需在 `provides` 中声明 `quotes` / `quotes_ex` / `live_quotes` / `feed` / `amv_live` 之一；
    - `"xtquant"` / `"xtquant.xtdata"` → 需声明 `feed` / `amv_live` 之一；
    - `"engine.executor.amv_live"` → 需声明 `amv_live`。
  - Core 在 `_LIB_IMPORT_LOCK` 锁内临时追加所需路径、`importlib.import_module(module_name)` 并在 `finally` 中恢复 `sys.path`，零残留。
- **静态守门边界**：
  - `app/core/arch_guard.py` 仅对 `kind == "provider"` 且声明了对应 `provides` 的插件豁免 `R6_FORBIDDEN_QUOTE` 对应驱动符号（`eltdx`/`TdxClient`、`xtquant`/`xtdata`、`quotes_f10` 的 `urllib.request`/`http.client`/`httpx`/`urlopen`）；**R1、R2、R3、R4、R5 维持 100% 强制拦截**。
  - `tools/cutover_gate.py` 仅对 `kind == "provider"` 且声明 `"quotes_f10"` 的插件豁免 `urllib.request.urlopen`；所有文件写操作、SQL 写、HTTP 写方法与 `subprocess` 仍全局严禁。

## 5. 前端卡片

`frontend.js` 是原生 ES module，无构建：

```js
export default {
  cards: [{
    id: "sector.board",
    title: "板块",
    slot: "main",
    order: 10,
    refreshEvery: 0,          // 可选。>0 时 shell 每隔这么多毫秒调一次 refresh()
    async mount(el, ctx) { /* 渲染 */ },
    async unmount() { /* 清理定时器/监听 */ },
    async refresh() { /* 可选；仅当 refreshEvery>0 才会被调 */ }
  }]
};
```

- 核心提供 `ctx.api.get(path)`，自动加 `/api/p/<id>` 前缀。
- 卡片只能操作自己的 `el`；不得写全局变量、不得依赖其他插件。
- 核心生成 `GET /_plugins`（清单）和 `GET /_plugins/health`（状态）。

### 5.1 自动刷新（v0.2.1 新增，2026-10-23）

**背景**：在 2026-10-23 之前，shell **没有任何定时器**，各插件的 `refresh()` 全是空壳——
自选池卡的盘中现价只在打开页面那一刻抓一次，之后不再变。旧面板是自刷的，这是真实功能回退。

**机制**：卡片自报 `refreshEvery`（毫秒），shell 在挂载后启动定时器，卸载时清除；
页面不可见（`document.visibilityState !== 'visible'`）时跳过 tick；上一轮未完成不重入。

**为什么由卡片声明、而不是 shell 统一刷**：各卡数据的新鲜度差异极大——自选池现价 20 秒一变，
板块榜是 T-1 日线且一次重算几千行。统一刷会造成真实的无效负载（板块卡每 30 秒重算 3,876 行成分股）。
默认 `0` = 不刷新，需要实时性的卡片自己声明。

**当前声明**：`watchlist.main` → `refreshEvery: 20000`（tick_feed 的行情文件 60 秒落一次盘，20 秒足够跟上）。
其余五张卡不声明（数据源本身是日频或按需刷新）。

## 6. 路由与错误

- 所有插件路由统一 `/api/p/<id>/...`；核心负责前缀，插件内部只写相对路径。
- 核心统一异常包装：插件抛错 → 500 + `{"error":"plugin:<id>","detail":"..."}`；健康检查标红。
- 超时：`timeout_ms` 由核心在调用层实现（v1 可用同步超时/线程池；先保证不挂死）。

## 7. 版本与兼容

- `manifest_version` 当前为 1；核心拒绝未知版本。
- `min_core_version`：低于核心版本则拒绝加载，记录原因。
- 破坏性接口变更：核心升 minor，插件同步抬 `min_core_version`；旧插件不静默运行。

## 8. 禁止

- 微服务/多进程插件、微前端、构建链。
- 每个小卡片一个插件（按域拆分）。
- 插件互相 import、共享全局状态、直连数据库。
- 运行时热替换代码；只支持启用/禁用（重启生效）。
- 新版接 QMT/下单/写 `data/panel`。
  **v2.0 修订**：仅 `app/core/feed.py` 可接 QMT 只读行情；纸面下单只允许走 `app/core/paper/`；
  **真实交易通道永久禁止**；`data/panel` 仍禁止写。

### 8.1 口径库白名单（v1.2 新增，2026-10-22）

**问题**：部分指标的口径唯一源在 `夏天-activity/工具/` 下的独立纯函数模块（如 `amv_contrib.py`）。
若插件重写一份就是口径双源（违反“一个指标一个 owner”）；若一律禁 import，这些指标就永远搬不过来。

**规则**：

1. 口径库必须登记在 `app/core/paths.py::READABLE_LIB`（名 → 模块文件路径），且插件在
   `manifest.data.lib` 里显式声明。未登记/未声明 → 拒绝加载。
2. 口径库必须是**纯函数库**：import 期无副作用（不连库、不开文件、不发网络、不起线程）。
   **实测补充（2026-10-23）**：`amv_contrib.py` 在 import 期会 `sys.path.insert(0, 工具目录)` 且不清理，等于把整个工具目录塞进 `sys.path[0]`——任何插件两行 `import amv_regime` 就能绕过 facade。core 的 `ctx.lib` 现在**导入前后快照并恢复 `sys.path`**，并有回归测试锁住。
   核心在加载时做静态扫描，命中 `sqlite3.connect` / `open(` / `urllib` / `socket` / `threading` / `subprocess`
   即拒绝。
3. 口径库只算数学/口径，**不碰数据源**；数据仍由插件通过 `ctx.db_read` 取好后传进去。
4. 插件不得写口径库、不得改其返回值语义；口径变更只能改正本并同步。
5. 每个口径库在 CONTRACT 里列一行“谁用、算的是什么”，新增需说明为何不能重写。

**当前登记（`READABLE_LIB`）**：

| 名 | 模块 | 算的是什么 | 用它的插件 |
|---|---|---|---|
| `amv_contrib` | `夏天-activity/工具/amv_contrib.py` | AMV 变化五档分解（涨跌/流通股/活跃度/新股/停牌）+ 大盘基准，逐股恒等于 ΔAMV | `sector`（`/contrib`） |
| `amv_regime` | `夏天-activity/工具/amv_regime.py` | AMV 双轨多空状态机（MA10 + pct±4%/−2%；共振当天/单轨第二个） | `sector`（`/board_flow` 的 `bull`） |
| `panel_scores` | `夏天-activity/工具/panel_scores.py` | 个股评分的五窗口横截面百分位加权（0–100）与板块内名次轨迹；**2026-10-23 从旧 `dashboard/server.py` 抽出**（`stock_score_map` / `sector_rank_trail` 已改为调它，口径单源） | `sector`（`/score_trail`、`/members?full=1` 的 `score/mkt_rank/sec_rank/trail`） |

## 9. 验收（每个插件）

1. `manifest` 必填字段齐全，`id` 与目录名一致。
2. `register(ctx)` 返回 APIRouter；所有路径在 `/api/p/<id>` 下。
3. 插件代码无直连数据库；`data.write` 为空。
4. `GET /_plugins/health` 中该插件 `ok`。
5. 前端 `frontend.js` 可被 shell 动态 import，卡片 id 唯一，`mount/unmount` 不报错。
6. 改一个字段，diff 只落在一个插件目录。
