# -*- coding: utf-8 -*-
"""kline 日线/周线/分钟线、AMV/MF 派生与 plugin `/bars`/`/bg` 组装模块。"""
from __future__ import annotations

import copy
import inspect
import threading
import time
import weakref
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_IX = load_sibling_module(__file__, __package__ or "", "kline", "index_bars")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_CM = load_sibling_module(__file__, __package__ or "", "kline", "chips_meta")
_f = _C._f
_r = _C._r
_qs = _C._qs
_glb = _C._glb
_to_ts = _C._to_ts
_db_conn = _C._db_conn
_rows = _C._rows
_fetch_dicts = _C._fetch_dicts
_decimals = _C._decimals
_yellow_white = _C._yellow_white
_is_broad_index = _C._is_broad_index
_bar_dict = _C._bar_dict
AMV_DB = _C.AMV_DB
THS_DB = _C.THS_DB
REGIME_LIB = _C.REGIME_LIB
KLINE_VERSION = _C.KLINE_VERSION
KLINE_PERIODS = _C.KLINE_PERIODS
KLINE_LIMIT_DEFAULT = _C.KLINE_LIMIT_DEFAULT
KLINE_LIMIT_MIN = _C.KLINE_LIMIT_MIN
KLINE_LIMIT_MAX = _C.KLINE_LIMIT_MAX
BARS_PAGE = _C.BARS_PAGE
YELLOW_WARMUP = _C.YELLOW_WARMUP
BEFORE_MAX_PAGES_DAILY = _C.BEFORE_MAX_PAGES_DAILY
BEFORE_MAX_PAGES_MINUTE = _C.BEFORE_MAX_PAGES_MINUTE
KLINE_MINUTE_BARS_PER_DAY = _C.KLINE_MINUTE_BARS_PER_DAY

MAX_PLUGIN_LIMIT = 500
PLUGIN_NOTICE = "仅历史已完成日线；不含当日未收盘 bar 与 yellow/white/AMV 指标"

_UNSET: Any = object()
_MF_SKELETON = {
    "lookback": None, "主力资金": [], "主买": [],
    "占成交": [], "占流通": [], "q": [], "source": None,
}
MF_LOOKBACK_DEFAULT = 20
MF_LOOKBACK_MIN = 1
MF_LOOKBACK_MAX = 120
MF_RECORDS_DEFAULT = 700
MF_RECORDS_PAGED = 1400

_KLINE_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_KLINE_MEMO_LOCK = threading.Lock()
_KLINE_MEMO_MAX = 256
_KLINE_TTL_INTRADAY_S = 5.0
_KLINE_TTL_POSTCLOSE_S = 1800.0

_MF_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_MF_MEMO_LOCK = threading.Lock()
_MF_MEMO_MAX = 256
_MF_TTL_S = 300.0
_MF_TTL_POSTCLOSE_S = 1800.0

_BARS_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_BARS_MEMO_LOCK = threading.Lock()
_BARS_MEMO_MAX = 128


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _kline_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_mono = time.monotonic()
    with _KLINE_MEMO_LOCK:
        hit = _KLINE_MEMO.get(key)
        if hit is not None:
            if now_mono < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _KLINE_MEMO.pop(key, None)
    return None


