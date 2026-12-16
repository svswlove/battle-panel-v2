# -*- coding: utf-8 -*-
"""美日韩外盘分时代理：国内直连主源（eltdx 7727 + 腾讯美股分时 + 新浪 0 秒实时）+ Yahoo 官方补全 + 分级缓存。"""
from __future__ import annotations

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_GS = load_sibling_module(__file__, __package__ or "", "intraday", "global_sources")
_GR = load_sibling_module(__file__, __package__ or "", "intraday", "global_replay")
_num, _pos_num, _pct = _GS._num, _GS._pos_num, _GS._pct

TZ_BJT = timezone(timedelta(hours=8))
CACHE_TTL_S, CACHE_TTL_POSTCLOSE_S, CACHE_TTL_WEEKEND_S, STALE_MAX_S = 30.0, 300.0, 3600.0, 86400.0
CACHE_DISK_NAME, REPLAY_DISK_PREFIX, REPLAY_CACHE_MAX_DAYS = "global_indices_v1", _GR.REPLAY_DISK_PREFIX, _GR.REPLAY_CACHE_MAX_DAYS
HTTP_TIMEOUT_S, OVERNIGHT_SLOTS = 5.0, 241
YAHOO_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1m&range={rng}"
YAHOO_HIST_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?period1={p1}&period2={p2}&interval={iv}"
SINA_URL = "https://hq.sinajs.cn/list=gb_ixic,gb_inx,gb_dji,b_NKY,b_KOSPI,znb_KOSPI,hf_NQ"
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

_SYM_ROWS = (
    ("^N225", "日经225", "%5EN225", "1d", "b_NKY", ("b_NKY", "int_nikkei"), "asian", 60),
    ("^KS11", "韩国KOSPI", "%5EKS11", "1d", "b_KOSPI", ("b_KOSPI", "znb_KOSPI"), "asian", 0),
    ("NQ=F", "纳指期货", "NQ%3DF", "5d", "hf_NQ", ("hf_NQ",), "asian", 0),
    ("^IXIC", "纳斯达克", "%5EIXIC", "1d", "gb_ixic", ("gb_ixic",), "us", 0),
    ("^GSPC", "标普500", "%5EGSPC", "1d", "gb_inx", ("gb_inx",), "us", 0),
    ("^DJI", "道琼斯", "%5EDJI", "1d", "gb_dji", ("gb_dji",), "us", 0),
)
SYMBOLS: Tuple[Dict[str, Any], ...] = tuple(dict(zip(("code", "name", "encoded", "range", "sina_key", "sina_aliases", "group", "lunch_gap_min"), r)) for r in _SYM_ROWS)
SYMBOL_BY_CODE: Dict[str, Dict[str, Any]] = {s["code"]: s for s in SYMBOLS}
ASIAN_CODES: Tuple[str, ...] = ("^N225", "^KS11", "NQ=F")
OVERNIGHT_CODES: Tuple[str, ...] = ("^IXIC", "^GSPC", "^DJI", "^N225", "^KS11")
_PROGRESS_PCT: List[float] = [round(i * 100.0 / float(OVERNIGHT_SLOTS - 1), 2) for i in range(OVERNIGHT_SLOTS)]
_ASIAN_SLOTS: List[str] = [f"{m // 60:02d}:{m % 60:02d}" for m in range(8 * 60, 15 * 60 + 1)]
_SINA_KEY_TO_CODE: Dict[str, str] = {ak: s["code"] for s in SYMBOLS for ak in (s.get("sina_aliases") or (s["sina_key"],))}
_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None, "bg_refreshing": False}

def clear_cache() -> None:
    with _CACHE_LOCK: _CACHE.update(at=0.0, doc=None, bg_refreshing=False)
    _GR.clear_replay_cache(); _GS.clear_rolling()

def _bjt_dt(ts_sec: float) -> datetime: return datetime.fromtimestamp(float(ts_sec), tz=TZ_BJT)
def _norm_d8(raw: Any) -> str: s = "".join(ch for ch in str(raw or "").strip() if ch.isdigit()); return s[:8] if len(s) >= 8 else ""
def _d8_to_iso(d8: str) -> str: return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""

