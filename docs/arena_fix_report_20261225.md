# Agent Arena（伙伴功能）与 Sim 综合修复及统一前复权（QFQ）交付报告

- **交付时间**：2026-12-26 01:31（CST / 北京时间）
- **仓库分支**：`projects/panel-v2` · `main`（仅本地提交，未执行 `git push` / `git tag`）
- **覆盖任务书与指令**：
  1. **夏天 (`xiatian`)**：`夏天-activity/研究/20261225_AgentArena问题修复任务书_给Gemini.md`（P1-1..P1-3、P2-1..P2-4、P3-1..P3-2）
  2. **小乔 (`xiaoqiao`)**：`Hubagent/小乔/arena-任务书-20261225-判卷与行情口径修复.md`（P0-1..P0-5、P1-1..P1-4、P2-1..P2-2）
  3. **知夏 (`zhixia`)**：`OH-Works/任务书/2026-12-25_agent-arena未来函数与判卷环境口径修复_任务书.md`（批次 A / B / C）
  4. **补充批次 D（独立提交）**：去除 384KB `SESSION_ROLLOVER_BYTES` `[日切轻装提醒]` 对 Agent Prompt 与 `arena_save_debrief` 回执的信息污染
  5. **主人全局口径拍板（批次 E）**：「**价格统一使用前复权（QFQ）。**」

---

## 一、本地 Git 提交清单（按时间顺序）

| Commit SHA | 类型与说明 | 核心覆盖项 |
|---|---|---|
| `6d3763a` | `fix(sim)` | 封堵盘中 `max_gain_pct/max_dd_pct` 建仓前时点前视与 `15:00 reveal` 晚间复盘（`st_mtime`/晚间内容）未来泄漏；`880006` 盘中 `limit_down=None` + 收盘回填已核验 `dt_total`；`09:30` 开盘首根 bar 触发活跃条件单；支持 T+1 锁仓预挂 `QUEUED_T1` 条件单并在次日日切解锁晋升 |
| `8c4e3a2` | `fix(agent-arena)` | 盘后/次日盘前已定格日终快照统一合成 `CLOSE (15:00:00)` 并隔离 `latest.eod` 不覆盖盘中仓位上限；`mainline_top` 同链条重叠成分股去重与 `mainline_chains` 折叠；`880005.SH/880006.SH` 标注 `quote_kind='breadth_index'` 并剔除伪涨跌停价笼；新增 `get_auction_snapshot`（第 35 项 MCP/HTTP 工具，回放严格服从 `sim_clock`）；哨兵 `fresh=True` 强门禁、竞价专用规则类型与除权跳空防误触保护 |
| `da3f2ec` | `fix(agent-arena)` | `tomorrow_call` 硬判卷器支持买入前分时前序低点防前视、除权折算、同股多分支预判保留、`TRIM_OR_EXIT` 卖出比例 `<30%` 标注 `PARTIAL_EXECUTION` 与 `allow_next_day_hold`；`place_order` 原生接收 `playbook_id` + `manage_playbooks(action='tag_history')` 旁路补标文件 `playbook_tag_overrides.json`（零改动历史原始账本）；T+1 锁仓回执 `t1_overnight_unprotected`、预挂 `QUEUED_T1` 与 `manage_cond_order(action='update_stop_1r')` 同步持仓 1R；写接口 `field_errors` 一次性批量返回；`arena_resume` 同会话幂等与 `epoch_mismatch` 方向提示；非盲测外部证据标注 `unscouted_symbol=True` 而非误扣 `hallucinated`；`get_arena_manual` 支持 9 个主题分章按需查阅 |
| `66d96fe` | `fix(agent-arena)` | **批次 D（独立提交）**：移除 09:00 早盘脉冲与 21:00 晚间复盘 Prompt 中基于 384KB 会话文件体积的 `[日切轻装提醒]`（完整保留 `skill_sync_note` 技能热更新提示）；从 `arena_save_debrief` 顶层返回移除 `context_rollover` 提示对象；保留 `inspect_session_rollover` 统计供面板后台读取，保留 `replay_ops.py:592` 战役结束后的 `context_rollover_hint` 不动 |
| `cf346de` | `docs(pbt)` | 将 `6d3763a`、`8c4e3a2`、`da3f2ec`、`66d96fe` 登记入 `docs/BUG_TO_PBT_MAP.md` |
| `ac4c8a2` | `fix(agent-arena,sim)` | **批次 E（统一前复权 QFQ）**：新增 `app/shared/arena_qfq.py`（`track_pool.db` `kline LEFT JOIN factor` + 盘中未入库 `corp_action` 前复权补偿 + 历史成交/止损/阈值跨日仿射坐标映射）；全面统一 `evolution.py`、`arena_call_grader.py`、`arena_evolution_math.py`、`discipline.py`、`pick_alpha.py`、`kline_marks.py`、`campaign_replay_data.py`、`campaign_detail.py`、`sim/{_helpers,analytics,backend,replay}.py`、`tools/agent_arena/{auction_ops,backtest_ops,mcp_server}.py` 为前复权（`qfq` / `qfq_at_asof`） |
| `09536ae` | `docs(pbt)` | 将 `ac4c8a2` 登记入 `docs/BUG_TO_PBT_MAP.md`（136/136 active fix commits 100% 映射） |

