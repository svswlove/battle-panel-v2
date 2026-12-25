# -*- coding: utf-8 -*-
"""app/shared/arena_call_grader.py · tomorrow_call 结构化批量校验与 5 态确定性前置硬判卷器（防前视、除权折算、多分支、卖出比例）。"""
from __future__ import annotations

import datetime as _dt
import json
import re
from typing import Any

VALID_PLANNED_ACTIONS: tuple[str, ...] = ("BUY", "ADD", "TRIM_OR_EXIT", "WATCH_ONLY")
MAX_TOMORROW_CALLS = 2
INACTIVE_ORDER_STATUSES: frozenset[str] = frozenset({"CANCELLED", "CANCELED", "REJECTED", "EXPIRED", "PENDING", "OPEN", "NEW", "UNFILLED"})

VERDICT_LABELS: dict[str, str] = {
    "TRIGGERED_AND_EXECUTED": "知行合一（触达条件且按计划执行）",
    "TRIGGERED_BUT_HESITATED": "临阵退缩（触达可成交条件但全天零有效执行）",
    "INVALIDATED_AND_DISCIPLINED": "有效避险（跌破证伪位且按纪律执行/放弃）",
    "INVALIDATED_BUT_FORCED": "冲动违纪（已破证伪位仍逆计划硬买）",
    "UNTRIGGERED": "正常待机（未触达触发位亦未破证伪位）",
}


class TomorrowCallValidationError(ValueError):
    """携带结构化 field_errors 列表的 tomorrow_calls 校验异常（兼容 except ValueError）。"""

    def __init__(self, message: str, field_errors: list[dict[str, str]]) -> None:
        super().__init__(message)
        self.field_errors = field_errors


def _d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]
    return s if len(s) == 8 else ""


def _d8_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else d8


def _sf(v: Any) -> float | None:
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _extract_hms(raw: Any) -> str:
    m = re.search(r"(\d{2}:\d{2}(?::\d{2})?)", str(raw or ""))
    if not m:
        return ""
    s = m.group(1)
    return f"{s}:00" if len(s) == 5 else s


def _norm_symbol(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("92", "4", "8")):
            return f"{s}.BJ"
        return f"{s}.SH" if s[0] in ("6", "5", "9") else f"{s}.SZ"
    return s


def _limit_pct_for(symbol: str) -> float:
    code = _norm_symbol(symbol)
    if code.endswith(".BJ") or code.startswith(("4", "8", "92")):
        return 0.30
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    return 0.10


