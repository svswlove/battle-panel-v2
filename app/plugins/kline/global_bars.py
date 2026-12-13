# -*- coding: utf-8 -*-
"""kline 外盘指数原生 K 线、分时、盘口与 sparks 子模块（只读，经 ctx.quotes 扩展通道）。

架构边界：
- 零写盘（外盘代码含 `^` / `=`，绝不拼 Windows 缓存文件名，统一走进程内有界 TTL 缓存）；
- 零直接导入行情源、网络库或数据库库，全部通过 `ctx.quotes` 门面只读访问；
- 回放态（`_C._is_sim_replay(ctx)`）严守零未来剧透，安全返回 200 封存态，绝不抛 400/500。
"""
from __future__ import annotations

import copy
import re
import threading
import time
import weakref
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_f = _C._f
_r = _C._r
_yellow_white = _C._yellow_white
KLINE_PERIODS = _C.KLINE_PERIODS
KLINE_LIMIT_DEFAULT = _C.KLINE_LIMIT_DEFAULT
KLINE_LIMIT_MIN = _C.KLINE_LIMIT_MIN
KLINE_LIMIT_MAX = _C.KLINE_LIMIT_MAX
YELLOW_WARMUP = _C.YELLOW_WARMUP
INTRADAY_VERSION = _C.INTRADAY_VERSION
INTRADAY_MULTI_DEFAULT_DAYS = _C.INTRADAY_MULTI_DEFAULT_DAYS
INTRADAY_MULTI_MAX_DAYS = _C.INTRADAY_MULTI_MAX_DAYS

MAX_PLUGIN_LIMIT = 500
_BEFORE_MAX_PAGES = 4
_PAGE_DEFAULT_SIZE = 240
_EMPTY_BOARDS: Dict[str, Any] = {
    "industry": [],
    "concepts": [],
    "industry_detail": [],
    "concept_detail": [],
    "industry3": [],
    "industry3_detail": [],
}