def _effective_ttl(ctx: Any, now_dt: datetime) -> float:
    if ctx is None:
        return CACHE_TTL_S
    now_bjt = now_dt.astimezone(TZ_BJT)
    if (now_bjt.weekday() == 5 and now_bjt.hour >= 6) or now_bjt.weekday() == 6:
        return CACHE_TTL_WEEKEND_S
    fn = getattr(getattr(ctx, "trade_clock", None), "postclose", None)
    try:
        return CACHE_TTL_POSTCLOSE_S if (callable(fn) and fn()) else CACHE_TTL_S
    except Exception:  # noqa: BLE001
        return CACHE_TTL_S

def _cache_io(ctx: Any, write: bool, name: str, payload: Any = None) -> Any:
    fn = getattr(ctx, "cache_write" if write else "cache_read", None) if ctx is not None else None
    try:
        return (fn(name, payload) if write else fn(name)) if callable(fn) else None
    except Exception:  # noqa: BLE001
        return None

def _put_entry(series: Dict, meta_map: Dict, code: str, series_key: str, series_val: Any, *, overwrite_meta: bool = True, round_prices: bool = True, **kw: Any) -> None:
    pre, px = kw.get("pre_close"), kw.get("last_price")
    entry = {
        "code": code, "name": SYMBOL_BY_CODE[code]["name"], "status": kw.get("status", "error"),
        "source": kw.get("source", "none"), "snapshot_only": kw.get("snapshot_only", False),
        "date": kw.get("date", ""), "asof": kw.get("asof", ""),
        "pre_close": (round(pre, 4) if pre else None) if round_prices else pre,
        "last_price": (round(px, 4) if px else None) if round_prices else px,
        "last_pct": kw.get("last_pct"), "stale_reason": kw.get("stale_reason", ""), "error": kw.get("error", ""), series_key: series_val,
    }
    series[code] = entry
    if overwrite_meta or code not in meta_map:
        meta_map[code] = {k: v for k, v in entry.items() if k != series_key}

def _put_fallback(series: Dict, meta_map: Dict, code: str, series_key: str, empty_val: Any, y: Any, s: Any, *, default_date: str = "", overwrite_meta: bool = True) -> None:
    if s and s.get("ok"):
        _put_entry(series, meta_map, code, series_key, empty_val, overwrite_meta=overwrite_meta, status="stale", source="sina", snapshot_only=True, date=s.get("date") or default_date, asof=s.get("asof") or "", pre_close=s.get("pre_close"), last_price=s.get("price"), last_pct=s.get("pct"), stale_reason="Yahoo不可用，回退新浪快照", error=(y or {}).get("error") or "yahoo_unavailable", round_prices=False)
    else:
        _put_entry(series, meta_map, code, series_key, empty_val, overwrite_meta=overwrite_meta, error=(y or {}).get("error") or "fetch_failed")

