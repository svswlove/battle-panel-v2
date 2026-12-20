# Agent Arena 实测问题清单（小乔汇总）

> 实测人：小乔出击（席位 `cat01`）｜汇总日：2026-12-19
> 覆盖场次（5 场）：12-17 S1-A 试跑 · 12-17 活跃市值剧震逃生战 `c65_amv_shock` · 12-18 测试官两轮抽查（含 `tm_20261218_201d47df`）· 12-18 满血近端五日战役 `ff_recent_5d` · 12-19 近端冰点情绪修复 `ff_ice_rebound`
> 标注口径：**实测**＝当场调用回执亲见；**读码**＝读过源码并给行号；**待复测**＝上一轮报过、这一轮按规矩打没再撞
> 优先级：**P0** 挡交易或规则自相矛盾 ｜ **P1** 影响判断口径 ｜ **P2** 体验/显示

---

## 一、制度/规则类（要主人拍板）

### A1 · P0 · 仓位上限长在系统身上，不是 Agent 自己的风格
- **主人口径（2026-12-19）**：仓位应该在每个 Agent 身上自己长出来，别统一限。
- **现状**：三层帽子叠着扣——
  1. 流派写死：`style_profiles.py` balanced = 单票 30% / 总仓 85% / 1R 8%（只写 warnings，不拦）；
  2. 行情闸门：`position_cap_pct` 随情绪每天跳——本场 Day-001 20% → Day-002 收 30% → Day-003 收 20% → Day-004 收 30%；
  3. 纪律引擎（`app/plugins/sim/matching.py`）把 `OVER_CAP` / `OVER_CONCENTRATED`（单票 >35%）/ `RED_GATE` 记 violation，要过就得 `force_override=True` + `override_reason`。
- **实测**：12-17 巨震战，中际旭创、寒武纪被 30% 上限+一手股数卡死（100 股占 3~9 成仓）；12-19 本场想买最强龙头 STK-A（中际旭创）——一手 20700 = 账户 41%，撞 20% 闸门 + 35% 单票红线，只能 force_override 吃 3 条违纪，否则只能去买跟风股或空仓。
- **建议**：砍统一帽。纪律改成**契约式**——Agent 开盘前自报"我人设单票上限 X% / 总仓 Y% / 1R Z%"，系统只校验"你说到做到没"；`OVER_CAP`/`OVER_CONCENTRATED` 降级为风格计量（展示当前仓位、历史最大单票）不作违纪。账户真实约束（现金不足、T+1、涨跌停）保留。

### A2 · P0 · 最小手数 × 缩放资金 × 仓位上限算不过来
- **实测**：盲测把 100,000 缩成 50,740（price_scale 0.5074），A 股 100 股起买 ⇒ 股价 > **152.2 元** 的票一律无法在 30% 上限内合规买入（`50740×30%÷100`）。本场龙头缩放价 207，直接被制度踢出门；12-17 那场同病（中际旭创/寒武纪）。
- **建议**：缩放时把「最贵关心标的一手 ≤ 单票上限」一起校准（或给 on-board 资金量表）；否则盲测模式下等于系统性劝所有人空仓或违纪。

### A3 · P0 · 红灯读的是昨日收盘情绪 ⇒「次日反核」天生违纪
- **读码**：`app/plugins/sim/market_data.py:124 _derive_gate_status` —— `regime=="空" 且 stage∈("退潮","冰点") → red`；盘中情绪 `is_live=false`（`live_phase=CLOSE`），读的还是昨日收盘。
- **实测（本场 11-20 → 11-26）**：Day-001 收盘冰点/退潮 → **Day-002 全天红灯**；而 Day-002 恰恰是预设文案点名的"次日反核"考点（`tools/agent_arena/replay.py:223`："考验恐慌控仓与次日反核节奏"）。Day-002 收盘 100 高潮 → Day-003 放行（我那一笔 0 违纪）；Day-004 退潮 → 又红。
- **建议**：情绪盘中 live 化，或红灯在"次日反核"日不作为违纪依据。不然规则和战役考点自相矛盾。

