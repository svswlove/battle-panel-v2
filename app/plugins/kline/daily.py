# -*- coding: utf-8 -*-
"""kline 日线/周线/分钟线、AMV/MF 派生与 plugin `/bars`/`/bg` 组装模块。"""
from __future__ import annotations

import copy, inspect, threading, time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_IX = load_sibling_module(__file__, __package__ or "", "kline", "index_bars")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_CM = load_sibling_module(__file__, __package__ or "", "kline", "chips_meta")

_f, _r, _qs, _glb, _to_ts = _C._f, _C._r, _C._qs, _C._glb, _C._to_ts
_db_conn, _rows, _fetch_dicts, _decimals = _C._db_conn, _C._rows, _C._fetch_dicts, _C._decimals
_yellow_white, _is_broad_index, _bar_dict = _C._yellow_white, _C._is_broad_index, _C._bar_dict
AMV_DB, THS_DB, REGIME_LIB = _C.AMV_DB, _C.THS_DB, _C.REGIME_LIB
KLINE_VERSION, KLINE_PERIODS = _C.KLINE_VERSION, _C.KLINE_PERIODS
KLINE_LIMIT_DEFAULT, KLINE_LIMIT_MIN, KLINE_LIMIT_MAX = _C.KLINE_LIMIT_DEFAULT, _C.KLINE_LIMIT_MIN, _C.KLINE_LIMIT_MAX
BARS_PAGE, YELLOW_WARMUP = _C.BARS_PAGE, _C.YELLOW_WARMUP
BEFORE_MAX_PAGES_DAILY, BEFORE_MAX_PAGES_MINUTE = _C.BEFORE_MAX_PAGES_DAILY, _C.BEFORE_MAX_PAGES_MINUTE
KLINE_MINUTE_BARS_PER_DAY = _C.KLINE_MINUTE_BARS_PER_DAY

MAX_PLUGIN_LIMIT = 500
PLUGIN_NOTICE = "仅历史已完成日线；不含当日未收盘 bar 与 yellow/white/AMV 指标"
_UNSET: Any = object()
_MF_SKELETON = {"lookback": None, "主力资金": [], "主买": [], "占成交": [], "占流通": [], "q": [], "source": None}
MF_LOOKBACK_DEFAULT, MF_LOOKBACK_MIN, MF_LOOKBACK_MAX = 20, 1, 120
MF_RECORDS_DEFAULT, MF_RECORDS_PAGED = 700, 1400

_KLINE_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_KLINE_MEMO_LOCK, _KLINE_MEMO_MAX = threading.Lock(), 256
_KLINE_TTL_INTRADAY_S, _KLINE_TTL_POSTCLOSE_S = 5.0, 1800.0

_MF_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_MF_MEMO_LOCK, _MF_MEMO_MAX = threading.Lock(), 256
_MF_TTL_S, _MF_TTL_POSTCLOSE_S = 300.0, 1800.0

_BARS_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_BARS_MEMO_LOCK, _BARS_MEMO_MAX = threading.Lock(), 128

_PANEL_AUX_MEMO: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_PANEL_AUX_TTL_S = 60.0

_memo_get, _memo_put = _C._ttl_get, _C._ttl_put

def _kline_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    return _memo_get(_KLINE_MEMO, _KLINE_MEMO_LOCK, key, ctx, q)

def _kline_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    if not payload.get("stale") and payload.get("bars"):
        ttl = _KLINE_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _KLINE_TTL_INTRADAY_S
        _memo_put(_KLINE_MEMO, _KLINE_MEMO_LOCK, _KLINE_MEMO_MAX, key, ctx, q, payload, ttl)

def _mf_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    return _memo_get(_MF_MEMO, _MF_MEMO_LOCK, key, ctx, q)

def _mf_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, res: Dict[str, Any]) -> None:
    if not str(res.get("source") or "").startswith("unavailable"):
        ttl = _MF_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _MF_TTL_S
        _memo_put(_MF_MEMO, _MF_MEMO_LOCK, _MF_MEMO_MAX, key, ctx, q, res, ttl)