def _kline_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    if payload.get("stale") or not payload.get("bars"):
        return
    ttl = _KLINE_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _KLINE_TTL_INTRADAY_S
    ts_now = time.monotonic()
    snap = copy.deepcopy(payload)
    with _KLINE_MEMO_LOCK:
        if key not in _KLINE_MEMO and len(_KLINE_MEMO) >= _KLINE_MEMO_MAX:
            expired = [
                k for k, v in _KLINE_MEMO.items()
                if ts_now >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _KLINE_MEMO.pop(k, None)
            if len(_KLINE_MEMO) >= _KLINE_MEMO_MAX:
                oldest = min(_KLINE_MEMO, key=lambda k: _KLINE_MEMO[k][1])
                _KLINE_MEMO.pop(oldest, None)
        _KLINE_MEMO[key] = (ts_now + ttl, ts_now, _weak(ctx), _weak(q), snap)


def _mf_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_mono = time.monotonic()
    with _MF_MEMO_LOCK:
        hit = _MF_MEMO.get(key)
        if hit is not None:
            if now_mono < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _MF_MEMO.pop(key, None)
    return None


def _mf_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, res: Dict[str, Any]) -> None:
    if str(res.get("source") or "").startswith("unavailable"):
        return
    ttl = _MF_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _MF_TTL_S
    ts_now = time.monotonic()
    snap = copy.deepcopy(res)
    with _MF_MEMO_LOCK:
        if key not in _MF_MEMO and len(_MF_MEMO) >= _MF_MEMO_MAX:
            expired = [
                k for k, v in _MF_MEMO.items()
                if ts_now >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _MF_MEMO.pop(k, None)
            if len(_MF_MEMO) >= _MF_MEMO_MAX:
                oldest = min(_MF_MEMO, key=lambda k: _MF_MEMO[k][1])
                _MF_MEMO.pop(oldest, None)
        _MF_MEMO[key] = (ts_now + ttl, ts_now, _weak(ctx), _weak(q), snap)


def _mf_skeleton(lookback: int = MF_LOOKBACK_DEFAULT, source: str = "unavailable") -> Dict[str, Any]:
    out = copy.deepcopy(_MF_SKELETON)
    out["lookback"] = lookback
    out["source"] = source
    return out


def _mf_lookback(raw: Any) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return MF_LOOKBACK_DEFAULT
    return max(MF_LOOKBACK_MIN, min(MF_LOOKBACK_MAX, v))


def build_mf(ctx: Any, code: str, bars: List[Dict[str, Any]],
             lookback: Any = None, records: int = MF_RECORDS_DEFAULT,
             *, refresh: bool = False) -> Dict[str, Any]:
    """日线 bars → 主力动向 5 列（口径库 `l2_mf.build_mf`）。"""
    lb = _mf_lookback(lookback)
    if not bars:
        return _mf_skeleton(lb, "unavailable(无日线)")
    dates8 = [str(b["t"])[:8] for b in bars]
    q = getattr(ctx, "quotes", None)
    sim_scope = _C._sim_scope(ctx, "daily")
    mf_key = (id(ctx), id(q), code, lb, int(records), dates8[0], dates8[-1], len(dates8), sim_scope)
    if not refresh:
        hit = _mf_memo_get(mf_key, ctx, q)
        if hit is not None:
            return hit
    try:
        lib = ctx.lib("l2_mf")
    except Exception as exc:  # noqa: BLE001
        return _mf_skeleton(lb, "unavailable(口径库不可用: %s)" % type(exc).__name__)
    kwargs: Dict[str, Any] = {"lookback": lb, "records": records}
    try:
        sig = inspect.signature(lib.build_mf)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        sig_params = sig.parameters
    except (TypeError, ValueError):
        has_varkw = False
        sig_params = {}
    ff_fn = getattr(q, "free_float", None)
    if callable(ff_fn) and (("shares_fn" in sig_params) or has_varkw):
        def _shares(ts: str) -> Optional[float]:
            norm_fn = getattr(q, "normalize", None)
            glb_s = norm_fn(ts) if callable(norm_fn) else ts
            return ff_fn(glb_s) if glb_s else None

        kwargs["shares_fn"] = _shares
    if _C._is_postclose(ctx) and (("expected8" in sig_params) or has_varkw):
        kwargs["expected8"] = _C._cache_date8(ctx)
    try:
        out = lib.build_mf(code, dates8, None, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _mf_skeleton(lb, "unavailable(取数失败: %s)" % type(exc).__name__)
    if not isinstance(out, dict):
        return _mf_skeleton(lb, "unavailable(口径库返回非法)")
    res = _mf_skeleton(lb)
    res["lookback"] = _mf_lookback(out.get("lookback", lb))
    for k in ("主力资金", "主买", "占成交", "占流通", "q"):
        col = out.get(k)
        res[k] = list(col)[:len(dates8)] if isinstance(col, (list, tuple)) else []
    src = str(out.get("source") or "none")
    res["source"] = "unavailable(l2无覆盖)" if src == "none" else src
    _mf_memo_put(mf_key, ctx, q, res)
    return res


def _bars_before(ctx: Any, glb: str, period: str, adjust: Optional[str],
                 start8: str, end8_excl: str, max_pages: int) -> Tuple[List[Dict[str, Any]], bool]:
    minute = period not in ("day", "week")
    got: List[Dict[str, Any]] = []
    ok = False
    off = 0
    for _ in range(max_pages):
        items = _LD._fetch_page(ctx, glb, period, off, BARS_PAGE, adjust)
        if items is None:
            return (got, True) if got else ([], False)
        ok = True
        if not items:
            break
        page = [b for b in (_bar_dict(it, minute) for it in items) if b is not None]
        got.extend(page)
        if any(b["t"][:8] < start8 for b in page):
            break
        off += len(items)
    bars = sorted([b for b in got if start8 <= b["t"][:8] < end8_excl], key=lambda b: b["t"])
    uniq: Dict[str, Dict[str, Any]] = {}
    for b in bars:
        uniq.setdefault(b["t"], b)
    return [uniq[t] for t in sorted(uniq)], ok


def _amv_map(ctx: Any, ts_code: str, dates8: List[str]) -> Dict[str, float]:
    if not dates8:
        return {}
    full = str(ts_code)
    code6 = full.split(".")[0]

    def _d(x: str) -> str:
        s = str(x)
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) == 8 else s

    lo, hi = _d(min(dates8)), _d(max(dates8))
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            if "." in full:
                rows = _rows(conn, "SELECT date, amv FROM sector_daily "
                                   "WHERE level='INDEX' AND code=? AND date>=? AND date<=?", (full, lo, hi))
                m = {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}
                if m:
                    return m
            rows = _rows(conn, "SELECT date, amv FROM stock_amv "
                               "WHERE stock=? AND date>=? AND date<=?", (code6, lo, hi))
    except Exception:  # noqa: BLE001
        return {}
    return {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}


def _amv_series_out(ctx: Any, bars: List[Dict[str, Any]],
                    amv_map: Dict[str, float]) -> List[Optional[Tuple[Any, Any, Any]]]:
    if not amv_map:
        return [None] * len(bars)
    ser: List[Optional[float]] = [
        (v / 1e8) if (v := amv_map.get(str(b["t"])[:8])) is not None else None for b in bars
    ]
    ma: List[Optional[float]] = [None] * len(ser)
    for i in range(len(ser)):
        win = [x for x in ser[max(0, i - 9):i + 1] if x is not None]
        if len(win) == 10:
            ma[i] = round(sum(win) / 10.0, 2)
    idx = [i for i, x in enumerate(ser) if x is not None]
    white: List[Optional[float]] = [None] * len(ser)
    if idx:
        yw = _yellow_white(ctx, [ser[i] for i in idx])  # type: ignore[list-item]
        if yw is not None:
            _, w = yw
            for k, i in enumerate(idx):
                white[i] = None if w[k] is None else round(float(w[k]), 2)
    return [(None if ser[i] is None else round(ser[i], 2), ma[i], white[i]) for i in range(len(ser))]


_PANEL_AUX_MEMO: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_PANEL_AUX_TTL_S = 60.0


def _panel_doc_cached(ctx: Any, key: str) -> Dict[str, Any]:
    if _C._is_sim_replay(ctx):
        return {}
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        return {}
    now_m = time.monotonic()
    hit = _PANEL_AUX_MEMO.get(key)
    if hit and (now_m - hit[0]) < _PANEL_AUX_TTL_S:
        return hit[1]
    try:
        doc = getter(key)
        out = doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001 - 产物未生成或测试夹具未提供时静默降级
        out = {}
    _PANEL_AUX_MEMO[key] = (now_m, out)
    return out


def _boards(ctx: Any, ts_code: str) -> Dict[str, Any]:
    empty = {"industry": [], "concepts": [], "industry_detail": [], "concept_detail": [],
             "industry3": [], "industry3_detail": []}
    full = str(ts_code).strip().upper()
    code6 = full.split(".")[0]
    if _is_broad_index(ctx, full):
        return empty
    try:
        with _db_conn(ctx, THS_DB) as conn:
            ind = _rows(conn, "SELECT b.name, b.code FROM board_member m "
                              "JOIN board b ON b.code=m.board_code "
                              "WHERE m.stock=? AND b.sw_level=2 ORDER BY b.name", (code6,))
            ind3 = _rows(conn, "SELECT b.name, b.code FROM board_member m "
                               "JOIN board b ON b.code=m.board_code "
                               "WHERE m.stock=? AND b.sw_level=3 ORDER BY b.name", (code6,))
            cc = _rows(conn, "SELECT c.name, c.code FROM concept_member m "
                             "JOIN concept c ON c.code=m.concept_code "
                             "WHERE m.stock=? ORDER BY c.name", (code6,))
    except Exception:  # noqa: BLE001
        return empty
    res: Dict[str, Any] = {
        "industry": [r[0] for r in ind], "concepts": [r[0] for r in cc],
        "industry_detail": [{"name": r[0], "code": r[1]} for r in ind if r[1]],
        "industry3": [r[0] for r in ind3],
        "industry3_detail": [{"name": r[0], "code": r[1]} for r in ind3 if r[1]],
        "concept_detail": [{"name": r[0], "code": r[1]} for r in cc if r[1]],
    }
    if not _C._is_sim_replay(ctx):
        ml_doc = _panel_doc_cached(ctx, "amv_mainline_latest")
        ss = (ml_doc.get("stock_summary") or {}).get(code6)
        if isinstance(ss, dict) and isinstance(ss.get("true_cluster"), dict):
            res["true_cluster"] = ss["true_cluster"]
        rb_doc = _panel_doc_cached(ctx, "risk_badges_latest")
        rb = (rb_doc.get("by_code") or {}).get(code6)
        if isinstance(rb, dict) and rb:
            res["risk_badge"] = rb
    return res


def _float_shares(ctx: Any, ts_code: str) -> Optional[float]:
    code6 = str(ts_code).split(".")[0]
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            rows = _rows(conn, "SELECT sh FROM stock_state WHERE stock=? ORDER BY date DESC LIMIT 1", (code6,))
    except Exception:  # noqa: BLE001
        return None
    return _f(rows[0][0]) if (rows and rows[0][0]) else None


def _kline_validate(ctx: Any, ts_code: str, period: str, limit: Any, *, owner: Any = None) -> Tuple[str, str, int]:
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    p = str(period or "d").lower()
    if p not in KLINE_PERIODS:
        raise HTTPException(status_code=400, detail="非法 period：%r（需 d|w|m1|m5|m15|m30|m60）" % (period,))
    lim_min = int(getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN))
    lim_max = int(getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX))
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))
    return code, p, max(lim_min, min(lim_max, lim))


