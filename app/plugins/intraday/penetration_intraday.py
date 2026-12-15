# -*- coding: utf-8 -*-
"""多指数龙队穿透率 · 盘中分时追踪只读视图装配（严格零 arch_guard R1–R6 违规）。

硬约束：
- 严禁 import sqlite3 / eltdx / requests / urllib / httpx 等库；
- 严禁修改 sys.path；
- 严禁任何写盘操作；
- 仅经 ctx.quotes 读取分钟线，并经 penetration_view.load_artifact 只读加载离线基线。
"""
from __future__ import annotations

import datetime as dt
import time
from typing import Any, Dict, List, Optional, Tuple

from app.shared.plugin_kit import load_sibling_module

_PV = load_sibling_module(__file__, __package__ or "", "intraday", "penetration_view")

# 标准 A 股 240 根 1 分钟交易槽位（09:31..11:30, 13:01..15:00）
def _build_session_slots() -> Tuple[str, ...]:
    out: List[str] = []
    for h, m0, m1 in ((9, 31, 59), (10, 0, 59), (11, 0, 30), (13, 1, 59), (14, 0, 59), (15, 0, 0)):
        for m in range(m0, m1 + 1):
            out.append(f"{h:02d}:{m:02d}")
    return tuple(out)


SESSION_SLOTS: Tuple[str, ...] = _build_session_slots()
SLOT_INDEX: Dict[str, int] = {t: i for i, t in enumerate(SESSION_SLOTS)}


def _build_u_curve_weights() -> Tuple[float, ...]:
    """按 A 股日内 U 型成交进度分段差分生成 240 槽归一化权重（和为 1.0）。"""
    raw: List[float] = []
    for t in SESSION_SLOTS:
        hh, mm = int(t[:2]), int(t[3:5])
        mins = hh * 60 + mm
        if mins <= 600:        # 09:31–10:00 (30m, 22%)
            w = 0.22 / 30.0
        elif mins <= 690:      # 10:01–11:30 (90m, 32%)
            w = 0.32 / 90.0
        elif mins <= 870:      # 13:01–14:30 (90m, 30%)
            w = 0.30 / 90.0
        else:                  # 14:31–15:00 (30m, 16%)
            w = 0.16 / 30.0
        raw.append(w)
    s = sum(raw) or 1.0
    return tuple(w / s for w in raw)


U_CURVE_WEIGHTS: Tuple[float, ...] = _build_u_curve_weights()

CORE_INDEX_DEFS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "000300.SH", "glb": "sh000300", "name": "沪深300", "short_name": "沪深300",
        "index_code": "000300.SH", "style": "大盘蓝筹",
        "default_etfs": (
            ("510300", "510300.SH", "沪深300ETF华泰柏", 72.87),
            ("159919", "159919.SZ", "沪深300ETF嘉实", 24.53),
            ("510310", "510310.SH", "沪深300ETF易方达", 24.05),
            ("510330", "510330.SH", "沪深300ETF华夏", 20.56),
        ),
    },
    {
        "id": "000016.SH", "glb": "sh000016", "name": "上证50", "short_name": "上证50",
        "index_code": "000016.SH", "style": "大盘蓝筹",
        "default_etfs": (
            ("510050", "510050.SH", "上证50ETF华夏", 36.20),
            ("510100", "510100.SH", "上证50ETF易方达", 1.68),
        ),
    },
    {
        "id": "000905.SH", "glb": "sh000905", "name": "中证500", "short_name": "中证500",
        "index_code": "000905.SH", "style": "中盘500",
        "default_etfs": (
            ("510500", "510500.SH", "中证500ETF南方", 51.45),
            ("159922", "159922.SZ", "中证500ETF嘉实", 7.64),
            ("512500", "512500.SH", "中证500ETF华夏", 4.61),
        ),
    },
    {
        "id": "000852.SH", "glb": "sh000852", "name": "中证1000", "short_name": "中证1000",
        "index_code": "000852.SH", "style": "小盘1000",
        "default_etfs": (
            ("512100", "512100.SH", "中证1000ETF南方", 66.21),
            ("159845", "159845.SZ", "中证1000ETF华夏", 21.34),
            ("560010", "560010.SH", "中证1000ETF广发", 18.32),
            ("159629", "159629.SZ", "中证1000ETF富国", 5.30),
        ),
    },
    {
        "id": "000688.SH", "glb": "sh000688", "name": "科创50", "short_name": "科创50",
        "index_code": "000688.SH", "style": "双创成长",
        "default_etfs": (
            ("588000", "588000.SH", "科创50ETF华夏", 112.04),
            ("588080", "588080.SH", "科创50ETF易方达", 57.60),
            ("588050", "588050.SH", "科创50ETF工银", 5.35),
        ),
    },
    {
        "id": "399006.SZ", "glb": "sz399006", "name": "创业板指", "short_name": "创业板",
        "index_code": "399006.SZ", "style": "双创成长",
        "default_etfs": (
            ("159915", "159915.SZ", "创业板ETF易方达", 135.48),
            ("159952", "159952.SZ", "创业板ETF广发", 20.44),
            ("159977", "159977.SZ", "创业板ETF天弘", 5.12),
        ),
    },
)

