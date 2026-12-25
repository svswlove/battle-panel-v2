# -*- coding: utf-8 -*-
"""intraday 插件 · 全市场涨跌分布（4档蝴蝶条）、中位数与自适应涨跌停/炸板率现算（只读）。"""
from __future__ import annotations

import statistics
import time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Mapping, Optional, Tuple

_CENT = Decimal("0.01")
_M05_UP, _M05_DN = Decimal("1.05"), Decimal("0.95")
_M10_UP, _M10_DN = Decimal("1.10"), Decimal("0.90")
_M20_UP, _M20_DN = Decimal("1.20"), Decimal("0.80")
_M30_UP, _M30_DN = Decimal("1.30"), Decimal("0.70")
_EPS_PX = 1e-4
_NAMES_TTL_S = 120.0
_DIST_TTL_S = 8.0

_NAMES_CACHE: Dict[str, Any] = {"at": 0.0, "map": {}}
_DIST_CACHE: Dict[str, Any] = {"at": 0.0, "key": "", "doc": None}


def _num(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if (f != f or f in (float("inf"), float("-inf"))) else f


def normalize_ashare_ts(code: Any) -> Optional[str]:
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if len(low) == 8 and low[:2] in ("sh", "sz", "bj") and low[2:].isdigit():
        body, sfx = low[2:], low[:2].upper()
    else:
        b_raw, dot, s_raw = raw.partition(".")
        body = b_raw.strip()
        if len(body) != 6 or not body.isdigit():
            return None
        if dot:
            sfx = s_raw.strip().upper()
        elif body.startswith(("60", "68")):
            sfx = "SH"
        elif body.startswith(("00", "30")):
            sfx = "SZ"
        elif body.startswith("920") or body[0] in ("4", "8"):
            sfx = "BJ"
        else:
            return None
    if sfx == "SH" and body.startswith(("60", "68")):
        return f"{body}.SH"
    if sfx == "SZ" and body.startswith(("00", "30")):
        return f"{body}.SZ"
    if sfx == "BJ" and (body.startswith("920") or body[0] in ("4", "8")):
        return f"{body}.BJ"
    return None


def parse_names_map(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    inner = raw.get("names") if isinstance(raw.get("names"), Mapping) else raw
    if not isinstance(inner, Mapping):
        return {}
    return {
        ts: v.strip()
        for k, v in inner.items()
        if isinstance(v, str) and v.strip() and (ts := normalize_ashare_ts(k))
    }


def _load_names(ctx: Any) -> Dict[str, str]:
    now = time.time()
    cached = _NAMES_CACHE.get("map")
    if isinstance(cached, dict) and cached and (now - float(_NAMES_CACHE.get("at") or 0.0)) < _NAMES_TTL_S:
        return cached
    fn = getattr(ctx, "json_read", None)
    if not callable(fn):
        return {}
    try:
        parsed = parse_names_map(fn("stock_names"))
    except Exception:  # noqa: BLE001
        return cached if isinstance(cached, dict) else {}
    if parsed:
        _NAMES_CACHE.update(at=now, map=parsed)
    return parsed


def _limit_rule(ts_code: str, name: str, *, require_name: bool = False) -> Optional[Tuple[Decimal, Decimal, bool]]:
    clean = name.strip()
    if require_name and not clean:
        return None
    if clean and clean[0] in ("N", "C"):
        return None
    upper = clean.upper()
    has_st = bool(clean) and ("ST" in upper)
    is_risk = has_st or (bool(clean) and "退" in clean)
    if ts_code.endswith(".BJ"):
        return _M30_UP, _M30_DN, is_risk
    if ts_code.startswith(("30", "68")):
        return _M20_UP, _M20_DN, is_risk
    if has_st:
        return _M05_UP, _M05_DN, True
    return _M10_UP, _M10_DN, is_risk


def compute_breadth_distribution(
    quotes_map: Mapping[str, Any],
    names_map: Mapping[str, str],
    *,
    trade_date: str = "",
    asof: str = "",
    phase: str = "",
    source: str = "",
) -> Dict[str, Any]:
    """从全市场 A 股实时快照纯函数聚合 4 档涨跌分布、中位数与涨跌停/炸板统计。"""
    up = down = flat = 0
    u03 = u35 = u57 = u7p = 0
    d03 = d35 = d57 = d7p = 0
    zt = dt = ever = 0
    st_zt = st_dt = st_ever = 0
    pcts: list[float] = []

    for raw_code, rec in (quotes_map or {}).items():
        if not isinstance(rec, Mapping) or not (ts := normalize_ashare_ts(raw_code)):
            continue
        price, pre = _num(rec.get("price")), _num(rec.get("pre_close"))
        if price is None or pre is None or price <= 0.0 or pre <= 0.0:
            continue
        vol, amt = _num(rec.get("volume")), _num(rec.get("amount"))
        open_px, high_px = _num(rec.get("open")), _num(rec.get("high"))
        if (vol is not None and vol <= 0.0) and (amt is None or amt <= 0.0) and not open_px and not high_px:
            continue

        pct = (price - pre) / pre * 100.0
        pcts.append(pct)
        diff = price - pre
        if abs(diff) < 1e-6:
            flat += 1
        elif diff > 0.0:
            up += 1
            if pct < 3.0:
                u03 += 1
            elif pct < 5.0:
                u35 += 1
            elif pct < 7.0:
                u57 += 1
            else:
                u7p += 1
        else:
            down += 1
            ap = -pct
            if ap < 3.0:
                d03 += 1
            elif ap < 5.0:
                d35 += 1
            elif ap < 7.0:
                d57 += 1
            else:
                d7p += 1

        rule = _limit_rule(ts, names_map.get(ts, ""), require_name=bool(names_map))
        if rule is None:
            continue
        up_m, dn_m, is_st = rule
        hi_eff = price if (high_px is None or high_px <= 0.0 or high_px < price) else high_px
        r_approx = float(up_m) - 1.0
        if hi_eff < pre * (1.0 + r_approx) - 0.03 and price > pre * (1.0 - r_approx) + 0.03:
            continue
        ref_d = Decimal(f"{pre:.6f}").quantize(_CENT, rounding=ROUND_HALF_UP)
        up_px = float((ref_d * up_m).quantize(_CENT, rounding=ROUND_HALF_UP))
        dn_px = float((ref_d * dn_m).quantize(_CENT, rounding=ROUND_HALF_UP))
        # 超出理论涨跌停价 > 1.5 分：无涨跌幅限制日（新股/退市首日/复牌不设限）或异常高点脏 tick，严禁误计触板/炸板
        if hi_eff > up_px + 0.015 or price < dn_px - 0.015:
            continue
        hit_zt = price >= up_px - _EPS_PX
        hit_ever = hit_zt or (hi_eff >= up_px - _EPS_PX)
        hit_dt = price <= dn_px + _EPS_PX
        if is_st:
            st_zt += int(hit_zt)
            st_ever += int(hit_ever)
            st_dt += int(hit_dt)
        else:
            zt += int(hit_zt)
            ever += int(hit_ever)
            dt += int(hit_dt)

    total = up + flat + down
    if total <= 0:
        return {"ok": True, "available": False, "sim_replay": False, "reason": "实盘全市场快照尚未就绪"}

    broken = max(0, ever - zt)
    broken_rate = round(broken / ever * 100.0, 1) if ever > 0 else None
    seal_rate = round(zt / ever * 100.0, 1) if ever > 0 else None
    return {
        "ok": True,
        "available": True,
        "sim_replay": False,
        "trade_date": str(trade_date or ""),
        "asof": str(asof or ""),
        "phase": str(phase or ""),
        "source": str(source or "quotes_tdx:live_snapshot"),
        "total": total,
        "up": up,
        "flat": flat,
        "down": down,
        "median_pct": round(statistics.median(pcts), 2),
        "tiers": [
            {"key": "0_3", "label": "0–3%", "up": u03, "down": d03},
            {"key": "3_5", "label": "3–5%", "up": u35, "down": d35},
            {"key": "5_7", "label": "5–7%", "up": u57, "down": d57},
            {"key": "7p", "label": "≥7%", "up": u7p, "down": d7p},
        ],
        "limit_up": zt,
        "limit_down": dt,
        "zt_ever": ever,
        "broken": broken,
        "broken_rate": broken_rate,
        "seal_rate": seal_rate,
        "st_limit_up": st_zt,
        "st_limit_down": st_dt,
        "limit_up_incl_st": zt + st_zt,
        "limit_down_incl_st": dt + st_dt,
    }


def build_breadth_dist_response(ctx: Any, *, sim_replay: bool = False) -> Dict[str, Any]:
    if sim_replay:
        return {
            "ok": True,
            "available": False,
            "sim_replay": True,
            "reason": "回放防未来态：1m 历史仅含指数级涨跌与涨停（880005/880006），个股 4 档分布与炸板率留空",
        }
    snap_fn = getattr(getattr(ctx, "quotes", None), "live_snapshot", None)
    if not callable(snap_fn):
        return {"ok": True, "available": False, "sim_replay": False, "reason": "实时行情门面未就绪"}
    try:
        snap = snap_fn(None, include_etf=False, allow_fetch=True, wait_s=0.6) or {}
    except TypeError:
        try:
            snap = snap_fn(None) or {}
        except Exception as exc:  # noqa: BLE001
            return {"ok": True, "available": False, "sim_replay": False, "reason": f"快照读取异常: {type(exc).__name__}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": True, "available": False, "sim_replay": False, "reason": f"快照读取异常: {type(exc).__name__}"}

    qmap = snap.get("quotes") if isinstance(snap, Mapping) else None
    if not isinstance(qmap, Mapping) or not qmap:
        tc = getattr(ctx, "trade_clock", None)
        phase_now = ""
        if callable(mp_fn := getattr(tc, "market_phase", None)):
            try:
                phase_now = str(mp_fn() or "")
            except Exception:  # noqa: BLE001
                phase_now = ""
        if phase_now in ("non_trading", "pre_open") and callable(ed_fn := getattr(tc, "expected_data_date8", None)):
            try:
                exp_d8 = str(ed_fn() or "").strip()
            except Exception:  # noqa: BLE001
                exp_d8 = ""
            if len(exp_d8) == 8 and exp_d8.isdigit():
                try:
                    snap = snap_fn(None, include_etf=False, allow_fetch=False, for_date=exp_d8) or {}
                    qmap = snap.get("quotes") if isinstance(snap, Mapping) else None
                except Exception:  # noqa: BLE001
                    qmap = None
    if not isinstance(qmap, Mapping) or not qmap:
        return {"ok": True, "available": False, "sim_replay": False, "reason": "实盘全市场快照尚未就绪"}

    td = str(snap.get("trade_date") or "")
    asof = str(snap.get("asof") or "")
    ckey = f"{td}|{asof}|{len(qmap)}"
    now = time.time()
    if ckey and ckey == _DIST_CACHE.get("key") and _DIST_CACHE.get("doc") and (now - float(_DIST_CACHE.get("at") or 0.0)) < _DIST_TTL_S:
        return dict(_DIST_CACHE["doc"])

    doc = compute_breadth_distribution(
        qmap,
        _load_names(ctx),
        trade_date=td,
        asof=asof,
        phase=str(snap.get("phase") or ""),
        source=str(snap.get("source") or "quotes_tdx:live_snapshot"),
    )
    if doc.get("available"):
        _DIST_CACHE.update(at=now, key=ckey, doc=doc)
    return doc
