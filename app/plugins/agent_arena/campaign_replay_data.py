# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/campaign_replay_data.py · 战役复盘只读数据抽取：K线、FIFO盈亏比、盘中净值与统一时间线。"""
from __future__ import annotations

import contextlib
import datetime as _dt
from collections import defaultdict, deque
from typing import Any

from app.shared.plugin_kit import load_sibling_module

_CAMP = load_sibling_module(__file__, __package__ or "", "agent_arena", "campaigns")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
_SPEC = load_sibling_module(__file__, __package__ or "", "agent_arena", "spectate")
_PS = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")


def sf(v: Any) -> float | None:
    if v is None or isinstance(v, bool) or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def fmt_d8(raw: Any) -> str:
    d = d8(raw)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else str(raw or "")


def hms(raw: Any) -> str:
    s = str(raw or "").strip()
    if " " in s:
        s = s.split(" ")[-1]
    elif "T" in s:
        s = s.split("T")[-1]
    parts = s.split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1][:2].isdigit():
        sec = parts[2][:2] if len(parts) >= 3 and parts[2][:2].isdigit() else "00"
        return f"{int(parts[0]):02d}:{int(parts[1][:2]):02d}:{int(sec):02d}"
    return "09:30:00"


def name_of(code: str, stock_names: dict[str, str]) -> str:
    return (stock_names.get(code) or stock_names.get(code.split(".")[0]) or code) if code else ""


def _shift_d8(val: str, days: int) -> str:
    if len(val) != 8 or not val.isdigit():
        return val
    with contextlib.suppress(ValueError):
        return (_dt.datetime.strptime(val, "%Y%m%d").date() + _dt.timedelta(days=days)).strftime("%Y%m%d")
    return val


def load_campaign_kline_bars(ctx: Any, codes: list[str], start_d8: str, end_d8: str) -> dict[str, list[dict[str, Any]]]:
    """只读从 track_pool.db 拉取本局涉及标的的日线 OHLCV（兼容精简测试库结构）。"""
    uniq = [c for c in dict.fromkeys(str(x or "").upper() for x in codes if x)][:12]
    out: dict[str, list[dict[str, Any]]] = {}
    if not uniq or ctx is None or not hasattr(ctx, "db_read"):
        return out
    lo_d8 = _shift_d8(start_d8, -28) if start_d8 else ""
    hi_d8 = _shift_d8(end_d8 or start_d8, 7) if (end_d8 or start_d8) else ""
    with contextlib.suppress(Exception):
        conn = ctx.db_read("track_pool.db")
        try:
            cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(kline)").fetchall()}
            if not {"ts_code", "trade_date", "close"}.issubset(cols):
                return out
            sel_o = "open" if "open" in cols else "close"
            sel_h = "high" if "high" in cols else "close"
            sel_l = "low" if "low" in cols else "close"
            sel_v = "vol" if "vol" in cols else "0"
            ph = ",".join("?" for _ in uniq)
            sql = f"SELECT ts_code, trade_date, {sel_o}, {sel_h}, {sel_l}, close, {sel_v} FROM kline WHERE ts_code IN ({ph})"
            params: list[Any] = list(uniq)
            if lo_d8:
                sql += " AND trade_date >= ?"
                params.append(lo_d8)
            if hi_d8:
                sql += " AND trade_date <= ?"
                params.append(hi_d8)
            sql += " ORDER BY ts_code, trade_date ASC"
            for r in conn.execute(sql, params).fetchall():
                code, td, cl = str(r[0]).upper(), d8(r[1]), sf(r[5])
                if not td or cl is None or cl <= 0:
                    continue
                op = sf(r[2]) or cl
                hi = sf(r[3]) or max(op, cl)
                lo = sf(r[4]) or min(op, cl)
                out.setdefault(code, []).append({
                    "date": td, "label": fmt_d8(td)[5:], "open": round(op, 3),
                    "high": round(hi, 3), "low": round(lo, 3), "close": round(cl, 3), "vol": round(sf(r[6]) or 0.0, 2),
                })
        finally:
            conn.close()
    for code in list(out.keys()):
        if len(out[code]) > 65:
            out[code] = out[code][-65:]
    return out


