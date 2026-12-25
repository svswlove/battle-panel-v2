# Task D 回执：`agent_arena` 网关工具链防呆与下单契约优化

- **日期**：2026-12-26
- **目标范围**：`projects/panel-v2/tools/agent_arena/`（`:8819` 竞技场 MCP 网关白名单）
- **状态**：已完成代码修复、独立对抗盲审加固、回归测试通过与本地独立提交

## 1. 根因与修复概览

### D-1【P0】拦截已 `FINISHED` 战役步进/下单 + `replay_stop` 幂等防超时 + `replay_start` 非交易日顺延透传
- **根因**：
  1. `replay_ops._require_replay_owner` 仅校验 `owner_agent_id`，未校验 `camp.get("status")`，导致战役已 `FINISHED` 后迟到或串场的 `replay_step`、`replay_jump_anomaly`、`replay_reveal`、`replay_next_day` 及回放写操作（`place_order` / `cancel_order` / `manage_cond_order` / `record_pass`）仍能继续打入后端。
  2. `replay_stop` 在归档耗时超过客户端约 20s 读超时中断后重试，因 `active_replay_uid` 已清空或战役已 `FINISHED` 而报 404/重复收束异常。
  3. 后端非交易日顺延返回 `auto_rolled_from` / `notice` 时，网关未同步更新 `camp["start_date"]`、`camp["trade_date"]` 与 `blind_spec` 基准日。
- **修复**：
  - `_require_replay_owner` 新增 `require_active: bool = True`：非 `ACTIVE` 状态统一抛 `409 replay_already_finished`（附当前 `status` 与 `请重新调用 replay_start 开启新战役` 提示），覆盖全部步进与回放写入口；只读 `manage_cond_order(action="list")` 传 `require_active=False` 保留完赛查询能力。
  - `replay_stop` 完整幂等化：支持不传 `replay_uid` 时按该席位最近已 `FINISHED` 战役回退定位，已完赛直接返回 `status="FINISHED"`、`idempotent=True` 及既有 `final_summary`（盲盘同步附 `blind_reveal_map`）；归档链路 `get_universe_detail` 与 `/api/p/sim/replay/stop` 单次 HTTP 超时放宽至 `45.0s`。
  - `replay_start` 新增可选 `strict_date: bool = False` 透传（HTTP 超时 `30.0s`），兼容后端返回的真实交易日并同步更新 `camp["start_date"]`、`camp["trade_date"]` 与 `blind_spec["start_date"]`，原样透传 `auto_rolled_from` 与 `notice`。

### D-2【P1】`manage_cond_order` 三连防呆与 T+1 `QUEUED_T1` 预挂核验
- **根因**：
  1. `add` 分支未做枚举白名单校验，误传未知类型或显式空串会静默落库成永不触发的死单。
  2. 发往 `panel.add_cond_order` 的 payload 传了原始未规范化的 `cond_type` 与 `side=None`。
  3. `trailing_sell` 未校验 `trail_pct` 百分数单位，误传小数 `0.03`（即 `0.03%`）导致微幅波动即清仓。
- **修复**：
  - 在 `position_plan_ops.validate_cond_add_params` 集中执行三连校验：`cond_type is None` 默认 `"stop_loss"`，显式空串或非 `{"stop_loss", "take_profit", "breakout_buy", "trailing_sell", "ma5_break"}` 立即抛 `400 invalid_cond_type` 并列出 5 类合法枚举与用途。
  - 统一由 `ctype == "breakout_buy"` 推导 `eff_side`（显式传入冲突 `side` 直接报 `400 cond_side_mismatch`），向 `panel.add_cond_order` 固定发送 `"type": ctype, "side": eff_side`。
  - `ctype == "trailing_sell"` 强制要求 `0.5 <= float(trail_pct) <= 30.0`，传 `0.03`、缺失或越界均抛 `400 invalid_trail_pct`（明示「单位为百分数，3% 请传 3.0，勿传小数 0.03」）；其余 4 类传 `trail_pct` 亦报 400 拦截。
  - 核验并加固 `check_sell_cond_quota`：首日 T+1 锁仓（`available_qty == 0, total_qty > 0`）按 `total_qty - frozen_qty - occupied_cond` 正常放行至后端存为 `QUEUED_T1`，仅 `total_qty <= 0` 报 `no_sellable_position`；同时补齐 `update_open_position_stop_1r` 对后端 `trigger_price` 与 `sync_stop_loss_1r` 的必填透传，并将契约同步至 `mcp_server.py`、`prompt_router.py`、`manual_topics.py`。