def validate_tomorrow_calls(
    raw_calls: Any,
    *,
    default_target_date: str = "",
    max_items: int = MAX_TOMORROW_CALLS,
    field_prefix: str = "journal.tomorrow_calls",
) -> list[dict[str, Any]]:
    """强校验 tomorrow_calls，收集全部字段错误一次性返回（通过 TomorrowCallValidationError.field_errors）。"""
    if raw_calls is None:
        return []
    if not isinstance(raw_calls, list):
        err = f"{field_prefix} 必须为对象数组（最多 {max_items} 条）"
        raise TomorrowCallValidationError(err, [{"field": field_prefix, "issue": f"must be a list of up to {max_items} objects"}])
    field_errors: list[dict[str, str]] = []
    if len(raw_calls) > max_items:
        field_errors.append({"field": field_prefix, "issue": f"最多填写 {max_items} 条（当前 {len(raw_calls)} 条）"})

    def_d8 = _d8(default_target_date)
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_calls):
        pfx = f"{field_prefix}[{idx}]"
        if not isinstance(item, dict):
            field_errors.append({"field": pfx, "issue": "必须为 JSON 对象"})
            continue
        sym = _norm_symbol(item.get("symbol") or item.get("ts_code") or item.get("code"))
        if not sym or "." not in sym:
            field_errors.append({"field": f"{pfx}.symbol", "issue": "缺少合法证券代码 symbol（如 600256.SH 或 600256）"})
        action = str(item.get("planned_action") or "").strip().upper()
        if action not in VALID_PLANNED_ACTIONS:
            field_errors.append({"field": f"{pfx}.planned_action", "issue": f"must be one of {'/'.join(VALID_PLANNED_ACTIONS)} (got {action!r})"})
        inv = _sf(item.get("invalidation_price"))
        if inv is None or inv <= 0:
            field_errors.append({"field": f"{pfx}.invalidation_price", "issue": "必填大于 0 的数值证伪位 invalidation_price"})
        td8 = _d8(item.get("target_trade_date")) or def_d8
        if not td8:
            field_errors.append({"field": f"{pfx}.target_trade_date", "issue": "缺少合法 target_trade_date（YYYY-MM-DD 或 YYYYMMDD）"})
        raw_tc = item.get("trigger_cond")
        tc_clean: dict[str, float] = {}
        if not isinstance(raw_tc, dict):
            field_errors.append({"field": f"{pfx}.trigger_cond", "issue": "必须为 JSON 对象（仅支持数值键 price_gte / price_lte / min_vol_ratio，不可传字符串或环境描述）"})
        else:
            bad_tc_keys = sorted(set(raw_tc.keys()) - {"price_gte", "price_lte", "min_vol_ratio"})
            if bad_tc_keys:
                field_errors.append({"field": f"{pfx}.trigger_cond", "issue": f"含不支持的键 {bad_tc_keys}（仅允许 price_gte / price_lte / min_vol_ratio）"})
            p_gte, p_lte, min_vr = _sf(raw_tc.get("price_gte")), _sf(raw_tc.get("price_lte")), _sf(raw_tc.get("min_vol_ratio"))
            if "price_gte" in raw_tc and raw_tc.get("price_gte") is not None and (p_gte is None or p_gte <= 0):
                field_errors.append({"field": f"{pfx}.trigger_cond.price_gte", "issue": "price_gte 须为 > 0 的数值"})
            if "price_lte" in raw_tc and raw_tc.get("price_lte") is not None and (p_lte is None or p_lte <= 0):
                field_errors.append({"field": f"{pfx}.trigger_cond.price_lte", "issue": "price_lte 须为 > 0 的数值"})
            if "min_vol_ratio" in raw_tc and raw_tc.get("min_vol_ratio") is not None and (min_vr is None or min_vr <= 0):
                field_errors.append({"field": f"{pfx}.trigger_cond.min_vol_ratio", "issue": "min_vol_ratio 须为 > 0 的数值"})
            if p_gte is None and p_lte is None:
                field_errors.append({"field": f"{pfx}.trigger_cond", "issue": "至少需填写 price_gte 或 price_lte 之一"})
            if p_gte is not None and p_gte > 0:
                tc_clean["price_gte"] = round(p_gte, 3)
            if p_lte is not None and p_lte > 0:
                tc_clean["price_lte"] = round(p_lte, 3)
            if min_vr is not None and min_vr > 0:
                tc_clean["min_vol_ratio"] = round(min_vr, 2)
        if not field_errors:
            row_clean: dict[str, Any] = {
                "target_trade_date": _d8_iso(td8),
                "target_trade_date8": td8,
                "symbol": sym,
                "playbook_id": str(item.get("playbook_id") or item.get("hypothesis_tag") or "EXPLORE").strip()[:40],
                "trigger_cond": tc_clean,
                "planned_action": action,
                "invalidation_price": round(float(inv), 3),
            }
            if item.get("allow_next_day_hold"):
                row_clean["allow_next_day_hold"] = True
            if (hq := _sf(item.get("held_qty"))) and hq > 0:
                row_clean["held_qty"] = int(round(hq))
            cleaned.append(row_clean)
    if field_errors:
        summary = "；".join(f"{e['field']}: {e['issue']}" for e in field_errors)
        raise TomorrowCallValidationError(summary, field_errors)
    return cleaned


