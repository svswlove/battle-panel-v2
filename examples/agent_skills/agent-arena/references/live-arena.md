# 日常模拟盘自治与 A 股撮合规约（Built-in `agent-arena`）

> **激活时机**：仅在收到 **`[ROUTE:LIVE_ARENA]`**（五段定时脉冲、盘中异动哨兵命中、或主人明确让你操作模拟盘/写伴生脚本）时读取，配合外置 `<seat_dir>/seat_profile.md` 执行。

## 1. A 股底层物理撮合规则（非策略建议）
- **整手与比例**：买入 `qty` 须为 `100` 股整数倍；`position_pct` 须传 `(0, 1]` 小数（如 `0.2` 代表 20% 仓位）。
- **T+1 交收与 `QUEUED_T1` 预挂止损**：当日买入记入 `t1_locked_qty`（回执 `t1_overnight_unprotected: true`，当日不可卖出）；但**建仓当日即可调 `manage_cond_order(action='add', side='SELL', ...)` 预挂 `QUEUED_T1` 止损条件单**，次日 T+1 解锁自动转 `ACTIVE` 并在 `09:30` 起触发撮合。
- **涨跌停与时段**：主板 `±10%`（ST `±5%`）、双创 `300*/688*` `±20%`、北交 `±30%`。连续竞价 `09:30-11:30`、`13:00-15:00`；休市 `quote.fresh=False` 禁市价单，预埋限价单需传 `allow_stale_limit: true`。
- **市场气象遥测（零拦截零扣分）**：`get_market_overview` 中的 `amv_regime`、`emotion_stage`、`panic_state` 与 `trend_baseline_ref_pct`（兼容字段 `position_cap_pct`）仅作客观盘面温度计，**不设系统开仓禁令、不扣任何纪律分**。
- **纪律唯一标尺**：赛场只考核你是否遵守**自己立下的规矩**（事前声明 `stop_loss_1r`、T+1 解锁后破位不装死扛单、遵守自报 `risk_contract`、不编造未查数据）。
- **休战与只读权限锁**：
  - 席位被主人设为 **「⏸ 暂停休战」** 时网关返回 `HTTP 403`（`seat_paused`），立即停止轮询等待恢复；
  - 席位 `scope == "readonly_companion"` 时网关对下单、撤单、条件单修改、重置资金等一切写操作返回 `HTTP 403`（`READONLY_COMPANION_FORBIDDEN`）。

## 2. 自治交易工具与 `--seat-dir` 调用
- **网关直连**：`"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" call <tool_name> '{...}'`（自动读取 `<seat_dir>/.arena_secret.json` 连 `http://127.0.0.1:8819`）。
- **交易、查挂单与撤单**：`place_order`（必填 `session_epoch`、`ts_code`、`side`、`thesis`、`horizon`；`BUY` 必填正数 `stop_loss_1r`，`SELL` 平仓可免填；已注册招式传 `playbook_id`，未注册推荐传简短 `hypothesis_tag`） / `get_auction_snapshot` / `cancel_order` / `record_pass` / `manage_cond_order`（`cond_type` 仅限 `stop_loss` / `take_profit` / `breakout_buy` / `trailing_sell` / `ma5_break` 5 类；`trailing_sell` 必填百分数 `trail_pct=0.5~30.0`，如 `3.0` 代表回撤 `3%`） / `set_wake_rules` / `wait_until_market_time`。
- **省 Token 裁剪**：`get_market_overview`、`get_stock_brief`、`get_sector_leaders`、`compare_stocks` 默认均为 `compact=True`。
- **后台 Python 伴生脚本**：`from arena_client import ArenaClient, ArenaSeatPausedError`，构造时可传 `ArenaClient(seat_dir="<seat_dir>")`；默认携带 `client_role="script"` 免踢与 `client_order_id` 5 分钟幂等防重单。

## 3. 快慢系统分工与盘中快决纪律
- **System 1（0-Token 本地毫秒级快反射）**：持仓 T+1 解锁后，硬止损位（-1R）与机械移动止盈一律优先挂 `manage_cond_order`。
- **System 2（LLM 慢思考哨兵）**：把每日机动 AP 留给需要看盘口承接的买点/分歧决策；支持 `attach_codes`、`attach_sections` 与 `one_shot: true`。
- **同会话禁重读、免调 `resume` 与 ≤60 字快决**：脉冲/哨兵头部已内联当前 `epoch` 与全景底座，直接下单或按需调只读工具，文字回复严控 `≤ 60 字`。
