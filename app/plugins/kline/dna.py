# -*- coding: utf-8 -*-
"""kline 个股 Stock-DNA 体检模块（`/api/p/kline/dna/{ts_code}`）。

架构边界：
- 零 `app.core.*` 导入，零直连数据库，零直连外部行情源，零写盘；
- 读 score 产物仅通过 `ctx.output_read("score", "latest")` 与
  `ctx.output_read("score", "dna_events_latest")`，并带轻量有界内存缓存（TTL 60s）；
- 读日线前复权数据通过同域 `_LD._local_daily_bars`（失败/缺失时回退 `_D.build_bars`）；
- 仅在 `include_5m=True` 时通过 `_LD._fetch_page(ctx, glb, "5m", 0, 720, "qfq")` 取 5m 微结构。
"""
from __future__ import annotations

import math
import statistics
import threading
import time
import types
import weakref
from typing import Any, Dict, List, Optional, Tuple

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")

_SCORE_CACHE_TTL_S = 60.0
_SCORE_CACHE_MAX = 64
_SCORE_CACHE_LOCK = threading.Lock()
_SCORE_CACHE: Dict[Tuple[int, str], Tuple[float, Any, Any]] = {}

_LOCAL_OWNER = types.SimpleNamespace(
    LOCAL_DAILY_ON=True,
    LOCAL_DAILY_DB=_C.LOCAL_DAILY_DB,
)

_NON_ASHARE_REASON = "仅支持 A 股个股 DNA 体检"
_DAILY_FETCH_LIMIT = 280


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _opt_float(val: Any, ndigits: Optional[int] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fv):
        return None
    return round(fv, ndigits) if ndigits is not None else fv


def _fmt_date_dash(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if len(s) >= 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(raw or "").strip()


def _fmt_date8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _normalize_a_share(ts_code: str) -> Optional[Tuple[str, str, str]]:
    """校验并规范化 A 股个股代码，返回 `(code_ts, code6, glb)`；非 A 股个股返回 None。"""
    raw = str(ts_code or "").strip().upper()
    if not raw or raw == "ALL" or raw.endswith(".TI") or raw.endswith(".CSI"):
        return None

    code6 = ""
    sfx = ""
    if "." in raw:
        body, _, tail = raw.partition(".")
        if len(body) == 6 and body.isdigit() and tail in ("SH", "SZ", "BJ"):
            code6, sfx = body, tail
        else:
            return None
    elif len(raw) == 8 and raw[:2] in ("SH", "SZ", "BJ") and raw[2:].isdigit():
        sfx, code6 = raw[:2], raw[2:]
    elif len(raw) == 6 and raw.isdigit():
        code6 = raw
        if code6.startswith(("60", "68")):
            sfx = "SH"
        elif code6.startswith(("00", "30")):
            sfx = "SZ"
        elif code6.startswith(("4", "8", "92")):
            sfx = "BJ"
        else:
            return None
    else:
        return None

    canon = f"{code6}.{sfx}"
    if _LD._is_index_like(canon) or _LD._is_fund_like(canon):
        return None

    if sfx == "SH" and not code6.startswith(("60", "68")):
        return None
    if sfx == "SZ" and not code6.startswith(("00", "30")):
        return None
    if sfx == "BJ" and not code6.startswith(("4", "8", "92")):
        return None

    return canon, code6, f"{sfx.lower()}{code6}"


def _cache_get(ctx: Any, key_name: str) -> Tuple[bool, Any]:
    key = (id(ctx), key_name)
    now_m = time.monotonic()
    with _SCORE_CACHE_LOCK:
        hit = _SCORE_CACHE.get(key)
        if hit is not None:
            if (now_m - hit[0]) < _SCORE_CACHE_TTL_S and _same_obj(hit[1], ctx):
                return True, hit[2]
            _SCORE_CACHE.pop(key, None)
    return False, None


def _cache_put(ctx: Any, key_name: str, value: Any) -> None:
    key = (id(ctx), key_name)
    now_m = time.monotonic()
    with _SCORE_CACHE_LOCK:
        if key not in _SCORE_CACHE and len(_SCORE_CACHE) >= _SCORE_CACHE_MAX:
            expired = [
                k for k, v in _SCORE_CACHE.items()
                if (now_m - v[0]) >= _SCORE_CACHE_TTL_S or (v[1] is not None and v[1]() is None)
            ]
            for k in expired:
                _SCORE_CACHE.pop(k, None)
            if len(_SCORE_CACHE) >= _SCORE_CACHE_MAX:
                oldest = min(_SCORE_CACHE, key=lambda k: _SCORE_CACHE[k][0])
                _SCORE_CACHE.pop(oldest, None)
        _SCORE_CACHE[key] = (now_m, _weak(ctx), value)


def clear_dna_cache() -> None:
    """清空进程内 score 产物缓存（供单元测试隔离使用）。"""
    with _SCORE_CACHE_LOCK:
        _SCORE_CACHE.clear()


def _read_score_latest_index(ctx: Any) -> Optional[Dict[str, Any]]:
    """读取 `score/latest.json` 并缓存按 `code6` 建好的索引。"""
    found, cached = _cache_get(ctx, "score_latest_idx")
    if found:
        return cached
    reader = getattr(ctx, "output_read", None)
    if not callable(reader):
        return None
    try:
        doc = reader("score", "latest")
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict):
        _cache_put(ctx, "score_latest_idx", None)
        return None
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    by_code6: Dict[str, Dict[str, Any]] = {}
    for row in doc.get("rows") or []:
        if not isinstance(row, dict):
            continue
        c6 = str(row.get("code6") or "").strip()
        if c6:
            by_code6[c6] = row
    idx = {"asof": meta.get("asof"), "rows": by_code6}
    _cache_put(ctx, "score_latest_idx", idx)
    return idx


