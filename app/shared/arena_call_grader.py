# -*- coding: utf-8 -*-
"""app/shared/arena_call_grader.py · tomorrow_call 结构化校验与 5 态确定性前置硬判卷器（零 IO 纯函数）。"""
from __future__ import annotations

import datetime as _dt
from typing import Any

VALID_PLANNED_ACTIONS: tuple[str, ...] = ("BUY", "ADD", "TRIM_OR_EXIT", "WATCH_ONLY")
MAX_TOMORROW_CALLS = 2

VERDICT_LABELS: dict[str, str] = {
    "TRIGGERED_AND_EXECUTED": "知行合一（触达条件且按计划执行）",
    "TRIGGERED_BUT_HESITATED": "临阵退缩（触达可成交条件但全天零报单）",
    "INVALIDATED_AND_DISCIPLINED": "有效避险（跌破证伪位且按纪律放弃）",
    "INVALIDATED_BUT_FORCED": "冲动违纪（已破证伪位仍逆计划硬买）",
    "UNTRIGGERED": "正常待机（未触达触发位亦未破证伪位）",
}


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
) -> list[dict[str, Any]]:
    """强校验 tomorrow_calls（最多 2 条，必填 symbol / planned_action / invalidation_price 与至少一个触发条件）。"""
    if raw_calls is None:
        return []
    if not isinstance(raw_calls, list):
        raise ValueError("tomorrow_calls 必须为对象数组（最多 2 条）")
    if len(raw_calls) > max_items:
        raise ValueError(f"tomorrow_calls 最多填写 {max_items} 条（当前 {len(raw_calls)} 条）")

    def_d8 = _d8(default_target_date)
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_calls):
        if not isinstance(item, dict):
            raise ValueError(f"tomorrow_calls[{idx}] 必须为 JSON 对象")
        sym = _norm_symbol(item.get("symbol") or item.get("ts_code") or item.get("code"))
        if not sym or "." not in sym:
            raise ValueError(f"tomorrow_calls[{idx}] 缺少合法证券代码 symbol（如 600256.SH 或 600256）")
        action = str(item.get("planned_action") or "").strip().upper()
        if action not in VALID_PLANNED_ACTIONS:
            raise ValueError(f"tomorrow_calls[{idx}].planned_action={action!r} 非法，可选 {VALID_PLANNED_ACTIONS}")
        inv = _sf(item.get("invalidation_price"))
        if inv is None or inv <= 0:
            raise ValueError(f"tomorrow_calls[{idx}] 必填大于 0 的证伪位 invalidation_price")
        td8 = _d8(item.get("target_trade_date")) or def_d8
        if not td8:
            raise ValueError(f"tomorrow_calls[{idx}] 缺少合法 target_trade_date（YYYY-MM-DD 或 YYYYMMDD）")
        raw_tc = item.get("trigger_cond")
        if not isinstance(raw_tc, dict):
            raise ValueError(f"tomorrow_calls[{idx}].trigger_cond 必须为对象（支持 price_gte / price_lte / min_vol_ratio）")
        p_gte = _sf(raw_tc.get("price_gte"))
        p_lte = _sf(raw_tc.get("price_lte"))
        min_vr = _sf(raw_tc.get("min_vol_ratio"))
        if p_gte is None and p_lte is None:
            raise ValueError(f"tomorrow_calls[{idx}].trigger_cond 至少需填写 price_gte 或 price_lte 之一")
        if p_gte is not None and p_gte <= 0:
            raise ValueError(f"tomorrow_calls[{idx}].trigger_cond.price_gte 须 > 0")
        if p_lte is not None and p_lte <= 0:
            raise ValueError(f"tomorrow_calls[{idx}].trigger_cond.price_lte 须 > 0")
        if min_vr is not None and min_vr <= 0:
            raise ValueError(f"tomorrow_calls[{idx}].trigger_cond.min_vol_ratio 须 > 0")
        tc_clean: dict[str, float] = {}
        if p_gte is not None:
            tc_clean["price_gte"] = round(p_gte, 3)
        if p_lte is not None:
            tc_clean["price_lte"] = round(p_lte, 3)
        if min_vr is not None:
            tc_clean["min_vol_ratio"] = round(min_vr, 2)
        cleaned.append({
            "target_trade_date": _d8_iso(td8),
            "target_trade_date8": td8,
            "symbol": sym,
            "playbook_id": str(item.get("playbook_id") or item.get("hypothesis_tag") or "EXPLORE").strip()[:40],
            "trigger_cond": tc_clean,
            "planned_action": action,
            "invalidation_price": round(inv, 3),
        })
    return cleaned