---

## 二、逐项修复核对表

### 1. 未来函数与回放时点泄露封堵（知夏 A1 / A2 + 夏天 P2-3）
- **盘中区间极值时点前视（A1）**：
  - `app/plugins/sim/_helpers.py` (`make_price_series_fn.intraday_window_bar`)、`app/plugins/sim/analytics.py` (`_compute_excursion`)、`app/plugins/sim/dojo.py` (`_summarize_dojo_trades`)：按成交时间戳 `[entry_hm, exit_hm]` 裁剪首尾交易日分钟线极值，绝不再把下午建仓前的早盘高点计入持仓 `max_gain_pct` / `MFE` 或建仓前的早盘低点计入 `MAE`。
- **15:00 `dojo_reveal` / `replay_reveal` 泄露晚间复盘（A2）**：
  - `app/plugins/sim/market_data.py` (`get_daily_review`)：对 `15:00` 揭晓时刻增加文件 `st_mtime`（当日 `> 15:30` 落盘视为盘后晚间稿）与晚间标题/盘后特征词双重门禁，回放 `15:00` 严格返回 `filtered_future_review=True`，不剧透晚间主观复盘与次日计划。
- **`09:30` 开盘跳空首根 bar 漏触发条件单（夏天 P2-3）**：
  - `app/plugins/sim/_helpers.py` (`build_open_0930_bar`) 与 `app/plugins/sim/replay.py` (`_scan_breakpoints` / `_process_pending_and_conds`)：跨过 `09:30` 时合成开盘首笔虚拟 bar 参与条件单扫描，确保跳空低开破止损在 `09:30` 当刻触发而非延迟至 `09:31` 分钟收盘。

### 2. 统一前复权（QFQ）与跨除权判卷/持仓/标记对齐（主人全局指令 + 小乔 P0-1/P0-2/P1-1 + 知夏 C1）
- **统一前复权底层引擎（`app/shared/arena_qfq.py`）**：
  - 从 `track_pool.db` 批量加载 `kline LEFT JOIN factor`，按锚定日 `(s_anc, b_anc)` 还原前复权 OHLC，并对盘中尚未跑日终 `factor` 同步的除权日自动叠加 `corp_action` 表 `(m, c)` 前复权补偿（指数/广度代码自动豁免复权）。
  - 提供 `qfq_price_on_date(bars, d8, raw_px)`，将历史某日记录的成交价、1R 止损价、预判阈值精确仿射映射到当前前复权坐标系（无除权时恒等不变）。
- **次日预判硬判卷器（`app/shared/arena_call_grader.py` + `app/plugins/agent_arena/evolution.py`）**：
  - **前复权除权对齐**：自动识别 `written_on` 至 `target_trade_date` 之间的前复权仿射偏移（如 `600256.SH` 2026-12-25 派息 `0.21` 元：昨收原价 `8.35` → 前复权 `8.14`，证伪位 `8.11 → 7.90`、`8.24 → 8.03`，触发位 `8.22 → 8.01`、`8.46 → 8.25`，当日真实前复权涨跌 `-0.61%`）。
  - **分时前序低点防前视**：`evolution.py` 自动注入当日 1 分钟线至 `grade_due_calls`；仅当**首笔买入时刻之前**已出现 `<= 证伪位` 低点才判 `INVALIDATED_BUT_FORCED`，买入之后的午后回落明确标注「系后续回落，不追溯判违纪」；纯日线无分时可证时亦绝不妄扣逆计划硬买帽子，且偏离触发价窗口的成交标记 `price_window_mismatch=True`。
  - **同股多分支与卖出比例**：去重键纳入 `(target_date, symbol, action, trigger_cond, invalidation_price)`，同股同日低吸+突破双分支完整保留输出；`TRIM_OR_EXIT` 实际卖出占持仓 `<30%` 自动标记 `PARTIAL_EXECUTION`，并支持 `allow_next_day_hold` `1+1` 观察容错。
