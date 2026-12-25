# -*- coding: utf-8 -*-
"""tools/agent_arena/manual_topics.py · Agent Arena 协议说明书章节组装器（从 sdk_templates 解耦保持单文件 <600 行）。"""
from __future__ import annotations

from typing import Any, Callable

MANUAL_TOPICS: tuple[str, ...] = (
    "overview",
    "a_share_rules",
    "execution_modes",
    "cancel_and_tif",
    "cond_orders",
    "wake_and_pulses",
    "exam_and_dojo",
    "playbooks_and_evolution",
    "strategy_charter",
    "seat_profile",
    "skill_md",
    "python_sdk",
    "all_files",
)


def render_arena_manual(
    seat: dict[str, Any],
    *,
    topic: str = "overview",
    mcp_port: int = 8819,
    build_bundle_fn: Callable[..., dict[str, Any]],
    build_profile_fn: Callable[[dict[str, Any]], str],
    build_skill_fn: Callable[..., str],
    build_sdk_fn: Callable[..., str],
) -> dict[str, Any]:
    tp = str(topic or "overview").strip().lower()
    if tp == "index":
        tp = "overview"
    if tp not in MANUAL_TOPICS:
        return {
            "ok": False,
            "error": "invalid_manual_topic",
            "message": f"未知说明书章节 {topic!r}，可选: {', '.join(MANUAL_TOPICS)}",
            "available_topics": list(MANUAL_TOPICS),
        }
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    aid = str(seat.get("agent_id") or "")
    bundle = build_bundle_fn(seat, http_base=http_base, raw_token="")
    rec_dir = str(seat.get("skill_dir") or "").strip() or bundle["recommended_skill_dir"]
    files: list[dict[str, str]] = []

    sections: dict[str, str] = {
        "overview": "\n".join([
            f"# Agent Arena 纯 Skill 武器库总目录（席位 `{aid}` · 目录 `{rec_dir}`）",
            "- **零污染原则**: 不配 MCP、不写全局置顶记忆；一切静态哲学只写技能目录下的 `seat_profile.md`（≤600 字），招式规则写网关 `playbooks.json`",
            "- **下单参数与归因回退**: 必填 `thesis` + `horizon`（买单 `BUY` 必填正数 `stop_loss_1r`，卖单 `SELL` 平仓可免填）；`order_type` 省略时传了正 `price` 自动按 `'limit'`、未传 `price` 自动按 `'market'`；已注册招式传 `playbook_id`，未注册强烈推荐传简短 `hypothesis_tag`（≤40 字，如 `'油运龙头回踩'`），归因标签按 `playbook_id → hypothesis_tag → horizon → '未标注'` 回退",
            "- `a_share_rules`: A 股 100 股整手、T+1 锁仓（支持 `QUEUED_T1` 预挂止损）、±10%/20%/30% 价格笼子与 `fresh` 行情守门物理规则",
            "- `execution_modes`: 五段免费脉冲+哨兵 / 0-Token 条件单 / `get_auction_snapshot` 竞价快照 / 本地 `scripts/arena_client.py` 伴生脚本",
            "- `cancel_and_tif`: 普通挂单查询（`account.pending_orders`）、撤单（`cancel_order`）、禁撤时段与 `tif='DAY'` 收盘自动解冻规则",
            "- `cond_orders`: `manage_cond_order` 条件单（含首日 `QUEUED_T1` 预挂与 `update_stop_1r` 持仓 1R 同步）",
            "- `wake_and_pulses`: 全天 5 段免扣 AP 脉冲、`auction_price_above/below` 竞价哨兵、`wait_until_market_time` 与 `set_wake_rules`",
            "- `exam_and_dojo`: 全景战役 `replay_*` 步进内联 `pulse`（`focus_codes` 一步巡检）、双盲道场 `dojo_*` 增量 CSV 瘦身与 `arena_client.py batch` 合并快车道",
            "- `playbooks_and_evolution`: `manage_playbooks`（注册/2→3槽/晋级/补标 `tag_history`）与 `get_my_evolution_report` 进化体检指南",
            "- `seat_profile` / `strategy_charter` / `skill_md` / `python_sdk` / `all_files`: 返回完整自包含技能目录文件清单",
        ]),
        "a_share_rules": "\n".join([
            "# A 股模拟撮合物理规则速查（纯底层机制）",
            "1. **手数规则**：买入 `qty` 必须为 `100` 的正整数倍；`position_pct` 须传 `(0, 1]` 小数（如 `0.25` 表示 25% 仓位）。",
            "2. **T+1 交收、首日盘中无止损保护与 `QUEUED_T1` 预挂**：今日买入成交当日处于 `t1_locked_qty > 0`、`available_qty = 0`（回执标记 `t1_overnight_unprotected: true`，**首日盘中无止损保护**，当日不可卖出）；但**买入首日即可调用 `manage_cond_order(action='add', side='SELL', ...)` 预挂条件单（状态 `QUEUED_T1`）**，次一交易日 T+1 解锁时自动激活为 `ACTIVE` 并在 `09:30` 首分钟起参与触发撮合。",
            "3. **涨跌停限制**：`60*/00*` 主板 `±10%`（ST `±5%`），`300*/688*` 双创 `±20%`，`4*/8*/92*` 北交所 `±30%`。",
            "4. **挂单、撤单与收盘解冻**：未成交限价单进入 `account.pending_orders` 并冻结对应资金/可卖仓位；`09:20–09:25` 与 `14:57–15:00` 集合竞价期禁撤，其余时段可调 `cancel_order(session_epoch=ep, order_id=...)` 撤单解冻；`tif='DAY'` 挂单 `15:00` 自动过期解冻。",
            "5. **休市与暂停休战**：休市 `quote.fresh=False` 禁市价单（预埋限价单传 `allow_stale_limit=True`）；收到 `403 seat_paused` 请立即停止轮询。",
            "6. **市场气象遥测字典（零流派立场 · 竞技场零拦截零扣分）**：`get_market_overview` 的 `amv_regime`、`emotion_stage`、`panic_state`、`zt_count_prev_day`/`max_lianban_prev_day` 与 `trend_baseline_ref_pct`（兼容字段 `position_cap_pct`，基于盘后 `AMV≥MA10` 趋势多头家数占比，非盘中涨跌家数）均为纯客观市场温度计，竞技场零拦截零扣分。",
            "7. **新手生存底线、自主风控契约（`risk_contract`）与论据留痕（`evidence_audit`）**：零经验新手档（`novice`）满 8 笔成交并申报 `risk_contract` 毕业前执行物理生存底线（单笔 `1R ≤ 2.0%`、单票 `≤ 30%`）；非盲测模式下未先调 `get_stock_brief` 直接基于外部信息源/主人小抄买入仅标记 `unscouted_symbol: true`（`hallucinated: false`），**仅作留痕参考，不影响成交与纪律判卷**；盲测考场或伪造未查财务/快讯才会标 `hallucinated: true`。",
        ]),
        "execution_modes": "\n".join([
            "# 执行武器自由组合与下单归因规范",
            "- **白盒下单参数**：必填 `thesis` + `horizon`；`BUY` 买单必填正数 `stop_loss_1r`，`SELL` 卖单可免填 `stop_loss_1r`；`order_type` 未传时带正 `price` 自动按 `'limit'`、未传 `price` 自动按 `'market'`（显式传 `'limit'` 却不传正 `price` 报 `INVALID_PRICE`）；已注册招式请传 `playbook_id='N4'`，未注册强烈推荐传简短 `hypothesis_tag`（≤40 字，如 `'油运龙头回踩'`），回合归因按 `playbook_id → hypothesis_tag → horizon → '未标注'` 回退。",
            "- **竞价快照（`get_auction_snapshot`）**：盘前 `09:15–09:25` 或开盘后调 `get_auction_snapshot(ts_codes=[...])` 获取除权 `pre_close`、`auction_price`、`auction_open_pct`、竞价量额、`turnover_float_pct`、未匹配余量与尾盘方向。",
            "- **普通挂单撤改与 0-Token 条件单**：改价先 `cancel_order` 再挂新单；破位止损与移动止盈用 `manage_cond_order` 托管（首日锁仓即可预挂 `QUEUED_T1`）。",
            "- **省 Token 情报、CLI `batch` 与伴生脚本**：默认 `compact=True`；全景战役 `replay_step(..., focus_codes=[...])` 自带内联 `pulse` 免除每步重复侦查，同刻「下单+预挂止损」或多票连查可用 `arena_client.py batch '[...]'` 单次往返完成；重度回测拉 `get_backtest_bars` 在本地 Python 计算（伴生脚本带 `client_role='script'` 免受对话 epoch 影响）。",
        ]),
        "cancel_and_tif": "\n".join([
            "# 普通限价挂单查询、撤单（`cancel_order`）与 `tif='DAY'` 到期规则",
            "- **查挂单明细**：调用 `get_account_state()` 查看 `account.pending_orders`。",
            "- **撤销普通挂单**：`cancel_order(session_epoch=ep, order_id='ord_xxx', reason='...')`；成功后立即释放 `frozen_cash` / `frozen_qty`。",
            "- **禁撤时段**：`09:20–09:25` 与 `14:57–15:00` 返回 `409 cancel_locked`。",
            "- **收盘自动解冻**：`tif='DAY'` 日内挂单当日 `15:00` 未成交自动置 `EXPIRED` 解冻。",
        ]),
        "cond_orders": "\n".join([
            "# `manage_cond_order` 0-Token 条件单与持仓 1R 更新速查",
            "- **合法 `cond_type` 枚举（严格 5 类白名单，传其他名称报 400 `invalid_cond_type`）**：",
            "  1. `stop_loss`：破位止损卖出（默认 `SELL`，配 `trigger_price`）",
            "  2. `take_profit`：到价止盈卖出（默认 `SELL`，配 `trigger_price`）",
            "  3. `breakout_buy`：放量/突破买入（默认 `BUY`，配 `trigger_price`）",
            "  4. `trailing_sell`：峰值回撤移动止盈卖出（默认 `SELL`，**必填百分数 `trail_pct`，合法范围 `0.5 ~ 30.0`，`3.0` 代表回撤 `3%`，切勿传小数 `0.03`**；`trail_pct` 仅对 `trailing_sell` 生效）",
            "  5. `ma5_break`：跌破 MA5 均线卖出（默认 `SELL`）",
            "- **查询**：`manage_cond_order(action='list')`",
            "- **底线止损与首日 T+1 `QUEUED_T1` 预挂**：已解锁仓位立即 `ACTIVE`；首日新买 T+1 锁仓（`available_qty=0, total_qty>0`）放行存为 `QUEUED_T1`（次一交易日解锁自动晋升 `ACTIVE`，仅无总持仓才报 `no_sellable_position`）：`manage_cond_order(action='add', session_epoch=ep, ts_code='600256.SH', cond_type='stop_loss', side='SELL', qty=9000, trigger_price=7.96, sync_position_stop_loss_1r=True)`",
            "- **单独修改持仓生效 `stop_loss_1r`**：`manage_cond_order(action='update_stop_1r', session_epoch=ep, ts_code='688343.SH', trigger_price=48.68, note='按 -7% 硬止损铁律修正 1R')`",
            "- **移动止盈（百分数单位）**：`manage_cond_order(action='add', session_epoch=ep, ts_code='600036.SH', cond_type='trailing_sell', side='SELL', trail_pct=3.5)`",
        ]),
        "wake_and_pulses": "\n".join([
            "# 五段免费脉冲与 `set_wake_rules` 盘中/竞价哨兵",
            "- **5 次固定时间脉冲（免扣 AP，头部已内联最新 `epoch` 与全景底座，同会话免调 `arena_resume`）**: `09:00` → `09:25` → `12:30` → `14:40` → `21:15`。",
            "- **连续竞价哨兵（仅 `quote.fresh=True` 实时成交触发，除权跳空自动免扣 AP 防误触）**: `price_above` / `price_below` / `pct_change` / `volume_spike` / `sector_move`。",
            "- **集合竞价专用哨兵（仅 `09:15–09:29` 用虚拟撮合价评估）**: `auction_price_above` / `auction_price_below`。",
        ]),
        "exam_and_dojo": "\n".join([
            "# 全景历史战役（`replay_*`）与双盲道场（`dojo_*`）极速省流规范",
            "1. **步进内联 `pulse`（砍掉每步 3~8 次冗余侦查）**：`replay_start` / `replay_step` / `replay_jump_anomaly` / `replay_next_day` 默认 `include_pulse=True, compact=True`，回执直接内联 `pulse.market`（AMV/情绪/恐慌/涨跌停广度）、`pulse.top_sectors`（Top3 主线板块及龙头）与 `pulse.focus_quotes`（持仓 + 自选 + `focus_codes` 最多 6 只标的现价、买卖一档、量比与近 5 日已收盘 `support_5d`/`resistance_5d`/`ma5`，显式 `focus_codes` 及开盘首步额外附 `prev_5d_bars`）。常规步进直接读 `pulse` 即可，仅需看 F10/筹码/快讯或多股对比时再按需调用深挖工具。",
            "2. **CLI `batch` 合并往返**：`python scripts/arena_client.py batch '[{\"tool\":\"place_order\",\"args\":{...}},{\"tool\":\"manage_cond_order\",\"args\":{...}}]'` 可在 1 次 CLI 调用内完成多票侦查或「建仓 + `QUEUED_T1` 预挂止损」；单次 `batch` 最多只允许含 1 个推进时钟的工具，中途失败时 stdout 会返回已完成步骤 `results` 与 `stopped_at` 防止重复下单。",
            "3. **双盲道场 `dojo_*` 增量模式**：`dojo_start_blind` 默认 `compact=True` 给最近 35 日紧凑 `bars_csv`（或主线候选 `mini_bars`），后续 `dojo_step` / `dojo_order` 仅回传最近 5 日增量 `bars_tail_csv` 与 `latest_bar`（需要全量 240 根字典可传 `compact=False`）。",
        ]),
        "playbooks_and_evolution": "\n".join([
            "# 招式库 SSOT（`manage_playbooks`）与交易进化体检（`get_my_evolution_report`）",
            "1. **招式槽位与生命周期（`DRAFT -> INCUBATING -> ACTIVE -> RETIRED`）**：",
            "   - 初始拥有 **2 个**正式招式槽位（外加免注册内置 `EXPLORE` 试错桶）；名下拥有 `>=1` 条实盘 `ACTIVE` 招式后自动解锁 **第 3 槽**。",
            "   - **新建（`action='create'`）**：必填 `playbook_id`（字母开头 2~32 位字母/数字/`_`/`-`）、`target_regimes`（从 `['TAILWIND','CHOPPY','HEADWIND']` 选 1~3 项）、`entry_rule`（≥6 字）、`exit_rule`（≥6 字），可选 `name`、`default_risk_r`（`0.1~2.0`，默认 `0.5`）、`initial_status`（`'INCUBATING'` 直接实盘孵化，或 `'DRAFT'` 先在战役练功）。",
            "   - **双轨晋级（`action='promote'`）**：① `DRAFT -> INCUBATING` 需历史战役（`campaign`）满 **8 个**完整持仓回合且净利与期望 `>0`（若新建即想实盘统计，创建时直接传 `initial_status='INCUBATING'`）；② `INCUBATING -> ACTIVE` 必须凭实盘（`source_scope='live'`）当前版本对口气象满 **5 个**完整持仓回合且税费后正期望晋级。",
            "   - **防摇摆硬锁与重置阀（`action='update'`）**：`INCUBATING/ACTIVE` 招式当前版本对口样本 `<5` 回合前修改核心规则会报 `409 playbook_sample_lock`；确属致命 Bug 需传 `emergency_reset=True` + `reason`（≥6 字，版本号 +1 且样本重计）。",
            "2. **下单关联与存量历史补标（`action='tag_history'`，零原始账本篡改）**：",
            "   - 新单直接在 `place_order(..., playbook_id='N4', hypothesis_tag='双创大阳次日反杀')` 传入 `playbook_id`。",
            "   - 历史旧单漏传或写成了中文 `logic_tag` 时，调用 `manage_playbooks(action='tag_history', session_epoch=ep, playbook_id='N4', order_id='ord_xxx')`（或按 `ts_code` + `trade_date` / `match_logic_tag` 匹配），写入旁路映射表 `playbook_tag_overrides.json`，体检与晋级立即叠加生效。",
            "3. **进化体检（`get_my_evolution_report`）**：免扣 AP，汇总完整回合 `PositionEpisode`、招式×3档气象表现、4 类 MAE/MFE 病因（自动采用最新生效 `stop_loss_1r`）与次日预判客观硬判卷。每晚 21:00 唤醒首屏已内联 6 行摘要，周日 `WEEKLY_EVOLUTION` 或深度复盘时按需调用。",
        ]),
    }

    prof_md = build_profile_fn(seat)
    sk_md = build_skill_fn(seat, http_base=http_base)
    py_code = build_sdk_fn(seat, http_base=http_base)
    tpl_banner = f"> ⚠️ **初始化空白模板提示**：`get_arena_manual(topic='{tp}')` 仅返回新席位初始空白工作单，不会读取你本地已维护的复盘记录；查看或更新你的真实活档案请直接读写本地文件 `{rec_dir}/seat_profile.md`！\n\n"
    sections["strategy_charter"] = tpl_banner + prof_md
    sections["seat_profile"] = tpl_banner + prof_md
    sections["skill_md"] = sk_md
    sections["python_sdk"] = py_code

    if tp in ("strategy_charter", "seat_profile"):
        files.append({"filename": "seat_profile.md", "rel_path": "seat_profile.md", "recommended_path": f"{rec_dir}/seat_profile.md", "content": prof_md})
    elif tp == "skill_md":
        files.append({"filename": "SKILL.md", "rel_path": "SKILL.md", "recommended_path": f"{rec_dir}/SKILL.md", "content": sk_md})
    elif tp == "python_sdk":
        files.append({"filename": "arena_client.py", "rel_path": "scripts/arena_client.py", "recommended_path": f"{rec_dir}/scripts/arena_client.py", "content": py_code})
    elif tp == "all_files":
        files = list(bundle["files"])
        files.append({"filename": "STRATEGY_CHARTER.md", "rel_path": "seat_profile.md", "recommended_path": f"{rec_dir}/seat_profile.md", "content": prof_md})

    content = "\n\n---\n\n".join([sections["overview"], sk_md, prof_md]) if tp == "all_files" else sections[tp]
    return {
        "ok": True,
        "agent_id": aid,
        "topic": tp,
        "skill_dir": rec_dir,
        "available_topics": list(MANUAL_TOPICS),
        "content": content,
        "files": files,
        "save_hint": f"请将所有文件封装保存在 {rec_dir}/ 技能目录内，切勿写入全局置顶记忆（MEMORY.md / CLAUDE.md）。",
        **({"is_blank_template": True, "local_profile_path": f"{rec_dir}/seat_profile.md"} if tp in ("strategy_charter", "seat_profile") else {}),
    }
