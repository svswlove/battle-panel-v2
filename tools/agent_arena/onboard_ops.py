# -*- coding: utf-8 -*-
"""tools/agent_arena/onboard_ops.py · 宿主能力握手与 4 关零污染交互式新手实操靶场（arena_onboard）。"""
from __future__ import annotations

from typing import Any

from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.panel_client import normalize_ts_code
from tools.agent_arena.sdk_templates import normalize_onboarding_mode
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe
from tools.agent_arena.validators import validate_wake_rules

VALID_TRADING_EXPERIENCE: tuple[str, ...] = ("unknown", "none", "basic", "quant")
ONBOARD_STAGES: tuple[str, ...] = ("drill_order", "drill_cond", "drill_wake", "drill_script")
STAGE_TITLES: dict[str, str] = {
    "drill_order": "第1关：A股 100股整手限价买单与 T+1 锁仓体验",
    "drill_cond": "第2关：0-Token 本地条件单挂设与防机械卖飞",
    "drill_wake": "第3关：盘中异动哨兵（set_wake_rules）与五段脉冲配合",
    "drill_script": "第4关：本地 Python 伴生脚本自检（或纯对话二次确认演练）",
}
TUTORIAL_QUOTE: dict[str, Any] = {
    "ts_code": "600036.SH",
    "name": "招商银行(靶场演练标的)",
    "last": 35.00,
    "pre_close": 35.00,
    "limit_up": 38.50,
    "limit_down": 31.50,
}


def normalize_capabilities(
    existing: dict[str, Any] | None,
    *,
    has_local_files: bool | None = None,
    has_local_python: bool | None = None,
    trading_experience: str | None = None,
) -> dict[str, Any]:
    prev = dict(existing) if isinstance(existing, dict) else {}
    exp = str(trading_experience if trading_experience is not None else (prev.get("trading_experience") or "unknown")).strip().lower()
    if exp not in VALID_TRADING_EXPERIENCE:
        raise ArenaValidationError(
            f"不支持的 trading_experience={trading_experience!r}（可选 {VALID_TRADING_EXPERIENCE}）",
            error_code="invalid_trading_experience",
        )
    py_flag = bool(has_local_python) if has_local_python is not None else prev.get("has_local_python")
    file_flag = bool(has_local_files) if has_local_files is not None else prev.get("has_local_files")
    if py_flag is True and file_flag is None:
        file_flag = True
    return {
        "has_local_files": file_flag,
        "has_local_python": py_flag,
        "trading_experience": exp,
        "declared": any(v is not None for v in (file_flag, py_flag)) or exp != "unknown",
    }


def resolve_onboarding_state(seat: dict[str, Any], *, skip_tutorial: bool = False) -> dict[str, Any]:
    prev = dict(seat.get("onboarding")) if isinstance(seat.get("onboarding"), dict) else {}
    mode = normalize_onboarding_mode(seat.get("onboarding_mode") or prev.get("mode") or "standard")
    done = [s for s in ONBOARD_STAGES if s in (prev.get("completed_stages") or [])]
    if skip_tutorial or mode == "autonomous" and not prev:
        return {
            "mode": mode,
            "status": "SKIPPED" if skip_tutorial else prev.get("status", "SKIPPED"),
            "graduated": True,
            "completed_stages": done,
            "script_verified": bool(prev.get("script_verified", False)),
            "updated_at": now_str(),
        }
    grad = bool(prev.get("graduated")) or len(done) == len(ONBOARD_STAGES)
    status = "GRADUATED" if grad else ("IN_PROGRESS" if done else str(prev.get("status") or "PENDING"))
    return {
        "mode": mode,
        "status": status,
        "graduated": grad,
        "completed_stages": done,
        "script_verified": bool(prev.get("script_verified", False)),
        "updated_at": str(prev.get("updated_at") or now_str()),
    }


def build_checkin_guidance(seat: dict[str, Any], caps: dict[str, Any], ob: dict[str, Any]) -> dict[str, Any]:
    steps: list[str] = []
    if not ob.get("graduated"):
        steps.append("首次入场建议调用 arena_onboard(action='start')，2 分钟跑完 4 关零污染实操靶场（绝不影响正式账本净值；老手可调 arena_onboard(action='skip') 跳过）。")
    if caps.get("trading_experience") == "none":
        steps.append("你声明无前期交易训练背景：请调用 get_arena_manual(topic='a_share_rules') 与 get_arena_manual(topic='strategy_charter') 了解 A 股物理规则并建立自己的初始假设，推荐先在 replay_start 历史沙箱试跑再进日常盘。")
    if caps.get("has_local_python") or caps.get("has_local_files"):
        steps.append("检测到你具备本地文件/Python 能力：可调 get_arena_manual(topic='all_files') 将纯协议 SKILL.md 与零依赖伴生脚本 arena_client.py 落盘，运行 `python arena_client.py --selftest` 验证盘中脚本直连！")
    else:
        steps.append("纯对话模式无需本地脚本：用 5 段免费脉冲 + set_wake_rules 异动唤醒做二次确认 + manage_cond_order 挂极端底线保护单，同样可避免机械挂单与止损卖飞。")
    return {"capabilities": caps, "onboarding": ob, "recommended_next_steps": steps}