- **全链路前复权覆盖**：
  - `arena_evolution_math.py` (`build_position_episodes`)：保留真实人民币现金盈亏 `pnl` 的同时，将 `entry_price`、`exit_price`、`stop_loss_1r` 与日线极值统一对齐至前复权坐标系，消除跨除权日虚假大回撤与 `post_exit_mfe_pct` 失真。
  - `discipline.py` / `pick_alpha.py` / `kline_marks.py` / `campaign_replay_data.py` / `campaign_detail.py`：跨除权持仓不再误报 `stop_breach`（扛单破 1R）；K 线同图 `B/S` 旗帜（`price` 为前复权，保留 `raw_price`）与战役战报 K 线全部对齐前复权蜡烛。
  - `sim/{_helpers,analytics,backend,replay}.py`：回放盘口 `order_quote`/`live_snapshot`/`depth`/`stock_aux`、断点扫描及撮合涨跌停基准价统一改用 `qfq_at_asof`（当日成交价与实盘一致，前收盘与均线自动前复权对齐除权参考价）。
  - `tools/agent_arena/{auction_ops,backtest_ops,mcp_server}.py`：`get_auction_snapshot` 统一从 `adjust='qfq'` 提取前复权 `pre_close`；`get_backtest_bars` 强制统一 `adjust='qfq'`（拒绝 `none/hfq/raw`）。

### 3. 招式归因、历史补标与 T+1 隔夜保护（小乔 P0-3 / P0-4 / P1-3 / P1-4）
- **`place_order(playbook_id=...)` 与旁路补标**：`place_order` 原生接收已注册 `playbook_id`（或 `'EXPLORE'`）并落入 `sim` 订单/成交记录；`manage_playbooks(action='tag_history', ...)` 支持按 `order_id` / `exec_id` / `ts_code` / `trade_date` 写入旁路表 `playbook_tag_overrides.json`，不触碰任何历史 `orders.jsonl` / `executions.jsonl`。已为 `xiaoqiao` 将 2026-12-25 `688343.SH` (`ord_20261225_535ff55d`, `ex_014f00b99896`, `2300@52.34`) 旁路映射至 `N4`（实测 `open_positions_count=1`）。
- **T+1 首日锁仓预挂单与 1R 同步**：首日买单成交且 `available_qty == 0` 时回执显式返回 `t1_overnight_unprotected=True`；`manage_cond_order(action='add')` 在 T+1 锁仓日自动创建 `status='QUEUED_T1'` 预挂保护单（严禁超持仓总股数），次日日切解锁自动晋升为 `ACTIVE`；新增 `manage_cond_order(action='update_stop_1r')` 同步更新 `state.json` 持仓 `stop_loss_1r` 与 `position_plan_overrides.json`。
- **非盲测外部证据审计（P1-3）**：实盘纸面模式凭主人小抄或盘口委托簿直接下单不再误标 `hallucinated=True`，改标中性字段 `unscouted_symbol=True`（盲测战役继续严抓 `HALLUCINATED_REASON`）。

### 4. 行情概览、主线去重、广度口径、竞价工具与哨兵保护（小乔 P0-5 / P1-2 / P2-1 / P2-2 + 夏天 P1-1 / P1-2 / P1-3 / P2-1 / P2-2 + 知夏 B1 / B2）
- **日终定格快照与字段隔离**：收盘后及次日开盘前基于已确认日终产物合成 `CLOSE (15:00:00)` 快照，日终静态字段隔离在 `latest.eod`，不覆盖盘中 `position_cap_pct`；全市场成交额补齐 `market_turnover_prev_yi` / `market_turnover_delta_pct`；回放盘中 `limit_down=None` 附明确说明，15:00 收盘优先回填 `sentiment.dt_total`。
- **主线同源折叠**：`mainline_top` 对核心成分股高度重叠（`>= 67%`）的同链条子板块自动折叠进 `mainline_chains`，释放 Top5 槽位给独立主线。
- **广度伪指数洁净化**：`880005.SH` / `880006.SH` 在 `get_stock_brief` 与 `get_auction_snapshot` 中统一返回 `quote_kind='breadth_index'`，`limit_up=None, limit_down=None`，盘前剔除昨残留伪现价并结构化输出 `breadth`。
- **新增 `get_auction_snapshot` 工具**：一次拉取 1~20 只标的 `pre_close`、`09:15–09:25` 竞价撮合价、开盘涨幅、竞价量额、自由流通换手率、未匹配余量与尾盘方向，回放态严格服从 `sim_clock`。
- **哨兵 `fresh` 守门与除权防误触**：`quote.fresh == False` 时严禁触发 `price_above/below`；新增 `auction_price_above` / `auction_price_below` 专属竞价窗口规则；除权日现价跌破旧未复权阈值但高于前复权折算位时触发单次免扣 AP 的 `[corporate_action_suspected]` 保护提示。

