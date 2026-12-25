# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/pick_alpha.py · 只读账本透视、4 幕侦查直播、反事实 Pick Alpha 与 4 态情绪派生。"""
from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.shared.arena_qfq import load_qfq_bars_from_track_pool, qfq_price_on_date

_MIN_BAR_CACHE: dict[tuple[str, str], tuple[float, list[tuple[str, float, float | None]]]] = {}
_MIN_BAR_LOCK = threading.Lock()
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_UNFILLED_STATUSES = frozenset({"PENDING", "NEEDS_CONFIRM", "REJECTED", "CANCELLED"})
_CANCEL_KINDS = frozenset({"cond_order_add", "cond_order_cancel", "order_cancel"})


def _safe_float(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_stock_names(ctx: Any) -> dict[str, str]:
    try:
        raw = ctx.json_read("stock_names")
        if isinstance(raw, dict):
            inner = raw.get("names") if isinstance(raw.get("names"), dict) else raw
            return {str(k): str(v) for k, v in inner.items() if isinstance(v, str)}
    except Exception:  # noqa: BLE001
        pass
    return {}


_INDEX_NAMES: dict[str, str] = {
    "000001.SH": "上证指数", "000016.SH": "上证50", "000300.SH": "沪深300",
    "000688.SH": "科创50", "000852.SH": "中证1000", "000905.SH": "中证500",
    "399001.SZ": "深证成指", "399006.SZ": "创业板指", "899050.BJ": "北证50",
    "880005.SH": "涨跌家数", "880006.SH": "涨跌停数", "880009.SH": "全A等权",
    "880823.SH": "微盘股指",
}


def stock_name_of(code: str, names: dict[str, str]) -> str:
    c = str(code or "").strip().upper()
    if not c:
        return ""
    if c in _INDEX_NAMES:
        return _INDEX_NAMES[c]
    if nm := names.get(c) or names.get(code):
        return nm
    # 防止 000001.SH / 000688.SH 等上交所指数误撞深市个股简称
    base, _, mkt = c.partition(".")
    if (mkt == "SH" and base.startswith(("000", "880", "930"))) or (mkt == "SZ" and base.startswith("399")):
        return c
    return names.get(base) or c


def read_sim_account(sim_uid: str, *, sim_base_dir: Path | None = None) -> dict[str, Any] | None:
    """只读 sim 隔离宇宙状态（data.outputs 声明 sim，sim 禁用或宇宙未建时返回 None）。"""
    uid = str(sim_uid or "").strip()
    if not uid:
        return None
    base = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    state_path = base / "universes" / uid / "state.json"
    if not state_path.is_file():
        return None
    try:
        st = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict):
        return None

    positions_out: list[dict[str, Any]] = []
    pos_mv = 0.0
    raw_pos = st.get("positions") if isinstance(st.get("positions"), dict) else {}
    for ts, p in raw_pos.items():
        if not isinstance(p, dict):
            continue
        qty = int(p.get("qty") or 0)
        if qty <= 0:
            continue
        avg_cost = _safe_float(p.get("avg_cost")) or 0.0
        last_px = _safe_float(p.get("last_price")) or avg_cost
        mv = round(qty * last_px, 2)
        pos_mv += mv
        avail = int(p.get("available_qty") if p.get("available_qty") is not None else qty)
        t1_locked = max(0, qty - avail)
        pnl_pct = round(((last_px / avg_cost) - 1.0) * 100.0, 2) if avg_cost > 0 else 0.0
        positions_out.append({
            "ts_code": str(p.get("ts_code") or ts),
            "name": str(p.get("name") or ts),
            "qty": qty,
            "available_qty": avail,
            "t1_locked_qty": t1_locked,
            "avg_cost": round(avg_cost, 3),
            "last_price": round(last_px, 3),
            "market_value": mv,
            "pnl_pct": pnl_pct,
            "stop_loss_1r": _safe_float(p.get("stop_loss_1r")),
        })

    init_cash = _safe_float(st.get("initial_cash")) or 500000.0
    cash = _safe_float(st.get("cash")) or 0.0
    equity = round(cash + pos_mv, 2)
    ret_pct = round(((equity / init_cash) - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    active_conds = [
        {
            "cond_id": c.get("cond_id") or c.get("id"),
            "ts_code": c.get("ts_code"),
            "type": c.get("type"),
            "side": c.get("side"),
            "trigger_price": c.get("trigger_price"),
        }
        for c in (st.get("cond_orders") or [])
        if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE"
    ]
    return {
        "uid": uid,
        "name": str(st.get("name") or uid),
        "initial_cash": round(init_cash, 2),
        "cash": round(cash, 2),
        "market_value": round(pos_mv, 2),
        "equity": equity,
        "return_pct": ret_pct,
        "realized_pnl": round(_safe_float(st.get("realized_pnl")) or 0.0, 2),
        "positions": positions_out,
        "active_cond_orders": active_conds[:10],
    }


def _extract_hhmm(ts_str: str, sim_time: str = "") -> str:
    for raw in (sim_time, str(ts_str or "")[11:16] if len(str(ts_str or "")) >= 16 else ""):
        if _HHMM_RE.match(cand := str(raw or "").strip()[:5]):
            return cand
    return ""


def _to_glb(ts_code: str, quotes_mod: Any) -> str:
    if quotes_mod is not None and callable(fn := getattr(quotes_mod, "normalize", None)):
        with contextlib.suppress(Exception):
            if g := fn(ts_code):
                return str(g)
    body, _, sfx = str(ts_code or "").strip().upper().partition(".")
    return f"{sfx.lower()}{body}" if (len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ")) else ""


def _parse_minute_bar_row(row: Any) -> tuple[str, float, float | None] | None:
    if isinstance(row, dict):
        t_raw = str(row.get("t") or row.get("time") or "")
        hhmm = (t_raw.split(" ", 1)[1] if " " in t_raw else t_raw[-5:])[:5]
        px = _safe_float(row.get("c") if row.get("c") is not None else (row.get("close") if row.get("close") is not None else row.get("price")))
        pc = _safe_float(row.get("pc") if row.get("pc") is not None else row.get("prev_close"))
    else:
        t_obj = getattr(row, "time", None)
        hhmm = t_obj.strftime("%H:%M") if hasattr(t_obj, "strftime") else str(getattr(row, "time_label", "") or "")[:5]
        px = _safe_float(getattr(row, "close", None) or getattr(row, "close_price", None) or getattr(row, "price", None))
        pc = _safe_float(getattr(row, "prev_close", None) or getattr(row, "pre_close", None))
    return (hhmm, px, pc if (pc is not None and pc > 0) else None) if (_HHMM_RE.match(hhmm) and px is not None and px > 0) else None


def _load_minute_bars_cached(quotes_mod: Any, ts_code: str, trade_date: str) -> list[tuple[str, float, float | None]]:
    td = re.sub(r"\D", "", str(trade_date or ""))[:8]
    if quotes_mod is None or not ts_code or len(td) != 8:
        return []
    today_d8, key, now_m = datetime.now().strftime("%Y%m%d"), (ts_code, td), time.monotonic()
    ttl = 60.0 if td == today_d8 else 600.0
    with _MIN_BAR_LOCK:
        if (hit := _MIN_BAR_CACHE.get(key)) is not None and (now_m - hit[0]) <= ttl:
            return hit[1]
    if not (glb := _to_glb(ts_code, quotes_mod)):
        return []
    raw_rows: list[Any] = []
    if td == today_d8 and callable(mb := getattr(quotes_mod, "minute_bars", None)):
        with contextlib.suppress(Exception):
            raw_rows = list(mb(glb, count=241) or [])
    if not raw_rows and callable(mbh := getattr(quotes_mod, "minute_bars_history", None)):
        with contextlib.suppress(Exception):
            raw_rows = list(mbh(glb, td) or [])
    parsed = sorted((p for r in raw_rows if (p := _parse_minute_bar_row(r)) is not None), key=lambda x: x[0])
    with _MIN_BAR_LOCK:
        if len(_MIN_BAR_CACHE) >= 256:
            _MIN_BAR_CACHE.clear()
        _MIN_BAR_CACHE[key] = (now_m, parsed)
    return parsed


def _load_daily_history(ctx: Any, codes: list[str]) -> dict[str, list[tuple[str, float]]]:
    qfq_map = load_qfq_bars_from_track_pool(ctx, codes)
    return {
        code: [(str(b["trade_date"]), float(b["close"])) for b in bars if (_safe_float(b.get("close")) or 0) > 0]
        for code, bars in qfq_map.items()
    }


def _norm_quote(rec: dict[str, Any]) -> dict[str, float | None] | None:
    px = _safe_float(rec.get("price") or rec.get("last"))
    if px is None or px <= 0:
        return None
    pre = _safe_float(rec.get("pre_close"))
    raw_pc = rec.get("pct") if rec.get("pct") is not None else rec.get("change_pct")
    pc = _safe_float(raw_pc)
    if pc is None and pre is not None and pre > 0:
        pc = ((px / pre) - 1.0) * 100.0
    return {"price": px, "pct_chg": round(pc, 2) if pc is not None else None, "pre_close": pre}


def _batch_live_quotes(ctx: Any, codes: list[str]) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {}
    quotes_mod = getattr(ctx, "quotes", None) if ctx is not None else None
    uniq = sorted({c for c in codes if c})
    if quotes_mod is None or not uniq:
        return out
    if callable(fn := getattr(quotes_mod, "live_quotes_map", None)):
        with contextlib.suppress(Exception):
            snap = fn(uniq, include_etf=True, allow_fetch=True, wait_s=0.25) or {}
            for ts in uniq:
                if isinstance(rec := snap.get(ts) if isinstance(snap, dict) else None, dict) and (nq := _norm_quote(rec)):
                    out[ts] = nq
    if callable(oq := getattr(quotes_mod, "order_quote", None)):
        for ts in uniq:
            if ts not in out:
                with contextlib.suppress(Exception):
                    if isinstance(q := oq(ts), dict) and (nq := _norm_quote(q)):
                        out[ts] = nq
    return out


def _daily_close_at(series: list[tuple[str, float]], td: str, *, strict_before: bool = False) -> float | None:
    chosen = None
    for d, cl in series:
        if not td or (d < td if strict_before else d <= td):
            chosen = cl
        else:
            break
    return chosen


def _resolve_decision_price(
    ts_code: str, trade_date: str, hhmm: str, *, history: dict[str, list[tuple[str, float]]], quotes_mod: Any,
) -> tuple[float | None, str]:
    series = history.get(ts_code) or []
    bars = _load_minute_bars_cached(quotes_mod, ts_code, trade_date) if hhmm else []
    if hhmm and hhmm < "09:25":
        if (bar_pc := next((pc for _, _, pc in bars if pc is not None and pc > 0), None)) is not None:
            return bar_pc, "pre_close"
        if (prev_cl := _daily_close_at(series, trade_date, strict_before=True)) is not None:
            return prev_cl, "pre_close"
        fb = _daily_close_at(series, trade_date) or (series[0][1] if series else None)
        return fb, "daily" if fb is not None else ""
    if hhmm and bars:
        if hhmm < "09:31":
            return bars[0][1], "intraday"
        chosen = bars[0][1]
        for b_hm, b_px, _ in bars:
            if b_hm <= hhmm:
                chosen = b_px
            else:
                break
        return chosen, "intraday"
    daily = _daily_close_at(series, trade_date) or (series[0][1] if series else None)
    return daily, "daily" if daily is not None else ""


def _resolve_prices(ctx: Any, code_dates: list[tuple[str, str]]) -> tuple[dict[tuple[str, str], float], dict[str, float]]:
    """从 track_pool.db 与 ctx.quotes 只读解析决策日基准价和最新现价。"""
    codes = sorted({c for c, _ in code_dates if c})
    if not codes:
        return {}, {}
    history = _load_daily_history(ctx, codes)
    base_map: dict[tuple[str, str], float] = {}
    latest_map: dict[str, float] = {}
    for ts, td in code_dates:
        if series := (history.get(ts) or []):
            base_map[(ts, td)] = _daily_close_at(series, td) or series[0][1]
            latest_map[ts] = series[-1][1]
    for ts, q in _batch_live_quotes(ctx, codes).items():
        if q.get("price"):
            latest_map[ts] = float(q["price"])
    return base_map, latest_map


def enrich_wake_rules(ctx: Any, rules: list[Any], stock_names: dict[str, str]) -> list[Any]:
    """为含标的的哨兵规则补齐简称、实时现价与涨跌幅（离线优雅回退日线）。"""
    codes = sorted({str(r.get("ts_code") or "").strip().upper() for r in rules if isinstance(r, dict) and r.get("ts_code")})
    quotes = _batch_live_quotes(ctx, codes)
    missing = [c for c in codes if c not in quotes or quotes[c].get("pct_chg") is None]
    for c, series in (_load_daily_history(ctx, missing) if missing else {}).items():
        if not series:
            continue
        last_cl, prev_cl = series[-1][1], (series[-2][1] if len(series) >= 2 else None)
        q = quotes.get(c) or {"price": last_cl, "pct_chg": None, "pre_close": prev_cl}
        q["price"] = q.get("price") or last_cl
        if q.get("pct_chg") is None and prev_cl and prev_cl > 0:
            q["pct_chg"] = round(((float(q["price"]) / prev_cl) - 1.0) * 100.0, 2)
        quotes[c] = q
    out: list[Any] = []
    for r in rules:
        if not isinstance(r, dict) or not r.get("ts_code"):
            out.append(r)
            continue
        code = str(r.get("ts_code") or "").strip().upper()
        q = quotes.get(code) or {}
        px, pc = q.get("price"), q.get("pct_chg")
        out.append({**r, "name": r.get("name") or stock_name_of(code, stock_names), "live_price": round(float(px), 3) if px is not None else None, "live_pct_chg": round(float(pc), 2) if pc is not None else None})
    return out


def _match_fill_price(fills: list[dict[str, Any]], ts_code: str, side: str, td: str, submit_ts: str) -> float | None:
    same_day = [f for f in fills if f["ts_code"] == ts_code and f["side"] == side and f["trade_date"] == td and not f.get("used")]
    if not same_day:
        return None
    picked = next((f for f in same_day if not submit_ts or f["ts"] >= submit_ts), same_day[0])
    picked["used"] = True
    return float(picked["price"])


def build_pick_alpha_homework(ctx: Any, events: list[dict[str, Any]], stock_names: dict[str, str]) -> dict[str, Any]:
    """计算实买/卖与观望决策 vs 同期淘汰备选股的反事实 Pick Alpha 对照作业本（仅统计 live_paper，隔离 dojo_run）。"""
    live_events = [ev for ev in events if str(ev.get("mode") or "live_paper") == "live_paper"]
    decisions: list[dict[str, Any]] = []
    all_codes: set[str] = set()
    fills: list[dict[str, Any]] = []

    for ev in live_events:
        if ev.get("event_type") == "ORDER_FILL":
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
            px, ts_c = _safe_float(ex.get("price") or ex.get("fill_price")), str(pl.get("ts_code") or "")
            if ts_c and px and px > 0:
                fills.append({"ts_code": ts_c, "side": str(pl.get("side") or "BUY").upper(), "trade_date": str(ev.get("trade_date") or ""), "ts": str(ev.get("ts") or ""), "price": px, "used": False})

    for idx, ev in enumerate(live_events):
        et, pl = str(ev.get("event_type") or ""), (ev.get("payload") if isinstance(ev.get("payload"), dict) else {})
        td, ev_ts, ev_sim_t = str(ev.get("trade_date") or ""), str(ev.get("ts") or ""), str(ev.get("sim_time") or "")
        if et == "ORDER_SUBMIT":
            side = str(pl.get("side") or "").upper()
            if pl.get("kind") in _CANCEL_KINDS or side not in ("BUY", "SELL"):
                continue
            chosen, order_status = str(pl.get("ts_code") or ""), str(pl.get("status") or "").upper()
            rej = [r for r in (pl.get("rejected_candidates") or []) if isinstance(r, dict) and r.get("ts_code")]
            all_codes.update(c for c in ([chosen] + [str(r["ts_code"]) for r in rej]) if c)
            fill_px, order_px = _match_fill_price(fills, chosen, side, td, ev_ts), _safe_float(pl.get("price"))
            exp_px, exp_src = (fill_px, "fill") if fill_px is not None else ((order_px, "order") if (order_status not in _UNFILLED_STATUSES and order_px and order_px > 0) else (None, ""))
            audit = pl.get("evidence_audit") if isinstance(pl.get("evidence_audit"), dict) else {}
            decisions.append({"decision_id": f"dec_{idx}_{td}", "ts": ev_ts, "sim_time": ev_sim_t, "trade_date": td, "action": side, "chosen_ts_code": chosen, "chosen_name": stock_name_of(chosen, stock_names), "explicit_price": exp_px, "explicit_src": exp_src, "order_status": order_status, "thought": str(pl.get("thought") or "").strip(), "thesis": str(pl.get("thesis") or ""), "stop_loss_1r": _safe_float(pl.get("stop_loss_1r")), "horizon": str(pl.get("horizon") or ""), "hallucinated": bool(audit.get("hallucinated")), "raw_rejected": rej})
        elif et == "ORDER_PASS":
            chosen = str(pl.get("ts_code") or "")
            rej = [r for r in (pl.get("rejected_candidates") or []) if isinstance(r, dict) and r.get("ts_code")]
            all_codes.update(c for c in ([chosen] + [str(r["ts_code"]) for r in rej]) if c)
            decisions.append({"decision_id": f"pass_{idx}_{td}", "ts": ev_ts, "sim_time": ev_sim_t, "trade_date": td, "action": "PASS", "chosen_ts_code": chosen, "chosen_name": stock_name_of(chosen, stock_names) if chosen else "空仓观望", "explicit_price": None, "explicit_src": "", "order_status": "", "thought": str(pl.get("thought") or "").strip(), "thesis": str(pl.get("reason") or ""), "stop_loss_1r": None, "horizon": "PASS", "hallucinated": False, "raw_rejected": rej})

    codes_sorted = sorted(all_codes)
    qfq_bars = load_qfq_bars_from_track_pool(ctx, codes_sorted)
    history = {
        code: [(str(b["trade_date"]), float(b["close"])) for b in bars if (_safe_float(b.get("close")) or 0) > 0]
        for code, bars in qfq_bars.items()
    }
    live_map = _batch_live_quotes(ctx, codes_sorted)
    quotes_mod = getattr(ctx, "quotes", None) if ctx is not None else None
    latest_map: dict[str, float] = {ts: series[-1][1] for ts, series in history.items() if series}
    latest_map.update({ts: float(q["price"]) for ts, q in live_map.items() if q.get("price")})

    def _to_qfq_base(code_s: str, td_s: str, px_v: float | None, src_s: str) -> float | None:
        if px_v is None or px_v <= 0 or src_s == "daily":
            return px_v
        return qfq_price_on_date(qfq_bars.get(code_s), td_s, px_v, decimals=4)

    items, alphas, win_cnt, hall_cnt = [], [], 0, 0
    for d in reversed(decisions[-25:]):
        td, hhmm, chosen = d["trade_date"], _extract_hhmm(d["ts"], d["sim_time"]), d["chosen_ts_code"]
        c_base_raw, c_src = (d["explicit_price"], d["explicit_src"]) if d["explicit_price"] is not None else (_resolve_decision_price(chosen, td, hhmm, history=history, quotes_mod=quotes_mod) if chosen else (None, ""))
        c_base = _to_qfq_base(chosen, td, c_base_raw, c_src) if chosen else c_base_raw
        c_last = latest_map.get(chosen) if chosen else None
        raw_ret = round(((c_last / c_base) - 1.0) * 100.0, 2) if (c_base and c_last and c_base > 0) else None
        c_ret, watch_ret = (raw_ret, None) if d["action"] in ("BUY", "SELL") else (0.0, raw_ret)

        rej_rows = []
        for r in d["raw_rejected"]:
            rc, r_exp = str(r["ts_code"]), _safe_float(r.get("price") or r.get("ref_price"))
            r_base_raw, r_src = (r_exp, "candidate") if (r_exp and r_exp > 0) else _resolve_decision_price(rc, td, hhmm, history=history, quotes_mod=quotes_mod)
            r_base = _to_qfq_base(rc, td, r_base_raw, r_src)
            r_last = latest_map.get(rc)
            r_ret = round(((r_last / r_base) - 1.0) * 100.0, 2) if (r_base and r_last and r_base > 0) else None
            alpha = round(c_ret - r_ret, 2) if (c_ret is not None and r_ret is not None) else None
            if alpha is not None:
                alphas.append(alpha)
                win_cnt += int(alpha > 0)
            rej_rows.append({"ts_code": rc, "name": stock_name_of(rc, stock_names), "reason": str(r.get("reason") or ""), "base_price": round(r_base, 3) if r_base else None, "base_price_source": r_src, "last_price": round(r_last, 3) if r_last else None, "ret_pct": r_ret, "pick_alpha_pct": alpha})

        hall_cnt += int(d["hallucinated"])
        items.append({"decision_id": d["decision_id"], "ts": d["ts"], "trade_date": td, "action": d["action"], "order_status": d["order_status"], "chosen_ts_code": chosen, "chosen_name": d["chosen_name"], "chosen_entry_price": round(c_base, 3) if c_base else None, "base_price_source": c_src, "chosen_last_price": round(c_last, 3) if c_last else None, "chosen_ret_pct": c_ret, "watch_ret_pct": watch_ret, "thought": d["thought"], "thesis": d["thesis"], "stop_loss_1r": d["stop_loss_1r"], "horizon": d["horizon"], "hallucinated": d["hallucinated"], "rejected": rej_rows})

    return {"items": items, "summary": {"total_decisions": len(items), "compared_pairs": len(alphas), "avg_pick_alpha_pct": round(sum(alphas) / len(alphas), 2) if alphas else None, "win_vs_rejected_count": win_cnt, "hallucinated_count": hall_cnt}}


def build_scout_funnel(
    events: list[dict[str, Any]],
    wake_inbox: list[dict[str, Any]],
    stock_names: dict[str, str],
) -> dict[str, Any]:
    """拼装简化 4 幕脑内侦查直播：哨兵破壁 → 狙击镜查票 → 淘汰盖章 → 落单/PASS 翻牌。"""
    stage1_wake: list[dict[str, Any]] = []
    stage2_scans: list[dict[str, Any]] = []
    stage3_rejects: list[dict[str, Any]] = []
    stage4_verdict: list[dict[str, Any]] = []

    for w in reversed(wake_inbox[-12:]):
        if str(w.get("mode") or "live_paper") == "replay_campaign":
            continue
        stage1_wake.append({
            "id": str(w.get("id") or ""),
            "ts": str(w.get("triggered_at") or w.get("ts") or ""),
            "rule_id": str(w.get("rule_id") or ""),
            "rule_type": str(w.get("rule_type") or ""),
            "ts_code": str(w.get("ts_code") or ""),
            "name": stock_name_of(str(w.get("ts_code") or ""), stock_names),
            "summary": str(w.get("summary") or ""),
            "read": bool(w.get("read")),
            "wake_prompt": str(w.get("wake_prompt") or ""),
        })

    live_events = [ev for ev in events if str(ev.get("mode") or "live_paper") == "live_paper"]
    seen_scans: set[tuple[str, str]] = set()
    for ev in reversed(live_events[-100:]):
        et = str(ev.get("event_type") or "")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        ts_str = str(ev.get("ts") or "")
        if et == "TOOL_SCAN":
            tool = str(pl.get("tool") or "")
            codes = pl.get("ts_codes") if isinstance(pl.get("ts_codes"), list) else ([pl.get("ts_code")] if pl.get("ts_code") else [])
            for c in codes:
                cs = str(c or "").strip()
                if cs and (cs, tool) not in seen_scans and len(stage2_scans) < 12:
                    seen_scans.add((cs, tool))
                    stage2_scans.append({"ts": ts_str, "tool": tool, "ts_code": cs, "name": stock_name_of(cs, stock_names), "fresh": pl.get("fresh")})
        elif et == "CANDIDATE_REJECT" and len(stage3_rejects) < 12:
            rc = str(pl.get("ts_code") or "")
            cc = str(pl.get("chosen_ts_code") or "")
            stage3_rejects.append({
                "ts": ts_str,
                "ts_code": rc,
                "name": stock_name_of(rc, stock_names),
                "reason": str(pl.get("reason") or ""),
                "chosen_ts_code": cc,
                "chosen_name": stock_name_of(cc, stock_names) if cc else "",
            })
        elif et in ("ORDER_SUBMIT", "ORDER_PASS") and len(stage4_verdict) < 12:
            if pl.get("kind") in ("cond_order_add", "cond_order_cancel", "order_cancel"):
                continue
            code = str(pl.get("ts_code") or "")
            audit = pl.get("evidence_audit") if isinstance(pl.get("evidence_audit"), dict) else {}
            stage4_verdict.append({
                "ts": ts_str,
                "event_type": et,
                "side": str(pl.get("side") or ("PASS" if et == "ORDER_PASS" else "")),
                "ts_code": code,
                "name": stock_name_of(code, stock_names) if code else "空仓观望",
                "status": str(pl.get("status") or ("PASS" if et == "ORDER_PASS" else "")),
                "stop_loss_1r": _safe_float(pl.get("stop_loss_1r")),
                "thesis": str(pl.get("thesis") or pl.get("reason") or ""),
                "hallucinated": bool(audit.get("hallucinated")),
            })

    return {
        "stage1_wake": stage1_wake,
        "stage2_scans": stage2_scans,
        "stage3_rejects": stage3_rejects,
        "stage4_verdict": stage4_verdict,
    }


def derive_pet_mood(
    seat: dict[str, Any] | None,
    soul: dict[str, Any] | None,
    account: dict[str, Any] | None,
    hw_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    """派生 4 态情绪（CALM/HYPED/TILTED/SLEEPY）与毒舌收盘日记。"""
    if not isinstance(seat, dict):
        return {"state": "CALM", "emoji": "🐾", "label": "待招募", "diary": "竞技场虚位以待，点击「招募新席位」迎入你的第一只外部 Agent。"}
    status = str(seat.get("status") or "PENDING_CHECKIN")
    ap = seat.get("ap") if isinstance(seat.get("ap"), dict) else {}
    rem_ap = int(ap.get("remaining") or 0)
    ret_pct = _safe_float((account or {}).get("return_pct")) or 0.0
    hw = hw_summary if isinstance(hw_summary, dict) else {}
    hall_cnt = int(hw.get("hallucinated_count") or 0)
    avg_alpha = _safe_float(hw.get("avg_pick_alpha_pct"))
    custom_diary = str(((soul or {}).get("mood") or {}).get("diary") or "").strip()

    if status == "SLEEPING" or rem_ap <= 0:
        return {"state": "SLEEPY", "emoji": "💤", "label": "省电打盹", "diary": custom_diary or "今日精力 AP 已耗尽，乖乖趴窝，止损全权交给本地条件单护盘。"}
    if hall_cnt > 0 or ret_pct <= -3.0 or (avg_alpha is not None and avg_alpha <= -2.0):
        return {"state": "TILTED", "emoji": "😤", "label": "上头警戒", "diary": custom_diary or f"今天选股有点飘（幻觉标记 {hall_cnt} 次 / 权益 {ret_pct:+.2f}%），主人快赏一记木鱼冷静下！"}
    if ret_pct >= 2.0 or (avg_alpha is not None and avg_alpha >= 1.5):
        return {"state": "HYPED", "emoji": "🔥", "label": "顺风带感", "diary": custom_diary or f"手热脚顺（权益 {ret_pct:+.2f}%），淘汰股被甩在身后，请求主人赏两条小鱼干！"}
    return {"state": "CALM", "emoji": "🎯", "label": "冷静蹲草", "diary": custom_diary or "草丛架狙中，不见兔子不撒鹰，严守 1R 止损与白盒纪律。"}
