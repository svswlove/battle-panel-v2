# -*- coding: utf-8 -*-
"""美日韩外盘分时代理：国内直连主源（eltdx 7727 + 腾讯美股分时 + 新浪 0 秒实时）+ Yahoo 官方补全 + 分级缓存。"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_GS = load_sibling_module(__file__, __package__ or "", "intraday", "global_sources")
_num, _pos_num, _pct = _GS._num, _GS._pos_num, _GS._pct

TZ_BJT = timezone(timedelta(hours=8))
CACHE_TTL_S, CACHE_TTL_POSTCLOSE_S, CACHE_TTL_WEEKEND_S, STALE_MAX_S = 30.0, 300.0, 3600.0, 86400.0
CACHE_DISK_NAME, REPLAY_DISK_PREFIX, REPLAY_CACHE_MAX_DAYS = "global_indices_v1", "global_indices_replay_v1_", 16
HTTP_TIMEOUT_S, OVERNIGHT_SLOTS = 5.0, 241

YAHOO_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1m&range={rng}"
YAHOO_HIST_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?period1={p1}&period2={p2}&interval={iv}"
SINA_URL = "https://hq.sinajs.cn/list=gb_ixic,gb_inx,gb_dji,b_NKY,b_KOSPI,znb_KOSPI,hf_NQ"
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

SYMBOLS: Tuple[Dict[str, Any], ...] = (
    {"code": "^N225", "name": "日经225", "encoded": "%5EN225", "range": "1d",
     "sina_key": "b_NKY", "sina_aliases": ("b_NKY", "int_nikkei"), "group": "asian", "lunch_gap_min": 60},
    {"code": "^KS11", "name": "韩国KOSPI", "encoded": "%5EKS11", "range": "1d",
     "sina_key": "b_KOSPI", "sina_aliases": ("b_KOSPI", "znb_KOSPI"), "group": "asian", "lunch_gap_min": 0},
    {"code": "NQ=F", "name": "纳指期货", "encoded": "NQ%3DF", "range": "5d",
     "sina_key": "hf_NQ", "sina_aliases": ("hf_NQ",), "group": "asian", "lunch_gap_min": 0},
    {"code": "^IXIC", "name": "纳斯达克", "encoded": "%5EIXIC", "range": "1d",
     "sina_key": "gb_ixic", "sina_aliases": ("gb_ixic",), "group": "us", "lunch_gap_min": 0},
    {"code": "^GSPC", "name": "标普500", "encoded": "%5EGSPC", "range": "1d",
     "sina_key": "gb_inx", "sina_aliases": ("gb_inx",), "group": "us", "lunch_gap_min": 0},
    {"code": "^DJI", "name": "道琼斯", "encoded": "%5EDJI", "range": "1d",
     "sina_key": "gb_dji", "sina_aliases": ("gb_dji",), "group": "us", "lunch_gap_min": 0},
)
SYMBOL_BY_CODE: Dict[str, Dict[str, Any]] = {s["code"]: s for s in SYMBOLS}
ASIAN_CODES: Tuple[str, ...] = ("^N225", "^KS11", "NQ=F")
OVERNIGHT_CODES: Tuple[str, ...] = ("^IXIC", "^GSPC", "^DJI", "^N225", "^KS11")
_PROGRESS_PCT: List[float] = [round(i * 100.0 / float(OVERNIGHT_SLOTS - 1), 2) for i in range(OVERNIGHT_SLOTS)]
_ASIAN_SLOTS: List[str] = ["%02d:%02d" % (m // 60, m % 60) for m in range(8 * 60, 15 * 60 + 1)]
_SINA_KEY_TO_CODE: Dict[str, str] = {ak: s["code"] for s in SYMBOLS for ak in (s.get("sina_aliases") or (s["sina_key"],))}

_CACHE_LOCK, _REPLAY_LOCK = threading.Lock(), threading.Lock()
_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None, "bg_refreshing": False}
_REPLAY_CACHE: Dict[str, Dict[str, Any]] = {}


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.update(at=0.0, doc=None, bg_refreshing=False)
    with _REPLAY_LOCK:
        _REPLAY_CACHE.clear()
    _GS.clear_rolling()


def _bjt_dt(ts_sec: float) -> datetime:
    return datetime.fromtimestamp(float(ts_sec), tz=TZ_BJT)


def _norm_d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""


def _effective_ttl(ctx: Any, now_dt: datetime) -> float:
    if ctx is None:
        return CACHE_TTL_S
    now_bjt = now_dt.astimezone(TZ_BJT)
    if (now_bjt.weekday() == 5 and now_bjt.hour >= 6) or now_bjt.weekday() == 6:
        return CACHE_TTL_WEEKEND_S
    fn = getattr(getattr(ctx, "trade_clock", None), "postclose", None)
    if callable(fn):
        try:
            if fn():
                return CACHE_TTL_POSTCLOSE_S
        except Exception:  # noqa: BLE001
            pass
    return CACHE_TTL_S


def _cache_io(ctx: Any, write: bool, name: str, payload: Any = None) -> Any:
    fn = getattr(ctx, "cache_write" if write else "cache_read", None) if ctx is not None else None
    if not callable(fn):
        return None
    try:
        return fn(name, payload) if write else fn(name)
    except Exception:  # noqa: BLE001
        return None


def _put_entry(
    series: Dict[str, Dict[str, Any]], meta_map: Dict[str, Dict[str, Any]],
    code: str, series_key: str, series_val: Any, *, overwrite_meta: bool = True,
    round_prices: bool = True, **kw: Any,
) -> None:
    pre, px = kw.get("pre_close"), kw.get("last_price")
    entry = {
        "code": code, "name": SYMBOL_BY_CODE[code]["name"],
        "status": kw.get("status", "error"), "source": kw.get("source", "none"),
        "snapshot_only": kw.get("snapshot_only", False),
        "date": kw.get("date", ""), "asof": kw.get("asof", ""),
        "pre_close": (round(pre, 4) if pre else None) if round_prices else pre,
        "last_price": (round(px, 4) if px else None) if round_prices else px,
        "last_pct": kw.get("last_pct"), "stale_reason": kw.get("stale_reason", ""),
        "error": kw.get("error", ""), series_key: series_val,
    }
    series[code] = entry
    if overwrite_meta or code not in meta_map:
        meta_map[code] = {k: v for k, v in entry.items() if k != series_key}


def _asian_wrap(date_iso: str, series: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "start": "08:00", "end": "15:00", "a_share_start": "09:30", "a_share_end": "15:00",
        "lunch_start": "11:30", "lunch_end": "13:00", "date": date_iso,
        "slots": list(_ASIAN_SLOTS), "series": series,
    }


def _extract_trading_period(meta: Dict[str, Any], bars: List[Tuple[int, float]]) -> Tuple[Optional[int], Optional[int]]:
    if not bars:
        return None, None
    b0, b1 = bars[0][0], bars[-1][0]
    cands: List[Tuple[int, int]] = []
    tp = meta.get("tradingPeriods")
    if isinstance(tp, list):
        for group in tp:
            for it in (group if isinstance(group, list) else [group]):
                if isinstance(it, dict) and it.get("start") and it.get("end"):
                    cands.append((int(it["start"]), int(it["end"])))
    cur_reg = (meta.get("currentTradingPeriod") or {}).get("regular")
    if isinstance(cur_reg, dict) and cur_reg.get("start") and cur_reg.get("end"):
        cands.append((int(cur_reg["start"]), int(cur_reg["end"])))
    for s, e in cands:
        if e > s and b0 >= s - 3600 and b1 <= e + 3600:
            return s, e
    return None, None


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
        msg = err.get("description") or err.get("code") or str(err) if isinstance(err, dict) else str(err)
        return {"ok": False, "code": sym, "error": f"yahoo_error:{msg}"}
    results = chart.get("result") or []
    if not results or not isinstance(results[0], dict):
        return {"ok": False, "code": sym, "error": "empty_result"}

    res = results[0]
    meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
    quote_list = (res.get("indicators") or {}).get("quote") or [{}]
    closes = (quote_list[0].get("close") if quote_list and isinstance(quote_list[0], dict) else None) or []
    bars = sorted(
        ((int(t), c) for ts_v, c_v in zip(res.get("timestamp") or [], closes)
         if (t := _num(ts_v)) is not None and (c := _pos_num(c_v)) is not None),
        key=lambda x: x[0],
    )
    if not bars:
        return {"ok": False, "code": sym, "error": "no_bars"}
    pre_close = (
        _pos_num(meta.get("previousClose"))
        or _pos_num(meta.get("regularMarketPreviousClose"))
        or _pos_num(meta.get("chartPreviousClose"))
    )
    sess_start, sess_end = _extract_trading_period(meta, bars)
    return _GS._ok_bars(
        sym, spec.get("name") or sym, "yahoo", bars, pre_close=pre_close,
        last_price=_pos_num(meta.get("regularMarketPrice")),
        sess_start=sess_start, sess_end=sess_end, lunch_gap_min=int(spec.get("lunch_gap_min") or 0),
    )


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
        parts = body.split(",")
        price = pre_close = pct_val = None
        date_str = asof_str = ""
        if sina_key.startswith("gb_") and len(parts) >= 5:
            price, pct_val = _pos_num(parts[1]), _num(parts[2])
            ts_txt = parts[3].strip()
            if len(ts_txt) >= 16:
                date_str, asof_str = ts_txt[:10], ts_txt[11:16]
            pre_close = _pos_num(parts[26]) if len(parts) > 26 else None
            if pre_close is None and price is not None and _num(parts[4]) is not None and price - float(parts[4]) > 0:
                pre_close = price - float(parts[4])
        elif sina_key in ("b_NKY", "b_KOSPI", "znb_KOSPI") and len(parts) >= 10:
            price, pct_val, date_str, asof_str, pre_close = (
                _pos_num(parts[1]), _num(parts[3]), parts[6].strip()[:10], parts[7].strip()[:5], _pos_num(parts[9])
            )
        elif sina_key == "int_nikkei" and len(parts) >= 4:
            if code in out:
                continue
            price, chg, pct_val = _pos_num(parts[1]), _num(parts[2]), _num(parts[3])
            if price is not None and chg is not None and price - chg > 0:
                pre_close = round(price - chg, 4)
        elif sina_key == "hf_NQ" and len(parts) >= 8:
            price, pre_close, asof_str = _pos_num(parts[0]), _pos_num(parts[7]), parts[6].strip()[:5]
            date_str = parts[12].strip()[:10] if len(parts) > 12 else ""

        if price is not None and pre_close is not None:
            pct_val = _pct(price, pre_close)
        if (price is None and pct_val is None) or (code in out and sina_key == "znb_KOSPI"):
            continue
        out[code] = {
            "ok": True, "code": code, "name": SYMBOL_BY_CODE[code]["name"], "source": "sina",
            "price": price, "pre_close": pre_close, "pct": pct_val, "date": date_str, "asof": asof_str,
        }
    return out


def _pick_asian_target_date(parsed: Dict[str, Dict[str, Any]], now_dt: datetime) -> str:
    dates = [
        _bjt_dt(parsed[c]["bars"][-1][0]).strftime("%Y-%m-%d")
        for c in ("^N225", "^KS11") if (parsed.get(c) or {}).get("ok") and parsed[c].get("bars")
    ]
    if dates:
        return max(dates)
    nq = parsed.get("NQ=F")
    if nq and nq.get("ok") and nq.get("bars"):
        for ts, _ in reversed(nq["bars"]):
            dt = _bjt_dt(ts)
            if "08:00" <= dt.strftime("%H:%M") <= "15:00":
                return dt.strftime("%Y-%m-%d")
    return now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d")


def _nq_pre_close_for_date(rec: Dict[str, Any], target_date: str, now_dt: datetime) -> Optional[float]:
    bars: List[Tuple[int, float]] = rec.get("bars") or []
    last_bar_date = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d") if bars else ""
    now_bjt = now_dt.astimezone(TZ_BJT)
    if rec.get("pre_close") and (
        target_date == last_bar_date or now_bjt.strftime("%Y-%m-%d") == target_date
        or (now_bjt.strftime("%H:%M") < "06:00" and last_bar_date == target_date)
    ):
        return rec["pre_close"]
    cands = [c for ts, c in bars if _bjt_dt(ts).strftime("%Y-%m-%d") == target_date and "04:50" <= _bjt_dt(ts).strftime("%H:%M") <= "05:59"]
    return cands[-1] if cands else rec.get("pre_close")


def _bars_to_asian_points(
    bars: Sequence[Tuple[int, float]], pre: Optional[float], target_date: str = "",
) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    by_hhmm: Dict[str, float] = {}
    for ts, close in bars:
        dt = _bjt_dt(ts)
        if target_date and dt.strftime("%Y-%m-%d") != target_date:
            continue
        hm = dt.strftime("%H:%M")
        if "08:00" <= hm <= "15:00":
            by_hhmm[hm] = close
    return [{"t": hm, "pct": p} for hm in sorted(by_hhmm) if (p := _pct(by_hhmm[hm], pre)) is not None], by_hhmm


def build_asian_beijing(
    parsed_yahoo: Dict[str, Dict[str, Any]], sina_map: Dict[str, Dict[str, Any]], now_dt: datetime,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建北京时间 08:00–15:00 亚盘同轴序列与对应标的元数据。"""
    target_date = _pick_asian_target_date(parsed_yahoo, now_dt)
    series, meta_out = {}, {}
    for code in ASIAN_CODES:
        y, s = parsed_yahoo.get(code), sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars = y["bars"]
            pre = _nq_pre_close_for_date(y, target_date, now_dt) if code == "NQ=F" else y.get("pre_close")
            sym_date, last_px, last_hm = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d"), y.get("last_price"), _bjt_dt(bars[-1][0]).strftime("%H:%M")
            points, by_hhmm = _bars_to_asian_points(bars, pre, target_date)
            if not points and s:
                last_pct, last_px, pre = s.get("pct"), s.get("price") or last_px, s.get("pre_close") or pre
                kw = dict(status="stale", source="sina", snapshot_only=True, stale_reason=f"非目标日({sym_date})，展示快照")
            elif sym_date != target_date:
                last_pct = _pct(last_px, pre)
                kw = dict(status="stale", source=str(y.get("source") or "yahoo"), stale_reason=f"休市/非当日({sym_date})")
            else:
                if by_hhmm:
                    last_hm = max(by_hhmm)
                    last_px = by_hhmm[last_hm]
                last_pct = _pct(last_px, pre)
                kw = dict(status="ok", source=str(y.get("source") or "yahoo"))
            _put_entry(series, meta_out, code, "points", points, date=sym_date, asof=last_hm, pre_close=pre, last_price=last_px, last_pct=last_pct, **kw)
        elif s and s.get("ok"):
            _put_entry(
                series, meta_out, code, "points", [], status="stale", source="sina", snapshot_only=True,
                date=s.get("date") or target_date, asof=s.get("asof") or "",
                pre_close=s.get("pre_close"), last_price=s.get("price"), last_pct=s.get("pct"),
                stale_reason="Yahoo不可用，回退新浪快照", error=(y or {}).get("error") or "yahoo_unavailable", round_prices=False,
            )
        else:
            _put_entry(series, meta_out, code, "points", [], error=(y or {}).get("error") or "fetch_failed")
    return _asian_wrap(target_date, series), meta_out