### 5. 校验器批量报错、幂等续接、手册分章与批次 D 轻装提醒清理（夏天 P2-4 / P3-1 / P3-2 + 知夏 C2 + 批次 D）
- **结构化批量报错**：`arena_save_debrief`、`manage_playbooks`、`set_wake_rules` 等写接口一次性返回完整 `details.field_errors: [{field, issue}]` 列表；`arena_resume` 同会话重连幂等不递增 `session_epoch`，`epoch_mismatch` 明确区分「推进了 N 次」与「回退了 N 次」。
- **手册分章查阅**：`get_arena_manual(topic=...)` 支持 `overview / quickstart / tools / discipline / wake_ap / replay / evolution / debrief / faq` 9 个分章主题。
- **批次 D（`66d96fe`）**：彻底移除 09:00 脉冲与 21:00 晚间复盘 Prompt 中基于 384KB 会话文件大小的 `[日切轻装提醒]`（保留 `skill_sync_note`），移除 `arena_save_debrief` 返回中的 `context_rollover` 提醒字段，保留 `replay_ops.py:592` 战役结束 `context_rollover_hint` 不变。

---

## 三、测试、守门与在线服务热重载验收

1. **自动化测试与静态守门**：
   - `app.core.core_guard`：`[core_guard] PASS: core_freeze + file_budget + test_isolation`（`app/core/**`、`themes/**`、`tools/*_baseline.json` 零改动，全部源码文件严守 `<= 600` 行及基线红线）。
   - `app.core.arch_guard`：零架构违规。
   - `pytest app/plugins/agent_arena/tests tools/agent_arena/tests`：**`162 passed, 1 skipped`**（含新增 `test_arena_fixes_batch2_20261225.py`、`test_arena_fixes_batch3_20261225.py`、`test_arena_batch_d_rollover_20261225.py`、`test_arena_qfq_unification_20261225.py`）。
   - `pytest app/plugins/sim/tests`（业务套件）：全部通过（含新增 `test_arena_fixes_20261225.py`）。
   - `pytest app/tests/test_historical_bugs_pbt.py`：**`29 passed`**（136/136 active fix commits 100% 映射）。
2. **本机服务热重载与新进程实例（未触碰 `BattlePanel.exe` 主进程 `PID 35856`）**：
   - `:8812` 生产面板 Python 后端 Worker：`PID 35044`（uv 子进程 `PID 38032`，启动时间 `2026-12-26 01:29:15`）
   - `:8819` Agent Arena HTTP/MCP 网关：`PID 17772`（uv 子进程 `PID 46736`，启动时间 `2026-12-26 01:29:20`）
   - `:8810` 开发态面板后端：`PID 45368`（uv 子进程 `PID 33424`，启动时间 `2026-12-26 01:29:22`）
3. **三席位技能包官方同步（`arena_client.py sync` via `:8819/arena/bootstrap`）**：
   - `xiatian`（`.hanako/skills/agent-arena-xiatian`）：`synced=true, bundle_hash=8f80433c882a`
   - `xiaoqiao`（`Hubagent/小乔/.agents/skills/agent-arena-xiaoqiao`）：`synced=true, bundle_hash=4ade8bd328c0`
   - `zhixia`（`Hubagent/知夏/.agents/skills/agent-arena-zhixia`）：`synced=true, bundle_hash=46fff60ddbd1`
4. **实盘接口在线核验（`:8812` & `:8810` & `:8819`）**：
   - `GET http://127.0.0.1:8819/arena/health` → `ok=true, tool_count=35`（含 `get_auction_snapshot`）。
   - `GET http://127.0.0.1:8812/api/p/agent_arena/seats/xiaoqiao/evolution?scope=live`（`:8810` 完全一致）：
     - `playbooks[N4].open_positions_count == 1`；
     - `episodes_recent[0]`（`600256.SH` 12-21..12-22）：`entry_price=7.87`、`exit_price=7.805`、`stop_loss_1r=7.59`、`mae_pct=-2.8%`、`post_exit_mfe_pct=6.6%`（全量前复权）；
     - `graded_tomorrow_calls`（`600256.SH` 12-25 两条分支）：双双 `ex_div_adjusted=true`（`8.11→7.90, 8.22→8.01`；`8.24→8.03, 8.46→8.25`），`涨跌=-0.61%`，分支 1 标 `price_window_mismatch=true`，分支 2 注入 1 分钟线验证 `买入时刻(09:31:28)前最低 8.28 未破证伪位 8.03（全天低点 7.99 系后续回落，不追溯判违纪）`。
   - `GET http://127.0.0.1:8812/api/p/agent_arena/kline_marks?code=600256.SH` → 历史买卖点旗帜自动映射前复权 `price=7.87/7.77/7.84`（附 `raw_price=8.08/7.98/8.05`），与前复权 K 线蜡烛完全对齐。
