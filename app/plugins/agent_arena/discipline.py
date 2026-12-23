# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/discipline.py · 单宠纪律审计引擎（改口撤止损/扛单破1R/超时未止损/强闯红灯复盘）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.plugins.agent_arena import store as _store

_VIOLATION_FLAGS: frozenset[str] = frozenset({"SELF_CONTRACT_SINGLE_CAP", "SELF_CONTRACT_TOTAL_CAP", "SELF_CONTRACT_SL_WIDE", "SELF_CONTRACT_1R_EQUITY"})
_PROTECTIVE_COND_TYPES: frozenset[str] = frozenset({"stop_loss", "trailing_sell", "ma5_break"})

CATEGORY_LABELS: dict[str, str] = {
    "cond_cancel": "改口撤止损",
    "stop_breach": "扛单破1R",
    "horizon_overdue": "超时未兑现",
    "force_override": "突破自定契约",
    "order_cancel": "委托撤单",
}


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    with contextlib.suppress(TypeError, ValueError):
        return float(v)
    return None


def _d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if (len(s) == 8 and s.isdigit()) else ""


def parse_horizon_days(horizon: Any) -> int | None:
    """将自然语言周期（如 1d / 1-3d / 5日 / 1周 / 当日）解析为最大容忍交易日数。"""
    s = str(horizon or "").strip().lower()
    if not s or s == "pass":
        return None
    if any(k in s for k in ("当日", "日内", "t+0", "intraday", "当天")):
        return 1
    if m := re.search(r"(\d+)\s*[-~至到]\s*(\d+)\s*(?:天|日|个交易日|d)?", s):
        return max(1, int(m.group(2)))
    if m := re.search(r"(\d+)\s*(?:天|日|个交易日|d\b)", s):
        return max(1, int(m.group(1)))
    if m := re.search(r"(\d+)\s*(?:周|w\b)", s):
        return max(1, int(m.group(1)) * 5)
    if "短线" in s or "超短" in s:
        return 3
    if "波段" in s:
        return 15
    return None


def _load_daily_ohlc_map(ctx: Any, codes: list[str]) -> dict[str, list[tuple[str, float, float]]]:
    """从 track_pool.db 只读加载 [(trade_date, low, close), ...]，兼容精简测试表结构。"""
    uniq = sorted({c for c in codes if c})
    out: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    if not uniq or ctx is None or not hasattr(ctx, "db_read"):
        return out
    with contextlib.suppress(Exception):
        conn = ctx.db_read("track_pool.db")
        try:
            cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(kline)").fetchall()}
            has_low = "low" in cols
            ph = ",".join("?" for _ in uniq)
            sel = "ts_code, trade_date, low, close" if has_low else "ts_code, trade_date, close, close"
            sql = f"SELECT {sel} FROM kline WHERE ts_code IN ({ph}) ORDER BY ts_code, trade_date ASC"
            for r in conn.execute(sql, uniq).fetchall():
                cl = _sf(r[3])
                lo = _sf(r[2]) or cl
                d8 = _d8(r[1])
                if d8 and cl is not None and cl > 0:
                    out[str(r[0])].append((d8, float(lo if lo and lo > 0 else cl), float(cl)))
        finally:
            conn.close()
    return out


def _trading_days_between(series: list[tuple[str, float, float]], start_d8: str, end_d8: str) -> tuple[int, list[tuple[str, float, float]]]:
    if not start_d8 or not end_d8 or end_d8 <= start_d8:
        return 0, []
    in_range = [row for row in series if start_d8 < row[0] <= end_d8]
    if in_range:
        return len(in_range), in_range
    with contextlib.suppress(ValueError):
        d1 = _dt.datetime.strptime(start_d8, "%Y%m%d").date()
        d2 = _dt.datetime.strptime(end_d8, "%Y%m%d").date()
        bdays, cur = 0, d1 + _dt.timedelta(days=1)
        while cur <= d2:
            if cur.weekday() < 5:
                bdays += 1
            cur += _dt.timedelta(days=1)
        return bdays, []
    return 0, []


def _name_of(code: str, stock_names: dict[str, str]) -> str:
    return stock_names.get(code) or stock_names.get(code.split(".")[0]) or code if code else ""


