# 改造前基线（2026-12-02）

改造开始前从运行中的 8810 抓的只读快照，用于后续每批验"对外接口没被改坏"。**这三个文件是唯一权威副本，不要另抓、不要就地改。**

| 文件 | 内容 | 抓取时点 |
|---|---|---|
| `routes_openapi_20261202.json` | `/openapi.json` 原样快照，**180 条路由**（路径 + 方法 + 声明的入参出参结构） | 2026-12-02 23:31 |
| `shapes_20261202.json` | 120 个无参 GET 端点的状态码 + 返回顶层字段（13 条非 200，属已知缺数据） | 2026-12-02 23:32 |
| `pytest_20261202.txt` | 改造前全量测试输出（`pytest app tools -q`） | 2026-12-02 23:35 |

## 怎么用

- **URL 零变更**：拿改造后的 `/openapi.json` 与 `routes_openapi_20261202.json` 比路径集合（`paths` 的键）。少一条即红；多一条要说明。

### 已声明的新增路由（多一条要说明）

基线之后**有意新增**的根路径端点，登记在 `tools/shadow_check.py` 的 `DECLARED_NEW_ROUTES`
（表外的任何多出路由照旧判 fail；软验时单独列 `declared_new=N` 可见）：

| 路由 | 时间 | 说明 |
|---|---|---|
| `GET /api/health/factor` | 2026-12-07 | 因子健康汇总：对账模式（LOCAL/ELTDX）、对账时间、自愈数、未解释清单、顶栏状态灯 |
| `GET /api/p/{amv/research,thermometer/breadth_880,dashboard/{dashboard,gates},sector/{card,spark,intraday,track,track_backfill_status},kline/sparks,watchlist/{enriched,state,search}}` + `POST /api/p/watchlist/{search,add,remove,move,reorder,group/{add,rename,remove,reorder}}` | 2026-12-07 | 第三阶段 root_routes 收口（共 21 个 `/api/p/<id>/...` 路径）：内部前端主路径改调各插件自有路由 |
| `GET /api/themes` + `POST /api/themes/import` + `DELETE /api/themes/{pack_id}` | 2026-12-12 | 主题系统 v2：多源主题包自动发现、`.zip` 主题包安全体检导入与用户主题卸载 |
| `GET /api/p/valuation/data` | 2026-12-14 | 估值雷达结构化快照只读接口（原生四页估值面板主读口，保留 `/meta`、`/view`、`/files/{name}` 不变） |
| `GET /api/ops/tasks` + `GET /api/ops/tasks/{job_id}/log` + `POST /api/ops/tasks/{job_id}/{pause,run}` | 2026-12-21 | 运维任务中心 Phase 1（影子模式）：任务台账查询、白名单日志读取、暂停开关与单飞受控触发 |

### 已声明的退役路由（第三阶段清理，共 41 个路径）

不修改只读的 2026-12-02 快照文件；经主人逐项确认退役或迁入 `/api/p/<id>/...` 后不再保留于根路径的端点，统一登记在 `tools/shadow_check.py` 的 `DECLARED_RETIRED_ROUTES`（表外缺失仍判 fail）：

- **整模块/整链退役（4 个）**：`/api/review_chart.json`（旧复盘交互图表链）、`/api/p/state_tree/{days,intraday,tree}`（已撤出 NAV 的 `state_tree` 插件）。
- **零调用 root_routes 兼容层清理（16 个）**：`alert`（`/api/{alert_todo.json,alert_plan.json,push_types.json,alerts}`）、`amv`（`/api/{stock_amv/{ts_code},amv_live.json,amv_regime_latest.json,position_cap_latest.json}`）、`thermometer`（`/api/temperature_latest.json`）、`dashboard`（`/api/{battle_plan.json,shell/version,positions.json,status,real_positions,search/all}`）、`sector`（`/api/{sector/health,sector_amv/{code},sector_kline/{code}}`）。
- **内部迁移至 `/api/p/<id>/...` 后退出的冗余 root 路由（21 个）**：`/api/{amv_research,amv_research.json,breadth_880.json,dashboard.json,gates,sector_card.json,sector_spark.json,sector_intraday.json,sector_track.json,sector_track_backfill_status,kline_sparks}`，以及 `watchlist` 非 legacy 所需的 8 条（`/api/watchlist/{groups,state,move,reorder,group/{add,rename,remove,reorder}}`）。
- **保留 root 兼容（kline legacy + shell）**：`kline` 读/F10/health（10 条）、`watchlist` legacy 5 条（`/api/watchlist.json`, `GET/POST /api/watchlist/search`, `POST /api/watchlist/{add,remove}`）、`/api/etf_sector_map.json`、`/api/shell/{status,search}` 与通配 `/{name}.json`。
- **顶层字段不变**：拿改造后的同名端点与 `shapes_20261202.json` 比 `top` 数组。字段减少即红；新增字段可接受但要记录。
- **测试基线**：通过数不得低于 `pytest_20261202.txt` 里的通过数；因删僵尸而移除的测试须逐条列名。

## 抓取环境

- 服务：`127.0.0.1:8810`，uvicorn `app.core.main:app`，进程 PID 18848，已连续运行约 3 天，抓取时未重启。
- 解释器：Python 3.14.6（UV）。
- 抓取方式：只读 HTTP GET，未写任何生产文件。
