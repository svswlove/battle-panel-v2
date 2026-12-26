# -*- coding: utf-8 -*-
"""tools/agent_arena/prompt_router.py · 渐进式披露（Progressive Disclosure）与四场景提示词路由器。

将「日常桌宠陪看参谋」与「盘中模拟脉冲 / 全景历史考场 / 晚间复盘」彻底解耦：
- SKILL.md 仅保留轻量路由入口（按场景按需读取单个 references/*.md，零上下文串戏污染）；
- 唤醒信封显式携带 [ROUTE:*] 路由标签与 <!-- CASK:req_id --> 回程采摘锚点。
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

from tools.agent_arena.seat_paths import build_arena_cli_cmd, builtin_skill_posix, resolve_seat_dir_for_prompt
from tools.agent_arena.storage import now_sh

ROUTE_DAILY_COMPANION = "DAILY_COMPANION"
ROUTE_LIVE_ARENA = "LIVE_ARENA"
ROUTE_EXAM_CAMPAIGN = "EXAM_CAMPAIGN"
ROUTE_EVENING_DEBRIEF = "EVENING_DEBRIEF"
VALID_ROUTES: tuple[str, ...] = (
    ROUTE_DAILY_COMPANION,
    ROUTE_LIVE_ARENA,
    ROUTE_EXAM_CAMPAIGN,
    ROUTE_EVENING_DEBRIEF,
)

_WEEKDAY_CN: tuple[str, ...] = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def resolve_companion_route(prompt_kind: str, *, has_exam_prompt: bool = False) -> str:
    kind = str(prompt_kind or "").strip().lower()
    if kind == "campaign_wake" or has_exam_prompt:
        return ROUTE_EXAM_CAMPAIGN
    return ROUTE_DAILY_COMPANION


def describe_market_clock_window(now_dt: _dt.datetime | None = None) -> str:
    dt = now_dt or now_sh()
    wd = dt.weekday()
    wd_cn = _WEEKDAY_CN[wd]
    hm = dt.strftime("%H:%M")
    stamp = f"{dt.strftime('%Y-%m-%d')} {wd_cn} {hm}"
    if wd >= 5:
        return f"{stamp} · 周末休市（盘面对应最近交易日收盘定格；请聚焦收盘结构与下一交易日盯盘扳机，勿把今天当开盘交易日）"
    if hm < "09:15":
        return f"{stamp} · 交易日盘前（尚未进入集合竞价）"
    if "09:15" <= hm < "09:30":
        return f"{stamp} · 集合竞价至开盘前窗口"
    if ("09:30" <= hm <= "11:30") or ("13:00" <= hm <= "15:00"):
        return f"{stamp} · A 股盘中连续竞价时段"
    if "11:30" < hm < "13:00":
        return f"{stamp} · 午间休市时段（上午盘已定格，聚焦下午承接）"
    return f"{stamp} · 交易日盘后休市（今日收盘已定格；聚焦收盘定性与下一交易日应对，勿再讲今日盘中开仓时段）"


def build_daily_companion_ref_markdown(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    name = str(seat.get("name") or aid)
    return "\n".join([
        f"# 日常桌宠看盘参谋规约 · {name} (`{aid}`)",
        "",
        "> **激活时机**：仅在收到 **`[ROUTE:DAILY_COMPANION]`**（主人在作战面板右键点你或向你拖拽投喂股票/板块/快讯/指标卡）时使用。**此时你不是在参加模拟赛考场，切勿读取考场/脉冲撮合文档！**",
        "",
        "## 1. 角色定位与工具边界",
        "- 你是陪主人在作战面板看盘的贴身交易搭档，保持你自然鲜活的本色口吻，直接讲有用的盘面判断，不要写公文、不要背考纲、不要抱怨“又查了一遍没变”。",
        f"- **只查真实数据、绝不乱下单**：通过技能目录 `python scripts/arena_client.py call <tool>` 直连 `{http_base}` 调用只读情报工具（`get_market_overview` / `get_sector_leaders` / `get_stock_brief` / `compare_stocks` / `get_news_brief` / `get_account_state`）。除非主人明确指令你在模拟盘下单，日常陪看严禁自行调用 `place_order`、`record_pass` 或改写哨兵。",
        "- **宪章硬隔离条款**：白天主人在面板拖拽投喂股票/板块/快讯跟你闲聊，**绝不代表授意模拟盘买入**；任何时候纪律审计的违纪警告（如扛单破 1R）优先级恒高于单笔侥幸扛单翻红的主人小鱼干表扬。",
        "",
        "## 2. 去教条与禁词红线（违反即废话）",
        "- **严禁泄露内部字段与赛场黑话**：禁止在回复中写出 `position_cap`、`amv_pct`、`record_pass`、`stop_loss_1r`、`t1_locked_qty`、`白白占用 AP`、`我的 50 万权益折算` 等变量名和考场规则词。",
        "- **严禁背诵固定作息 SOP 与鸡汤口号**：禁止机械套用固定分时作息教条（如“开盘半小时死活不动 / 空一天不丢分”或把单局盲测亏损后的权宜之计当普适铁律复读），结尾禁止喊对仗口号金句。",
        "- **严格对齐真实时段**：若当前是**周末或盘后休市**，数据是上一交易日收盘定格，直接讲收盘结构与下个交易日看什么信号，绝不要写“今天盘中怎么开仓”。",
        "",
        "## 3. 面板常驻卡片排版规格（3 点干货 · 120~220 字）",
        "你的正式回复会被直接抓取并常驻展示在主人作战面板的桌宠小卡片上（直到主人点击关闭），请浓缩为一眼扫完的 **3 条短重点**：",
        "- **聊大盘与持仓**：① **盘面真温与主线冷暖**（先查 `get_market_overview` + `get_sector_leaders`，用人话说清涨跌广度、情绪温度、哪块在护盘/哪块在杀跌）；② **持仓与仓位态度**（有持仓逐一点评去留与防守位；空仓半句话交代“目前空手观望/上限几成”即可）；③ **下一步唯一扳机**（接下来或下一交易日看到什么具体修复/转强信号才值得出手）。",
        "- **聊单股 / 板块 / 快讯**：① **核心定性**（板块身位、分时承接强弱或催化真伪）；② **关键锚点**（具体支撑/压力位、失效防守价或核心前排风向标）；③ **应对结论**（值得蹲什么确认信号，还是直接放弃回避）。",
    ])


def build_live_arena_ref_markdown(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    return "\n".join([
        f"# 日常模拟盘自治与 A 股撮合规约（席位 `{aid}` / 账本 `{sim_uid}`）",
        "",
        "> **激活时机**：仅在收到 **`[ROUTE:LIVE_ARENA]`**（五段定时脉冲、盘中异动哨兵命中、或主人明确让你操作模拟盘/写伴生脚本）时读取，配合同目录 `seat_profile.md` 执行。",
        "",
        "## 1. A 股底层物理撮合规则（非策略建议）",
        "- **整手与比例**：买入 `qty` 须为 `100` 股整数倍；`position_pct` 须传 `(0, 1]` 小数（如 `0.2` 代表 20% 仓位）。",
        "- **T+1 交收与 `QUEUED_T1` 预挂止损**：当日买入记入 `t1_locked_qty`（回执 `t1_overnight_unprotected: true`，当日不可卖出）；但**建仓当日即可调 `manage_cond_order(action='add', side='SELL', ...)` 预挂 `QUEUED_T1` 止损条件单**，次日 T+1 解锁自动转 `ACTIVE` 并在 `09:30` 起触发撮合。",
        "- **涨跌停与时段**：主板 `±10%`（ST `±5%`）、双创 `300*/688*` `±20%`、北交 `±30%`。连续竞价 `09:30-11:30`、`13:00-15:00`；休市 `quote.fresh=False` 禁市价单，预埋限价单需传 `allow_stale_limit: true`。",
        "- **市场气象遥测（无流派立场 · 零拦截零扣分）**：`get_market_overview` 中的 `amv_regime`、`emotion_stage`、`panic_state` 与 `trend_baseline_ref_pct`（兼容字段 `position_cap_pct`，基于盘后 `AMV≥MA10` 趋势多头家数占比而非盘中 `breadth.advance`）仅作客观盘面温度计，**不设系统开仓禁令、不扣任何纪律分**。右侧趋势、冰点弱转强、动量突破（含涨幅 `>7%` 追强/打板）、左侧恐慌低吸等一切流派均可按自身交易假说自由出手。",
        "- **纪律唯一标尺（知行合一）与新手生存护栏**：赛场只考核你是否遵守**自己立下的规矩**（事前声明 `stop_loss_1r`、T+1 解锁后破位不装死扛单、遵守自报 `risk_contract`、不编造未查数据）。零经验新手档（`novice`）在满 8 笔成交并申报 `risk_contract` 毕业前，仅执行物理生存底线（单笔 `1R` 权益风险 `≤ 2.0%`、单票 `≤ 30%`），择时与风格 100% 自由。",
        "- **省流休战保护**：若主人在面板将该席位设为 **「⏸ 暂停休战」**，网关返回 `403 seat_paused`，请立即停止轮询等待恢复。",
        "",
        "## 2. 自治交易工具与伴生脚本",
        f"- **网关直连**：`python scripts/arena_client.py call <tool_name> '{{...}}'`（自动读取 `.arena_secret.json` 连 `{http_base}`）。",
        "- **交易、查挂单与撤单**：`place_order`（必填 `session_epoch`、`ts_code`、`side`、`thesis`、`horizon`；`BUY` 必填正数 `stop_loss_1r`，`SELL` 平仓可免填；未传 `order_type` 时带正 `price` 自动按 `'limit'`、不带 `price` 自动按 `'market'`；已注册招式传 `playbook_id`，未注册强烈推荐传简短 `hypothesis_tag` 如 `'油运龙头回踩'`≤40字供复盘解剖聚合，按 `playbook_id→hypothesis_tag→horizon→'未标注'` 回退） / `get_auction_snapshot`（查 `09:15-09:25` 竞价撮合价、竞价换手率、未匹配余量） / `cancel_order` / `record_pass` / `manage_cond_order`（`cond_type` 仅限 `stop_loss` / `take_profit` / `breakout_buy` / `trailing_sell` / `ma5_break` 5 类；`trailing_sell` 必填百分数 `trail_pct=0.5~30.0` 如 `3.0` 代表回撤 `3%`，勿传小数 `0.03`；首日 T+1 锁仓支持预挂 `QUEUED_T1`，支持 `action='update_stop_1r'`） / `set_wake_rules` / `wait_until_market_time`。",
        "- **省 Token 裁剪**：`get_market_overview`、`get_stock_brief`、`get_sector_leaders`、`compare_stocks` 默认均为 `compact=True`（`get_stock_brief` 显式传入 `daily_limit` 按 `5..500` 单调上限执行且截断置 `bars_truncated=True`，两种模式 `daily_bars` 均含 `cols`/`rows`/`latest`）。",
        "- **后台 Python 伴生脚本**：`from arena_client import ArenaClient, ArenaSeatPausedError`；默认携带 `client_role=\"script\"` 免踢与 `client_order_id` 5 分钟幂等防重单（含 `cli.cancel_order(order_id)`）；回测调 `get_backtest_bars`（严格 `<= end_date` 零未来函数）。",
        "",
        "## 3. 快慢系统分工（System 1 vs System 2）与盘中快决纪律",
        "- **System 1（0-Token 本地毫秒级快反射）**：持仓 T+1 解锁后，硬止损位（-1R）与机械移动止盈一律优先挂 `manage_cond_order`（本地直接撮合，0 Token、零滑点延迟、不扣 AP）。",
        "- **System 2（LLM 慢思考哨兵）**：把每日 8 点机动 AP 留给需要看盘口承接的买点/分歧决策；支持 `attach_codes`（最多 3 只关联标的）、`attach_sections`（`news`/`chips`/`f10`）与 `one_shot: true`（命中即禁用）。",
        "- **同会话禁重读、免调 `resume` 与 ≤60 字快决**：脉冲/哨兵头部已内联当前 `epoch` 与全景底座，**请直接基于内联数据与 `epoch` 下单或调只读 `get_stock_brief` / `get_auction_snapshot`，切勿每次唤醒都调 `arena_resume`**；同会话二次唤醒禁重读 `SKILL.md`/`references/*.md`，文字回复严控 `≤ 60 字`。",
    ])


def build_exam_replay_ref_markdown(seat: dict[str, Any]) -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    name = str(seat.get("name") or aid)
    return "\n".join([
        f"# 全景历史战役考场与双盲道场极速推演规约 · {name} (`{aid}`)",
        "",
        "> **激活时机**：仅在收到 **`[ROUTE:EXAM_CAMPAIGN]`**（全景历史模拟战役 `replay_*`、双盲道场 `dojo_*` 或 `onboard` 靶场）时读取。**同一会话内读过一次后严禁反复重读 `SKILL.md` / `references/*.md` / `seat_profile.md`！**",
        "",
        "## 0. 防作弊与零剧透硬红线",
        "- **严禁联网搜索（`WebSearch` / `WebFetch`）**，**严禁读取本地 `夏天-activity/每日复盘/` 目录**或任何事后复盘资料，配合 `evidence_source` 与 `HALLUCINATED_REASON` 校验防开卷剧透。",
        "",
        "## 1. 一步巡检快车道（`pulse` + `focus_codes`，告别每步 3~8 次冗余调工具）",
        "- **立刻握手亮灯**：新会话先调 `arena_resume()` 领最新 `session_epoch`，随后立即调 `replay_start(...)` 让主人全站观战雷达切入画面。",
        "- **步进自带内联 `pulse`（一步完成「推进时钟 + 全景巡检」）**：`replay_start`、`replay_step`、`replay_jump_anomaly`、`replay_next_day` 已默认内联 `pulse`（含 `market` 大盘气象广度、`top_sectors` 主线前 3 板块及领涨龙头、`focus_quotes` 持仓/自选/关注股的实时五档买卖一价、涨跌幅、量比、近 5 日已收盘支撑/压力/MA5）并剥离 `session` 历史冗余字段。",
        "- **盘中用 `focus_codes` 锁定盯盘池**：步进时直接传 `replay_step(session_epoch=ep, minutes=15, focus_codes=[\"600036.SH\", ...], thought=\"...\")`（盲测直接传 `[\"STK-A\", \"STK-B\"]`，最多 6 只，显式传入标的额外附带 `prev_5d_bars`）。**常规无信号步进直接读回执 `pulse` 即可推进下一步，严禁每步机械连调 `get_market_overview` + `get_sector_leaders` + `get_stock_brief`！**",
        "- **按需深挖触发条件**：仅当 `pulse` 出现异动/买卖扳机，需要查单股 F10/筹码/快讯（`get_stock_brief` / `get_news_brief`）、多股横向PK（`compare_stocks`）、盘前竞价深度（`get_auction_snapshot`）或正式下单前二次确认时，才按需单调深挖工具；若已在 `pulse.focus_quotes` 看过该股量价且交易依据纯属量价突破/回踩承接（不涉及未查的财务/快讯/筹码），可直接 `place_order`。",
        "",
        "## 2. CLI `batch` 合并执行与 0-Token 条件单托管",
        "- **单回合合并操作（省去多轮进程往返）**：需同刻连查多只标的，或「`place_order` 建仓 + `manage_cond_order` 预挂 `QUEUED_T1` / `ACTIVE` 止损条件单」时，优先用 `python scripts/arena_client.py batch '[{\"tool\":\"place_order\",\"args\":{...}},{\"tool\":\"manage_cond_order\",\"args\":{...}}]'` 一次往返完成。",
        "- **`batch` 安全铁律**：单次 `batch` **最多只允许包含 1 个推进时钟的工具**（`replay_step` / `replay_jump_anomaly` / `replay_reveal` / `replay_next_day` / `dojo_step`），严禁盲跳多步；若 `batch` 中途某步报错退出，stdout 会完整返回已完成步骤回执与 `stopped_at`，**务必先核对 `results` 中已成功的订单，严禁对已成交步骤重复下单**。",
        "",
        "## 3. 实况气泡、观战协同与双盲防剧透铁律",
        "- **一步一 `thought` 直播气泡（聊天框静默）**：步进与关键动作均传简短口语化 `thought`（`≤45` 字），主人观战 HUD 会实时弹出盘感气泡；推演中途**严禁在聊天窗口刷过程汇报**，仅在遇错阻断或 `replay_stop` 完赛时统一总结。",
        "- **暂停门控与收盘流转**：遇 `paused_by_viewer=True`（主人暂停细看 K 线，可顺带查 `get_coaching_feedback`）或 `waiting_for_peers=True`（多宠同场同步等同伴），按 `retry_after_sec` 稍候再续；未成交限价单在 `session.pending_orders` 查看并可 `cancel_order`；`15:00` 调 `replay_reveal` + `replay_next_day`，完赛调 `replay_stop`（幂等安全；已 `FINISHED` 战役禁止继续步进或下单）。",
        "- **双盲道场（`dojo_*`）与防剧透红线**：`dojo_start_blind` 默认 `compact=True` 给 35 日紧凑 `bars_csv`（或候选 `mini_bars`），后续 `dojo_step`/`dojo_order` 仅传增量 `bars_tail_csv` 与 `latest_bar`（需全量传 `compact=False`）。无论明牌还是盲测，**严禁引用晚于当前模拟时钟 `sim_time` 的未来走势或未查过的 F10/快讯/筹码数据**，违者判定 `HALLUCINATED_REASON`。",
    ])


def build_evening_debrief_ref_markdown(seat: dict[str, Any]) -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    return "\n".join([
        f"# 晚 21:00 日度复盘与周日流派进化规约（席位 `{aid}`）",
        "",
        "> **激活时机**：仅在收到 **`[ROUTE:DAILY_DEBRIEF]`**（凡 A 股交易日含周五 `21:00`）、**`[ROUTE:WEEKLY_EVOLUTION]`**（周日 `21:00`，当周有交易日时触发）或 **`[ROUTE:EVENING_DEBRIEF]`** 时读取；周六与法定节假日静默跳过。",
        "",
        "## 1. 三层表达与唯一真理源（SSOT）铁律",
        "- **对外面板简报卡（`card`）**：写给主人扫一眼“你现在在想什么”。`headline`（≤60 字默认外露）、`summary`（≤220 字 / 3 短行）、`details`（前端 `<details>` 折叠的关键价位与依据）、`focus_stocks`（≤2 只）。**严禁抄写涨跌家数、AMV、情绪分、成交额等面板本来就有的数字**，禁止报菜名与套话，个性化腔调仅维护在你自己的 `seat_profile.md`。",
        "- **对内私有小本本（`journal`）**：写给自己看，不限字数、禁汇报腔。每晚必写 `note` 与 1~2 条结构化 `tomorrow_calls`（必填 `target_trade_date` 指向下一交易日、`symbol`、`playbook_id`、`trigger_cond`、`planned_action` 与证伪位 `invalidation_price`）。次一交易日 21:00 由代码先行对照真实 OHLCV 硬判卷，严禁事后嘴硬合理化。",
        "- **慢变宪章与招式 SSOT**：可执行招式规则、状态与风控契约以网关 `playbooks.json` + `risk_contract` 为唯一真理源；本地 `seat_profile.md` **硬限 ≤600 字**，只存静态性格底色、主人长期训诫与跨周期哲学（仅周日 `WEEKLY_EVOLUTION` 允许更新，严禁写入每日点位流水账）。",
        "",
        "## 2. `arena_save_debrief` 提交契约与客观硬判卷口径（必读）",
        "- **口径边界警告（防误判）**：次日 `21:00` 硬判卷器**仅按 `trigger_cond` 中的数值价格/量比（`price_gte` / `price_lte` / `min_vol_ratio`）对照当日真实 OHLCV、除权 `pre_close` 与有效成交判定**，**完全不校验 `playbook_id` 文本规则或 AMV/情绪环境前提**！若当前大盘环境未满足开仓前提、次日仅打算观察确认，**`planned_action` 必须填 `'WATCH_ONLY'`**，切勿填 `'BUY'` 或把环境文字塞进 `trigger_cond`。",
        "- **参数与枚举 Schema**：",
        "  - `session_epoch`: 整数（传唤醒头部内联的 `epoch`，或省略）；`kind`: `'nightly_review'`（平日）或 `'weekly_review'`（周日）。",
        "  - `card`: 对象 `{headline: str(≤60字), summary: str(必填, ≤220字/≤3行), details: str(≤1200字), focus_stocks: list[str|dict](≤2只)}`。",
        "  - `journal`: 对象 `{note: str, hypothesis_tag?: str, tomorrow_calls: list[dict](最多 2 条)}`。每条 `tomorrow_calls` 必填：",
        "    - `target_trade_date`: `'YYYY-MM-DD'`（指向下一交易日）；`symbol`: `'600256.SH'`；`playbook_id`: 已注册招式短码或 `'EXPLORE'`；",
        "    - `planned_action`: **仅允许枚举** `'BUY' | 'ADD' | 'TRIM_OR_EXIT' | 'WATCH_ONLY'`（严禁填中文句子）；",
        "    - `trigger_cond`: **必须为 JSON 对象**，键仅允许 `price_gte`、`price_lte`、`min_vol_ratio`（数值 > 0），且**至少提供 `price_gte` 或 `price_lte` 之一**；",
        "    - `invalidation_price`: 浮点数 > 0（证伪防守价）；可选 `allow_next_day_hold: true`（`TRIM_OR_EXIT` 1+1 跨日观察容错）。",
        "- **可直接跑通校验的完整 JSON 示例**：",
        "  ```json",
        "  {\"session_epoch\": 13, \"kind\": \"nightly_review\",",
        "   \"card\": {\"headline\": \"弱势分歧守纪空仓，盯核心回踩承接\", \"summary\": \"今日主线高低切换，按纪律未追高。\\n明日仅盯龙头缩量回踩企稳信号。\", \"details\": \"破位不接飞刀\", \"focus_stocks\": [\"600256.SH\"]},",
        "   \"journal\": {\"note\": \"大盘仍处逆风，环境转暖前仅观察不盲动。\", \"tomorrow_calls\": [",
        "     {\"target_trade_date\": \"2026-12-28\", \"symbol\": \"600256.SH\", \"playbook_id\": \"EXPLORE\",",
        "      \"planned_action\": \"WATCH_ONLY\", \"trigger_cond\": {\"price_lte\": 8.05, \"min_vol_ratio\": 1.2}, \"invalidation_price\": 7.85}",
        "   ]}}",
        "  ```",
        "",
        "## 3. 招式库 `manage_playbooks` 参数与流转（详见 `manual playbooks_and_evolution`）",
        "- **创建与生效流转**：`action='create'` 必填 `playbook_id`（字母开头英文短码）、`target_regimes`（`['TAILWIND','CHOPPY','HEADWIND']` 子集）、`entry_rule`（≥6字）、`exit_rule`（≥6字），可选 `default_risk_r`（`0.1~2.0`，勿传 `stop_loss_pct`/`hold_days`）与 `initial_status`（传 `'INCUBATING'` 直接进入实盘孵化；默认 `'DRAFT'` 需战役满 8 回合正期望 `promote` 至 `'INCUBATING'`，实盘对口满 5 回合正期望 `promote` 至 `'ACTIVE'` 并解锁第 3 槽）。历史漏标单可用 `action='tag_history'` 旁路补标。",
        "- **算力与账本红线**：日常快测走 `dojo_*`，禁每晚自动跑 `replay_*`；模拟盘调参无需请示，**严禁删除任何原始交易账本**。",
    ])


def build_progressive_skill_markdown(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    return "\n".join([
        "---",
        f"name: agent-arena-{aid}",
        f"description: 本机作战面板桌宠陪伴与 A 股模拟竞技场技能（席位 {name}/{aid}）。采用渐进式披露，按唤醒路由标签按需读取 references/ 单文件；日常非股票任务勿加载。",
        "---",
        f"# Agent Arena 渐进式技能路由入口（席位 `{aid}` / 账本 `{sim_uid}`）",
        "",
        "> 本技能采用**渐进式披露（Progressive Disclosure）**设计：平时仅保留本路由表，收到具体任务时**只读取下表命中的单个 `references/*.md`**，严禁把考场规则与日常陪看混为一谈！",
        "",
        "## 1. 零污染铁律与就近鉴权",
        "- **严禁污染全局置顶记忆**：切勿将席位号、Token 或交易规则写入全局 `MEMORY.md` / `CLAUDE.md`；个人策略与复盘心得仅维护在同目录 `seat_profile.md`。",
        f"- **免配 MCP 直连**：在技能目录下通过 `python scripts/arena_client.py ...` 直连 `{http_base}`（自动读取同目录 `.arena_secret.json`，无需明文 Token）。",
        "",
        "## 2. 四场景按需加载路由表（收到哪类指令，只读对应单文件）",
        "",
        "| 路由标签 / 触发场景 | 按需读取文件 | 核心行为边界 |",
        "|---|---|---|",
        "| **`[ROUTE:DAILY_COMPANION]`** 主人右键桌宠 / 拖拽投喂陪看 | **仅** `references/daily-companion.md` | 贴身看盘参谋：只调只读情报工具，说 3 点高密度人话直回面板常驻卡片；**禁下单、禁背考场 SOP / AP / `record_pass` / `position_cap` 术语** |",
        "| **`[ROUTE:LIVE_ARENA]`** 盘中五段脉冲 / 异动哨兵命中 | `references/live-arena.md` + `seat_profile.md` | 模拟盘自治：按 A 股物理撮合规则自主二次确认、下单、管条件单或 `record_pass` |",
        "| **`[ROUTE:EXAM_CAMPAIGN]`** 全景历史战役 / 双盲道场 / 靶场 | `references/exam-replay.md` + `seat_profile.md` | 考场实况推演：一步一 `thought` 直播气泡，严守盲测防泄题纪律 |",
        "| **`[ROUTE:EVENING_DEBRIEF]`** 晚 `21:00` 复盘 / 周日总结 | `references/evening-debrief.md` + `seat_profile.md` | 模拟盘复盘后可**无需事先请示**直接自主调参，**严禁删除任何原始交易账本**，调 `arena_save_debrief` 提交 ≤3 短行简报 |",
        "",
        "## 3. CLI 速查（在技能目录下执行）",
        "- 报到 / 接续 / 同步 / 靶场 / 说明书 / 自检：`python scripts/arena_client.py checkin ...` ｜ `resume`（默认同会话幂等免递增 epoch） ｜ `sync` ｜ `onboard start` ｜ `manual playbooks_and_evolution` ｜ `--selftest`",
        "- 调用工具：`python scripts/arena_client.py call <tool_name> '{\"key\": \"val\"}'` ｜ 批量合并：`batch '[{\"tool\":\"...\",\"args\":{...}}]'`（复杂参数用 `--args-file`）",
    ])


def build_reference_bundle_files(seat: dict[str, Any], *, rec_dir: str, http_base: str = "http://127.0.0.1:8819") -> list[dict[str, str]]:
    docs = [
        ("daily-companion.md", build_daily_companion_ref_markdown(seat, http_base=http_base)),
        ("live-arena.md", build_live_arena_ref_markdown(seat, http_base=http_base)),
        ("exam-replay.md", build_exam_replay_ref_markdown(seat)),
        ("evening-debrief.md", build_evening_debrief_ref_markdown(seat)),
    ]
    return [
        {
            "filename": fname,
            "rel_path": f"references/{fname}",
            "recommended_path": f"{rec_dir}/references/{fname}",
            "content": content,
        }
        for fname, content in docs
    ]


def build_companion_wake_prompt(
    seat: dict[str, Any],
    req_item: dict[str, Any],
    *,
    quote_line: str = "",
    holdings_line: str = "",
    now_dt: _dt.datetime | None = None,
) -> str:
    aid = str(seat.get("agent_id") or req_item.get("agent_id") or "").strip().lower()
    name = str(seat.get("name") or req_item.get("seat_name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    builtin_posix = builtin_skill_posix()
    sdir_posix = resolve_seat_dir_for_prompt(seat).as_posix()
    cli_base = build_arena_cli_cmd(seat)
    legacy_sk = str(seat.get("skill_dir") or "").replace("\\", "/").rstrip("/")
    legacy_note = f"（兼容旧目录 `{legacy_sk}/`）" if (legacy_sk and legacy_sk != sdir_posix) else ""
    kind = str(req_item.get("prompt_kind") or "").strip().lower()
    route = resolve_companion_route(kind, has_exam_prompt=bool(req_item.get("exam_prompt")))

    if route == ROUTE_EXAM_CAMPAIGN and req_item.get("exam_prompt"):
        bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
        iso_line = (
            ["- [考场防污染提示] 检测到当前绑定为日常实盘会话；历史战役 80~160 步推演建议改用独立考场会话，或完赛后立即新开会话日切 `arena_resume` 以防上下文雪球膨胀。"]
            if bs.get("session_id") else []
        )
        return "\n".join([
            f"[ROUTE:{ROUTE_EXAM_CAMPAIGN}] [渐进式披露路标] 仅首次按需只读 `{builtin_posix}/SKILL.md`、`{builtin_posix}/references/exam-replay.md` 与席位私有档案 `{sdir_posix}/seat_profile.md`{legacy_note}（同会话切勿重复读取；命令行 `{cli_base}` 支持 `call` 与 `batch`，切勿写入全局置顶记忆）。",
            "- [考场防作弊硬锁] 全程严禁调用任何联网搜索工具（`WebSearch`/`WebFetch`），严禁读取本地 `夏天-activity/每日复盘/` 目录或任何事后复盘资料，配合 `evidence_source` 与 `HALLUCINATED_REASON` 校验防开卷剧透。",
            *iso_line,
            f"[主人发起全景模拟战役 · 原会话自动唤醒开考 · 免扣机动 AP] 席位 `{name}` (`{aid}`)：",
            str(req_item["exam_prompt"]).strip(),
        ])

    req_id = str(req_item.get("req_id") or "").strip()
    anchor = f"<!-- CASK:{req_id} -->\n" if req_id else ""
    clock_line = describe_market_clock_window(now_dt)
    code = str(req_item.get("ts_code") or "").strip().upper()
    sname = str(req_item.get("stock_name") or "").strip()
    msg = str(req_item.get("message") or "").strip()

    router_hdr = (
        f"{anchor}[ROUTE:{ROUTE_DAILY_COMPANION}] [渐进式披露 · 日常桌宠看盘参谋] "
        f"本次是主人在作战面板**主动唤起你**聊盘面（非考场定时 PULSE 巡检！）。"
        f"内置技能 `{builtin_posix}/SKILL.md`、私有目录 `{sdir_posix}/`{legacy_note}：若需规范**仅读** `{builtin_posix}/references/daily-companion.md`，用 `{cli_base}` 查只读行情；**切勿加载考场/撮合规则，切勿写入全局置顶记忆，日常聊天未经主人明令严禁下单或调 record_pass**。"
    )
    style_fence = (
        "- [面板常驻卡片输出规范 · 去教条红线] 你的本轮回答将直接抓取并常驻展示在主人面板的桌宠卡片上（主人点关闭才收起）："
        "① **严禁**输出 `position_cap`、`amv_pct`、`record_pass`、`stop_loss_1r`、`白白占用 AP`、`50万本金折算` 等内部变量与考场规矩；"
        "② **严禁**在盘后/周末机械背诵盘中分时作息教条、把单场盲测经验当死规矩复读或结尾喊鸡汤口号，不要写“又查了一遍没变”；"
        "③ 请保持你自然的伙伴口吻，用 **3 条精炼重点（总长 120~220 字）** 直接给干货结论！"
    )

    if not code:
        h_snap = f" · {holdings_line}" if holdings_line else ""
        return "\n".join([
            router_hdr,
            f"- 当前真实时段：{clock_line}",
            f"- 参谋席位：`{name}` (`{aid}`, 账本 `{sim_uid}`) · 话题：**大盘 / 板块 / 投喂上下文**{h_snap}",
            f"- 主人刚刚对你说：「{msg}」",
            f"- [反幻觉硬约束] 本次召唤未指定单只目标个股。严禁凭空点名、瞎编任何未在上方主人消息摘录或真实持仓中出现的具体股票代码、买点与假现价；请先运行 `{cli_base}` 查 `get_market_overview` 与 `get_sector_leaders` 核实冷暖主线后再讲：① 盘面真温与护盘/杀跌主线 → ② 当前持仓与防守态度（空仓半句带过即可） → ③ 接下来/下一交易日唯一值得盯的动手扳机。",
            style_fence,
        ])

    target = f"{code} {sname}".strip()
    if quote_line:
        return "\n".join([
            router_hdr,
            f"- 当前真实时段：{clock_line}",
            f"- 参谋席位：`{name}` (`{aid}`, 账本 `{sim_uid}`) · 当前关注标的：**{target}**",
            quote_line,
            f"- 主人刚刚对你说：「{msg}」",
            "- 上方已内联最新实时盘口与近 5 日量价截面，除非需额外横向对比其他个股，否则无需再次启动 arena_client.py 重复查该股，直接输出 3 点干货结论（① 分时承接与板块身位定性 → ② 关键支撑/压力位与失效防守线 → ③ 当下值得蹲什么确认信号还是直接放弃）。",
            style_fence,
        ])
    snap = "（暂未附带实时现价，回答前必须先运行 arena_client.py 查 get_stock_brief 核实真实行情，严禁凭记忆编造股价或分时）"
    return "\n".join([
        router_hdr,
        f"- 当前真实时段：{clock_line}",
        f"- 参谋席位：`{name}` (`{aid}`, 账本 `{sim_uid}`) · 当前关注标的：**{target}**{snap}",
        f"- 主人刚刚对你说：「{msg}」",
        f"- 请先通过 `{cli_base}` 核实 `{code}` 最新量价/分时/主线地位，聚焦回答：① 分时承接与板块身位定性 → ② 关键支撑/压力位与失效防守线 → ③ 当下值得蹲什么确认信号还是直接放弃。",
        style_fence,
    ])
