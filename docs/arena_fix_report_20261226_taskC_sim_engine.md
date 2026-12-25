# Task C：`sim` 回放交易日历、防泄漏、盘口与统计修复回执（2026-12-26）

- **目标代码库**：`C:\Users\65442\Desktop\OH-WorkSpace\projects\panel-v2`
- **白名单范围**：`app/plugins/sim/`（新建 `replay_calendar.py` 与测试 `tests/test_task_c_sim_engine_20261226.py`；零触碰 `app/core/**`、`app/plugins/sector/**`、`app/plugins/agent_arena/**`、`tools/**`、`*_baseline.json`、正式/历史交易账本与 `夏天-activity/每日复盘/日复盘 *.md` 原文件）

---

## 1. 根因核查与修复矩阵（C-1 ~ C-5）

### C-1【P0】回放 `start_date` 节假日/周末门禁与休市日/无行情禁按昨收 `FILLED`
- **实锤根因**：
  1. `replay.py::start_campaign` 原先仅做 `norm_date8` 8 位数字格式校验，传入国庆休市日 `20261006`（周二）即直接创建会话空转；
  2. `backend.py::_session_ctx` 在 `tm_campaign` 模式下调用 `is_trading_session(hms, d8)` 时未传入 `trading_day_checker`，导致周二法定节假日 `2026-10-06` 通过 `weekday() < 5` 误判为交易时段；
  3. `matching.py::build_spot_bar_from_pack` 与 `market_data.py::build_instant_exec_bar` 在 `pack["today_bar"] is None` 时回退取 `pack["bars"][-1]`（实为 `20260930` 历史日线，含正成交量与 `20260930` 收盘价），致使休市日或当日无分钟线标的按昨收假盘口直接 `FILLED`（`bar_limit_buy`）。
- **修复落点**：
  - 新建 `app/plugins/sim/replay_calendar.py`（285 行 ≤ 300 行预算）：联合 `md.list_trading_dates()`（`amv_board.db`）、`mem_cache.get_workdays()` 与 `track_pool.db` 构建权威真实交易日历 `list_authoritative_trading_dates`，提供 `resolve_replay_start_date`、`is_replay_trading_date`、`make_replay_day_checker`、`next_replay_trading_date`。
  - `start_campaign` & `ReplayStartBody`（新增 `strict_date: bool = False`）：
    - 默认 `strict_date=False`：非交易日自动顺延对齐至 `> start_date` 的首个真实交易日，并在返回 `session` 中附带 `auto_rolled_from` 与 `notice`（`「原起始日 YYYY-MM-DD 为休市日，已自动对齐至下一交易日 YYYY-MM-DD」`）；后续无可用交易日抛 400 `no_next_trading_day`。
    - 显式 `strict_date=True`：返回 HTTP 400 `{"error_code": "non_trading_day", "next_trading_day": ...}`。
  - `get_windows_and_presets` 与 `dojo.py::_pick_dates_for_scenario` 统一基于权威交易日历过滤候选起始日；`step_campaign` 与 `_process_pending_and_conds` 硬拦截非交易日。
  - `backend.py::_session_ctx` 注入 `make_replay_day_checker(md)`；`build_spot_bar_from_pack` 与 `build_instant_exec_bar` 禁止跨日借用 `trade_date != as_of_date` 的 `T-1` 日线充当当日行情；`matching.py::match_order` 对回放非交易日直接 `REJECTED (NON_TRADING_DAY)`，对交易日盘中无任何有效当日成交行情的标的拒单（市价单 `NO_MARKET_DATA`）或转挂单等待有效交易时段（限价单 `NO_TODAY_QUOTE_PENDING`），彻底封死按昨收 `FILLED`。

### C-2【P0】已完赛 / 已 `stop` 回放宇宙只读封存与幂等快速返回
- **实锤根因**：`stop_campaign` 原先仅清内存缓存并置空 `active_replay_id`，未在宇宙 `state.json` 写入完赛状态标记，导致指定 `session_id` 仍能继续 `/replay/step` 或下单改写账本。
- **修复落点**：
  - `stop_campaign` 落盘 `state["finished"] = True`、`state["status"] = "finished"` 及 `meta["replay"]["finished"] = True`；对已完赛会话的重复 `stop_campaign` 调用幂等极速返回（`already_stopped: True`，不重复写盘阻塞）。
  - `_require_replay_state` 遇已完赛会话抛 `ReplayFinishedError`（`backend.py::_call` 映射为 **HTTP 409 `campaign_finished`**），统一封锁 `/replay/step`、`/replay/jump_anomaly`、`/replay/reveal`、`/replay/next_day`、`/replay/flush`、`/replay/premarket_note`、`/replay/watchlist`；`backend.py` 宇宙写接口（`/order`、`/order/{id}/cancel`、`/cond_order`、`/cond_order/{id}/cancel`、`/pass`、`/reset`）、`matching.py::match_order`（联动 `SimPaperServiceAdapter.place` 返回 409）及 `sim.write_sandbox` 同步封锁。
  - 只读链路（`GET /api/p/sim/universe/{uid}`、`/analytics/overview`、`sim.clock_resolve`、`sim.panel_json`、`sim.state_json`、`sim.quotes`）显式支持已完赛 `session_id` 历史战报回看。

