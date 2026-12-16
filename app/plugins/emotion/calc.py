# -*- coding: utf-8 -*-
"""emotion 插件 · 沪深非 ST 情绪指标现算核心（纯函数，零 IO、零核心依赖）。"""
from __future__ import annotations

import math
import statistics
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

_CENT = Decimal("0.01")
_UP_10, _DN_10 = Decimal("1.10"), Decimal("0.90")
_UP_20, _DN_20 = Decimal("1.20"), Decimal("0.80")
_EPS = 1e-6
IPO_GUARD_DAYS = 5


def _as_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def normalize_date8(val: Any) -> str:
    if val is None or isinstance(val, bool):
        return ""
    digits = "".join(ch for ch in str(val).strip()[:10] if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def normalize_ts_code(code: Any) -> Optional[str]:
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if len(low) == 8 and low[:2] in ("sh", "sz", "bj") and low[2:].isdigit():
        return f"{low[2:]}.{low[:2].upper()}"
    body, dot, suffix = raw.partition(".")
    body = body.strip()
    if len(body) != 6 or not body.isdigit():
        return None
    if dot:
        sfx = suffix.strip().upper()
        return f"{body}.{sfx}" if sfx in ("SH", "SZ", "BJ") else None
    if body.startswith(("60", "68")):
        return f"{body}.SH"
    if body.startswith(("00", "30")):
        return f"{body}.SZ"
    return f"{body}.BJ" if body.startswith(("920", "8", "4")) else None


def is_hs_a_share(ts_code: Any) -> bool:
    code = str(ts_code or "").strip().upper()
    if len(code) != 9 or code[6] != "." or not code[:6].isdigit():
        return False
    body, sfx = code[:6], code[7:]
    return (sfx == "SH" and body.startswith(("60", "68"))) or (sfx == "SZ" and body.startswith(("00", "30")))


def is_20cm(ts_code: str) -> bool:
    return str(ts_code or "").startswith(("30", "68"))


def is_st_or_delist(name: Any) -> bool:
    s = str(name or "").strip()
    return bool(s) and ("ST" in s.upper() or "退" in s)


def is_ipo_prefix_name(name: Any) -> bool:
    s = str(name or "").strip()
    return bool(s) and s[0] in ("N", "C")


def parse_stock_names(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    inner = raw.get("names") if isinstance(raw.get("names"), Mapping) else raw
    out: Dict[str, str] = {}
    for k, v in inner.items():
        if isinstance(v, str):
            ts = normalize_ts_code(k)
            if ts and is_hs_a_share(ts):
                out[ts] = v.strip()
    return out


def filter_eligible_names(names_map: Mapping[str, str], *, exclude_nc: bool = False) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for code, name in names_map.items():
        ts = code if is_hs_a_share(code) else normalize_ts_code(code)
        if not ts or not is_hs_a_share(ts) or is_st_or_delist(name):
            continue
        if exclude_nc and is_ipo_prefix_name(name):
            continue
        out[ts] = str(name).strip()
    return out


def adjust_prev_close_corp_action(
    prev_close: float, events: Sequence[Tuple[str, float, float]], prev_date: str, cur_date: str,
) -> float:
    p = float(prev_close)
    for ed, m, c in events:
        if prev_date < ed <= cur_date and m and m > 0:
            p = (p - c) / m
    return p


def adjust_prev_close_factor(
    prev_close: float, prev_factor: Optional[Tuple[float, float]], cur_factor: Optional[Tuple[float, float]],
) -> float:
    if prev_factor is None or cur_factor is None:
        return float(prev_close)
    s_prv, o_prv = prev_factor
    s_cur, o_cur = cur_factor
    if s_cur <= 0 or (s_prv == s_cur and o_prv == o_cur):
        return float(prev_close)
    return (float(prev_close) * s_prv + o_prv - o_cur) / s_cur


def limit_prices(ts_code: str, ref_close: float) -> Tuple[float, float]:
    ref_d = Decimal(f"{ref_close:.6f}").quantize(_CENT, rounding=ROUND_HALF_UP)
    up_m, dn_m = (_UP_20, _DN_20) if is_20cm(ts_code) else (_UP_10, _DN_10)
    return float((ref_d * up_m).quantize(_CENT, rounding=ROUND_HALF_UP)), float((ref_d * dn_m).quantize(_CENT, rounding=ROUND_HALF_UP))


def classify_bar(
    ts_code: str, adj_prev: float, close: float, high: Optional[float] = None,
    *, ask_vol1: Optional[float] = None, bid_vol1: Optional[float] = None, use_orderbook: bool = False,
) -> Tuple[bool, bool, bool]:
    """判定单只股票当日 (is_zt, is_zt_ever, is_dt)；浮点无损快筛 + Decimal 到分 + 可选盘口校验。"""
    hi_eff = close if (high is None or high <= 0 or high < close) else high
    r = 0.20 if is_20cm(ts_code) else 0.10
    if hi_eff < adj_prev * (1.0 + r) - 0.02 and close > adj_prev * (1.0 - r) + 0.02:
        return False, False, False

    up_px, dn_px = limit_prices(ts_code, adj_prev)
    is_zt, price_ever, is_dt = close >= up_px - _EPS, hi_eff >= up_px - _EPS, close <= dn_px + _EPS
    if use_orderbook:
        av, bv = _as_float(ask_vol1), _as_float(bid_vol1)
        if av is not None and bv is not None and not (av == 0.0 and bv == 0.0):
            is_zt = is_zt and (av == 0.0)
            is_dt = is_dt and (bv == 0.0 and av > 0.0)
        elif av is not None and bv is None:
            is_zt = is_zt and (av == 0.0)
    return is_zt, (price_ever or is_zt), is_dt


def _promo_entry(hit: int, base: int) -> Dict[str, Any]:
    return {"rate": round(hit / base, 6) if base > 0 else None, "hit": int(hit), "base": int(base)}


def build_promotions_detail(
    prev_zt_streaks: Mapping[str, int], cur_zt_set: Set[str], *, has_prev_pool: bool = True,
) -> Dict[str, Dict[str, Any]]:
    if not has_prev_pool:
        return {k: _promo_entry(0, 0) for k in ("all_zt", "b1_to_2", "b2plus")}
    all_hit = b1_base = b1_hit = b2_base = b2_hit = 0
    for code, streak in prev_zt_streaks.items():
        hit = code in cur_zt_set
        all_hit += int(hit)
        if streak == 1:
            b1_base += 1
            b1_hit += int(hit)
        elif streak >= 2:
            b2_base += 1
            b2_hit += int(hit)
    return {
        "all_zt": _promo_entry(all_hit, len(prev_zt_streaks)),
        "b1_to_2": _promo_entry(b1_hit, b1_base),
        "b2plus": _promo_entry(b2_hit, b2_base),
    }


def summarize_premium(
    rets: Sequence[float], open_rets: Optional[Sequence[float]] = None,
) -> Optional[Dict[str, Any]]:
    if not rets:
        return None
    n = len(rets)
    return {
        "mean": round(sum(rets) / n, 2),
        "median": round(statistics.median(rets), 2),
        "win_rate": round(sum(1 for x in rets if x > 0.0) / n, 4),
        "base": n,
        "open_mean": round(sum(open_rets) / len(open_rets), 2) if open_rets else None,
    }


def infer_stage(row: Mapping[str, Any], prev_row: Optional[Mapping[str, Any]] = None) -> Tuple[str, str]:
    zt, ever = int(row.get("zt_total") or 0), int(row.get("zt_ever") or 0)
    dt, height = int(row.get("dt_total") or 0), int(row.get("height") or 0)
    burst_pct = ((ever - zt) / ever * 100.0) if ever > 0 else 0.0
    prev_zt = int(prev_row.get("zt_total") or 0) if prev_row else 0
    prev_height = int(prev_row.get("height") or 0) if prev_row else 0

    if zt <= 25 or (dt >= 25 and dt >= zt) or (zt < 35 and height <= 2):
        return "冰点", f"涨停 {zt} 家、跌停 {dt} 家、高度 {height} 板（现算兜底）"
    if (dt >= 15 and burst_pct >= 38.0) or (prev_zt >= 60 and zt <= prev_zt * 0.6 and dt >= 10):
        return "退潮", f"跌停 {dt} 家 + 炸板率 {burst_pct:.0f}% + 高度 {height} 板（现算兜底）"
    if zt >= 85 and height >= 5 and burst_pct < 32.0:
        return "高潮", f"涨停 {zt} 家、高度 {height} 板、炸板率 {burst_pct:.0f}%（现算兜底）"
    if burst_pct >= 35.0 or dt >= 10 or (prev_height >= 6 and height <= prev_height - 2):
        return "分歧", f"涨停 {zt} 家、炸板率 {burst_pct:.0f}%、跌停 {dt} 家（现算兜底）"
    if zt >= 50 and height >= 4:
        return "发酵", f"涨停 {zt} 家、高度 {height} 板（现算兜底）"
    return "启动", f"涨停 {zt} 家、高度 {height} 板（现算兜底）"


def _pack_day_row(
    td: str, zt: int, ever: int, dt: int, up_cnt: int, down_cnt: int,
    cur_zt_set: Set[str], prev_zt_streaks: Mapping[str, int], has_prev_pool: bool,
    prem_rets: Sequence[float], prem_open: Sequence[float], n_stocks: Optional[int] = None,
) -> Tuple[Dict[str, Any], Dict[str, int]]:
    streaks = {code: prev_zt_streaks.get(code, 0) + 1 for code in cur_zt_set}
    row: Dict[str, Any] = {
        "trade_date": td, "zt_total": zt, "zt_ever": ever, "dt_total": dt,
        "reseal_rate": round(zt / ever * 100.0, 2) if ever > 0 else None,
        "height": max(streaks.values()) if streaks else 0,
        "lb2plus": sum(1 for v in streaks.values() if v >= 2),
        "up_cnt": up_cnt, "down_cnt": down_cnt,
        "promotions_detail": build_promotions_detail(prev_zt_streaks, cur_zt_set, has_prev_pool=has_prev_pool),
        "premium": summarize_premium(prem_rets, prem_open) if has_prev_pool else None,
    }
    if n_stocks is not None:
        row["n_stocks"] = n_stocks
    return row, streaks


def compute_daily_metrics(
    bars_by_code: Mapping[str, Sequence[Tuple[str, Any, Any, Any, Any]]], *,
    eligible_names: Optional[Mapping[str, str]] = None,
    corp_actions: Optional[Mapping[str, Sequence[Tuple[str, float, float]]]] = None,
    factors: Optional[Mapping[str, Mapping[str, Tuple[float, float]]]] = None,
    stock_first_dates: Optional[Mapping[str, str]] = None,
    db_min_date: Optional[str] = None,
    prior_bar_counts: Optional[Mapping[str, int]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    """从日线批量现算每日情绪指标，返回 (days, last_zt_streaks, recent_ipo_counts)。"""
    allowed = set(eligible_names.keys()) if eligible_names else None
    ca_map, fac_all = corp_actions or {}, factors or {}
    first_map, prior_map = stock_first_dates or {}, prior_bar_counts or {}

    all_dates_set: Set[str] = set()
    valid_stocks: List[Tuple[str, Sequence[Tuple[str, Any, Any, Any, Any]]]] = []
    for ts_code, bars in bars_by_code.items():
        if not bars or not is_hs_a_share(ts_code) or (allowed is not None and ts_code not in allowed):
            continue
        valid_stocks.append((ts_code, bars))
        all_dates_set.update(b[0] for b in bars if b[0])

    all_dates = sorted(all_dates_set)
    if len(all_dates) < 2:
        return [], {}, {}

    window_start = all_dates[0]
    prev_td_of = {all_dates[i]: all_dates[i - 1] for i in range(1, len(all_dates))}
    zt_total_d = {d: 0 for d in all_dates}
    zt_ever_d = {d: 0 for d in all_dates}
    dt_total_d = {d: 0 for d in all_dates}
    up_cnt_d = {d: 0 for d in all_dates}
    down_cnt_d = {d: 0 for d in all_dates}
    zt_sets_d: Dict[str, Set[str]] = {d: set() for d in all_dates}
    prem_rets_d: Dict[str, List[float]] = {d: [] for d in all_dates}
    prem_open_d: Dict[str, List[float]] = {d: [] for d in all_dates}
    recent_ipo_counts: Dict[str, int] = {}

    for ts_code, bars in valid_stocks:
        first_bar_date = bars[0][0]
        if ts_code in first_map:
            true_first = first_map[ts_code]
            is_new_ipo = bool(db_min_date and true_first and true_first > db_min_date)
        elif first_bar_date > window_start:
            true_first = first_bar_date
            is_new_ipo = bool(db_min_date and true_first and true_first > db_min_date)
        else:
            true_first, is_new_ipo = first_bar_date, False

        if not is_new_ipo:
            base_idx = IPO_GUARD_DAYS
        elif ts_code in prior_map:
            base_idx = int(prior_map[ts_code])
        else:
            base_idx = IPO_GUARD_DAYS if true_first < first_bar_date else 0

        ca_events = ca_map.get(ts_code)
        fac_stock = fac_all.get(ts_code) if not ca_events else None
        ratio = 0.20 if ts_code.startswith(("30", "68")) else 0.10
        up_mult, dn_mult = 1.0 + ratio, 1.0 - ratio

        prev_close: Optional[float] = None
        prev_date: Optional[str] = None
        prev_is_zt, valid_bar_n = False, 0

        for td, o_raw, h_raw, _l_raw, c_raw in bars:
            c = float(c_raw) if (type(c_raw) is float or type(c_raw) is int) else _as_float(c_raw)
            if c is None or not math.isfinite(c) or c <= 0.0:
                continue
            listing_idx = base_idx + valid_bar_n
            valid_bar_n += 1

            if prev_close is None or prev_date is None or (is_new_ipo and listing_idx < IPO_GUARD_DAYS):
                prev_close, prev_date, prev_is_zt = c, td, False
                continue

            if ca_events:
                adj_prev = adjust_prev_close_corp_action(prev_close, ca_events, prev_date, td)
            elif fac_stock:
                adj_prev = adjust_prev_close_factor(prev_close, fac_stock.get(prev_date), fac_stock.get(td))
            else:
                adj_prev = prev_close

            if adj_prev <= 0.0 or not math.isfinite(adj_prev):
                prev_close, prev_date, prev_is_zt = c, td, False
                continue

            if prev_is_zt and prev_date == prev_td_of.get(td):
                prem_rets_d[td].append((c - adj_prev) / adj_prev * 100.0)
                o = float(o_raw) if (type(o_raw) is float or type(o_raw) is int) else _as_float(o_raw)
                if o is not None and o > 0.0 and math.isfinite(o):
                    prem_open_d[td].append((o - adj_prev) / adj_prev * 100.0)

            if c > adj_prev + _EPS:
                up_cnt_d[td] += 1
            elif c < adj_prev - _EPS:
                down_cnt_d[td] += 1

            h = float(h_raw) if (type(h_raw) is float or type(h_raw) is int) else _as_float(h_raw)
            hi_eff = c if (h is None or h <= 0.0 or h < c or not math.isfinite(h)) else h

            if hi_eff < adj_prev * up_mult - 0.02 and c > adj_prev * dn_mult + 0.02:
                is_zt = False
            else:
                is_zt, is_zt_ever, is_dt = classify_bar(ts_code, adj_prev, c, hi_eff)
                if is_zt:
                    zt_total_d[td] += 1
                    zt_sets_d[td].add(ts_code)
                if is_zt_ever:
                    zt_ever_d[td] += 1
                if is_dt:
                    dt_total_d[td] += 1

            prev_close, prev_date, prev_is_zt = c, td, is_zt

        if is_new_ipo and (base_idx + valid_bar_n) < IPO_GUARD_DAYS:
            recent_ipo_counts[ts_code] = base_idx + valid_bar_n

    days: List[Dict[str, Any]] = []
    prev_zt_streaks: Dict[str, int] = {}
    has_prev_pool = False
    for td in all_dates[1:]:
        row, prev_zt_streaks = _pack_day_row(
            td, zt_total_d[td], zt_ever_d[td], dt_total_d[td], up_cnt_d[td], down_cnt_d[td],
            zt_sets_d[td], prev_zt_streaks, has_prev_pool, prem_rets_d[td], prem_open_d[td],
        )
        days.append(row)
        has_prev_pool = True
    return days, prev_zt_streaks, recent_ipo_counts


def _iter_normalized_quotes(quotes_map: Mapping[str, Mapping[str, Any]]) -> Iterable[Tuple[str, Mapping[str, Any]]]:
    seen: Set[str] = set()
    for raw_code, rec in quotes_map.items():
        if not isinstance(rec, Mapping):
            continue
        ts = normalize_ts_code(raw_code) or normalize_ts_code(rec.get("code"))
        if ts and is_hs_a_share(ts) and ts not in seen:
            seen.add(ts)
            yield ts, rec


def compute_preopen_premium(
    quotes_map: Mapping[str, Mapping[str, Any]], prev_zt_codes: Iterable[str], *,
    eligible_names_live: Optional[Mapping[str, str]] = None, fallback_closes: Optional[Mapping[str, float]] = None,
) -> Optional[Dict[str, Any]]:
    prev_set = {c for c in prev_zt_codes if is_hs_a_share(c)}
    if not prev_set or not quotes_map:
        return None
    wl = set(eligible_names_live.keys()) if eligible_names_live else None
    fb = fallback_closes or {}
    rets: List[float] = []
    for ts, rec in _iter_normalized_quotes(quotes_map):
        if ts not in prev_set or (wl is not None and ts not in wl):
            continue
        pre = _as_float(rec.get("pre_close")) or _as_float(fb.get(ts))
        if pre is None or pre <= 0.0:
            continue
        open_px = _as_float(rec.get("open"))
        px = open_px if (open_px is not None and open_px > 0.0) else _as_float(rec.get("price"))
        if px is not None and px > 0.0:
            rets.append((px - pre) / pre * 100.0)
    return summarize_premium(rets, rets)


def compute_live_day(
    trade_date: str, quotes_map: Mapping[str, Mapping[str, Any]], prev_zt_streaks: Mapping[str, int], *,
    eligible_names_live: Optional[Mapping[str, str]] = None, use_orderbook: bool = False,
    recent_ipo_counts: Optional[Mapping[str, int]] = None, fallback_closes: Optional[Mapping[str, float]] = None,
) -> Optional[Dict[str, Any]]:
    """从实时行情快照现算当日单日情绪指标；无有效报价返回 None。"""
    if not quotes_map:
        return None
    wl = set(eligible_names_live.keys()) if eligible_names_live else None
    ipo_map, fb, prev_set = recent_ipo_counts or {}, fallback_closes or {}, set(prev_zt_streaks.keys())
    n_valid = zt_total = zt_ever = dt_total = up_cnt = down_cnt = 0
    cur_zt_set: Set[str] = set()
    prem_rets: List[float] = []
    prem_open_rets: List[float] = []

    for ts, rec in _iter_normalized_quotes(quotes_map):
        if (wl is not None and ts not in wl) or ipo_map.get(ts, IPO_GUARD_DAYS) < IPO_GUARD_DAYS:
            continue
        price = _as_float(rec.get("price"))
        pre = _as_float(rec.get("pre_close"))
        if pre is None or pre <= 0.0:
            pre = _as_float(fb.get(ts))
        if price is None or price <= 0.0 or pre is None or pre <= 0.0:
            continue
        open_px, high_px = _as_float(rec.get("open")), _as_float(rec.get("high"))
        if open_px is not None and open_px <= 0.0 and (high_px is None or high_px <= 0.0):
            continue

        n_valid += 1
        if price > pre + _EPS:
            up_cnt += 1
        elif price < pre - _EPS:
            down_cnt += 1
        if ts in prev_set:
            prem_rets.append((price - pre) / pre * 100.0)
            if open_px is not None and open_px > 0.0:
                prem_open_rets.append((open_px - pre) / pre * 100.0)

        is_zt, is_zt_ever, is_dt = classify_bar(
            ts, pre, price, high_px, ask_vol1=rec.get("ask_vol1"), bid_vol1=rec.get("bid_vol1"), use_orderbook=use_orderbook,
        )
        if is_zt:
            zt_total += 1
            cur_zt_set.add(ts)
        zt_ever += int(is_zt_ever)
        dt_total += int(is_dt)

    if n_valid == 0:
        return None
    row, _ = _pack_day_row(
        normalize_date8(trade_date), zt_total, zt_ever, dt_total, up_cnt, down_cnt,
        cur_zt_set, prev_zt_streaks, True, prem_rets, prem_open_rets, n_stocks=n_valid,
    )
    return row