_FALLBACK_SPECS: Dict[str, Dict[str, Any]] = {
    "^IXIC": {"code": "^IXIC", "market": 12, "ex_code": "A_IXIC", "fallbacks": (), "name": "纳斯达克", "decimals": 2, "kind": "外盘", "is_stock": False},
    "^GSPC": {"code": "^GSPC", "market": 12, "ex_code": "A_SPX", "fallbacks": (), "name": "标普500", "decimals": 2, "kind": "外盘", "is_stock": False},
    "^DJI": {"code": "^DJI", "market": 12, "ex_code": "A_DJI", "fallbacks": (), "name": "道琼斯", "decimals": 2, "kind": "外盘", "is_stock": False},
    "^N225": {"code": "^N225", "market": 12, "ex_code": "NK0Y", "fallbacks": ("C_NQJP",), "name": "日经225", "decimals": 2, "kind": "外盘", "is_stock": False},
    "^KS11": {"code": "^KS11", "market": 12, "ex_code": "D_NQKR", "fallbacks": (), "name": "韩国KOSPI", "decimals": 2, "kind": "外盘", "is_stock": False},
    "NQ=F": {"code": "NQ=F", "market": 12, "ex_code": "A_NDX", "fallbacks": (), "name": "纳指期货", "decimals": 2, "kind": "外盘", "is_stock": False},
    "^HSI": {"code": "^HSI", "market": 27, "ex_code": "HSI", "fallbacks": (), "name": "恒生指数", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_IXIC": {"code": "A_IXIC", "market": 12, "ex_code": "A_IXIC", "fallbacks": (), "name": "纳斯达克", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_SPX": {"code": "A_SPX", "market": 12, "ex_code": "A_SPX", "fallbacks": (), "name": "标普500", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_DJI": {"code": "A_DJI", "market": 12, "ex_code": "A_DJI", "fallbacks": (), "name": "道琼斯", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_NDX": {"code": "A_NDX", "market": 12, "ex_code": "A_NDX", "fallbacks": (), "name": "纳斯达克100", "decimals": 2, "kind": "外盘", "is_stock": False},
    "NK0Y": {"code": "NK0Y", "market": 12, "ex_code": "NK0Y", "fallbacks": ("C_NQJP",), "name": "日经225", "decimals": 2, "kind": "外盘", "is_stock": False},
    "C_NQJP": {"code": "C_NQJP", "market": 12, "ex_code": "C_NQJP", "fallbacks": (), "name": "日经225", "decimals": 2, "kind": "外盘", "is_stock": False},
    "D_NQKR": {"code": "D_NQKR", "market": 12, "ex_code": "D_NQKR", "fallbacks": (), "name": "韩国KOSPI", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_SOX": {"code": "A_SOX", "market": 12, "ex_code": "A_SOX", "fallbacks": (), "name": "费城半导体", "decimals": 2, "kind": "外盘", "is_stock": False},
    "A_HXC": {"code": "A_HXC", "market": 12, "ex_code": "A_HXC", "fallbacks": (), "name": "纳斯达克金龙中国", "decimals": 2, "kind": "外盘", "is_stock": False},
    "CNY0": {"code": "CNY0", "market": 12, "ex_code": "CNY0", "fallbacks": (), "name": "富时中国A50", "decimals": 2, "kind": "外盘", "is_stock": False},
    "B_DAX": {"code": "B_DAX", "market": 12, "ex_code": "B_DAX", "fallbacks": (), "name": "德国DAX", "decimals": 2, "kind": "外盘", "is_stock": False},
    "HSI": {"code": "HSI", "market": 27, "ex_code": "HSI", "fallbacks": (), "name": "恒生指数", "decimals": 2, "kind": "外盘", "is_stock": False},
    "HZ5017": {"code": "HZ5017", "market": 27, "ex_code": "HZ5017", "fallbacks": (), "name": "恒生科技指数", "decimals": 2, "kind": "外盘", "is_stock": False},
}

_US_SUFFIX_RE = re.compile(r"^([A-Z0-9._-]{1,10})\.US$")
_US_PREFIX_RE = re.compile(r"^US:([A-Z0-9._-]{1,10})$")
_HK_SUFFIX_RE = re.compile(r"^(\d{4,5})\.HK$")
_HK_DAYTIME_MARKETS = (31, 48, 27)

_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_MEMO_LOCK = threading.Lock()
_MEMO_MAX = 192
_TTL_KLINE_S = 15.0
_TTL_KLINE_PAGED_S = 60.0
_TTL_INTRADAY_S = 12.0
_TTL_INTRADAY_HIST_S = 60.0
_TTL_QUOTE5_S = 12.0


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_m = time.monotonic()
    with _MEMO_LOCK:
        hit = _MEMO.get(key)
        if hit is not None:
            if now_m < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _MEMO.pop(key, None)
    return None


def _memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any], ttl: float) -> None:
    if ttl <= 0:
        return
    ts_now = time.monotonic()
    snap = copy.deepcopy(payload)
    with _MEMO_LOCK:
        if key not in _MEMO and len(_MEMO) >= _MEMO_MAX:
            expired = [
                k for k, v in _MEMO.items()
                if ts_now >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _MEMO.pop(k, None)
            if len(_MEMO) >= _MEMO_MAX:
                oldest = min(_MEMO, key=lambda k: _MEMO[k][1])
                _MEMO.pop(oldest, None)
        _MEMO[key] = (ts_now + ttl, ts_now, _weak(ctx), _weak(q), snap)


def clear_global_cache() -> None:
    """清空外盘内存 TTL 缓存（供单元测试隔离）。"""
    with _MEMO_LOCK:
        _MEMO.clear()


def _unquote_basic(raw: Any) -> str:
    s = str(raw or "").strip()
    if "%" in s:
        s = (
            s.replace("%5E", "^").replace("%5e", "^")
            .replace("%3D", "=").replace("%3d", "=")
            .replace("%3A", ":").replace("%3a", ":")
        )
    return s.strip()


def _fallback_resolve_global(cleaned: str) -> Optional[Dict[str, Any]]:
    u = cleaned.strip().upper()
    if not u:
        return None
    hit = _FALLBACK_SPECS.get(u)
    if hit is not None:
        return dict(hit)
    m_us = _US_SUFFIX_RE.match(u) or _US_PREFIX_RE.match(u)
    if m_us is not None:
        ticker = m_us.group(1)
        if not ticker.startswith(".") and any(ch.isalnum() for ch in ticker):
            return {
                "code": f"{ticker}.US",
                "market": 74,
                "ex_code": ticker,
                "fallbacks": (),
                "name": ticker,
                "decimals": 2,
                "kind": "美股",
                "is_stock": True,
            }
    m_hk = _HK_SUFFIX_RE.match(u)
    if m_hk is not None:
        ex_code = m_hk.group(1).zfill(5)
        mkt = 48 if ex_code.startswith("08") else 31
        return {
            "code": f"{ex_code}.HK",
            "market": mkt,
            "ex_code": ex_code,
            "fallbacks": (),
            "name": ex_code,
            "decimals": 3,
            "kind": "港股",
            "is_stock": True,
        }
    return None


def resolve_global(ctx: Any, ts_code: Any) -> Optional[Dict[str, Any]]:
    """解析外盘代码规格：优先经 `ctx.quotes.resolve_global_index`，缺省回退本地只读表/规则。"""
    cleaned = _unquote_basic(ts_code)
    if not cleaned:
        return None
    q = getattr(ctx, "quotes", None) if ctx is not None else None
    fn = getattr(q, "resolve_global_index", None) if q is not None else None
    if callable(fn):
        try:
            spec = fn(cleaned)
        except Exception:  # noqa: BLE001
            spec = None
        if isinstance(spec, dict) and spec.get("code"):
            return dict(spec)
    return _fallback_resolve_global(cleaned)


def is_global_kline_code(ctx: Any, ts_code: Any) -> bool:
    """判断是否为受支持的外盘指数或美股/港股代码（如 `NVDA.US`/`00700.HK`/`^N225`/`NQ=F`）。"""
    return resolve_global(ctx, ts_code) is not None


def _global_notice(code: str, ex_code: str, spec: Optional[Dict[str, Any]] = None) -> str:
    c = str(code or "").strip().upper()
    ex = str(ex_code or "").strip()
    sp = spec or {}
    mkt = int(sp.get("market") or 0)
    kind = str(sp.get("kind") or "")
    if kind == "美股" or mkt == 74 or c.endswith(".US"):
        tag = ex or (c[:-3] if c.endswith(".US") else c)
        return f"eltdx 美股行情 · {tag}"
    if kind == "港股" or mkt in (31, 48) or c.endswith(".HK"):
        tag = ex or (c[:-3] if c.endswith(".HK") else c)
        return f"eltdx 港股行情 · {tag}"
    if c == "NQ=F":
        return f"eltdx 扩展行情 · 纳斯达克100({ex or 'A_NDX'})"
    return f"eltdx 扩展行情 · {ex or c}"


def _shift_day8(day8: str, delta_days: int) -> str:
    try:
        return (datetime.strptime(day8, "%Y%m%d") + timedelta(days=delta_days)).strftime("%Y%m%d")
    except ValueError:
        return day8


def _clean_bars(raw_bars: Any, *, intraday: bool = False) -> List[Dict[str, Any]]:
    """规整外盘 bar 列表：校验价格 > 0、保留跨午夜分钟真实时序并去重。"""
    if not isinstance(raw_bars, list):
        return []
    out: List[Dict[str, Any]] = []
    idx_map: Dict[str, int] = {}
    for it in raw_bars:
        if not isinstance(it, dict):
            continue
        t = str(it.get("t") or "").strip()
        if len("".join(ch for ch in t if ch.isdigit())) < 8:
            continue
        o = _f(it.get("o"))
        h = _f(it.get("h"))
        l = _f(it.get("l"))
        c = _f(it.get("c"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0.0:  # type: ignore[type-var]
            continue
        v = _f(it.get("v"))
        amt = _f(it.get("amount"))
        rec = {
            "t": t,
            "o": float(o),
            "h": float(h),
            "l": float(l),
            "c": float(c),
            "v": float(v) if (v is not None and v >= 0.0) else 0.0,
            "amount": float(amt) if (amt is not None and amt >= 0.0) else 0.0,
        }
        if t in idx_map:
            out[idx_map[t]] = rec
        else:
            idx_map[t] = len(out)
            out.append(rec)
    if not intraday:
        out.sort(key=lambda b: b["t"])
    return out


def _merge_and_align_pages(
    pages: List[List[Dict[str, Any]]],
    *,
    intraday: bool,
    market: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """合并翻页结果（旧页在前、新页在后），并将跨午夜分钟线对齐为严格递增的真实时间轴。"""
    if (not intraday) or (market in _HK_DAYTIME_MARKETS):
        uniq: Dict[str, Dict[str, Any]] = {}
        for page in reversed(pages):
            for b in page:
                uniq[b["t"]] = b
        return [uniq[k] for k in sorted(uniq)]

    # 按交易日归组，保留页内真实跨午夜顺序
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    day_seen: Dict[str, Dict[str, int]] = {}
    for page in reversed(pages):
        for b in page:
            t = b["t"]
            d8 = t[:8]
            grp = by_day.setdefault(d8, [])
            smap = day_seen.setdefault(d8, {})
            if t in smap:
                grp[smap[t]] = b
            else:
                smap[t] = len(grp)
                grp.append(b)

    # 判断跨午夜交易日归属：若存在跨午夜后延续至白天(>=08:00，如日经夜盘+日盘)，则夜盘归前一日(D-1)；
    # 否则(如美股 market==74 / 美指 / 韩指 / 德指 晚盘..05:00)午夜后归次日(D+1)。
    pre_midnight_prev_day = False
    wrap_pos: Dict[str, Optional[int]] = {}
    for d8, grp in by_day.items():
        w_idx: Optional[int] = None
        for i in range(1, len(grp)):
            prev_hm = grp[i - 1]["t"][9:14]
            curr_hm = grp[i]["t"][9:14]
            if curr_hm and prev_hm and curr_hm < prev_hm:
                w_idx = i
                break
        wrap_pos[d8] = w_idx
        if market != 74 and w_idx is not None and grp[-1]["t"][9:14] >= "08:00":
            pre_midnight_prev_day = True

    has_overnight_next = (market == 74) or (
        (not pre_midnight_prev_day) and any(w is not None for w in wrap_pos.values())
    )

    aligned: Dict[str, Dict[str, Any]] = {}
    for d8 in sorted(by_day):
        grp = by_day[d8]
        w_idx = wrap_pos[d8]
        if (
            w_idx is None
            and has_overnight_next
            and grp
            and len(grp[-1]["t"]) >= 14
            and grp[-1]["t"][9:14] < "08:00"
        ):
            # 窗口左边缘截断仅剩凌晨段（如 00:00..05:00）时，同样归属次日(D+1)
            w_idx = 0
        for i, b in enumerate(grp):
            t_adj = b["t"]
            if w_idx is not None and len(t_adj) >= 14:
                hm = t_adj[9:14]
                if pre_midnight_prev_day and i < w_idx:
                    t_adj = f"{_shift_day8(d8, -1)} {hm}"
                elif (not pre_midnight_prev_day) and i >= w_idx:
                    t_adj = f"{_shift_day8(d8, 1)} {hm}"
            rec = dict(b)
            rec["t"] = t_adj
            aligned[t_adj] = rec
    return [aligned[k] for k in sorted(aligned)]


def _fetch_ex_kline_bars(
    ctx: Any,
    code: str,
    period: str,
    *,
    need: int,
    before8: Optional[str] = None,
    spec: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], str, str, Optional[float], bool]:
    """拉取外盘 K 线并支持最多 4 页翻页凑齐 `< before8` 或热身根数。"""
    q = getattr(ctx, "quotes", None)
    fn = getattr(q, "global_ex_kline", None) if q is not None else None
    used_ex = str((spec or {}).get("ex_code") or code)
    used_name = str((spec or {}).get("name") or code)
    raw_mkt = (spec or {}).get("market")
    mkt = int(raw_mkt) if isinstance(raw_mkt, (int, float)) and int(raw_mkt) > 0 else None
    used_float_sh: Optional[float] = None
    if not callable(fn):
        return [], used_ex, used_name, None, False

    intraday = period not in ("d", "w")
    pages: List[List[Dict[str, Any]]] = []
    seen_raw: set[str] = set()
    any_ok = False
    if before8:
        page_size = max(_PAGE_DEFAULT_SIZE, min(400, int(need)))
        # 与约定对齐：普通 240 翻页步长为 240（start=0, 240, 480, 720）
        if need <= _PAGE_DEFAULT_SIZE + YELLOW_WARMUP + 1:
            page_size = _PAGE_DEFAULT_SIZE
        for page_idx in range(_BEFORE_MAX_PAGES):
            start = page_idx * page_size
            try:
                res = fn(code, period=period, count=page_size, start=start)
            except Exception:  # noqa: BLE001
                break
            if not isinstance(res, dict):
                break
            if res.get("ex_code"):
                used_ex = str(res["ex_code"])
            if res.get("name"):
                used_name = str(res["name"])
            fsh = _f(res.get("float_shares"))
            if fsh is not None and fsh > 0.0 and used_float_sh is None:
                used_float_sh = float(fsh)
            if res.get("ok"):
                any_ok = True
            page_bars = _clean_bars(res.get("bars"), intraday=intraday)
            if not page_bars:
                break
            added = 0
            for b in page_bars:
                if b["t"] not in seen_raw:
                    seen_raw.add(b["t"])
                    added += 1
            if added == 0:
                break
            pages.append(page_bars)
            aligned_now = _merge_and_align_pages(pages, intraday=intraday, market=mkt)
            older_cnt = sum(1 for b in aligned_now if b["t"][:8] < before8)
            if older_cnt >= need:
                return aligned_now, used_ex, used_name, used_float_sh, any_ok
    else:
        want = max(1, int(need))
        start = 0
        for page_idx in range(_BEFORE_MAX_PAGES):
            req_cnt = want if page_idx == 0 else max(_PAGE_DEFAULT_SIZE, want - len(seen_raw))
            try:
                res = fn(code, period=period, count=req_cnt, start=start)
            except Exception:  # noqa: BLE001
                break
            if not isinstance(res, dict):
                break
            if res.get("ex_code"):
                used_ex = str(res["ex_code"])
            if res.get("name"):
                used_name = str(res["name"])
            fsh = _f(res.get("float_shares"))
            if fsh is not None and fsh > 0.0 and used_float_sh is None:
                used_float_sh = float(fsh)
            if res.get("ok"):
                any_ok = True
            page_bars = _clean_bars(res.get("bars"), intraday=intraday)
            if not page_bars:
                break
            added = 0
            for b in page_bars:
                if b["t"] not in seen_raw:
                    seen_raw.add(b["t"])
                    added += 1
            if added == 0:
                break
            pages.append(page_bars)
            if len(seen_raw) >= want:
                break
            start += len(page_bars)

    return _merge_and_align_pages(pages, intraday=intraday, market=mkt), used_ex, used_name, used_float_sh, any_ok


def _default_payload_fn() -> Any:
    daily_mod = load_sibling_module(__file__, __package__ or "", "kline", "daily")
    return daily_mod._kline_payload


def build_global_kline(
    ctx: Any,
    ts_code: str,
    period: str = "d",
    limit: Any = KLINE_LIMIT_DEFAULT,
    before: Optional[str] = None,
    refresh: bool = False,
    include_chips_meta: bool = False,
    *,
    owner: Any = None,
    payload_fn: Any = None,
) -> Dict[str, Any]:
    """外盘指数 K 线（支持全部 7 周期、左拖 `before` 翻页与黄白线热身）。"""
    spec = resolve_global(ctx, ts_code)
    if spec is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    ex_code = str(spec.get("ex_code") or code)
    name = str(spec.get("name") or code)

    p = str(period or "d").strip().lower()
    if p not in KLINE_PERIODS:
        raise HTTPException(status_code=400, detail="非法 period：%r（需 d|w|m1|m5|m15|m30|m60）" % (period,))

    lim_min = int(getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN))
    lim_max = int(getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX))
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))
    lim = max(lim_min, min(lim_max, lim))

    before8: Optional[str] = None
    raw_before = str(before or "").strip()
    if raw_before:
        b8 = "".join(ch for ch in raw_before if ch.isdigit())[:8]
        if len(b8) != 8:
            raise HTTPException(status_code=400, detail="非法 before：%r（需 YYYYMMDD）" % (before,))
        try:
            datetime.strptime(b8, "%Y%m%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="非法 before：%r（需 YYYYMMDD）" % (before,))
        before8 = b8

    pfn = payload_fn or _default_payload_fn()

    if _C._is_sim_replay(ctx):
        payload = pfn(
            ctx, code, p, [], True, "sim:sealed",
            has_more=False, next_before=None, include_paging=bool(before8),
            boards=_EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None,
            include_chips_meta=False, owner=owner,
        )
        payload["global_index"] = True
        payload["index"] = not bool(spec.get("is_stock"))
        payload["name"] = name
        payload["ex_code"] = ex_code
        payload["adj"] = "raw"
        payload["sim_sealed"] = True
        payload["notice"] = "时光机回放态已封存外盘 K 线（防未来剧透）"
        return payload

    q = getattr(ctx, "quotes", None)
    memo_key = ("kline", id(ctx), id(q), code, p, lim, before8 or "")
    if not refresh:
        hit = _memo_get(memo_key, ctx, q)
        if hit is not None:
            return hit

    warm = YELLOW_WARMUP if p in ("d", "w") else 0
    need = lim + warm + (1 if before8 else 0)
    all_bars, used_ex, used_name, used_float_sh, _ok = _fetch_ex_kline_bars(
        ctx, code, p, need=need, before8=before8, spec=spec,
    )

    if before8:
        bars = [b for b in all_bars if str(b["t"])[:8] < before8]
        has_more = len(bars) > lim
        yw_out = None
        if warm and len(bars) > lim:
            full = _yellow_white(ctx, [float(b["c"]) for b in bars])
            if full is not None:
                yw_out = (list(full[0][-lim:]), list(full[1][-lim:]))
        if len(bars) > lim:
            bars = bars[-lim:]
        next_before = str(bars[0]["t"])[:8] if bars else None
    else:
        bars = all_bars
        has_more = False
        next_before = None
        yw_out = None
        if warm and len(bars) > lim:
            full = _yellow_white(ctx, [float(b["c"]) for b in bars])
            bars = bars[-lim:]
            if full is not None:
                yw_out = (list(full[0][-lim:]), list(full[1][-lim:]))

    float_sh = used_float_sh if (used_float_sh is not None and used_float_sh > 0.0) else None
    payload = pfn(
        ctx, code, p, bars, (not bars), ("eltdx:ex" if bars else "eltdx:ex:empty"),
        has_more=has_more, next_before=next_before, include_paging=bool(before8),
        yw=yw_out, boards=_EMPTY_BOARDS, amv_map={}, float_sh=float_sh, mf=None,
        include_chips_meta=False, refresh=refresh, owner=owner,
    )
    payload["global_index"] = True
    payload["index"] = not bool(spec.get("is_stock"))
    payload["name"] = used_name
    payload["ex_code"] = used_ex
    payload["adj"] = "raw"
    payload["notice"] = _global_notice(code, used_ex, spec)
    if bars:
        _memo_put(memo_key, ctx, q, payload, _TTL_KLINE_PAGED_S if before8 else _TTL_KLINE_S)
    return payload


def build_global_bars_plugin(
    ctx: Any,
    ts_code: str,
    limit: int = 120,
    adjust: str = "qfq",
) -> Dict[str, Any]:
    """供 `/api/p/kline/bars/{ts_code}` 与 `/api/p/kline/quote/{ts_code}` 使用的外盘日线。"""
    if adjust not in ("qfq", "raw"):
        raise HTTPException(status_code=400, detail="adjust 只支持 qfq/raw")
    spec = resolve_global(ctx, ts_code)
    if spec is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    ex_code = str(spec.get("ex_code") or code)
    name = str(spec.get("name") or code)
    dec = int(spec.get("decimals") or 2)
    lim = max(1, min(MAX_PLUGIN_LIMIT, int(limit)))

    if _C._is_sim_replay(ctx):
        return {
            "code": code, "name": name, "ex_code": ex_code, "global_index": True,
            "period": "d", "adjust": adjust, "stale": True, "sim_sealed": True,
            "warnings": ["时光机回放态已封存外盘日线"], "bars": [],
            "intraday": False, "source": "sim:sealed", "last_bar_date": None,
            "notice": "时光机回放态已封存外盘 K 线（防未来剧透）",
        }

    q = getattr(ctx, "quotes", None)
    memo_key = ("bars_pl", id(ctx), id(q), code, lim, adjust)
    hit = _memo_get(memo_key, ctx, q)
    if hit is not None:
        return hit

    all_bars, used_ex, used_name, _fsh, _ok = _fetch_ex_kline_bars(
        ctx, code, "d", need=lim + YELLOW_WARMUP, spec=spec,
    )
    yw = _yellow_white(ctx, [float(b["c"]) for b in all_bars]) if all_bars else None
    cut = all_bars[-lim:] if len(all_bars) > lim else all_bars
    y_slice = list(yw[0][-len(cut):]) if yw is not None else [None] * len(cut)
    w_slice = list(yw[1][-len(cut):]) if yw is not None else [None] * len(cut)

    out_bars: List[Dict[str, Any]] = []
    for i, b in enumerate(cut):
        out_bars.append({
            "date": str(b["t"])[:8],
            "open": _r(b.get("o"), dec),
            "high": _r(b.get("h"), dec),
            "low": _r(b.get("l"), dec),
            "close": _r(b.get("c"), dec),
            "volume": _f(b.get("v")) or 0.0,
            "amount": _f(b.get("amount")) or 0.0,
            "yellow": None if y_slice[i] is None else round(float(y_slice[i]), 3),
            "white": None if w_slice[i] is None else round(float(w_slice[i]), 3),
        })

    payload = {
        "code": code, "name": used_name, "ex_code": used_ex, "global_index": True,
        "period": "d", "adjust": adjust, "stale": not out_bars, "warnings": [],
        "bars": out_bars, "intraday": False,
        "source": "eltdx:ex" if out_bars else "eltdx:ex:empty",
        "last_bar_date": out_bars[-1]["date"] if out_bars else None,
        "notice": _global_notice(code, used_ex, spec),
    }
    if out_bars:
        _memo_put(memo_key, ctx, q, payload, _TTL_KLINE_S)
    return payload


def build_global_bg(ctx: Any, ts_code: str, limit: int = 120) -> Dict[str, Any]:
    """供 `/api/p/kline/bg/{ts_code}` 使用的外盘安全 200 空态。"""
    spec = resolve_global(ctx, ts_code) or {}
    code = str(spec.get("code") or ts_code)
    return {
        "code": code,
        "name": str(spec.get("name") or code),
        "global_index": True,
        "n": 0,
        "dates": [],
        "states": [],
        "covered": 0,
        "notice": "外盘指数无 A 股 AMV 四态背景带",
    }


def _norm_intraday_points(raw_pts: Any, raw_slots: Any) -> Tuple[List[str], List[Dict[str, Any]]]:
    """规整外盘分时点与槽位：保留跨午夜真实顺序并补全 OHLC/cum_volume 兼容字段。"""
    pts: List[Dict[str, Any]] = []
    derived_slots: List[str] = []
    seen_derived: set[str] = set()
    cum_vol = 0.0
    for it in (raw_pts if isinstance(raw_pts, list) else []):
        if not isinstance(it, dict):
            continue
        hm = str(it.get("t") or "").strip()[:5]
        c = _f(it.get("close") if "close" in it else it.get("price"))
        if len(hm) != 5 or hm[2] != ":" or c is None or c <= 0.0:
            continue
        o = _f(it.get("open"))
        hi = _f(it.get("high"))
        lo = _f(it.get("low"))
        avg = _f(it.get("avg"))
        vol = _f(it.get("volume"))
        amt = _f(it.get("amount"))
        v_val = float(vol) if (vol is not None and vol >= 0.0) else 0.0
        a_val = float(amt) if (amt is not None and amt >= 0.0) else 0.0
        cum_vol += v_val
        rc = round(float(c), 3)
        pts.append({
            "t": hm,
            "open": rc if o is None else round(float(o), 3),
            "high": rc if hi is None else round(float(hi), 3),
            "low": rc if lo is None else round(float(lo), 3),
            "close": rc,
            "avg": None if (avg is None or avg <= 0.0) else round(float(avg), 3),
            "volume": round(v_val, 2),
            "amount": round(a_val, 2),
            "cum_volume": round(cum_vol, 2),
        })
        if hm not in seen_derived:
            seen_derived.add(hm)
            derived_slots.append(hm)

    slots: List[str] = []
    if isinstance(raw_slots, list) and raw_slots:
        seen_s: set[str] = set()
        for s in raw_slots:
            hm = str(s or "").strip()[:5]
            if len(hm) == 5 and hm[2] == ":" and hm not in seen_s:
                seen_s.add(hm)
                slots.append(hm)
        for hm in derived_slots:
            if hm not in seen_s:
                seen_s.add(hm)
                slots.append(hm)
    else:
        slots = derived_slots
    return slots, pts


def _prior_daily_close(ctx: Any, code: str, day8: str, spec: Dict[str, Any]) -> Optional[float]:
    if not day8:
        return None
    bars, _, _, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=20, spec=spec)
    for b in reversed(bars):
        if str(b["t"])[:8] < day8:
            return round(float(b["c"]), 3)
    return None