ALL_A_DEF: Dict[str, Any] = {
    "id": "all_a", "glb": "sh880008", "name": "全A龙队宽基", "short_name": "全A",
    "index_code": "880008.SH", "style": "四象限汇总",
}

STYLE_ORDER: Tuple[str, ...] = ("大盘蓝筹", "中盘500", "小盘1000", "双创成长")
DEFAULT_ORDER: Tuple[str, ...] = ("all_a",) + tuple(d["id"] for d in CORE_INDEX_DEFS)

# 进程内二级缓存
_BASELINE_CACHE: Dict[str, Any] = {}  # key -> {ts, prev_close: {glb: float}, base_min: {glb: Dict[hhmm, float]}, has_5d: bool}
_RESP_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}  # key -> (ts, response)
_RESP_CACHE_MAX = 64
_LIVE_TTL_S = 20.0
_POST_TTL_S = 180.0


def clear_cache() -> None:
    """清空进程内分时基线与响应缓存（供单测隔离使用）。"""
    _BASELINE_CACHE.clear()
    _RESP_CACHE.clear()


def _ts_to_glb(ts_code: str) -> str:
    s = str(ts_code or "").strip().upper()
    if "." in s:
        c, ex = s.split(".", 1)
        return f"{ex.lower()}{c}"
    if s.startswith(("SH", "SZ")):
        return s.lower()
    return ("sh" if s.startswith(("5", "6", "9", "000")) else "sz") + s


def _norm_d8(raw: Any) -> str:
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""