def analyze_campaign_fifo(execs: list[dict[str, Any]], decs: list[dict[str, Any]], camp_evs: list[dict[str, Any]]) -> dict[str, Any]:
    """核算本局 FIFO 胜率、盈亏比、最佳/最差单笔、1R 覆盖率与逐笔盈亏明细。"""
    dec_by_oid = {str(d.get("order_id") or ""): d for d in decs if isinstance(d, dict) and d.get("order_id")}
    submit_by_key: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(deque)
    for ev in camp_evs:
        if str(ev.get("event_type") or "").upper() != "ORDER_SUBMIT":
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if pl.get("kind"):
            continue
        code, side = str(pl.get("ts_code") or "").upper(), str(pl.get("side") or "").upper()
        if code and side in ("BUY", "SELL"):
            sb_codes = [str(b["code"]) for b in (pl.get("style_breaches") or []) if isinstance(b, dict) and b.get("code")]
            disc_codes = list(((pl.get("discipline") or {}).get("flag_codes")) or []) if isinstance(pl.get("discipline"), dict) else []
            submit_by_key[(d8(ev.get("trade_date")), f"{code}:{side}")].append({
                "thesis": str(pl.get("thesis") or ""), "thought": str(pl.get("thought") or ""),
                "stop_loss_1r": sf(pl.get("stop_loss_1r")), "horizon": str(pl.get("horizon") or ""),
                "flags": sb_codes + disc_codes,
            })

    ordered = sorted(
        [e for e in execs if isinstance(e, dict)],
        key=lambda x: (d8(x.get("trade_date") or x.get("ts")), hms(x.get("ts") or x.get("sim_time"))),
    )
    lots: dict[str, deque[list[Any]]] = defaultdict(deque)
    buy_cnt = sell_cnt = with_1r_cnt = clean_buy_cnt = viol_buy_cnt = 0
    closed_pnls: list[float] = []
    closed_rets: list[float] = []
    r_multiples: list[float] = []
    gross_profit = gross_loss = 0.0
    enriched: list[dict[str, Any]] = []

    for idx, ex in enumerate(ordered):
        code, side = str(ex.get("ts_code") or ex.get("code") or "").upper(), str(ex.get("side") or "").upper()
        qty, px, fee = int(ex.get("qty") or 0), sf(ex.get("price")) or 0.0, sf(ex.get("fee")) or 0.0
        td, tm = d8(ex.get("trade_date") or ex.get("ts")), hms(ex.get("sim_time") or ex.get("ts"))
        dec = dec_by_oid.get(str(ex.get("order_id") or "")) or {}
        sub_q = submit_by_key.get((td, f"{code}:{side}"))
        sub = sub_q.popleft() if sub_q else {}
        sl = sf(ex.get("stop_loss_1r")) or sf(dec.get("stop_loss_1r")) or sf(sub.get("stop_loss_1r"))
        raw_flags = list(dict.fromkeys([*(ex.get("discipline_flags") or []), *(dec.get("discipline_flags") or []), *(sub.get("flags") or [])]))
        flags = [f for f in raw_flags if f in _DISC._VIOLATION_FLAGS]
        rpnl, rpnl_pct = sf(ex.get("realized_pnl")), sf(ex.get("realized_pnl_pct"))

        if code and qty > 0 and px > 0:
            if side == "BUY":
                buy_cnt += 1
                if flags:
                    viol_buy_cnt += 1
                if sl is not None and sl > 0:
                    with_1r_cnt += 1
                    if not flags:
                        clean_buy_cnt += 1
                lots[code].append([float(qty), px + fee / qty, px, sl])
            elif side == "SELL":
                sell_cnt += 1
                if lots[code]:
                    rem, sell_net, tpnl, cbasis, rtot, matched, has_r = float(qty), px - fee / qty, 0.0, 0.0, 0.0, 0.0, True
                    while rem > 0 and lots[code]:
                        lot = lots[code][0]
                        take = min(rem, float(lot[0]))
                        tpnl += take * (sell_net - float(lot[1]))
                        cbasis += take * float(lot[1])
                        if lot[3] is not None and 0.0 < float(lot[3]) < float(lot[2]):
                            rtot += take * (float(lot[2]) - float(lot[3]))
                        else:
                            has_r = False
                        matched += take
                        lot[0] = float(lot[0]) - take
                        rem -= take
                        if lot[0] <= 1e-6:
                            lots[code].popleft()
                    if matched > 0:
                        rpnl = round(tpnl, 2) if rpnl is None else rpnl
                        if rpnl_pct is None and cbasis > 0:
                            rpnl_pct = round(tpnl / cbasis * 100.0, 2)
                        closed_pnls.append(round(rpnl, 2))
                        if rpnl_pct is not None:
                            closed_rets.append(round(rpnl_pct, 2))
                        if rpnl > 0:
                            gross_profit += rpnl
                        elif rpnl < 0:
                            gross_loss += abs(rpnl)
                        if has_r and rtot > 1e-6:
                            r_multiples.append(rpnl / rtot)

        enriched.append({
            "exec_idx": idx, "exec_id": str(ex.get("exec_id") or f"ex_{idx}"), "order_id": str(ex.get("order_id") or ""),
            "trade_date": td, "sim_time": tm, "ts_code": code, "name": str(ex.get("name") or ""), "side": side,
            "qty": qty, "price": round(px, 3), "amount": round(sf(ex.get("amount")) or (qty * px), 2), "fee": round(fee, 2),
            "realized_pnl": round(rpnl, 2) if rpnl is not None else None,
            "realized_pnl_pct": round(rpnl_pct, 2) if rpnl_pct is not None else None,
            "stop_loss_1r": round(sl, 3) if sl is not None else None,
            "horizon": str(sub.get("horizon") or ex.get("logic_tag") or dec.get("logic_tag") or ""),
            "thesis": str(sub.get("thesis") or dec.get("note") or ex.get("thesis") or ""),
            "thought": str(sub.get("thought") or ""), "reason": str(ex.get("reason") or ""), "discipline_flags": flags,
        })

    closed_n = len(closed_pnls)
    win_n = sum(1 for p in closed_pnls if p > 0)
    loss_n = sum(1 for p in closed_pnls if p < 0)
    pf_capped = False
    if closed_n <= 0:
        pf = None
    elif gross_loss <= 1e-9:
        pf, pf_capped = (_PS.PROFIT_FACTOR_CAP if gross_profit > 0 else 0.0), (gross_profit > 0)
    else:
        raw_pf = gross_profit / gross_loss
        pf_capped = raw_pf > _PS.PROFIT_FACTOR_CAP
        pf = round(min(raw_pf, _PS.PROFIT_FACTOR_CAP), 2)

    return {
        "execs": enriched, "fill_count": len(enriched), "buy_count": buy_cnt, "sell_count": sell_cnt,
        "roundtrip_count": closed_n, "win_trades": win_n, "loss_trades": loss_n,
        "win_rate_pct": round(win_n / closed_n * 100.0, 1) if closed_n > 0 else None,
        "gross_profit": round(gross_profit, 2), "gross_loss": round(gross_loss, 2),
        "profit_factor": pf, "profit_factor_capped": pf_capped,
        "best_win_pct": round(max((r for r in closed_rets if r > 0), default=0.0), 2) if any(r > 0 for r in closed_rets) else None,
        "worst_loss_pct": round(min((r for r in closed_rets if r < 0), default=0.0), 2) if any(r < 0 for r in closed_rets) else None,
        "expectancy_r": round(sum(r_multiples) / len(r_multiples), 3) if r_multiples else None,
        "with_1r_count": with_1r_cnt, "clean_buy_count": clean_buy_cnt, "violation_buy_count": viol_buy_cnt,
        "coverage_1r_pct": round(with_1r_cnt / buy_cnt * 100.0, 1) if buy_cnt > 0 else None,
        "discipline_1r_rate_pct": round(clean_buy_cnt / buy_cnt * 100.0, 1) if buy_cnt > 0 else None,
    }