def build_global_intraday(
    ctx: Any,
    ts_code: str,
    date: Optional[str] = None,
    *,
    plugin_mode: bool = False,
    refresh: bool = False,
) -> Dict[str, Any]:
    """外盘单日分时（兼容 `/api/intraday/{code}` 与 `/api/p/kline/intraday/{code}`）。"""
    spec = resolve_global(ctx, ts_code)
    if spec is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    ex_code = str(spec.get("ex_code") or code)
    name = str(spec.get("name") or code)

    want = "".join(ch for ch in str(date or "") if ch.isdigit())[:8]
    if str(date or "").strip() and len(want) != 8:
        raise HTTPException(status_code=400, detail="非法 date：%r（需 YYYYMMDD）" % (date,))

    today8 = _C._sim_now(ctx).strftime("%Y%m%d")
    empty_session = {"start": "", "end": "", "slots": [], "slot_count": 0}

    if _C._is_sim_replay(ctx):
        return {
            "version": "intraday-" + INTRADAY_VERSION,
            "code": code, "name": name, "ex_code": ex_code, "global_index": True,
            "ok": False, "stale": True, "sim_sealed": True, "reason": "sim_sealed",
            "date": want or today8, "adj": "raw", "vol_unit": "股",
            "source": "sim:sealed", "prev_close": None, "pre_close": None,
            "last": None, "pct": None, "session": empty_session,
            "auction": [], "points": [], "count": 0, "date_fallback": False,
            "notice": "时光机回放态已封存外盘分时（防未来剧透）",
        }

    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday", id(ctx), id(q), code, want, bool(plugin_mode))
    if not refresh:
        hit = _memo_get(memo_key, ctx, q)
        if hit is not None:
            return hit

    fn = getattr(q, "global_ex_intraday", None) if q is not None else None
    raw: Dict[str, Any] = {}
    if callable(fn):
        try:
            got = fn(code, query_date=(want or None))
            if isinstance(got, dict):
                raw = got
        except Exception:  # noqa: BLE001
            raw = {}

    used_ex = str(raw.get("ex_code") or ex_code)
    used_name = str(raw.get("name") or name)
    slots, points = _norm_intraday_points(raw.get("points"), raw.get("slots"))
    res_date = "".join(ch for ch in str(raw.get("date") or want or "") if ch.isdigit())[:8]
    prev_close = _f(raw.get("prev_close"))
    if prev_close is None and points and res_date:
        prev_close = _prior_daily_close(ctx, code, res_date, spec)
    if prev_close is not None and prev_close <= 0.0:
        prev_close = None
    last_px = _f(raw.get("last_price"))
    if (last_px is None or last_px <= 0.0) and points:
        last_px = points[-1]["close"]

    session = {
        "start": slots[0] if slots else "",
        "end": slots[-1] if slots else "",
        "slots": slots,
        "slot_count": len(slots),
    }
    pc_out = None if prev_close is None else round(float(prev_close), 3)
    last_out = None if last_px is None else round(float(last_px), 3)
    pct_out = round((last_out / pc_out - 1.0) * 100.0, 4) if (last_out is not None and pc_out) else None

    payload: Dict[str, Any] = {
        "version": "intraday-" + INTRADAY_VERSION,
        "code": code,
        "name": used_name,
        "ex_code": used_ex,
        "global_index": True,
        "ok": bool(points),
        "date": res_date or want or today8,
        "adj": "raw",
        "stale": not points,
        "vol_unit": "股",
        "source": "eltdx:ex" if points else "eltdx:ex:empty",
        "prev_close": pc_out,
        "pre_close": pc_out,
        "last": last_out,
        "pct": pct_out,
        "session": session,
        "auction": [],
        "points": points,
        "count": len(points),
        "date_fallback": bool(not want and res_date and res_date != today8),
        "notice": _global_notice(code, used_ex, spec),
    }
    if not points:
        payload["reason"] = "外盘行情源暂无该日分时数据（可能休市或未收录）"
    else:
        _memo_put(memo_key, ctx, q, payload, _TTL_INTRADAY_HIST_S if want else _TTL_INTRADAY_S)
    return payload