def _read_dna_events_doc(ctx: Any) -> Optional[Dict[str, Any]]:
    """读取 `score/dna_events_latest.json` 并带 TTL 缓存。"""
    found, cached = _cache_get(ctx, "score_dna_events")
    if found:
        return cached
    reader = getattr(ctx, "output_read", None)
    if not callable(reader):
        return None
    try:
        doc = reader("score", "dna_events_latest")
    except Exception:  # noqa: BLE001
        doc = None
    out = doc if isinstance(doc, dict) else None
    _cache_put(ctx, "score_dna_events", out)
    return out


def _load_daily_qfq_bars(ctx: Any, canon_ts: str, want: int = _DAILY_FETCH_LIMIT) -> List[Dict[str, Any]]:
    """优先读本地 `track_pool.db` 前复权日线，缺失或不可用时回退 `_D.build_bars`。"""
    bars: Optional[List[Dict[str, Any]]] = None
    try:
        bars = _LD._local_daily_bars(ctx, canon_ts, want, owner=_LOCAL_OWNER)
    except Exception:  # noqa: BLE001
        bars = None

    if bars:
        return bars

    try:
        res = _D.build_bars(ctx, canon_ts, want, "qfq")
    except Exception:  # noqa: BLE001
        return []

    raw_bars = res.get("bars") if isinstance(res, dict) else None
    if not isinstance(raw_bars, list):
        return []

    out: List[Dict[str, Any]] = []
    for b in raw_bars:
        if not isinstance(b, dict):
            continue
        d8 = _fmt_date8(b.get("date") or b.get("t"))
        o = _opt_float(b.get("open") if "open" in b else b.get("o"))
        h = _opt_float(b.get("high") if "high" in b else b.get("h"))
        l = _opt_float(b.get("low") if "low" in b else b.get("l"))
        c = _opt_float(b.get("close") if "close" in b else b.get("c"))
        v = _opt_float(b.get("volume") if "volume" in b else b.get("v")) or 0.0
        if not d8 or None in (o, h, l, c):
            continue
        out.append({"t": d8, "o": o, "h": h, "l": l, "c": c, "v": v})
    out.sort(key=lambda x: x["t"])
    return out


def _compute_box250(bars: List[Dict[str, Any]]) -> Optional[Dict[str, float]]:
    if not bars:
        return None
    win = bars[-250:]
    low = min(float(b["l"]) for b in win)
    high = max(float(b["h"]) for b in win)
    close = float(win[-1]["c"])
    amp_pct = round((high / low - 1.0) * 100.0, 2) if low > 1e-6 else 0.0
    if (high - low) > 1e-6:
        pos_pct = round(max(0.0, min(100.0, (close - low) / (high - low) * 100.0)), 1)
    else:
        pos_pct = 50.0
    return {
        "low": round(low, 3),
        "high": round(high, 3),
        "close": round(close, 3),
        "amp_pct": amp_pct,
        "pos_pct": pos_pct,
    }


def _compute_impulses(bars: List[Dict[str, Any]], max_items: int = 5) -> List[Dict[str, Any]]:
    """提取最近 5 根大阳脉冲（`ret1 >= 5%` 且 `close > open`），按最新在前返回。"""
    n = len(bars)
    found: List[Dict[str, Any]] = []
    for i in range(1, n):
        prev_c = float(bars[i - 1]["c"])
        if prev_c <= 1e-6:
            continue
        o = float(bars[i]["o"])
        c = float(bars[i]["c"])
        ret1 = (c / prev_c - 1.0) * 100.0
        if ret1 < 5.0 or c <= o:
            continue

        def _fwd(step: int) -> Optional[float]:
            if i + step >= n or c <= 1e-6:
                return None
            return round((float(bars[i + step]["c"]) / c - 1.0) * 100.0, 2)

        t1 = _fwd(1)
        t3 = _fwd(3)
        t5 = _fwd(5)
        nxt = bars[i + 1:min(i + 6, n)]
        min_nxt_c = min((float(x["c"]) for x in nxt), default=None)
        imp_gain = c - prev_c
        akill = False
        if min_nxt_c is not None and min_nxt_c <= o:
            akill = True
        elif i + 5 < n and imp_gain > 1e-6:
            if (c - float(bars[i + 5]["c"])) / imp_gain >= 0.70:
                akill = True

        found.append({
            "d": _fmt_date8(bars[i]["t"]),
            "ret1": round(ret1, 2),
            "t1": t1,
            "t3": t3,
            "t5": t5,
            "akill": akill,
        })
    return list(reversed(found[-max_items:]))