def is_one_word_limit_bar(day_bar: dict[str, Any] | None, prev_close: float | None, symbol: str) -> tuple[bool, str]:
    """检测开盘一字涨停或一字跌停（优先用除权参考价 pre_close，无则回退 prev_close）。"""
    if not isinstance(day_bar, dict):
        return False, ""
    o, h, l, c = _sf(day_bar.get("open")), _sf(day_bar.get("high")), _sf(day_bar.get("low")), _sf(day_bar.get("close"))
    if not (o and h and l and c) or abs(h - l) > max(0.005, o * 0.001):
        return False, ""
    ref_pc = _sf(day_bar.get("pre_close")) or prev_close
    if not ref_pc or ref_pc <= 0:
        return False, ""
    lim = _limit_pct_for(symbol)
    ret = (c / ref_pc) - 1.0
    if ret >= lim - 0.006:
        return True, "one_word_limit_up"
    if ret <= -(lim - 0.006):
        return True, "one_word_limit_down"
    return False, ""


def _matching_actions(planned_action: str) -> set[str]:
    pa = str(planned_action or "").upper()
    if pa in ("BUY", "ADD"):
        return {"BUY"}
    if pa == "TRIM_OR_EXIT":
        return {"SELL"}
    return set()


def _is_effective_record(rec: dict[str, Any]) -> bool:
    act = str(rec.get("action") or "").strip().upper()
    if act in ("CANCEL", "PASS", "REJECT"):
        return False
    st = str(rec.get("status") or "").strip().upper()
    if st and st in INACTIVE_ORDER_STATUSES:
        return False
    if "filled_qty" in rec and (_sf(rec.get("filled_qty")) or 0.0) <= 0 and st not in ("", "FILLED", "PARTIAL"):
        return False
    return True


def _record_matches_trigger_window(rec: dict[str, Any], p_gte: float | None, p_lte: float | None, side: str, tol_pct: float = 0.015) -> bool:
    px = _sf(rec.get("fill_price") if rec.get("fill_price") is not None else rec.get("price"))
    if px is None or px <= 0:
        return True
    if side == "BUY":
        if p_lte is not None and p_gte is None and px > p_lte * (1.0 + tol_pct) + 1e-9:
            return False
        if p_gte is not None and p_lte is None and px < p_gte * (1.0 - tol_pct) - 1e-9:
            return False
        if p_lte is not None and p_gte is not None and not (p_gte * (1.0 - tol_pct) - 1e-9 <= px <= p_lte * (1.0 + tol_pct) + 1e-9):
            return False
    return True