def _parse_opt_date8(v: Optional[str], field: str) -> Optional[str]:
    if not v:
        return None
    s = "".join(ch for ch in str(v) if ch.isdigit())[:8]
    if len(s) != 8:
        raise HTTPException(status_code=400, detail="非法 %s：%r（需 YYYYMMDD）" % (field, v))
    return s


def _select_date_window(
    available: List[str],
    days: int,
    end8: Optional[str],
    before8: Optional[str],
    after8: Optional[str],
) -> List[str]:
    ds = sorted(set(available))
    if before8:
        return [d for d in ds if d < before8][-days:]
    if after8:
        return [d for d in ds if d > after8][:days]
    if end8:
        return [d for d in ds if d <= end8][-days:]
    return ds[-days:]


def build_global_intraday_multi(
    ctx: Any,
    ts_code: str,
    days: Any = INTRADAY_MULTI_DEFAULT_DAYS,
    end: Optional[str] = None,
    before: Optional[str] = None,
    after: Optional[str] = None,
    *,
    plugin_mode: bool = False,
    refresh: bool = False,
) -> Dict[str, Any]:
    """外盘多日分时（`t5`）：取最近 `days` 个日线日期逐日拉取 `global_ex_intraday` 组装。"""
    spec = resolve_global(ctx, ts_code)
    if spec is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    ex_code = str(spec.get("ex_code") or code)
    name = str(spec.get("name") or code)

    try:
        n = INTRADAY_MULTI_DEFAULT_DAYS if days in (None, "") else int(days)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 days：%r（需整数）" % (days,))
    n = max(1, min(INTRADAY_MULTI_MAX_DAYS, n))

    end8 = _parse_opt_date8(end, "end")
    before8 = _parse_opt_date8(before, "before")
    after8 = _parse_opt_date8(after, "after")
    today8 = _C._sim_now(ctx).strftime("%Y%m%d")
    empty_session = {"start": "", "end": "", "slots": [], "slot_count": 0}

    if _C._is_sim_replay(ctx):
        return {
            "version": "intraday-multi-" + INTRADAY_VERSION,
            "code": code, "name": name, "ex_code": ex_code, "global_index": True,
            "ok": False, "stale": True, "sim_sealed": True, "reason": "sim_sealed",
            "start": end8 or today8, "end": end8 or today8,
            "before": before8, "after": after8,
            "adj": "raw", "vol_unit": "股", "date_fallback": False,
            "source": "sim:sealed", "more": False, "session": empty_session,
            "days": [], "count": 0,
            "notice": "时光机回放态已封存外盘多日分时（防未来剧透）",
        }

    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday_multi", id(ctx), id(q), code, n, end8 or "", before8 or "", after8 or "")
    if not refresh:
        hit = _memo_get(memo_key, ctx, q)
        if hit is not None:
            return hit

    fn_intra = getattr(q, "global_ex_intraday", None) if q is not None else None
    if not callable(fn_intra):
        return {
            "version": "intraday-multi-" + INTRADAY_VERSION,
            "code": code, "name": name, "ex_code": ex_code, "global_index": True,
            "ok": False, "stale": True, "reason": "eltdx 扩展分时通道不可用",
            "start": end8 or today8, "end": end8 or today8,
            "before": before8, "after": after8,
            "adj": "raw", "vol_unit": "股", "date_fallback": False,
            "source": "none", "more": False, "session": empty_session,
            "days": [], "count": 0,
            "notice": _global_notice(code, ex_code, spec),
        }

    daily_bars, used_ex, used_name, _, _ = _fetch_ex_kline_bars(
        ctx, code, "d", need=max(120, n + 10), spec=spec,
    )
    close_by_day: Dict[str, float] = {str(b["t"])[:8]: float(b["c"]) for b in daily_bars}
    ordered_days = sorted(close_by_day)
    target_days = _select_date_window(ordered_days, n, end8, before8, after8)

    blocks: List[Dict[str, Any]] = []
    seen_dates: set[str] = set()
    best_slots: List[str] = []
    last_close: Optional[float] = None

    if target_days:
        for idx, d8 in enumerate(target_days):
            try:
                raw = fn_intra(code, query_date=d8)
            except Exception:  # noqa: BLE001
                raw = None
            if (not isinstance(raw, dict) or not raw.get("points")) and idx == len(target_days) - 1 and not (end8 or before8 or after8):
                try:
                    raw = fn_intra(code, query_date=None)
                except Exception:  # noqa: BLE001
                    raw = None
            if not isinstance(raw, dict):
                continue
            if raw.get("ex_code"):
                used_ex = str(raw["ex_code"])
            if raw.get("name"):
                used_name = str(raw["name"])
            slots, pts = _norm_intraday_points(raw.get("points"), raw.get("slots"))
            if not pts:
                continue
            b_date = "".join(ch for ch in str(raw.get("date") or d8) if ch.isdigit())[:8] or d8
            if b_date in seen_dates:
                continue
            seen_dates.add(b_date)
            if len(slots) >= len(best_slots):
                best_slots = slots
            pc = _f(raw.get("prev_close"))
            if pc is None or pc <= 0.0:
                prev_ds = [x for x in ordered_days if x < b_date]
                pc = close_by_day[prev_ds[-1]] if prev_ds else last_close
            pc_out = round(float(pc), 3) if (pc is not None and pc > 0.0) else None
            blocks.append({
                "date": b_date,
                "source": "eltdx:ex",
                "prev_close": pc_out,
                "points": pts,
                "count": len(pts),
            })
            last_close = pts[-1]["close"]
    else:
        # 日线暂空时仍尝试拉最新单日分时兜底
        try:
            raw = fn_intra(code, query_date=None)
        except Exception:  # noqa: BLE001
            raw = None
        if isinstance(raw, dict):
            if raw.get("ex_code"):
                used_ex = str(raw["ex_code"])
            if raw.get("name"):
                used_name = str(raw["name"])
            slots, pts = _norm_intraday_points(raw.get("points"), raw.get("slots"))
            if pts:
                best_slots = slots
                b_date = "".join(ch for ch in str(raw.get("date") or today8) if ch.isdigit())[:8] or today8
                pc = _f(raw.get("prev_close"))
                blocks.append({
                    "date": b_date,
                    "source": "eltdx:ex",
                    "prev_close": round(float(pc), 3) if (pc is not None and pc > 0.0) else None,
                    "points": pts,
                    "count": len(pts),
                })

    blocks.sort(key=lambda x: x["date"])
    session = {
        "start": best_slots[0] if best_slots else "",
        "end": best_slots[-1] if best_slots else "",
        "slots": best_slots,
        "slot_count": len(best_slots),
    }
    payload: Dict[str, Any] = {
        "version": "intraday-multi-" + INTRADAY_VERSION,
        "code": code,
        "name": used_name,
        "ex_code": used_ex,
        "global_index": True,
        "ok": bool(blocks),
        "start": blocks[0]["date"] if blocks else (end8 or today8),
        "end": blocks[-1]["date"] if blocks else (end8 or today8),
        "before": before8,
        "after": after8,
        "adj": "raw",
        "stale": not blocks,
        "vol_unit": "股",
        "date_fallback": bool(not end8 and blocks and blocks[-1]["date"] != today8),
        "source": "eltdx:ex" if blocks else "eltdx:ex:empty",
        "more": len(target_days) >= n and len(ordered_days) > len(target_days),
        "session": session,
        "days": blocks,
        "count": sum(int(b["count"]) for b in blocks),
        "notice": _global_notice(code, used_ex, spec),
    }
    if blocks:
        _memo_put(memo_key, ctx, q, payload, _TTL_INTRADAY_S)
    return payload