def _normalize_cached_markers(raw_events: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_events, list):
        return []
    out: List[Dict[str, Any]] = []
    for ev in raw_events:
        if not isinstance(ev, dict):
            continue
        t = str(ev.get("t") or "").strip().lower()
        if t not in ("akill", "fbrk"):
            continue
        d8 = _fmt_date8(ev.get("d"))
        if not d8:
            continue
        r5 = _opt_float(ev.get("r5"), 2)
        l2_r5 = _opt_float(ev.get("l2_r5"), 2)
        out.append({
            "d": d8,
            "t": t,
            "label": "独立A杀" if t == "akill" else "20日假突破",
            "r5": 0.0 if r5 is None else r5,
            "l2_r5": 0.0 if l2_r5 is None else l2_r5,
        })
    out.sort(key=lambda x: (x["d"], x["t"]))
    return out


def _mkt_ret1_map(events_doc: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """从 `dna_events_latest.json["mkt_ctx"]` 提取 `{YYYYMMDD: mkt_ret1_frac}`。"""
    if not isinstance(events_doc, dict):
        return {}
    ctx_map = events_doc.get("mkt_ctx")
    if not isinstance(ctx_map, dict):
        return {}
    dates = ctx_map.get("dates")
    vals = ctx_map.get("mkt_ret1")
    if not isinstance(dates, list) or not isinstance(vals, list):
        return {}
    out: Dict[str, float] = {}
    for d, v in zip(dates, vals):
        d8 = _fmt_date8(d)
        fv = _opt_float(v)
        if not d8 or fv is None:
            continue
        out[d8] = fv / 100.0 if abs(fv) > 1.0 else fv
    return out


def _load_sector_close_map(ctx: Any, sector_code: str, limit: int = 320) -> Dict[str, float]:
    """只读查询 `ths_index.db::index_daily` 获取所属板块收盘价映射 `{YYYYMMDD: close}`（带 TTL 缓存）。"""
    sec_u = str(sector_code or "").strip().upper()
    if not sec_u:
        return {}
    cache_key = f"sec_c:{sec_u}"
    found, cached = _cache_get(ctx, cache_key)
    if found and isinstance(cached, dict):
        return cached
    out: Dict[str, float] = {}
    try:
        with _C._db_conn(ctx, _C.INDEX_DB) as conn:
            rows = _C._rows(
                conn,
                "SELECT date, c FROM index_daily WHERE code=? AND c IS NOT NULL ORDER BY date DESC LIMIT ?",
                [sec_u, int(limit)],
            )
        for r in rows:
            d8 = _fmt_date8(r[0])
            cv = _opt_float(r[1])
            if d8 and cv is not None and cv > 1e-6:
                out[d8] = cv
    except Exception:  # noqa: BLE001
        out = {}
    _cache_put(ctx, cache_key, out)
    return out


def _build_window_curve(
    bars: List[Dict[str, Any]],
    s_idx: int,
    r_idx: int,
    sector_closes: Dict[str, float],
    mkt_ret1_map: Dict[str, float],
) -> Dict[str, Any]:
    """构建 `[s-2 .. r+2]` 三线归一累计涨跌幅曲线（锚定 `b_idx = max(0, s-1)` 为 0.0%）。"""
    n = len(bars)
    w0 = max(0, s_idx - 2)
    w1 = min(n - 1, r_idx + 2)
    b_idx = max(0, s_idx - 1)
    base_c = float(bars[b_idx]["c"])
    dates = [_fmt_date8(bars[k]["t"]) for k in range(w0, w1 + 1)]
    stock_curve: List[Optional[float]] = []
    for k in range(w0, w1 + 1):
        ck = float(bars[k]["c"])
        stock_curve.append(round((ck / base_c - 1.0) * 100.0, 2) if base_c > 1e-6 else None)

    base_d = _fmt_date8(bars[b_idx]["t"])
    sec_curve: List[Optional[float]] = []
    sec_base = sector_closes.get(base_d)
    if sec_base is not None and sec_base > 1e-6:
        for d8 in dates:
            sv = sector_closes.get(d8)
            sec_curve.append(round((sv / sec_base - 1.0) * 100.0, 2) if sv is not None else None)

    mkt_curve: List[Optional[float]] = []
    m_len = len(dates)
    base_rel = b_idx - w0
    covered = sum(1 for d8 in dates if d8 in mkt_ret1_map)
    if covered >= max(2, (m_len + 1) // 2):
        lvl: List[Optional[float]] = [None] * m_len
        lvl[base_rel] = 1.0
        cur = 1.0
        for pos in range(base_rel + 1, m_len):
            r1 = mkt_ret1_map.get(dates[pos])
            if r1 is None:
                lvl[pos] = None
            else:
                cur = cur * (1.0 + r1)
                lvl[pos] = cur
        cur = 1.0
        for pos in range(base_rel - 1, -1, -1):
            r1_next = mkt_ret1_map.get(dates[pos + 1])
            if r1_next is None or (1.0 + r1_next) <= 1e-6:
                lvl[pos] = None
            else:
                cur = cur / (1.0 + r1_next)
                lvl[pos] = cur
        mkt_curve = [round((v - 1.0) * 100.0, 2) if v is not None else None for v in lvl]

    return {
        "dates": dates,
        "t0_i": s_idx - w0,
        "t5_i": r_idx - w0,
        "base_i": base_rel,
        "stock": stock_curve,
        "sector": sec_curve,
        "market": mkt_curve,
    }


def _enrich_markers_with_evidence(
    markers: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    sector_closes: Dict[str, float],
    mkt_ret1_map: Dict[str, float],
    mkt_ret5_map: Dict[str, float],
    sector_name: str,
) -> List[Dict[str, Any]]:
    """为每条案发现场 marker 补充起爆日、关键防守价位、同期对照与三线对比曲线。"""
    by_day = {_fmt_date8(b["t"]): i for i, b in enumerate(bars)}
    sec_label = str(sector_name or "").strip() or "板块"
    enriched: List[Dict[str, Any]] = []
    for m in markers:
        item = dict(m)
        d8 = _fmt_date8(item.get("d"))
        r5 = float(item.get("r5") or 0.0)
        l2_r5 = float(item.get("l2_r5") or 0.0)
        item["excess_r5"] = round(r5 - l2_r5, 2)
        mr5 = mkt_ret5_map.get(d8)
        item["mkt_r5"] = round(mr5 * 100.0, 2) if mr5 is not None else None
        item["sector_name"] = sec_label

        r_idx = by_day.get(d8)
        if r_idx is not None and r_idx >= 5:
            s_idx = r_idx - 5
            b_s = bars[s_idx]
            b_r = bars[r_idx]
            o_s = float(b_s["o"])
            c_s = float(b_s["c"])
            c_r = float(b_r["c"])
            prev_c_s = float(bars[s_idx - 1]["c"]) if s_idx >= 1 else 0.0
            item["s_d"] = _fmt_date8(b_s["t"])
            item["s_close"] = round(c_s, 3)
            item["r_close"] = round(c_r, 3)
            if s_idx >= 1 and prev_c_s > 1e-6:
                item["s_ret1"] = round((c_s / prev_c_s - 1.0) * 100.0, 2)
            if item.get("t") == "akill":
                min_c5 = min(float(bars[k]["c"]) for k in range(s_idx + 1, r_idx + 1))
                c_sm2 = float(bars[s_idx - 2]["c"]) if s_idx >= 2 else 0.0
                if prev_c_s > 1e-6 and (c_s - prev_c_s) > 0.005 * c_s:
                    imp_gain = c_s - prev_c_s
                elif c_sm2 > 1e-6 and (c_s - c_sm2) > 0.005 * c_s:
                    imp_gain = c_s - c_sm2
                elif (c_s - o_s) > 0.005 * c_s:
                    imp_gain = c_s - o_s
                else:
                    imp_gain = 0.0
                item["ref_price"] = round(o_s, 3)
                item["ref_label"] = "起爆开盘"
                item["breach_open"] = bool(min_c5 <= o_s)
                if imp_gain > 0.0:
                    gb = (c_s - c_r) / imp_gain * 100.0
                    item["giveback_pct"] = round(max(-200.0, min(500.0, gb)), 1)
                else:
                    item["giveback_pct"] = None
            elif item.get("t") == "fbrk" and s_idx > 0:
                hhv20 = max(float(bars[k]["h"]) for k in range(max(0, s_idx - 20), s_idx))
                item["ref_price"] = round(hhv20, 3)
                item["ref_label"] = "20日前高"
                if hhv20 > 1e-6:
                    item["below_ref_pct"] = round((c_r / hhv20 - 1.0) * 100.0, 2)
            item["curve"] = _build_window_curve(bars, s_idx, r_idx, sector_closes, mkt_ret1_map)
        enriched.append(item)
    return enriched


def _ols_r2_2factor(y: List[float], x1: List[float], x2: Optional[List[float]]) -> float:
    """纯 Python 计算 `y ~ 1 + x1 (+ x2)` 决定系数 R^2，结果裁剪到 [0, 1]。"""
    n = len(y)
    if n < 10:
        return 0.0
    my = sum(y) / n
    m1 = sum(x1) / n
    vyy = sum((yi - my) ** 2 for yi in y)
    v11 = sum((a - m1) ** 2 for a in x1)
    v1y = sum((a - m1) * (yi - my) for a, yi in zip(x1, y))
    if vyy <= 1e-12:
        return 0.0
    if x2 is not None and len(x2) == n:
        m2 = sum(x2) / n
        v22 = sum((b - m2) ** 2 for b in x2)
        v12 = sum((a - m1) * (b - m2) for a, b in zip(x1, x2))
        v2y = sum((b - m2) * (yi - my) for b, yi in zip(x2, y))
        det = v11 * v22 - v12 * v12
        if det > 1e-16:
            b1 = (v22 * v1y - v12 * v2y) / det
            b2 = (-v12 * v1y + v11 * v2y) / det
            r2 = (b1 * v1y + b2 * v2y) / vyy
            return max(0.0, min(1.0, r2))
    if v11 <= 1e-12:
        return 0.0
    r2_1 = (v1y * v1y) / (v11 * vyy)
    return max(0.0, min(1.0, r2_1))


def _pearson(a: List[float], b: List[float]) -> Optional[float]:
    n = len(a)
    if n < 15 or len(b) != n:
        return None
    ma = sum(a) / n
    mb = sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 1e-12 or vb <= 1e-12:
        return None
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return max(-1.0, min(1.0, cov / math.sqrt(va * vb)))


def _compute_divergence(
    bars: List[Dict[str, Any]],
    sector_closes: Dict[str, float],
    mkt_ret1_map: Dict[str, float],
    sector_name: str,
) -> Dict[str, Any]:
    """近 120 日板块联动与逆势怪异诊断（显式区分怪异逆势与良性抗跌）。"""
    if len(bars) < 35:
        return {"available": False}
    win = bars[-121:]
    sec_dates = sorted(sector_closes.keys())
    sec_ret1: Dict[str, float] = {}
    for i in range(1, len(sec_dates)):
        d_prev, d_cur = sec_dates[i - 1], sec_dates[i]
        p0, p1 = sector_closes[d_prev], sector_closes[d_cur]
        if p0 > 1e-6:
            sec_ret1[d_cur] = max(-0.22, min(0.22, p1 / p0 - 1.0))

    ys: List[float] = []
    ms: List[float] = []
    ss: List[float] = []
    sec_pairs: List[Tuple[float, float]] = []
    weird_dump = 0
    weird_spike = 0
    strong_resist = 0
    has_sec = False

    for i in range(1, len(win)):
        prev_c = float(win[i - 1]["c"])
        if prev_c <= 1e-6:
            continue
        o = float(win[i]["o"])
        h = float(win[i]["h"])
        l = float(win[i]["l"])
        c = float(win[i]["c"])
        d8 = _fmt_date8(win[i]["t"])
        r1 = max(-0.22, min(0.22, c / prev_c - 1.0))
        mr1 = mkt_ret1_map.get(d8)
        sr1 = sec_ret1.get(d8)
        if mr1 is None and sr1 is None:
            continue
        if mr1 is not None and sr1 is not None:
            has_sec = True
            ys.append(r1)
            ms.append(mr1)
            ss.append(sr1)
            sec_pairs.append((r1, sr1))
        elif mr1 is not None:
            ys.append(r1)
            ms.append(mr1)
        elif sr1 is not None:
            has_sec = True
            ys.append(r1)
            ms.append(sr1)
            sec_pairs.append((r1, sr1))

        peer_r = sr1 if sr1 is not None else mr1
        if peer_r is None:
            continue
        base = max(o, prev_c)
        hl = max(h - l, 1e-6)
        spike_pct = (h / base - 1.0) if base > 1e-6 else 0.0
        fade_ratio = (h - c) / hl
        if peer_r >= 0.012 and (r1 <= -0.01 or (r1 <= 0.0 and spike_pct >= 0.02 and fade_ratio >= 0.60)):
            weird_dump += 1
        elif peer_r <= -0.008 and (mr1 is None or mr1 <= -0.005) and spike_pct >= 0.03 and fade_ratio >= 0.60:
            weird_spike += 1
        elif peer_r <= -0.012 and r1 >= 0.005 and fade_ratio < 0.55:
            strong_resist += 1

    if len(ys) < 30:
        return {"available": False}

    use_x2 = ss if (has_sec and len(ss) == len(ys)) else None
    r2 = _ols_r2_2factor(ys, ms, use_x2)
    decouple_pct = round((1.0 - r2) * 100.0, 1)
    corr_sec: Optional[float] = None
    if len(sec_pairs) >= 15:
        sub_p = sec_pairs[-60:]
        pv = _pearson([p[0] for p in sub_p], [p[1] for p in sub_p])
        if pv is not None:
            corr_sec = round(pv, 2)

    weird_days = weird_dump + weird_spike
    if decouple_pct >= 80.0 and weird_days >= 6:
        tag, level = "独行怪庄", "bad"
    elif decouple_pct >= 75.0 or weird_days >= 5:
        tag, level = "爱唱反调", "warn"
    elif strong_resist >= 6 and weird_days <= 2:
        tag, level = "硬核抗揍", "good"
    else:
        tag, level = "规矩跟班", "mut"

    return {
        "available": True,
        "sector_name": (str(sector_name or "").strip() if has_sec else "") or "大盘",
        "n_days": len(ys),
        "decouple_pct": decouple_pct,
        "corr_sector": corr_sec,
        "weird_dump_120": weird_dump,
        "weird_spike_120": weird_spike,
        "weird_days_120": weird_days,
        "strong_resist_120": strong_resist,
        "tag": tag,
        "level": level,
    }


def _mkt_ret5_map(events_doc: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """从 `dna_events_latest.json["mkt_ctx"]` 提取 `{YYYYMMDD: mkt_ret5_frac}`。"""
    if not isinstance(events_doc, dict):
        return {}
    ctx_map = events_doc.get("mkt_ctx")
    if not isinstance(ctx_map, dict):
        return {}
    dates = ctx_map.get("dates")
    vals = ctx_map.get("mkt_ret5")
    if not isinstance(dates, list) or not isinstance(vals, list):
        return {}
    out: Dict[str, float] = {}
    for d, v in zip(dates, vals):
        d8 = _fmt_date8(d)
        fv = _opt_float(v)
        if not d8 or fv is None:
            continue
        out[d8] = fv / 100.0 if abs(fv) > 1.0 else fv
    return out


def _compute_local_r1_fallback(
    bars: List[Dict[str, Any]],
    mkt_ret5_by_date: Dict[str, float],
) -> Tuple[List[Dict[str, Any]], int, int, int, bool]:
    """个股未入 `score/latest.json` 时的单票近似 R1 案发现场计算（纯本地/对照 mkt_ctx）。"""
    n = len(bars)
    if n < 6:
        return [], 0, 0, 0, False

    markers: List[Dict[str, Any]] = []
    idio_akill_120 = 0
    victim_akill_120 = 0
    imp_120 = 0
    idio_fbrk_250 = 0

    win_120_start = max(0, n - 120)
    win_250_start = max(0, n - 250)
    win_260_start = max(0, n - 260)

    for r in range(5, n):
        s = r - 5
        c_s = float(bars[s]["c"])
        c_r = float(bars[r]["c"])
        if c_s <= 1e-6:
            continue
        ret5 = c_r / c_s - 1.0
        d_r = _fmt_date8(bars[r]["t"])
        mkt_r5 = mkt_ret5_by_date.get(d_r, 0.0)

        # 1) R1 独立 A 杀（严格滞后至兑现日 r = s + 5）
        is_imp = False
        prev_c_s = float(bars[s - 1]["c"]) if s >= 1 else 0.0
        if s >= 1 and prev_c_s > 1e-6 and (c_s / prev_c_s - 1.0) >= 0.05:
            is_imp = True
        elif s >= 2:
            c_sm2 = float(bars[s - 2]["c"])
            if c_sm2 > 1e-6 and (c_s / c_sm2 - 1.0) >= 0.08:
                is_imp = True

        if is_imp:
            if r >= win_120_start:
                imp_120 += 1
            o_s = float(bars[s]["o"])
            min_c5 = min(float(bars[k]["c"]) for k in range(s + 1, r + 1))
            imp_gain = max(c_s - prev_c_s, 1e-6) if prev_c_s > 1e-6 else max(c_s - o_s, 1e-6)
            raw_akill = (min_c5 <= o_s) or ((c_s - c_r) / imp_gain >= 0.70)
            if raw_akill:
                idio_akill = ((ret5 - mkt_r5) <= -0.04) and (mkt_r5 > -0.03)
                if idio_akill:
                    if r >= win_120_start:
                        idio_akill_120 += 1
                    if r >= win_260_start:
                        markers.append({
                            "d": d_r,
                            "t": "akill",
                            "label": "独立A杀",
                            "r5": round(ret5 * 100.0, 2),
                            "l2_r5": round(mkt_r5 * 100.0, 2),
                        })
                elif r >= win_120_start:
                    victim_akill_120 += 1

        # 2) R1 20 日独立假突破（兑现日 r = s + 5）
        if s >= 13:
            hhv_s = max(float(bars[k]["h"]) for k in range(max(0, s - 20), s))
            hhv_sm1 = max(float(bars[k]["h"]) for k in range(max(0, s - 21), s - 1))
            brk20 = (c_s > hhv_s) and (float(bars[s - 1]["c"]) <= hhv_sm1)
            if brk20 and c_r < hhv_s:
                idio_fbrk = ((ret5 - mkt_r5) <= -0.03) and (mkt_r5 > -0.04)
                if idio_fbrk:
                    if r >= win_250_start:
                        idio_fbrk_250 += 1
                    if r >= win_260_start:
                        markers.append({
                            "d": d_r,
                            "t": "fbrk",
                            "label": "20日假突破",
                            "r5": round(ret5 * 100.0, 2),
                            "l2_r5": round(mkt_r5 * 100.0, 2),
                        })

    drift_alarm = bool(idio_akill_120 >= 2 and (idio_akill_120 / max(imp_120, 1)) >= 0.50)
    markers.sort(key=lambda x: (x["d"], x["t"]))
    return markers, idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm


def _build_verdict(
    level: str,
    r3_score: Optional[float],
    idio_akill_120: int,
    victim_akill_120: int,
    idio_fbrk_250: int,
    drift_alarm: bool,
    sec_vol_badge: str,
    has_bars: bool,
) -> str:
    sc_txt = f"{r3_score:.0f}/100" if r3_score is not None else "--"
    if level == "bad":
        tail = "且近半年触发恶庄漂移预警，" if drift_alarm else ""
        return f"独立恶庄高危（健康分 {sc_txt}）：近半年独立A杀 {idio_akill_120} 次，{tail}拉升后极易反手闷杀，建议回避。"
    if level == "warn":
        return f"恶庄警惕（健康分 {sc_txt}）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，追高需严控节奏。"
    if level == "mid":
        return f"股性一般（健康分 {sc_txt}）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，虽未触及恶庄红线，仍需留意洗盘与回撤波动。"
    if level == "clean":
        if drift_alarm:
            return f"历史基因尚可（{sc_txt}），但近半年独立A杀 {idio_akill_120} 次触发漂移预警，警惕近期变脸。"
        if idio_akill_120 == 0:
            if sec_vol_badge:
                return f"个股股性干净（健康分 {sc_txt}），所属高波板块波动属行业属性，非个股恶庄。"
            if victim_akill_120 > 0:
                return f"股性干净（健康分 {sc_txt}），近半年 {victim_akill_120} 次回撤系大盘/板块连累已免责。"
            return f"股性相对干净（健康分 {sc_txt}），近半年未见独立A杀记录。"
        if sec_vol_badge:
            return f"总体股性正常（健康分 {sc_txt}），近半年有 {idio_akill_120} 次独立A杀、{idio_fbrk_250} 次20日假突破；高波板块波动属行业属性。"
        return f"总体股性正常（健康分 {sc_txt}），近半年有 {idio_akill_120} 次独立A杀、{idio_fbrk_250} 次20日假突破，未达恶庄高危线但追高仍需留心。"
    if not has_bars:
        return "未入打分库且暂无足够日线数据，暂无法完成股性体检。"
    if idio_akill_120 >= 2:
        return f"未入打分库（本地体检）：近半年检测到 {idio_akill_120} 次独立A杀，短线追高需谨慎。"
    return f"未入打分库（本地体检）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，暂未见明显恶庄痕迹。"


def _compute_m5_check(ctx: Any, glb: str, r3_tox: Optional[float], include_5m: bool) -> Dict[str, Any]:
    if not include_5m:
        return {
            "requested": False,
            "available": False,
            "status": "not_requested",
            "n_bars": 0,
            "n_days": 0,
            "spike_fade_rate": None,
            "down_vol_share": None,
            "disguised_flag": False,
            "note": "未请求5分钟深检（按需触发）",
        }

    unavail = {
        "requested": True,
        "available": False,
        "status": "unavailable",
        "n_bars": 0,
        "n_days": 0,
        "spike_fade_rate": None,
        "down_vol_share": None,
        "disguised_flag": False,
        "note": "5分钟行情源暂不可用（离线或无分钟线数据）",
    }

    if getattr(ctx, "quotes", None) is None:
        return unavail

    try:
        raw_items = _LD._fetch_page(ctx, glb, "5m", 0, 720, "qfq")
    except Exception:  # noqa: BLE001
        return unavail

    if not raw_items:
        return unavail

    m5_bars: List[Dict[str, Any]] = []
    for it in raw_items:
        if isinstance(it, dict):
            t = str(it.get("t") or "")
            o = _opt_float(it.get("o"))
            h = _opt_float(it.get("h"))
            l = _opt_float(it.get("l"))
            c = _opt_float(it.get("c"))
            v = _opt_float(it.get("v")) or 0.0
            if t and None not in (o, h, l, c):
                m5_bars.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": v})
        else:
            parsed = _C._bar_dict(it, True)
            if parsed is not None:
                m5_bars.append(parsed)

    if len(m5_bars) < 5:
        return unavail

    m5_bars.sort(key=lambda b: b["t"])
    n_bars = len(m5_bars)
    n_days = len({str(b["t"])[:8] for b in m5_bars if len(str(b["t"])) >= 8})

    # 1) 5m 冲高回落率：冲高 bar（高点相对 max(开,前收) >= 0.6%）中 (h-c)/(h-l) >= 0.55 的占比
    spike_cnt = 0
    fade_cnt = 0
    for i, b in enumerate(m5_bars):
        o, h, l, c = float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"])
        prev_c = float(m5_bars[i - 1]["c"]) if i > 0 else o
        base = max(o, prev_c)
        hl = h - l
        if base > 1e-6 and hl > 1e-6 and (h / base - 1.0) >= 0.006:
            spike_cnt += 1
            if (h - c) / hl >= 0.55:
                fade_cnt += 1
    spike_fade_rate = round(fade_cnt / spike_cnt, 4) if spike_cnt > 0 else 0.0

    # 2) 5m 放量 bar 阴量占比
    pos_vols = [float(b["v"]) for b in m5_bars if float(b["v"]) > 0]
    med_vol = statistics.median(pos_vols) if pos_vols else 0.0
    hv_bars: List[Tuple[int, Dict[str, Any]]] = [
        (i, b) for i, b in enumerate(m5_bars) if med_vol > 0 and float(b["v"]) >= 1.5 * med_vol
    ]
    if len(hv_bars) < 5:
        hv_bars = [(i, b) for i, b in enumerate(m5_bars) if float(b["v"]) > 0]

    total_hv_vol = 0.0
    down_hv_vol = 0.0
    for i, b in hv_bars:
        v = float(b["v"])
        o, c = float(b["o"]), float(b["c"])
        prev_c = float(m5_bars[i - 1]["c"]) if i > 0 else o
        total_hv_vol += v
        if (c < o) or (c == o and c < prev_c):
            down_hv_vol += v
    down_vol_share = round(down_hv_vol / total_hv_vol, 4) if total_hv_vol > 0 else 0.0

    m5_toxic = 0.5 * spike_fade_rate + 0.5 * down_vol_share
    disguised_flag = bool(r3_tox is not None and r3_tox < 0.70 and m5_toxic >= 0.75)

    if disguised_flag:
        note = "警惕笑面虎（伪装恶庄）：日线看似温和，但5分钟高频冲高回落与放量砸盘特征显著。"
    elif m5_toxic >= 0.65:
        note = "5分钟微结构偏燥，日内冲高回落或放量阴线占比较高，注意盘中承接。"
    else:
        note = "5分钟微结构正常，未见明显日内伪装出货特征。"

    return {
        "requested": True,
        "available": True,
        "status": "ok",
        "n_bars": n_bars,
        "n_days": n_days,
        "spike_fade_rate": spike_fade_rate,
        "down_vol_share": down_vol_share,
        "disguised_flag": disguised_flag,
        "note": note,
    }


def build_dna(ctx: Any, ts_code: str, include_5m: bool = False) -> Dict[str, Any]:
    """构造 `/api/p/kline/dna/{ts_code}` 完整响应。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {
            "ok": True,
            "available": False,
            "global_index": True,
            "code": str(spec.get("code") or ts_code),
            "reason": _NON_ASHARE_REASON,
        }
    norm = _normalize_a_share(ts_code)
    if norm is None:
        return {
            "ok": True,
            "available": False,
            "code": ts_code,
            "reason": _NON_ASHARE_REASON,
        }

    canon_ts, code6, glb = norm
    if _C._is_sim_replay(ctx):
        return {
            "ok": True,
            "available": False,
            "sim_sealed": True,
            "code": canon_ts,
            "reason": "回放态已封存现态 Stock-DNA（防未来函数剧透）",
        }
    score_idx = _read_score_latest_index(ctx)
    events_doc = _read_dna_events_doc(ctx)
    row = score_idx["rows"].get(code6) if isinstance(score_idx, dict) else None
    bars = _load_daily_qfq_bars(ctx, canon_ts, want=_DAILY_FETCH_LIMIT)

    box250 = _compute_box250(bars)
    impulses = _compute_impulses(bars, max_items=5)

    in_score = isinstance(row, dict)
    source = "score_cache+local_daily" if in_score else "local_daily_only"

    asof = ""
    if in_score and score_idx and score_idx.get("asof"):
        asof = _fmt_date_dash(score_idx.get("asof"))
    elif bars:
        asof = _fmt_date_dash(bars[-1]["t"])

    cached_events_map = (
        events_doc.get("events")
        if isinstance(events_doc, dict) and isinstance(events_doc.get("events"), dict)
        else {}
    )
    has_cached_events = code6 in cached_events_map

    mkt_ret1_map = _mkt_ret1_map(events_doc)
    mkt_ret5_map = _mkt_ret5_map(events_doc)
    sector_code = str(row.get("sector_code") or "").strip().upper() if in_score else ""
    sector_name = str(row.get("sector_name") or "").strip() if in_score else ""
    sector_closes = _load_sector_close_map(ctx, sector_code) if sector_code else {}

    if in_score:
        r3_tox = _opt_float(row.get("dna_r3_tox"), 4)
        r3_score = _opt_float(row.get("dna_r3_score"), 1)
        if r3_score is None and r3_tox is not None:
            r3_score = round((1.0 - r3_tox) * 100.0, 1)
        r1_pct = _opt_float(row.get("dna_r1_pct"), 4)
        r2_pct = _opt_float(row.get("dna_r2_pct"), 4)
        if r3_tox is None:
            level = "na"
        elif r3_tox >= 0.90:
            level = "bad"
        elif r3_tox >= 0.80:
            level = "warn"
        elif r3_tox >= 0.50:
            level = "mid"
        else:
            level = "clean"
        sec_vol_pct = _opt_float(row.get("sec_vol_pct"), 4)
        sec_vol_badge = str(
            row.get("sec_vol_badge")
            or ("高波板块" if (sec_vol_pct is not None and sec_vol_pct >= 0.80) else "")
        )
        idio_akill_120 = int(row.get("dna_idio_akill_120") or 0)
        victim_akill_120 = int(row.get("dna_victim_akill_120") or 0)
        idio_fbrk_250 = int(row.get("dna_idio_fbrk_250") or 0)
        drift_alarm = bool(row.get("dna_drift_alarm"))
        if level == "bad":
            badge = "吃人屠夫"
        elif level == "warn":
            badge = "恶庄警惕"
        elif level == "mid":
            badge = "股性一般"
        elif level == "clean":
            badge = "偶有抽风" if idio_akill_120 > 0 else "清白良民"
        else:
            badge = ""

        if has_cached_events:
            markers = _normalize_cached_markers(cached_events_map.get(code6))
        else:
            markers, _, _, _, _ = _compute_local_r1_fallback(bars, mkt_ret5_map)
    else:
        r3_tox = None
        r3_score = None
        r1_pct = None
        r2_pct = None
        badge = ""
        level = "na"
        sec_vol_pct = None
        sec_vol_badge = ""
        if has_cached_events:
            markers = _normalize_cached_markers(cached_events_map.get(code6))
            _, idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm = _compute_local_r1_fallback(
                bars, mkt_ret5_map
            )
        else:
            markers, idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm = _compute_local_r1_fallback(
                bars, mkt_ret5_map
            )

    markers = _enrich_markers_with_evidence(
        markers, bars, sector_closes, mkt_ret1_map, mkt_ret5_map, sector_name
    )
    divergence = _compute_divergence(bars, sector_closes, mkt_ret1_map, sector_name)

    verdict = _build_verdict(
        level=level,
        r3_score=r3_score,
        idio_akill_120=idio_akill_120,
        victim_akill_120=victim_akill_120,
        idio_fbrk_250=idio_fbrk_250,
        drift_alarm=drift_alarm,
        sec_vol_badge=sec_vol_badge,
        has_bars=bool(bars),
    )

    m5 = _compute_m5_check(ctx, glb, r3_tox, include_5m=bool(include_5m))

    return {
        "ok": True,
        "available": True,
        "code": canon_ts,
        "code6": code6,
        "asof": asof,
        "source": source,
        "summary": {
            "r3_tox": r3_tox,
            "r3_score": r3_score,
            "r1_pct": r1_pct,
            "r2_pct": r2_pct,
            "badge": badge,
            "level": level,
            "sec_vol_pct": sec_vol_pct,
            "sec_vol_badge": sec_vol_badge,
            "sector_code": sector_code,
            "sector_name": sector_name,
            "idio_akill_120": idio_akill_120,
            "victim_akill_120": victim_akill_120,
            "idio_fbrk_250": idio_fbrk_250,
            "drift_alarm": drift_alarm,
            "verdict": verdict,
        },
        "divergence": divergence,
        "markers": markers,
        "box250": box250,
        "impulses": impulses,
        "m5": m5,
    }