def is_one_word_limit_bar(
    day_bar: dict[str, Any] | None,
    prev_close: float | None,
    symbol: str,
) -> tuple[bool, str]:
    """检测开盘一字涨停或一字跌停（open == high == low 且逼近涨跌停价），返回 (是否一字板, 类型)。"""
    if not isinstance(day_bar, dict):
        return False, ""
    o, h, l, c = _sf(day_bar.get("open")), _sf(day_bar.get("high")), _sf(day_bar.get("low")), _sf(day_bar.get("close"))
    if not (o and h and l and c) or abs(h - l) > max(0.005, o * 0.001):
        return False, ""
    if not prev_close or prev_close <= 0:
        return False, ""
    lim = _limit_pct_for(symbol)
    ret = (c / prev_close) - 1.0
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


def grade_tomorrow_call(
    call: dict[str, Any],
    *,
    day_bar: dict[str, Any] | None,
    prev_close: float | None = None,
    avg_vol_5d: float | None = None,
    day_orders: list[dict[str, Any]] | None = None,
    day_executions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """对照当日真实 OHLCV 与委托/成交表，输出不可篡改的 5 态客观判词。"""
    sym = _norm_symbol(call.get("symbol") or call.get("ts_code"))
    action = str(call.get("planned_action") or "WATCH_ONLY").upper()
    inv = _sf(call.get("invalidation_price")) or 0.0
    tc = call.get("trigger_cond") if isinstance(call.get("trigger_cond"), dict) else {}
    p_gte, p_lte, min_vr = _sf(tc.get("price_gte")), _sf(tc.get("price_lte")), _sf(tc.get("min_vol_ratio"))

    base = {
        "target_trade_date": str(call.get("target_trade_date") or ""),
        "symbol": sym,
        "playbook_id": str(call.get("playbook_id") or ""),
        "planned_action": action,
        "trigger_cond": tc,
        "invalidation_price": inv,
        "one_word_limit_exempt": False,
        "verdict": "UNTRIGGERED",
        "verdict_cn": VERDICT_LABELS["UNTRIGGERED"],
        "detail": "",
    }
    if not isinstance(day_bar, dict):
        base["detail"] = "缺少当日日线行情，暂记待机"
        return base

    o = _sf(day_bar.get("open")) or 0.0
    h = _sf(day_bar.get("high")) or 0.0
    l = _sf(day_bar.get("low")) or 0.0
    c = _sf(day_bar.get("close")) or 0.0
    vol = _sf(day_bar.get("vol") if day_bar.get("vol") is not None else day_bar.get("volume"))
    vol_ratio = round(vol / avg_vol_5d, 2) if (vol is not None and avg_vol_5d and avg_vol_5d > 0) else None

    sym_orders = [
        o_rec for o_rec in (day_orders or [])
        if isinstance(o_rec, dict) and _norm_symbol(o_rec.get("ts_code")) == sym
    ]
    sym_execs = [
        e_rec for e_rec in (day_executions or [])
        if isinstance(e_rec, dict) and _norm_symbol(e_rec.get("ts_code")) == sym
    ]
    want_sides = _matching_actions(action)
    buy_acted = any(str(r.get("side") or r.get("action") or "").upper() == "BUY" for r in (sym_orders + sym_execs))
    planned_acted = any(str(r.get("side") or r.get("action") or "").upper() in want_sides for r in (sym_orders + sym_execs))

    one_word, ow_kind = is_one_word_limit_bar(day_bar, prev_close, sym)
    # 豁免开盘一字板无法买/卖的场景
    if one_word and ((ow_kind == "one_word_limit_up" and action in ("BUY", "ADD")) or (ow_kind == "one_word_limit_down" and action == "TRIM_OR_EXIT")):
        base["one_word_limit_exempt"] = True
        base["verdict"] = "UNTRIGGERED"
        base["verdict_cn"] = VERDICT_LABELS["UNTRIGGERED"]
        base["detail"] = f"开盘一字板({ow_kind}，O=H=L={c:.2f})客观无法成交，豁免退缩判罚"
        return base

    invalidated = bool(inv > 0 and l > 0 and l <= inv + 1e-9)
    price_hit = True
    if p_gte is not None:
        price_hit = price_hit and (h >= p_gte - 1e-9)
    if p_lte is not None:
        price_hit = price_hit and (l <= p_lte + 1e-9)
    vol_hit = True if (min_vr is None or vol_ratio is None) else (vol_ratio >= min_vr - 1e-9)
    triggered = bool(price_hit and vol_hit)

    px_info = f"O={o:.2f} H={h:.2f} L={l:.2f} C={c:.2f}" + (f" 量比={vol_ratio:.2f}x" if vol_ratio is not None else "")

    # 破证伪位优先判定：防破位硬买
    if invalidated and action in ("BUY", "ADD", "WATCH_ONLY"):
        if buy_acted:
            verdict = "INVALIDATED_BUT_FORCED"
            detail = f"盘中低点 {l:.2f} <= 证伪位 {inv:.2f}，仍逆计划报买（{px_info}）"
        else:
            verdict = "INVALIDATED_AND_DISCIPLINED"
            detail = f"盘中低点 {l:.2f} <= 证伪位 {inv:.2f}，按纪律放弃（{px_info}）"
    elif triggered:
        if action == "WATCH_ONLY":
            verdict = "TRIGGERED_AND_EXECUTED"
            detail = f"观察条件触达，按 WATCH_ONLY 纪律未盲动（{px_info}）"
        elif planned_acted:
            verdict = "TRIGGERED_AND_EXECUTED"
            detail = f"触达计划条件且已执行 {action}（{px_info}）"
        else:
            verdict = "TRIGGERED_BUT_HESITATED"
            detail = f"盘中触达可成交条件但全天零 {action} 报单（{px_info}）"
    elif invalidated:
        verdict = "INVALIDATED_AND_DISCIPLINED" if planned_acted else "TRIGGERED_BUT_HESITATED"
        detail = f"跌破证伪位 {inv:.2f}（{px_info}）"
    else:
        verdict = "UNTRIGGERED"
        detail = f"全天未触达触发位且未破证伪位 {inv:.2f}（{px_info}）"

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
    max_lookback_days: int = 14,
) -> list[dict[str, Any]]:
    """拉取所有 target_trade_date <= today_date8 且尚未过期的昨日预判并硬判卷。"""
    td8 = _d8(today_date8)
    if not td8:
        return []
    today_dt = _dt.datetime.strptime(td8, "%Y%m%d").date()
    cutoff8 = (today_dt - _dt.timedelta(days=max(1, int(max_lookback_days)))).strftime("%Y%m%d")

    # 找出最近一次写入的待验尸预判（防多日未开机时跨新节假日漏判）
    seen_keys: set[tuple[str, str, str]] = set()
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
            key = (target8, sym, str(call.get("planned_action") or ""))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            series = [b for b in (bars_by_code.get(sym) or []) if isinstance(b, dict)]
            bar_idx = next((i for i, b in enumerate(series) if _d8(b.get("trade_date") or b.get("date")) == td8), None)
            day_bar = series[bar_idx] if bar_idx is not None else None
            prev_close = _sf(series[bar_idx - 1].get("close")) if (bar_idx is not None and bar_idx > 0) else None
            avg_vol_5d = None
            if bar_idx is not None and bar_idx >= 1:
                pvols = [v for b in series[max(0, bar_idx - 5):bar_idx] if (v := _sf(b.get("vol") if b.get("vol") is not None else b.get("volume"))) and v > 0]
                if pvols:
                    avg_vol_5d = sum(pvols) / len(pvols)
            res = grade_tomorrow_call(
                call, day_bar=day_bar, prev_close=prev_close, avg_vol_5d=avg_vol_5d,
                day_orders=day_orders, day_executions=day_executions,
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