def build_global_quote5(ctx: Any, ts_code: str, *, include_ok: bool = False) -> Dict[str, Any]:
    """供 `/api/quote5/{ts_code}` 与 `/api/p/kline/quote5/{ts_code}` 使用的外盘报价结构。"""
    spec = resolve_global(ctx, ts_code)
    if spec is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    ex_code = str(spec.get("ex_code") or code)
    name = str(spec.get("name") or code)
    dec = int(spec.get("decimals") or 2)

    base: Dict[str, Any] = {
        "code": code,
        "name": name,
        "ex_code": ex_code,
        "global_index": True,
        "price": None,
        "last": None,
        "pre_close": None,
        "open": None,
        "high": None,
        "low": None,
        "change": None,
        "change_pct": None,
        "limit_up": None,
        "limit_down": None,
        "quote_time": None,
        "asks": [],
        "bids": [],
        "stats": {
            "now_vol": None, "total_vol": None, "outer": None,
            "inner": None, "turnover": None, "vol_ratio": None,
        },
        "ticks": [],
        "asof": _C._sim_now_str(ctx),
        "source": "eltdx:ex",
    }

    if _C._is_sim_replay(ctx):
        base["source"] = "sim:sealed"
        base["sim_sealed"] = True
        if include_ok:
            base["ok"] = False
        return base

    q = getattr(ctx, "quotes", None)
    memo_key = ("quote5", id(ctx), id(q), code, bool(include_ok))
    hit = _memo_get(memo_key, ctx, q)
    if hit is not None:
        return hit

    fn = getattr(q, "global_ex_quote", None) if q is not None else None
    item: Optional[Dict[str, Any]] = None
    if callable(fn):
        try:
            qmap = fn([code])
            if isinstance(qmap, dict):
                cand = qmap.get(code) or qmap.get(ex_code) or (next(iter(qmap.values()), None) if len(qmap) == 1 else None)
                if isinstance(cand, dict):
                    item = cand
        except Exception:  # noqa: BLE001
            item = None

    if item is not None:
        if item.get("name"):
            base["name"] = str(item["name"])
        if item.get("ex_code"):
            base["ex_code"] = str(item["ex_code"])
        price = _f(item.get("price"))
        pre = _f(item.get("prev_close") if "prev_close" in item else item.get("pre_close"))
        op = _f(item.get("open"))
        hi = _f(item.get("high"))
        lo = _f(item.get("low"))
        pct = _f(item.get("change_pct"))
        if price is not None and price > 0.0:
            base["price"] = round(price, dec)
            base["last"] = round(price, dec)
        if pre is not None and pre > 0.0:
            base["pre_close"] = round(pre, dec)
        if op is not None and op > 0.0:
            base["open"] = round(op, dec)
        if hi is not None and hi > 0.0:
            base["high"] = round(hi, dec)
        if lo is not None and lo > 0.0:
            base["low"] = round(lo, dec)
        if base["last"] is not None and base["pre_close"]:
            ch = base["last"] - base["pre_close"]
            base["change"] = round(ch, dec)
            base["change_pct"] = round(pct, 3) if pct is not None else round(ch / base["pre_close"] * 100.0, 3)
        elif pct is not None:
            base["change_pct"] = round(pct, 3)
        if item.get("asof"):
            base["asof"] = str(item["asof"])
            base["quote_time"] = str(item["asof"])
        if item.get("source"):
            base["source"] = str(item["source"])

    if include_ok:
        base["ok"] = base["last"] is not None
    if base["last"] is not None:
        _memo_put(memo_key, ctx, q, base, _TTL_QUOTE5_S)
    return base