def _extract_bar(b: Any) -> Optional[Tuple[str, str, float, float, Optional[float]]]:
    """统一归一化 minute_bars 对象与 minute_bars_history 字典 → (date8, hhmm, close, amt_yuan, prev_close)。"""
    if b is None:
        return None
    if isinstance(b, dict):
        t_raw = str(b.get("t") or "").strip()
        parts = t_raw.split()
        if len(parts) >= 2:
            d8 = _norm_d8(parts[0])
            hhmm = parts[1][:5]
        elif len(t_raw) == 5 and t_raw[2] == ":":
            d8 = ""
            hhmm = t_raw
        else:
            return None
        try:
            close = float(b.get("c") if b.get("c") is not None else b.get("close") or 0.0)
            amt = float(b.get("amount") or 0.0)
        except (TypeError, ValueError):
            return None
        pc_raw = b.get("pc")
        try:
            pc = float(pc_raw) if pc_raw is not None and float(pc_raw) > 0 else None
        except (TypeError, ValueError):
            pc = None
        if close <= 0 or hhmm not in SLOT_INDEX:
            return None
        return d8, hhmm, close, max(0.0, amt), pc

    t_obj = getattr(b, "time", None)
    if not hasattr(t_obj, "strftime"):
        return None
    d8 = t_obj.strftime("%Y%m%d")
    hhmm = t_obj.strftime("%H:%M")
    if hhmm not in SLOT_INDEX:
        return None
    try:
        close = float(getattr(b, "close", 0.0) or 0.0)
        amt = float(getattr(b, "amount", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None
    if close <= 0:
        return None
    return d8, hhmm, close, max(0.0, amt), None


def _resolve_baskets(ctx: Any) -> Tuple[List[Dict[str, Any]], str]:
    """从 dragon_penetration_latest.json::volume_baselines 解析 6 核心指数汇金 ETF 篮子，缺省回落内置常量。"""
    vb_by_id: Dict[str, Dict[str, Any]] = {}
    try:
        doc = _PV.load_artifact(ctx)
        if isinstance(doc, dict):
            for idx_b in (doc.get("volume_baselines") or {}).get("indices") or []:
                if isinstance(idx_b, dict) and idx_b.get("id"):
                    vb_by_id[str(idx_b["id"])] = idx_b
    except Exception:  # noqa: BLE001
        vb_by_id = {}

    baskets: List[Dict[str, Any]] = []
    sig_parts: List[str] = []
    for cdef in CORE_INDEX_DEFS:
        idx_id = cdef["id"]
        etfs: List[Dict[str, Any]] = []
        vb = vb_by_id.get(idx_id)
        if vb and isinstance(vb.get("etfs"), list):
            for e in vb["etfs"]:
                if not isinstance(e, dict) or not e.get("huijin_core"):
                    continue
                code6 = str(e.get("code") or "")
                ts_code = str(e.get("ts_code") or "")
                if not code6 or not ts_code:
                    continue
                etfs.append({
                    "code": code6,
                    "ts_code": ts_code,
                    "glb": _ts_to_glb(ts_code),
                    "name": str(e.get("name") or code6),
                    "avg20_yi": max(0.1, float(e.get("avg20_yi") or 1.0)),
                })
        if not etfs:
            for code6, ts_code, name, avg20 in cdef["default_etfs"]:
                etfs.append({
                    "code": code6,
                    "ts_code": ts_code,
                    "glb": _ts_to_glb(ts_code),
                    "name": name,
                    "avg20_yi": float(avg20),
                })
        sig_parts.append(idx_id + ":" + ",".join(e["code"] for e in etfs))
        baskets.append({
            "id": idx_id,
            "glb": cdef["glb"],
            "name": cdef["name"],
            "short_name": cdef["short_name"],
            "index_code": cdef["index_code"],
            "style": cdef["style"],
            "etfs": etfs,
        })
    return baskets, "|".join(sig_parts)


def _u_curve_min_map(avg20_yi: float) -> Dict[str, float]:
    return {t: avg20_yi * U_CURVE_WEIGHTS[i] for i, t in enumerate(SESSION_SLOTS)}


def _is_postclose_now(ctx: Any) -> bool:
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "postclose", None) if tc is not None else None
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            pass
    now = dt.datetime.now()
    mins = now.hour * 60 + now.minute
    return now.weekday() >= 5 or mins < 9 * 60 + 25 or mins >= 15 * 60 + 1


def _fetch_live_data(
    quotes: Any,
    baskets: List[Dict[str, Any]],
    basket_sig: str,
) -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], str]:
    """拉取最新交易日分钟线 + 5 日同分基线（带按日基线缓存）。

    返回：(trade_d8, bars_by_glb{hhmm: (close, amt_yi)}, prev_close_by_glb, base_min_by_glb{hhmm: amt_yi}, baseline_source)
    """
    idx_glbs = [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets]
    etf_defs: List[Dict[str, Any]] = []
    seen_etf: set[str] = set()
    for b in baskets:
        for e in b["etfs"]:
            if e["glb"] not in seen_etf:
                seen_etf.add(e["glb"])
                etf_defs.append(e)

    mb_fn = getattr(quotes, "minute_bars", None)
    mbd_fn = getattr(quotes, "minute_bars_days", None)
    if not callable(mb_fn) and not callable(mbd_fn):
        return "", {}, {}, {}, "u_curve_avg20"

    # 先探 1 只基准指数确定最新交易日 latest_d8
    probe_rows = mb_fn("sh000300") if callable(mb_fn) else []
    latest_d8 = ""
    for row in probe_rows or ():
        ex = _extract_bar(row)
        if ex and ex[0]:
            latest_d8 = ex[0]
    if not latest_d8 and callable(mbd_fn):
        probe_days = mbd_fn("sh000300", days=2) or {}
        if probe_days:
            latest_d8 = sorted(probe_days.keys())[-1]
    if not latest_d8:
        return "", {}, {}, {}, "u_curve_avg20"

    cache_key = f"{latest_d8}|{basket_sig}"
    cached_base = _BASELINE_CACHE.get(cache_key)
    bars_by_glb: Dict[str, Dict[str, Tuple[float, float]]] = {}
    prev_close: Dict[str, float] = {}
    base_min: Dict[str, Dict[str, float]] = {}
    has_5d = False

    if cached_base is not None:
        prev_close = dict(cached_base["prev_close"])
        base_min = cached_base["base_min"]
        has_5d = bool(cached_base["has_5d"])
        # 基线已命中当日缓存：仅拉单日 minute_bars（~0.56s）
        for glb in idx_glbs + [e["glb"] for e in etf_defs]:
            rows = probe_rows if (glb == "sh000300" and probe_rows) else (mb_fn(glb) if callable(mb_fn) else [])
            m: Dict[str, Tuple[float, float]] = {}
            for row in rows or ():
                ex = _extract_bar(row)
                if ex and (not ex[0] or ex[0] == latest_d8):
                    m[ex[1]] = (ex[2], ex[3] / 1e8)
                    if ex[4] is not None and glb not in prev_close:
                        prev_close[glb] = ex[4]
            if m:
                bars_by_glb[glb] = m
    else:
        # 当日首次冷启：拉取 6 日/2 日构建精确 5 日同分基线与昨收
        if callable(mbd_fn):
            for glb in idx_glbs:
                dmap = mbd_fn(glb, days=2) or {}
                cur_rows = dmap.get(latest_d8) or []
                m: Dict[str, Tuple[float, float]] = {}
                for row in cur_rows:
                    ex = _extract_bar(row)
                    if ex:
                        m[ex[1]] = (ex[2], ex[3] / 1e8)
                        if ex[4] is not None:
                            prev_close[glb] = ex[4]
                if m:
                    bars_by_glb[glb] = m
                prior_days = sorted(d for d in dmap.keys() if d < latest_d8)
                if prior_days:
                    last_prior = dmap[prior_days[-1]] or []
                    for row in reversed(last_prior):
                        ex = _extract_bar(row)
                        if ex:
                            prev_close[glb] = ex[2]
                            break

            for e in etf_defs:
                glb = e["glb"]
                dmap = mbd_fn(glb, days=6) or {}
                cur_rows = dmap.get(latest_d8) or []
                m = {}
                for row in cur_rows:
                    ex = _extract_bar(row)
                    if ex:
                        m[ex[1]] = (ex[2], ex[3] / 1e8)
                        if ex[4] is not None:
                            prev_close[glb] = ex[4]
                if m:
                    bars_by_glb[glb] = m

                prior_days = sorted(d for d in dmap.keys() if d < latest_d8)[-5:]
                if prior_days:
                    has_5d = True
                    last_prior = dmap[prior_days[-1]] or []
                    for row in reversed(last_prior):
                        ex = _extract_bar(row)
                        if ex:
                            prev_close[glb] = ex[2]
                            break
                    slot_sums: Dict[str, float] = {}
                    n_days = float(len(prior_days))
                    for pd8 in prior_days:
                        for row in dmap[pd8] or ():
                            ex = _extract_bar(row)
                            if ex:
                                slot_sums[ex[1]] = slot_sums.get(ex[1], 0.0) + (ex[3] / 1e8)
                    base_min[glb] = {t: slot_sums.get(t, 0.0) / n_days for t in SESSION_SLOTS}
                else:
                    base_min[glb] = _u_curve_min_map(e["avg20_yi"])

        # 若某些标的未通过 minute_bars_days 拿到，则回退 minute_bars + U 型基线
        if callable(mb_fn):
            for glb in idx_glbs:
                if glb not in bars_by_glb:
                    rows = probe_rows if (glb == "sh000300" and probe_rows) else (mb_fn(glb) or [])
                    m = {}
                    for row in rows:
                        ex = _extract_bar(row)
                        if ex and (not ex[0] or ex[0] == latest_d8):
                            m[ex[1]] = (ex[2], ex[3] / 1e8)
                            if ex[4] is not None and glb not in prev_close:
                                prev_close[glb] = ex[4]
                    if m:
                        bars_by_glb[glb] = m
            for e in etf_defs:
                glb = e["glb"]
                if glb not in bars_by_glb:
                    rows = mb_fn(glb) or []
                    m = {}
                    for row in rows:
                        ex = _extract_bar(row)
                        if ex and (not ex[0] or ex[0] == latest_d8):
                            m[ex[1]] = (ex[2], ex[3] / 1e8)
                            if ex[4] is not None and glb not in prev_close:
                                prev_close[glb] = ex[4]
                    if m:
                        bars_by_glb[glb] = m
                if glb not in base_min:
                    base_min[glb] = _u_curve_min_map(e["avg20_yi"])

        # 仅保留当日基线缓存，防止跨日堆积
        _BASELINE_CACHE.clear()
        _BASELINE_CACHE[cache_key] = {
            "ts": time.time(),
            "prev_close": dict(prev_close),
            "base_min": base_min,
            "has_5d": has_5d,
        }

    # 兜底 prev_close：若仍缺失则用当日首根价
    for glb, m in bars_by_glb.items():
        if glb not in prev_close and m:
            first_t = min(m.keys())
            prev_close[glb] = m[first_t][0]

    return latest_d8, bars_by_glb, prev_close, base_min, ("5d_same_min" if has_5d else "u_curve_avg20")