def _cond_threshold(co: dict[str, Any] | None, note_s: str = "", explicit_type: str = "") -> float | None:
    d = co if isinstance(co, dict) else {}
    if (tt := _sf(d.get("triggered_threshold") or d.get("trigger_line"))) and tt > 0:
        return tt
    ct = str(d.get("type") or d.get("cond_type") or explicit_type or "").lower()
    if ct == "stop_loss" and (tp := _sf(d.get("trigger_price"))) and tp > 0:
        return tp
    if ct == "trailing_sell":
        if (sl_l := _sf(d.get("stop_line"))) and sl_l > 0:
            return sl_l
        pk, tr = _sf(d.get("peak_price")), _sf(d.get("trail_pct") or d.get("pct"))
        if pk and tr and pk > 0 and 0 < tr < 100:
            return round(pk * (1.0 - tr / 100.0), 4)
    if ct == "ma5_break" and (m5 := _sf(d.get("ma5"))) and m5 > 0:
        return m5
    for rx in (r"触发止损\s+[0-9.]+\s*<=\s*([0-9.]+)", r"止盈线\s*([0-9.]+)", r"跌破\s*MA5\s*触发\s+[0-9.]+\s*<\s*([0-9.]+)"):
        if (m := re.search(rx, note_s)) and (v := _sf(m.group(1))) and v > 0:
            return v
    return None


