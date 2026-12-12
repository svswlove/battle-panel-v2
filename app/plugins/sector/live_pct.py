# -*- coding: utf-8 -*-
"""sector 插件实时/收盘定格真实涨跌叠加助手（纯只读，零直连 DB/行情源）。

严格遵守数据完整性红线：
  - 绝不覆写 `amv_pct`（活跃市值资金量环比）；仅用于真实价格涨跌（`real_pct` / `px_pct` / `pct`）。
  - 全部通过 `ctx.quotes` / `ctx.panel_json` / `ctx.db_read` / `ctx.trade_clock` 与
    `app.shared.live_overlay` 获取统一行情，0 额外 eltdx 扇出。
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import threading
import time
import weakref
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.shared.live_overlay import (
    aggregate_board_pct,
    build_quote_index,
    get_live_snapshot,
    load_l2_track_live_pct,
    lookup_quote,
    should_overlay,
)
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")

_LIVE_LOCK = threading.Lock()
# 按 (db_path, mtime_ns, size) 缓存 ths_board.db 的 board -> [stock, ...] 映射，首次读后 O(1)
_MEMBERS_CACHE: Dict[str, Any] = {"key": None, "data": {}}
# sh880008 日线短 TTL 缓存，避免 /rank & /series 重复打 eltdx
_DAILY_BARS_CACHE: Dict[tuple, Tuple[float, List[Any], bool, Any]] = {}
_DAILY_BARS_TTL_INTRADAY = 60.0
_DAILY_BARS_TTL_FROZEN = 12 * 3600.0


def clear_caches() -> None:
    """清空进程内缓存（供单元测试隔离用）。"""
    with _LIVE_LOCK:
        _MEMBERS_CACHE["key"] = None
        _MEMBERS_CACHE["data"] = {}
        _DAILY_BARS_CACHE.clear()


def norm_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return None
    return d8


def fmt_date_dash(d8: Optional[str]) -> Optional[str]:
    if not d8 or len(d8) != 8 or not d8.isdigit():
        return None
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"


def quote_pct(rec: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(rec, dict):
        return None
    val = as_float(rec.get("pct"))
    if val is not None:
        return val
    return as_float(rec.get("change_pct"))


def live_indices_safe(ctx: Any, *, allow_fetch: bool = True, wait_s: float = 1.0) -> Dict[str, Dict[str, Any]]:
    try:
        q = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        q = None
    fn = getattr(q, "live_indices", None) if q is not None else None
    if not callable(fn):
        return {}
    try:
        res = fn(allow_fetch=allow_fetch, wait_s=wait_s)
    except TypeError:
        try:
            res = fn()
        except Exception:  # noqa: BLE001
            return {}
    except Exception:  # noqa: BLE001
        return {}
    return res if isinstance(res, dict) else {}


def _snap_date8(snap: Dict[str, Any], idx_quotes: Dict[str, Dict[str, Any]]) -> Optional[str]:
    for cand in (snap.get("trade_date"), snap.get("asof")):
        d8 = norm_date8(cand)
        if d8:
            return d8
    for rec in (idx_quotes or {}).values():
        if not isinstance(rec, dict):
            continue
        for cand in (rec.get("trade_date"), rec.get("asof")):
            d8 = norm_date8(cand)
            if d8:
                return d8
    return None


def _snap_asof(snap: Dict[str, Any], idx_quotes: Dict[str, Dict[str, Any]]) -> Optional[str]:
    asof = snap.get("asof")
    if asof:
        return str(asof)
    for rec in (idx_quotes or {}).values():
        if isinstance(rec, dict) and rec.get("asof"):
            return str(rec["asof"])
    return None


def _clock_today8(ctx: Any) -> Optional[str]:
    tc = getattr(ctx, "trade_clock", None)
    status_fn = getattr(tc, "status", None) if tc is not None else None
    if callable(status_fn):
        try:
            st = status_fn()
            if isinstance(st, dict):
                return norm_date8(st.get("today"))
        except Exception:  # noqa: BLE001
            pass
    return None


def _is_live_date_fresh(snap_d8: Optional[str], eod_d8: Optional[str], ctx: Any) -> bool:
    if not snap_d8:
        return False
    if eod_d8 and snap_d8 <= eod_d8:
        return False
    tc_today = _clock_today8(ctx)
    if tc_today and snap_d8 != tc_today:
        return False
    return True


def _load_members_by_board(ctx: Any, owner: Any = None) -> Dict[str, List[str]]:
    """读取 ths_board.db 全层级板块→成分股映射，按 (path, mtime_ns, size) 内存缓存。"""
    try:
        cm = _store._db_conn(ctx, _store.POOL_DB, owner=owner)
    except Exception:  # noqa: BLE001
        return {}
    try:
        with cm as conn:
            cache_key: Optional[tuple] = None
            try:
                rows = conn.execute("PRAGMA database_list").fetchall()
                db_path = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
                if db_path:
                    st = os.stat(db_path)
                    cache_key = (db_path, st.st_mtime_ns, st.st_size)
            except Exception:  # noqa: BLE001
                cache_key = None

            if cache_key is not None:
                with _LIVE_LOCK:
                    if _MEMBERS_CACHE["key"] == cache_key:
                        return _MEMBERS_CACHE["data"]

            mapping: Dict[str, List[str]] = {}
            for sql in (
                "SELECT board_code, stock FROM board_member",
                "SELECT concept_code, stock FROM concept_member",
                "SELECT index_code, stock FROM broad_index_member",
            ):
                try:
                    for row in conn.execute(sql).fetchall():
                        bc = str(row[0] or "").strip()
                        stk = str(row[1] or "").strip()
                        if bc and stk:
                            mapping.setdefault(bc, []).append(stk)
                except Exception:  # noqa: BLE001
                    continue

            if cache_key is not None:
                with _LIVE_LOCK:
                    _MEMBERS_CACHE["key"] = cache_key
                    _MEMBERS_CACHE["data"] = mapping
            return mapping
    except Exception:  # noqa: BLE001
        return {}


def get_board_live_pct(
    ctx: Any,
    eod_date: Any,
    *,
    extra_codes: Optional[Iterable[str]] = None,
    owner: Any = None,
) -> Tuple[Dict[str, float], str, Optional[Dict[str, Any]]]:
    """计算全部板块（ALL/INDEX/L2/L3/CONCEPT/自定义999xxx.TI）当日真实涨幅映射。

    返回 `(board_pct_map, phase, meta)`；无需叠加或实时行情不可用/非当日时返回 `({}, phase, None)`。
    """
    use_live, phase = should_overlay(ctx, eod_date)
    if not use_live:
        return {}, phase, None

    snap = get_live_snapshot(ctx, include_etf=False, allow_fetch=True, wait_s=1.0)
    idx_quotes = live_indices_safe(ctx, allow_fetch=True, wait_s=1.0)
    quotes = snap.get("quotes") if isinstance(snap.get("quotes"), dict) else {}
    if not quotes and not idx_quotes:
        return {}, phase, None

    eod_d8 = norm_date8(eod_date)
    snap_d8 = _snap_date8(snap, idx_quotes)
    if not _is_live_date_fresh(snap_d8, eod_d8, ctx):
        return {}, phase, None

    l2_track = load_l2_track_live_pct(ctx, snap_d8)
    members_cached = _load_members_by_board(ctx, owner=owner)

    # 浅拷贝键集合，绝不修改缓存字典本体
    query_map: Dict[str, Any] = dict(members_cached)
    query_map.setdefault("ALL", ())
    for bc in l2_track:
        query_map.setdefault(bc, ())
    for ic in idx_quotes:
        query_map.setdefault(ic, ())
    if extra_codes:
        for ec in extra_codes:
            ec_s = str(ec or "").strip()
            if ec_s:
                query_map.setdefault(ec_s, ())

    q_idx = build_quote_index(quotes)
    board_pct = aggregate_board_pct(
        query_map,
        q_idx,
        l2_track_pct=l2_track,
        index_quotes=idx_quotes,
    )
    meta = {
        "trade_date": snap_d8,
        "date": fmt_date_dash(snap_d8),
        "asof": _snap_asof(snap, idx_quotes),
        "phase": phase,
        "snap": snap,
        "quote_index": q_idx,
        "index_quotes": idx_quotes,
    }
    return board_pct, phase, meta


def get_stock_live_quotes(
    ctx: Any,
    eod_date: Any,
) -> Tuple[Dict[str, Dict[str, Any]], str, Optional[Dict[str, Any]]]:
    """获取个股实时行情多键索引（供 /members 与 /contrib 使用，0 额外 eltdx RPC）。"""
    use_live, phase = should_overlay(ctx, eod_date)
    if not use_live:
        return {}, phase, None

    snap = get_live_snapshot(ctx, include_etf=False, allow_fetch=True, wait_s=1.0)
    quotes = snap.get("quotes") if isinstance(snap.get("quotes"), dict) else {}
    if not quotes:
        return {}, phase, None

    eod_d8 = norm_date8(eod_date)
    snap_d8 = _snap_date8(snap, {})
    if not _is_live_date_fresh(snap_d8, eod_d8, ctx):
        return {}, phase, None

    q_idx = build_quote_index(quotes)
    meta = {
        "trade_date": snap_d8,
        "date": fmt_date_dash(snap_d8),
        "asof": _snap_asof(snap, {}),
        "phase": phase,
    }
    return q_idx, phase, meta


def overlay_board_flow(
    ctx: Any,
    base_out: Dict[str, Any],
    ds: str,
    *,
    is_latest: bool,
    owner: Any = None,
) -> Tuple[Dict[str, Any], bool]:
    """在不修改缓存底表的前提下，仅对 1 日窗口（period==1）的 `/board_flow` 叠加当日真实涨跌（绝不碰 `amv_pct`）。"""
    if (
        not is_latest
        or not isinstance(base_out, dict)
        or "error" in base_out
        or base_out.get("period") != 1
    ):
        return base_out, False

    existing_real = base_out.get("real_pct") or {}
    existing_amv = base_out.get("amv_pct") or {}
    existing_bull = base_out.get("bull") or {}
    existing_fc = base_out.get("flow_calc") or {}
    target_codes = set(existing_real) | set(existing_amv) | set(existing_bull) | set(existing_fc)

    board_pct, phase, meta = get_board_live_pct(
        ctx, ds, extra_codes=target_codes, owner=owner,
    )
    if not board_pct or not meta:
        return base_out, False

    level = base_out.get("level")
    # 指定了 level 时只叠加本层已存在的板块码，防止跨层污染
    scope = target_codes if level else (target_codes | set(board_pct))
    new_real = dict(existing_real)
    new_div = dict(base_out.get("diverge") or {})
    matched = False
    for bc in scope:
        if bc in board_pct:
            v = board_pct[bc]
            new_real[bc] = v
            a = existing_amv.get(bc)
            if a is not None:
                new_div[bc] = round(a - v, 2)
            matched = True

    if not matched:
        return base_out, False

    res = dict(base_out)
    res["real_pct"] = new_real
    res["diverge"] = new_div
    res["real_pct_date"] = meta["date"]
    res["real_pct_asof"] = meta["asof"]
    res["live_phase"] = phase
    res["real_pct_live"] = True
    return res, True


def live_all_a_pct(ctx: Any, eod_date: Any) -> Optional[float]:
    """当实时叠加生效且 `live_indices()` 含当日 `880008.SH` 时直接返回其真实涨幅。"""
    use_live, _phase = should_overlay(ctx, eod_date)
    if not use_live:
        return None
    idx_quotes = live_indices_safe(ctx, allow_fetch=True, wait_s=1.0)
    if not idx_quotes:
        return None
    rec = lookup_quote(idx_quotes, "880008.SH")
    if not isinstance(rec, dict):
        return None
    snap_d8 = _snap_date8({}, {"880008.SH": rec})
    if not snap_d8:
        snap = get_live_snapshot(ctx, codes=["880008.SH"], allow_fetch=False)
        snap_d8 = _snap_date8(snap, {})
    if not _is_live_date_fresh(snap_d8, norm_date8(eod_date), ctx):
        return None
    pct = quote_pct(rec)
    return round(pct, 2) if pct is not None else None


def daily_bars_cached(ctx: Any, q: Any, glb: str, count: int) -> List[Any]:
    """短 TTL 缓存 `q.daily_bars(glb, count)`，避免 /rank 与 /series 反复打 eltdx。"""
    if _store._is_sim_replay(ctx):
        return list(q.daily_bars(glb, count) or [])
    cur_dt = _dt.datetime.now()
    today8 = cur_dt.strftime("%Y%m%d")
    tc = getattr(ctx, "trade_clock", None)
    try:
        phase = tc.market_phase(cur_dt) if (tc is not None and callable(getattr(tc, "market_phase", None))) else ""
    except Exception:  # noqa: BLE001
        phase = ""
    after_close = (phase == "post_close") or (phase == "" and (cur_dt.hour, cur_dt.minute) >= (15, 5))

    ck = (id(q), glb, int(count), today8)
    now_mono = time.monotonic()
    with _LIVE_LOCK:
        hit = _DAILY_BARS_CACHE.get(ck)
        if hit is not None:
            ts, bars, frozen, q_ref = hit
            same_q = (q_ref is None) or (q_ref() is q)
            ttl = _DAILY_BARS_TTL_FROZEN if frozen else _DAILY_BARS_TTL_INTRADAY
            if same_q and (now_mono - ts) < ttl:
                return bars

    bars = list(q.daily_bars(glb, count) or [])
    if bars:
        try:
            q_ref = weakref.ref(q)
        except TypeError:
            q_ref = None
        with _LIVE_LOCK:
            if len(_DAILY_BARS_CACHE) > 32:
                _DAILY_BARS_CACHE.clear()
            _DAILY_BARS_CACHE[ck] = (now_mono, bars, after_close, q_ref)
    return bars