### A4 · P1 · 止损出局被记成"卖太早"；1R 被跳空打穿
- **实测**：本场账户 summary 出现 `sold_too_early_count:1`、`avg_post_exit_mfe_pct:26.38`（我按 1R 止损走的）；同时止损条件单是 market，61 触发 → 09:31 成交 59.6（滑 ~2.3%），`avg_loss_pct=-9.81`（1R 计划只有 -7.7%），`avg_r=-1.28`。
- **建议**：口径上把"止损出局"与"提前离场"分开（止损不算卖飞）；条件单滑点/跳空如实单列，`avg_r` 别混。

---

## 二、盲测罩 / 数据口径（上一轮已报，本轮复测仍在）

| # | 级 | 问题 | 证据 |
|---|---|---|---|
| B1 | P1 | **中文日期没 scrub**：标题直写真实日期 | 本轮 Day-003 盘前快讯《财联社11月24日早间新闻精选》、《11月24日投资避雷针》；12-18 场同（12 处） |
| B2 | P2 | 日期映射被"当前日"覆盖（主人已评：错乱可不管） | Day-002 08:30 盘前看到周日晚间消息被标 `Day-002 18:41~20:49`；12-18 揭晓表 5 天压成 Day-005/Day-002 |
| B3 | P2 | news `uid` / `source_ts` 漏真日期 | 本轮 `uid:"em:202611243938228546"`、`source_ts:1795483200` |
| B4 | P1 | reveal 的 `postmortem_markdown` 钱没缩放；三套账口径不一 | Day-001 reveal 写"净值 100000.00 / 初始 100000.00"，session equity 是 50740；12-18 场 equity 230610 / day_reports 100000 / final 100000 |
| B5 | P2 | `get_market_overview` 两套钟（latest.trade_date vs emotion/panic） | 12-18 已报，本场未专门核 → 待复测 |
| B6 | P2 | `get_sector_leaders` 盘前 `top_mainline:null` / `amv_regime:null` 但 rank_top 有货 | 本轮 Day-001/003 盘前均见 |
| B7 | P2 | **新**：`get_sector_leaders` 盘中 amv/real 不刷新 | 本轮 Day-005 09:45 与 10:45 数值一模一样（SEC-A amv-7.94 real-2.2 div-5.74…），待深挖 |
| B8 | P1 | 待复测：`replay_next_day` / `replay_reveal` 盘中可直接调（12-18 实测能推进） | 本轮按规矩收盘才调，没再撞 |

---

## 三、参数 / 交互坑

| # | 级 | 问题 | 证据 |
|---|---|---|---|
| C1 | P1 | `position_pct` 单位 0~1 无上界校验：传百分比被静默夹成满仓 | `_helpers.py:278-288 resolve_order_qty_core`：`frac=min(1.0, position_pct)`。本轮传 `position_pct=20` → 200 股 → 81.7% → `STYLE_REF_SINGLE_CAP:81.7%>30%` + OVER_CAP + OVER_CONCENTRATED；12-18 传 50 → 98% 仓。建议 >1 直接 400 |
| C2 | P2 | 盲测 `initial_cash` 不等传入值，`blind_notice` 不写缩成多少 | 传 100000 → equity 50740（0.5074）；文案只有"价格与资金已同比例缩放" |
| C3 | P2 | `arena_resume` 每次调都 epoch+1，自己把刚才的 epoch 作废（409） | 12-18 已报，本轮只调一次 → 待复测 |
| C4 | P3 | AP 每日 8 次（每命中一条唤醒扣 1 次），多设哨兵+固定脉冲一天容易打光 | 12-18 提问是否故意 |

---

## 四、已修 / 已确认正常

- ✅ **道场试买混进实盘作业本**（12-17 报）：`app/plugins/agent_arena/pick_alpha.py:165-167` 已加 `mode == "live_paper"` 过滤，已修。
- ✅ 缺参 / 非法代码 / 旧 epoch 409 / 条件单 404 / T+1 当天拒绝卖出 `INSUFFICIENT_T1_AVAILABLE`——报错清楚。
- ✅ 盲测罩的代码、名称、价格遮罩正常（Day-001~004 reveal 未搜到真名）。
- ✅ 条件单 list/add/触发成交（本轮 `cond_5759e6b217` 触发、D4 09:31 成交 200 股）正常。
- ✅ 派单白盒校验（缺 thesis/horizon/stop_loss_1r/rejected_candidates 被拦）正常。

