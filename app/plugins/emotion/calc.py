# -*- coding: utf-8 -*-
"""emotion 插件 · 沪深非 ST 情绪指标现算核心（纯函数，零 IO、零核心依赖）。

口径（2026-12-14 圆桌决议 v2.0）：
  1. 标的池白名单：仅沪深 A 股（`60/68.SH`、`00/30.SZ`）；当 `stock_names` 非空时
     要求 `code in stock_names`（自动清北交所 `920/8/4`、B 股、指数、ETF 与退市脏股）；
     显式剔除名称含 `ST`（不区分大小写）或 `退`；盘中叠加额外剔 `N`/`C` 前缀无涨跌幅新股。
  2. 新股前 5 日守门：历史日线仅当 `stock_first_date > db_min_date` 时剔除该股前 5 个交易日
     （防 60 天便携轻库把前 5 天全市场误清空）。
  3. 除权除息昨收：优先 `corp_action`（`(prev_close - c) / m`），其次 `factor`（前复权换算），
     便携轻库均缺失时优雅降级用前日 `close`。
  4. 涨跌停价：`Decimal` `ROUND_HALF_UP` 到分（`30/68` ±20%，`00/60` ±10%）；
     收盘封板 `close >= up_px - 1e-6`、曾涨停 `high >= up_px - 1e-6`、跌停 `close <= dn_px + 1e-6`；
     盘中交易时段（`09:30–15:00`）若存在有效盘口量则叠加真封板 `ask_vol1 == 0` /
     真跌停 `bid_vol1 == 0 and ask_vol1 > 0` 校验，清盘态全 0 或缺失盘口量自动回落价格判定。
  5. 三口径晋级率 + 昨涨停溢价：
     · `all_zt`（主因子 3C）：昨日全涨停 → 今日封板 / 昨日全涨停；
     · `b1_to_2`：昨日首板 → 今日 2 板 / 昨日首板；
     · `b2plus`：昨日 ≥2 板 → 今日继续封板 / 昨日 ≥2 板（财联社口径）；
     · `premium`：昨日全涨停股今日涨跌幅均值/中位/红盘胜率/样本数/开盘均涨。
"""
from __future__ import annotations

import math
import statistics
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

_CENT = Decimal("0.01")
_UP_10 = Decimal("1.10")
_DN_10 = Decimal("0.90")
_UP_20 = Decimal("1.20")
_DN_20 = Decimal("0.80")
_EPS = 1e-6