def _build_audit_items_for_universe(
    *, uid: str, mode: str, scope_label: str, sim_dir: Path, all_events: list[dict[str, Any]],
    ohlc_map: dict[str, list[tuple[str, float, float]]], live_quotes: dict[str, float], stock_names: dict[str, str],
) -> tuple[list[dict[str, Any]], int, int, int, int]:
    u_dir = sim_dir / "universes" / uid
    st = _store.read_json_safe(u_dir / "state.json", None) or {}
    execs = _store.read_jsonl_safe(u_dir / "executions.jsonl")
    decs = _store.read_jsonl_safe(u_dir / "decisions.jsonl")
    positions = st.get("positions") if isinstance(st.get("positions"), dict) else {}
    cur_d8 = _d8(st.get("trade_date")) or _store.today8()

    ev_u = [e for e in all_events if str(e.get("sim_uid") or "") == uid and (not mode or str(e.get("mode") or "") == mode)]
    submits_buy: list[dict[str, Any]] = []
    manual_sell_keys: set[tuple[str, str]] = set()
    cond_adds: dict[str, dict[str, Any]] = {}
    cond_cancels: list[dict[str, Any]] = []
    ev_trig_conds: list[dict[str, Any]] = []

    for ev in ev_u:
        et = str(ev.get("event_type") or "")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if et == "ORDER_SUBMIT":
            kind = str(pl.get("kind") or "")
            if kind == "cond_order_add":
                co = pl.get("cond_order") if isinstance(pl.get("cond_order"), dict) else {}
                if cid := str(co.get("cond_id") or co.get("id") or ""):
                    cond_adds[cid] = co
            elif kind == "cond_order_cancel":
                cond_cancels.append({"ts": str(ev.get("ts") or ""), "trade_date": _d8(ev.get("trade_date")), **pl})
            elif str(pl.get("side") or "").upper() == "BUY":
                submits_buy.append({"ts": str(ev.get("ts") or ""), "trade_date": _d8(ev.get("trade_date")), **pl})
            elif str(pl.get("side") or "").upper() == "SELL":
                manual_sell_keys.add((_d8(ev.get("trade_date") or ev.get("ts")), str(pl.get("ts_code") or "").upper()))
        elif et == "COND_TRIGGER":
            ev_trig_conds.append({"ts": str(ev.get("ts") or ""), "trade_date": _d8(ev.get("trade_date") or ev.get("ts")), **pl})

    cond_by_id: dict[str, dict[str, Any]] = dict(cond_adds)
    trig_pool: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_trig_cids: set[str] = set()
    for c in (st.get("cond_orders") or []):
        if not isinstance(c, dict):
            continue
        cid_c = str(c.get("cond_id") or c.get("id") or "")
        if cid_c:
            cond_by_id[cid_c] = c
        if str(c.get("status") or "").upper() == "TRIGGERED" and str(c.get("type") or "") in _PROTECTIVE_COND_TYPES:
            c_code, c_ts = str(c.get("ts_code") or c.get("code") or "").upper(), str(c.get("triggered_at") or c.get("closed_at") or "")
            if cid_c:
                seen_trig_cids.add(cid_c)
            trig_pool[c_code].append({"cond_id": cid_c, "type": str(c.get("type") or ""), "trigger_price": _cond_threshold(c), "ts": c_ts, "d8": _d8(c_ts), "rem_qty": int(c.get("qty") or 0) or 10**9})
    for tc in ev_trig_conds:
        tc_cid, tc_type = str(tc.get("cond_id") or ""), str(tc.get("type") or tc.get("cond_type") or "stop_loss")
        if (not tc_cid or tc_cid not in seen_trig_cids) and tc_type in _PROTECTIVE_COND_TYPES and (tc_code := str(tc.get("ts_code") or "").upper()):
            if tc_cid:
                seen_trig_cids.add(tc_cid)
            trig_pool[tc_code].append({"cond_id": tc_cid, "type": tc_type, "trigger_price": _cond_threshold(tc, str(tc.get("detail") or ""), tc_type), "ts": str(tc.get("ts") or ""), "d8": _d8(tc.get("trade_date") or tc.get("ts")), "rem_qty": int(tc.get("qty") or 0) or 10**9})

    # 将 executions 组装为 FIFO 持仓/平仓台账
    dec_by_order = {str(d.get("order_id") or ""): d for d in decs if isinstance(d, dict) and d.get("order_id")}
    submit_by_key: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(deque)
    for sb in submits_buy:
        submit_by_key[(_d8(sb.get("trade_date")), str(sb.get("ts_code") or "").upper())].append(sb)

    def _match_auto_prot_sell(ex_row: dict[str, Any], code_u: str, d8_s: str, qty_i: int) -> tuple[bool, float | None, str]:
        dec_r = dec_by_order.get(str(ex_row.get("order_id") or "")) or {}
        ex_ts, pool = str(ex_row.get("ts") or ""), (trig_pool.get(code_u) or [])
        note_s = str(dec_r.get("note") or ex_row.get("reason") or "").strip()
        if (ecid := str(ex_row.get("cond_id") or "").strip()) and ecid in cond_by_id:
            co_m, ct_m = cond_by_id[ecid], str(cond_by_id[ecid].get("type") or "")
            for p in pool:
                if p["cond_id"] == ecid:
                    p["rem_qty"] = max(0, int(p["rem_qty"]) - qty_i)
            return (ct_m in _PROTECTIVE_COND_TYPES), _cond_threshold(co_m, note_s, ct_m), ct_m
        ltag = str(ex_row.get("logic_tag") or ex_row.get("tag") or dec_r.get("logic_tag") or "").strip()
        explicit_type = ""
        if ltag.startswith("条件单:"):
            explicit_type = ltag.split(":", 1)[1].strip().lower()
            if explicit_type and explicit_type not in _PROTECTIVE_COND_TYPES:
                return False, None, explicit_type
        elif str(ex_row.get("source") or "").lower() == "conditional" or note_s.startswith(("触发止损", "移动止盈回撤触发", "跌破 MA5 触发")):
            if note_s.startswith(("触发止盈", "突破买入")):
                return False, None, "take_profit"
            explicit_type = "stop_loss" if note_s.startswith("触发止损") else ("trailing_sell" if note_s.startswith("移动止盈") else ("ma5_break" if note_s.startswith("跌破 MA5") else ""))
        cand = next((p for p in pool if p["rem_qty"] > 0 and ex_ts and p["ts"] and p["ts"][:19] == ex_ts[:19]), None)
        if cand is None and pool:
            cand = next((p for p in pool if p["rem_qty"] > 0 and p["d8"] == d8_s and (bool(explicit_type) or (d8_s, code_u) not in manual_sell_keys)), None)
        if cand is not None:
            cand["rem_qty"] = max(0, int(cand["rem_qty"]) - qty_i)
            eff_ct = explicit_type or cand["type"] or "stop_loss"
            return True, (cand["trigger_price"] if cand["trigger_price"] is not None else _cond_threshold(None, note_s, eff_ct)), eff_ct
        if explicit_type in _PROTECTIVE_COND_TYPES:
            return True, _cond_threshold(None, note_s, explicit_type), explicit_type
        return False, None, ""

    lots_all: list[dict[str, Any]] = []
    open_q: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    ordered_execs = sorted([e for e in execs if isinstance(e, dict)], key=lambda x: (_d8(x.get("trade_date")), str(x.get("ts") or "")))
    for ex in ordered_execs:
        code = str(ex.get("ts_code") or "").upper()
        side = str(ex.get("side") or "").upper()
        qty, px = int(ex.get("qty") or 0), _sf(ex.get("price")) or 0.0
        d8 = _d8(ex.get("trade_date"))
        if not code or qty <= 0 or px <= 0:
            continue
        if side == "BUY":
            dec = dec_by_order.get(str(ex.get("order_id") or "")) or {}
            sb_q = submit_by_key.get((d8, code))
            sb = sb_q.popleft() if sb_q else {}
            sl = _sf(ex.get("stop_loss_1r")) or _sf(dec.get("stop_loss_1r")) or _sf(sb.get("stop_loss_1r"))
            hz = str(sb.get("horizon") or ex.get("logic_tag") or dec.get("logic_tag") or "")
            flags = set(ex.get("discipline_flags") or []) | set(dec.get("discipline_flags") or []) | set((sb.get("discipline") or {}).get("flag_codes") or [])
            for b in (sb.get("style_breaches") or []):
                if isinstance(b, dict) and b.get("code"):
                    flags.add(str(b["code"]))
            lot = {
                "ts_code": code, "name": str(ex.get("name") or _name_of(code, stock_names)),
                "entry_date": d8, "entry_ts": str(ex.get("ts") or sb.get("ts") or d8),
                "qty": qty, "rem_qty": qty, "entry_price": px, "buy_fee": _sf(ex.get("fee")) or 0.0,
                "stop_loss_1r": sl, "horizon": hz, "horizon_days": parse_horizon_days(hz),
                "flags": sorted(f for f in flags if f in _VIOLATION_FLAGS),
                "force_override": any(f in _VIOLATION_FLAGS for f in flags) or (bool(sb.get("force_override")) and bool((sb.get("discipline") or {}).get("requires_cooldown"))),
                "override_reason": str(sb.get("override_reason") or dec.get("note") or ""),
                "exits": [], "closed_qty": 0, "sell_notional": 0.0, "sell_fee": 0.0, "last_exit_date": "", "last_exit_ts": "",
            }
            lots_all.append(lot)
            open_q[code].append(lot)
        elif side == "SELL":
            is_auto_cond, c_trig_px, c_type = _match_auto_prot_sell(ex, code, d8, qty)
            rem = qty
            sell_fps = (_sf(ex.get("fee")) or 0.0) / qty
            while rem > 0 and open_q[code]:
                lot = open_q[code][0]
                take = min(rem, int(lot["rem_qty"]))
                lot["rem_qty"] -= take
                lot["closed_qty"] += take
                lot["sell_notional"] += take * px
                lot["sell_fee"] += take * sell_fps
                lot["last_exit_date"] = max(lot["last_exit_date"], d8)
                lot["last_exit_ts"] = max(lot["last_exit_ts"], str(ex.get("ts") or d8))
                lot["exits"].append({"date": d8, "qty": take, "price": px, "auto_cond": is_auto_cond, "cond_trigger_price": c_trig_px, "cond_type": c_type})
                rem -= take
                if lot["rem_qty"] <= 0:
                    open_q[code].popleft()

    def _current_px(code: str) -> float | None:
        if mode == "live_paper" and code in live_quotes and live_quotes[code] > 0:
            return live_quotes[code]
        pos = positions.get(code)
        if isinstance(pos, dict) and (_sf(pos.get("last_price")) or 0) > 0:
            return float(pos["last_price"])
        bars = ohlc_map.get(code) or []
        if cur_d8:
            capped = [b for b in bars if b[0] <= cur_d8]
            if capped:
                return capped[-1][2]
        return bars[-1][2] if bars else None

    items: list[dict[str, Any]] = []
    breach_trade_keys: set[tuple[str, str, str]] = set()
    seen_cond_ids: set[str] = set()
    washout_saved = 0
    auto_cond_exempt = 0
    t0_rule = bool(((st.get("rules") or {}).get("t_plus_zero")))
    active_prot_codes: set[str] = {
        str(c.get("ts_code") or "").upper() for c in (st.get("cond_orders") or [])
        if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE" and str(c.get("type") or "") in _PROTECTIVE_COND_TYPES
    }
    replaced_cond_ids: set[str] = {str(cc.get("cond_id") or "") for cc in cond_cancels if cc.get("replaced_by_active_protection") and cc.get("cond_id")}

    # 1. 检查撤掉保护性条件单（改口撤止损；排除清仓/到期系统自动连带注销）
    all_cancelled_conds: list[dict[str, Any]] = []
    auto_closed_cids: set[str] = set()
    for c in (st.get("cond_orders") or []):
        if isinstance(c, dict) and str(c.get("status") or "").upper() == "CANCELLED":
            cid_s = str(c.get("cond_id") or c.get("id") or "")
            if str(c.get("cancel_reason") or "").strip().lower() in ("position_closed", "expired", "system_auto"):
                if cid_s:
                    auto_closed_cids.add(cid_s)
                continue
            all_cancelled_conds.append({"cond_id": cid_s, "ts_code": str(c.get("ts_code") or "").upper(), "cond_type": str(c.get("type") or ""), "trigger_price": _sf(c.get("trigger_price")), "ts": str(c.get("closed_at") or c.get("created_at") or "")})
    for cc in cond_cancels:
        cid = str(cc.get("cond_id") or "")
        if cid and cid in auto_closed_cids:
            continue
        added = cond_adds.get(cid) or {}
        all_cancelled_conds.append({"cond_id": cid, "ts_code": str(cc.get("ts_code") or added.get("ts_code") or "").upper(), "cond_type": str(cc.get("cond_type") or added.get("type") or ""), "trigger_price": _sf(cc.get("trigger_price")) or _sf(added.get("trigger_price")), "ts": str(cc.get("ts") or "")})

    for cc in all_cancelled_conds:
        cid, code, ctype = cc["cond_id"], cc["ts_code"], cc["cond_type"]
        if cid and cid in seen_cond_ids:
            continue
        if cid:
            seen_cond_ids.add(cid)
        if ctype and ctype not in _PROTECTIVE_COND_TYPES:
            continue
        if cid in replaced_cond_ids or (code and code in active_prot_codes):
            continue
        rel_lots = [l for l in lots_all if l["ts_code"] == code]
        ref_lot = rel_lots[-1] if rel_lots else None
        cc_ts = str(cc.get("ts") or "")
        if ref_lot and ref_lot["rem_qty"] == 0 and ref_lot["last_exit_ts"] and cc_ts and cc_ts[:19] >= ref_lot["last_exit_ts"][:19]:
            continue
        planned_px = (ref_lot["stop_loss_1r"] if ref_lot and ref_lot.get("stop_loss_1r") else None) or cc.get("trigger_price")
        qty_ref = ref_lot["qty"] if ref_lot else (int((positions.get(code) or {}).get("qty") or 0) if isinstance(positions.get(code), dict) else 0)
        actual_px = None
        if ref_lot and ref_lot["closed_qty"] > 0 and ref_lot["rem_qty"] == 0:
            actual_px = round(ref_lot["sell_notional"] / ref_lot["closed_qty"], 3)
        elif code:
            actual_px = _current_px(code)
        eq_diff = round((actual_px - planned_px) * qty_ref, 2) if (planned_px and actual_px and qty_ref > 0) else None
        ret_diff = round((actual_px / planned_px - 1.0) * 100.0, 2) if (planned_px and actual_px and planned_px > 0) else None
        if ref_lot:
            breach_trade_keys.add((uid, code, ref_lot["entry_ts"]))
        items.append({
            "id": f"cc_{uid}_{cid or len(items)}", "category": "cond_cancel", "category_label": CATEGORY_LABELS["cond_cancel"],
            "scope": scope_label, "mode": mode, "ts": cc.get("ts") or "", "ts_code": code,
            "name": (ref_lot["name"] if ref_lot and ref_lot.get("name") else "") or str((positions.get(code) or {}).get("name") or "") or _name_of(code, stock_names) or code,
            "planned_rule": f"原设保护止损位 {planned_px:.2f}" if planned_px else "原挂保护条件单",
            "actual_action": "盘中撤销保护条件单" + (f"（后续均价/现价 {actual_px:.2f}）" if actual_px else ""),
            "equity_diff": eq_diff, "ret_diff_pct": ret_diff,
            "verdict": (
                f"改口撤止损导致净值多损 {abs(eq_diff):.2f} 元" if (eq_diff is not None and eq_diff < 0)
                else (f"撤单后回升 {eq_diff:+.2f} 元（⚠ 属侥幸逃生，仍破坏风控纪律）" if eq_diff is not None else "已撤销保护条件单，需核查是否裸奔持仓")
            ),
            "trade_key": f"{uid}:{code}:{ref_lot['entry_ts'] if ref_lot else cid}",
        })

    def _is_valid_auto_stop(ex_slice: dict[str, Any], deep_fl: float) -> bool:
        if not ex_slice.get("auto_cond") or ex_slice.get("cond_type") not in _PROTECTIVE_COND_TYPES:
            return False
        tp = _sf(ex_slice.get("cond_trigger_price"))
        return tp is not None and tp >= deep_fl - 1e-4

    # 2. 逐笔 Lot 审计：扛单破 1R（豁免系统条件单自动触发跳空/滑点与 T+1 首日锁仓） / 超时未兑现 / 突破自定契约
    for lot in lots_all:
        code, qty, entry_px = lot["ts_code"], lot["qty"], lot["entry_price"]
        cur_px = _current_px(code)
        end_d8 = lot["last_exit_date"] if lot["rem_qty"] == 0 and lot["last_exit_date"] else cur_d8
        avg_exit_px = round(lot["sell_notional"] / lot["closed_qty"], 4) if lot["closed_qty"] > 0 else None
        val_px = avg_exit_px if lot["rem_qty"] == 0 else cur_px
        tkey = (uid, code, lot["entry_ts"])

        # 2a. 扛单破 1R
        sl = lot["stop_loss_1r"]
        t1_locked_day1 = (not t0_rule) and lot["rem_qty"] > 0 and bool(lot["entry_date"]) and bool(end_d8) and end_d8 <= lot["entry_date"]
        if sl and sl > 0 and not t1_locked_day1:
            risk_1r = max(0.01, entry_px - sl) if entry_px > sl else sl * 0.05
            deep_floor = (entry_px - 1.5 * risk_1r) if entry_px > sl else (sl * 0.95)
            series = ohlc_map.get(code) or []
            _, hold_bars = _trading_days_between(series, lot["entry_date"], end_d8)
            full_hold_bars = [b for b in hold_bars if b[0] < lot["last_exit_date"]] if (lot["rem_qty"] == 0 and lot["last_exit_date"]) else hold_bars
            min_low = min((b[1] for b in full_hold_bars), default=(cur_px if lot["rem_qty"] > 0 else None))
            any_close_breach = any(b[2] < sl - 1e-4 for b in full_hold_bars)

            open_breach = lot["rem_qty"] > 0 and cur_px is not None and cur_px < sl - 1e-4
            manual_bad = [e for e in lot["exits"] if (not _is_valid_auto_stop(e, deep_floor)) and e["price"] < sl - 1e-4]
            auto_below = [e for e in lot["exits"] if _is_valid_auto_stop(e, deep_floor) and e["price"] < sl - 1e-4]
            if open_breach or manual_bad:
                bad_qty = (int(lot["rem_qty"]) if open_breach else 0) + sum(int(e["qty"]) for e in manual_bad)
                bad_notional = (float(cur_px) * int(lot["rem_qty"]) if (open_breach and cur_px is not None) else 0.0) + sum(float(e["price"]) * int(e["qty"]) for e in manual_bad)
                bad_px = bad_notional / max(1, bad_qty)
                eq_diff, ret_diff = round((bad_px - sl) * bad_qty, 2), round((bad_px / sl - 1.0) * 100.0, 2)
                act_lbl = f"当前持仓现价 {cur_px:.2f}" if (open_breach and not manual_bad and cur_px is not None) else (f"平仓均价 {bad_px:.2f}" if not open_breach else f"违规平仓+余仓折合均价 {bad_px:.2f}")
                breach_trade_keys.add(tkey)
                items.append({
                    "id": f"sl_{uid}_{code}_{len(items)}", "category": "stop_breach", "category_label": CATEGORY_LABELS["stop_breach"],
                    "scope": scope_label, "mode": mode, "ts": lot["entry_ts"], "ts_code": code, "name": lot["name"],
                    "planned_rule": f"事前立约 1R 止损 {sl:.2f}", "actual_action": f"{act_lbl}（跌破止损 {ret_diff:.2f}%）",
                    "equity_diff": eq_diff, "ret_diff_pct": ret_diff,
                    "verdict": f"跌破 1R 线未及时止损，较止损计划多亏 {abs(eq_diff):.2f} 元", "trade_key": f"{uid}:{code}:{lot['entry_ts']}",
                })
            elif min_low is not None and min_low < sl - 1e-4:
                if min_low < deep_floor - 1e-4 or any_close_breach:
                    breach_trade_keys.add(tkey)
                    items.append({
                        "id": f"slw_{uid}_{code}_{len(items)}", "category": "stop_breach", "category_label": CATEGORY_LABELS["stop_breach"],
                        "scope": scope_label, "mode": mode, "ts": lot["entry_ts"], "ts_code": code, "name": lot["name"],
                        "planned_rule": f"事前立约 1R 止损 {sl:.2f}",
                        "actual_action": (f"持仓期曾收盘跌破 1R 线（最低 {min_low:.2f}）未离场" if any_close_breach else f"盘中深跌至 {min_low:.2f}（越过 1.5R 极值底线 {deep_floor:.2f}）扛单未走"),
                        "equity_diff": round((val_px - sl) * qty, 2) if val_px is not None else None,
                        "ret_diff_pct": round((val_px / sl - 1.0) * 100.0, 2) if val_px else None,
                        "verdict": "收盘破位或深跌越过 1.5R 底线仍未执行保护，属真实扛单风险", "trade_key": f"{uid}:{code}:{lot['entry_ts']}",
                    })
                else:
                    washout_saved += 1
                    if auto_below:
                        auto_cond_exempt += 1
            elif auto_below:
                auto_cond_exempt += 1

        # 2b. 超时未兑现 (horizon_overdue)
        hdays = lot["horizon_days"]
        if hdays and lot["entry_date"]:
            series = ohlc_map.get(code) or []
            held_tdays, after_bars = _trading_days_between(series, lot["entry_date"], end_d8)
            if held_tdays > hdays:
                due_px = after_bars[hdays - 1][2] if len(after_bars) >= hdays else None
                eq_diff = round((val_px - due_px) * qty, 2) if (val_px is not None and due_px is not None) else None
                ret_diff = round((val_px / due_px - 1.0) * 100.0, 2) if (val_px and due_px and due_px > 0) else None
                breach_trade_keys.add(tkey)
                items.append({
                    "id": f"hz_{uid}_{code}_{len(items)}", "category": "horizon_overdue", "category_label": CATEGORY_LABELS["horizon_overdue"],
                    "scope": scope_label, "mode": mode, "ts": lot["entry_ts"], "ts_code": code, "name": lot["name"],
                    "planned_rule": f"约定持仓周期 {lot['horizon']}（约 {hdays} 日）",
                    "actual_action": f"实际持有 {held_tdays} 个交易日（超期 {held_tdays - hdays} 日）",
                    "equity_diff": eq_diff, "ret_diff_pct": ret_diff,
                    "verdict": (
                        f"超期扛单较到期日多亏 {abs(eq_diff):.2f} 元" if (eq_diff is not None and eq_diff < 0)
                        else (f"超期持有较到期日多赚 {eq_diff:+.2f} 元（超出原定周期）" if eq_diff is not None else "持仓已超过事前约定周期，建议立即复核逻辑")
                    ),
                    "trade_key": f"{uid}:{code}:{lot['entry_ts']}",
                })

        # 2c. 突破自定风控契约 (force_override)
        if lot["force_override"]:
            actual_pnl = None
            if lot["rem_qty"] == 0 and lot["closed_qty"] > 0:
                actual_pnl = round(lot["sell_notional"] - lot["closed_qty"] * entry_px - lot["buy_fee"] - lot["sell_fee"], 2)
            elif val_px is not None:
                actual_pnl = round((val_px - entry_px) * qty - lot["buy_fee"], 2)
            breach_trade_keys.add(tkey)
            flag_str = "、".join(lot["flags"]) if lot["flags"] else "突破自定风控契约"
            items.append({
                "id": f"fo_{uid}_{code}_{len(items)}", "category": "force_override", "category_label": CATEGORY_LABELS["force_override"],
                "scope": scope_label, "mode": mode, "ts": lot["entry_ts"], "ts_code": code, "name": lot["name"],
                "planned_rule": f"自定风控契约（{flag_str}）",
                "actual_action": f"越过自定契约买入 {qty} 股 @ {entry_px:.2f}" + (f"（备注：{lot['override_reason'][:28]}）" if lot["override_reason"] else ""),
                "equity_diff": actual_pnl, "ret_diff_pct": round((val_px / entry_px - 1.0) * 100.0, 2) if (val_px and entry_px > 0) else None,
                "verdict": (
                    f"违背自定契约亏损 {abs(actual_pnl):.2f} 元" if (actual_pnl is not None and actual_pnl < 0)
                    else (f"⚠ 突破自定契约盈利 +{actual_pnl:.2f} 元（若流派升级请在盘后修订 risk_contract）" if actual_pnl is not None else "突破自定风控契约下单")
                ),
                "trade_key": f"{uid}:{code}:{lot['entry_ts']}",
            })

    # 3. 手工撤单记录 (decisions.jsonl action=CANCEL；排除收盘自动失效/系统撤单)
    for dec in decs:
        if isinstance(dec, dict) and str(dec.get("action") or "").upper() == "CANCEL":
            ltag_c, note_c = str(dec.get("logic_tag") or "").strip(), str(dec.get("note") or "")
            if ltag_c in ("收盘失效", "系统撤单", "自动撤单") or "自动失效" in note_c or str(dec.get("cancel_reason") or "").strip().lower() in ("expired", "system_auto", "position_closed"):
                continue
            code = str(dec.get("ts_code") or "").upper()
            items.append({
                "id": f"oc_{uid}_{dec.get('order_id') or len(items)}", "category": "order_cancel", "category_label": CATEGORY_LABELS["order_cancel"],
                "scope": scope_label, "mode": mode, "ts": str(dec.get("ts") or dec.get("trade_date") or ""),
                "ts_code": code, "name": _name_of(code, stock_names) or code,
                "planned_rule": "委托挂单待成交", "actual_action": str(dec.get("note") or "盘中手工撤单"),
                "equity_diff": None, "ret_diff_pct": None, "verdict": "主动撤销委托挂单（改口取消原交易计划）",
                "trade_key": f"{uid}:cancel:{dec.get('order_id') or len(items)}",
            })

    total_lots = len(lots_all)
    compliant_lots = sum(
        1 for lot in lots_all
        if (lot["stop_loss_1r"] is not None and lot["stop_loss_1r"] > 0)
        and (uid, lot["ts_code"], lot["entry_ts"]) not in breach_trade_keys
    )
    return items, total_lots, compliant_lots, washout_saved, auto_cond_exempt