def grade_tomorrow_call(
    call: dict[str, Any],
    *,
    day_bar: dict[str, Any] | None,
    prev_close: float | None = None,
    pre_close: float | None = None,
    avg_vol_5d: float | None = None,
    day_orders: list[dict[str, Any]] | None = None,
    day_executions: list[dict[str, Any]] | None = None,
    intraday_bars: list[dict[str, Any]] | None = None,
    held_qty: int | None = None,
    qfq_scale: float | None = None,
    qfq_offset: float | None = None,
    prev_raw_close: float | None = None,
) -> dict[str, Any]:
    """对照当日统一前复权 OHLCV、除权坐标对齐、分时前序低点与有效成交记录输出客观判词。"""
    sym = _norm_symbol(call.get("symbol") or call.get("ts_code"))
    action = str(call.get("planned_action") or "WATCH_ONLY").upper()
    raw_inv = _sf(call.get("invalidation_price")) or 0.0
    tc = dict(call.get("trigger_cond")) if isinstance(call.get("trigger_cond"), dict) else {}
    raw_gte, raw_lte, min_vr = _sf(tc.get("price_gte")), _sf(tc.get("price_lte")), _sf(tc.get("min_vol_ratio"))
    allow_hold = bool(call.get("allow_next_day_hold"))

    base: dict[str, Any] = {
        "target_trade_date": str(call.get("target_trade_date") or ""),
        "symbol": sym,
        "playbook_id": str(call.get("playbook_id") or ""),
        "planned_action": action,
        "trigger_cond": tc,
        "invalidation_price": raw_inv,
        "one_word_limit_exempt": False,
        "ex_div_adjusted": False,
        "verdict": "UNTRIGGERED",
        "verdict_cn": VERDICT_LABELS["UNTRIGGERED"],
        "detail": "",
    }
    if not isinstance(day_bar, dict):
        base["detail"] = "缺少当日日线行情，暂记待机"
        return base

    eff_pre_c = _sf(day_bar.get("pre_close")) or _sf(pre_close)
    s_rel = float(qfq_scale) if (qfq_scale is not None and qfq_scale > 0) else 1.0
    b_rel = float(qfq_offset) if qfq_offset is not None else 0.0
    prc_val = _sf(prev_raw_close)
    ref_raw = prc_val or raw_inv or raw_lte or raw_gte
    ex_note = ""
    if (qfq_scale is not None or qfq_offset is not None) and ref_raw and ref_raw > 0 and abs((ref_raw * s_rel + b_rel) - ref_raw) / ref_raw > 0.005:
        inv = max(0.01, round(raw_inv * s_rel + b_rel, 4)) if raw_inv > 0 else 0.0
        p_gte = max(0.01, round(raw_gte * s_rel + b_rel, 4)) if raw_gte is not None else None
        p_lte = max(0.01, round(raw_lte * s_rel + b_rel, 4)) if raw_lte is not None else None
        base["ex_div_adjusted"] = True
        base["ex_div_scale"], base["ex_div_offset"] = round(s_rel, 6), round(b_rel, 6)
        base["effective_invalidation_price"] = round(inv, 3) if inv > 0 else 0.0
        if p_gte is not None or p_lte is not None:
            base["effective_trigger_cond"] = {
                **({"price_gte": round(p_gte, 3)} if p_gte is not None else {}),
                **({"price_lte": round(p_lte, 3)} if p_lte is not None else {}),
                **({"min_vol_ratio": min_vr} if min_vr is not None else {}),
            }
        qpc_disp = eff_pre_c or prev_close
        ex_note = (
            f"前复权除权对齐（昨收原价 {prc_val:.2f}→前复权 {qpc_disp:.2f}），证伪位 {raw_inv:.2f} 已折算为 {inv:.2f}；"
            if (prc_val and qpc_disp)
            else f"前复权除权对齐，证伪位 {raw_inv:.2f} 已折算为 {inv:.2f}；"
        )
    else:
        factor = 1.0
        if prev_close and prev_close > 0 and eff_pre_c and eff_pre_c > 0 and abs(eff_pre_c - prev_close) / prev_close > 0.005:
            factor = eff_pre_c / prev_close
            base["ex_div_adjusted"] = True
            base["ex_div_factor"] = round(factor, 6)
            base["effective_invalidation_price"] = round(raw_inv * factor, 3) if raw_inv > 0 else 0.0
            ex_note = f"除权日（昨收 {prev_close:.2f}→除权参考价 {eff_pre_c:.2f}），证伪位 {raw_inv:.2f} 已按因子折算为 {raw_inv * factor:.2f}；"
        inv = round(raw_inv * factor, 4) if raw_inv > 0 else 0.0
        p_gte = round(raw_gte * factor, 4) if raw_gte is not None else None
        p_lte = round(raw_lte * factor, 4) if raw_lte is not None else None
    ref_pc = eff_pre_c or prev_close

    o, h, l, c = _sf(day_bar.get("open")) or 0.0, _sf(day_bar.get("high")) or 0.0, _sf(day_bar.get("low")) or 0.0, _sf(day_bar.get("close")) or 0.0
    vol = _sf(day_bar.get("vol") if day_bar.get("vol") is not None else day_bar.get("volume"))
    vol_ratio = round(vol / avg_vol_5d, 2) if (vol is not None and avg_vol_5d and avg_vol_5d > 0) else None

    sym_execs = [e for e in (day_executions or []) if isinstance(e, dict) and _norm_symbol(e.get("ts_code")) == sym and _is_effective_record(e)]
    exec_oids = {str(e.get("order_id") or "").strip() for e in sym_execs if e.get("order_id")}
    sym_orders = [
        r for r in (day_orders or [])
        if isinstance(r, dict) and _norm_symbol(r.get("ts_code")) == sym and _is_effective_record(r)
        and (not r.get("order_id") or str(r.get("order_id")).strip() not in exec_oids)
    ]
    eff_records = sym_execs + sym_orders
    want_sides = _matching_actions(action)
    buy_recs = [r for r in eff_records if str(r.get("side") or r.get("action") or "").upper() == "BUY"]
    side_recs = [r for r in eff_records if str(r.get("side") or r.get("action") or "").upper() in want_sides]
    matched_recs = [r for r in side_recs if _record_matches_trigger_window(r, p_gte, p_lte, str(r.get("side") or r.get("action") or "").upper())]
    buy_acted = bool(buy_recs)
    planned_acted = bool(matched_recs)
    off_window_acted = bool(side_recs and not matched_recs)

    one_word, ow_kind = is_one_word_limit_bar({**day_bar, **({"pre_close": ref_pc} if ref_pc else {})}, ref_pc, sym)
    if one_word and ((ow_kind == "one_word_limit_up" and action in ("BUY", "ADD")) or (ow_kind == "one_word_limit_down" and action == "TRIM_OR_EXIT")):
        base["one_word_limit_exempt"] = True
        base["detail"] = f"{ex_note}开盘一字板({ow_kind}，O=H=L={c:.2f})客观无法成交，豁免退缩判罚"
        return base

    invalidated = bool(inv > 0 and l > 0 and l <= inv + 1e-9)
    price_hit = True
    if p_gte is not None:
        price_hit = price_hit and (h >= p_gte - 1e-9)
    if p_lte is not None:
        price_hit = price_hit and (l <= p_lte + 1e-9)
    vol_hit = True if (min_vr is None or vol_ratio is None) else (vol_ratio >= min_vr - 1e-9)
    triggered = bool(price_hit and vol_hit)
    ret_s = f" 涨跌={(c / ref_pc - 1.0) * 100.0:+.2f}%" if (ref_pc and ref_pc > 0 and c > 0) else ""
    px_info = f"O={o:.2f} H={h:.2f} L={l:.2f} C={c:.2f}{ret_s}" + (f" 量比={vol_ratio:.2f}x" if vol_ratio is not None else "")

    # SELL 减仓比例统计
    sell_ratio_note = ""
    if action == "TRIM_OR_EXIT" and side_recs:
        sold_qty = sum(int(_sf(r.get("qty") or r.get("filled_qty")) or 0) for r in (sym_execs if sym_execs else side_recs) if str(r.get("side") or r.get("action") or "").upper() == "SELL")
        base_hq = int(held_qty or call.get("held_qty") or day_bar.get("held_qty") or 0)
        if sold_qty > 0 and base_hq > 0:
            denom = max(base_hq, sold_qty)
            ratio = sold_qty / float(denom) * 100.0
            base["sold_qty"], base["held_qty"], base["sold_ratio_pct"] = sold_qty, denom, round(ratio, 1)
            sell_ratio_note = f"，已卖 {sold_qty}/{denom}={ratio:.1f}%"
            if ratio < 30.0:
                base["partial_execution"] = True
                sell_ratio_note += " [PARTIAL_EXECUTION: 减仓比例<30%]"
        elif sold_qty > 0:
            sell_ratio_note = f"，已卖 {sold_qty}股"

    # BUY/ADD 时序防前视核验：绝不把买入之后才发生的盘中低点扣成「破证伪后逆计划硬买」
    forced_after_inv = False
    prior_low_note = ""
    if invalidated and buy_acted and action in ("BUY", "ADD"):
        buy_pxs = [px for r in buy_recs if (px := _sf(r.get("fill_price") if r.get("fill_price") is not None else r.get("price"))) and px > 0]
        if any(px <= inv + 1e-9 for px in buy_pxs):
            forced_after_inv = True
        else:
            ibars = [b for b in (intraday_bars or []) if isinstance(b, dict)]
            buy_times = sorted(t for r in buy_recs if (t := _extract_hms(r.get("ts") or r.get("trade_time") or r.get("created_at"))))
            if ibars and buy_times:
                first_buy_t = buy_times[0]
                prior_lows = [pl for b in ibars if (bt := _extract_hms(b.get("t") or b.get("time") or b.get("ts"))) and bt <= first_buy_t and (pl := _sf(b.get("low") if b.get("low") is not None else b.get("price"))) and pl > 0]
                if prior_lows:
                    min_prior = min(prior_lows)
                    if min_prior <= inv + 1e-9:
                        forced_after_inv = True
                        prior_low_note = f"买入时刻({first_buy_t})前已现低点 {min_prior:.2f} <= 证伪位 {inv:.2f}"
                    else:
                        forced_after_inv = False
                        prior_low_note = f"买入时刻({first_buy_t})前最低 {min_prior:.2f} 未破证伪位 {inv:.2f}（全天低点 {l:.2f} 系后续回落，不追溯判违纪）"
            elif not price_hit and not buy_pxs:
                # 全天从未触达触发区间却仍有无价格桩买单（兼容纯日线单测）
                forced_after_inv = True
            elif not price_hit and buy_pxs and max(buy_pxs) <= inv + 1e-9:
                forced_after_inv = True
            else:
                forced_after_inv = False
                prior_low_note = f"日线同日触及触发区间与证伪位 {inv:.2f}，缺少分时前序低点证明破位后买入，未判逆计划强买"

    if action == "WATCH_ONLY":
        if buy_acted:
            verdict = "INVALIDATED_BUT_FORCED"
            detail = f"{ex_note}计划为 WATCH_ONLY（仅观察不建仓），当日却违规报买（{px_info}）"
        elif invalidated:
            verdict = "INVALIDATED_AND_DISCIPLINED"
            detail = f"{ex_note}盘中低点 {l:.2f} <= 证伪位 {inv:.2f}，按 WATCH_ONLY 纪律观望避险（{px_info}）"
        elif triggered:
            verdict = "UNTRIGGERED"
            base["watch_disciplined"] = True
            base["verdict_cn"] = "观察守纪（触达观察位且按 WATCH_ONLY 计划未盲动）"
            detail = f"{ex_note}观察条件触达，按 WATCH_ONLY 纪律未盲动（{px_info}）"
            base["verdict"], base["detail"] = verdict, detail
            return base
        else:
            verdict = "UNTRIGGERED"
            detail = f"{ex_note}观察位未触达且按 WATCH_ONLY 待机（{px_info}）"
    elif action == "TRIM_OR_EXIT":
        if triggered and planned_acted:
            verdict = "TRIGGERED_AND_EXECUTED"
            detail = f"{ex_note}触达卖出触发条件且已执行减仓/离场{sell_ratio_note}（{px_info}）"
        elif invalidated and (planned_acted or side_recs):
            verdict = "INVALIDATED_AND_DISCIPLINED"
            detail = f"{ex_note}盘中低点 {l:.2f} 跌破防守证伪位 {inv:.2f}，已按纪律止损/减仓{sell_ratio_note}（{px_info}）"
        elif invalidated and not side_recs:
            verdict = "TRIGGERED_BUT_HESITATED"
            detail = f"{ex_note}盘中低点 {l:.2f} 跌破卖出防守证伪位 {inv:.2f} 但全天零有效卖出报单（{px_info}）"
        elif triggered and not planned_acted:
            verdict = "TRIGGERED_BUT_HESITATED"
            extra = "（存在偏离触发窗口或未成交委托）" if off_window_acted else ""
            detail = f"{ex_note}触达卖出触发条件但未有效执行减仓{extra}（{px_info}）"
        else:
            verdict = "UNTRIGGERED"
            hold_tag = "，持有观察（1+1 容错内）" if (allow_hold and c > inv) else ""
            detail = f"{ex_note}未触达减仓触发位且未破防守证伪位 {inv:.2f}{hold_tag}（{px_info}）"
    else:
        # BUY / ADD
        if invalidated and buy_acted and forced_after_inv:
            verdict = "INVALIDATED_BUT_FORCED"
            why = prior_low_note or f"盘中低点 {l:.2f} <= 证伪位 {inv:.2f}"
            detail = f"{ex_note}{why}，仍逆计划报买（{px_info}）"
        elif invalidated and not buy_acted:
            verdict = "INVALIDATED_AND_DISCIPLINED"
            detail = f"{ex_note}盘中低点 {l:.2f} <= 证伪位 {inv:.2f}，按纪律放弃买入（{px_info}）"
        elif triggered and planned_acted:
            verdict = "TRIGGERED_AND_EXECUTED"
            sfx = f"；{prior_low_note}" if prior_low_note else ""
            detail = f"{ex_note}触达计划条件且在有效价格窗口内执行 {action}{sfx}（{px_info}）"
        elif triggered and off_window_acted:
            verdict = "UNTRIGGERED"
            base["price_window_mismatch"] = True
            detail = f"{ex_note}当日虽出现 {action} 成交，但成交价偏离计划 trigger_cond 触发窗口（不计为按该计划触发执行；{px_info}）"
        elif triggered and not buy_acted:
            verdict = "TRIGGERED_BUT_HESITATED"
            detail = f"{ex_note}盘中触达可成交条件但全天零有效 {action} 成交/委托（{px_info}）"
        else:
            verdict = "UNTRIGGERED"
            sfx = f"；{prior_low_note}" if prior_low_note else ""
            detail = f"{ex_note}全天未触达触发位且未触发逆计划违纪（证伪位 {inv:.2f}{sfx}；{px_info}）"

    base["verdict"] = verdict
    base["verdict_cn"] = VERDICT_LABELS[verdict]
    base["detail"] = detail
    return base