#: 新股上市前 N 个交易日无涨跌幅限制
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
    """将日期归一为 8 位 `YYYYMMDD`；无效返回空串。"""
    if val is None or isinstance(val, bool):
        return ""
    s = str(val).strip()
    digits = "".join(ch for ch in s[:10] if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def normalize_ts_code(code: Any) -> Optional[str]:
    """将代码归一为 `XXXXXX.SH/SZ/BJ`；无法识别返回 None。"""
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
        if sfx in ("SH", "SZ", "BJ"):
            return f"{body}.{sfx}"
        return None
    if body.startswith(("60", "68")):
        return f"{body}.SH"
    if body.startswith(("00", "30")):
        return f"{body}.SZ"
    if body.startswith(("920", "8", "4")):
        return f"{body}.BJ"
    return None


def is_hs_a_share(ts_code: Any) -> bool:
    """仅放行沪深 A 股：`60/68.SH`、`00/30.SZ`（剔北交所、B 股、指数、ETF）。"""
    code = str(ts_code or "").strip().upper()
    if len(code) != 9 or code[6] != ".":
        return False
    body, sfx = code[:6], code[7:]
    if not body.isdigit():
        return False
    if sfx == "SH":
        return body.startswith(("60", "68"))
    if sfx == "SZ":
        return body.startswith(("00", "30"))
    return False


def is_20cm(ts_code: str) -> bool:
    """双创（创业板 30xxxx.SZ / 科创板 68xxxx.SH）为 20% 涨跌幅。"""
    return str(ts_code or "").startswith(("30", "68"))


def is_st_or_delist(name: Any) -> bool:
    """显式剔除 ST / *ST（不区分大小写）及退市股（名称含 `退`）。"""
    s = str(name or "").strip()
    if not s:
        return False
    return ("ST" in s.upper()) or ("退" in s)


def is_ipo_prefix_name(name: Any) -> bool:
    """盘中无涨跌幅限制新股前缀：`N`（首日）或 `C`（第 2–5 日）。"""
    s = str(name or "").strip()
    return bool(s) and s[0] in ("N", "C")


def parse_stock_names(raw: Any) -> Dict[str, str]:
    """从 `stock_names.json`（支持 `{names: {...}}` 或扁平映射）提取 `{ts_code: name}`（仅沪深 A 股）。"""
    if not isinstance(raw, Mapping):
        return {}
    inner = raw.get("names") if isinstance(raw.get("names"), Mapping) else raw
    out: Dict[str, str] = {}
    for k, v in inner.items():
        if not isinstance(v, str):
            continue
        ts = normalize_ts_code(k)
        if ts and is_hs_a_share(ts):
            out[ts] = v.strip()
    return out


def filter_eligible_names(
    names_map: Mapping[str, str],
    *,
    exclude_nc: bool = False,
) -> Dict[str, str]:
    """从沪深 A 股名单中过滤掉 ST/退（及可选盘中 N/C 新股）。"""
    out: Dict[str, str] = {}
    for code, name in names_map.items():
        ts = code if is_hs_a_share(code) else normalize_ts_code(code)
        if not ts or not is_hs_a_share(ts):
            continue
        if is_st_or_delist(name):
            continue
        if exclude_nc and is_ipo_prefix_name(name):
            continue
        out[ts] = str(name).strip()
    return out


# ---------------------------------------------------------------- 除权昨收 & 涨跌停价

def adjust_prev_close_corp_action(
    prev_close: float,
    events: Sequence[Tuple[str, float, float]],
    prev_date: str,
    cur_date: str,
) -> float:
    """按 `corp_action` 事件 `(event_date8, m, c)` 修正除权昨收：`(p - c) / m`。"""
    p = float(prev_close)
    for ed, m, c in events:
        if prev_date < ed <= cur_date:
            if m and m > 0:
                p = (p - c) / m
    return p


def adjust_prev_close_factor(
    prev_close: float,
    prev_factor: Optional[Tuple[float, float]],
    cur_factor: Optional[Tuple[float, float]],
) -> float:
    """无 `corp_action` 时用 `factor` 表 `(qfq_scale, qfq_offset)` 推导当日除权昨收。"""
    if prev_factor is None or cur_factor is None:
        return float(prev_close)
    s_prv, o_prv = prev_factor
    s_cur, o_cur = cur_factor
    if s_cur <= 0:
        return float(prev_close)
    if s_prv == s_cur and o_prv == o_cur:
        return float(prev_close)
    return (float(prev_close) * s_prv + o_prv - o_cur) / s_cur


def limit_prices(ts_code: str, ref_close: float) -> Tuple[float, float]:
    """A 股非 ST 涨跌停价：`Decimal` `ROUND_HALF_UP` 到分（`30/68` 20%，`00/60` 10%）。"""
    ref_d = Decimal(f"{ref_close:.6f}").quantize(_CENT, rounding=ROUND_HALF_UP)
    if is_20cm(ts_code):
        up_d = (ref_d * _UP_20).quantize(_CENT, rounding=ROUND_HALF_UP)
        dn_d = (ref_d * _DN_20).quantize(_CENT, rounding=ROUND_HALF_UP)
    else:
        up_d = (ref_d * _UP_10).quantize(_CENT, rounding=ROUND_HALF_UP)
        dn_d = (ref_d * _DN_10).quantize(_CENT, rounding=ROUND_HALF_UP)
    return float(up_d), float(dn_d)


def classify_bar(
    ts_code: str,
    adj_prev: float,
    close: float,
    high: Optional[float] = None,
    *,
    ask_vol1: Optional[float] = None,
    bid_vol1: Optional[float] = None,
    use_orderbook: bool = False,
) -> Tuple[bool, bool, bool]:
    """判定单只股票当日 `(is_zt, is_zt_ever, is_dt)`。

    先走数学无损浮点快筛（排除 95%+ 未触及涨跌停的标的），仅边界标的进 `Decimal` 精确到分。
    `use_orderbook=True`（仅盘中 `09:30–15:00` 启用）：若存在非清盘态 `ask_vol1`/`bid_vol1`，
    叠加真封板 `ask_vol1 == 0` / 真跌停 `bid_vol1 == 0 and ask_vol1 > 0`；缺失或全 0 清盘态优雅回落价格判定。
    """
    hi_eff = close if (high is None or high <= 0 or high < close) else high
    r = 0.20 if is_20cm(ts_code) else 0.10
    # 无损快筛：任意正价的 ROUND_HALF_UP 涨停价 >= adj_prev*(1+r) - 0.02，跌停价 <= adj_prev*(1-r) + 0.02
    if hi_eff < adj_prev * (1.0 + r) - 0.02 and close > adj_prev * (1.0 - r) + 0.02:
        return False, False, False

    up_px, dn_px = limit_prices(ts_code, adj_prev)
    price_zt = close >= up_px - _EPS
    price_ever = hi_eff >= up_px - _EPS
    price_dt = close <= dn_px + _EPS

    if use_orderbook:
        av = _as_float(ask_vol1)
        bv = _as_float(bid_vol1)
        if av is not None and bv is not None:
            if av == 0.0 and bv == 0.0:
                # 15:05+ 清盘全 0 或无委托态：优雅回落价格判定
                is_zt, is_dt = price_zt, price_dt
            else:
                is_zt = price_zt and (av == 0.0)
                is_dt = price_dt and (bv == 0.0 and av > 0.0)
        elif av is not None:
            is_zt = price_zt and (av == 0.0)
            is_dt = price_dt
        else:
            is_zt, is_dt = price_zt, price_dt
    else:
        is_zt, is_dt = price_zt, price_dt

    is_zt_ever = price_ever or is_zt
    return is_zt, is_zt_ever, is_dt


# ---------------------------------------------------------------- 晋级率 / 溢价 / 轻阶段兜底

def _promo_entry(hit: int, base: int) -> Dict[str, Any]:
    return {
        "rate": round(hit / base, 6) if base > 0 else None,
        "hit": int(hit),
        "base": int(base),
    }


def build_promotions_detail(
    prev_zt_streaks: Mapping[str, int],
    cur_zt_set: Set[str],
    *,
    has_prev_pool: bool = True,
) -> Dict[str, Dict[str, Any]]:
    """计算三套晋级率明细：`all_zt`（3C 主因子）、`b1_to_2`、`b2plus`。"""
    if not has_prev_pool:
        empty = _promo_entry(0, 0)
        return {"all_zt": dict(empty), "b1_to_2": dict(empty), "b2plus": dict(empty)}

    all_base = len(prev_zt_streaks)
    all_hit = 0
    b1_base = 0
    b1_hit = 0
    b2p_base = 0
    b2p_hit = 0
    for code, streak in prev_zt_streaks.items():
        hit = code in cur_zt_set
        if hit:
            all_hit += 1
        if streak == 1:
            b1_base += 1
            if hit:
                b1_hit += 1
        elif streak >= 2:
            b2p_base += 1
            if hit:
                b2p_hit += 1
    return {
        "all_zt": _promo_entry(all_hit, all_base),
        "b1_to_2": _promo_entry(b1_hit, b1_base),
        "b2plus": _promo_entry(b2p_hit, b2p_base),
    }


def summarize_premium(
    rets: Sequence[float],
    open_rets: Optional[Sequence[float]] = None,
) -> Optional[Dict[str, Any]]:
    """汇总昨日涨停股今日涨幅溢价（百分数口径 + 红盘胜率 0–1）。"""
    if not rets:
        return None
    n = len(rets)
    mean_v = sum(rets) / n
    med_v = statistics.median(rets)
    win_v = sum(1 for x in rets if x > 0.0) / n
    open_mean: Optional[float] = None
    if open_rets:
        open_mean = round(sum(open_rets) / len(open_rets), 2)
    return {
        "mean": round(mean_v, 2),
        "median": round(med_v, 2),
        "win_rate": round(win_v, 4),
        "base": n,
        "open_mean": open_mean,
    }


def infer_stage(
    row: Mapping[str, Any],
    prev_row: Optional[Mapping[str, Any]] = None,
) -> Tuple[str, str]:
    """无 `sentiment` 表或盘中无规则行时的轻量阶段兜底（6 档：冰点/启动/发酵/高潮/分歧/退潮）。"""
    zt = int(row.get("zt_total") or 0)
    ever = int(row.get("zt_ever") or 0)
    dt = int(row.get("dt_total") or 0)
    height = int(row.get("height") or 0)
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


# ---------------------------------------------------------------- 历史日线全套现算

def compute_daily_metrics(
    bars_by_code: Mapping[str, Sequence[Tuple[str, Any, Any, Any, Any]]],
    *,
    eligible_names: Optional[Mapping[str, str]] = None,
    corp_actions: Optional[Mapping[str, Sequence[Tuple[str, float, float]]]] = None,
    factors: Optional[Mapping[str, Mapping[str, Tuple[float, float]]]] = None,
    stock_first_dates: Optional[Mapping[str, str]] = None,
    db_min_date: Optional[str] = None,
    prior_bar_counts: Optional[Mapping[str, int]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    """从日线批量现算每日情绪指标。

    参数：
      - `bars_by_code`: `{ts_code: [(trade_date, open, high, low, close), ...]}`（组内按日期升序）
      - `eligible_names`: 非空时仅计算其中的沪深非 ST 标的；为空时放行全部沪深 A 股
      - `corp_actions`: `{ts_code: [(event_date8, m, c), ...]}`（可选，优先用于除权昨收）
      - `factors`: `{ts_code: {trade_date8: (qfq_scale, qfq_offset)}}`（可选，无 corp_action 时降级使用）
      - `stock_first_dates`: `{ts_code: first_trade_date8}`（库内最早上市/首棒日期）
      - `db_min_date`: 库内最早交易日（用于 `stock_first_date > db_min_date` 新股前 5 日守门）
      - `prior_bar_counts`: `{ts_code: 窗前已有交易日数}`（仅用于窗前刚上市不足 5 日的新股）

    返回：
      - `days`: 升序日指标列表（不含无昨收的首日 `dates[0]`）
      - `last_zt_streaks`: 最后一个交易日的 `{ts_code: 连板数}`（供盘中实时连板/晋级/溢价直接衔接）
      - `recent_ipo_counts`: 截至最后交易日仍不足 5 个交易日的新股 `{ts_code: 累计交易日数}`
    """
    use_whitelist = bool(eligible_names)
    allowed_set: Optional[Set[str]] = set(eligible_names.keys()) if use_whitelist and eligible_names else None
    ca_map = corp_actions or {}
    fac_all = factors or {}
    first_map = stock_first_dates or {}
    prior_map = prior_bar_counts or {}

    # 收集全市场交易日历（用于判断昨日是否为紧邻上一交易日）
    all_dates_set: Set[str] = set()
    valid_stocks: List[Tuple[str, Sequence[Tuple[str, Any, Any, Any, Any]]]] = []
    for ts_code, bars in bars_by_code.items():
        if not bars or not is_hs_a_share(ts_code):
            continue
        if allowed_set is not None and ts_code not in allowed_set:
            continue
        valid_stocks.append((ts_code, bars))
        for b in bars:
            td = b[0]
            if td:
                all_dates_set.add(td)

    all_dates = sorted(all_dates_set)
    if len(all_dates) < 2:
        return [], {}, {}

    window_start = all_dates[0]
    prev_td_of = {all_dates[i]: all_dates[i - 1] for i in range(1, len(all_dates))}

    zt_total_d: Dict[str, int] = {d: 0 for d in all_dates}
    zt_ever_d: Dict[str, int] = {d: 0 for d in all_dates}
    dt_total_d: Dict[str, int] = {d: 0 for d in all_dates}
    up_cnt_d: Dict[str, int] = {d: 0 for d in all_dates}
    down_cnt_d: Dict[str, int] = {d: 0 for d in all_dates}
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
            # 未在 first_map 且首棒即对齐窗口首日：在长库截窗与便携库中均按老股放行，绝不误清空前 5 日
            true_first = first_bar_date
            is_new_ipo = False

        if is_new_ipo:
            if ts_code in prior_map:
                base_idx = int(prior_map[ts_code])
            elif true_first < first_bar_date:
                base_idx = IPO_GUARD_DAYS
            else:
                base_idx = 0
        else:
            base_idx = IPO_GUARD_DAYS

        ca_events = ca_map.get(ts_code)
        fac_stock = fac_all.get(ts_code) if not ca_events else None
        ratio = 0.20 if ts_code.startswith(("30", "68")) else 0.10
        up_mult = 1.0 + ratio
        dn_mult = 1.0 - ratio

        prev_close: Optional[float] = None
        prev_date: Optional[str] = None
        prev_is_zt = False
        valid_bar_n = 0

        for td, o_raw, h_raw, _l_raw, c_raw in bars:
            if type(c_raw) is float or type(c_raw) is int:
                c = float(c_raw)
                if not math.isfinite(c) or c <= 0.0:
                    continue
            else:
                c_opt = _as_float(c_raw)
                if c_opt is None or c_opt <= 0.0:
                    continue
                c = c_opt

            listing_idx = base_idx + valid_bar_n
            valid_bar_n += 1

            if prev_close is None or prev_date is None:
                prev_close = c
                prev_date = td
                prev_is_zt = False
                continue

            if is_new_ipo and listing_idx < IPO_GUARD_DAYS:
                prev_close = c
                prev_date = td
                prev_is_zt = False
                continue

            if ca_events:
                adj_prev = adjust_prev_close_corp_action(prev_close, ca_events, prev_date, td)
            elif fac_stock:
                adj_prev = adjust_prev_close_factor(
                    prev_close, fac_stock.get(prev_date), fac_stock.get(td)
                )
            else:
                adj_prev = prev_close

            if adj_prev <= 0.0 or not math.isfinite(adj_prev):
                prev_close = c
                prev_date = td
                prev_is_zt = False
                continue

            # 昨日涨停股在今日的溢价（要求昨日恰为紧邻上一市场交易日）
            if prev_is_zt and prev_date == prev_td_of.get(td):
                prem_rets_d[td].append((c - adj_prev) / adj_prev * 100.0)
                o = float(o_raw) if (type(o_raw) is float or type(o_raw) is int) else _as_float(o_raw)
                if o is not None and o > 0.0 and math.isfinite(o):
                    prem_open_d[td].append((o - adj_prev) / adj_prev * 100.0)

            if c > adj_prev + _EPS:
                up_cnt_d[td] += 1
            elif c < adj_prev - _EPS:
                down_cnt_d[td] += 1

            if type(h_raw) is float or type(h_raw) is int:
                h = float(h_raw)
                hi_eff = c if (h <= 0.0 or h < c or not math.isfinite(h)) else h
            else:
                h_opt = _as_float(h_raw)
                hi_eff = c if (h_opt is None or h_opt <= 0.0 or h_opt < c) else h_opt

            # 无损浮点快筛：仅边界标的进入 Decimal 精确分位判定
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

            prev_close = c
            prev_date = td
            prev_is_zt = is_zt

        if is_new_ipo and (base_idx + valid_bar_n) < IPO_GUARD_DAYS:
            recent_ipo_counts[ts_code] = base_idx + valid_bar_n

    # 逐日汇总连板、高度、三口径晋级率与昨涨停溢价（跳过无昨收的首日 all_dates[0]）
    days: List[Dict[str, Any]] = []
    prev_zt_streaks: Dict[str, int] = {}
    has_prev_pool = False

    for td in all_dates[1:]:
        cur_zt_set = zt_sets_d[td]
        cur_zt_streaks: Dict[str, int] = {
            code: prev_zt_streaks.get(code, 0) + 1 for code in cur_zt_set
        }
        zt = zt_total_d[td]
        ever = zt_ever_d[td]
        dt = dt_total_d[td]
        height = max(cur_zt_streaks.values()) if cur_zt_streaks else 0
        lb2plus = sum(1 for v in cur_zt_streaks.values() if v >= 2)
        reseal = round(zt / ever * 100.0, 2) if ever > 0 else None
        promo_detail = build_promotions_detail(
            prev_zt_streaks, cur_zt_set, has_prev_pool=has_prev_pool
        )
        prem = (
            summarize_premium(prem_rets_d[td], prem_open_d[td])
            if has_prev_pool
            else None
        )
        days.append({
            "trade_date": td,
            "zt_total": zt,
            "zt_ever": ever,
            "dt_total": dt,
            "reseal_rate": reseal,
            "height": height,
            "lb2plus": lb2plus,
            "up_cnt": up_cnt_d[td],
            "down_cnt": down_cnt_d[td],
            "promotions_detail": promo_detail,
            "premium": prem,
        })
        prev_zt_streaks = cur_zt_streaks
        has_prev_pool = True

    return days, prev_zt_streaks, recent_ipo_counts


# ---------------------------------------------------------------- 盘中实时 / 竞价计算

def _iter_normalized_quotes(
    quotes_map: Mapping[str, Mapping[str, Any]],
) -> Iterable[Tuple[str, Mapping[str, Any]]]:
    """将实时行情映射归一为去重后的 `(ts_code, rec)` 流（仅沪深 A 股）。"""
    seen: Set[str] = set()
    for raw_code, rec in quotes_map.items():
        if not isinstance(rec, Mapping):
            continue
        ts = normalize_ts_code(raw_code) or normalize_ts_code(rec.get("code"))
        if not ts or not is_hs_a_share(ts) or ts in seen:
            continue
        seen.add(ts)
        yield ts, rec


def compute_preopen_premium(
    quotes_map: Mapping[str, Mapping[str, Any]],
    prev_zt_codes: Iterable[str],
    *,
    eligible_names_live: Optional[Mapping[str, str]] = None,
    fallback_closes: Optional[Mapping[str, float]] = None,
) -> Optional[Dict[str, Any]]:
    """计算 09:25–09:30 集合竞价阶段昨日涨停股的开盘溢价。"""
    prev_set = {c for c in prev_zt_codes if is_hs_a_share(c)}
    if not prev_set or not quotes_map:
        return None
    use_wl = bool(eligible_names_live)
    wl = set(eligible_names_live.keys()) if use_wl and eligible_names_live else None
    fb = fallback_closes or {}

    rets: List[float] = []
    for ts, rec in _iter_normalized_quotes(quotes_map):
        if ts not in prev_set:
            continue
        if wl is not None and ts not in wl:
            continue
        pre = _as_float(rec.get("pre_close"))
        if pre is None or pre <= 0.0:
            pre = _as_float(fb.get(ts))
        if pre is None or pre <= 0.0:
            continue
        open_px = _as_float(rec.get("open"))
        price_px = _as_float(rec.get("price"))
        px = open_px if (open_px is not None and open_px > 0.0) else price_px
        if px is None or px <= 0.0:
            continue
        rets.append((px - pre) / pre * 100.0)

    return summarize_premium(rets, rets)


def compute_live_day(
    trade_date: str,
    quotes_map: Mapping[str, Mapping[str, Any]],
    prev_zt_streaks: Mapping[str, int],
    *,
    eligible_names_live: Optional[Mapping[str, str]] = None,
    use_orderbook: bool = False,
    recent_ipo_counts: Optional[Mapping[str, int]] = None,
    fallback_closes: Optional[Mapping[str, float]] = None,
) -> Optional[Dict[str, Any]]:
    """从实时行情快照现算当日单日情绪指标（含三口径晋级率与昨涨停溢价）。

    无任何有效沪深非 ST 个股报价时返回 None（绝不伪造 0 涨停假冰点）。
    """
    if not quotes_map:
        return None
    use_wl = bool(eligible_names_live)
    wl = set(eligible_names_live.keys()) if use_wl and eligible_names_live else None
    ipo_map = recent_ipo_counts or {}
    fb = fallback_closes or {}
    prev_set = set(prev_zt_streaks.keys())

    n_valid = 0
    zt_total = 0
    zt_ever = 0
    dt_total = 0
    up_cnt = 0
    down_cnt = 0
    cur_zt_set: Set[str] = set()
    prem_rets: List[float] = []
    prem_open_rets: List[float] = []

    for ts, rec in _iter_normalized_quotes(quotes_map):
        if wl is not None and ts not in wl:
            continue
        if ipo_map.get(ts, IPO_GUARD_DAYS) < IPO_GUARD_DAYS:
            continue

        price = _as_float(rec.get("price"))
        pre = _as_float(rec.get("pre_close"))
        if pre is None or pre <= 0.0:
            pre = _as_float(fb.get(ts))
        if price is None or price <= 0.0 or pre is None or pre <= 0.0:
            continue

        open_px = _as_float(rec.get("open"))
        high_px = _as_float(rec.get("high"))
        # 显式停牌/无成交防卫：开盘价与最高价均为 0 时跳过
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
            ts,
            pre,
            price,
            high_px,
            ask_vol1=rec.get("ask_vol1"),
            bid_vol1=rec.get("bid_vol1"),
            use_orderbook=use_orderbook,
        )
        if is_zt:
            zt_total += 1
            cur_zt_set.add(ts)
        if is_zt_ever:
            zt_ever += 1
        if is_dt:
            dt_total += 1

    if n_valid == 0:
        return None

    cur_zt_streaks = {code: prev_zt_streaks.get(code, 0) + 1 for code in cur_zt_set}
    height = max(cur_zt_streaks.values()) if cur_zt_streaks else 0
    lb2plus = sum(1 for v in cur_zt_streaks.values() if v >= 2)
    reseal = round(zt_total / zt_ever * 100.0, 2) if zt_ever > 0 else None
    promo_detail = build_promotions_detail(
        prev_zt_streaks, cur_zt_set, has_prev_pool=True
    )
    prem = summarize_premium(prem_rets, prem_open_rets)
    return {
        "trade_date": normalize_date8(trade_date),
        "zt_total": zt_total,
        "zt_ever": zt_ever,
        "dt_total": dt_total,
        "reseal_rate": reseal,
        "height": height,
        "lb2plus": lb2plus,
        "up_cnt": up_cnt,
        "down_cnt": down_cnt,
        "promotions_detail": promo_detail,
        "premium": prem,
        "n_stocks": n_valid,
    }