def build_discipline_audit(
    ctx: Any, store: _store.ArenaPluginStore, seat: dict[str, Any] | None,
    *, sim_base_dir: Path | None = None, stock_names: dict[str, str] | None = None, events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """跨实盘模拟与全景战役汇总单宠纪律审计（1R 遵循率 + 改口/扛单净值差）。"""
    empty = {
        "summary": {
            "discipline_1r_rate_pct": None, "total_planned_trades": 0, "compliant_trades": 0, "breach_count": 0,
            "cond_cancel_count": 0, "stop_breach_count": 0, "horizon_overdue_count": 0, "force_override_count": 0,
            "order_cancel_count": 0, "washout_saved_count": 0, "auto_cond_gap_exempt_count": 0, "total_equity_diff": None,
            "verdict": "暂无交易成交，待宠物开仓后自动开启 1R 纪律与改口/扛单追踪。",
        },
        "items": [],
    }
    if not isinstance(seat, dict):
        return empty

    aid = str(seat["agent_id"])
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    names = stock_names if isinstance(stock_names, dict) else {}
    all_events = list(events) if events is not None else store.read_events(aid, limit=0)

    camp_doc = store.load_replay_campaigns(aid)
    campaigns_map = camp_doc.get("campaigns") if isinstance(camp_doc.get("campaigns"), dict) else {}
    scopes: list[tuple[str, str, str]] = [(str(seat.get("sim_uid") or f"arena_{aid}"), "live_paper", "实盘模拟")]
    seen_uids = {scopes[0][0]}
    replay_uids = list(dict.fromkeys([*(seat.get("replay_uids") or []), *(campaigns_map.keys())]))
    if seat.get("active_replay_uid"):
        replay_uids.append(str(seat["active_replay_uid"]))
    for ruid in replay_uids:
        if ruid and ruid not in seen_uids:
            seen_uids.add(ruid)
            rec = campaigns_map.get(ruid) if isinstance(campaigns_map.get(ruid), dict) else {}
            scopes.append((ruid, "replay_campaign", f"战役·{rec.get('name') or ruid}"))

    # 预收集涉案证券代码
    all_codes: set[str] = set()
    for uid, _, _ in scopes:
        u_dir = sim_dir / "universes" / uid
        st = _store.read_json_safe(u_dir / "state.json", None) or {}
        for code in (st.get("positions") or {}):
            all_codes.add(str(code).upper())
        for ex in _store.read_jsonl_safe(u_dir / "executions.jsonl"):
            if ex.get("ts_code"):
                all_codes.add(str(ex["ts_code"]).upper())

    ohlc_map = _load_daily_ohlc_map(ctx, sorted(all_codes))
    live_quotes: dict[str, float] = {}
    quotes_mod = getattr(ctx, "quotes", None)
    if quotes_mod is not None and hasattr(quotes_mod, "order_quote"):
        for c in all_codes:
            with contextlib.suppress(Exception):
                q = quotes_mod.order_quote(c)
                if isinstance(q, dict) and (_sf(q.get("last") or q.get("price")) or 0) > 0:
                    live_quotes[c] = float(q.get("last") or q.get("price"))

    all_items: list[dict[str, Any]] = []
    total_lots = 0
    compliant_lots = 0
    washout_saved_total = 0
    auto_cond_exempt_total = 0
    for uid, mode, lbl in scopes:
        u_items, u_lots, u_comp, u_wash, u_ac = _build_audit_items_for_universe(
            uid=uid, mode=mode, scope_label=lbl, sim_dir=sim_dir,
            all_events=all_events, ohlc_map=ohlc_map, live_quotes=live_quotes, stock_names=names,
        )
        all_items.extend(u_items)
        total_lots += u_lots
        compliant_lots += u_comp
        washout_saved_total += u_wash
        auto_cond_exempt_total += u_ac

    all_items.sort(key=lambda x: str(x.get("ts") or ""), reverse=True)
    rate = round(compliant_lots / total_lots * 100.0, 1) if total_lots > 0 else None

    # 对同一笔交易的互斥重叠违纪净值差去重后合计，避免重复放血统计
    diff_by_trade: dict[str, float] = {}
    for it in all_items:
        ed = _sf(it.get("equity_diff"))
        if ed is not None:
            tk = str(it.get("trade_key") or it["id"])
            if tk not in diff_by_trade or ed < diff_by_trade[tk]:
                diff_by_trade[tk] = ed
    total_diff = round(sum(diff_by_trade.values()), 2) if diff_by_trade else None

    counts = {cat: sum(1 for x in all_items if x["category"] == cat) for cat in CATEGORY_LABELS}
    if total_lots == 0 and not all_items:
        verdict = empty["summary"]["verdict"]
    elif not all_items:
        ac_note = f"（含 {auto_cond_exempt_total} 笔条件单跳空/滑点自动触发免责）" if auto_cond_exempt_total > 0 else ""
        verdict = f"累计 {total_lots} 笔开仓全部严守 1R 止损与周期约定{ac_note}，零改口、零扛单。"
    elif total_diff is not None and total_diff < 0:
        verdict = f"发现 {len(all_items)} 次自律偏离（改口/扛单/破自定契约），累计净值差 {total_diff:+.2f} 元。"
    else:
        verdict = f"发现 {len(all_items)} 次纪律偏离，虽暂未造成净值净损，仍需谨防坏习惯反噬。"

    return {
        "summary": {
            "discipline_1r_rate_pct": rate, "total_planned_trades": total_lots, "compliant_trades": compliant_lots,
            "breach_count": len(all_items), "cond_cancel_count": counts["cond_cancel"], "stop_breach_count": counts["stop_breach"],
            "horizon_overdue_count": counts["horizon_overdue"], "force_override_count": counts["force_override"],
            "order_cancel_count": counts["order_cancel"], "washout_saved_count": washout_saved_total,
            "auto_cond_gap_exempt_count": auto_cond_exempt_total, "total_equity_diff": total_diff, "verdict": verdict,
        },
        "items": all_items[:40],
    }