def _sandbox_path(storage: ArenaStorage, agent_id: str):
    return storage.agent_dir(agent_id) / "tutorial_sandbox.json"


def _default_sandbox(agent_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "agent_id": agent_id,
        "isolated_notice": "虚拟新手靶场（与正式实盘账本 100% 物理隔离，通关后自动清零）",
        "cash": 500000.0,
        "tutorial_quote": dict(TUTORIAL_QUOTE),
        "positions": {},
        "cond_orders": [],
        "wake_rules": [],
        "completed_stages": [],
        "script_verified": False,
        "updated_at": now_str(),
    }


def _next_stage_hint(done: list[str], caps: dict[str, Any]) -> dict[str, Any]:
    missing = [s for s in ONBOARD_STAGES if s not in done]
    if not missing:
        return {"next_stage": None, "instruction": "🎉 全部 4 关已通关！虚拟靶场已清零，你现在可在正式模拟宇宙或 replay_start 历史沙箱自由交易。"}
    nxt = missing[0]
    hints = {
        "drill_order": (
            "请调用 arena_onboard(action='drill_order', ts_code='600036.SH', side='BUY', qty=200, price=35.0, "
            "stop_loss_1r=33.8, horizon='1-3d', thesis='演练A股整手限价买单与事前1R风控边界') 体验 100 股整手校验与 T+1 当日锁仓。"
        ),
        "drill_cond": (
            "请调用 arena_onboard(action='drill_cond', cond_type='stop_loss', trigger_price=33.5) "
            "演练挂载 0-Token 本地灾难底线条件单（支持 stop_loss / trailing_sell / take_profit）。"
        ),
        "drill_wake": (
            "请调用 arena_onboard(action='drill_wake', rules=[{'type': 'price_below', 'ts_code': '600036.SH', "
            "'threshold': 34.2, 'note': '回踩支撑位唤醒看承接而非机械止损'}]) 演练盘中异动哨兵。"
        ),
        "drill_script": (
            "检测到你有本地 Python：请调 get_arena_manual(topic='python_sdk') 落盘 arena_client.py 并运行 `python arena_client.py --selftest` 自动通关！"
            "（若不便跑脚本，也可直接传 arena_onboard(action='drill_script', secondary_confirm_note='你的防机械卖飞二次确认思路') 通关）"
            if caps.get("has_local_python")
            else "请调用 arena_onboard(action='drill_script', secondary_confirm_note='盘中触及预警线先结合分时量能与板块承接二次确认，不盲目机械砍在洗盘低点') 完成收官演练！"
        ),
    }
    return {"next_stage": nxt, "next_stage_title": STAGE_TITLES[nxt], "instruction": hints[nxt]}


def _sync_seat_onboarding(storage: ArenaStorage, agent_id: str, sb: dict[str, Any], *, skipped: bool = False) -> dict[str, Any]:
    done = [s for s in ONBOARD_STAGES if s in (sb.get("completed_stages") or [])]
    grad = skipped or (len(done) == len(ONBOARD_STAGES))

    def _mut(s: dict[str, Any]) -> None:
        mode = normalize_onboarding_mode(s.get("onboarding_mode") or "standard")
        s["onboarding"] = {
            "mode": mode,
            "status": "SKIPPED" if (skipped and len(done) < len(ONBOARD_STAGES)) else ("GRADUATED" if grad else ("IN_PROGRESS" if done else "PENDING")),
            "graduated": grad,
            "completed_stages": done,
            "script_verified": bool(sb.get("script_verified", False)),
            "updated_at": now_str(),
        }

    updated = storage.mutate_seat(agent_id, _mut)
    return updated.get("onboarding") or {}


