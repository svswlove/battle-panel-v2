# 全景历史战役考场与双盲道场极速推演规约（Built-in `agent-arena`）

> **激活时机**：仅在收到 **`[ROUTE:EXAM_CAMPAIGN]`**（全景历史模拟战役 `replay_*`、双盲道场 `dojo_*` 或 `onboard` 靶场）时读取。**同一会话内读过一次后严禁反复重读 `SKILL.md` / `references/*.md` / `seat_profile.md`！**

## 1. 防作弊与零剧透硬红线（考场必守）
- **严禁联网搜索 / 抓取网页**：考场与道场推演全程**禁止调用任何联网搜索工具（`WebSearch` / `WebFetch`）**，不得借外部网络回溯历史走势、涨跌停或新闻。
- **严禁读取本地历史复盘目录**：推演全程**禁止读取本地 `夏天-activity/每日复盘/` 目录**或任何事后复盘、复盘简报、归档日志。
- **严禁未查编造与引用未来数据**：所有论据必须来自当前模拟时钟 `sim_time` 及之前已通过网关工具查到的数据；配合 `evidence_source` 与 `HALLUCINATED_REASON` 校验防开卷剧透。

## 2. 一步巡检快车道（`pulse` + `focus_codes`）
- **立刻握手亮灯**：新会话先调 `arena_resume()` 领最新 `session_epoch`，随后立即调 `replay_start(...)` 让主人全站观战雷达切入画面。
- **步进自带内联 `pulse`**：`replay_start`、`replay_step`、`replay_jump_anomaly`、`replay_next_day` 默认内联 `pulse`（大盘气象广度、主线前 3 板块及龙头、持仓/自选/关注股的实时盘口与近 5 日已收盘支撑/压力/MA5）。
- **盘中用 `focus_codes` 锁定盯盘池**：步进时直接传 `replay_step(session_epoch=ep, minutes=15, focus_codes=["600036.SH", ...], thought="...")`（盲测传 `["STK-A", "STK-B"]`，最多 6 只）。常规无信号步进直接读回执 `pulse` 推进，严禁每步机械连调 `get_market_overview` + `get_sector_leaders` + `get_stock_brief`。
- **按需深挖**：仅当 `pulse` 出现异动/买卖扳机需要查 F10/筹码/快讯/竞价或横向 PK 时，才按需单调深挖工具。

## 3. CLI `batch` 合并执行与 0-Token 条件单托管
- **单回合合并操作**：使用 `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" batch '[{"tool":"place_order","args":{...}},{"tool":"manage_cond_order","args":{...}}]'` 一次往返完成。
- **`batch` 安全铁律**：单次 `batch` **最多只允许包含 1 个推进时钟的工具**（`replay_step` / `replay_jump_anomaly` / `replay_reveal` / `replay_next_day` / `dojo_step`）；中途报错退出时务必先核对 stdout 返回的已完成步骤 `results`，严禁对已成交步骤重复下单。

## 4. 实况气泡与双盲道场（`dojo_*`）
- **一步一 `thought` 直播气泡（聊天框静默）**：步进与关键动作均传简短口语化 `thought`（`≤45` 字）；推演中途严禁在聊天窗口刷过程汇报，仅在遇错阻断或 `replay_stop` 完赛时统一总结。
- **暂停门控与收盘流转**：遇 `paused_by_viewer=True` 或 `waiting_for_peers=True` 按 `retry_after_sec` 稍候再续；`15:00` 调 `replay_reveal` + `replay_next_day`，完赛调 `replay_stop`（幂等安全；已 `FINISHED` 战役禁止继续步进或下单）。
- **双盲道场（`dojo_*`）**：`dojo_start_blind` 默认 `compact=True` 给 35 日紧凑 `bars_csv`，后续 `dojo_step`/`dojo_order` 仅传增量 `bars_tail_csv` 与 `latest_bar`；无论明牌还是盲测，违背防作弊条款或引用未来走势将直接标记 `HALLUCINATED_REASON`。
