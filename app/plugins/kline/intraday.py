# -*- coding: utf-8 -*-
"""kline 分时模块：单日/多日分时、分时均价与集合竞价（plugin 与 root 路径共用同一实现）。"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C, _GB = (load_sibling_module(__file__, __package__ or "", "kline", n) for n in ("common", "global_bars"))
_disk_read, _disk_write, INTRADAY_MULTI_MAX_DAYS = _C._disk_read, _C._disk_write, _C.INTRADAY_MULTI_MAX_DAYS
_AUCTION_MEMO: Dict[Tuple[int, str, str], Tuple[float, float, Any, List[Dict[str, Any]]]] = {}
_AUCTION_MEMO_LOCK, _AUCTION_MEMO_MAX, _AUCTION_TTL_LIVE_S, _AUCTION_TTL_IMMUTABLE_S = threading.Lock(), 256, 3.0, 43200.0
_PLUGIN_NOTICE = "分时价未复权；时间轴固定 241 位（13:00 无根）；09:30 首根为开盘价、成交计 0"

def _session(slots: List[str]) -> Dict[str, Any]:
    return _C._session_obj(slots, fixed=True)
def _bars_from_raw(items: Any) -> List[Dict[str, Any]]:
    return [b for b in (_C._bar_dict(it, True) for it in (items or ())) if b is not None]
def _bar_t(bar: Any, fmt: str) -> str:
    return t.strftime(fmt) if hasattr(t := getattr(bar, "time", None), "strftime") else ""
def _avg_price(cum_amt: float, cum_vol: float, cum_pv: float, close: Any) -> Optional[float]:
    c = _C._f(close)
    if cum_vol is None or cum_vol <= 0:
        return c
    ratio = cum_amt / cum_vol
    return ratio if (c is None or c <= 0 or c * 0.5 <= ratio <= c * 2.0) else ((cum_pv / cum_vol) if cum_pv > 0 else c)

def _intraday_prev_close(ctx: Any, glb: str) -> Optional[float]:
    if not (rows := _C._safe_call(getattr(ctx, "quotes", None), "daily_bars", glb, 8)):
        return None
    last_day = _bar_t(rows[-1], "%Y%m%d")
    prior = next((b for b in reversed(rows) if last_day and (d := _bar_t(b, "%Y%m%d")) and d < last_day), rows[-1])
    return _C._r(getattr(prior, "close", None), 3)

def _daily_closes(ctx: Any, glb: str, count: int = 30) -> List[Tuple[str, float]]:
    rows = _C._safe_call(_C._qs(ctx), "daily_bars", glb, max(2, int(count)), None) or ()
    return sorted((t.strftime("%Y%m%d"), c) for it in rows if hasattr(t := getattr(it, "time", None), "strftime") and (c := _C._f(getattr(it, "close", None))) is not None)

def _prev_close_before(ctx: Any, glb: str, day8: str) -> Optional[float]:
    for n in (30, 800):
        rows = _daily_closes(ctx, glb, n)
        if (hit := next((round(c, 3) for d, c in reversed(rows) if d < day8), None)) is not None:
            return hit
        if rows and min(r[0] for r in rows) < day8:
            break
    return None

def _minute_days(ctx: Any, glb: str, days: int) -> Dict[str, List[Any]]:
    try:
        return _C._qs(ctx).minute_bars_days(glb, max(1, min(INTRADAY_MULTI_MAX_DAYS, int(days))))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        return {}

def _raw_bars_to_points(bars: Any, slots: List[str]) -> List[Dict[str, Any]]:
    idx = {hhmm: i for i, hhmm in enumerate(slots)}
    idx.setdefault("13:00", idx.get("13:01", 121))
    bars_seq = list(bars or ())
    has_1301 = any(_bar_t(b, "%H:%M") == "13:01" for b in bars_seq)
    points, seen, cum_vol, cum_amt, cum_pv = [], set(), 0.0, 0.0, 0.0
    for b in bars_seq:
        hhmm = _bar_t(b, "%H:%M")
        if (hhmm == "13:00" and has_1301) or (i := idx.get(hhmm)) is None or i in seen or (close := _C._f(getattr(b, "close", None))) is None:
            continue
        seen.add(i)
        if i == 0:
            val = o if (o := _C._f(getattr(b, "open", None))) is not None else close
            points.append({"t": slots[0], "close": val, "avg": val, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
            continue
        vol = (vl * 100.0) if (vl := _C._f(getattr(b, "volume_lots", None))) is not None else 0.0
        amt = _C._f(getattr(b, "amount", None)) or 0.0
        cum_vol, cum_amt, cum_pv = cum_vol + vol, cum_amt + amt, cum_pv + close * vol
        points.append({"t": slots[i], "close": round(close, 3), "avg": round(_avg_price(cum_amt, cum_vol, cum_pv, close), 3), "volume": round(vol, 1), "amount": round(amt, 1), "cum_volume": round(cum_vol, 1)})
    if points and points[0]["t"] != slots[0] and bars_seq and (o := _C._f(getattr(bars_seq[0], "open", None))) is not None:
        points.insert(0, {"t": slots[0], "close": o, "avg": o, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
    return points

def _intraday_points(bars: List[Dict[str, Any]], slots: List[str], prev_close: Optional[float]) -> Tuple[Optional[float], List[Dict[str, Any]]]:
    by_hhmm = {h: b for b in (bars or ()) if _C.SESSION_START <= (h := _C._hhmm_t(b.get("t"))) <= _C.SESSION_END}
    cum_amt = cum_vol = cum_pv = 0.0
    points, last_avg = [], None
    for hhmm in slots:
        if (b := by_hhmm.get(hhmm)) is None or (c0 := _C._f(b.get("c"))) is None:
            continue
        amount, volume = _C._f(b.get("amount")) or 0.0, _C._f(b.get("v")) or 0.0
        cum_amt, cum_vol, cum_pv = cum_amt + amount, cum_vol + volume, cum_pv + c0 * volume
        if cum_vol > 0:
            last_avg = _avg_price(cum_amt, cum_vol, cum_pv, c0)
        points.append({"t": hhmm, "open": _C._r(b.get("o"), 3), "high": _C._r(b.get("h"), 3), "low": _C._r(b.get("l"), 3), "close": round(c0, 3), "avg": _C._r(last_avg, 3), "volume": round(volume, 2), "amount": round(amount, 2), "cum_volume": round(cum_vol, 2)})
    if points and points[0]["t"] == "09:31" and (o := _C._f((by_hhmm.get("09:31") or {}).get("o"))) is not None and o > 0:
        r0 = round(o, 3)
        points.insert(0, {"t": _C.SESSION_START, "open": r0, "high": r0, "low": r0, "close": r0, "avg": r0, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
    return prev_close, points

def _parse_hhmm(val: Any) -> int:
    if isinstance(val, datetime):
        return val.hour * 100 + val.minute
    d = "".join(ch for ch in str(val or "") if ch.isdigit())
    return int(d[:2]) * 100 + int(d[2:4]) if len(d) >= 4 else 1500

def _sim_intraday_pack(ctx: Any, code: str) -> Tuple[List[Dict[str, Any]], Optional[float], str, List[Dict[str, Any]]]:
    if not isinstance(pack := _C._sim_kline_intraday_bar(ctx, code), dict):
        return [], None, "", []
    as_of8, raw_auc, raw_bars = _C._d8(pack.get("as_of_date")), pack.get("auction"), pack.get("intraday_bars")
    auction = [dict(a) for a in raw_auc if isinstance(a, dict)] if isinstance(raw_auc, list) else []
    if not isinstance(raw_bars, list) or not raw_bars:
        return [], _C._f(pack.get("prev_close")), as_of8, auction
    out: List[Dict[str, Any]] = []
    for it in raw_bars:
        if not isinstance(it, dict):
            continue
        d8, t_raw = _C._d8(it.get("trade_date") or as_of8), str(it.get("time") or it.get("t") or "")
        hhmm = (t_raw[-5:] if len(t_raw) >= 5 else t_raw) if ":" in t_raw else ""
        if not hhmm and it.get("hhmm") is not None:
            try:
                hhmm = "%02d:%02d" % divmod(int(it["hhmm"]), 100)
            except (TypeError, ValueError):
                continue
        if hhmm and (bar := _C._ohlcv(it, f"{d8} {hhmm}" if d8 else hhmm)) is not None:
            out.append(bar)
    return out, _C._f(pack.get("prev_close")), as_of8, auction

def _auction(ctx: Any, glb: str, date8: str, *, refresh: bool = False) -> List[Dict[str, Any]]:
    if _C._is_sim_replay(ctx) or len(date8) != 8:
        return []
    q = _C._qs(ctx)
    key = (id(q), glb, date8)
    if not refresh and (hit := _C._ttl_get(_AUCTION_MEMO, _AUCTION_MEMO_LOCK, key, None, q, deepcopy=False)) is not None:
        return [dict(x) for x in hit]
    out: List[Dict[str, Any]] = []
    for pt in (getattr(q.call("auctions.series", glb, _C._d8_dash(date8)), "points", None) or ()):
        tl = str(getattr(pt, "time_label", "") or "")
        hhmm, price = (tl[:5] if len(tl) >= 5 else ""), float(getattr(pt, "price", 0) or 0)
        if not (_C.AUCTION_START <= hhmm <= _C.AUCTION_END) or price <= 0:
            continue
        matched, ud_raw = float(getattr(pt, "matched_volume", 0) or 0), getattr(pt, "unmatched_direction_raw", None)
        try:
            ud = None if ud_raw is None else int(ud_raw)
        except (TypeError, ValueError):
            ud = None
        out.append({"t": f"{date8} {tl}" if len(tl) >= 8 else hhmm, "price": round(price, 3), "volume": round(matched, 2), "matched": round(matched, 2), "amount": round(price * matched, 2), "unmatched": _C._r(getattr(pt, "unmatched_volume", None), 2), "un_dir": ud})
    now_dt = datetime.now()
    is_live = date8 == now_dt.strftime("%Y%m%d") and (now_dt.hour * 100 + now_dt.minute) < 927
    if not (is_live and not out):
        _C._ttl_put(_AUCTION_MEMO, _AUCTION_MEMO_LOCK, _AUCTION_MEMO_MAX, key, None, q, [dict(x) for x in out], _AUCTION_TTL_LIVE_S if is_live else _AUCTION_TTL_IMMUTABLE_S, deepcopy=False)
    return out

def build_intraday_plugin(ctx: Any, ts_code: str, cache_ver: int = 2) -> Dict[str, Any]:
    slots = _C._slots()
    session = _session(slots)
    if str(ts_code or "").strip().lower() in ("", "null", "undefined", "none"):
        return {"code": None, "ok": False, "reason": "empty_code", "session": session, "points": [], "count": 0, "source": "none"}
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday(ctx, ts_code, date=None, plugin_mode=True)
    q = _C._qs(ctx)
    if not (glb := q.normalize(ts_code)):
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))
    postclose, cache_d8 = _C._is_postclose(ctx), _C._cache_date8(ctx)
    cache_name = f"intraday_{glb}_{cache_d8}" if postclose else ""
    if (cached := _disk_read(ctx, cache_name, cache_ver, cache_d8)) and cached.get("ok") and cached.get("date") == cache_d8:
        return cached
    if _C._is_sim_replay(ctx):
        sim_bars, sim_pc, sim_d8, sim_auc = _sim_intraday_pack(ctx, _C._to_ts(ctx, ts_code) or ts_code)
        sim_now = _C._sim_now(ctx)
        sim_hm = _parse_hhmm(sim_now)
        if sim_bars or sim_auc or sim_hm < 930:
            pc, pts_root = _intraday_points(sim_bars, slots, sim_pc)
            pts_pl = [{k: p[k] for k in ("t", "close", "avg", "volume", "amount", "cum_volume")} for p in pts_root]
            last = pts_pl[-1]["close"] if pts_pl else (_C._f(sim_auc[-1].get("price")) if sim_auc else None)
            pre_wait = bool(not pts_pl and not sim_auc and sim_hm < 930 and pc and pc > 0)
            eff_last = last if last is not None else (_C._r(pc, 3) if pre_wait else None)
            eff_pct = round((last / pc - 1) * 100, 4) if (last is not None and pc) else (0.0 if pre_wait else None)
            return {"code": ts_code, "ok": True, "date": sim_d8 or sim_now.strftime("%Y%m%d"), "adj": "raw", "vol_unit": "股", "session": session, "auction": sim_auc, "points": pts_pl, "count": len(pts_pl), "pre_close": _C._r(pc, 3), "last": eff_last, "pct": eff_pct, "pre_open_pending": pre_wait, "source": "sim:intraday", "notice": _PLUGIN_NOTICE}
    if not (bars := q.minute_bars(glb, 241)):
        return {"code": ts_code, "ok": False, "reason": "eltdx 分钟线不可用", "session": session, "points": [], "count": 0, "source": "eltdx:1m"}
    points = _raw_bars_to_points(bars, slots)
    pre_close, last = _intraday_prev_close(ctx, glb), (points[-1]["close"] if points else None)
    payload = {"code": ts_code, "ok": True, "date": _bar_t(bars[-1], "%Y%m%d") or None, "adj": "raw", "vol_unit": "股", "session": session, "points": points, "count": len(points), "pre_close": pre_close, "last": last, "pct": round((last / pre_close - 1) * 100, 4) if (last is not None and pre_close) else None, "source": "eltdx:1m", "notice": _PLUGIN_NOTICE}
    if postclose and points and payload.get("date") == cache_d8:
        _disk_write(ctx, cache_name, cache_ver, cache_d8, payload)
    return payload

def build_intraday_root_core(ctx: Any, ts_code: str, date: Optional[str], today8: str, *, refresh: bool = False) -> Tuple[Dict[str, Any], str, bool, List[Dict[str, Any]]]:
    if _GB.is_global_kline_code(ctx, ts_code):
        payload = _GB.build_global_intraday(ctx, ts_code, date=date, plugin_mode=False, refresh=refresh)
        return payload, str(payload.get("date") or today8), bool(payload.get("date_fallback")), list(payload.get("points") or [])
    code, slots = _C._req_ts(ctx, ts_code), _C._slots()
    glb, session, want = _C._glb(ctx, code), _session(slots), (_C._opt_d8(date, "date") or "")

    def _pack(resolved: str, source: str, pc: Optional[float], auc: List[Dict[str, Any]], pts: List[Dict[str, Any]], stale: bool, fb: bool, **extra: Any) -> Dict[str, Any]:
        return {"version": "intraday-" + _C.INTRADAY_VERSION, "code": code, "date": resolved, "adj": "front", "stale": stale, "vol_unit": "股", "source": source, "prev_close": _C._r(pc, 3), "session": session, "auction": auc, "points": pts, "count": len(pts), "date_fallback": fb, **extra}

    if _C._is_sim_replay(ctx):
        if want and want > today8:
            return _pack(want, "none", None, [], [], True, False, sim_sealed=True, reason="回放态未来日期分时已封存"), want, False, []
        if not want or want == today8:
            sim_bars, sim_pc, sim_d8, sim_auc = _sim_intraday_pack(ctx, code)
            sim_hm = _parse_hhmm(_C._sim_now(ctx))
            if sim_bars or sim_auc or sim_hm < 930:
                resolved = sim_d8 or today8
                pc, pts = _intraday_points(sim_bars, slots, sim_pc)
                pre_wait = bool(not pts and not sim_auc and sim_hm < 930 and pc and pc > 0)
                extra = {"pre_open_pending": True, "reason": "盘前待开盘（昨收基准已就绪，推进至竞价/开盘后自动绘线）"} if pre_wait else ({"reason": "盘前尚无集合竞价或分时数据"} if (not pts and not sim_auc) else {})
                return _pack(resolved, "sim:intraday", pc, sim_auc, pts, not pts and not sim_auc and not pre_wait, False, **extra), resolved, False, pts

    days, bars, recent_want = {}, [], True
    if not want:
        if bars_m := _bars_from_raw(_C._safe_call(_C._qs(ctx), "minute_bars", glb, 241)):
            resolved = max(str(b["t"])[:8] for b in bars_m)
            bars, fallback = [b for b in bars_m if str(b["t"])[:8] == resolved], (resolved != today8)
        else:
            days = _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS)
            resolved = max(days) if days else today8
            fallback, bars = bool(days and resolved != today8), _bars_from_raw(days.get(resolved))
    else:
        resolved, fallback = want, False
        try:
            recent_want = (datetime.strptime(today8, "%Y%m%d") - datetime.strptime(want, "%Y%m%d")).days <= 30
        except ValueError:
            recent_want = True
        if recent_want or not callable(getattr(_C._qs(ctx), "minute_bars_history", None)):
            days = _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS)
            bars = _bars_from_raw(days.get(resolved))
        else:
            bars = list(_C._safe_call(_C._qs(ctx), "minute_bars_history", glb, resolved) or [])
    if not bars and want and recent_want:
        bars = list(_C._safe_call(_C._qs(ctx), "minute_bars_history", glb, resolved) or [])

    bar_pc = next((pc for b in bars if (pc := _C._f(b.get("pc"))) is not None and pc > 0), None)
    prev_close = round(bar_pc, 3) if bar_pc is not None else _prev_close_before(ctx, glb, resolved)
    _, points = _intraday_points(bars, slots, prev_close)
    auction = [] if (want and resolved < today8 and not bars) else _auction(ctx, glb, resolved, refresh=refresh)
    extra = {} if (points or auction) else {"reason": f"{_C._d8_dash(resolved)} 暂无历史分时数据（eltdx 服务器未收录该日分钟数据，或当日停牌/非交易日）" if (want and resolved < today8) else "行情源暂无分时数据（可能休市、停牌或连接超时）"}
    return _pack(resolved, "eltdx" if bars else "none", prev_close, auction, points, (not bars) if want else (not bars and not days), bool(fallback), **extra), resolved, bool(fallback), points

def build_intraday_multi_plugin(ctx: Any, ts_code: str, days: int = 5) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday_multi(ctx, ts_code, days=days, plugin_mode=True)
    q = _C._qs(ctx)
    if not (glb := q.normalize(ts_code)):
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))
    days, postclose, cache_d8 = max(1, min(INTRADAY_MULTI_MAX_DAYS, int(days))), _C._is_postclose(ctx), _C._cache_date8(ctx)
    cache_name = f"intraday_multi_{glb}_{days}_{cache_d8}" if postclose else ""
    if (cached := _disk_read(ctx, cache_name, 1, cache_d8)) and cached.get("ok") and cached.get("days") and cached.get("end") == cache_d8:
        return cached
    slots, session = _C._slots(), _session(_C._slots())
    if not (grouped := q.minute_bars_days(glb, days)):
        return {"code": ts_code, "ok": False, "reason": "eltdx 分钟线不可用", "session": session, "days": [], "count": 0, "vol_unit": "股", "adj": "front", "source": "eltdx:1m"}
    closes = {t.strftime("%Y%m%d"): c for b in q.daily_bars(glb, days + 12) if hasattr(t := getattr(b, "time", None), "strftime") and (c := _C._f(getattr(b, "close", None))) is not None}
    ordered_days, out_days = sorted(closes), []
    for day in sorted(grouped):
        bars = grouped[day]
        pts = _raw_bars_to_points(bars, slots)
        pc = _C._f(getattr(bars[0], "prev_close", None)) if bars else None
        if pc is None and (prev := [d for d in ordered_days if d < day]):
            pc = closes[prev[-1]]
        out_days.append({"date": day, "prev_close": round(pc, 3) if pc else None, "points": pts, "count": len(pts)})
    payload = {"code": ts_code, "ok": True, "start": out_days[0]["date"] if out_days else None, "end": out_days[-1]["date"] if out_days else None, "days": out_days, "count": sum(d["count"] for d in out_days), "session": session, "vol_unit": "股", "adj": "front", "source": "eltdx:1m", "notice": "多日分时统一用不复权原始价；每日时间轴固定 241 位"}
    if postclose and out_days and payload.get("end") == cache_d8:
        _disk_write(ctx, cache_name, 1, cache_d8, payload)
    return payload

def build_intraday_multi_root(ctx: Any, ts_code: str, days: Any = None, end: Optional[str] = None, before: Optional[str] = None, after: Optional[str] = None, *, refresh: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday_multi(ctx, ts_code, days=days, end=end, before=before, after=after, plugin_mode=False, refresh=refresh)
    code = _C._req_ts(ctx, ts_code)
    glb, n = _C._glb(ctx, code), _C._clamp_int(days, 1, INTRADAY_MULTI_MAX_DAYS, "days", default=_C.INTRADAY_MULTI_DEFAULT_DAYS)
    slots, is_replay, postclose = _C._slots(), _C._is_sim_replay(ctx), _C._is_postclose(ctx)
    today8, cache_d8 = _C._sim_now(ctx).strftime("%Y%m%d"), _C._cache_date8(ctx)
    ref_d8 = today8 if is_replay else (cache_d8 if postclose else today8)
    end8, before8, after8 = _C._opt_d8(end, "end"), _C._opt_d8(before, "before"), _C._opt_d8(after, "after")
    has_cursor = bool(end8 or before8 or after8)
    cache_name = f"intraday_multi_root_{glb}_{n}_{cache_d8}" if (postclose and not is_replay and not has_cursor) else ""
    if cache_name and not refresh and (cached := _disk_read(ctx, cache_name, 1, cache_d8)) and cached.get("days") and not cached.get("stale") and not cached.get("date_fallback") and cached.get("end") == cache_d8:
        return cached
    session, grouped = _session(slots), _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS if has_cursor else n)
    if is_replay and grouped:
        grouped = {d: v for d, v in grouped.items() if d <= today8}
    cal_map, avail_days = {}, sorted(grouped)
    window = _C._date_window(avail_days, n, end8, before8, after8) if avail_days else []
    if has_cursor and (not avail_days or len(window) < n or (end8 and end8 < avail_days[0]) or (before8 and before8 <= avail_days[0]) or (after8 and after8 < avail_days[0])):
        if cal_map := {d: c for d, c in _daily_closes(ctx, glb, 260) if not is_replay or d <= today8}:
            window = _C._date_window(sorted(set(avail_days) | set(cal_map)), n, end8, before8, after8)
    if not grouped and not window:
        return {"version": "intraday-multi-" + _C.INTRADAY_VERSION, "code": code, "end": end8 or ref_d8, "start": end8 or ref_d8, "before": before8, "after": after8, "adj": "front", "stale": True, "vol_unit": "股", "date_fallback": False, "source": "none", "more": False, "session": session, "days": [], "count": 0}

    blocks, prev_close = [], None
    if window:
        prior = [d for d in sorted(cal_map) if d < window[0]] if cal_map else []
        prev_close = round(cal_map[prior[-1]], 3) if prior else _prev_close_before(ctx, glb, window[0])
    for d8 in window:
        bars, sim_pc, used_sim = [], None, False
        if is_replay and d8 == today8:
            sim_bars, s_pc, _, _ = _sim_intraday_pack(ctx, code)
            if sim_bars or _parse_hhmm(_C._sim_now(ctx)) < 930:
                bars, sim_pc, used_sim = sim_bars, s_pc, True
        if not used_sim:
            bars = _bars_from_raw(grouped.get(d8)) if d8 in grouped else []
            if not bars:
                raw_h = list(_C._safe_call(_C._qs(ctx), "minute_bars_history", glb, d8) or [])
                bars = [it if isinstance(it, dict) else bd for it in raw_h if isinstance(it, dict) or (bd := _C._bar_dict(it, True)) is not None]
        bar_pc = sim_pc if (sim_pc is not None and sim_pc > 0) else next((pc for b in bars if (pc := _C._f(b.get("pc"))) is not None and pc > 0), None)
        pc, points = _intraday_points(bars, slots, round(bar_pc, 3) if bar_pc is not None else prev_close)
        if not points:
            if d8 in cal_map:
                prev_close = round(cal_map[d8], 3)
            continue
        blocks.append({"date": d8, "source": None, "prev_close": _C._r(pc, 3), "points": points, "count": len(points)})
        prev_close = points[-1]["close"]

    payload = {"version": "intraday-multi-" + _C.INTRADAY_VERSION, "code": code, "end": blocks[-1]["date"] if blocks else (end8 or ref_d8), "start": blocks[0]["date"] if blocks else (end8 or ref_d8), "before": before8, "after": after8, "adj": "front", "stale": not blocks, "vol_unit": "股", "date_fallback": bool(not end8 and blocks and blocks[-1]["date"] != ref_d8), "source": "eltdx" if blocks else "none", "more": len(window) >= n, "session": session, "days": blocks, "count": sum(b["count"] for b in blocks)}
    if postclose and not is_replay and cache_name and blocks and not payload["stale"] and not payload["date_fallback"] and payload["end"] == cache_d8:
        _disk_write(ctx, cache_name, 1, cache_d8, payload)
    return payload