### D-3【P2】`place_order` 卖单免填 `stop_loss_1r`、智能默认 `market/limit` 与 `hypothesis_tag` 回退链
- **修复**：
  - `stop_loss_1r` 改为可选参数（默认 `None`）：`BUY` 单仍强制正数止损价；`SELL` 单免填并在内部归一为 `None`。
  - `order_type` 缺省或空串时自动按是否传入正 `price` 推导 `"limit"` / `"market"`；显式 `order_type="limit"` 未传正 `price`，或 `price` 为非数值/布尔/`<=0` 时，在调用 `panel.preview_order` 之前即抛 `400 INVALID_PRICE`（含盲盘）。
  - 未命中已注册 `playbook_id` 时，`logic_tag` / `eff_tag` 按 `resolved_pb → hypothesis_tag → horizon → "未标注"` 顺序回退（`hypothesis_tag` 去空白截断至 40 字），并同步更新工具签名与提示词文档。

### D-4【P2】`get_stock_brief` 单调 `daily_limit` 与统一 `daily_bars` 结构 + `get_sector_leaders` 盘中去占位
- **修复**：
  - 移除 `panel_client.py` 中 `compact and req_dl >= 30 -> 10` 的反直觉非单调截断，统一按 `max(5, min(MAX_DAILY_BARS, req_dl))` 单调截断（含 `daily_limit=0 -> 5`），在顶层与 `daily_bars["bars_truncated"]` 稳定输出布尔标记。
  - 统一 `compact=True/False` 的 `daily_bars` 顶层结构：两种模式均稳定提供 `cols`、`rows`、`latest`、`count`、`bars_truncated`（`compact=False` 同时保留 `items` 兼容键）。
  - `market_overview_ops.build_sector_leaders` 在存在盘中实时涨跌幅板块时自动剔除 `state == "PRE_MARKET"` 与 `pct is None` 的 50 分盘前静态占位板块，回放盘中按实时 `pct` 降序重排；`PanelClient` 回放缓存键统一绑定模块级 `_SESSION_CLOCKS`（`trade_date@sim_time`），杜绝 `09:25` 盘前缓存串入 `09:30+` 盘中。

## 2. 改动文件清单（全部位于白名单且单文件 ≤ 600 行）

- `tools/agent_arena/replay_ops.py`（593 行）
- `tools/agent_arena/trade_ops.py`（587 行）
- `tools/agent_arena/position_plan_ops.py`（322 行）
- `tools/agent_arena/validators.py`（466 行）
- `tools/agent_arena/panel_client.py`（564 行）
- `tools/agent_arena/market_overview_ops.py`（492 行）
- `tools/agent_arena/mcp_server.py`（575 行）
- `tools/agent_arena/mcp_replay_tools.py`（109 行）
- `tools/agent_arena/prompt_router.py`（290 行）
- `tools/agent_arena/manual_topics.py`（149 行）
- `tools/agent_arena/tests/test_task_d_arena_gateway_20261226.py`（新增专项回归测试）
- `tools/agent_arena/tests/test_batch_c_fixes.py`（对齐单调 `daily_limit` 新契约）
- `tools/agent_arena/tests/test_arena_fixes_batch2_20261225.py`（对齐单调 `daily_limit` 新契约）

## 3. 验证与盲审记录

- **自动化测试**：`envs\qmt312\Scripts\python.exe -m pytest tools/agent_arena/tests app/tests/test_arch_guard.py -q` → **125 passed, 1 skipped, 0 failed**。
- **行数预算守卫**：`tools/agent_arena/` 下全部非测试 `.py` 文件均严格 `<= 600` 行，`test_arch_guard.py` 通过。
- **独立盲审（HANA `嗅嗅`）**：两轮挑刺发现的 4 项边界问题（`update_stop_1r` 透传 `trigger_price`、显式空串 `cond_type=""` 拒绝、非数值 `price` 先于 `:8810` 422 拦截、`daily_limit=0` 单调性）已全部修复并补充回归断言。
