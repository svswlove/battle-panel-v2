# BattlePanel 本地数据源与 HTTP 接口速查

> 仅在需要读取作战面板行情、主线、选股、情绪、快讯数据时加载本文件。
> **原则**：优先直读 `<DataDir>` 下的本地 JSON / SQLite（零端口依赖、最快最稳）；若 BattlePanel 正在运行，也可请求本地 HTTP 接口。

## 1. 本地文件直读表（推荐）

| 业务维度 | 本地文件路径（相对 `<DataDir>`） | 关键字段 / 表名 |
|---|---|---|
| 大盘 0AMV 多空状态 | `panel/amv_regime_latest.json` | `date`, `state`, `reason`, `metrics` |
| 建议仓位上限 | `panel/position_cap_latest.json` | `cap_pct` / `position_cap`, `date` |
| 0AMV 主线雷达 v3 | `panel/amv_mainline_v3_latest.json` | `meta.asof`, `by_code.<board>.{name, grade, total_score, pct, leaders}` |
| 板块温度简表 | `panel/sector_temp_latest.json` | `date`, `sectors[]` |
| 复盘六格数据 | `panel/review_six_cells_latest.json` | `date`, `cells` / 六格汇总字段 |
| 社区公开选股快照 | `panel/selection_latest.json` | `date`, `stats.hits`, `groups[].rows[]`（`精选Top30` 等） |
| 恐慌广度分位 | `panel/panic_breadth.json` | 历史与最新恐慌广度读数 |
| 盘中指数与广度 | `panel/intraday.json`、`panel/amv_live.json` | `market_quotes`（10 只核心指数）、实时广度 |
| 当日自选池 | `panel/watchlist.json` | `groups`, `items[].{code, name}` |
| 情绪周期与连板 | `track_pool.db`（SQLite 只读） | 表 `sentiment`（`trade_date`, `ts='close'`, `zt_total`, `dt_total`, `lb2plus`, `height`, `up_cnt`, `down_cnt`, `stage`） |
| 7×24 快讯事件库 | `news/news.db`（SQLite 只读） | 表 `news_raw` + `news_tag`（`trade_date`, `time_text`, `title`, `content`, `stock_codes`, `stock_names`, `usability`） |
| 全 A + ETF 中文名表 | `stock_names.json` | `names.<code6>`（例如 `names["300972"] = "万辰集团"`） |

## 2. 本地 HTTP 接口（可选，面板运行时可用）

- 端口获取：读取 `<PortableRoot>/state/runtime_port.txt` 中的端口号（默认 `8810`，冲突时自动顺延至 `8811..8819`）。
- 常用只读接口（`http://127.0.0.1:<port>`）：
  - `GET /api/p/amv/regime` — 大盘多空状态
  - `GET /api/p/amv/position_cap` — 仓位上限
  - `GET /api/p/sector/mainline_v3` — 主线雷达 v3
  - `GET /api/p/review/six` — 复盘六格
  - `GET /api/selection` — 社区公开选股池
  - `GET /api/panic` — 恐慌广度
  - `GET /api/p/emotion/payload?history_days=60` — 情绪温度计与近 60 日序列
  - `GET /api/intraday.json` — 盘中指数与广度快照
  - `GET /api/p/news/list?view=all` — 当日快讯列表
  - `GET /api/p/watchlist/list` — 用户自选池

## 3. 数据纪律

- 读取 SQLite 时请使用只读模式（`mode=ro`）且绝不执行写操作；
- 任何缺失文件或空字段一律在输出中标注 `—`，绝不编造数字。
