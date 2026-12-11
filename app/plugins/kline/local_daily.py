# -*- coding: utf-8 -*-
"""kline 本地日线（track_pool.db）读取与因子健康门禁模块。"""
from __future__ import annotations

import threading
import time
import weakref
from typing import Any, Dict, List, Optional, Tuple

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_f = _C._f
_qs = _C._qs
_db_conn = _C._db_conn
_rows = _C._rows
_bar_dict = _C._bar_dict
LOCAL_DAILY_DB = _C.LOCAL_DAILY_DB
BARS_PAGE = _C.BARS_PAGE

FACTOR_HEALTH_BAD_STATUS = ("known_diff", "mismatch")
FACTOR_HEALTH_UNEXPLAINED_MAX = 5
_INDEX_PREFIXES = {"SH": ("000", "880", "999"), "SZ": ("399",)}
_FUND_PREFIXES = {"SH": ("5",), "SZ": ("15", "16", "18")}
LOCAL_MAX_LAG_BARS = 3

_FACTOR_BAD_MEMO: Dict[Tuple[int, str], Tuple[float, Any, frozenset]] = {}
_FACTOR_BAD_MEMO_LOCK = threading.Lock()
_FACTOR_BAD_MEMO_MAX = 16
_FACTOR_BAD_MEMO_TTL_S = 60.0


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _fetch_page(ctx: Any, glb: str, period: str, start: int, count: int,
                adjust: Optional[str]) -> Optional[List[Any]]:
    q = _qs(ctx)
    kwargs: Dict[str, Any] = {"period": period, "start": max(0, int(start)),
                              "count": max(1, min(BARS_PAGE, int(count)))}
    if adjust:
        kwargs["adjust"] = adjust
    res = q.call("bars.get", glb, **kwargs)
    if res is None:
        return None
    return list(getattr(res, "bars", None) or getattr(res, "items", None) or [])


def _latest_bars(ctx: Any, glb: str, period: str, want: int,
                 adjust: Optional[str]) -> List[Dict[str, Any]]:
    minute = period not in ("day", "week")
    items = _fetch_page(ctx, glb, period, 0, want, adjust)
    if items is None:
        return []
    bars = [b for b in (_bar_dict(it, minute) for it in items) if b is not None]
    bars.sort(key=lambda b: b["t"])
    return bars[-want:] if want and len(bars) > want else bars


def _expected_data_date8(ctx: Any) -> Optional[str]:
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
    if not callable(fn):
        return None
    try:
        v = str(fn())
    except Exception:  # noqa: BLE001
        return None
    return v if len(v) == 8 and v.isdigit() else None


def _is_index_like(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    return body.startswith(_INDEX_PREFIXES.get(sfx.upper(), ()))


def _is_fund_like(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    return body.startswith(_FUND_PREFIXES.get(sfx.upper(), ()))


def _local_eligible(ts_code: str, *, owner: Any = None) -> bool:
    idx_fn = getattr(owner, "_is_index_like", _is_index_like)
    return not (idx_fn(ts_code) or _is_fund_like(ts_code))


def _factor_health_bad(ctx: Any, *, owner: Any = None) -> set:
    db_name = str(getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB))
    key = (id(ctx), db_name)
    now_mono = time.monotonic()
    with _FACTOR_BAD_MEMO_LOCK:
        hit = _FACTOR_BAD_MEMO.get(key)
        if hit is not None:
            if (now_mono - hit[0]) < _FACTOR_BAD_MEMO_TTL_S and _same_obj(hit[1], ctx):
                return set(hit[2])
            _FACTOR_BAD_MEMO.pop(key, None)
    try:
        with _db_conn(ctx, db_name) as conn:
            rows = _rows(conn, "SELECT ts_code FROM factor_health WHERE status IN (?,?)",
                         FACTOR_HEALTH_BAD_STATUS)
    except Exception:  # noqa: BLE001
        return set()
    bad = frozenset(str(r[0]) for r in rows)
    ts_now = time.monotonic()
    with _FACTOR_BAD_MEMO_LOCK:
        if key not in _FACTOR_BAD_MEMO and len(_FACTOR_BAD_MEMO) >= _FACTOR_BAD_MEMO_MAX:
            expired = [
                k for k, v in _FACTOR_BAD_MEMO.items()
                if (ts_now - v[0]) >= _FACTOR_BAD_MEMO_TTL_S or (v[1] is not None and v[1]() is None)
            ]
            for k in expired:
                _FACTOR_BAD_MEMO.pop(k, None)
            if len(_FACTOR_BAD_MEMO) >= _FACTOR_BAD_MEMO_MAX:
                oldest = min(_FACTOR_BAD_MEMO, key=lambda k: _FACTOR_BAD_MEMO[k][0])
                _FACTOR_BAD_MEMO.pop(oldest, None)
        _FACTOR_BAD_MEMO[key] = (ts_now, _weak(ctx), bad)
    return set(bad)


def _local_daily_bars(ctx: Any, code: str, want: int, *, owner: Any = None) -> Optional[List[Dict[str, Any]]]:
    if not getattr(owner, "LOCAL_DAILY_ON", False):
        return None
    elig_fn = getattr(owner, "_local_eligible", None)
    if not (elig_fn(code) if callable(elig_fn) else _local_eligible(code, owner=owner)):
        return None
    bad_fn = getattr(owner, "_factor_health_bad", None)
    bad = bad_fn(ctx) if callable(bad_fn) else _factor_health_bad(ctx, owner=owner)
    if code in bad:
        return None
    db_name = getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB)
    sql = (
        "SELECT k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount,"
        " f.qfq_scale, f.qfq_offset FROM kline k"
        " LEFT JOIN factor f ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date"
        " WHERE k.ts_code = ? ORDER BY k.trade_date DESC LIMIT ?"
    )
    try:
        with _db_conn(ctx, db_name) as conn:
            rows = _rows(conn, sql, (code, max(1, int(want))))
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None

    def _adj(v: Any, scale: Any, off: Any) -> Optional[float]:
        f = _f(v)
        if f is None:
            return None
        s, b = _f(scale), _f(off)
        return round(f * (1.0 if s is None else s) + (0.0 if b is None else b), 3)

    out: List[Dict[str, Any]] = []
    for d, o, h, l, c, vol, amount, scale, off in reversed(rows):
        o2, h2, l2, c2 = _adj(o, scale, off), _adj(h, scale, off), _adj(l, scale, off), _adj(c, scale, off)
        if None in (o2, h2, l2, c2):
            continue
        bar: Dict[str, Any] = {"t": str(d), "o": o2, "h": h2, "l": l2, "c": c2, "v": float(vol or 0.0)}
        a = _f(amount)
        if a is not None:
            bar["amount"] = a
        out.append(bar)
    return out or None