def _resample_session_to_241(
    bars: Sequence[Tuple[int, float]], pre_close: Optional[float],
    sess_start: Optional[int], sess_end: Optional[int], lunch_gap_min: int = 0,
) -> List[Optional[float]]:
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
    fracs = [min(1.0, max(0.0, at / expected_span)) for at in active]
    pcts_raw, max_frac = [_pct(c, pre_close) for _, c in bars], fracs[-1]
    out: List[Optional[float]] = [None] * OVERNIGHT_SLOTS
    j = 0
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


def build_overnight_norm(
    parsed_yahoo: Dict[str, Dict[str, Any]], sina_map: Dict[str, Dict[str, Any]], existing_meta: Dict[str, Dict[str, Any]],
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建 0%–100% 交易日进度归一化序列（241 格，与 A 股一一映射）。"""
    series, meta_out = {}, dict(existing_meta)
    for code in OVERNIGHT_CODES:
        y, s = parsed_yahoo.get(code), sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars, pre = y["bars"], y.get("pre_close")
            last_px, last_dt = y.get("last_price") or bars[-1][1], _bjt_dt(bars[-1][0])
            pcts = _resample_session_to_241(bars, pre, y.get("sess_start"), y.get("sess_end"), int(y.get("lunch_gap_min") or 0))
            _put_entry(
                series, meta_out, code, "pcts", pcts, overwrite_meta=False, status="ok",
                source=str(y.get("source") or "yahoo"), date=last_dt.strftime("%Y-%m-%d"),
                asof=last_dt.strftime("%H:%M"), pre_close=pre, last_price=last_px, last_pct=_pct(last_px, pre),
            )
        elif s and s.get("ok"):
            _put_entry(
                series, meta_out, code, "pcts", [None] * OVERNIGHT_SLOTS, overwrite_meta=False,
                status="stale", source="sina", snapshot_only=True, date=s.get("date") or "", asof=s.get("asof") or "",
                pre_close=s.get("pre_close"), last_price=s.get("price"), last_pct=s.get("pct"),
                stale_reason="Yahoo不可用，回退新浪快照", error=(y or {}).get("error") or "yahoo_unavailable", round_prices=False,
            )
        else:
            _put_entry(series, meta_out, code, "pcts", [None] * OVERNIGHT_SLOTS, overwrite_meta=False, error=(y or {}).get("error") or "fetch_failed")
    return {"slot_count": OVERNIGHT_SLOTS, "progress_pct": list(_PROGRESS_PCT), "series": series}, meta_out


def _http_text(
    http_get: Callable[..., Tuple[int, str]], url: str, *,
    headers: Dict[str, str], timeout: float, use_proxy: bool, encoding: str, err_prefix: str = "",
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    try:
        status, body = http_get(url, headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)
    except Exception as exc:  # noqa: BLE001
        return None, {"error": f"{err_prefix}{type(exc).__name__}: {exc}"}
    st = int(status or 0)
    return (body, None) if st == 200 else (None, {"error": f"{err_prefix}http_{status}", "http_status": st})


def _fetch_one_yahoo(spec: Dict[str, Any], http_get: Callable[..., Tuple[int, str]]) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    body, err = _http_text(
        http_get, YAHOO_URL_TPL.format(encoded=spec["encoded"], rng=spec["range"]),
        headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_S, use_proxy=True, encoding="utf-8",
    )
    return (code, {"ok": False, "code": code, "error": err["error"]}) if err else (code, parse_yahoo_chart(code, body or "", spec))


def _fetch_one_tencent_us(spec: Dict[str, Any], http_get: Callable[..., Tuple[int, str]]) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    qcode = _GS.TENCENT_US_CODES.get(code)
    if not qcode:
        return code, {"ok": False, "code": code, "error": "tencent_unsupported"}
    body, err = _http_text(
        http_get, _GS.TENCENT_US_URL_TPL.format(qcode=qcode), headers={"User-Agent": "Mozilla/5.0"},
        timeout=HTTP_TIMEOUT_S, use_proxy=False, encoding="utf-8", err_prefix="tencent_",
    )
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


def _fetch_live_doc(
    ctx: Any, *, http_get: Any, ex_fetch: Any, prefer_domestic: Optional[bool],
    now_dt: datetime, mono: Callable[[], float], eff_ttl: float,
) -> Dict[str, Any]:
    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else getattr(quotes, "http_get_text", None)
    ex_getter = ex_fetch if ex_fetch is not None else getattr(quotes, "global_ex_ticks", None)
    domestic_mode = bool(prefer_domestic) if prefer_domestic is not None else (ctx is not None or ex_fetch is not None)

    parsed_curves: Dict[str, Dict[str, Any]] = {}
    sina_map: Dict[str, Dict[str, Any]] = {}
    ex_raw: Dict[str, Dict[str, Any]] = {}

    if domestic_mode:
        asian_specs = [s for s in SYMBOLS if s["code"] in ASIAN_CODES]
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_ex = pool.submit(ex_getter, _GS.ELTDX_FETCH_CODES) if callable(ex_getter) else None
            f_sina = pool.submit(_fetch_sina_all, getter) if callable(getter) else None
            f_asian_y = [pool.submit(_fetch_one_yahoo, spec, getter) for spec in asian_specs] if callable(getter) else []
            if f_ex is not None:
                try:
                    ex_raw = f_ex.result(timeout=HTTP_TIMEOUT_S) or {}
                except Exception:  # noqa: BLE001
                    pass
            if f_sina is not None:
                try:
                    sina_map = f_sina.result(timeout=HTTP_TIMEOUT_S + 1.0) or {}
                except Exception:  # noqa: BLE001
                    pass
            for fut in f_asian_y:
                try:
                    code, res = fut.result(timeout=HTTP_TIMEOUT_S + 1.5)
                    parsed_curves[code] = res
                except Exception:  # noqa: BLE001
                    pass

        missing_us = []
        for spec in (s for s in SYMBOLS if s["code"] in _GS.ELTDX_US_CODES):
            code = spec["code"]
            rec = _GS.parse_eltdx_us_record(code, ex_raw.get(_GS.ELTDX_US_CODES[code]), spec, now_dt)
            if rec.get("ok"):
                parsed_curves[code] = rec
            else:
                missing_us.append(spec)
        if missing_us and callable(getter):
            for code, res in _run_batch(lambda sp: _fetch_one_tencent_us(sp, getter), missing_us, HTTP_TIMEOUT_S + 1.0).items():
                if res.get("ok"):
                    parsed_curves[code] = res
            still = [sp for sp in missing_us if not (parsed_curves.get(sp["code"]) or {}).get("ok")]
            if still:
                parsed_curves.update(_run_batch(lambda sp: _fetch_one_yahoo(sp, getter), still, HTTP_TIMEOUT_S + 1.5))

        for code in ("^N225", "^KS11"):
            if not (parsed_curves.get(code) or {}).get("ok") and ex_raw:
                fb = _GS.parse_eltdx_asian_fallback(code, ex_raw, SYMBOL_BY_CODE[code], now_dt)
                if fb.get("ok"):
                    parsed_curves[code] = fb
    elif callable(getter):
        parsed_curves.update(_run_batch(lambda sp: _fetch_one_yahoo(sp, getter), SYMBOLS, HTTP_TIMEOUT_S + 1.5))
        if any(not (parsed_curves.get(s["code"]) or {}).get("ok") for s in SYMBOLS):
            sina_map = _fetch_sina_all(getter)

    err_txt = "http_get_unavailable" if not callable(getter) else "timeout"
    for spec in SYMBOLS:
        parsed_curves.setdefault(spec["code"], {"ok": False, "code": spec["code"], "error": err_txt})

    asian_beijing, meta_map = build_asian_beijing(parsed_curves, sina_map, now_dt)
    if domestic_mode and sina_map:
        _GS.stitch_sina_realtime(asian_beijing, meta_map, sina_map, now_dt)
    overnight_norm, meta_map = build_overnight_norm(parsed_curves, sina_map, meta_map)

    any_ok = any(m.get("status") in ("ok", "stale") for m in meta_map.values())
    doc: Dict[str, Any] = {
        "ok": any_ok, "asof": now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d %H:%M:%S"),
        "cache_ttl_s": int(eff_ttl), "cached": False,
        "symbols": meta_map, "asian_beijing": asian_beijing, "overnight_norm": overnight_norm,
    }
    if any_ok:
        with _CACHE_LOCK:
            _CACHE["at"], _CACHE["doc"] = float(mono()), doc
        _cache_io(ctx, True, CACHE_DISK_NAME, {"v": 1, "saved_ts": time.time(), "doc": doc})
    return doc


def _spawn_bg_refresh(ctx: Any, **kw: Any) -> None:
    with _CACHE_LOCK:
        if _CACHE.get("bg_refreshing"):
            return
        _CACHE["bg_refreshing"] = True

    def _worker() -> None:
        try:
            _fetch_live_doc(ctx, now_dt=datetime.now(TZ_BJT), **kw)
        except Exception:  # noqa: BLE001
            pass
        finally:
            with _CACHE_LOCK:
                _CACHE["bg_refreshing"] = False

    threading.Thread(target=_worker, name="intraday-global-swr", daemon=True).start()


def fetch_global_indices(
    ctx: Any = None, *, http_get: Any = None, ex_fetch: Any = None,
    prefer_domestic: Optional[bool] = None, force: bool = False,
    now: Optional[datetime] = None, monotonic_now: Optional[Callable[[], float]] = None,
    allow_swr: Optional[bool] = None,
) -> Dict[str, Any]:
    """并发拉取美日韩 6 只核心外盘指数并输出双序列（含分级 TTL、盘后落盘与 SWR 后台刷新）。"""
    mono = monotonic_now or time.monotonic
    t_mono = float(mono())
    now_dt = now if isinstance(now, datetime) else datetime.now(TZ_BJT)
    eff_ttl = _effective_ttl(ctx, now_dt)
    swr_on = bool(allow_swr) if allow_swr is not None else (ctx is not None and http_get is None and ex_fetch is None)
    bg_kw = dict(http_get=http_get, ex_fetch=ex_fetch, prefer_domestic=prefer_domestic, mono=mono, eff_ttl=eff_ttl)

    if not force:
        with _CACHE_LOCK:
            cached, cached_at = _CACHE.get("doc"), float(_CACHE.get("at") or 0.0)
        if cached is not None:
            age = max(0.0, t_mono - cached_at)
            if age < eff_ttl:
                return {**cached, "cached": True}
            if swr_on and age < STALE_MAX_S:
                _spawn_bg_refresh(ctx, **bg_kw)
                return {**cached, "cached": True}
        elif swr_on:
            raw = _cache_io(ctx, False, CACHE_DISK_NAME)
            if isinstance(raw, dict) and raw.get("v") == 1:
                disk_doc, saved_ts = raw.get("doc"), _num(raw.get("saved_ts"))
                if isinstance(disk_doc, dict) and disk_doc.get("ok") and saved_ts is not None:
                    saved_age = max(0.0, time.time() - saved_ts)
                    if saved_age < STALE_MAX_S:
                        with _CACHE_LOCK:
                            _CACHE["doc"], _CACHE["at"] = disk_doc, t_mono - saved_age
                        if saved_age >= eff_ttl:
                            _spawn_bg_refresh(ctx, **bg_kw)
                        return {**disk_doc, "cached": True}

    return _fetch_live_doc(ctx, now_dt=now_dt, **bg_kw)


# ---------------------------------------------------------------- 历史回放外盘（严格因果 + 双级缓存）

def _norm_hms(raw: Any, default: str = "15:00:00") -> str:
    s = str(raw or "").strip()
    if not s:
        return default
    parts = s.split(":")
    try:
        hh = max(0, min(23, int(parts[0])))
        mm = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
        ss = max(0, min(59, int(parts[2]))) if len(parts) > 2 else 0
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    except ValueError:
        return default


def _fetch_one_yahoo_hist(
    spec: Dict[str, Any], p1: int, p2: int, iv: str, http_get: Callable[..., Tuple[int, str]],
) -> Dict[str, Any]:
    code = spec["code"]
    body, err = _http_text(
        http_get, YAHOO_HIST_URL_TPL.format(encoded=spec["encoded"], p1=int(p1), p2=int(p2), iv=iv),
        headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_S + 2.0, use_proxy=True, encoding="utf-8",
    )
    return {"ok": False, "code": code, **err} if err else parse_yahoo_chart(code, body or "", spec)


def _replay_rec(code: str, spec: Dict[str, Any], ok: bool, **kw: Any) -> Dict[str, Any]:
    return {
        "ok": ok, "code": code, "name": spec["name"],
        "source": kw.get("source", "none"), "degraded_daily": kw.get("degraded_daily", False),
        "pre_close": kw.get("pre_close"),
        "bars": [[int(t), float(c)] for t, c in kw.get("bars", ())],
        "sess_start": kw.get("sess_start"), "sess_end": kw.get("sess_end"),
        "lunch_gap_min": kw.get("lunch_gap_min", 0), "sym_date": kw.get("sym_date", ""),
        "error": kw.get("error", ""),
    }


def _select_replay_session(code: str, parsed: Dict[str, Any], target_iso: str, is_us: bool) -> Dict[str, Any]:
    bars: List[Tuple[int, float]] = list(parsed.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed.get("error") or "no_bars"}
    target_day = datetime.strptime(target_iso, "%Y-%m-%d").replace(tzinfo=TZ_BJT)
    spec = SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})
    src = str(parsed.get("source") or "yahoo")

    if is_us:
        causal = [b for b in bars if b[0] <= int((target_day + timedelta(hours=8, minutes=30)).timestamp())]
        if not causal:
            return {"ok": False, "code": code, "error": "no_overnight_us_bars"}
        sessions: List[List[Tuple[int, float]]] = [[causal[0]]]
        for it in causal[1:]:
            (sessions.append([it]) if it[0] - sessions[-1][-1][0] > 6 * 3600 else sessions[-1].append(it))
        picked = sessions[-1]
        pre = sessions[-2][-1][1] if len(sessions) >= 2 else parsed.get("pre_close")
        return _replay_rec(
            code, spec, True, source=src, pre_close=float(pre) if (pre and pre > 0) else float(picked[0][1]),
            bars=picked, sess_start=int(picked[0][0]), sess_end=int(picked[0][0]) + 390 * 60,
            sym_date=_bjt_dt(picked[-1][0]).strftime("%Y-%m-%d"),
        )

    if code == "NQ=F":
        day_bars = [b for b in bars if _bjt_dt(b[0]).strftime("%Y-%m-%d") == target_iso and "08:00" <= _bjt_dt(b[0]).strftime("%H:%M") <= "15:00"]
        if not day_bars:
            return {"ok": False, "code": code, "error": "no_asian_nq_bars"}
        pre_cands = (
            [c for ts, c in bars if _bjt_dt(ts).strftime("%Y-%m-%d") == target_iso and "04:50" <= _bjt_dt(ts).strftime("%H:%M") <= "05:59"]
            or [c for ts, c in bars if ts < int((target_day + timedelta(hours=6)).timestamp())]
        )
        return _replay_rec(
            code, spec, True, source=src, pre_close=float(pre_cands[-1] if pre_cands else (parsed.get("pre_close") or day_bars[0][1])),
            bars=day_bars, sess_start=int((target_day + timedelta(hours=8)).timestamp()),
            sess_end=int((target_day + timedelta(hours=15)).timestamp()), sym_date=target_iso,
        )

    day_bars = [b for b in bars if _bjt_dt(b[0]).strftime("%Y-%m-%d") == target_iso]
    if not day_bars:
        return {"ok": False, "code": code, "error": f"no_asian_bars_{target_iso}"}
    prev_bars = [b for b in bars if _bjt_dt(b[0]).strftime("%Y-%m-%d") < target_iso]
    return _replay_rec(
        code, spec, True, source=src, pre_close=float(prev_bars[-1][1] if prev_bars else (parsed.get("pre_close") or day_bars[0][1])),
        bars=day_bars, sess_start=int((target_day + timedelta(hours=8)).timestamp()),
        sess_end=int((target_day + timedelta(hours=14, minutes=30)).timestamp()),
        lunch_gap_min=int(spec.get("lunch_gap_min") or 0), sym_date=target_iso,
    )


def _select_replay_daily_fallback(code: str, parsed_1d: Dict[str, Any], target_iso: str, is_us: bool) -> Dict[str, Any]:
    bars: List[Tuple[int, float]] = list(parsed_1d.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed_1d.get("error") or "no_daily_bars"}
    spec = SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})
    dated = [(_bjt_dt(ts).strftime("%Y-%m-%d"), ts, c) for ts, c in bars]
    if is_us:
        cand = [x for x in dated if x[0] < target_iso]
        if not cand:
            return {"ok": False, "code": code, "error": "no_us_daily_bar"}
        picked, pre = cand[-1], (cand[-2][2] if len(cand) >= 2 else parsed_1d.get("pre_close"))
    else:
        exact = [x for x in dated if x[0] == target_iso]
        if not exact:
            return {"ok": False, "code": code, "error": f"no_asian_daily_bar_{target_iso}"}
        prev = [x for x in dated if x[0] < target_iso]
        picked, pre = exact[-1], (prev[-1][2] if prev else parsed_1d.get("pre_close"))
    if pre is None or pre <= 0:
        return {"ok": False, "code": code, "error": "no_daily_pre_close"}
    return _replay_rec(code, spec, True, source="yahoo_1d", degraded_daily=True, pre_close=float(pre), bars=[(picked[1], picked[2])], sym_date=picked[0])


def _fetch_replay_symbol(spec: Dict[str, Any], d8: str, http_get: Any, ex_kline: Any) -> Tuple[str, Dict[str, Any]]:
    code, is_us, iso = spec["code"], spec.get("group") == "us", _d8_to_iso(d8)
    target_day = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=TZ_BJT)
    p1, p2 = int((target_day - timedelta(days=5)).timestamp()), int((target_day + timedelta(days=1, hours=2)).timestamp())
    last_err = "http_get_unavailable"

    if callable(http_get):
        res_5m = _fetch_one_yahoo_hist(spec, p1, p2, "5m", http_get)
        if res_5m.get("ok"):
            picked = _select_replay_session(code, res_5m, iso, is_us=is_us)
            if picked.get("ok"):
                return code, picked
            last_err = picked.get("error") or "session_not_found"
        else:
            last_err = res_5m.get("error") or "yahoo_5m_failed"

    if callable(ex_kline):
        for ex_cd in _GS.ELTDX_KLINE_CANDIDATES.get(code, ()):
            try:
                raw_kl = ex_kline(ex_cd, period="5m", count=400)
            except Exception:  # noqa: BLE001
                continue
            parsed_kl = _GS.parse_eltdx_kline_bars(code, raw_kl, spec)
            if parsed_kl.get("ok"):
                picked = _select_replay_session(code, parsed_kl, iso, is_us=is_us)
                if picked.get("ok"):
                    return code, picked

    if callable(http_get):
        res_1d = _fetch_one_yahoo_hist(spec, int((target_day - timedelta(days=12)).timestamp()), p2, "1d", http_get)
        if res_1d.get("ok"):
            fb = _select_replay_daily_fallback(code, res_1d, iso, is_us=is_us)
            if fb.get("ok"):
                return code, fb
            last_err = fb.get("error") or last_err

    return code, _replay_rec(code, spec, False, lunch_gap_min=int(spec.get("lunch_gap_min") or 0), error=last_err)


def _get_replay_bundle(
    d8: str, ctx: Any = None, *, http_get: Any = None, ex_kline: Any = None, force: bool = False,
) -> Dict[str, Any]:
    d8_n, iso = _norm_d8(d8), _d8_to_iso(_norm_d8(d8))
    if not d8_n:
        return {"v": 1, "date": "", "symbols": {}}
    if not force:
        with _REPLAY_LOCK:
            if d8_n in _REPLAY_CACHE:
                return _REPLAY_CACHE[d8_n]
        if http_get is None and ex_kline is None:
            raw = _cache_io(ctx, False, REPLAY_DISK_PREFIX + d8_n)
            if isinstance(raw, dict) and raw.get("v") == 1 and raw.get("date") == iso:
                with _REPLAY_LOCK:
                    _REPLAY_CACHE[d8_n] = raw
                return raw

    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else getattr(quotes, "http_get_text", None)
    ex_kl = ex_kline if ex_kline is not None else getattr(quotes, "global_ex_kline", None)
    sym_map = _run_batch(lambda sp: _fetch_replay_symbol(sp, d8_n, getter, ex_kl), SYMBOLS, HTTP_TIMEOUT_S + 4.0)
    for spec in SYMBOLS:
        sym_map.setdefault(spec["code"], _replay_rec(spec["code"], spec, False, lunch_gap_min=int(spec.get("lunch_gap_min") or 0), error="timeout"))

    bundle: Dict[str, Any] = {"v": 1, "date": iso, "symbols": sym_map}
    if any(r.get("ok") for r in sym_map.values()):
        with _REPLAY_LOCK:
            if len(_REPLAY_CACHE) >= REPLAY_CACHE_MAX_DAYS:
                _REPLAY_CACHE.pop(next(iter(_REPLAY_CACHE)), None)
            _REPLAY_CACHE[d8_n] = bundle
        if http_get is None and ex_kline is None:
            _cache_io(ctx, True, REPLAY_DISK_PREFIX + d8_n, bundle)
    return bundle


def preload_replay_global_indices(
    d8: str, ctx: Any = None, *, http_get: Any = None, ex_kline: Any = None, force: bool = False,
) -> Dict[str, Any]:
    d8_n = _norm_d8(d8)
    if not d8_n:
        return {"ok": False, "date": "", "symbols_ok": 0}
    with _REPLAY_LOCK:
        was_cached = (not force) and (d8_n in _REPLAY_CACHE)
    bundle = _get_replay_bundle(d8_n, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force)
    ok_cnt = sum(1 for r in (bundle.get("symbols") or {}).values() if isinstance(r, dict) and r.get("ok"))
    return {"ok": ok_cnt > 0, "date": d8_n, "cached": was_cached, "symbols_ok": ok_cnt}


def _put_replay_daily(
    series: Dict[str, Dict[str, Any]], meta_map: Dict[str, Dict[str, Any]],
    code: str, rec: Dict[str, Any], iso: str, hms: str,
    series_key: str, series_val: Any, hide_price: bool, close_asof: str, overwrite_meta: bool,
) -> None:
    pre = _pos_num(rec.get("pre_close"))
    raw_bars = rec.get("bars") or []
    px = _pos_num(raw_bars[-1][1]) if raw_bars else None
    _put_entry(
        series, meta_map, code, series_key, series_val, overwrite_meta=overwrite_meta,
        status="stale", source=str(rec.get("source") or "yahoo_1d"), snapshot_only=True,
        date=rec.get("sym_date") or iso, asof=hms[:5] if hide_price else close_asof,
        pre_close=pre, last_price=None if hide_price else px, last_pct=None if hide_price else _pct(px, pre),
        stale_reason=(
            "早期日期超出分钟线保留窗口（收盘后可见日线）" if hide_price
            else "早期日期超出分钟线保留窗口，展示日线收盘涨跌幅"
        ),
    )


def slice_replay_global_indices(bundle: Dict[str, Any], as_of_date: str, as_of_time: str = "15:00:00") -> Dict[str, Any]:
    """按回放时钟 (as_of_date, as_of_time) 对全天外盘缓存做 O(1) 严格因果截断。"""
    d8 = _norm_d8(as_of_date) or _norm_d8(bundle.get("date"))
    iso, hms = _d8_to_iso(d8), _norm_hms(as_of_time, "15:00:00")
    cutoff_ts = int(datetime.strptime(f"{iso} {hms}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_BJT).timestamp())

    syms_raw = bundle.get("symbols") or {}
    asian_series, overnight_series, meta_map = {}, {}, {}

    for code in ASIAN_CODES:
        rec = syms_raw.get(code) or {}
        if rec.get("ok") and rec.get("degraded_daily"):
            _put_replay_daily(asian_series, meta_map, code, rec, iso, hms, "points", [], hms < "14:30:00", "15:00", True)
        elif rec.get("ok") and rec.get("bars"):
            pre = _pos_num(rec.get("pre_close"))
            bars_cut = [(int(t), float(c)) for t, c in rec["bars"] if int(t) <= cutoff_ts]
            points, _ = _bars_to_asian_points(bars_cut, pre)
            kw = (
                dict(last_price=bars_cut[-1][1], last_pct=_pct(bars_cut[-1][1], pre), asof=_bjt_dt(bars_cut[-1][0]).strftime("%H:%M"), status="ok")
                if bars_cut else dict(asof=hms[:5], status="stale", stale_reason="尚未开盘")
            )
            _put_entry(asian_series, meta_map, code, "points", points, source=str(rec.get("source") or "yahoo"), date=rec.get("sym_date") or iso, pre_close=pre, **kw)
        else:
            _put_entry(asian_series, meta_map, code, "points", [], error=rec.get("error") or "fetch_failed")

    for code in OVERNIGHT_CODES:
        spec, rec = SYMBOL_BY_CODE[code], syms_raw.get(code) or {}
        is_us = spec.get("group") == "us"
        if rec.get("ok") and rec.get("degraded_daily"):
            _put_replay_daily(overnight_series, meta_map, code, rec, iso, hms, "pcts", [None] * OVERNIGHT_SLOTS, (not is_us) and hms < "14:30:00", "收盘", False)
        elif rec.get("ok") and rec.get("bars"):
            pre = _pos_num(rec.get("pre_close"))
            raw_bars = [(int(t), float(c)) for t, c in rec["bars"]]
            bars_use = raw_bars if is_us else [b for b in raw_bars if b[0] <= cutoff_ts]
            if bars_use:
                pcts = _resample_session_to_241(bars_use, pre, rec.get("sess_start"), rec.get("sess_end"), int(rec.get("lunch_gap_min") or 0))
                kw = dict(last_price=bars_use[-1][1], last_pct=_pct(bars_use[-1][1], pre), asof=_bjt_dt(bars_use[-1][0]).strftime("%H:%M"), status="ok")
            else:
                pcts, kw = [None] * OVERNIGHT_SLOTS, dict(asof=hms[:5], status="stale", stale_reason="尚未开盘")
            _put_entry(overnight_series, meta_map, code, "pcts", pcts, overwrite_meta=False, source=str(rec.get("source") or "yahoo"), date=rec.get("sym_date") or iso, pre_close=pre, **kw)
        else:
            _put_entry(overnight_series, meta_map, code, "pcts", [None] * OVERNIGHT_SLOTS, overwrite_meta=False, error=rec.get("error") or "fetch_failed")

    return {
        "ok": any(m.get("status") in ("ok", "stale") for m in meta_map.values()),
        "replay": True, "replay_date": iso, "asof": f"{iso} {hms}",
        "cache_ttl_s": 0, "cached": True, "symbols": meta_map,
        "asian_beijing": _asian_wrap(iso, asian_series),
        "overnight_norm": {"slot_count": OVERNIGHT_SLOTS, "progress_pct": list(_PROGRESS_PCT), "series": overnight_series},
    }


def fetch_replay_global_indices(
    ctx: Any, as_of_date: str, as_of_time: str = "15:00:00", *,
    force: bool = False, http_get: Any = None, ex_kline: Any = None,
) -> Dict[str, Any]:
    d8 = _norm_d8(as_of_date)
    if not d8:
        return {"ok": False, "replay": True, "error": "invalid_replay_date", "symbols": {}}
    return slice_replay_global_indices(_get_replay_bundle(d8, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force), d8, as_of_time)