def build_global_volume_profile(
    ctx: Any,
    ts_code: str,
    until: Optional[str] = None,
    *,
    plugin_mode: bool = False,
) -> Dict[str, Any]:
    """外盘指数无逐笔筹码峰，返回干净 200 空结构。"""
    spec = resolve_global(ctx, ts_code) or {}
    code = str(spec.get("code") or ts_code)
    hm: Optional[str] = None
    if until:
        digits = "".join(ch for ch in str(until) if ch.isdigit())
        if len(digits) >= 4:
            hm = "%s:%s" % (digits[0:2], digits[2:4])
    out: Dict[str, Any] = {
        "code": code,
        "global_index": True,
        "buckets": [],
        "max_v": 0,
        "total_v": 0,
        "pre_close": None,
        "limit_up": None,
        "limit_down": None,
        "asof": _C._sim_now_str(ctx),
        "source": "eltdx:ex:none",
    }
    if plugin_mode:
        out["ok"] = False
        out["until"] = hm
    return out


def build_global_volume_ticks(
    ctx: Any,
    ts_code: str,
    *,
    plugin_mode: bool = False,
) -> Dict[str, Any]:
    """外盘指数无逐笔压缩，返回干净 200 空结构。"""
    spec = resolve_global(ctx, ts_code) or {}
    code = str(spec.get("code") or ts_code)
    return {
        "code": code,
        "global_index": True,
        "pre_close": None,
        "limit_up": None,
        "limit_down": None,
        "rows": [],
        "asof": _C._sim_now_str(ctx),
        "source": "eltdx:ex:none",
    }