def build_equity_points(ctx: Any, st: dict[str, Any], rec: dict[str, Any], init_cash: float) -> tuple[list[dict[str, Any]], float | None]:
    raw_eq = [p for p in (st.get("equity_curve") or []) if isinstance(p, dict) and (sf(p.get("equity")) or 0) > 0]
    pts_base: list[dict[str, Any]] = []
    if raw_eq:
        for p in raw_eq:
            td, tm = d8(p.get("date") or p.get("trade_date")), hms(p.get("time") or "09:30:00")
            eq = round(float(sf(p.get("equity")) or init_cash), 2)
            pts_base.append({
                "date": td, "time": tm[:5], "sort_key": f"{td} {tm}", "label": f"{fmt_d8(td)[5:]} {tm[:5]}".strip(),
                "equity": eq, "cash": round(float(sf(p.get("cash")) or 0.0), 2), "market_value": round(float(sf(p.get("market_value")) or 0.0), 2),
            })
    else:
        for r in (rec.get("day_reports") or []):
            if isinstance(r, dict) and d8(r.get("trade_date")) and (sf(r.get("equity")) or 0) > 0:
                td = d8(r.get("trade_date"))
                pts_base.append({
                    "date": td, "time": "15:00", "sort_key": f"{td} 15:00:00",
                    "label": f"{fmt_d8(td)[5:]} 15:00", "equity": round(float(sf(r.get("equity")) or init_cash), 2), "cash": 0.0, "market_value": 0.0,
                })
    pts_base.sort(key=lambda x: x["sort_key"])
    if not pts_base:
        return [], None
    dates_list = [p["date"] for p in pts_base]
    sh_pts, _ = _PERF._bench_ret_for_dates(_PERF._load_benchmark_series(ctx, "000001.SH"), dates_list)
    alla_pts, _ = _PERF._bench_ret_for_dates(_PERF._load_benchmark_series(ctx, "880008.SH"), dates_list)
    peak, max_dd, out = pts_base[0]["equity"], 0.0, []
    for i, p in enumerate(pts_base):
        eq = p["equity"]
        peak = max(peak, eq)
        dd = round((peak - eq) / peak * 100.0, 2) if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        out.append({
            **p, "idx": i, "return_pct": round((eq / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
            "drawdown_pct": dd, "sh_ret_pct": sh_pts[i] if i < len(sh_pts) else None, "alla_ret_pct": alla_pts[i] if i < len(alla_pts) else None,
        })
    return out, round(max_dd, 2)


def _nearest_eq_idx(eq_pts: list[dict[str, Any]], sort_key: str) -> int:
    if not eq_pts:
        return -1
    lo, hi, best = 0, len(eq_pts) - 1, 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if eq_pts[mid]["sort_key"] <= sort_key:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


def build_timeline_and_trades(
    *, fifo: dict[str, Any], decs: list[dict[str, Any]], camp_evs: list[dict[str, Any]],
    eq_pts: list[dict[str, Any]], blind_spec: dict[str, Any] | None, stock_names: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    def _tr(txt: Any) -> str:
        s, _ = _SPEC.translate_blind_text(str(txt or ""), blind_spec, stock_names)
        return s.strip()

    order_meta = {str(d["order_id"]): {"ts_code": str(d.get("ts_code") or "").upper(), "side": str(d.get("action") or "").upper()} for d in decs if isinstance(d, dict) and d.get("order_id")}
    raw_items: list[dict[str, Any]] = []
    exec_sigs: set[tuple[str, str, str, int]] = set()
    cancel_seen: set[str] = set()
    cond_cancel_seen: set[str] = set()
    counters = {"cancel_count": 0, "cond_stop_added": 0, "cond_stop_triggered": 0, "cond_stop_cancelled": 0, "breach_count": 0, "force_override_events": 0}

    for ex in fifo["execs"]:
        code, side = ex["ts_code"], ex["side"]
        is_buy = side == "BUY"
        exec_sigs.add((ex["trade_date"], code, side, ex["qty"]))
        pnl_txt = f" · 盈亏 {ex['realized_pnl']:+.0f} ({ex['realized_pnl_pct']:+.2f}%)" if (not is_buy and ex["realized_pnl"] is not None and ex["realized_pnl_pct"] is not None) else ""
        sl_txt = f" · 1R止损 {ex['stop_loss_1r']:.2f}" if (is_buy and ex["stop_loss_1r"]) else ""
        raw_items.append({
            "trade_date": ex["trade_date"], "sim_time": ex["sim_time"], "sort_key": f"{ex['trade_date']} {ex['sim_time']}", "prio": 2,
            "category": "buy" if is_buy else "sell", "is_trade": True, "is_ledger": True, "tone": "up" if is_buy else "down",
            "kind": "买入成交" if is_buy else "卖出成交", "ts_code": code, "stock_name": ex["name"] or name_of(code, stock_names),
            "side": side, "price": ex["price"], "qty": ex["qty"], "amount": ex["amount"], "fee": ex["fee"],
            "realized_pnl": ex["realized_pnl"], "realized_pnl_pct": ex["realized_pnl_pct"], "stop_loss_1r": ex["stop_loss_1r"],
            "order_id": ex["order_id"], "thesis": _tr(ex["thesis"])[:220], "thought": _tr(ex["thought"])[:160],
            "detail": _tr(f"{'买入' if is_buy else '卖出'}成交 {ex['qty']}股 @ {ex['price']:.2f}{sl_txt}{pnl_txt}")[:200],
            "reason": ex["reason"], "discipline_flags": ex["discipline_flags"],
        })

    for ev in camp_evs:
        et = str(ev.get("event_type") or "").upper()
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        td, tm = d8(ev.get("trade_date") or ev.get("ts")), hms(ev.get("sim_time") or ev.get("ts"))
        sk, code, thought = f"{td} {tm}", str(pl.get("ts_code") or "").upper(), _tr(pl.get("thought") or "")
        if et == "ORDER_FILL":
            ex_o = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
            if (td, code, str(pl.get("side") or ex_o.get("side") or "").upper(), int(ex_o.get("qty") or 0)) in exec_sigs:
                continue
        if et == "ORDER_SUBMIT":
            kind = str(pl.get("kind") or "")
            if kind == "cond_order_add":
                co = pl.get("cond_order") if isinstance(pl.get("cond_order"), dict) else {}
                cc = str(co.get("ts_code") or code).upper()
                counters["cond_stop_added"] += 1
                raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 3, "category": "stop_loss", "is_trade": False, "is_ledger": True, "tone": "warn", "kind": "挂保护条件单", "ts_code": cc, "stock_name": name_of(cc, stock_names), "side": str(co.get("side") or "SELL").upper(), "price": sf(co.get("trigger_price")), "qty": int(co.get("qty") or 0), "stop_loss_1r": sf(co.get("trigger_price")), "detail": _tr(f"挂出 {co.get('type') or 'stop_loss'} 条件单，触发价 {co.get('trigger_price') or '自动'}"), "thought": thought, "thesis": ""})
                continue
            if kind == "cond_order_cancel":
                cc_key = str(pl.get("cond_id") or f"{td}:{tm}:{code}")
                if not pl.get("replaced_by_active_protection") and str(pl.get("cond_type") or "stop_loss") in _DISC._PROTECTIVE_COND_TYPES and cc_key not in cond_cancel_seen:
                    cond_cancel_seen.add(cc_key)
                    counters["cond_stop_cancelled"] += 1
                cc = str(pl.get("ts_code") or code).upper()
                raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 3, "category": "stop_loss", "is_trade": False, "is_ledger": True, "tone": "warn", "kind": "撤保护条件单", "ts_code": cc, "stock_name": name_of(cc, stock_names), "price": sf(pl.get("trigger_price")), "detail": _tr(f"撤销条件单 {pl.get('cond_type') or ''}（{'有替代保护' if pl.get('replaced_by_active_protection') else '无替代保护'}）"), "thought": thought, "thesis": ""})
                continue
            if kind == "order_cancel":
                oid = str(pl.get("order_id") or "")
                # 同一 order_id 重复上报撤单只计一次（无 order_id 时保留原行为）
                if oid:
                    if oid in cancel_seen:
                        continue
                    cancel_seen.add(oid)
                counters["cancel_count"] += 1
                om = order_meta.get(oid) or {}
                cc = str(pl.get("ts_code") or om.get("ts_code") or "").upper()
                raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 3, "category": "cancel", "is_trade": False, "is_ledger": True, "tone": "dim", "kind": "撤回挂单", "ts_code": cc, "stock_name": name_of(cc, stock_names), "side": str(pl.get("side") or om.get("side") or "").upper(), "price": sf(pl.get("price")), "qty": int(pl.get("qty") or 0), "order_id": oid, "detail": _tr(pl.get("reason") or f"撤回挂单 {oid}")[:180], "thought": thought, "thesis": ""})
                continue
            st_u = str(pl.get("status") or "").upper()
            if st_u in ("FILLED", "PARTIAL") and exec_sigs:
                continue
            side = str(pl.get("side") or "").upper()
            raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 1, "category": "cancel" if st_u in ("PENDING", "REJECTED") else ("buy" if side == "BUY" else "sell"), "is_trade": False, "is_ledger": True, "tone": "warn" if st_u == "REJECTED" else ("up" if side == "BUY" else "down"), "kind": f"{'买入' if side == 'BUY' else '卖出'}委托({st_u or '提交'})", "ts_code": code, "stock_name": name_of(code, stock_names), "side": side, "price": sf(pl.get("price")), "qty": int(pl.get("qty") or 0), "stop_loss_1r": sf(pl.get("stop_loss_1r")), "detail": _tr(pl.get("thesis") or "")[:180], "thought": thought, "thesis": _tr(pl.get("thesis") or "")[:200]})
            continue
        if et == "COND_TRIGGER":
            counters["cond_stop_triggered"] += 1
            raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 2, "category": "stop_loss", "is_trade": False, "is_ledger": True, "tone": "warn", "kind": "条件单触发", "ts_code": code, "stock_name": name_of(code, stock_names), "price": sf(pl.get("price")), "qty": int(pl.get("qty") or 0), "detail": _tr(pl.get("detail") or "条件止损/止盈单触发")[:180], "thought": thought, "thesis": ""})
            continue
        if et == "PLAN_BREACH":
            btype = str(pl.get("breach_type") or "").strip().lower()
            if btype == "cond_stop_cancelled":
                cc_key = str(pl.get("cond_id") or f"{td}:{tm}:{code}")
                if cc_key not in cond_cancel_seen:
                    cond_cancel_seen.add(cc_key)
                    counters["cond_stop_cancelled"] += 1
            elif btype == "force_override":
                fcodes = [f for f in (pl.get("flag_codes") or []) if f in _DISC._VIOLATION_FLAGS]
                if fcodes or not pl.get("flag_codes"):
                    counters["force_override_events"] += 1
                else:
                    continue
            else:
                counters["breach_count"] += 1
            raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 2, "category": "stop_loss", "is_trade": False, "is_ledger": True, "tone": "warn", "kind": "纪律越线", "ts_code": code, "stock_name": name_of(code, stock_names), "detail": _tr(pl.get("override_reason") or pl.get("breach_type") or "越过1R/风控红线")[:180], "thought": thought, "thesis": ""})
            continue
        if et in ("ORDER_PASS", "CANDIDATE_REJECT"):
            is_pass = et == "ORDER_PASS"
            raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 4, "category": "pass" if is_pass else "reject", "is_trade": False, "is_ledger": False, "tone": "dim" if is_pass else "warn", "kind": "空仓观望" if is_pass else "淘汰备选", "ts_code": code, "stock_name": name_of(code, stock_names), "detail": _tr(pl.get("reason") or ("守纪观望" if is_pass else ""))[:180], "thought": thought, "thesis": ""})
            continue
        tool = str(pl.get("tool") or "")
        is_mile = tool in ("replay_start", "replay_jump_anomaly", "replay_reveal", "replay_next_day", "replay_stop")
        if not is_mile and not thought and tool not in ("get_stock_brief", "compare_stocks"):
            continue
        fmt = _CAMP._format_timeline_row(ev, stock_names)
        raw_items.append({"trade_date": td, "sim_time": tm, "sort_key": sk, "prio": 5, "category": "milestone" if is_mile else "scan", "is_trade": False, "is_ledger": False, "tone": "accent" if is_mile else "dim", "kind": fmt.get("kind") or "推演", "ts_code": code, "stock_name": name_of(code, stock_names), "detail": _tr(fmt.get("detail") or "")[:180], "thought": thought, "thesis": ""})

    raw_items.sort(key=lambda r: (r["sort_key"], r["prio"]))
    pos_book: dict[str, dict[str, Any]] = {}
    timeline, trades = [], []
    for idx, item in enumerate(raw_items):
        if item.get("is_trade") and item.get("ts_code") and int(item.get("qty") or 0) > 0:
            c, q, px = item["ts_code"], int(item["qty"]), float(item.get("price") or 0.0)
            if item.get("side") == "BUY":
                prev = pos_book.get(c)
                if prev:
                    nq = prev["qty"] + q
                    prev["avg_cost"] = round((prev["avg_cost"] * prev["qty"] + px * q) / nq, 3) if nq > 0 else px
                    prev["qty"] = nq
                else:
                    pos_book[c] = {"ts_code": c, "name": item.get("stock_name") or c, "qty": q, "avg_cost": round(px, 3), "stop_loss_1r": item.get("stop_loss_1r")}
            elif item.get("side") == "SELL" and c in pos_book:
                pos_book[c]["qty"] -= q
                if pos_book[c]["qty"] <= 0:
                    pos_book.pop(c, None)
        eq_i = _nearest_eq_idx(eq_pts, item["sort_key"])
        eq_obj = eq_pts[eq_i] if (0 <= eq_i < len(eq_pts)) else None
        row = {**item, "idx": idx, "at": f"{fmt_d8(item['trade_date'])} {item['sim_time'][:5]}".strip(), "equity_idx": eq_i, "equity": eq_obj["equity"] if eq_obj else None, "return_pct": eq_obj["return_pct"] if eq_obj else None, "positions_snapshot": [dict(v) for v in pos_book.values()]}
        row.pop("prio", None)
        timeline.append(row)
        if row.get("is_ledger"):
            trades.append(row)
    return timeline, trades, counters
