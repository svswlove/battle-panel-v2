# -*- coding: utf-8 -*-
"""kline 分时模块：单日/多日分时、分时均价与集合竞价（plugin 与 root 路径共用同一实现）。"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_f, _qs, _glb, _to_ts = _C._f, _C._qs, _C._glb, _C._to_ts
_slots, _hhmm_t, _bar_dict = _C._slots, _C._hhmm_t, _C._bar_dict
SESSION_START, SESSION_END = _C.SESSION_START, _C.SESSION_END
AUCTION_START, AUCTION_END = _C.AUCTION_START, _C.AUCTION_END
INTRADAY_VERSION = _C.INTRADAY_VERSION
INTRADAY_MULTI_DEFAULT_DAYS, INTRADAY_MULTI_MAX_DAYS = _C.INTRADAY_MULTI_DEFAULT_DAYS, _C.INTRADAY_MULTI_MAX_DAYS

_AUCTION_MEMO: Dict[Tuple[int, str, str], Tuple[float, float, Any, List[Dict[str, Any]]]] = {}
_AUCTION_MEMO_LOCK, _AUCTION_MEMO_MAX = threading.Lock(), 256
_AUCTION_TTL_LIVE_S, _AUCTION_TTL_IMMUTABLE_S = 3.0, 43200.0
_PLUGIN_NOTICE = "分时价未复权；时间轴固定 241 位（13:00 无根）；09:30 首根为开盘价、成交计 0"

def _session(slots: List[str]) -> Dict[str, Any]:
    return {"start": SESSION_START, "end": SESSION_END, "slots": slots, "slot_count": len(slots)}

def _disk_read(ctx: Any, name: str, ver: int, d8: str) -> Optional[Dict[str, Any]]:
    if not name:
        return None
    try:
        hit = ctx.cache_read(name)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(hit, dict) and hit.get("v") == ver and hit.get("date8") == d8 and isinstance(hit.get("payload"), dict):
        return hit["payload"]
    return None

def _disk_write(ctx: Any, name: str, ver: int, d8: str, payload: Dict[str, Any]) -> None:
    if not name:
        return
    try:
        ctx.cache_write(name, {"v": ver, "date8": d8, "payload": payload})
    except Exception:  # noqa: BLE001
        pass

def _bars_from_raw(items: Any) -> List[Dict[str, Any]]:
    return [b for b in (_bar_dict(it, True) for it in (items or ())) if b is not None]

def _avg_price(cum_amt: float, cum_vol: float, cum_pv: float, close: Any) -> Optional[float]:
    c = _f(close)
    if cum_vol is None or cum_vol <= 0:
        return c
    ratio = cum_amt / cum_vol
    if c is None or c <= 0 or (c * 0.5 <= ratio <= c * 2.0):
        return ratio
    return (cum_pv / cum_vol) if cum_pv > 0 else c

def _bar_day(bar: Any) -> Optional[str]:
    t = getattr(bar, "time", None)
    return t.strftime("%Y%m%d") if hasattr(t, "strftime") else None

def _obj_hhmm(bar: Any) -> str:
    t = getattr(bar, "time", None)
    return t.strftime("%H:%M") if hasattr(t, "strftime") else ""

def _intraday_prev_close(ctx: Any, glb: str) -> Optional[float]:
    q = getattr(ctx, "quotes", None)
    if q is None:
        return None
    try:
        rows = q.daily_bars(glb, 8)
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    last_day = _bar_day(rows[-1])
    for b in reversed(rows):
        d = _bar_day(b) or ""
        if last_day and d and d < last_day:
            c = getattr(b, "close", None)
            return round(float(c), 3) if c is not None else None
    c = getattr(rows[-1], "close", None)
    return round(float(c), 3) if c is not None else None

def _daily_closes(ctx: Any, glb: str, count: int = 30) -> List[Tuple[str, float]]:
    try:
        rows = _qs(ctx).daily_bars(glb, max(2, int(count)), None)
    except Exception:  # noqa: BLE001
        return []
    out = [(t.strftime("%Y%m%d"), c) for it in (rows or ()) if hasattr(t := getattr(it, "time", None), "strftime") and (c := _f(getattr(it, "close", None))) is not None]
    out.sort(key=lambda x: x[0])
    return out

def _prev_close_before(ctx: Any, glb: str, day8: str) -> Optional[float]:
    for n in (30, 800):
        try:
            rows = _daily_closes(ctx, glb, n)
        except Exception:  # noqa: BLE001
            continue
        for d, c in reversed(rows):
            if d < day8:
                return round(c, 3)
        if rows and min(r[0] for r in rows) < day8:
            break
    return None

def _minute_days(ctx: Any, glb: str, days: int) -> Dict[str, List[Any]]:
    try:
        return _qs(ctx).minute_bars_days(glb, max(1, min(INTRADAY_MULTI_MAX_DAYS, int(days))))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        return {}

def _raw_bars_to_points(bars: Any, slots: List[str]) -> List[Dict[str, Any]]:
    idx = {hhmm: i for i, hhmm in enumerate(slots)}
    idx.setdefault("13:00", idx.get("13:01", 121))
    bars_seq = list(bars or ())
    has_1301 = any(_obj_hhmm(b) == "13:01" for b in bars_seq)
    norm = [b for b in bars_seq if _obj_hhmm(b) != "13:00" or not has_1301]

    points: List[Dict[str, Any]] = []
    cum_vol = cum_amt = cum_pv = 0.0
    seen: set[int] = set()
    for b in norm:
        hhmm = _obj_hhmm(b)
        i = idx.get(hhmm) or (idx.get("13:01") if hhmm == "13:00" else None)
        close = _f(getattr(b, "close", None))
        if i is None or i in seen or close is None:
            continue
        seen.add(i)
        vol_lots = _f(getattr(b, "volume_lots", None))
        vol = (vol_lots * 100.0) if vol_lots is not None else 0.0
        amt = _f(getattr(b, "amount", None)) or 0.0
        if i == 0:
            val = _f(getattr(b, "open", None))
            val = val if val is not None else close
            points.append({"t": slots[0], "close": val, "avg": val, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
            continue
        cum_vol += vol
        cum_amt += amt
        cum_pv += close * vol
        points.append({
            "t": slots[i], "close": round(close, 3),
            "avg": round(_avg_price(cum_amt, cum_vol, cum_pv, close), 3),
            "volume": round(vol, 1), "amount": round(amt, 1), "cum_volume": round(cum_vol, 1),
        })

    if points and points[0]["t"] != slots[0] and bars_seq:
        o = _f(getattr(bars_seq[0], "open", None))
        if o is not None:
            points.insert(0, {"t": slots[0], "close": o, "avg": o, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
    return points

def _intraday_points(bars: List[Dict[str, Any]], slots: List[str], prev_close: Optional[float]) -> Tuple[Optional[float], List[Dict[str, Any]]]:
    by_hhmm = {h: b for b in (bars or ()) if SESSION_START <= (h := _hhmm_t(b.get("t"))) <= SESSION_END}
    cum_amt = cum_vol = cum_pv = 0.0
    points: List[Dict[str, Any]] = []
    last_avg: Optional[float] = None
    for hhmm in slots:
        b = by_hhmm.get(hhmm)
        if b is None:
            continue
        amount, volume = float(b.get("amount") or 0.0), float(b.get("v") or 0.0)
        o, hi, lo, c0 = _f(b.get("o")), _f(b.get("h")), _f(b.get("l")), _f(b.get("c"))
        cum_amt += amount
        cum_vol += volume
        if c0 is not None:
            cum_pv += c0 * volume
        if cum_vol > 0:
            last_avg = _avg_price(cum_amt, cum_vol, cum_pv, c0)
        points.append({
            "t": hhmm, "open": None if o is None else round(o, 3),
            "high": None if hi is None else round(hi, 3), "low": None if lo is None else round(lo, 3),
            "close": round(float(b["c"]), 3), "avg": None if last_avg is None else round(last_avg, 3),
            "volume": round(volume, 2), "amount": round(amount, 2), "cum_volume": round(cum_vol, 2),
        })
    if points and points[0]["t"] == "09:31":
        o = _f((by_hhmm.get("09:31") or {}).get("o"))
        if o is not None and o > 0:
            r0 = round(o, 3)
            points.insert(0, {"t": SESSION_START, "open": r0, "high": r0, "low": r0, "close": r0, "avg": r0, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0})
    return prev_close, points

def _parse_hhmm(val: Any) -> int:
    if isinstance(val, datetime):
        return val.hour * 100 + val.minute
    d = "".join(ch for ch in str(val or "") if ch.isdigit())
    return int(d[:2]) * 100 + int(d[2:4]) if len(d) >= 4 else 1500

def _sim_intraday_pack(ctx: Any, code: str) -> Tuple[List[Dict[str, Any]], Optional[float], str, List[Dict[str, Any]]]:
    pack = _C._sim_kline_intraday_bar(ctx, code)
    if not isinstance(pack, dict):
        return [], None, "", []
    as_of8 = "".join(ch for ch in str(pack.get("as_of_date") or "") if ch.isdigit())[:8]
    raw_auction = pack.get("auction")
    auction = [dict(a) for a in raw_auction if isinstance(a, dict)] if isinstance(raw_auction, list) else []
    raw_bars = pack.get("intraday_bars")
    if not isinstance(raw_bars, list) or not raw_bars:
        return [], _f(pack.get("prev_close")), as_of8, auction
    out: List[Dict[str, Any]] = []
    for it in raw_bars:
        if not isinstance(it, dict):
            continue
        d8 = "".join(ch for ch in str(it.get("trade_date") or as_of8) if ch.isdigit())[:8]
        t_raw = str(it.get("time") or it.get("t") or "")
        if ":" in t_raw:
            hhmm = t_raw[-5:] if len(t_raw) >= 5 else t_raw
        elif it.get("hhmm") is not None:
            try:
                hm_i = int(it["hhmm"])
                hhmm = "%02d:%02d" % (hm_i // 100, hm_i % 100)
            except (TypeError, ValueError):
                continue
        else:
            continue
        o, h, l, c = _f(it["open"] if "open" in it else it.get("o")), _f(it["high"] if "high" in it else it.get("h")), _f(it["low"] if "low" in it else it.get("l")), _f(it["close"] if "close" in it else it.get("c"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0:  # type: ignore[type-var]
            continue
        v = _f(it["volume"] if "volume" in it else it.get("v"))
        if v is None and it.get("vol_lots") is not None:
            vl = _f(it.get("vol_lots"))
            v = vl * 100.0 if vl is not None else 0.0
        out.append({"t": f"{d8} {hhmm}" if d8 else hhmm, "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v or 0.0), "amount": float(_f(it.get("amount")) or 0.0)})
    return out, _f(pack.get("prev_close")), as_of8, auction

def _auction(ctx: Any, glb: str, date8: str, *, refresh: bool = False) -> List[Dict[str, Any]]:
    if _C._is_sim_replay(ctx) or len(date8) != 8:
        return []
    q = _qs(ctx)
    key = (id(q), glb, date8)
    if not refresh and (hit := _C._ttl_get(_AUCTION_MEMO, _AUCTION_MEMO_LOCK, key, None, q, deepcopy=False)) is not None:
        return [dict(x) for x in hit]
    res = q.call("auctions.series", glb, f"{date8[:4]}-{date8[4:6]}-{date8[6:8]}")
    out: List[Dict[str, Any]] = []
    for pt in (getattr(res, "points", None) or ()):
        tl = str(getattr(pt, "time_label", "") or "")
        hhmm = tl[:5] if len(tl) >= 5 else ""
        price = float(getattr(pt, "price", 0) or 0)
        if not (AUCTION_START <= hhmm <= AUCTION_END) or price <= 0:
            continue
        matched, um = float(getattr(pt, "matched_volume", 0) or 0), _f(getattr(pt, "unmatched_volume", None))
        ud_raw = getattr(pt, "unmatched_direction_raw", None)
        try:
            ud = None if ud_raw is None else int(ud_raw)
        except (TypeError, ValueError):
            ud = None
        out.append({
            "t": f"{date8} {tl}" if len(tl) >= 8 else hhmm, "price": round(price, 3),
            "volume": round(matched, 2), "matched": round(matched, 2),
            "amount": round(price * matched, 2), "unmatched": None if um is None else round(um, 2), "un_dir": ud,
        })
    now_dt = datetime.now()
    is_live = date8 == now_dt.strftime("%Y%m%d") and (now_dt.hour * 100 + now_dt.minute) < 927
    if not (is_live and not out):
        _C._ttl_put(_AUCTION_MEMO, _AUCTION_MEMO_LOCK, _AUCTION_MEMO_MAX, key, None, q, [dict(x) for x in out], _AUCTION_TTL_LIVE_S if is_live else _AUCTION_TTL_IMMUTABLE_S, deepcopy=False)
    return out

def _days_window(available: List[str], days: int, end: Optional[str], before: Optional[str], after: Optional[str]) -> List[str]:
    ds = sorted(available)
    if before:
        return [d for d in ds if d < before][-days:]
    if after:
        return [d for d in ds if d > after][:days]
    if end:
        return [d for d in ds if d <= end][-days:]
    return ds[-days:]

def build_intraday_plugin(ctx: Any, ts_code: str, cache_ver: int = 2) -> Dict[str, Any]:
    slots = _slots()
    session = _session(slots)
    if str(ts_code or "").strip().lower() in ("", "null", "undefined", "none"):
        return {"code": None, "ok": False, "reason": "empty_code", "session": session, "points": [], "count": 0, "source": "none"}
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday(ctx, ts_code, date=None, plugin_mode=True)
    q = _qs(ctx)
    glb = q.normalize(ts_code)
    if not glb:
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))

    postclose, cache_d8 = _C._is_postclose(ctx), _C._cache_date8(ctx)
    cache_name = f"intraday_{glb}_{cache_d8}" if postclose else ""
    cached = _disk_read(ctx, cache_name, cache_ver, cache_d8)
    if cached and cached.get("ok") and cached.get("date") == cache_d8:
        return cached

    if _C._is_sim_replay(ctx):
        sim_bars, sim_pc, sim_d8, sim_auction = _sim_intraday_pack(ctx, _to_ts(ctx, ts_code) or ts_code)
        sim_now = _C._sim_now(ctx)
        if sim_bars or sim_auction or _parse_hhmm(sim_now) < 930:
            pc, pts_root = _intraday_points(sim_bars, slots, sim_pc)
            pts_pl = [{k: p[k] for k in ("t", "close", "avg", "volume", "amount", "cum_volume")} for p in pts_root]
            last = pts_pl[-1]["close"] if pts_pl else (_f(sim_auction[-1].get("price")) if sim_auction else None)
            return {
                "code": ts_code, "ok": True, "date": sim_d8 or sim_now.strftime("%Y%m%d"),
                "adj": "raw", "vol_unit": "股", "session": session, "auction": sim_auction,
                "points": pts_pl, "count": len(pts_pl),
                "pre_close": round(pc, 3) if pc is not None else None, "last": last,
                "pct": round((last / pc - 1) * 100, 4) if (last is not None and pc) else None,
                "source": "sim:intraday", "notice": _PLUGIN_NOTICE,
            }

    bars = q.minute_bars(glb, 241)
    if not bars:
        return {"code": ts_code, "ok": False, "reason": "eltdx 分钟线不可用", "session": session, "points": [], "count": 0, "source": "eltdx:1m"}
    points = _raw_bars_to_points(bars, slots)
    pre_close, last = _intraday_prev_close(ctx, glb), (points[-1]["close"] if points else None)
    payload = {
        "code": ts_code, "ok": True, "date": _bar_day(bars[-1]), "adj": "raw", "vol_unit": "股",
        "session": session, "points": points, "count": len(points), "pre_close": pre_close, "last": last,
        "pct": round((last / pre_close - 1) * 100, 4) if (last is not None and pre_close) else None,
        "source": "eltdx:1m", "notice": _PLUGIN_NOTICE,
    }
    if postclose and points and payload.get("date") == cache_d8:
        _disk_write(ctx, cache_name, cache_ver, cache_d8, payload)
    return payload

def build_intraday_root_core(ctx: Any, ts_code: str, date: Optional[str], today8: str, *, refresh: bool = False) -> Tuple[Dict[str, Any], str, bool, List[Dict[str, Any]]]:
    if _GB.is_global_kline_code(ctx, ts_code):
        payload = _GB.build_global_intraday(ctx, ts_code, date=date, plugin_mode=False, refresh=refresh)
        return payload, str(payload.get("date") or today8), bool(payload.get("date_fallback")), list(payload.get("points") or [])
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    glb, slots = _glb(ctx, code), _slots()
    session = _session(slots)
    want = "".join(ch for ch in str(date or "") if ch.isdigit())[:8]
    if str(date or "").strip() and len(want) != 8:
        raise HTTPException(status_code=400, detail="非法 date：%r（需 YYYYMMDD）" % (date,))

    if _C._is_sim_replay(ctx):
        if want and want > today8:
            return {
                "version": "intraday-" + INTRADAY_VERSION, "code": code, "date": want, "adj": "front",
                "stale": True, "vol_unit": "股", "source": "none", "prev_close": None, "session": session,
                "auction": [], "points": [], "count": 0, "date_fallback": False,
                "sim_sealed": True, "reason": "回放态未来日期分时已封存",
            }, want, False, []
        if not want or want == today8:
            sim_bars, sim_pc, sim_d8, sim_auction = _sim_intraday_pack(ctx, code)
            if sim_bars or sim_auction or _parse_hhmm(_C._sim_now(ctx)) < 930:
                resolved = sim_d8 or today8
                pc, points = _intraday_points(sim_bars, slots, sim_pc)
                payload_sim: Dict[str, Any] = {
                    "version": "intraday-" + INTRADAY_VERSION, "code": code, "date": resolved, "adj": "front",
                    "stale": (not points and not sim_auction), "vol_unit": "股", "source": "sim:intraday",
                    "prev_close": None if pc is None else round(pc, 3), "session": session,
                    "auction": sim_auction, "points": points, "count": len(points), "date_fallback": False,
                }
                if not points and not sim_auction:
                    payload_sim["reason"] = "盘前尚无集合竞价或分时数据"
                return payload_sim, resolved, False, points

    days: Dict[str, List[Any]] = {}
    bars: List[Dict[str, Any]] = []
    recent_want = True
    if not want:
        try:
            bars_m = _bars_from_raw(_qs(ctx).minute_bars(glb, 241))
        except Exception:  # noqa: BLE001
            bars_m = []
        if bars_m:
            resolved = max(str(b["t"])[:8] for b in bars_m)
            bars, fallback = [b for b in bars_m if str(b["t"])[:8] == resolved], (resolved != today8)
        else:
            days = _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS)
            resolved = max(days) if days else today8
            fallback = bool(days and resolved != today8)
            bars = _bars_from_raw(days.get(resolved))
    else:
        resolved, fallback = want, False
        try:
            recent_want = (datetime.strptime(today8, "%Y%m%d") - datetime.strptime(want, "%Y%m%d")).days <= 30
        except ValueError:
            recent_want = True
        hist_fn = getattr(_qs(ctx), "minute_bars_history", None)
        if recent_want or not callable(hist_fn):
            days = _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS)
            bars = _bars_from_raw(days.get(resolved))
        else:
            try:
                bars = list(hist_fn(glb, resolved) or [])
            except Exception:  # noqa: BLE001
                bars = []
    if not bars and want and recent_want:
        try:
            bars = list(_qs(ctx).minute_bars_history(glb, resolved) or [])
        except Exception:  # noqa: BLE001
            bars = []

    bar_pc = next((pc for b in bars if (pc := _f(b.get("pc"))) is not None and pc > 0), None)
    prev_close = round(bar_pc, 3) if bar_pc is not None else _prev_close_before(ctx, glb, resolved)
    _, points = _intraday_points(bars, slots, prev_close)
    auction = [] if (want and resolved < today8 and not bars) else _auction(ctx, glb, resolved, refresh=refresh)
    payload: Dict[str, Any] = {
        "version": "intraday-" + INTRADAY_VERSION, "code": code, "date": resolved, "adj": "front",
        "stale": (not bars) if want else (not bars and not days), "vol_unit": "股",
        "source": "eltdx" if bars else "none", "prev_close": None if prev_close is None else round(prev_close, 3),
        "session": session, "auction": auction, "points": points, "count": len(points), "date_fallback": bool(fallback),
    }
    if not points and not auction:
        payload["reason"] = (
            f"{resolved[:4]}-{resolved[4:6]}-{resolved[6:8]} 暂无历史分时数据（eltdx 服务器未收录该日分钟数据，或当日停牌/非交易日）"
            if (want and resolved < today8) else "行情源暂无分时数据（可能休市、停牌或连接超时）"
        )
    return payload, resolved, bool(fallback), points

def build_intraday_multi_plugin(ctx: Any, ts_code: str, days: int = 5) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday_multi(ctx, ts_code, days=days, plugin_mode=True)
    q = _qs(ctx)
    glb = q.normalize(ts_code)
    if not glb:
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))
    days = max(1, min(INTRADAY_MULTI_MAX_DAYS, int(days)))
    postclose, cache_d8 = _C._is_postclose(ctx), _C._cache_date8(ctx)
    cache_name = f"intraday_multi_{glb}_{days}_{cache_d8}" if postclose else ""
    cached = _disk_read(ctx, cache_name, 1, cache_d8)
    if cached and cached.get("ok") and cached.get("days") and cached.get("end") == cache_d8:
        return cached
    slots = _slots()
    session = _session(slots)
    grouped = q.minute_bars_days(glb, days)
    if not grouped:
        return {"code": ts_code, "ok": False, "reason": "eltdx 分钟线不可用", "session": session, "days": [], "count": 0, "vol_unit": "股", "adj": "front", "source": "eltdx:1m"}

    closes = {t.strftime("%Y%m%d"): c for b in q.daily_bars(glb, days + 12) if hasattr(t := getattr(b, "time", None), "strftime") and (c := _f(getattr(b, "close", None))) is not None}
    ordered_days = sorted(closes)
    out_days: List[Dict[str, Any]] = []
    for day in sorted(grouped):
        bars = grouped[day]
        pts = _raw_bars_to_points(bars, slots)
        pc = _f(getattr(bars[0], "prev_close", None)) if bars else None
        if pc is None:
            prev = [d for d in ordered_days if d < day]
            pc = closes[prev[-1]] if prev else None
        out_days.append({"date": day, "prev_close": round(pc, 3) if pc else None, "points": pts, "count": len(pts)})
    payload = {
        "code": ts_code, "ok": True, "start": out_days[0]["date"] if out_days else None,
        "end": out_days[-1]["date"] if out_days else None, "days": out_days,
        "count": sum(d["count"] for d in out_days), "session": session,
        "vol_unit": "股", "adj": "front", "source": "eltdx:1m",
        "notice": "多日分时统一用不复权原始价；每日时间轴固定 241 位",
    }
    if postclose and out_days and payload.get("end") == cache_d8:
        _disk_write(ctx, cache_name, 1, cache_d8, payload)
    return payload

def build_intraday_multi_root(ctx: Any, ts_code: str, days: Any = None, end: Optional[str] = None,
                              before: Optional[str] = None, after: Optional[str] = None, *, refresh: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday_multi(ctx, ts_code, days=days, end=end, before=before, after=after, plugin_mode=False, refresh=refresh)
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    glb = _glb(ctx, code)
    try:
        n = max(1, min(INTRADAY_MULTI_MAX_DAYS, INTRADAY_MULTI_DEFAULT_DAYS if days in (None, "") else int(days)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 days：%r（需整数）" % (days,))
    slots = _slots()
    is_replay, postclose = _C._is_sim_replay(ctx), _C._is_postclose(ctx)
    today8, cache_d8 = _C._sim_now(ctx).strftime("%Y%m%d"), _C._cache_date8(ctx)
    ref_d8 = today8 if is_replay else (cache_d8 if postclose else today8)

    def _d8(v: Optional[str], name: str) -> Optional[str]:
        if not v:
            return None
        s = "".join(ch for ch in str(v) if ch.isdigit())[:8]
        if len(s) != 8:
            raise HTTPException(status_code=400, detail="非法 %s：%r（需 YYYYMMDD）" % (name, v))
        return s

    end8, before8, after8 = _d8(end, "end"), _d8(before, "before"), _d8(after, "after")
    has_cursor = bool(end8 or before8 or after8)
    cache_name = f"intraday_multi_root_{glb}_{n}_{cache_d8}" if (postclose and not is_replay and not has_cursor) else ""
    if cache_name and not refresh:
        cached = _disk_read(ctx, cache_name, 1, cache_d8)
        if cached and cached.get("days") and not cached.get("stale") and not cached.get("date_fallback") and cached.get("end") == cache_d8:
            return cached

    session = _session(slots)
    grouped = _minute_days(ctx, glb, INTRADAY_MULTI_MAX_DAYS if has_cursor else n)
    if is_replay and grouped:
        grouped = {d: v for d, v in grouped.items() if d <= today8}

    cal_map: Dict[str, float] = {}
    avail_days = sorted(grouped)
    window = _days_window(avail_days, n, end8, before8, after8) if avail_days else []
    if has_cursor and (not avail_days or len(window) < n or (end8 and end8 < avail_days[0]) or (before8 and before8 <= avail_days[0]) or (after8 and after8 < avail_days[0])):
        cal_map = {d: c for d, c in _daily_closes(ctx, glb, 260) if not is_replay or d <= today8}
        if cal_map:
            avail_days = sorted(set(avail_days) | set(cal_map))
            window = _days_window(avail_days, n, end8, before8, after8)

    if not grouped and not window:
        return {
            "version": "intraday-multi-" + INTRADAY_VERSION, "code": code,
            "end": end8 or ref_d8, "start": end8 or ref_d8, "before": before8, "after": after8,
            "adj": "front", "stale": True, "vol_unit": "股", "date_fallback": False,
            "source": "none", "more": False, "session": session, "days": [], "count": 0,
        }

    blocks: List[Dict[str, Any]] = []
    prev_close: Optional[float] = None
    if window:
        if cal_map and (prior := [d for d in sorted(cal_map) if d < window[0]]):
            prev_close = round(cal_map[prior[-1]], 3)
        if prev_close is None:
            prev_close = _prev_close_before(ctx, glb, window[0])
    hist_fn = getattr(_qs(ctx), "minute_bars_history", None)
    for d8 in window:
        bars: List[Dict[str, Any]] = []
        sim_pc: Optional[float] = None
        used_sim = False
        if is_replay and d8 == today8:
            sim_bars, s_pc, _, _ = _sim_intraday_pack(ctx, code)
            if sim_bars or _parse_hhmm(_C._sim_now(ctx)) < 930:
                bars, sim_pc, used_sim = sim_bars, s_pc, True
        if not used_sim:
            if d8 in grouped:
                bars = _bars_from_raw(grouped.get(d8))
            if not bars and callable(hist_fn):
                try:
                    raw_h = list(hist_fn(glb, d8) or [])
                except Exception:  # noqa: BLE001
                    raw_h = []
                bars = [it if isinstance(it, dict) else bd for it in raw_h if isinstance(it, dict) or (bd := _bar_dict(it, True)) is not None]
        bar_pc = sim_pc if (sim_pc is not None and sim_pc > 0) else next((pc for b in bars if (pc := _f(b.get("pc"))) is not None and pc > 0), None)
        pc, points = _intraday_points(bars, slots, round(bar_pc, 3) if bar_pc is not None else prev_close)
        if not points:
            if d8 in cal_map:
                prev_close = round(cal_map[d8], 3)
            continue
        blocks.append({"date": d8, "source": None, "prev_close": None if pc is None else round(pc, 3), "points": points, "count": len(points)})
        prev_close = points[-1]["close"]

    payload = {
        "version": "intraday-multi-" + INTRADAY_VERSION, "code": code,
        "end": blocks[-1]["date"] if blocks else (end8 or ref_d8),
        "start": blocks[0]["date"] if blocks else (end8 or ref_d8),
        "before": before8, "after": after8, "adj": "front", "stale": not blocks, "vol_unit": "股",
        "date_fallback": bool(not end8 and blocks and blocks[-1]["date"] != ref_d8),
        "source": "eltdx" if blocks else "none", "more": len(window) >= n,
        "session": session, "days": blocks, "count": sum(b["count"] for b in blocks),
    }
    if postclose and not is_replay and cache_name and blocks and not payload["stale"] and not payload["date_fallback"] and payload["end"] == cache_d8:
        _disk_write(ctx, cache_name, 1, cache_d8, payload)
    return payload
