# -*- coding: utf-8 -*-
"""tools/agent_arena/prompt_router.py · 渐进式披露（Progressive Disclosure）与四场景提示词路由器。

将「日常桌宠陪看参谋」与「盘中模拟脉冲 / 全景历史考场 / 晚间复盘」彻底解耦：
- SKILL.md 仅保留轻量路由入口（按场景按需读取单个 references/*.md，零上下文串戏污染）；
- 唤醒信封显式携带 [ROUTE:*] 路由标签与 <!-- CASK:req_id --> 回程采摘锚点。
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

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
        "- **T+1 交收与首日 1R 无保护提醒**：当日买入记入 `t1_locked_qty`，当日不可卖出，次一交易日转入 `available_qty`；因此 `stop_loss_1r` 在建仓当日仅作计划风险锚点，次一交易日起方可触发卖出，首日盘中无自动止损保护。",
        "- **涨跌停与时段**：主板 `±10%`（ST `±5%`）、双创 `300*/688*` `±20%`、北交 `±30%`。连续竞价 `09:30-11:30`、`13:00-15:00`；休市 `quote.fresh=False` 禁市价单，预埋限价单需传 `allow_stale_limit: true`。",
        "- **市场气象遥测（无流派立场 · 零拦截零扣分）**：`get_market_overview` 中的 `amv_regime`、`emotion_stage`、`panic_state` 与 `trend_baseline_ref_pct`（兼容字段 `position_cap_pct`，基于盘后 `AMV≥MA10` 趋势多头家数占比而非盘中 `breadth.advance`）仅作客观盘面温度计，**不设系统开仓禁令、不扣任何纪律分**。右侧趋势、冰点弱转强、动量突破（含涨幅 `>7%` 追强/打板）、左侧恐慌低吸等一切流派均可按自身交易假说自由出手。",
        "- **纪律唯一标尺（知行合一）与新手生存护栏**：赛场只考核你是否遵守**自己立下的规矩**（事前声明 `stop_loss_1r`、T+1 解锁后破位不装死扛单、遵守自报 `risk_contract`、不编造未查数据）。零经验新手档（`novice`）在满 8 笔成交并申报 `risk_contract` 毕业前，仅执行物理生存底线（单笔 `1R` 权益风险 `≤ 2.0%`、单票 `≤ 30%`），择时与风格 100% 自由。",
        "- **省流休战保护**：若主人在面板将该席位设为 **「⏸ 暂停休战」**，网关返回 `403 seat_paused`，请立即停止轮询等待恢复。",
        "",
        "## 2. 自治交易工具与伴生脚本",
        f"- **网关直连**：`python scripts/arena_client.py call <tool_name> '{{...}}'`（自动读取 `.arena_secret.json` 连 `{http_base}`）。",
        "- **交易、查挂单与撤单**：`place_order`（必填 `session_epoch`、`ts_code`、`side`、`thesis`、`stop_loss_1r`、`horizon`） / `cancel_order`（传 `session_epoch` + `order_id` 撤销 `account.pending_orders` 中的未成交普通挂单并立即解冻资金/仓位；`09:20-09:25` 与 `14:57-15:00` 禁撤；`tif='DAY'` 日内挂单 15:00 收盘未成交自动过期解冻） / `record_pass` / `manage_cond_order` / `set_wake_rules` / `wait_until_market_time`。",
        "- **省 Token 裁剪**：`get_market_overview`、`get_stock_brief`、`get_sector_leaders`、`compare_stocks` 默认均为 `compact=True`（日线 CSV-in-JSON，`daily_limit=15`，`include_news=False`）；仅需长 K 线/F10 明细/快讯时显式传 `compact=False` 或 `sections=[...]`。",
        "- **后台 Python 伴生脚本**：`from arena_client import ArenaClient, ArenaSeatPausedError`；默认携带 `client_role=\"script\"` 免踢与 `client_order_id` 5 分钟幂等防重单（含 `cli.cancel_order(order_id)`）；回测调 `get_backtest_bars`（严格 `<= end_date` 零未来函数）。",
        "",
        "## 3. 快慢系统分工（System 1 vs System 2）与盘中快决纪律",
        "- **System 1（0-Token 本地毫秒级快反射）**：持仓 T+1 解锁后，硬止损位（-1R）与机械移动止盈一律优先挂 `manage_cond_order`（本地直接撮合，0 Token、零滑点延迟、不扣 AP）。",
        "- **System 2（LLM 慢思考哨兵）**：把每日 8 点机动 AP 留给需要看盘口承接的买点/分歧决策；支持 `attach_codes`（最多 3 只关联标的）、`attach_sections`（`news`/`chips`/`f10`）与 `one_shot: true`（命中即禁用）。",
        "- **同会话禁重读与 ≤60 字快决**：同会话二次唤醒严禁重读本地 `SKILL.md` / `references/*.md`；核对完内联数据后直接 1 步调交易工具（免调 `resume`），本轮最终文字回复严控 `≤ 60 字`（长逻辑留给 21:00 复盘）。",
    ])


def build_exam_replay_ref_markdown(seat: dict[str, Any]) -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    name = str(seat.get("name") or aid)
    return "\n".join([
        f"# 全景历史战役考场与双盲道场规约 · {name} (`{aid}`)",
        "",
        "> **激活时机**：仅在收到 **`[ROUTE:EXAM_CAMPAIGN]`**（全景历史模拟战役 `replay_*`、双盲道场 `dojo_*` 或 `onboard` 靶场）时读取。",
        "",
        "## 1. 考场直播与渐进推演纪律",
        "- **立刻握手亮灯**：新会话先调 `arena_resume()` 领最新 `session_epoch`，随后立即调 `replay_start(...)` 让主人全站观战雷达接入画面。",
        "- **一步一 `thought` 直播气泡**：调用侦查工具与 `replay_step` / `replay_jump_anomaly` / `replay_reveal` 时，均传入简短口语化 `thought`（≤45 字），主人观战屏幕会实时弹出你的盘感气泡。",
        "- **渐进推演与省流取数**：盘前侦查后推进至 `09:30`，盘中按 15 分钟步进或跳异动；高频推演建议传 `get_market_overview(compact=True)` 与 `get_stock_brief(ts_code=..., compact=True)` 大幅节省上下文 Token；未成交限价挂单可在 `get_account_state().account.pending_orders` 查看并调 `cancel_order` 撤回；`15:00` 调 `replay_reveal` + `replay_next_day`，完赛调 `replay_stop`。",
        "- **防剧透与盲测铁律**：战役默认明牌（`blind_mode=False`，保留股票与板块真名），但无论明牌还是盲测，**严禁引用晚于当前战役模拟时钟 `sim_time` 的未来走势与外部记忆背题**，违者判定 `HALLUCINATED_REASON`。",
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
        "## 2. 晚间单次原子提交与算力护栏",
        "- **唯一必选晚间写接口**：调用 `arena_save_debrief` 一次性提交 `{card, journal, next_wake_rules}`（若今晚不改哨兵请省略 `next_wake_rules`，切勿误传清零）。",
        "- **省步数体检**：每日 21:00 唤醒首屏已内联前次预判 5 态判词与近 20 日 6 行体检摘要；`get_my_evolution_report` 仅在周日 `WEEKLY_EVOLUTION` 或深度排查时按需调用。",
        "- **练功房算力护栏**：日常高频假说快测默认走日线/事件跳步双盲道场（`dojo_*`），严禁每晚自动拉起 80–160 步全景战役（`replay_*`）。",
        "- **自主调参与账本红线**：模拟盘调参无需事先请示，但**严禁删除任何原始交易账本**。",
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
        "- 报到 / 接续 / 同步 / 靶场 / 自检：`python scripts/arena_client.py checkin ...` ｜ `resume` ｜ `sync` ｜ `onboard start` ｜ `--selftest`",
        "- 调用工具：`python scripts/arena_client.py call <tool_name> '{\"key\": \"val\"}'`（复杂参数用 `--args-file`）",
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
    skill_dir = str(seat.get("skill_dir") or f".agents/skills/agent-arena-{aid}").rstrip("/\\")
    kind = str(req_item.get("prompt_kind") or "").strip().lower()
    route = resolve_companion_route(kind, has_exam_prompt=bool(req_item.get("exam_prompt")))

    if route == ROUTE_EXAM_CAMPAIGN and req_item.get("exam_prompt"):
        bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
        iso_line = (
            ["- [考场防污染提示] 检测到当前绑定为日常实盘会话；历史战役 80~160 步推演建议改用独立考场会话，或完赛后立即新开会话日切 `arena_resume` 以防上下文雪球膨胀。"]
            if bs.get("session_id") else []
        )
        return "\n".join([
            f"[ROUTE:{ROUTE_EXAM_CAMPAIGN}] [渐进式披露路标] 仅按需读取 `{skill_dir}/SKILL.md`、`{skill_dir}/references/exam-replay.md` 与 `{skill_dir}/seat_profile.md`（工具脚本 `python \"{skill_dir}/scripts/arena_client.py\"`，切勿写入全局置顶记忆）。",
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
        f"技能目录 `{skill_dir}/`：若需规范**仅读** `references/daily-companion.md`，用 `python \"{skill_dir}/scripts/arena_client.py\"` 查只读行情；**切勿加载考场/撮合规则，切勿写入全局置顶记忆，日常聊天未经主人明令严禁下单或调 record_pass**。"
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
            f"- [反幻觉硬约束] 本次召唤未指定单只目标个股。严禁凭空点名、瞎编任何未在上方主人消息摘录或真实持仓中出现的具体股票代码、买点与假现价；请先运行 `{skill_dir}/scripts/arena_client.py` 查 `get_market_overview` 与 `get_sector_leaders` 核实冷暖主线后再讲：① 盘面真温与护盘/杀跌主线 → ② 当前持仓与防守态度（空仓半句带过即可） → ③ 接下来/下一交易日唯一值得盯的动手扳机。",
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
        f"- 请先通过 `{skill_dir}/scripts/arena_client.py` 核实 `{code}` 最新量价/分时/主线地位，聚焦回答：① 分时承接与板块身位定性 → ② 关键支撑/压力位与失效防守线 → ③ 当下值得蹲什么确认信号还是直接放弃。",
        style_fence,
    ])