def build_global_sparks_entry(
    ctx: Any,
    code: str,
    tail: int,
    limit: int,
    want_ohlcv: bool,
) -> Optional[Dict[str, Any]]:
    """供 `/api/p/kline/sparks` 返回外盘单票完整 `close`/`ohlcv`/`yellow`/`white`。"""
    if _C._is_sim_replay(ctx):
        return None
    spec = resolve_global(ctx, code)
    if spec is None:
        return None
    canon = str(spec["code"])
    lim = max(8, min(1000, int(limit or 160)))
    tl = max(2, min(lim, int(tail or 45)))

    all_bars, _, _, _, _ = _fetch_ex_kline_bars(ctx, canon, "d", need=lim + YELLOW_WARMUP, spec=spec)
    if not all_bars:
        return None

    closes = [float(b["c"]) for b in all_bars]
    cut = all_bars[-lim:] if len(all_bars) > lim else all_bars
    yw = _yellow_white(ctx, closes)
    if yw is not None:
        yellow = list(yw[0][-len(cut):]) if len(all_bars) > lim else list(yw[0])
        white = list(yw[1][-len(cut):]) if len(all_bars) > lim else list(yw[1])
    else:
        yellow, white = [None] * len(cut), [None] * len(cut)

    bars = cut[-tl:]
    y_tail = yellow[-tl:]
    w_tail = white[-tl:]
    n = len(bars)
    item: Dict[str, Any] = {
        "t": str(bars[-1]["t"])[:8] if bars else None,
        "c": [round(float(b["c"]), 3) for b in bars],
        "y": [None if v is None else round(float(v), 3) for v in y_tail],
        "w": [None if v is None else round(float(v), 3) for v in w_tail],
        "a": [None] * n,
        "m": [None] * n,
        "aw": [None] * n,
    }
    if want_ohlcv:
        item["o"] = [round(float(b["o"]), 3) for b in bars]
        item["h"] = [round(float(b["h"]), 3) for b in bars]
        item["l"] = [round(float(b["l"]), 3) for b in bars]
        item["v"] = [round(float(b.get("v") or 0.0), 3) for b in bars]
    return item