def _fetch_history_data(
    quotes: Any,
    baskets: List[Dict[str, Any]],
    target_d8: str,
    cutoff_hhmm: str = "",
) -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], str]:
    """拉取指定历史日/回放日分钟线（严格按 cutoff_hhmm 截断防前视泄露）。"""
    mh_fn = getattr(quotes, "minute_bars_history", None)
    if not callable(mh_fn) or not target_d8:
        return target_d8, {}, {}, {}, "u_curve_avg20"

    idx_glbs = [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets]
    etf_defs: List[Dict[str, Any]] = []
    seen_etf: set[str] = set()
    for b in baskets:
        for e in b["etfs"]:
            if e["glb"] not in seen_etf:
                seen_etf.add(e["glb"])
                etf_defs.append(e)

    bars_by_glb: Dict[str, Dict[str, Tuple[float, float]]] = {}
    prev_close: Dict[str, float] = {}
    base_min: Dict[str, Dict[str, float]] = {}

    for glb in idx_glbs + [e["glb"] for e in etf_defs]:
        try:
            rows = mh_fn(glb, target_d8) or []
        except Exception:  # noqa: BLE001
            rows = []
        m: Dict[str, Tuple[float, float]] = {}
        for row in rows:
            ex = _extract_bar(row)
            if not ex:
                continue
            hhmm = ex[1]
            if cutoff_hhmm and hhmm > cutoff_hhmm:
                continue
            m[hhmm] = (ex[2], ex[3] / 1e8)
            if ex[4] is not None:
                prev_close[glb] = ex[4]
        if m:
            bars_by_glb[glb] = m
            if glb not in prev_close:
                prev_close[glb] = m[min(m.keys())][0]

    for e in etf_defs:
        base_min[e["glb"]] = _u_curve_min_map(e["avg20_yi"])

    return target_d8, bars_by_glb, prev_close, base_min, "u_curve_avg20"