def build_factor_health(ctx: Any, *, owner: Any = None) -> Dict[str, Any]:
    local_on = bool(getattr(owner, "LOCAL_DAILY_ON", False))
    db_name = getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB)
    max_unexp = int(getattr(owner, "FACTOR_HEALTH_UNEXPLAINED_MAX", FACTOR_HEALTH_UNEXPLAINED_MAX))
    mode = "LOCAL" if local_on else "ELTDX"
    try:
        with _db_conn(ctx, db_name) as conn:
            rows = _rows(conn, "SELECT ts_code, status, anchor_date, local_close, remote_close, "
                               "diff, checked_at, detail FROM factor_health")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "mode": mode, "lamp": "unknown",
                "detail": f"factor_health 不可读: {exc}", "total": 0, "by_status": {},
                "unexplained": [], "unexplained_count": 0, "healed": 0, "checked_at": ""}

    by_status: Dict[str, int] = {}
    unexplained: List[Dict[str, Any]] = []
    healed = 0
    checked = ""
    for ts, st, anchor, lc, rc, diff, ck, _detail in rows:
        st = str(st or "")
        by_status[st] = by_status.get(st, 0) + 1
        checked = max(checked, str(ck or ""))
        if st in FACTOR_HEALTH_BAD_STATUS:
            unexplained.append({"ts_code": ts, "status": st, "anchor": anchor,
                                "local": lc, "remote": rc, "diff": diff})
        elif st == "auto_healed":
            healed += 1
    n_bad = len(unexplained)
    if not rows:
        lamp = "unknown"
    elif by_status.get("mismatch", 0) > 0 or n_bad > max_unexp:
        lamp = "red"
    elif n_bad > 0:
        lamp = "yellow"
    else:
        lamp = "green"
    return {"ok": True, "mode": mode, "lamp": lamp, "total": len(rows), "by_status": by_status,
            "healed": healed, "unexplained_count": n_bad,
            "unexplained": unexplained[:30], "checked_at": checked}


def _local_daily_with_topup(ctx: Any, code: str, glb: str, period_key: str,
                            want: int, adjust: Optional[str],
                            *, owner: Any = None) -> Optional[Tuple[List[Dict[str, Any]], str]]:
    fn = getattr(owner, "_local_daily_bars", None)
    local = fn(ctx, code, want) if callable(fn) else _local_daily_bars(ctx, code, want, owner=owner)
    if not local:
        return None
    source = "local"
    expected = _expected_data_date8(ctx)
    last8 = str(local[-1]["t"])[:8]
    if expected and last8 < expected:
        top = _latest_bars(ctx, glb, period_key, LOCAL_MAX_LAG_BARS + 3, adjust)
        if top:
            top_dates = [str(b["t"])[:8] for b in top]
            if len(top_dates) > LOCAL_MAX_LAG_BARS and last8 < top_dates[-(LOCAL_MAX_LAG_BARS + 1)]:
                return None
            have = {str(b["t"])[:8] for b in local}
            extra = [b for b in top if str(b["t"])[:8] > last8 and str(b["t"])[:8] not in have]
            if extra:
                local = local + extra
                source = "local+eltdx"
    return local[-want:] if len(local) > want else local, source