def _asian_wrap(date_iso: str, series: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {"start": "08:00", "end": "15:00", "a_share_start": "09:30", "a_share_end": "15:00", "lunch_start": "11:30", "lunch_end": "13:00", "date": date_iso, "slots": list(_ASIAN_SLOTS), "series": series}

def _extract_trading_period(meta: Dict[str, Any], bars: List[Tuple[int, float]]) -> Tuple[Optional[int], Optional[int]]:
    if not bars:
        return None, None
    b0, b1, cands = bars[0][0], bars[-1][0], []
    tp = meta.get("tradingPeriods")
    if isinstance(tp, list):
        for group in tp:
            for it in (group if isinstance(group, list) else [group]):
                if isinstance(it, dict) and it.get("start") and it.get("end"):
                    cands.append((int(it["start"]), int(it["end"])))
    cur_reg = (meta.get("currentTradingPeriod") or {}).get("regular")
    if isinstance(cur_reg, dict) and cur_reg.get("start") and cur_reg.get("end"):
        cands.append((int(cur_reg["start"]), int(cur_reg["end"])))
    return next(((s, e) for s, e in cands if e > s and b0 >= s - 3600 and b1 <= e + 3600), (None, None))

def parse_yahoo_chart(sym: str, raw_text: str, spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """解析 Yahoo Finance v8 chart JSON → 标准化分时结构。"""
    spec = spec or SYMBOL_BY_CODE.get(sym, {"code": sym, "name": sym, "range": "1d"})
    try:
        doc = json.loads(raw_text)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "code": sym, "error": f"json_error:{exc}"}
    chart = doc.get("chart") if isinstance(doc, dict) else None
    if not isinstance(chart, dict):
        return {"ok": False, "code": sym, "error": "invalid_chart_payload"}
    if chart.get("error"):
        err = chart["error"]
        return {"ok": False, "code": sym, "error": f"yahoo_error:{err.get('description') or err.get('code') or str(err) if isinstance(err, dict) else str(err)}"}
    results = chart.get("result") or []
    if not results or not isinstance(results[0], dict):
        return {"ok": False, "code": sym, "error": "empty_result"}
    res = results[0]
    meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
    q0 = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    closes = (q0.get("close") if isinstance(q0, dict) else None) or []
    bars = sorted(((int(t), c) for ts_v, c_v in zip(res.get("timestamp") or [], closes) if (t := _num(ts_v)) is not None and (c := _pos_num(c_v)) is not None), key=lambda x: x[0])
    if not bars:
        return {"ok": False, "code": sym, "error": "no_bars"}
    pre_close = _pos_num(meta.get("previousClose")) or _pos_num(meta.get("regularMarketPreviousClose")) or _pos_num(meta.get("chartPreviousClose"))
    sess_start, sess_end = _extract_trading_period(meta, bars)
    return _GS._ok_bars(sym, spec.get("name") or sym, "yahoo", bars, pre_close=pre_close, last_price=_pos_num(meta.get("regularMarketPrice")), sess_start=sess_start, sess_end=sess_end, lunch_gap_min=int(spec.get("lunch_gap_min") or 0))

def parse_sina_snapshots(raw_text: str) -> Dict[str, Dict[str, Any]]:
    """解析 Sina Finance 行情快照文本。"""
    out: Dict[str, Dict[str, Any]] = {}
    for line in str(raw_text or "").splitlines():
        line = line.strip()
        if not line.startswith("var hq_str_") or "=" not in line:
            continue
        lhs, rhs = line.split("=", 1)
        sina_key = lhs[len("var hq_str_"):].strip()
        code, body = _SINA_KEY_TO_CODE.get(sina_key), rhs.strip().rstrip(";").strip().strip('"')
        if not code or not body:
            continue
        parts, price, pre_close, pct_val, date_str, asof_str = body.split(","), None, None, None, "", ""
        if sina_key.startswith("gb_") and len(parts) >= 5:
            price, pct_val, ts_txt = _pos_num(parts[1]), _num(parts[2]), parts[3].strip()
            if len(ts_txt) >= 16:
                date_str, asof_str = ts_txt[:10], ts_txt[11:16]
            pre_close = _pos_num(parts[26]) if len(parts) > 26 else None
            if pre_close is None and price is not None and _num(parts[4]) is not None and price - float(parts[4]) > 0:
                pre_close = price - float(parts[4])
        elif sina_key in ("b_NKY", "b_KOSPI", "znb_KOSPI") and len(parts) >= 10:
            price, pct_val, date_str, asof_str, pre_close = _pos_num(parts[1]), _num(parts[3]), parts[6].strip()[:10], parts[7].strip()[:5], _pos_num(parts[9])
        elif sina_key == "int_nikkei" and len(parts) >= 4:
            if code in out:
                continue
            price, chg, pct_val = _pos_num(parts[1]), _num(parts[2]), _num(parts[3])
            if price is not None and chg is not None and price - chg > 0:
                pre_close = round(price - chg, 4)
        elif sina_key == "hf_NQ" and len(parts) >= 8:
            price, pre_close, asof_str, date_str = _pos_num(parts[0]), _pos_num(parts[7]), parts[6].strip()[:5], (parts[12].strip()[:10] if len(parts) > 12 else "")
        if price is not None and pre_close is not None:
            pct_val = _pct(price, pre_close)
        if (price is None and pct_val is None) or (code in out and sina_key == "znb_KOSPI"):
            continue
        out[code] = {"ok": True, "code": code, "name": SYMBOL_BY_CODE[code]["name"], "source": "sina", "price": price, "pre_close": pre_close, "pct": pct_val, "date": date_str, "asof": asof_str}
    return out

def _pick_asian_target_date(parsed: Dict[str, Dict[str, Any]], now_dt: datetime) -> str:
    dates = [_bjt_dt(parsed[c]["bars"][-1][0]).strftime("%Y-%m-%d") for c in ("^N225", "^KS11") if (parsed.get(c) or {}).get("ok") and parsed[c].get("bars")]
    if dates:
        return max(dates)
    nq = parsed.get("NQ=F")
    if nq and nq.get("ok") and nq.get("bars"):
        for ts, _ in reversed(nq["bars"]):
            if "08:00" <= (dt := _bjt_dt(ts)).strftime("%H:%M") <= "15:00":
                return dt.strftime("%Y-%m-%d")
    return now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d")

def _nq_pre_close_for_date(rec: Dict[str, Any], target_date: str, now_dt: datetime) -> Optional[float]:
    bars: List[Tuple[int, float]] = rec.get("bars") or []
    last_bar_date = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d") if bars else ""
    if rec.get("pre_close") and (target_date == last_bar_date or now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d") == target_date):
        return rec["pre_close"]
    cands = [c for ts, c in bars if _bjt_dt(ts).strftime("%Y-%m-%d") == target_date and "04:50" <= _bjt_dt(ts).strftime("%H:%M") <= "05:59"]
    return cands[-1] if cands else rec.get("pre_close")

def _bars_to_asian_points(bars: Sequence[Tuple[int, float]], pre: Optional[float], target_date: str = "") -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    by_hhmm: Dict[str, float] = {}
    for ts, close in bars:
        dt = _bjt_dt(ts)
        if (not target_date or dt.strftime("%Y-%m-%d") == target_date) and "08:00" <= (hm := dt.strftime("%H:%M")) <= "15:00":
            by_hhmm[hm] = close
    return [{"t": hm, "pct": p} for hm in sorted(by_hhmm) if (p := _pct(by_hhmm[hm], pre)) is not None], by_hhmm

def build_asian_beijing(parsed_yahoo: Dict[str, Dict[str, Any]], sina_map: Dict[str, Dict[str, Any]], now_dt: datetime) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建北京时间 08:00–15:00 亚盘同轴序列与对应标的元数据。"""
    target_date, series, meta_out = _pick_asian_target_date(parsed_yahoo, now_dt), {}, {}
    for code in ASIAN_CODES:
        y, s = parsed_yahoo.get(code), sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars = y["bars"]
            pre = _nq_pre_close_for_date(y, target_date, now_dt) if code == "NQ=F" else y.get("pre_close")
            last_dt = _bjt_dt(bars[-1][0])
            sym_date, last_px, last_hm = last_dt.strftime("%Y-%m-%d"), y.get("last_price"), last_dt.strftime("%H:%M")
            points, by_hhmm = _bars_to_asian_points(bars, pre, target_date)
            if not points and s:
                last_pct, last_px, pre, kw = s.get("pct"), s.get("price") or last_px, s.get("pre_close") or pre, dict(status="stale", source="sina", snapshot_only=True, stale_reason=f"非目标日({sym_date})，展示快照")
            elif sym_date != target_date:
                last_pct, kw = _pct(last_px, pre), dict(status="stale", source=str(y.get("source") or "yahoo"), stale_reason=f"休市/非当日({sym_date})")
            else:
                if by_hhmm:
                    last_hm = max(by_hhmm)
                    last_px = by_hhmm[last_hm]
                last_pct, kw = _pct(last_px, pre), dict(status="ok", source=str(y.get("source") or "yahoo"))
            _put_entry(series, meta_out, code, "points", points, date=sym_date, asof=last_hm, pre_close=pre, last_price=last_px, last_pct=last_pct, **kw)
        else:
            _put_fallback(series, meta_out, code, "points", [], y, s, default_date=target_date)
    return _asian_wrap(target_date, series), meta_out

def _resample_session_to_241(bars: Sequence[Tuple[int, float]], pre_close: Optional[float], sess_start: Optional[int], sess_end: Optional[int], lunch_gap_min: int = 0) -> List[Optional[float]]:
    if not bars or not pre_close or pre_close <= 0.0:
        return [None] * OVERNIGHT_SLOTS
    active = [0.0]
    for i in range(1, len(bars)):
        dt_s = float(bars[i][0] - bars[i - 1][0])
        active.append(active[-1] + max(0.0, 60.0 if dt_s > 900.0 else dt_s))
    actual_span = active[-1]
    if actual_span <= 0.0:
        return [_pct(bars[0][1], pre_close)] + [None] * (OVERNIGHT_SLOTS - 1)
    expected_span = actual_span
    if sess_start is not None and sess_end is not None and sess_end > sess_start:
        sched = float(sess_end - sess_start) - float(max(0, lunch_gap_min) * 60)
        if bars[-1][0] < sess_end - 300 and sched > actual_span:
            expected_span = sched
    fracs, pcts_raw = [min(1.0, max(0.0, at / expected_span)) for at in active], [_pct(c, pre_close) for _, c in bars]
    max_frac, out, j = fracs[-1], [None] * OVERNIGHT_SLOTS, 0
    for i in range(OVERNIGHT_SLOTS):
        tf = i / float(OVERNIGHT_SLOTS - 1)
        if tf > max_frac + 1e-6:
            break
        while j + 1 < len(fracs) and fracs[j + 1] < tf:
            j += 1
        if j + 1 >= len(fracs) or fracs[j + 1] <= fracs[j]:
            out[i] = pcts_raw[j]
        else:
            f0, f1, v0, v1 = fracs[j], fracs[j + 1], pcts_raw[j], pcts_raw[j + 1]
            out[i] = round(v0 + (v1 - v0) * max(0.0, min(1.0, (tf - f0) / (f1 - f0))), 3) if (v0 is not None and v1 is not None) else (v0 if v0 is not None else v1)
    return out

def build_overnight_norm(parsed_yahoo: Dict[str, Dict[str, Any]], sina_map: Dict[str, Dict[str, Any]], existing_meta: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建 0%–100% 交易日进度归一化序列（241 格，与 A 股一一映射）。"""
    series, meta_out = {}, dict(existing_meta)
    for code in OVERNIGHT_CODES:
        y, s = parsed_yahoo.get(code), sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars, pre = y["bars"], y.get("pre_close")
            last_px, last_dt = y.get("last_price") or bars[-1][1], _bjt_dt(bars[-1][0])
            pcts = _resample_session_to_241(bars, pre, y.get("sess_start"), y.get("sess_end"), int(y.get("lunch_gap_min") or 0))
            _put_entry(series, meta_out, code, "pcts", pcts, overwrite_meta=False, status="ok", source=str(y.get("source") or "yahoo"), date=last_dt.strftime("%Y-%m-%d"), asof=last_dt.strftime("%H:%M"), pre_close=pre, last_price=last_px, last_pct=_pct(last_px, pre))
        else:
            _put_fallback(series, meta_out, code, "pcts", [None] * OVERNIGHT_SLOTS, y, s, overwrite_meta=False)
    return {"slot_count": OVERNIGHT_SLOTS, "progress_pct": list(_PROGRESS_PCT), "series": series}, meta_out

def _http_text(http_get: Callable[..., Tuple[int, str]], url: str, *, headers: Dict[str, str], timeout: float, use_proxy: bool, encoding: str, err_prefix: str = "") -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    try:
        status, body = http_get(url, headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)
    except Exception as exc:  # noqa: BLE001
        return None, {"error": f"{err_prefix}{type(exc).__name__}: {exc}"}
    st = int(status or 0)
    return (body, None) if st == 200 else (None, {"error": f"{err_prefix}http_{status}", "http_status": st})

def _fetch_one_yahoo(spec: Dict[str, Any], http_get: Callable[..., Tuple[int, str]]) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    body, err = _http_text(http_get, YAHOO_URL_TPL.format(encoded=spec["encoded"], rng=spec["range"]), headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_S, use_proxy=True, encoding="utf-8")
    return (code, {"ok": False, "code": code, "error": err["error"]}) if err else (code, parse_yahoo_chart(code, body or "", spec))

def _fetch_one_tencent_us(spec: Dict[str, Any], http_get: Callable[..., Tuple[int, str]]) -> Tuple[str, Dict[str, Any]]:
    code, qcode = spec["code"], _GS.TENCENT_US_CODES.get(spec["code"])
    if not qcode:
        return code, {"ok": False, "code": code, "error": "tencent_unsupported"}
    body, err = _http_text(http_get, _GS.TENCENT_US_URL_TPL.format(qcode=qcode), headers={"User-Agent": "Mozilla/5.0"}, timeout=HTTP_TIMEOUT_S, use_proxy=False, encoding="utf-8", err_prefix="tencent_")
    return (code, {"ok": False, "code": code, "error": err["error"]}) if err else (code, _GS.parse_tencent_us_minute(code, body or "", spec))

def _fetch_sina_all(http_get: Callable[..., Tuple[int, str]]) -> Dict[str, Dict[str, Any]]:
    body, err = _http_text(http_get, SINA_URL, headers=SINA_HEADERS, timeout=HTTP_TIMEOUT_S, use_proxy=False, encoding="gb18030")
    return {} if err else parse_sina_snapshots(body or "")

def _run_batch(fn: Callable[..., Tuple[str, Dict[str, Any]]], items: Sequence[Any], timeout: float) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not items:
        return out
    with ThreadPoolExecutor(max_workers=len(items)) as pool:
        for fut in [pool.submit(fn, it) for it in items]:
            try:
                code, res = fut.result(timeout=timeout)
                out[code] = res
            except Exception:  # noqa: BLE001
                pass
    return out

def _safe_fut(fut: Any, timeout: float, default: Any) -> Any:
    try:
        return (fut.result(timeout=timeout) or default) if fut is not None else default
    except Exception:  # noqa: BLE001
        return default

def _fetch_live_doc(ctx: Any, *, http_get: Any, ex_fetch: Any, prefer_domestic: Optional[bool], now_dt: datetime, mono: Callable[[], float], eff_ttl: float) -> Dict[str, Any]:
    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else getattr(quotes, "http_get_text", None)
    ex_getter = ex_fetch if ex_fetch is not None else getattr(quotes, "global_ex_ticks", None)
    domestic_mode = bool(prefer_domestic) if prefer_domestic is not None else (ctx is not None or ex_fetch is not None)
    parsed_curves, sina_map, ex_raw = {}, {}, {}

    if domestic_mode:
        asian_specs = [s for s in SYMBOLS if s["code"] in ASIAN_CODES]
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_ex = pool.submit(ex_getter, _GS.ELTDX_FETCH_CODES) if callable(ex_getter) else None
            f_sina = pool.submit(_fetch_sina_all, getter) if callable(getter) else None
            f_asian = [pool.submit(_fetch_one_yahoo, sp, getter) for sp in asian_specs] if callable(getter) else []
            ex_raw, sina_map = _safe_fut(f_ex, HTTP_TIMEOUT_S, {}), _safe_fut(f_sina, HTTP_TIMEOUT_S + 1.0, {})
            for fut in f_asian:
                if (pair := _safe_fut(fut, HTTP_TIMEOUT_S + 1.5, None)):
                    parsed_curves[pair[0]] = pair[1]
        missing_us = []
        for sp in (s for s in SYMBOLS if s["code"] in _GS.ELTDX_US_CODES):
            rec = _GS.parse_eltdx_us_record(sp["code"], ex_raw.get(_GS.ELTDX_US_CODES[sp["code"]]), sp, now_dt)
            if rec.get("ok"): parsed_curves[sp["code"]] = rec
            else: missing_us.append(sp)
        if missing_us and callable(getter):
            parsed_curves.update({c: r for c, r in _run_batch(lambda sp: _fetch_one_tencent_us(sp, getter), missing_us, HTTP_TIMEOUT_S + 1.0).items() if r.get("ok")})
            if (still := [sp for sp in missing_us if not (parsed_curves.get(sp["code"]) or {}).get("ok")]):
                parsed_curves.update(_run_batch(lambda sp: _fetch_one_yahoo(sp, getter), still, HTTP_TIMEOUT_S + 1.5))
        for code in ("^N225", "^KS11"):
            if not (parsed_curves.get(code) or {}).get("ok") and ex_raw and (fb := _GS.parse_eltdx_asian_fallback(code, ex_raw, SYMBOL_BY_CODE[code], now_dt)).get("ok"):
                parsed_curves[code] = fb
    elif callable(getter):
        parsed_curves.update(_run_batch(lambda sp: _fetch_one_yahoo(sp, getter), SYMBOLS, HTTP_TIMEOUT_S + 1.5))
        if any(not (parsed_curves.get(s["code"]) or {}).get("ok") for s in SYMBOLS):
            sina_map = _fetch_sina_all(getter)

    err_txt = "http_get_unavailable" if not callable(getter) else "timeout"
    for sp in SYMBOLS:
        parsed_curves.setdefault(sp["code"], {"ok": False, "code": sp["code"], "error": err_txt})
    asian_beijing, meta_map = build_asian_beijing(parsed_curves, sina_map, now_dt)
    if domestic_mode and sina_map:
        _GS.stitch_sina_realtime(asian_beijing, meta_map, sina_map, now_dt)
    overnight_norm, meta_map = build_overnight_norm(parsed_curves, sina_map, meta_map)
    any_ok = any(m.get("status") in ("ok", "stale") for m in meta_map.values())
    doc: Dict[str, Any] = {"ok": any_ok, "asof": now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d %H:%M:%S"), "cache_ttl_s": int(eff_ttl), "cached": False, "symbols": meta_map, "asian_beijing": asian_beijing, "overnight_norm": overnight_norm}
    if any_ok:
        with _CACHE_LOCK: _CACHE["at"], _CACHE["doc"] = float(mono()), doc
        _cache_io(ctx, True, CACHE_DISK_NAME, {"v": 1, "saved_ts": time.time(), "doc": doc})
    return doc

def _spawn_bg_refresh(ctx: Any, **kw: Any) -> None:
    with _CACHE_LOCK:
        if _CACHE.get("bg_refreshing"): return
        _CACHE["bg_refreshing"] = True
    def _worker() -> None:
        try: _fetch_live_doc(ctx, now_dt=datetime.now(TZ_BJT), **kw)
        except Exception: pass  # noqa: BLE001
        finally:
            with _CACHE_LOCK: _CACHE["bg_refreshing"] = False
    threading.Thread(target=_worker, name="intraday-global-swr", daemon=True).start()

def fetch_global_indices(
    ctx: Any = None, *, http_get: Any = None, ex_fetch: Any = None, prefer_domestic: Optional[bool] = None,
    force: bool = False, now: Optional[datetime] = None, monotonic_now: Optional[Callable[[], float]] = None, allow_swr: Optional[bool] = None,
) -> Dict[str, Any]:
    """并发拉取美日韩 6 只核心外盘指数并输出双序列（含分级 TTL、盘后落盘与 SWR 后台刷新）。"""
    mono = monotonic_now or time.monotonic
    t_mono, now_dt = float(mono()), (now if isinstance(now, datetime) else datetime.now(TZ_BJT))
    eff_ttl = _effective_ttl(ctx, now_dt)
    swr_on = bool(allow_swr) if allow_swr is not None else (ctx is not None and http_get is None and ex_fetch is None)
    bg_kw = dict(http_get=http_get, ex_fetch=ex_fetch, prefer_domestic=prefer_domestic, mono=mono, eff_ttl=eff_ttl)
    if not force:
        with _CACHE_LOCK: cached, cached_at = _CACHE.get("doc"), float(_CACHE.get("at") or 0.0)
        if cached is not None:
            age = max(0.0, t_mono - cached_at)
            if age < eff_ttl: return {**cached, "cached": True}
            if swr_on and age < STALE_MAX_S:
                _spawn_bg_refresh(ctx, **bg_kw)
                return {**cached, "cached": True}
        elif swr_on and isinstance(raw := _cache_io(ctx, False, CACHE_DISK_NAME), dict) and raw.get("v") == 1:
            disk_doc, saved_ts = raw.get("doc"), _num(raw.get("saved_ts"))
            if isinstance(disk_doc, dict) and disk_doc.get("ok") and saved_ts is not None and (saved_age := max(0.0, time.time() - saved_ts)) < STALE_MAX_S:
                with _CACHE_LOCK: _CACHE["doc"], _CACHE["at"] = disk_doc, t_mono - saved_age
                if saved_age >= eff_ttl: _spawn_bg_refresh(ctx, **bg_kw)
                return {**disk_doc, "cached": True}
    return _fetch_live_doc(ctx, now_dt=now_dt, **bg_kw)

def preload_replay_global_indices(d8: str, ctx: Any = None, *, http_get: Any = None, ex_kline: Any = None, force: bool = False) -> Dict[str, Any]:
    return _GR.preload_replay(sys.modules[__name__], _GS, d8, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force)

def slice_replay_global_indices(bundle: Dict[str, Any], as_of_date: str, as_of_time: str = "15:00:00") -> Dict[str, Any]:
    return _GR.slice_replay(sys.modules[__name__], bundle, as_of_date, as_of_time)

def fetch_replay_global_indices(ctx: Any, as_of_date: str, as_of_time: str = "15:00:00", *, force: bool = False, http_get: Any = None, ex_kline: Any = None) -> Dict[str, Any]:
    if not (d8 := _norm_d8(as_of_date)):
        return {"ok": False, "replay": True, "error": "invalid_replay_date", "symbols": {}}
    return _GR.slice_replay(sys.modules[__name__], _GR.get_replay_bundle(sys.modules[__name__], _GS, d8, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force), d8, as_of_time)
