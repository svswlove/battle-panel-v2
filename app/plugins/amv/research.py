# -*- coding: utf-8 -*-
"""amv 研究页（amv_research）重活计算与装配。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.shared.codes import suffix_of as _suffix_of
from app.shared.live_overlay import should_overlay
from app.shared.panel_io import name_index as _name_index
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_postclose as _shared_is_postclose

_rc = load_sibling_module(__file__, __package__ or "", "amv", "research_cache")
_norm_date8, _replay_info = _rc._norm_date8, _rc._replay_info


def _should_keep_live(ctx: Any, db_d1: str, owner: Any = None) -> bool:
    tc = getattr(ctx, "trade_clock", None)
    if tc is not None and callable(getattr(tc, "should_overlay_live", None)):
        if db_d1:
            return should_overlay(ctx, db_d1)[0]
        if callable(phase_fn := getattr(tc, "market_phase", None)):
            with contextlib.suppress(Exception):
                return str(phase_fn()) in ("intraday", "post_close")
        return True
    post_fn = getattr(owner, "_rs_is_postclose", None) if owner is not None else None
    if not (bool(post_fn(ctx)) if callable(post_fn) else bool(_shared_is_postclose(ctx))):
        return True
    if db_d1 and tc is not None and callable(exp_fn := getattr(tc, "expected_data_date8", None)):
        with contextlib.suppress(Exception):
            if (exp8 := _norm_date8(exp_fn())) and (d1_8 := _norm_date8(db_d1)) and d1_8 < exp8:
                return True
    return False


def _owner_val(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default


def _rs_v(ser: Dict[str, List[Optional[float]]], s: str, i: int) -> float:
    return 0.0 if ((r := ser.get(s)) is None or r[i] is None) else float(r[i])


def _rs_base(ctx: Any, level: str, days: int, owner: Any = None, *, w_iso_override: Optional[str] = None) -> Dict[str, Any]:
    if w_iso_override:
        in_rep, w_iso = True, w_iso_override
    else:
        in_rep, w_iso, _, _ = _replay_info(ctx)
    ck = ("_base", level, days, w_iso) if in_rep else ("_base", level, days)
    if (hit := _rc._rs_cache_get(ck, float(_owner_val(owner, "RS_TTL", _rc.RS_TTL)), owner=owner)) is not None:
        return hit
    names_s, members_s, label = _rc._rs_pool(ctx, level)
    conn = ctx.db_read("amv_board.db")
    try:
        row = (conn.execute("SELECT MAX(date) FROM stock_amv WHERE date <= ?", (w_iso,)).fetchone()
               if (in_rep and w_iso) else conn.execute("SELECT MAX(date) FROM stock_amv").fetchone())
        if not (d1 := row[0] if row else None):
            return {"ok": False, "detail": "stock_amv 无数据"}
        tot_rows = conn.execute("SELECT date,total FROM daily_total WHERE date<=? AND total IS NOT NULL ORDER BY date DESC LIMIT ?", (d1, days + _rc.RS_PREHEAT)).fetchall()
        if tot_rows:
            tot, dates = dict(tot_rows), sorted(d for d, _ in tot_rows)
        else:
            tot = dict(conn.execute("SELECT date,total FROM daily_total WHERE date<=?", (d1,)))
            dates = sorted(r[0] for r in conn.execute("SELECT DISTINCT date FROM stock_amv WHERE date<=? ORDER BY date DESC LIMIT ?", (d1, days + _rc.RS_PREHEAT)) if tot.get(r[0]))
        if len(dates) < 3:
            return {"ok": False, "detail": "交易日不足"}
        d0, d1, nd = dates[-2], dates[-1], len(dates)
        t0, t1, pos = float(tot[d0]), float(tot[d1]), {d: i for i, d in enumerate(dates)}
        ser: Dict[str, List[Optional[float]]] = {}
        for d, s, a in conn.execute("SELECT date,stock,amv FROM stock_amv WHERE date>=? AND date<=?", (dates[0], d1)):
            if (idx_d := pos.get(d)) is not None:
                ser.setdefault(str(s), [None] * nd)[idx_d] = float(a) if a is not None else 0.0
        st = {d: {str(s): (float(al) if al is not None else None, float(sh) if sh is not None else None)
                  for s, al, sh in conn.execute("SELECT stock,alive,sh FROM stock_state WHERE date=?", (d,))} for d in (d0, d1)}
    finally:
        with contextlib.suppress(Exception):
            conn.close()

    pools = {c: lst for c, ms in members_s.items() if (lst := [s for s in ms if not _rc._rs_is_bj(s)])}
    bser: Dict[str, List[float]] = {}
    for c, lst in pools.items():
        acc = [0.0] * nd
        for s in lst:
            if (r := ser.get(s)) is not None:
                for i, v in enumerate(r):
                    if v:
                        acc[i] += v
        bser[c] = acc
    out = {"ok": True, "names": names_s, "label": label, "dates": dates, "d0": d0, "d1": d1, "T0": t0, "T1": t1, "nD": nd, "ser": ser, "st": st, "pools": pools, "bser": bser}
    _rc._rs_cache_put(ck, out, owner=owner)
    return out


def _rs_note(level: str) -> str:
    note = "指数贡献‰ = Δ占比（与「日内演化」同式）；分项 + 大盘基准 = 指数贡献；缩略线 = 活跃市值对 MA10（与工作台详情卡同规则），红多/绿空"
    return note + ("；自建板块多对多归属，各板块贡献**不可相加**（合计不为 0）" if level == "CONCEPT" else "")


def _rs_load_snap(ctx: Any, d1: str, t1: float, want_live: bool) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not want_live:
        return None, None
    snap, live_err, panel = None, None, None
    try:
        panel = getattr(ctx, "amv_live", None)
    except Exception as exc:  # noqa: BLE001
        live_err = f"{type(exc).__name__}: {exc}"
    if panel is None:
        return None, live_err or "core 未提供 ctx.amv_live（manifest.data.amv_live 未声明），live=1 已回退收盘口径"
    try:
        snap = panel.snapshot()
    except Exception as exc:  # noqa: BLE001
        live_err = f"{type(exc).__name__}: {exc}"
    if snap is not None and str(snap.get("date") or "") < str(d1):
        snap = None
    if snap is not None:
        try:
            a_val, b_val = float(snap.get("all_amv") or 0.0), float(t1 or 0.0)
            if a_val <= 0 or b_val <= 0 or not (0.5 <= a_val / b_val <= 2.0):
                live_err = f"实时快照覆盖不足（全A AMV {a_val / 1e12:.2f} 万亿 vs EOD {b_val / 1e12:.2f} 万亿），已回退收盘口径"
                snap = None
        except (TypeError, ValueError):
            snap, live_err = None, "实时快照字段异常，已回退收盘口径"
    if snap is None and live_err is None:
        with contextlib.suppress(Exception):
            live_err = panel.last_error()
    return snap, live_err


def _rs_parts_dict(ser, st, codes, i_base, d_base, t_base, t1v, amv0, x1_fn, a1s1_fn, parts_fn, skip_bj=False):
    pp, n_calc = [0.0] * 5, 0
    for s in codes:
        if skip_bj and _rc._rs_is_bj(s):
            continue
        x0, x1 = _rs_v(ser, s, i_base), x1_fn(s)
        if x0 <= 0 and x1 <= 0:
            continue
        n_calc += 1
        a0, sh0 = st[d_base].get(s) or (None, None)
        q = parts_fn(x0, x1, a0, sh0, *a1s1_fn(s))
        for k in range(5):
            pp[k] += q[k]
    return pp, -amv0 * (t1v / t_base - 1.0), n_calc


def _fmt_parts(pp: List[float], den: float, t1v: float, **extra: Any) -> Dict[str, Any]:
    s = 1000.0 / t1v
    return {"px": round(pp[0] * s, 3), "sh": round(pp[1] * s, 3), "act": round(pp[2] * s, 3), "new": round(pp[3] * s, 3), "susp": round(pp[4] * s, 3), "den": round(den * s, 3), **extra}


def _spark_fields(vals: List[Optional[float]], days_n: int, sma_fn: Any) -> Dict[str, Any]:
    sp = _rc._rs_spark(vals[-days_n:], sma_fn(_rc._rs_ffill(vals), 10)[-days_n:])
    return {"bias": sp["bias"] if sp else None, "up": sp["up_last"] if sp else None, "sp": {"up": sp["up"], "dn": sp["dn"], "ma": sp["ma"]} if sp else None}


def _rs_build_members_list(ctx, base, scope, sel, days_n, i_base, d_base, t_base, t1v, x1_fn, a1s1_fn, sma_fn, owner=None):
    if scope != "all" and not sel:
        return [], 0
    ser, st, pools, nmap = base["ser"], base["st"], base["pools"], _name_index(ctx)
    if scope == "all":
        cand = [(s, x1_fn(s) / t1v - _rs_v(ser, s, i_base) / t_base) for s in ser if _rs_v(ser, s, i_base) > 0 and x1_fn(s) > 0]
        cap = int(_owner_val(owner, "RS_ALL_CAP", _rc.RS_ALL_CAP))
    else:
        cand = [(s, x1_fn(s) / t1v - _rs_v(ser, s, i_base) / t_base) for s in pools.get(sel, []) if not (_rs_v(ser, s, i_base) <= 0 and x1_fn(s) <= 0)]
        cap = int(_owner_val(owner, "RS_MEMBER_CAP", _rc.RS_MEMBER_CAP))
    cand.sort(key=lambda t: -t[1])
    members: List[Dict[str, Any]] = []
    for s, _ in cand[:cap]:
        x0, x1 = _rs_v(ser, s, i_base), x1_fn(s)
        if x0 <= 0 and x1 <= 0:
            continue
        a0, a1 = (st[d_base].get(s) or (None, None))[0], a1s1_fn(s)[0]
        full = [(v if (v is not None and v > 0) else None) for v in (ser.get(s) or [])[-(days_n + 10):]]
        pxp = ((x1 / x0 / ((a1 / a0) if (a0 and a0 > 0 and a1 and a1 > 0) else 1.0) - 1.0) * 100.0) if (x0 > 0 and x1 > 0) else None
        ts = f"{s}.{_suffix_of(s) or 'SZ'}"
        members.append({
            "c": s, "ts": ts, "n": nmap.get(s) or nmap.get(ts) or s,
            "contrib": round((x1 / t1v - x0 / t_base) * 1000.0, 3),
            "amv_pct": round((x1 / x0 - 1.0) * 100.0, 2) if (x0 > 0 and x1 > 0) else None,
            "px_pct": round(pxp, 2) if pxp is not None else None, **_spark_fields(full, days_n, sma_fn),
        })
    members.sort(key=lambda x: -x["contrib"])
    for i, r in enumerate(members, 1):
        r["rk"] = i
    return members, len(cand)


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30, live: Any = 0, scope: Any = "board", owner: Any = None) -> Dict[str, Any]:
    lvl = str(level or "L2").upper()
    lvl = lvl if lvl in _rc.RS_LEVELS else "L2"
    try:
        days_n = max(_rc.RS_DAYS_MIN, min(int(days or _rc.RS_DAYS_DEFAULT), _rc.RS_DAYS_MAX))
    except (TypeError, ValueError):
        days_n = _rc.RS_DAYS_DEFAULT
    try:
        want_live = bool(int(live or 0))
    except (TypeError, ValueError):
        want_live = False
    sel_code, scope = str(code or "").strip(), ("all" if str(scope or "").lower() == "all" else "board")
    in_rep, w_iso, d_iso, t_hm = _replay_info(ctx)
    if want_live and not in_rep:
        want_live = _should_keep_live(ctx, _rc._rs_db_latest(ctx), owner=owner)
    key = (lvl, sel_code, days_n, int(want_live), scope, "sim", w_iso, d_iso, t_hm) if in_rep else (lvl, sel_code, days_n, int(want_live), scope)
    ttl = float(_owner_val(owner, "RS_TTL_LIVE", _rc.RS_TTL_LIVE) if want_live else _owner_val(owner, "RS_TTL", _rc.RS_TTL))
    if (hit := _rc._rs_cache_get(key, ttl, owner=owner)) is not None:
        return hit
    disk_ver = "" if in_rep else _rc._rs_disk_version(ctx)
    if not want_live and not in_rep and (disk_hit := _rc._rs_disk_get(ctx, key, disk_ver)) is not None:
        _rc._rs_cache_put(key, disk_hit, owner=owner)
        return disk_hit
    try:
        parts_fn, sma_fn = ctx.lib("amv_contrib").parts, ctx.lib("amv_regime").sma
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"口径库不可用：{type(exc).__name__}: {exc}")

    base_fn = getattr(owner, "_rs_base", None) if owner is not None else None
    base = base_fn(ctx, lvl, days_n) if callable(base_fn) else _rs_base(ctx, lvl, days_n, owner=owner)
    if not base.get("ok"):
        stale = _rc._rs_stale_for(lvl, owner=owner)
        return {**stale, "stale": True} if stale is not None else {"ok": False, "detail": base.get("detail"), "boards": [], "members": []}

    names_s, label, d0, d1, t0, t1, nd = base["names"], base["label"], base["d0"], base["d1"], base["T0"], base["T1"], base["nD"]
    if want_live and not in_rep and d1 and not _should_keep_live(ctx, str(d1), owner=owner):
        want_live, key = False, (lvl, sel_code, days_n, 0, scope)
    ser, st, pools, bser = base["ser"], base["st"], base["pools"], base["bser"]
    snap, live_err = _rs_load_snap(ctx, d1, t1, want_live)
    use_d1 = snap is not None and bool(snap.get("date")) and str(snap["date"]) > str(d1)
    i_base, (d_base, t_base) = (nd - 1 if use_d1 else nd - 2), ((d1, t1) if use_d1 else (d0, t0))
    lvs = snap.get("stocks") if snap else None
    t1v = float(snap["all_amv"]) if (snap and snap.get("all_amv") is not None) else t1
    _x1 = lambda s: _rs_v(ser, s, nd - 1) if lvs is None else (float(lvs[s][0]) if s in lvs else 0.0)
    _a1s1 = lambda s: (st[d1].get(s) or (None, None)) if lvs is None else ((lvs[s][1], lvs[s][2]) if s in lvs else (None, None))

    rows: List[Dict[str, Any]] = []
    for c, lst in pools.items():
        bs = bser[c]
        s1, s0 = (sum(_x1(s) for s in lst) if lvs is not None else bs[-1]), bs[i_base]
        if s1 <= 0 or s0 <= 0:
            continue
        px_sum = base_sum = 0.0
        for s in lst:
            x0, x1 = _rs_v(ser, s, i_base), _x1(s)
            if x0 > 0 and x1 > 0:
                px_sum += parts_fn(x0, x1, *(st[d_base].get(s) or (None, None)), *_a1s1(s))[0]
                base_sum += x0
        rows.append({
            "c": c, "n": names_s.get(c, c), "contrib": round((s1 / t1v - s0 / t_base) * 1000.0, 3),
            "amv_pct": round((s1 / s0 - 1.0) * 100.0, 2),
            "px_pct": round(px_sum / base_sum * 100.0, 2) if base_sum > 0 else None,
            **_spark_fields([(v if v > 0 else None) for v in bs[-(days_n + 10):]], days_n, sma_fn),
        })
    rows.sort(key=lambda x: -x["contrib"])
    for i, r in enumerate(rows, 1):
        r["rk"] = i
    sel = sel_code if any(r["c"] == sel_code for r in rows) else (rows[0]["c"] if rows else "")
    sel_row = next((r for r in rows if r["c"] == sel), None)
    members, n_members = _rs_build_members_list(ctx, base, scope, sel, days_n, i_base, d_base, t_base, t1v, _x1, _a1s1, sma_fn, owner=owner)

    sel_parts = all_parts = None
    if sel and sel in pools:
        with contextlib.suppress(Exception):
            amv0 = (bser.get(sel) or [])[i_base] if 0 <= i_base < len(bser.get(sel) or []) else 0.0
            pp, den_raw, _ = _rs_parts_dict(ser, st, pools[sel], i_base, d_base, t_base, t1v, amv0, _x1, _a1s1, parts_fn)
            sel_parts = _fmt_parts(pp, den_raw, t1v, total=(sel_row or {}).get("contrib"), cover=round((sum(pp) + den_raw) / t1v * 1000.0, 3))
    if scope == "all":
        with contextlib.suppress(Exception):
            ap, den_all, n_calc = _rs_parts_dict(ser, st, ser, i_base, d_base, t_base, t1v, t_base, _x1, _a1s1, parts_fn, skip_bj=True)
            all_parts = _fmt_parts(ap, den_all, t1v, total=round((sum(ap) + den_all) / t1v * 1000.0, 3), n_calc=n_calc)

    payload: Dict[str, Any] = {
        "ok": True, "asof": (snap.get("asof") if (snap and snap.get("asof")) else d1), "prev": d_base,
        "live_mode": bool(snap), "live_date": snap.get("date") if snap else None,
        "live_err": (live_err or None) if want_live else None, "level": lvl, "level_label": label, "n": len(rows),
        "total_pct": round((t1v / t_base - 1.0) * 100.0, 3), "note": _rs_note(lvl), "boards": rows, "sel": sel,
        "sel_name": names_s.get(sel, sel), "sel_contrib": sel_row["contrib"] if sel_row else None,
        "n_members": n_members, "sel_parts": sel_parts, "members": members, "scope": scope,
    }
    if all_parts is not None:
        payload["all_parts"] = all_parts
    _rc._rs_cache_put(key, payload, owner=owner)
    if not in_rep and not want_live and payload.get("boards") and str(payload.get("asof") or ""):
        _rc._rs_disk_put(ctx, key, disk_ver, payload)
    return payload