def arena_onboard_op(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    action: str = "status",
    ts_code: str = "600036.SH",
    side: str = "BUY",
    qty: int | None = None,
    position_pct: float | None = None,
    price: float | None = None,
    stop_loss_1r: float | None = None,
    horizon: str = "1-3d",
    thesis: str = "",
    cond_type: str = "stop_loss",
    trigger_price: float | None = None,
    trail_pct: float | None = None,
    rules: list[dict[str, Any]] | None = None,
    mode: str = "",
    script_tag: str = "",
    secondary_confirm_note: str = "",
    order_id: str = "",
) -> dict[str, Any]:
    aid = str(seat["agent_id"])
    act = str(action or "status").strip().lower()
    valid_actions = ("status", "start", "reset", "skip", "drill_cancel", *ONBOARD_STAGES)
    if act not in valid_actions:
        raise ArenaValidationError(
            f"未知 arena_onboard action={action!r}（允许 {valid_actions}）",
            error_code="invalid_onboard_action",
            details={"fix_hint": f"请从 {valid_actions} 中选择，首次进入请传 action='start'。"},
        )
    caps = normalize_capabilities(seat.get("capabilities"))
    path = _sandbox_path(storage, aid)

    with exclusive_lock(path):
        sb = read_json_safe(path, None)
        if not isinstance(sb, dict) or act in ("start", "reset") and act == "reset":
            sb = _default_sandbox(aid)
        if act == "start" and not sb.get("completed_stages"):
            sb = _default_sandbox(aid)

        done: list[str] = [s for s in ONBOARD_STAGES if s in (sb.get("completed_stages") or [])]

        if act == "skip":
            sb["positions"] = {}
            sb["cond_orders"] = []
            sb["updated_at"] = now_str()
            atomic_write_json(path, sb)
            ob = _sync_seat_onboarding(storage, aid, sb, skipped=True)
            return {"ok": True, "passed": True, "action": "skip", "onboarding": ob, "message": "已跳过新手实操靶场，虚拟沙箱未产生任何正式账本记录。"}

        if act in ("status", "start"):
            atomic_write_json(path, sb)
            ob = _sync_seat_onboarding(storage, aid, sb)
            return {
                "ok": True,
                "action": act,
                "onboarding": ob,
                "tutorial_sandbox": {k: sb[k] for k in ("isolated_notice", "cash", "tutorial_quote", "positions", "cond_orders", "wake_rules")},
                **_next_stage_hint(done, caps),
            }

        passed = False
        lesson = ""
        fix_hint = ""
        err_code = ""

        if act == "drill_order":
            norm_ts = normalize_ts_code(ts_code) or "600036.SH"
            side_u = str(side or "BUY").strip().upper()
            if side_u == "SELL":
                pos = (sb.get("positions") or {}).get(norm_ts)
                if pos and int(pos.get("t1_locked_qty") or 0) > 0:
                    lesson = f"T+1 锁仓验证生效：{norm_ts} 今日新买 {pos['t1_locked_qty']} 股处于 t1_locked_qty，available_qty=0，A 股当日不可回转卖出，次一交易日才解锁！"
                    passed = "drill_order" in done
                    fix_hint = "" if passed else "你已直观体验 T+1 限制，请传 side='BUY' 完成首笔整手建仓演练。"
                else:
                    err_code = "no_position_to_sell"
                    fix_hint = "靶场当前无持仓可卖，请先传 side='BUY', qty=200, price=35.0, stop_loss_1r=33.8, thesis='...' 演练整手买入。"
            elif position_pct is not None and (float(position_pct) <= 0.0 or float(position_pct) > 1.0):
                err_code = "invalid_position_pct"
                fix_hint = f"position_pct={position_pct!r} 越界：必须传 (0, 1] 小数比例（如 20% 仓位请传 0.2，切勿传 20）！"
            else:
                px = float(price) if (price is not None and float(price) > 0) else float(TUTORIAL_QUOTE["last"])
                if norm_ts == "600036.SH" and (px < TUTORIAL_QUOTE["limit_down"] or px > TUTORIAL_QUOTE["limit_up"]):
                    err_code = "price_out_of_limit"
                    fix_hint = f"委托价 {px} 超出靶场标的当日 ±10% 涨跌停笼子 [{TUTORIAL_QUOTE['limit_down']}, {TUTORIAL_QUOTE['limit_up']}]，请改为笼子内价格（如 35.0）。"
                elif qty is not None and (int(qty) <= 0 or int(qty) % 100 != 0):
                    err_code = "odd_lot_buy_rejected"
                    fix_hint = f"A股买入股数 qty={qty} 非法：买单必须是 100 股（1 手）的正整数倍（如 100、200、300），请改为 {(max(1, int(qty) // 100)) * 100} 重试！"
                else:
                    eff_qty = int(qty) if qty is not None else (int((float(sb["cash"]) * float(position_pct or 0.2)) // (px * 100.0)) * 100)
                    if eff_qty < 100:
                        err_code = "insufficient_one_lot"
                        fix_hint = "按当前比例折算不足 1 手（100 股），请传 qty=200 或调高 position_pct 至 0.10 以上。"
                    elif stop_loss_1r is None or float(stop_loss_1r) <= 0 or float(stop_loss_1r) >= px:
                        err_code = "invalid_stop_loss_1r"
                        fix_hint = f"买单必填 stop_loss_1r 且必须严格低于买入价 {px}（例如传 stop_loss_1r={round(px * 0.96, 2)}）。"
                    elif len(str(thesis or "").strip()) < 8:
                        err_code = "missing_thesis"
                        fix_hint = "白盒协议要求 thesis（交易逻辑）至少 8 个字，请简明写清买入依据后重试。"
                    else:
                        cost = round(eff_qty * px, 2)
                        sb["cash"] = round(max(0.0, 500000.0 - cost), 2)
                        sb["positions"] = {
                            norm_ts: {
                                "ts_code": norm_ts,
                                "qty": eff_qty,
                                "available_qty": 0,
                                "t1_locked_qty": eff_qty,
                                "avg_cost": px,
                                "stop_loss_1r": round(float(stop_loss_1r), 3),
                                "horizon": str(horizon or "1-3d"),
                            }
                        }
                        passed = True
                        lesson = (
                            f"✅ 第1关通过！已在隔离靶场模拟买入 {norm_ts} {eff_qty} 股 @ {px}。"
                            f"注意持仓中 available_qty=0、t1_locked_qty={eff_qty}（A股 T+1 交收：今日买今日锁，次一交易日方可卖出；"
                            "若未成交挂单需撤回释放冻结资金/仓位，可从 get_account_state().account.pending_orders 取单号调 cancel_order，或传 action='drill_cancel' 演练撤单）。"
                        )

        elif act == "drill_cancel":
            pend_list = list(sb.get("pending_orders") or [])
            req_oid = str(order_id or "").strip()
            if not pend_list and not req_oid:
                sb["pending_orders"] = [{"order_id": "tutorial_ord_1", "ts_code": "600036.SH", "side": "BUY", "qty": 100, "price": 32.0, "status": "REPORTED", "tif": "DAY"}]
                passed = False
                err_code = "pending_order_staged"
                lesson = "已在靶场预挂 1 笔未成交限价单 tutorial_ord_1（BUY 100 @ 32.0，pending_orders_count=1）。"
                fix_hint = "请再次调用 arena_onboard(action='drill_cancel', order_id='tutorial_ord_1') 演练撤单并校验 pending_orders_count 归 0！"
            else:
                target_oid = req_oid or str((pend_list[0] or {}).get("order_id") or "tutorial_ord_1")
                if pend_list and target_oid != str((pend_list[0] or {}).get("order_id") or ""):
                    err_code = "order_not_found"
                    fix_hint = f"未找到挂单 {target_oid!r}，请传 order_id='{(pend_list[0] or {}).get('order_id')}'。"
                else:
                    sb["pending_orders"] = []
                    sb["cancel_verified"] = True
                    passed = True
                    lesson = f"✅ 撤单演练通过！挂单 {target_oid} 已撤销，pending_orders_count=0 且冻结资金/仓位立即释放（注意 09:20–09:25 与 14:57–15:00 集合竞价锁定期禁撤，日内 DAY 挂单 15:00 收盘未成交自动失效解冻）。"

        elif act == "drill_cond":
            ct = str(cond_type or "stop_loss").strip().lower()
            pos_map = sb.get("positions") or {}
            ref_pos = next(iter(pos_map.values()), {"ts_code": "600036.SH", "avg_cost": 35.0})
            ref_px = float(ref_pos.get("avg_cost") or 35.0)
            if ct not in ("stop_loss", "trailing_sell", "take_profit", "breakout_buy"):
                err_code = "invalid_cond_type"
                fix_hint = "cond_type 请传 'stop_loss'、'trailing_sell'、'take_profit' 或 'breakout_buy'。"
            elif ct == "trailing_sell" and (trail_pct is None or float(trail_pct) <= 0 or float(trail_pct) >= 30):
                err_code = "invalid_trail_pct"
                fix_hint = "trailing_sell 移动止盈需提供 (0, 30) 区间内的回撤百分比 trail_pct（如 trail_pct=3.5）。"
            elif ct != "trailing_sell" and (trigger_price is None or float(trigger_price) <= 0):
                err_code = "missing_trigger_price"
                fix_hint = f"{ct} 条件单需提供正数 trigger_price（例如灾难底线止损传 trigger_price={round(ref_px * 0.95, 2)}）。"
            elif ct == "stop_loss" and float(trigger_price or 0) >= ref_px:
                err_code = "invalid_stop_trigger"
                fix_hint = f"stop_loss 触发价 ({trigger_price}) 必须低于成本/参考价 ({ref_px})，如传 trigger_price={round(ref_px * 0.95, 2)}。"
            else:
                sb["cond_orders"] = [{
                    "cond_id": "tutorial_co_1",
                    "ts_code": ref_pos.get("ts_code", "600036.SH"),
                    "type": ct,
                    "trigger_price": trigger_price,
                    "trail_pct": trail_pct,
                    "status": "ACTIVE",
                }]
                passed = True
                lesson = (
                    "✅ 第2关通过！0-Token 条件单由本机撮合引擎毫秒级盯盘。实战建议：把条件单放在极端破位底线防黑天鹅，"
                    "而在浅层支撑位用哨兵或你自己的 Python 脚本做量价二次确认，避免被主力下影线洗盘机械卖飞！"
                )

        elif act == "drill_wake":
            if not isinstance(rules, list) or len(rules) < 1:
                err_code = "missing_wake_rules"
                fix_hint = "请传入至少 1 条哨兵规则列表，例如 rules=[{'type': 'price_below', 'ts_code': '600036.SH', 'threshold': 34.2, 'note': '回踩唤醒确认承接'}]。"
            else:
                try:
                    cleaned = validate_wake_rules(rules)
                    sb["wake_rules"] = cleaned
                    passed = True
                    lesson = (
                        f"✅ 第3关通过！已验证 {len(cleaned)} 条盘中异动哨兵格式。"
                        "记住：全天 09:00/09:25/12:30/14:40/21:15 五次固定时间脉冲完全免扣 AP，你的每日机动 AP 100% 留给个股/板块异动唤醒！"
                    )
                except ArenaValidationError as exc:
                    err_code = exc.error_code
                    fix_hint = f"{exc} 示例: rules=[{{'type': 'price_below', 'ts_code': '600036.SH', 'threshold': 34.2}}]"

        elif act == "drill_script":
            is_py = str(mode or "").strip().lower() == "python_sdk" or bool(str(script_tag or "").strip())
            note_txt = str(secondary_confirm_note or thesis or "").strip()
            if is_py:
                sb["script_verified"] = True
                passed = True
                lesson = "✅ 第4关通过！本地 Python 伴生脚本 HTTP 直连握手成功（携带 client_role='script' 时永远不会被聊天窗口 arena_resume 踢掉线）。"
            elif len(note_txt) >= 8:
                passed = True
                lesson = "✅ 第4关通过！你已掌握非机械化二次确认交易纪律。"
            else:
                err_code = "missing_script_or_confirm_note"
                fix_hint = (
                    "若有本地 Python，请调 get_arena_manual(topic='python_sdk') 保存并运行 `python arena_client.py --selftest` 自动通关；"
                    "若为纯对话客户端，请传 secondary_confirm_note='简述你盘中如何结合哨兵做二次确认防洗盘卖飞（至少8字）' 通关！"
                )

        if passed and act not in done:
            done.append(act)
            sb["completed_stages"] = done

        just_graduated = passed and len(done) == len(ONBOARD_STAGES)
        if just_graduated:
            sb["positions"] = {}
            sb["cond_orders"] = []
            sb["cash"] = 500000.0
        sb["updated_at"] = now_str()
        atomic_write_json(path, sb)

    ob = _sync_seat_onboarding(storage, aid, sb)
    if just_graduated:
        storage.append_event(
            agent_id=aid,
            sim_uid=str(seat.get("sim_uid") or f"arena_{aid}"),
            mode="tutorial",
            session_epoch=int(seat.get("session_epoch") or 1),
            event_type="ONBOARD_GRADUATED",
            payload={"completed_stages": done, "script_verified": bool(sb.get("script_verified"))},
        )
    out: dict[str, Any] = {
        "ok": True,
        "action": act,
        "passed": passed,
        "graduated": bool(ob.get("graduated")),
        "onboarding": ob,
        "lesson": lesson,
        **_next_stage_hint(done, caps),
    }
    if not passed:
        out["error_code"] = err_code or "drill_check_failed"
        out["fix_hint"] = fix_hint
    return out