def _classify_event_tag(hhmm: str, idx_pct: Optional[float]) -> str:
    if hhmm >= "14:30":
        return "尾盘抢筹"
    if idx_pct is not None and idx_pct <= -0.30:
        return "急跌护盘"
    if idx_pct is not None and idx_pct >= 0.40:
        return "放量拉升"
    return "突击放量"


def build_penetration_intraday_response(
    ctx: Any,
    *,
    date: str = "",
    force: bool = False,
    sim_replay: bool = False,
    watermark8: str = "",
    as_of_date: str = "",
    as_of_time: str = "",
) -> Dict[str, Any]:
    """装配 GET /api/p/intraday/penetration-intraday 响应（零写盘、缺行情降级不 500）。"""
    quotes = getattr(ctx, "quotes", None)
    if quotes is None:
        return {
            "ok": True,
            "available": False,
            "schema": 1,
            "reason": "盘中行情通道未就绪（ctx.quotes 不可用）",
        }

    req_d8 = _norm_d8(date)
    wm_d8 = _norm_d8(as_of_date) or _norm_d8(watermark8)
    cutoff_hhmm = str(as_of_time or "15:00:00")[:5] if sim_replay else ""
    is_postclose = _is_postclose_now(ctx)

    resp_key = f"{req_d8}|{int(bool(sim_replay))}|{wm_d8}|{cutoff_hhmm}"
    now_ts = time.time()
    ttl = _POST_TTL_S if (is_postclose or sim_replay or req_d8) else _LIVE_TTL_S
    if not force and resp_key in _RESP_CACHE:
        ts_old, doc_old = _RESP_CACHE[resp_key]
        if (now_ts - ts_old) < ttl:
            return doc_old

    baskets, basket_sig = _resolve_baskets(ctx)

    # 判断走实时最新日还是历史分时
    use_history = False
    target_d8 = ""
    if sim_replay:
        use_history = True
        target_d8 = wm_d8 or req_d8
    elif req_d8:
        # 若请求日与最新交易日相同仍优先走实盘通道以获得 5 日同分基线
        today_d8 = dt.datetime.now().strftime("%Y%m%d")
        if req_d8 != today_d8:
            use_history = True
            target_d8 = req_d8

    if use_history:
        trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_history_data(
            quotes, baskets, target_d8, cutoff_hhmm=cutoff_hhmm,
        )
    else:
        trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_live_data(
            quotes, baskets, basket_sig,
        )
        # 若指定了当日但最新日并非当日（如周末/节假日复盘日），再按 history 回退
        if req_d8 and trade_d8 and req_d8 != trade_d8:
            trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_history_data(
                quotes, baskets, req_d8, cutoff_hhmm="",
            )

    if not bars_by_glb:
        reason_txt = (
            f"当前回放时刻（{cutoff_hhmm}）尚未开盘，09:31 起自动追踪宽基 ETF 放量脉冲"
            if (sim_replay and cutoff_hhmm and cutoff_hhmm < "09:31")
            else f"未获取到 {trade_d8 or '当日'} 的宽基 ETF 盘中分钟线数据"
        )
        return {
            "ok": True,
            "available": False,
            "schema": 1,
            "reason": reason_txt,
        }

    # 确定共同有效末时刻（截断至最新已有分钟）
    max_slot_idx = -1
    for m in bars_by_glb.values():
        for hhmm in m.keys():
            si = SLOT_INDEX.get(hhmm, -1)
            if si > max_slot_idx:
                max_slot_idx = si
    if max_slot_idx < 0:
        return {
            "ok": True,
            "available": False,
            "schema": 1,
            "reason": "盘中交易时段（09:31–15:00）暂无有效分钟线",
        }

    times = list(SESSION_SLOTS[: max_slot_idx + 1])
    n_bars = len(times)
    asof = times[-1]

    indices_out: Dict[str, Any] = {}
    timeline_raw: List[Dict[str, Any]] = []
    style_agg: Dict[str, Dict[str, float]] = {
        s: {"amt_yi": 0.0, "base_yi": 0.0, "w_pct_num": 0.0, "w_pct_den": 0.0}
        for s in STYLE_ORDER
    }

    # 全A 逐分钟汇总累加器
    all_amt = [0.0] * n_bars
    all_base = [0.0] * n_bars
    all_etf_w_num = [0.0] * n_bars
    all_etf_w_den = [0.0] * n_bars
    all_etfs_rows: List[Dict[str, Any]] = []
    all_avg20 = 0.0

    for b in baskets:
        idx_id = b["id"]
        idx_glb = b["glb"]
        idx_bars = bars_by_glb.get(idx_glb) or {}
        idx_pc = prev_close.get(idx_glb) or 0.0
        etf_list = b["etfs"]

        # 逐分钟前向填充收盘价以计算连续分时涨跌幅与溢价
        last_idx_c: Optional[float] = idx_pc if idx_pc > 0 else None
        last_etf_c: Dict[str, Optional[float]] = {
            e["glb"]: (prev_close.get(e["glb"]) if (prev_close.get(e["glb"]) or 0.0) > 0 else None)
            for e in etf_list
        }
        etf_cum_amt: Dict[str, float] = {e["glb"]: 0.0 for e in etf_list}
        etf_cum_base: Dict[str, float] = {e["glb"]: 0.0 for e in etf_list}

        out_bars: List[Dict[str, Any]] = []
        cum_amt_idx = 0.0
        cum_base_idx = 0.0
        peak_t = ""
        peak_amt = 0.0
        peak_ratio = 0.0
        surge_2x = 0

        for k, hhmm in enumerate(times):
            ib = idx_bars.get(hhmm)
            if ib is not None:
                last_idx_c = ib[0]
            idx_pct_k: Optional[float] = None
            if idx_pc > 0 and last_idx_c is not None:
                idx_pct_k = (last_idx_c / idx_pc - 1.0) * 100.0

            min_amt = 0.0
            min_base = 0.0
            w_num = 0.0
            w_den = 0.0
            lead_e: Optional[Tuple[float, str, str]] = None

            for e in etf_list:
                eglb = e["glb"]
                eb = (bars_by_glb.get(eglb) or {}).get(hhmm)
                epc = prev_close.get(eglb) or 0.0
                if eb is not None:
                    last_etf_c[eglb] = eb[0]
                    amt_e = eb[1]
                else:
                    amt_e = 0.0
                base_e = (base_min.get(eglb) or {}).get(hhmm, e["avg20_yi"] * U_CURVE_WEIGHTS[k])
                min_amt += amt_e
                min_base += base_e
                etf_cum_amt[eglb] += amt_e
                etf_cum_base[eglb] += base_e
                if lead_e is None or amt_e > lead_e[0]:
                    lead_e = (amt_e, e["code"], e["name"])

                ec = last_etf_c[eglb]
                if epc > 0 and ec is not None:
                    epct = (ec / epc - 1.0) * 100.0
                    w = e["avg20_yi"]
                    w_num += epct * w
                    w_den += w

            basket_pct_k: Optional[float] = (w_num / w_den) if w_den > 0 else None
            prem_bp_k: Optional[float] = (
                (basket_pct_k - idx_pct_k) * 100.0
                if (basket_pct_k is not None and idx_pct_k is not None)
                else None
            )

            cum_amt_idx += min_amt
            cum_base_idx += min_base
            all_amt[k] += min_amt
            all_base[k] += min_base
            if basket_pct_k is not None and w_den > 0:
                all_etf_w_num[k] += basket_pct_k * w_den
                all_etf_w_den[k] += w_den

            ratio_k = (min_amt / min_base) if min_base > 1e-6 else 0.0
            if min_amt >= 0.25 and ratio_k >= 2.0:
                surge_2x += 1
            if min_amt > peak_amt:
                peak_amt = min_amt
                peak_t = hhmm
                peak_ratio = ratio_k

            if min_amt >= 0.45 and ratio_k >= 1.8 and lead_e is not None:
                timeline_raw.append({
                    "t": hhmm,
                    "index_id": idx_id,
                    "short_name": b["short_name"],
                    "amt_yi": round(min_amt, 2),
                    "base_yi": round(min_base, 2),
                    "ratio": round(ratio_k, 2),
                    "idx_pct": round(idx_pct_k, 2) if idx_pct_k is not None else None,
                    "prem_bp": round(prem_bp_k, 1) if prem_bp_k is not None else None,
                    "tag": _classify_event_tag(hhmm, idx_pct_k),
                    "lead_code": lead_e[1],
                    "lead_name": lead_e[2],
                })

            out_bars.append({
                "a": round(min_amt, 3),
                "b": round(min_base, 3),
                "i": round(idx_pct_k, 2) if idx_pct_k is not None else None,
                "e": round(basket_pct_k, 2) if basket_pct_k is not None else None,
                "p": round(prem_bp_k, 1) if prem_bp_k is not None else None,
            })

        last_bar = out_bars[-1] if out_bars else {}
        idx_avg20 = sum(e["avg20_yi"] for e in etf_list)
        all_avg20 += idx_avg20
        cum_ratio = (cum_amt_idx / cum_base_idx) if cum_base_idx > 1e-6 else None

        etf_rows: List[Dict[str, Any]] = []
        for e in etf_list:
            eglb = e["glb"]
            epc = prev_close.get(eglb) or 0.0
            ec = last_etf_c[eglb]
            epct = round((ec / epc - 1.0) * 100.0, 2) if (epc > 0 and ec is not None) else None
            ipct = last_bar.get("i")
            eprem = round((epct - ipct) * 100.0, 1) if (epct is not None and ipct is not None) else None
            eratio = round(etf_cum_amt[eglb] / etf_cum_base[eglb], 2) if etf_cum_base[eglb] > 1e-6 else None
            row_e = {
                "code": e["code"],
                "ts_code": e["ts_code"],
                "name": e["name"],
                "index_name": b["short_name"],
                "amt_yi": round(etf_cum_amt[eglb], 2),
                "base_cum_yi": round(etf_cum_base[eglb], 2),
                "avg20_yi": round(e["avg20_yi"], 2),
                "ratio": eratio,
                "pct": epct,
                "prem_bp": eprem,
            }
            etf_rows.append(row_e)
            all_etfs_rows.append(row_e)

        etf_rows.sort(key=lambda r: r["amt_yi"], reverse=True)

        st_bucket = style_agg.get(b["style"])
        if st_bucket is not None:
            st_bucket["amt_yi"] += cum_amt_idx
            st_bucket["base_yi"] += cum_base_idx
            if last_bar.get("i") is not None and cum_amt_idx > 0:
                st_bucket["w_pct_num"] += float(last_bar["i"]) * cum_amt_idx
                st_bucket["w_pct_den"] += cum_amt_idx

        indices_out[idx_id] = {
            "id": idx_id,
            "name": b["name"],
            "short_name": b["short_name"],
            "index_code": b["index_code"],
            "style": b["style"],
            "etf_count": len(etf_list),
            "etfs": etf_rows,
            "summary": {
                "amt_yi": round(cum_amt_idx, 2),
                "base_cum_yi": round(cum_base_idx, 2),
                "avg20_yi": round(idx_avg20, 2),
                "cum_ratio": round(cum_ratio, 2) if cum_ratio is not None else None,
                "idx_pct": last_bar.get("i"),
                "basket_pct": last_bar.get("e"),
                "prem_bp": last_bar.get("p"),
                "peak_min_t": peak_t,
                "peak_min_amt_yi": round(peak_amt, 2),
                "peak_min_ratio": round(peak_ratio, 2),
                "surge_bars_2x": surge_2x,
            },
            "bars": out_bars,
        }

    # 装配全A（all_a）
    all_idx_bars = bars_by_glb.get(ALL_A_DEF["glb"]) or {}
    all_idx_pc = prev_close.get(ALL_A_DEF["glb"]) or 0.0
    last_all_c: Optional[float] = all_idx_pc if all_idx_pc > 0 else None
    all_bars_out: List[Dict[str, Any]] = []
    all_peak_t = ""
    all_peak_amt = 0.0
    all_peak_ratio = 0.0
    all_surge_2x = 0

    for k, hhmm in enumerate(times):
        ab = all_idx_bars.get(hhmm)
        if ab is not None:
            last_all_c = ab[0]
        apct = ((last_all_c / all_idx_pc - 1.0) * 100.0) if (all_idx_pc > 0 and last_all_c is not None) else None
        epct = (all_etf_w_num[k] / all_etf_w_den[k]) if all_etf_w_den[k] > 0 else None
        aprem = ((epct - apct) * 100.0) if (epct is not None and apct is not None) else None
        ratio_k = (all_amt[k] / all_base[k]) if all_base[k] > 1e-6 else 0.0
        if all_amt[k] >= 1.5 and ratio_k >= 2.0:
            all_surge_2x += 1
        if all_amt[k] > all_peak_amt:
            all_peak_amt = all_amt[k]
            all_peak_t = hhmm
            all_peak_ratio = ratio_k
        all_bars_out.append({
            "a": round(all_amt[k], 3),
            "b": round(all_base[k], 3),
            "i": round(apct, 2) if apct is not None else None,
            "e": round(epct, 2) if epct is not None else None,
            "p": round(aprem, 1) if aprem is not None else None,
        })

    all_tot_amt = sum(all_amt)
    all_tot_base = sum(all_base)
    all_last = all_bars_out[-1] if all_bars_out else {}
    all_etfs_rows.sort(key=lambda r: r["amt_yi"], reverse=True)

    indices_out["all_a"] = {
        "id": "all_a",
        "name": ALL_A_DEF["name"],
        "short_name": ALL_A_DEF["short_name"],
        "index_code": ALL_A_DEF["index_code"],
        "style": ALL_A_DEF["style"],
        "etf_count": len(all_etfs_rows),
        "etfs": all_etfs_rows,
        "summary": {
            "amt_yi": round(all_tot_amt, 2),
            "base_cum_yi": round(all_tot_base, 2),
            "avg20_yi": round(all_avg20, 2),
            "cum_ratio": round(all_tot_amt / all_tot_base, 2) if all_tot_base > 1e-6 else None,
            "idx_pct": all_last.get("i"),
            "basket_pct": all_last.get("e"),
            "prem_bp": all_last.get("p"),
            "peak_min_t": all_peak_t,
            "peak_min_amt_yi": round(all_peak_amt, 2),
            "peak_min_ratio": round(all_peak_ratio, 2),
            "surge_bars_2x": all_surge_2x,
        },
        "bars": all_bars_out,
    }

    quadrants: List[Dict[str, Any]] = []
    for st_name in STYLE_ORDER:
        sb = style_agg[st_name]
        share = (sb["amt_yi"] / all_tot_amt * 100.0) if all_tot_amt > 1e-6 else 0.0
        cratio = (sb["amt_yi"] / sb["base_yi"]) if sb["base_yi"] > 1e-6 else None
        spct = (sb["w_pct_num"] / sb["w_pct_den"]) if sb["w_pct_den"] > 1e-6 else None
        quadrants.append({
            "name": st_name,
            "amt_yi": round(sb["amt_yi"], 2),
            "share_pct": round(share, 1),
            "cum_ratio": round(cratio, 2) if cratio is not None else None,
            "idx_pct": round(spct, 2) if spct is not None else None,
        })

    timeline_raw.sort(key=lambda x: (x["t"], x["ratio"], x["amt_yi"]), reverse=True)
    is_live_session = (not sim_replay) and (not use_history) and (not is_postclose) and (asof < "15:00")
    resp = {
        "ok": True,
        "available": True,
        "schema": 1,
        "meta": {
            "date": _d8_to_iso(trade_d8) or trade_d8,
            "asof": asof,
            "is_live": is_live_session,
            "is_postclose": (not is_live_session) and (not sim_replay),
            "sim_replay": bool(sim_replay),
            "baseline_source": baseline_src,
            "bars_count": n_bars,
            "total_slots": len(SESSION_SLOTS),
            "note": (
                "盘中 1 分钟宽基龙头 ETF 成交脉冲 + 相对溢价追踪（官方份额于盘后 21:45–22:50 更新）"
                if not sim_replay
                else f"回放态分时截断至 {asof}（严格零前视）"
            ),
        },
        "times": times,
        "order": list(DEFAULT_ORDER),
        "indices": indices_out,
        "quadrants": quadrants,
        "timeline": timeline_raw[:20],
    }
    if resp_key not in _RESP_CACHE and len(_RESP_CACHE) >= _RESP_CACHE_MAX:
        oldest_key = min(_RESP_CACHE.items(), key=lambda kv: kv[1][0])[0]
        _RESP_CACHE.pop(oldest_key, None)
    _RESP_CACHE[resp_key] = (now_ts, resp)
    return resp