def _bars_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    return _memo_get(_BARS_MEMO, _BARS_MEMO_LOCK, key, ctx, q)

def _bars_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    if payload.get("bars"):
        ttl = _KLINE_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _KLINE_TTL_INTRADAY_S
        _memo_put(_BARS_MEMO, _BARS_MEMO_LOCK, _BARS_MEMO_MAX, key, ctx, q, payload, ttl)

def _mf_skeleton(lookback: int = MF_LOOKBACK_DEFAULT, source: str = "unavailable") -> Dict[str, Any]:
    out = copy.deepcopy(_MF_SKELETON)
    out.update(lookback=lookback, source=source)
    return out

def _mf_lookback(raw: Any) -> int:
    try:
        return max(MF_LOOKBACK_MIN, min(MF_LOOKBACK_MAX, int(raw)))
    except (TypeError, ValueError):
        return MF_LOOKBACK_DEFAULT

def build_mf(ctx: Any, code: str, bars: List[Dict[str, Any]], lookback: Any = None,
             records: int = MF_RECORDS_DEFAULT, *, refresh: bool = False) -> Dict[str, Any]:
    lb = _mf_lookback(lookback)
    if not bars:
        return _mf_skeleton(lb, "unavailable(无日线)")
    dates8 = [str(b["t"])[:8] for b in bars]
    q = getattr(ctx, "quotes", None)
    mf_key = (id(ctx), id(q), code, lb, int(records), dates8[0], dates8[-1], len(dates8), _C._sim_scope(ctx, "daily"))
    if not refresh and (hit := _mf_memo_get(mf_key, ctx, q)) is not None:
        return hit
    try:
        lib = ctx.lib("l2_mf")
    except Exception as exc:  # noqa: BLE001
        return _mf_skeleton(lb, "unavailable(口径库不可用: %s)" % type(exc).__name__)
    kwargs: Dict[str, Any] = {"lookback": lb, "records": records}
    try:
        sig = inspect.signature(lib.build_mf)
        sig_params = sig.parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
    except (TypeError, ValueError):
        sig_params, has_varkw = {}, False
    ff_fn = getattr(q, "free_float", None)
    if callable(ff_fn) and ("shares_fn" in sig_params or has_varkw):
        norm_fn = getattr(q, "normalize", None)
        kwargs["shares_fn"] = lambda ts: ff_fn(g) if (g := (norm_fn(ts) if callable(norm_fn) else ts)) else None
    if _C._is_postclose(ctx) and ("expected8" in sig_params or has_varkw):
        kwargs["expected8"] = _C._cache_date8(ctx)
    try:
        out = lib.build_mf(code, dates8, None, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _mf_skeleton(lb, "unavailable(取数失败: %s)" % type(exc).__name__)
    if not isinstance(out, dict):
        return _mf_skeleton(lb, "unavailable(口径库返回非法)")
    res = _mf_skeleton(_mf_lookback(out.get("lookback", lb)))
    for k in ("主力资金", "主买", "占成交", "占流通", "q"):
        col = out.get(k)
        res[k] = list(col)[:len(dates8)] if isinstance(col, (list, tuple)) else []
    src = str(out.get("source") or "none")
    res["source"] = "unavailable(l2无覆盖)" if src == "none" else src
    _mf_memo_put(mf_key, ctx, q, res)
    return res

def _bars_before(ctx: Any, glb: str, period: str, adjust: Optional[str],
                 start8: str, end8_excl: str, max_pages: int) -> Tuple[List[Dict[str, Any]], bool]:
    minute, got, ok, off = period not in ("day", "week"), [], False, 0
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
    uniq: Dict[str, Dict[str, Any]] = {}
    for b in sorted((b for b in got if start8 <= b["t"][:8] < end8_excl), key=lambda b: b["t"]):
        uniq.setdefault(b["t"], b)
    return [uniq[t] for t in sorted(uniq)], ok

def _d8_dash(x: str) -> str:
    s = str(x)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else s

def _amv_map(ctx: Any, ts_code: str, dates8: List[str]) -> Dict[str, float]:
    if not dates8:
        return {}
    full = str(ts_code)
    lo, hi = _d8_dash(min(dates8)), _d8_dash(max(dates8))
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            if "." in full:
                rows = _rows(conn, "SELECT date, amv FROM sector_daily WHERE level='INDEX' AND code=? AND date>=? AND date<=?", (full, lo, hi))
                if m := {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}:
                    return m
            rows = _rows(conn, "SELECT date, amv FROM stock_amv WHERE stock=? AND date>=? AND date<=?", (full.split(".")[0], lo, hi))
    except Exception:  # noqa: BLE001
        return {}
    return {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}

def _amv_series_out(ctx: Any, bars: List[Dict[str, Any]], amv_map: Dict[str, float]) -> List[Optional[Tuple[Any, Any, Any]]]:
    if not amv_map:
        return [None] * len(bars)
    ser: List[Optional[float]] = [(v / 1e8) if (v := amv_map.get(str(b["t"])[:8])) is not None else None for b in bars]
    ma = [round(sum(w) / 10.0, 2) if len(w := [x for x in ser[max(0, i - 9):i + 1] if x is not None]) == 10 else None for i in range(len(ser))]
    idx = [i for i, x in enumerate(ser) if x is not None]
    white: List[Optional[float]] = [None] * len(ser)
    if idx and (yw := _yellow_white(ctx, [ser[i] for i in idx])) is not None:  # type: ignore[list-item]
        for k, i in enumerate(idx):
            white[i] = None if yw[1][k] is None else round(float(yw[1][k]), 2)
    return [(None if ser[i] is None else round(ser[i], 2), ma[i], white[i]) for i in range(len(ser))]

def _panel_doc_cached(ctx: Any, key: str) -> Dict[str, Any]:
    if _C._is_sim_replay(ctx) or not callable(getter := getattr(ctx, "panel_json", None)):
        return {}
    now_m = time.monotonic()
    hit = _PANEL_AUX_MEMO.get(key)
    if hit and (now_m - hit[0]) < _PANEL_AUX_TTL_S:
        return hit[1]
    try:
        doc = getter(key)
        out = doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        out = {}
    _PANEL_AUX_MEMO[key] = (now_m, out)
    return out

def _boards(ctx: Any, ts_code: str) -> Dict[str, Any]:
    empty = {k: [] for k in ("industry", "concepts", "industry_detail", "concept_detail", "industry3", "industry3_detail")}
    full = str(ts_code).strip().upper()
    code6 = full.split(".")[0]
    if _is_broad_index(ctx, full):
        return empty
    try:
        with _db_conn(ctx, THS_DB) as conn:
            q_ind = "SELECT b.name, b.code FROM board_member m JOIN board b ON b.code=m.board_code WHERE m.stock=? AND b.sw_level=? ORDER BY b.name"
            ind, ind3 = _rows(conn, q_ind, (code6, 2)), _rows(conn, q_ind, (code6, 3))
            cc = _rows(conn, "SELECT c.name, c.code FROM concept_member m JOIN concept c ON c.code=m.concept_code WHERE m.stock=? ORDER BY c.name", (code6,))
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
        ss = (_panel_doc_cached(ctx, "amv_mainline_latest").get("stock_summary") or {}).get(code6)
        if isinstance(ss, dict) and isinstance(ss.get("true_cluster"), dict):
            res["true_cluster"] = ss["true_cluster"]
        rb = (_panel_doc_cached(ctx, "risk_badges_latest").get("by_code") or {}).get(code6)
        if isinstance(rb, dict) and rb:
            res["risk_badge"] = rb
    return res

def _float_shares(ctx: Any, ts_code: str) -> Optional[float]:
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            rows = _rows(conn, "SELECT sh FROM stock_state WHERE stock=? ORDER BY date DESC LIMIT 1", (str(ts_code).split(".")[0],))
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
    try:
        lim = max(int(getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN)), min(int(getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX)), int(limit)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))
    return code, p, lim

