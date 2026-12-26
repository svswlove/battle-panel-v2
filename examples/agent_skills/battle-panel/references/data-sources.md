# BattlePanel 本地数据源与 HTTP 接口速查

> 仅在需要读取作战面板行情、主线、选股、情绪、排雷、快讯/公告或输出预警草案时加载本文件。
> **原则**：优先直读 `<DataDir>` 下的本地 JSON / SQLite（零端口依赖、最快最稳）；若 BattlePanel 正在运行，也可请求本地 HTTP 接口。

## 1. 本地文件直读表（推荐）

| 业务维度 | 本地文件路径（相对 `<DataDir>`） | 关键字段 / 表名 |
|---|---|---|
| 大盘 0AMV 多空状态 | `panel/amv_regime_latest.json` | `date`, `state`, `amv`, `ma10`, `pct`, `state_days` |
| 建议仓位上限 | `panel/position_cap_latest.json` | `trade_date`, `final_pct`（兼容旧 `cap_pct`） |
| 0AMV 主线雷达 v3 | `panel/amv_mainline_v3_latest.json` | `meta.{asof, mkt_state3}`, `macro_themes[].{theme_name, theme_grade, lifecycle_stage, lifecycle_cn, core_l2}`, `by_code.<board>.{name, grade, state, label, mainline_score, pct}` |
| 板块温度简表 | `panel/sector_temp_latest.json` | `date`, `boards[].{code, name, level, state, pct, weight_delta, amv_pct}` |
| 复盘六格数据 | `panel/review_six_cells_latest.json` | `meta.target_date`, `cells[]` / 六格汇总字段 |
| 社区公开选股快照（仅选股卡 / 两池交叉用） | `panel/selection_latest.json` | `date`, `stats.hits`, `groups[].rows[]`（`精选Top30` 仅供「选股」卡展示或与用户两池交叉补齐主线字段；**每日复盘只体检用户持仓池与当日选股池，绝不铺排全量 Top30**） |
| 用户持仓池（每日复盘排雷池 1） | `panel/watchlist.json`（锁定分组 `stock_holdings`「持仓」）+ `panel_v2/real_ledger/ledger.json` | 优先取 `watchlist.json` 的锁定分组 `stock_holdings`（「持仓」）∪ `panel_v2/real_ledger/ledger.json`（`positions` 含 `qty`/`cost_price` 与 `trades` 交割单，只读展示与复盘体检；导入契约见 `references/real-ledger-import.md`；兼容旧 `panel/real_account.json` / `panel/real_positions.json`） |
| 当日选股池（每日复盘排雷池 2） | `panel/watchlist.json`（`MMDD` 分组）或 `panel/selection_pool.json` | 优先取 `watchlist.json` 中 `name=="MMDD"`（如 `1214`）的股票分组；未建该分组时回退 `selection_pool.json` 的 `pools[YYYY-MM-DD].items` |
| 个股六维打分与 R3 恶庄体检 | `panel_v2/score/latest.json` | `meta.asof`, `rows[].{code, name, score, grade, dna_r3_tox, dna_drift_alarm}`（`dna_r3_tox >= 0.80` 高危、`>= 0.90` 恶庄） |
| 5m 暗中派发风控徽章 | `panel/risk_badges_latest.json` | 仅当 `meta.m5_asof == 目标日` 时读 `by_code.<code6>.stealth_dist`（**跳过**静态 `mae5_*`/`twin_mae` 字段） |
| 恐慌广度 250 日分位 | `panel/panic_breadth.json` | `series[].{date, up_pct, limit_down_pct, median_pct}`（可滚动算 250 日历史分位） |
| 资金主体三层（若有） | `panel/fund_subject_{YYYYMMDD}.json` | `dragon_team.broad_net_yi`, `leverage.series[0].{date, rzye_yi, delta_vs_prev_yi}`, `flow_buckets.series[0].{super_large_yi, large_yi, medium_yi, small_yi}` |
| 盘中指数与广度 | `panel/intraday.json`、`panel/amv_live.json` | `market_quotes`（核心指数）、实时广度 |
| 当日自选池 | `panel/watchlist.json` | `groups`, `items[].{code, name}` |
| 可证伪判断台账（只读） | `panel/hyp_ledger.json` | 顶层为 JSON 数组 `[{id, raised, due, claim, test, status, verified, actual, error_type}]`；供复盘页顶部「🎯 判断台账兑现带」展示 |
| 复盘盯盘草案（可选写槽） | `panel_v2/review/alert_drafts_latest.json` | 唯一允许外部复盘 Agent 写入的联动 JSON（≤3 条，供「预警」页顶部一键确认条读取，格式见 `references/daily-review.md` §6） |
| 情绪周期与连板 | `track_pool.db`（SQLite 只读） | 表 `sentiment`（`trade_date`, `ts='close'`, `zt_total`, `dt_total`, `lb2plus`, `height`, `up_cnt`, `down_cnt`, `stage`） |
| 7×24 快讯与上市公司公告库 | `news/news.db`（SQLite 只读） | 快讯表 `news_raw` + `news_tag`（`trade_date`, `time_text`, `title`, `stock_names`, `usability`）；公告表 `ann_raw`（`trade_date`, `pub_time`, `event_kind`, `code`, `name`, `title`） |
| 全 A + ETF 中文名表 | `stock_names.json` | `names.<code6>`（例如 `names["300972"] = "万辰集团"`） |

## 2. 本地 HTTP 接口（可选，面板运行时可用）

- 端口获取：读取 `<PortableRoot>/state/runtime_port.txt` 中的端口号（默认 `8810`，冲突时自动顺延至 `8811..8819`）。
- 常用只读接口（`http://127.0.0.1:<port>`）：
  - `GET /api/p/amv/regime` — 大盘多空状态
  - `GET /api/p/amv/position_cap` — 仓位上限
  - `GET /api/p/sector/mainline_v3` — 0AMV 主线雷达 v3
  - `GET /api/ai/review/prompt` — 获取当日实时组装的复盘数据包、提示词与 `battle-panel` 契约全文（供工坊与外部 Agent 复用）
  - `GET /api/review.md?paper=1` / `GET /api/review.md?theme=` — 复盘纸面 / 文档视图
  - `GET /api/review_six.json` — 复盘六格（root 挂载）
  - `GET /api/review_ledger.json` — 近 30 日复盘判断台账兑现摘要（root 挂载，支持 `?date=YYYYMMDD`，回放态自动防前视掩码）
  - `GET /api/p/alert/alert/list` — 预警清单与复盘盯盘草案 `review_drafts`
  - `GET /api/selection` — 社区公开选股池
  - `GET /api/panic` — 恐慌广度
  - `GET /api/p/emotion/payload?history_days=60` — 情绪温度计与近 60 日序列
  - `GET /api/intraday.json` — 盘中指数与广度快照
  - `GET /api/p/news/list?view=all` — 当日快讯列表
  - `GET /api/p/watchlist/list` — 用户自选池

## 3. 数据纪律

- 读取 SQLite 时请使用只读模式（`mode=ro`）且绝不执行写操作；
- 工单内所有路径统一使用 POSIX 正斜杠（如 `C:/.../data/...`），避免 Windows 中文用户名、空格与反斜杠转义问题；
- 调用 Python 辅助脚本时一律使用工单注入的本机便携 Python 绝对路径（双引号包裹，严禁裸写 `python`）；
- 校验 `asof` / `date` 是否等于目标交易日，缺失或过期一律标注 `—` 或 `⚠过期`，绝不编造数字。