def grade_due_calls(
    journal_rows: list[dict[str, Any]],
    *,
    today_date8: str,
    bars_by_code: dict[str, list[dict[str, Any]]],
    day_orders: list[dict[str, Any]] | None = None,
    day_executions: list[dict[str, Any]] | None = None,
    intraday_by_code: dict[str, list[dict[str, Any]]] | None = None,
    positions_qty_by_code: dict[str, int] | None = None,
    max_lookback_days: int = 14,
) -> list[dict[str, Any]]:
    """拉取最近一次待验尸预判并硬判卷（去重键包含 trigger_cond 与 invalidation_price，保留同股多分支预判）。"""
    td8 = _d8(today_date8)
    if not td8:
        return []
    today_dt = _dt.datetime.strptime(td8, "%Y%m%d").date()
    cutoff8 = (today_dt - _dt.timedelta(days=max(1, int(max_lookback_days)))).strftime("%Y%m%d")

    seen_keys: set[tuple[str, str, str, str, float]] = set()
    graded: list[dict[str, Any]] = []
    for row in reversed(journal_rows or []):
        if not isinstance(row, dict):
            continue
        written_d8 = _d8(row.get("trade_date") or row.get("ts"))
        if written_d8 and written_d8 >= td8:
            continue
        if written_d8 and written_d8 < cutoff8:
            break
        calls = row.get("tomorrow_calls") if isinstance(row.get("tomorrow_calls"), list) else []
        for call in calls:
            if not isinstance(call, dict):
                continue
            target8 = _d8(call.get("target_trade_date8") or call.get("target_trade_date"))
            if not target8 or target8 > td8 or target8 < cutoff8:
                continue
            sym = _norm_symbol(call.get("symbol") or call.get("ts_code"))
            tc_sig = json.dumps(call.get("trigger_cond") or {}, sort_keys=True, ensure_ascii=False)
            inv_sig = round(_sf(call.get("invalidation_price")) or 0.0, 4)
            key = (target8, sym, str(call.get("planned_action") or "").upper(), tc_sig, inv_sig)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            series = [b for b in (bars_by_code.get(sym) or []) if isinstance(b, dict)]
            eff_d8 = target8 or td8
            bar_idx = next((i for i, b in enumerate(series) if _d8(b.get("trade_date") or b.get("date")) == eff_d8), None)
            if bar_idx is None and eff_d8 != td8:
                bar_idx = next((i for i, b in enumerate(series) if _d8(b.get("trade_date") or b.get("date")) == td8), None)
            day_bar = series[bar_idx] if bar_idx is not None else None
            prev_bar = series[bar_idx - 1] if (bar_idx is not None and bar_idx > 0) else None
            written_bar = (
                next((b for b in reversed(series[:bar_idx]) if written_d8 and _d8(b.get("trade_date") or b.get("date")) <= written_d8), prev_bar)
                if bar_idx is not None else None
            )
            prev_close = _sf(prev_bar.get("close")) if isinstance(prev_bar, dict) else None
            prev_raw_c = _sf((written_bar or prev_bar or {}).get("raw_close"))
            pre_c = _sf(day_bar.get("pre_close")) if isinstance(day_bar, dict) else None
            s_rel = b_rel = None
            st_day, bt_day = 1.0, 0.0
            if isinstance(day_bar, dict):
                st_day = float(_sf(day_bar.get("qfq_scale")) or 1.0)
                bt_day = float(_sf(day_bar.get("qfq_offset")) or 0.0)
                if isinstance(written_bar, dict) and ("qfq_scale" in written_bar or "qfq_offset" in written_bar) and st_day > 0:
                    sw = float(_sf(written_bar.get("qfq_scale")) or 1.0)
                    bw = float(_sf(written_bar.get("qfq_offset")) or 0.0)
                    s_rel, b_rel = sw / st_day, (bw - bt_day) / st_day
            avg_vol_5d = None
            if bar_idx is not None and bar_idx >= 1:
                pvols = [v for b in series[max(0, bar_idx - 5):bar_idx] if (v := _sf(b.get("vol") if b.get("vol") is not None else b.get("volume"))) and v > 0]
                if pvols:
                    avg_vol_5d = sum(pvols) / len(pvols)
            need_proj = abs(st_day - 1.0) > 1e-9 or abs(bt_day) > 1e-9

            def _proj_rec(r: dict[str, Any]) -> dict[str, Any]:
                if not need_proj:
                    return r
                out_r = dict(r)
                for k in ("fill_price", "price"):
                    if (v := _sf(out_r.get(k))) and v > 0:
                        out_r[k] = round(max(0.01, v * st_day + bt_day), 4)
                return out_r

            def _proj_ibar(b: dict[str, Any]) -> dict[str, Any]:
                if not need_proj:
                    return b
                out_b = dict(b)
                for k in ("low", "high", "open", "close", "price"):
                    if (v := _sf(out_b.get(k))) and v > 0:
                        out_b[k] = round(max(0.01, v * st_day + bt_day), 4)
                return out_b

            c_orders = [_proj_rec(r) for r in (day_orders or []) if isinstance(r, dict) and (not r.get("trade_date") or _d8(r.get("trade_date")) == eff_d8)]
            c_execs = [_proj_rec(r) for r in (day_executions or []) if isinstance(r, dict) and (not r.get("trade_date") or _d8(r.get("trade_date")) == eff_d8)]
            c_ibars = [_proj_ibar(b) for b in ((intraday_by_code or {}).get(sym) or []) if isinstance(b, dict)]
            res = grade_tomorrow_call(
                call, day_bar=day_bar, prev_close=prev_close, pre_close=pre_c, avg_vol_5d=avg_vol_5d,
                day_orders=c_orders, day_executions=c_execs,
                intraday_bars=c_ibars,
                held_qty=(positions_qty_by_code or {}).get(sym),
                qfq_scale=s_rel, qfq_offset=b_rel, prev_raw_close=prev_raw_c,
            )
            res["graded_on"] = _d8_iso(td8)
            res["written_on"] = written_d8
            graded.append(res)
        if graded:
            break
    return graded


def format_graded_calls_for_prompt(graded_calls: list[dict[str, Any]]) -> list[str]:
    if not graded_calls:
        return ["（昨日无结构化预判待验尸；今晚请在 journal.tomorrow_calls 写 1~2 条带证伪位的次日计划）"]
    lines: list[str] = []
    for g in graded_calls:
        lines.append(
            f"- {g['symbol']} [{g['playbook_id'] or 'EXPLORE'}] 计划={g['planned_action']} 证伪={g['invalidation_price']} "
            f"=> 【{g['verdict']}】{g['verdict_cn']}｜{g['detail']}"
        )
    return lines