def _trim_with_yw(ctx: Any, bars: List[Dict[str, Any]], lim: int, warm: int) -> Tuple[List[Dict[str, Any]], Any]:
    yw = None
    if warm and len(bars) > lim:
        full = _yellow_white(ctx, [float(b["c"]) for b in bars])
        if full is not None:
            yw = (list(full[0][-lim:]), list(full[1][-lim:]))
    return (bars[-lim:] if len(bars) > lim else bars), yw

def _rollup_weekly(daily_bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    wbars: List[Dict[str, Any]] = []
    cur_wk: Optional[Tuple[int, int]] = None
    cur_b: Optional[Dict[str, Any]] = None
    for db in daily_bars:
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
    return wbars

def _kline_payload(ctx: Any, code: str, period: str, bars: List[Dict[str, Any]],
                   stale: bool, source: str, *, has_more: bool = False,
                   next_before: Optional[str] = None, include_paging: bool = False,
                   mf_lookback: Any = None, yw: Any = None, mf_records: Optional[int] = None,
                   boards: Any = _UNSET, amv_map: Any = _UNSET, float_sh: Any = _UNSET,
                   mf: Any = _UNSET, include_chips_meta: bool = False,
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
        amv_map = getattr(owner, "_amv_map", _amv_map)(ctx, code, dates8)
    amv3 = getattr(owner, "_amv_series_out", _amv_series_out)(ctx, bars, amv_map or {}) if period == "d" else [None] * len(bars)
    float_at, latest_fsh = _CM.float_shares_timeline(ctx, code) if float_sh is _UNSET else ((lambda _d, _v=float_sh: _v), float_sh)

    out_bars: List[Dict[str, Any]] = []
    for i, b in enumerate(bars):
        pc = closes[i - 1] if i >= 1 else None
        c1, h1, l1, v1 = float(b["c"]), float(b["h"]), float(b["l"]), float(b.get("v") or 0)
        a, sh_i = (amv3[i] if i < len(amv3) else None), float_at(dates8[i])
        out_bars.append({
            "t": b["t"], "o": round(float(b["o"]), 3), "h": round(h1, 3), "l": round(l1, 3),
            "c": round(c1, 3), "v": round(v1, 2),
            "yellow": None if yellow[i] is None else round(float(yellow[i]), 3),
            "white": None if white[i] is None else round(float(white[i]), 3),
            "amv": a[0] if a else None, "amvMa": a[1] if a else None, "amvWhite": a[2] if a else None,
            "chg": None if not pc else round((c1 / pc - 1) * 100, 2),
            "amp": None if not pc else round((h1 - l1) / pc * 100, 2),
            "turnover": (round(v1 / sh_i * 100, 2) if v1 > 0 else 0.0) if (sh_i and sh_i > 0) else None,
            "amount": _r(b.get("amount"), 2),
        })
    prev_close = closes[-2] if len(closes) >= 2 else None
    mf_out = (build_mf(ctx, code, bars, mf_lookback, records=mf_rec, refresh=refresh) if (period == "d" and bars) else None) if mf is _UNSET else mf
    out: Dict[str, Any] = {
        "version": "kline-" + KLINE_VERSION, "code": code, "period": period, "adj": "front",
        "asof": str(bars[-1]["t"])[:8] if bars else None, "stale": bool(stale), "source": source,
        "vol_unit": "股", "prev_close": None if prev_close is None else round(prev_close, 3),
        "boards": _boards(ctx, code) if boards is _UNSET else copy.deepcopy(boards),
        "bars": out_bars, "count": len(out_bars), "mf": mf_out,
        "indicators": {
            "yellow": [None if v is None else round(float(v), 3) for v in yellow],
            "white": [None if v is None else round(float(v), 3) for v in white],
        },
    }
    if include_paging:
        out.update(has_more=bool(has_more), next_before=next_before)
    if include_chips_meta:
        out["chips_meta"] = _CM.build_chips_meta(ctx, code, period, bars, latest_fsh)
    return out

def build_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = KLINE_LIMIT_DEFAULT,
                before: Optional[str] = None, mf_lookback: Any = None, refresh: bool = False,
                include_mf: bool = True, include_chips_meta: bool = False, *, owner: Any = None) -> Dict[str, Any]:
    if getattr(owner, "is_index_kline_code", _IX.is_index_kline_code)(ts_code):
        idx_fn = getattr(owner, "build_index_kline", None)
        if callable(idx_fn):
            return idx_fn(ctx, ts_code, period=period, limit=limit, before=before)
        return _IX.build_index_kline(ctx, ts_code, period=period, limit=limit, before=before, owner=owner, payload_fn=_kline_payload)
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_kline(ctx, ts_code, period=period, limit=limit, before=before, refresh=refresh, include_chips_meta=include_chips_meta, owner=owner, payload_fn=_kline_payload)

    code, p, lim = _kline_validate(ctx, ts_code, period, limit, owner=owner)
    glb, period_key, minute = _glb(ctx, code), KLINE_PERIODS[p], p not in ("d", "w")
    adjust, inc_mf, inc_cm = (None if minute else "qfq"), (include_mf is not False), bool(include_chips_meta)
    mf_arg: Any = _UNSET if inc_mf else None
    warm = YELLOW_WARMUP if p in ("d", "w") else 0

    if str(before or "").strip():
        b8 = "".join(ch for ch in str(before) if ch.isdigit())[:8]
        try:
            end_dt = datetime.strptime(b8, "%Y%m%d") if len(b8) == 8 else None
        except ValueError:
            end_dt = None
        if end_dt is None:
            raise HTTPException(status_code=400, detail="非法 before：%r（需 YYYYMMDD）" % (before,))
        need = lim + warm + 1
        span = (int((need / max(1, KLINE_MINUTE_BARS_PER_DAY.get(p, 48))) * 1.6) + 10) if minute else (int(need * (7.5 if p == "w" else 1.6)) + 30)
        start8 = (end_dt - timedelta(days=span)).strftime("%Y%m%d")
        if _C._is_sim_replay(ctx) and p == "d":
            bars, src_before = _LD._local_daily_bars_replay(ctx, code, need, adjust=adjust, before8=b8, owner=owner) or [], "sim:local"
        else:
            bars, _ = _bars_before(ctx, glb, period_key, adjust, start8, b8, BEFORE_MAX_PAGES_MINUTE if minute else BEFORE_MAX_PAGES_DAILY)
            src_before = "eltdx"
        has_more = len(bars) > lim
        bars, yw_paged = _trim_with_yw(ctx, bars, lim, warm)
        return _kline_payload(
            ctx, code, p, bars, False, src_before, has_more=has_more,
            next_before=bars[0]["t"][:8] if bars else None, include_paging=True,
            mf_lookback=mf_lookback, yw=yw_paged, mf_records=int(getattr(owner, "MF_RECORDS_PAGED", MF_RECORDS_PAGED)),
            mf=mf_arg, include_chips_meta=inc_cm, refresh=refresh, owner=owner,
        )

    q, mf_lb, local_on = getattr(ctx, "quotes", None), _mf_lookback(mf_lookback), bool(getattr(owner, "LOCAL_DAILY_ON", False))
    day_tag, sim_scope = (_C._cache_date8(ctx) if _C._is_postclose(ctx) else ""), _C._sim_scope(ctx, "stream")
    memo_key = (id(ctx), id(q), code, p, lim, mf_lb, inc_mf, inc_cm, local_on, day_tag, sim_scope)
    if not refresh:
        if (hit := _kline_memo_get(memo_key, ctx, q)) is not None:
            return hit
        if inc_mf and p == "d":
            base_hit = _kline_memo_get((id(ctx), id(q), code, p, lim, MF_LOOKBACK_DEFAULT, False, inc_cm, local_on, day_tag, sim_scope), ctx, q)
            if base_hit is not None and base_hit.get("bars"):
                base_hit["mf"] = build_mf(ctx, code, base_hit["bars"], mf_lookback, records=int(getattr(owner, "MF_RECORDS_DEFAULT", MF_RECORDS_DEFAULT)), refresh=False)
                _kline_memo_put(memo_key, ctx, q, base_hit)
                return base_hit

    def _finish(bars_in: List[Dict[str, Any]], src: str) -> Dict[str, Any]:
        trimmed, yw_out = _trim_with_yw(ctx, bars_in, lim, warm)
        payload = _kline_payload(ctx, code, p, trimmed, False, src, mf_lookback=mf_lookback, yw=yw_out, mf=mf_arg, include_chips_meta=inc_cm, refresh=refresh, owner=owner)
        _kline_memo_put(memo_key, ctx, q, payload)
        return payload

    if p == "d":
        topup_fn = getattr(owner, "_local_daily_with_topup", None)
        local_hit = topup_fn(ctx, code, glb, period_key, lim + warm, adjust) if callable(topup_fn) else _LD._local_daily_with_topup(ctx, code, glb, period_key, lim + warm, adjust, owner=owner)
        if local_hit is not None:
            return _finish(local_hit[0], local_hit[1])

    if _C._is_sim_replay(ctx) and p == "w":
        daily_hit = _LD._local_daily_with_topup(ctx, code, glb, "day", (lim + warm) * 6, adjust, owner=owner)
        if daily_hit is not None and (wbars := _rollup_weekly(daily_hit[0])):
            return _finish(wbars, "sim:local:1w")

    bars = _LD._latest_bars(ctx, glb, period_key, lim + warm, adjust)
    if not bars:
        return _kline_payload(ctx, code, p, [], True, "none", mf=mf_arg, include_chips_meta=inc_cm, owner=owner)
    return _finish(bars, "eltdx")

def build_bars(ctx: Any, ts_code: str, limit: int, adjust: str) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_bars_plugin(ctx, ts_code, limit=limit, adjust=adjust)
    if adjust not in ("qfq", "raw"):
        raise HTTPException(status_code=400, detail="adjust 只支持 qfq/raw")
    limit = max(1, min(MAX_PLUGIN_LIMIT, int(limit)))
    q = getattr(ctx, "quotes", None)
    glb = q.normalize(ts_code) if q is not None else None
    postclose, cache_d8, sim_scope = _C._is_postclose(ctx), _C._cache_date8(ctx), _C._sim_scope(ctx, "stream")
    memo_key = (id(ctx), id(q), glb or ts_code, adjust, limit, postclose, cache_d8 if postclose else "", sim_scope)
    if (hit_mem := _bars_memo_get(memo_key, ctx, q)) is not None:
        return hit_mem
    cache_name = "bars_%s_%s_%d_%s" % (glb, adjust, limit, cache_d8) if (postclose and glb and not sim_scope) else ""
    if cache_name:
        try:
            hit_disk = ctx.cache_read(cache_name)
        except Exception:  # noqa: BLE001
            hit_disk = None
        if isinstance(hit_disk, dict) and hit_disk.get("v") == 1 and hit_disk.get("date8") == cache_d8:
            cached = hit_disk.get("payload")
            if isinstance(cached, dict) and cached.get("bars") and cached.get("last_bar_date") == cache_d8:
                _bars_memo_put(memo_key, ctx, q, cached)
                return copy.deepcopy(cached)

    bars: List[Dict[str, Any]] = []
    source_label, dec = "eltdx", _decimals(ts_code)
    if _C._is_sim_replay(ctx):
        sim_hit = _LD._local_daily_with_topup(ctx, _to_ts(ctx, ts_code) or ts_code, glb or "", "day", limit, None if adjust == "raw" else "qfq")
        if sim_hit is not None:
            bars = [{"date": str(b["t"])[:8], "open": _r(b.get("o"), dec), "high": _r(b.get("h"), dec), "low": _r(b.get("l"), dec), "close": _r(b.get("c"), dec), "volume": _f(b.get("v")), "amount": _f(b.get("amount"))} for b in sim_hit[0]]
            source_label = sim_hit[1]
    if not bars and q is not None and glb:
        for b in q.daily_bars(glb, limit, adjust=None if adjust == "raw" else "qfq"):
            t = getattr(b, "time", None)
            vl = getattr(b, "volume_lots", None)
            bars.append({
                "date": t.strftime("%Y%m%d") if hasattr(t, "strftime") else "",
                "open": _r(getattr(b, "open", None), dec), "high": _r(getattr(b, "high", None), dec),
                "low": _r(getattr(b, "low", None), dec), "close": _r(getattr(b, "close", None), dec),
                "volume": _f(vl) * 100.0 if vl is not None else None, "amount": _f(getattr(b, "amount", None)),
            })
    if not bars:
        raise HTTPException(status_code=503, detail="行情源不可用，无法取 K 线: %s" % ts_code)
    bars = bars[-limit:]
    yw = _yellow_white(ctx, [b["close"] for b in bars])
    for i, b in enumerate(bars):
        b["yellow"] = None if (yw is None or yw[0][i] is None) else round(float(yw[0][i]), 3)
        b["white"] = None if yw is None else round(float(yw[1][i]), 3)
    payload = {
        "code": ts_code, "period": "d", "adjust": adjust, "stale": False, "warnings": [],
        "bars": bars, "intraday": False, "source": source_label,
        "last_bar_date": bars[-1]["date"] if bars else None, "notice": PLUGIN_NOTICE,
    }
    _bars_memo_put(memo_key, ctx, q, payload)
    if postclose and cache_name and bars and payload["last_bar_date"] == cache_d8:
        try:
            ctx.cache_write(cache_name, {"v": 1, "date8": cache_d8, "payload": payload})
        except Exception:  # noqa: BLE001
            pass
    return payload

def build_bg(ctx: Any, ts_code: str, limit: int) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_bg(ctx, ts_code, limit=limit)
    lib = ctx.lib(REGIME_LIB)
    limit = max(12, min(MAX_PLUGIN_LIMIT, int(limit)))
    fetch_n, q = limit + 60, _qs(ctx)
    glb = q.normalize(ts_code)
    if not glb:
        raise HTTPException(status_code=400, detail="非法 ts_code: %r" % (ts_code,))
    rows = [{"trade_date": t.strftime("%Y%m%d"), "close": c} for b in q.daily_bars(glb, fetch_n, adjust=None) if hasattr(t := getattr(b, "time", None), "strftime") and (c := _f(getattr(b, "close", None))) is not None]
    if not rows:
        raise HTTPException(status_code=404, detail="no kline for %s" % ts_code)
    dates_all = [r["trade_date"] for r in rows[-fetch_n:]]
    amv: Dict[str, float] = {}
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            amv = {
                r["date"].replace("-", ""): r["amv"]
                for r in _fetch_dicts(conn, "SELECT date, amv FROM stock_amv WHERE stock=? AND date>=? AND date<=?", (str(ts_code).split(".")[0], _d8_dash(dates_all[0]), _d8_dash(dates_all[-1])))
            }
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        pass
    vals_all = [amv.get(d) for d in dates_all]
    idx = [i for i, v in enumerate(vals_all) if v is not None]
    states_all: List[Optional[str]] = [None] * len(dates_all)
    if idx:
        series = lib.stock_state_series([float(vals_all[i]) for i in idx])
        for pos, i in enumerate(idx):
            states_all[i] = series[pos]
    dates, states = dates_all[-limit:], states_all[-limit:]
    return {
        "code": ts_code, "n": len(dates), "dates": dates, "states": states,
        "covered": sum(1 for s in states if s is not None),
        "notice": "四态由 AMV 双线制判定（amv_regime.stock_state_series）；已多取 12 根预热",
    }