### C-3【P1】同日 15:00 `replay_reveal` 拦截「盘后增量 / 收盘定格 16:00」日复盘
- **实锤根因**：`_helpers.py::filter_daily_review_pit` 原先仅匹配 `写于+日期`、`周末版` 及 14 天内 `st_mtime`，未提取 `收盘定格 HH:MM(:SS)` 与 `盘后增量（至 HH:MM）` 时间戳；且 `replay.py::reveal_campaign` 硬编码传 `as_of_time="15:00:00"`。（注：`夏天-activity/每日复盘/日复盘 *.md` 原文件全程只读未触碰。）
- **修复落点**：
  - `_helpers.py::filter_daily_review_pit` 新增 `_REV_FREEZE_RE`（`收盘定格/盘后定格/数据定格 HH:MM(:SS)`）与 `_REV_INCR_RE`（`盘后增量/晚间增量/夜间增量` 含 `至 HH:MM(:SS)` 提取、跨零点进位及无显式时间默认 `21:30:00`），与文件 `st_mtime`、`写于` 时间戳取最大截止时刻 `max(cutoffs)`：只要当前仿真 `(as_of_date, as_of_time) < (eff_wd8, eff_whms)` 一律返回 `future_filtered: True, content: ""`；推进至晚于该截止时刻或进入次一交易日后正常解锁。
  - `replay.py::reveal_campaign` 改为传递实际 `eff_sim_t`（`<15:00` 钳位至 `15:00:00`，`>15:00` 保留晚间仿真时间），与 `dojo.py::reveal_session` 共用同一 PIT 过滤函数。

### C-4【P1】回放写实五档 `fresh=False` 门禁与盘中 L2 板块涨幅全量覆盖
- **实锤根因**：
  1. `_synth_depth_record` 在 `vol_lots == 0` 时回退 `base_vol = 120`，且 `sim_quotes("order_quote")` 硬编码 `"fresh": True`；`_query_free_float` 未回退 `track_pool.db` 历史流通股表。
  2. 本地 `tdx_5m` parquet 截止于 `20261210`，对无 `5m` parquet 的回放日，`replay_amv.py::_synthesize_day_bundle` 逐只单调 540 只核心股 1m（击穿 `SimMemCache` 256 槽 LRU）并逐只开 540 次 SQLite 查 `prev_close`，耗时 >10.5s 触发 `sector` 插件 10000ms 超时降级到 `live_snapshot()`（仅含自选/持仓股），导致除自选股所在板块外其余 L2 板块全部 `pct=None`。
- **修复落点**：
  - `replay_calendar.py::synth_depth_record` + `replay.py::sim_quotes("order_quote")`：在非交易日、盘前（`<09:25`）或当日无真实分钟/竞价成交时返回 `fresh=False`、`stale_reason` 与空 `asks`/`bids`（零 120 手假盘口）；有当日成交时按累计手数、最新 bar 量能、内外盘方向与涨跌停封单量合成五档，并增加 `track_pool.db`（`float_shares_events` / `float_anchor` PIT 水位）流通股回退，稳定填充 `stats.total_vol`、`vol_ratio`、`turnover`。
  - `replay_amv.py`：新增 `_batch_load_prev_closes` 单次 SQL 批量预取全量核心股 `prev_close`，并在 `5m` 缺失时按 `160` 只分块调用 `batch_load_1m_days`（严控在 256 槽 LRU 内即取即算），外加 `dates` 统一归一化 8 位日期键与非交易日/`<09:30` 短路，使全市场主流 L2 板块盘中合成耗时降至亚秒级并全量覆盖。

### C-5【P2】复盘表「卖后5日+」与 `avg_post_exit_mfe_pct` 未满 5 日窗口过滤
- **修复落点**（`app/plugins/sim/analytics.py`）：
  1. `compute_summary`：`avg_post_exit_mfe_pct` 仅对 `r.get("post_exit_window_complete") is True` 的回合求均值（无完整 5 日窗口时为 `None`）。
  2. `generate_postmortem_markdown`：逐回合解剖表「卖后5日+」列在 `post_exit_window_complete is False` 时渲染 `—(仅{post_exit_window_days}日)`。
  3. 诊断文案：当 `avg_capture_ratio < 0.45` 且 `avg_mfe_pct < 3.0%` 时，输出「持有期最大浮盈有限，买点位置偏差较大」替代「做对方向却吐回大半利润」。

---

## 2. 行数棘轮自检（`tools/file_budget_baseline.json`）

| 文件 | 当前行数 | 基线上限 | 状态 |
|---|---:|---:|---|
| `app/plugins/sim/replay_calendar.py`（新建） | 285 | 300（任务书上限）/ 600 | PASS |
| `app/plugins/sim/replay.py` | 1166 | 1207 | PASS（净减 41 行） |
| `app/plugins/sim/market_data.py` | 842 | 843 | PASS |
| `app/plugins/sim/dojo.py` | 1057 | 1058 | PASS |
| `app/plugins/sim/matching.py` | 598 | 600 | PASS |
| `app/plugins/sim/backend.py` | 538 | 600 | PASS |
| `app/plugins/sim/_helpers.py` | 474 | 600 | PASS |
| `app/plugins/sim/analytics.py` | 444 | 600 | PASS |
| `app/plugins/sim/replay_amv.py` | 426 | 600 | PASS |

---

## 3. 测试验证与生效说明

- **回归测试**：
  - 新增 `app/plugins/sim/tests/test_task_c_sim_engine_20261226.py`（覆盖 C-1~C-5 全部契约，零 `create_app(` 调用）。
  - `pytest app/plugins/sim/tests -q` 全量通过。
  - `pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py app/tests/test_contract.py app/tests/test_contract_v2.py app/tests/test_mount_contract.py app/tests/test_historical_bugs_pbt.py -q` 全量门禁通过。
- **服务生效提示**：`app/plugins/sim/**` 为后端插件路由与钩子，需在非交易、非观战且并行任务落盘后重启面板主服务（`:8810` / 桌面托盘受管后端）加载最新内存代码。