def _kline_payload(ctx: Any, code: str, period: str, bars: List[Dict[str, Any]],
                   stale: bool, source: str, *, has_more: bool = False,
                   next_before: Optional[str] = None, include_paging: bool = False,
                   mf_lookback: Any = None, yw: Any = None,
                   mf_records: Optional[int] = None,
                   boards: Any = _UNSET, amv_map: Any = _UNSET,
                   float_sh: Any = _UNSET, mf: Any = _UNSET,
                   include_chips_meta: bool = False,
                   refresh: bool = False, owner: Any = None) -> Dict[str, Any]:
    mf_rec = mf_records if mf_records is not None else int(getattr(owner, "MF_RECORDS_DEFAULT", MF_RECORDS_DEFAULT))
    closes = [float(b["c"]) for b in bars]
    if yw is not None:
        yellow, white = list(yw[0]), list(yw[1])
    else:
        w = _yellow_white(ctx, closes)
        yellow, white = w if w is not None else ([None] * len(bars), [None] * len(bars))
    dates8 = [str(b["t"])[:8] for b in bars]
    if amv_map is _UNSET:
        amv_fn = getattr(owner, "_amv_map", _amv_map)
        amv_map = amv_fn(ctx, code, dates8)
    amv_ser_fn = getattr(owner, "_amv_series_out", _amv_series_out)
    amv3 = amv_ser_fn(ctx, bars, amv_map or {}) if period == "d" else [None] * len(bars)
    if float_sh is _UNSET:
        float_at, latest_fsh = _CM.float_shares_timeline(ctx, code)
    else:
        latest_fsh = float_sh
        float_at = (lambda _d, _v=float_sh: _v)
    out_bars: List[Dict[str, Any]] = []
    for i, b in enumerate(bars):
        pc = closes[i - 1] if i >= 1 else None
        c1, h1, l1 = float(b["c"]), float(b["h"]), float(b["l"])
        v1 = float(b.get("v") or 0)
        a = amv3[i] if i < len(amv3) else None
        sh_i = float_at(dates8[i])
        if sh_i and sh_i > 0:
            to_val: Optional[float] = round(v1 / sh_i * 100, 2) if v1 > 0 else 0.0
        else:
            to_val = None
        out_bars.append({
            "t": b["t"],
            "o": round(float(b["o"]), 3), "h": round(h1, 3),
            "l": round(l1, 3), "c": round(c1, 3), "v": round(v1, 2),
            "yellow": None if yellow[i] is None else round(float(yellow[i]), 3),
            "white": None if white[i] is None else round(float(white[i]), 3),
            "amv": a[0] if a else None, "amvMa": a[1] if a else None, "amvWhite": a[2] if a else None,
            "chg": None if not pc else round((c1 / pc - 1) * 100, 2),
            "amp": None if not pc else round((h1 - l1) / pc * 100, 2),
            "turnover": to_val,
            "amount": _r(b.get("amount"), 2),
        })
    prev_close = closes[-2] if len(closes) >= 2 else None
    mf_out = (build_mf(ctx, code, bars, mf_lookback, records=mf_rec, refresh=refresh) if (period == "d" and bars) else None) if mf is _UNSET else mf
    out: Dict[str, Any] = {
        "version": "kline-" + KLINE_VERSION, "code": code, "period": period,
        "adj": "front", "asof": str(bars[-1]["t"])[:8] if bars else None,
        "stale": bool(stale), "source": source, "vol_unit": "股",
        "prev_close": None if prev_close is None else round(prev_close, 3),
        "boards": _boards(ctx, code) if boards is _UNSET else copy.deepcopy(boards),
        "bars": out_bars, "count": len(out_bars), "mf": mf_out,
        "indicators": {
            "yellow": [None if v is None else round(float(v), 3) for v in yellow],
            "white": [None if v is None else round(float(v), 3) for v in white],
        },
    }
    if include_paging:
        out["has_more"] = bool(has_more)
        out["next_before"] = next_before
    if include_chips_meta:
        out["chips_meta"] = _CM.build_chips_meta(ctx, code, period, bars, latest_fsh)
    return out