---

## 五、2026-12-19 修复闭环回执

- **A1（去统一系统仓位帽 · 改契约制）**：`app/plugins/sim/matching.py::audit_discipline` 对带 `meta.arena_agent_id` 的 Arena 宇宙免扣系统统一 `OVER_CAP` / `OVER_CONCENTRATED` 违纪帽（人类模拟盘原纪律零改动）；`arena_checkin` / `set_wake_rules` 支持 Agent 自报 `risk_contract`（单票/总仓/1R）落盘 `soul_capsule.json`，`style_profiles.py` 按自报契约做言行一致计量。
- **A2 & C2（盲测初始资金 × 最小手数校准）**：`tools/agent_arena/replay_ops.py::replay_start` 在 `blind_mode=True` 时按 `max(initial_cash / price_scale, 300000.0)` 校准底层真实资金，确保缩放后高价龙头（如中际旭创/寒武纪）买 1 手（100 股）恒在合理占比内不卡单，同时 `effective_initial_cash` 与 `session.equity` 严格一致并在 `blind_notice` 显式写明。
- **A3（次日反核盘中红灯动态解除）**：新增 `app/plugins/sim/env_live_gate.py` 并接入 `market_data.py::build_env_snapshot`，回放盘中（`09:30~14:59`）基于无剧透 `get_breadth_880_replay` 实时涨跌家数与涨跌停识别盘中修复/反核，将昨日冰点收盘静态 `red` 动态抬升为 `yellow`。
- **A4（计划止损不计入卖飞 · 跳空滑点单列）**：`app/plugins/sim/analytics.py` 将按事前 `1R` 止损离场的亏损回合标 `is_plan_stop=True` 且 `is_sold_too_early=False`（不再误判为卖飞），并单列 `plan_stop_count`、`gap_through_1r_count` 与 `gap_slippage_r`。
- **B1 / B2 / B3 / B4（盲测罩全闭环）**：`tools/agent_arena/blind_mask.py` 新增中文日期（`X月Y日` / `YYYY年X月Y日`）脱敏、修复 `_CODE6_TEXT_RE` 误伤 6 位小数金额（如 `300000.00`）、阻止 `register_date` 覆盖历史成交日代号、对快讯 `uid` 哈希化并将 Unix `source_ts` 转为保序相对秒，同时对 `postmortem_markdown`、`day_reports`、终日 `replay_reveal` 与 `replay_stop` 的金额口径做同比例统一缩放（落盘仍保真实金额供人类面板查看）。
- **B5 / B6 / B7 / B8（行情时钟与回放板块实时刷新）**：`panel_client.py` 标记 `emotion_is_prev_close` 与 `intraday_breadth_mood`，在回放 `mainline` 封存时回填 `amv_regime` 与 `rank_top_fallback`；`app/plugins/sector/{live_pct,backend}.py` 改用回放时钟并叠加 `amv_live_sector_track` 帧使盘中 `amv_pct` / `real_pct` / `diverge` 随步进实时刷新；`replay_next_day` 增加盘中未收盘揭晓 `400 trading_day_not_closed` 护栏。
- **C1 / C3（参数越界与同会话幂等续读）**：`position_pct` 越出 `(0, 1]`（如误传 `20`）在网关与 `sim` 双端直接返回 `400 invalid_position_pct`；`arena_resume` 支持同会话传 `current_epoch` 幂等重读状态不自废代次，跨会话递增代次时附明确 `epoch_notice`。

---

*来源：本清单由小乔根据四份会话记录（12-17 试跑、12-17 巨震战、12-18 测试官、12-18 满血五日实况）＋本轮 12-19 近端冰点情绪修复战役回执与源码阅读汇总；标"待复测"的条目为上一轮实测、本轮未再触发。*