def build_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = KLINE_LIMIT_DEFAULT,
                before: Optional[str] = None, mf_lookback: Any = None,
                refresh: bool = False, include_mf: bool = True,
                include_chips_meta: bool = False,
                *, owner: Any = None) -> Dict[str, Any]:
    is_idx = getattr(owner, "is_index_kline_code", _IX.is_index_kline_code)
    if is_idx(ts_code):
        idx_fn = getattr(owner, "build_index_kline", None)
        if callable(idx_fn):
            return idx_fn(ctx, ts_code, period=period, limit=limit, before=before)
        return _IX.build_index_kline(ctx, ts_code, period=period, limit=limit, before=before,
                                     owner=owner, payload_fn=_kline_payload)
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_kline(
            ctx, ts_code, period=period, limit=limit, before=before,
            refresh=refresh, include_chips_meta=include_chips_meta,
            owner=owner, payload_fn=_kline_payload,
        )
    code, p, lim = _kline_validate(ctx, ts_code, period, limit, owner=owner)
    glb = _glb(ctx, code)
    period_key = KLINE_PERIODS[p]
    minute = p not in ("d", "w")
    adjust = None if minute else "qfq"
    inc_mf = include_mf is not False
    inc_cm = bool(include_chips_meta)
    mf_arg: Any = _UNSET if inc_mf else None

    before8 = str(before or "").strip()
    if before8:
        b8 = "".join(ch for ch in before8 if ch.isdigit())[:8]
        if len(b8) != 8:
            raise HTTPException(status_code=400, detail="非法 before：%r（需 YYYYMMDD）" % (before,))
        try:
            end_dt = datetime.strptime(b8, "%Y%m%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="非法 before：%r（需 YYYYMMDD）" % (before,))
        warm = YELLOW_WARMUP if p in ("d", "w") else 0
        need = lim + warm + 1
        if minute:
            span = int((need / max(1, KLINE_MINUTE_BARS_PER_DAY.get(p, 48))) * 1.6) + 10
            max_pages = BEFORE_MAX_PAGES_MINUTE
        else:
            span = int(need * (7.5 if p == "w" else 1.6)) + 30
            max_pages = BEFORE_MAX_PAGES_DAILY
        start8 = (end_dt - timedelta(days=span)).strftime("%Y%m%d")
        if _C._is_sim_replay(ctx) and p == "d":
            bars = _LD._local_daily_bars_replay(ctx, code, need, adjust=adjust, before8=b8, owner=owner) or []
            src_before = "sim:local"
        else:
            bars, _ok = _bars_before(ctx, glb, period_key, adjust, start8, b8, max_pages)
            src_before = "eltdx"
        has_more = len(bars) > lim
        yw_paged = None
        if warm and len(bars) > lim:
            full = _yellow_white(ctx, [float(b["c"]) for b in bars])
            if full is not None:
                yw_paged = (list(full[0][-lim:]), list(full[1][-lim:]))
        if has_more:
            bars = bars[-lim:]
        next_before = bars[0]["t"][:8] if bars else None
        mf_paged = int(getattr(owner, "MF_RECORDS_PAGED", MF_RECORDS_PAGED))
        return _kline_payload(ctx, code, p, bars, False, src_before,
                              has_more=has_more, next_before=next_before,
                              include_paging=True, mf_lookback=mf_lookback,
                              yw=yw_paged, mf_records=mf_paged, mf=mf_arg,
                              include_chips_meta=inc_cm,
                              refresh=refresh, owner=owner)

    q = getattr(ctx, "quotes", None)
    mf_lb = _mf_lookback(mf_lookback)
    local_on = bool(getattr(owner, "LOCAL_DAILY_ON", False))
    day_tag = _C._cache_date8(ctx) if _C._is_postclose(ctx) else ""
    sim_scope = _C._sim_scope(ctx, "stream")
    memo_key = (id(ctx), id(q), code, p, lim, mf_lb, inc_mf, inc_cm, local_on, day_tag, sim_scope)
    if not refresh:
        hit = _kline_memo_get(memo_key, ctx, q)
        if hit is not None:
            return hit
        if inc_mf and p == "d":
            base_key = (id(ctx), id(q), code, p, lim, MF_LOOKBACK_DEFAULT, False, inc_cm, local_on, day_tag, sim_scope)
            base_hit = _kline_memo_get(base_key, ctx, q)
            if base_hit is not None and base_hit.get("bars"):
                mf_rec = int(getattr(owner, "MF_RECORDS_DEFAULT", MF_RECORDS_DEFAULT))
                base_hit["mf"] = build_mf(ctx, code, base_hit["bars"], mf_lookback,
                                          records=mf_rec, refresh=False)
                _kline_memo_put(memo_key, ctx, q, base_hit)
                return base_hit

    warm = YELLOW_WARMUP if p in ("d", "w") else 0
    if p == "d":
        topup_fn = getattr(owner, "_local_daily_with_topup", None)
        local_hit = (topup_fn(ctx, code, glb, period_key, lim + warm, adjust)
                     if callable(topup_fn)
                     else _LD._local_daily_with_topup(ctx, code, glb, period_key, lim + warm, adjust, owner=owner))
        if local_hit is not None:
            lbars, lsource = local_hit
            yw_local = None
            if warm and len(lbars) > lim:
                full = _yellow_white(ctx, [float(b["c"]) for b in lbars])
                lbars = lbars[-lim:]
                if full is not None:
                    yw_local = (list(full[0][-lim:]), list(full[1][-lim:]))
            payload = _kline_payload(ctx, code, p, lbars, False, lsource,
                                     mf_lookback=mf_lookback, yw=yw_local,
                                     mf=mf_arg, include_chips_meta=inc_cm,
                                     refresh=refresh, owner=owner)
            _kline_memo_put(memo_key, ctx, q, payload)
            return payload

    if _C._is_sim_replay(ctx) and p == "w":
        daily_hit = _LD._local_daily_with_topup(ctx, code, glb, "day", (lim + warm) * 6, adjust, owner=owner)
        if daily_hit is not None:
            wbars: List[Dict[str, Any]] = []
            cur_wk: Optional[Tuple[int, int]] = None
            cur_b: Optional[Dict[str, Any]] = None
            for db in daily_hit[0]:
                t8 = str(db["t"])[:8]
                try:
                    iso = datetime(int(t8[:4]), int(t8[4:6]), int(t8[6:8])).isocalendar()
                    wk = (iso[0], iso[1])
                except ValueError:
                    continue
                if wk != cur_wk:
                    if cur_b is not None:
                        wbars.append(cur_b)
                    cur_wk, cur_b = wk, dict(db)
                else:
                    assert cur_b is not None
                    cur_b["h"] = max(float(cur_b["h"]), float(db["h"]))
                    cur_b["l"] = min(float(cur_b["l"]), float(db["l"]))
                    cur_b["c"] = db["c"]
                    cur_b["v"] = float(cur_b.get("v") or 0.0) + float(db.get("v") or 0.0)
                    if "amount" in cur_b or "amount" in db:
                        cur_b["amount"] = float(cur_b.get("amount") or 0.0) + float(db.get("amount") or 0.0)
                    cur_b["t"] = t8
            if cur_b is not None:
                wbars.append(cur_b)
            if wbars:
                yw_w = None
                if warm and len(wbars) > lim:
                    full = _yellow_white(ctx, [float(b["c"]) for b in wbars])
                    wbars = wbars[-lim:]
                    if full is not None:
                        yw_w = (list(full[0][-lim:]), list(full[1][-lim:]))
                payload = _kline_payload(ctx, code, p, wbars, False, "sim:local:1w",
                                         mf_lookback=mf_lookback, yw=yw_w,
                                         mf=mf_arg, include_chips_meta=inc_cm,
                                         refresh=refresh, owner=owner)
                _kline_memo_put(memo_key, ctx, q, payload)
                return payload

    bars = _LD._latest_bars(ctx, glb, period_key, lim + warm, adjust)
    if not bars:
        return _kline_payload(ctx, code, p, [], True, "none", mf=mf_arg,
                              include_chips_meta=inc_cm, owner=owner)
    yw = None
    if warm and len(bars) > lim:
        full = _yellow_white(ctx, [float(b["c"]) for b in bars])
        bars = bars[-lim:]
        if full is not None:
            yw = (list(full[0][-lim:]), list(full[1][-lim:]))
    payload = _kline_payload(ctx, code, p, bars, False, "eltdx",
                             mf_lookback=mf_lookback, yw=yw,
                             mf=mf_arg, include_chips_meta=inc_cm,
                             refresh=refresh, owner=owner)
    _kline_memo_put(memo_key, ctx, q, payload)
    return payload


def _bars_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_mono = time.monotonic()
    with _BARS_MEMO_LOCK:
        hit = _BARS_MEMO.get(key)
        if hit is not None:
            if now_mono < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _BARS_MEMO.pop(key, None)
    return None


def _bars_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    if not payload.get("bars"):
        return
    ttl = _KLINE_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _KLINE_TTL_INTRADAY_S
    ts_now = time.monotonic()
    snap = copy.deepcopy(payload)
    with _BARS_MEMO_LOCK:
        if key not in _BARS_MEMO and len(_BARS_MEMO) >= _BARS_MEMO_MAX:
            expired = [
                k for k, v in _BARS_MEMO.items()
                if ts_now >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _BARS_MEMO.pop(k, None)
            if len(_BARS_MEMO) >= _BARS_MEMO_MAX:
                oldest = min(_BARS_MEMO, key=lambda k: _BARS_MEMO[k][1])
                _BARS_MEMO.pop(oldest, None)
        _BARS_MEMO[key] = (ts_now + ttl, ts_now, _weak(ctx), _weak(q), snap)


def build_bars(ctx: Any, ts_code: str, limit: int, adjust: str) -> Dict[str, Any]:
    """`/api/p/kline/bars/{ts_code}`：仅已完成日线 + 黄白线。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_bars_plugin(ctx, ts_code, limit=limit, adjust=adjust)
    if adjust not in ("qfq", "raw"):
        raise HTTPException(status_code=400, detail="adjust 只支持 qfq/raw")
    limit = max(1, min(MAX_PLUGIN_LIMIT, int(limit)))
    q = getattr(ctx, "quotes", None)
    glb = q.normalize(ts_code) if q is not None else None
    postclose = _C._is_postclose(ctx)
    cache_d8 = _C._cache_date8(ctx)
    sim_scope = _C._sim_scope(ctx, "stream")
    memo_key = (id(ctx), id(q), glb or ts_code, adjust, limit, postclose, cache_d8 if postclose else "", sim_scope)
    hit_mem = _bars_memo_get(memo_key, ctx, q)
    if hit_mem is not None:
        return hit_mem
    cache_name = "bars_%s_%s_%d_%s" % (glb, adjust, limit, cache_d8) if (postclose and glb and not sim_scope) else ""
    if cache_name:
        try:
            hit_disk = ctx.cache_read(cache_name)
        except Exception:  # noqa: BLE001
            hit_disk = None
        if isinstance(hit_disk, dict) and hit_disk.get("v") == 1 and hit_disk.get("date8") == cache_d8:
            cached = hit_disk.get("payload")
            if (isinstance(cached, dict) and cached.get("bars")
                    and cached.get("last_bar_date") == cache_d8):
                _bars_memo_put(memo_key, ctx, q, cached)
                return copy.deepcopy(cached)
    bars: List[Dict[str, Any]] = []
    source_label = "eltdx"
    if _C._is_sim_replay(ctx):
        canon = _to_ts(ctx, ts_code) or ts_code
        sim_hit = _LD._local_daily_with_topup(
            ctx, canon, glb or "", "day", limit, None if adjust == "raw" else "qfq"
        )
        if sim_hit is not None:
            dec = _decimals(ts_code)
            for b in sim_hit[0]:
                bars.append({
                    "date": str(b["t"])[:8],
                    "open": _r(b.get("o"), dec),
                    "high": _r(b.get("h"), dec),
                    "low": _r(b.get("l"), dec),
                    "close": _r(b.get("c"), dec),
                    "volume": _f(b.get("v")),
                    "amount": _f(b.get("amount")),
                })
            source_label = sim_hit[1]
    if not bars and q is not None and glb:
        rows = q.daily_bars(glb, limit, adjust=None if adjust == "raw" else "qfq")
        dec = _decimals(ts_code)
        for b in rows:
            t = getattr(b, "time", None)
            bars.append({
                "date": t.strftime("%Y%m%d") if hasattr(t, "strftime") else "",
                "open": _r(getattr(b, "open", None), dec),
                "high": _r(getattr(b, "high", None), dec),
                "low": _r(getattr(b, "low", None), dec),
                "close": _r(getattr(b, "close", None), dec),
                "volume": _f(getattr(b, "volume_lots", None)) * 100.0
                          if getattr(b, "volume_lots", None) is not None else None,
                "amount": _f(getattr(b, "amount", None)),
            })
    if not bars:
        raise HTTPException(status_code=503, detail="行情源不可用，无法取 K 线: %s" % ts_code)
    if len(bars) > limit:
        bars = bars[-limit:]
    yw = _yellow_white(ctx, [b["close"] for b in bars])
    for i, b in enumerate(bars):
        if yw is not None:
            b["yellow"] = None if yw[0][i] is None else round(float(yw[0][i]), 3)
            b["white"] = round(float(yw[1][i]), 3)
        else:
            b["yellow"] = None
            b["white"] = None
    payload = {"code": ts_code, "period": "d", "adjust": adjust,
               "stale": False, "warnings": [], "bars": bars,
               "intraday": False, "source": source_label,
               "last_bar_date": bars[-1]["date"] if bars else None, "notice": PLUGIN_NOTICE}
    _bars_memo_put(memo_key, ctx, q, payload)
    if postclose and cache_name and bars and payload["last_bar_date"] == cache_d8:
        try:
            ctx.cache_write(cache_name, {"v": 1, "date8": cache_d8, "payload": payload})
        except Exception:  # noqa: BLE001
            pass
    return payload


def build_bg(ctx: Any, ts_code: str, limit: int) -> Dict[str, Any]:
    """`/api/p/kline/bg/{ts_code}`：个股四态背景带（预热 60 根）。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_bg(ctx, ts_code, limit=limit)
    lib = ctx.lib(REGIME_LIB)
    limit = max(12, min(MAX_PLUGIN_LIMIT, int(limit)))
    fetch_n = limit + 60
    q = _qs(ctx)
    glb = q.normalize(ts_code)
    if not glb:
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))
    rows = []
    for b in q.daily_bars(glb, fetch_n, adjust=None):
        t, c = getattr(b, "time", None), _f(getattr(b, "close", None))
        if hasattr(t, "strftime") and c is not None:
            rows.append({"trade_date": t.strftime("%Y%m%d"), "close": c})
    if not rows:
        raise HTTPException(status_code=404, detail="no kline for %s" % ts_code)
    rows = rows[-fetch_n:]
    dates_all = [r["trade_date"] for r in rows]
    amv: Dict[str, float] = {}
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            d0, d1 = dates_all[0], dates_all[-1]
            amv = {
                r["date"].replace("-", ""): r["amv"]
                for r in _fetch_dicts(
                    conn, "SELECT date, amv FROM stock_amv WHERE stock=? AND date>=? AND date<=?",
                    (str(ts_code).split(".")[0],
                     "%s-%s-%s" % (d0[:4], d0[4:6], d0[6:]),
                     "%s-%s-%s" % (d1[:4], d1[4:6], d1[6:])),
                )
            }
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        amv = {}
    vals_all = [amv.get(d) for d in dates_all]
    idx = [i for i, v in enumerate(vals_all) if v is not None]
    states_all: List[Optional[str]] = [None] * len(dates_all)
    if idx:
        series = lib.stock_state_series([float(vals_all[i]) for i in idx])
        for pos, i in enumerate(idx):
            states_all[i] = series[pos]
    dates, states = dates_all[-limit:], states_all[-limit:]
    return {"code": ts_code, "n": len(dates), "dates": dates, "states": states,
            "covered": sum(1 for s in states if s is not None),
            "notice": "四态由 AMV 双线制判定（amv_regime.stock_state_series）；已多取 12 根预热"}
