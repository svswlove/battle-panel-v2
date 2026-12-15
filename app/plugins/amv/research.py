# -*- coding: utf-8 -*-
"""amv 研究页（amv_research）重活计算与装配。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.codes import suffix_of as _suffix_of
from app.shared.live_overlay import should_overlay
from app.shared.panel_io import name_index as _name_index
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_postclose as _shared_is_postclose

_rc = load_sibling_module(__file__, __package__ or "", "amv", "research_cache")
_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")


def _norm_date8(value: Any) -> Optional[str]:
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


def _should_keep_live(ctx: Any, db_d1: str, owner: Any = None) -> bool:
    """判定是否继续保持 live 模式：仅当 DB 已落盘当日或非交易/盘前时段才关闭 live。

    修复 16:40 链路滞后时 unconditional `postclose()` 导致回退 T-1 的缺陷：
    在 `post_close_transition`（含 >16:40 但 `amv_board.db` 最新日仍 < 今日）继续保持 `want_live=True`。
    """
    tc = getattr(ctx, "trade_clock", None)
    if tc is not None and callable(getattr(tc, "should_overlay_live", None)):
        if db_d1:
            use_live, _phase = should_overlay(ctx, db_d1)
            return use_live
        phase_fn = getattr(tc, "market_phase", None)
        if callable(phase_fn):
            try:
                return str(phase_fn()) in ("intraday", "post_close")
            except Exception:  # noqa: BLE001
                pass
        return True

    post_fn = getattr(owner, "_rs_is_postclose", None) if owner is not None else None
    is_post = bool(post_fn(ctx)) if callable(post_fn) else bool(_shared_is_postclose(ctx))
    if not is_post:
        return True
    if db_d1 and tc is not None:
        exp_fn = getattr(tc, "expected_data_date8", None)
        if callable(exp_fn):
            try:
                exp8 = _norm_date8(exp_fn())
                d1_8 = _norm_date8(db_d1)
                if exp8 and d1_8 and d1_8 < exp8:
                    return True
            except Exception:  # noqa: BLE001
                pass
    return False


def _owner_ttl(owner: Any, name: str, default: float) -> float:
    return float(getattr(owner, name, default) if owner is not None else default)


def _replay_info(ctx: Any) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """返回 (in_replay, watermark_iso, as_of_iso, as_of_hm)；实盘返回 (False, None, None, None)。"""
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    sim_ctx = None
    if sim is not None:
        fn = getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)
        if callable(fn):
            try:
                sim_ctx = fn()
            except Exception:  # noqa: BLE001
                sim_ctx = None
    if sim_ctx is None:
        try:
            sim_ctx = _core_get_sim_context()
        except Exception:  # noqa: BLE001
            sim_ctx = None
    in_rep = bool(sim_ctx and getattr(sim_ctx, "mode", None) == "replay")
    if not in_rep:
        try:
            in_rep = bool(_core_is_replay())
        except Exception:  # noqa: BLE001
            in_rep = False
    if not in_rep or sim_ctx is None:
        return False, None, None, None
    d8 = _norm_date8(getattr(sim_ctx, "as_of_date", None))
    w8 = _norm_date8(getattr(sim_ctx, "daily_watermark", None)) or d8
    w_iso = f"{w8[:4]}-{w8[4:6]}-{w8[6:8]}" if w8 else None
    d_iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if d8 else w_iso
    t_raw = str(getattr(sim_ctx, "as_of_time", None) or "15:00:00").strip()
    return True, w_iso, d_iso, t_raw[:5]


def _rs_base(ctx: Any, level: str, days: int, owner: Any = None) -> Dict[str, Any]:
    in_rep, w_iso, _d_iso, _t_hm = _replay_info(ctx)
    ck = ("_base", level, days, w_iso) if in_rep else ("_base", level, days)
    ttl = _owner_ttl(owner, "RS_TTL", _rc.RS_TTL)
    hit = _rc._rs_cache_get(ck, ttl, owner=owner)
    if hit is not None:
        return hit
    names_s, members_s, label = _rc._rs_pool(ctx, level)
    conn = ctx.db_read("amv_board.db")
    try:
        if in_rep and w_iso:
            row = conn.execute("SELECT MAX(date) FROM stock_amv WHERE date <= ?", (w_iso,)).fetchone()
        else:
            row = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()
        d1 = row[0] if row else None
        if not d1:
            return {"ok": False, "detail": "stock_amv 无数据"}
        tot_rows = conn.execute(
            "SELECT date,total FROM daily_total WHERE date<=? AND total IS NOT NULL ORDER BY date DESC LIMIT ?",
            (d1, days + _rc.RS_PREHEAT),
        ).fetchall()
        if tot_rows:
            tot = {d: v for d, v in tot_rows}
            dates = sorted(tot)
        else:
            tot = {d: v for d, v in conn.execute("SELECT date,total FROM daily_total WHERE date<=?", (d1,))}
            dates = [r[0] for r in conn.execute(
                "SELECT DISTINCT date FROM stock_amv WHERE date<=? ORDER BY date DESC LIMIT ?",
                (d1, days + _rc.RS_PREHEAT))]
            dates = sorted(d for d in dates if tot.get(d))
        if len(dates) < 3:
            return {"ok": False, "detail": "交易日不足"}
        d0, d1 = dates[-2], dates[-1]
        t0, t1 = float(tot[d0]), float(tot[d1])
        pos = {d: i for i, d in enumerate(dates)}
        nd = len(dates)
        ser: Dict[str, List[Optional[float]]] = {}
        for d, s, a in conn.execute(
            "SELECT date,stock,amv FROM stock_amv WHERE date>=? AND date<=?", (dates[0], d1)
        ):
            idx_d = pos.get(d)
            if idx_d is None:
                continue
            r = ser.get(str(s))
            if r is None:
                r = ser[str(s)] = [None] * nd
            r[idx_d] = (float(a) if a is not None else 0.0)
        st: Dict[str, Dict[str, Tuple[Optional[float], Optional[float]]]] = {}
        for d in (d0, d1):
            box: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
            for s, al, sh in conn.execute("SELECT stock,alive,sh FROM stock_state WHERE date=?", (d,)):
                box[str(s)] = (float(al) if al is not None else None,
                               float(sh) if sh is not None else None)
            st[d] = box
    finally:
        with contextlib.suppress(Exception):
            conn.close()

    pools: Dict[str, List[str]] = {}
    for c, ms in members_s.items():
        lst = [s for s in ms if not _rc._rs_is_bj(s)]
        if lst:
            pools[c] = lst
    bser: Dict[str, List[float]] = {}
    for c, lst in pools.items():
        acc = [0.0] * nd
        for s in lst:
            r = ser.get(s)
            if r is None:
                continue
            for i in range(nd):
                if r[i]:
                    acc[i] += r[i]
        bser[c] = acc
    out = {"ok": True, "names": names_s, "label": label, "dates": dates,
           "d0": d0, "d1": d1, "T0": t0, "T1": t1, "nD": nd,
           "ser": ser, "st": st, "pools": pools, "bser": bser}
    _rc._rs_cache_put(ck, out, owner=owner)
    return out


def _rs_v(ser: Dict[str, List[Optional[float]]], s: str, i: int) -> float:
    r = ser.get(s)
    if r is None:
        return 0.0
    v = r[i]
    return 0.0 if v is None else float(v)


def _rs_note(level: str) -> str:
    note = ("指数贡献‰ = Δ占比（与「日内演化」同式）；分项 + 大盘基准 = 指数贡献；"
            "缩略线 = 活跃市值对 MA10（与工作台详情卡同规则），红多/绿空")
    if level == "CONCEPT":
        note += "；自建板块多对多归属，各板块贡献**不可相加**（合计不为 0）"
    return note


def _rs_load_snap(ctx: Any, d1: str, t1: float, want_live: bool) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not want_live:
        return None, None
    snap = None
    live_err = None
    panel = None
    try:
        panel = getattr(ctx, "amv_live", None)
    except Exception as exc:  # noqa: BLE001
        live_err = "%s: %s" % (type(exc).__name__, exc)
    if panel is None:
        return None, live_err or ("core 未提供 ctx.amv_live（manifest.data.amv_live 未声明），"
                                  "live=1 已回退收盘口径")
    try:
        snap = panel.snapshot()
    except Exception as exc:  # noqa: BLE001
        snap = None
        live_err = "%s: %s" % (type(exc).__name__, exc)
    if snap is not None and str(snap.get("date") or "") < str(d1):
        snap = None
    if snap is not None:
        try:
            a_val = float(snap.get("all_amv") or 0.0)
            b_val = float(t1 or 0.0)
            if a_val <= 0 or b_val <= 0 or not (0.5 <= a_val / b_val <= 2.0):
                live_err = ("实时快照覆盖不足（全A AMV %.2f 万亿 vs EOD %.2f 万亿），"
                            "已回退收盘口径" % (a_val / 1e12, b_val / 1e12))
                snap = None
        except (TypeError, ValueError):
            snap = None
            live_err = "实时快照字段异常，已回退收盘口径"
    if snap is None and live_err is None:
        try:
            live_err = panel.last_error()
        except Exception:  # noqa: BLE001
            live_err = None
    return snap, live_err


def _rs_parts_dict(ser: Dict[str, List[Optional[float]]], st: Dict[str, Any],
                   codes: Any, i_base: int, d_base: str, t_base: float, t1v: float,
                   amv0: float, x1_fn: Any, a1s1_fn: Any, parts_fn: Any,
                   skip_bj: bool = False) -> Tuple[List[float], float, int]:
    pp = [0.0] * 5
    n_calc = 0
    for s in codes:
        if skip_bj and _rc._rs_is_bj(s):
            continue
        x0, x1 = _rs_v(ser, s, i_base), x1_fn(s)
        if x0 <= 0 and x1 <= 0:
            continue
        n_calc += 1
        a0, sh0 = st[d_base].get(s) or (None, None)
        a1, sh1 = a1s1_fn(s)
        q = parts_fn(x0, x1, a0, sh0, a1, sh1)
        for k in range(5):
            pp[k] += q[k]
    return pp, -amv0 * (t1v / t_base - 1.0), n_calc


def _rs_build_members_list(ctx: Any, base: Dict[str, Any], scope: str, sel: str,
                           days_n: int, i_base: int, d_base: str, t_base: float,
                           t1v: float, x1_fn: Any, a1s1_fn: Any, sma_fn: Any,
                           owner: Any = None) -> Tuple[List[Dict[str, Any]], int]:
    if scope != "all" and not sel:
        return [], 0
    ser, st, pools = base["ser"], base["st"], base["pools"]
    nmap = _name_index(ctx)
    all_cap = int(getattr(owner, "RS_ALL_CAP", _rc.RS_ALL_CAP) if owner is not None else _rc.RS_ALL_CAP)
    mem_cap = int(getattr(owner, "RS_MEMBER_CAP", _rc.RS_MEMBER_CAP) if owner is not None else _rc.RS_MEMBER_CAP)

    def _mk(s: str) -> Optional[Dict[str, Any]]:
        x0, x1 = _rs_v(ser, s, i_base), x1_fn(s)
        if x0 <= 0 and x1 <= 0:
            return None
        a0, _ = st[d_base].get(s) or (None, None)
        a1, _ = a1s1_fn(s)
        serr = ser.get(s) or []
        full = [(v if (v is not None and v > 0) else None) for v in serr[-(days_n + 10):]]
        maf = sma_fn(_rc._rs_ffill(full), 10)
        sp = _rc._rs_spark(full[-days_n:], maf[-days_n:])
        if x0 > 0 and x1 > 0:
            ra = (a1 / a0) if (a0 and a0 > 0 and a1 and a1 > 0) else 1.0
            pxp = (x1 / x0 / ra - 1.0) * 100.0
        else:
            pxp = None
        ts = s + "." + (_suffix_of(s) or "SZ")
        return {
            "c": s, "ts": ts, "n": nmap.get(s) or nmap.get(ts) or s,
            "contrib": round((x1 / t1v - x0 / t_base) * 1000.0, 3),
            "amv_pct": round((x1 / x0 - 1.0) * 100.0, 2) if (x0 > 0 and x1 > 0) else None,
            "px_pct": round(pxp, 2) if pxp is not None else None,
            "bias": sp["bias"] if sp else None, "up": sp["up_last"] if sp else None,
            "sp": {"up": sp["up"], "dn": sp["dn"], "ma": sp["ma"]} if sp else None,
        }

    members: List[Dict[str, Any]] = []
    if scope == "all":
        cand = [(s, x1_fn(s) / t1v - _rs_v(ser, s, i_base) / t_base)
                for s in ser if _rs_v(ser, s, i_base) > 0 and x1_fn(s) > 0]
        cap = all_cap
    else:
        cand = [(s, x1_fn(s) / t1v - _rs_v(ser, s, i_base) / t_base)
                for s in pools.get(sel, []) if not (_rs_v(ser, s, i_base) <= 0 and x1_fn(s) <= 0)]
        cap = mem_cap
    cand.sort(key=lambda t: -t[1])
    n_members = len(cand)
    for s, _ in cand[:cap]:
        m = _mk(s)
        if m:
            members.append(m)
    members.sort(key=lambda x: -x["contrib"])
    for i, r in enumerate(members):
        r["rk"] = i + 1
    return members, n_members


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30,
                       live: Any = 0, scope: Any = "board", owner: Any = None) -> Dict[str, Any]:
    lvl = str(level or "L2").upper()
    if lvl not in _rc.RS_LEVELS:
        lvl = "L2"
    try:
        days_n = max(_rc.RS_DAYS_MIN, min(int(days or _rc.RS_DAYS_DEFAULT), _rc.RS_DAYS_MAX))
    except (TypeError, ValueError):
        days_n = _rc.RS_DAYS_DEFAULT
    try:
        want_live = bool(int(live or 0))
    except (TypeError, ValueError):
        want_live = False
    sel_code = str(code or "").strip()
    scope = "all" if str(scope or "").lower() == "all" else "board"
    in_rep, w_iso, d_iso, t_hm = _replay_info(ctx)

    if want_live and not in_rep:
        db_d1 = _rc._rs_db_latest(ctx)
        want_live = _should_keep_live(ctx, db_d1, owner=owner)
    key = (
        (lvl, sel_code, days_n, 1 if want_live else 0, scope, "sim", w_iso, d_iso, t_hm)
        if in_rep
        else (lvl, sel_code, days_n, 1 if want_live else 0, scope)
    )
    ttl = _owner_ttl(owner, "RS_TTL_LIVE", _rc.RS_TTL_LIVE) if want_live else _owner_ttl(owner, "RS_TTL", _rc.RS_TTL)
    hit = _rc._rs_cache_get(key, ttl, owner=owner)
    if hit is not None:
        return hit

    disk_ver = "" if in_rep else _rc._rs_disk_version(ctx)
    if not want_live and not in_rep:
        disk_hit = _rc._rs_disk_get(ctx, key, disk_ver)
        if disk_hit is not None:
            _rc._rs_cache_put(key, disk_hit, owner=owner)
            return disk_hit

    try:
        parts_fn = ctx.lib("amv_contrib").parts
        sma_fn = ctx.lib("amv_regime").sma
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="口径库不可用：%s: %s" % (type(exc).__name__, exc))

    base_fn = getattr(owner, "_rs_base", None) if owner is not None else None
    base = base_fn(ctx, lvl, days_n) if callable(base_fn) else _rs_base(ctx, lvl, days_n, owner=owner)
    if not base.get("ok"):
        stale = _rc._rs_stale_for(lvl, owner=owner)
        if stale is not None:
            p = dict(stale)
            p["stale"] = True
            return p
        return {"ok": False, "detail": base.get("detail"), "boards": [], "members": []}

    names_s, label = base["names"], base["label"]
    d0, d1, t0, t1, nd = base["d0"], base["d1"], base["T0"], base["T1"], base["nD"]
    if want_live and not in_rep and d1 and not _should_keep_live(ctx, str(d1), owner=owner):
        want_live = False
        key = (lvl, sel_code, days_n, 0, scope)
    ser, st, pools, bser = base["ser"], base["st"], base["pools"], base["bser"]
    snap, live_err = _rs_load_snap(ctx, d1, t1, want_live)
    use_d1 = snap is not None and bool(snap.get("date")) and str(snap["date"]) > str(d1)
    i_base = (nd - 1) if use_d1 else (nd - 2)
    d_base, t_base = (d1, t1) if use_d1 else (d0, t0)
    lvs = snap.get("stocks") if snap else None
    t1v = float(snap.get("all_amv")) if (snap and snap.get("all_amv") is not None) else t1

    def _x1(s: str) -> float:
        if lvs is None:
            return _rs_v(ser, s, nd - 1)
        row = lvs.get(s)
        return float(row[0]) if row else 0.0

    def _a1s1(s: str) -> Tuple[Any, Any]:
        if lvs is None:
            return st[d1].get(s) or (None, None)
        row = lvs.get(s)
        return (row[1], row[2]) if row else (None, None)

    rows: List[Dict[str, Any]] = []
    for c, lst in pools.items():
        bs = bser[c]
        s1 = (sum(_x1(s) for s in lst) if lvs is not None else bs[-1])
        s0 = bs[i_base]
        if s1 <= 0 or s0 <= 0:
            continue
        px_sum = base_sum = 0.0
        for s in lst:
            x0, x1 = _rs_v(ser, s, i_base), _x1(s)
            if x0 <= 0 or x1 <= 0:
                continue
            a0, sh0 = st[d_base].get(s) or (None, None)
            a1, sh1 = _a1s1(s)
            px_sum += parts_fn(x0, x1, a0, sh0, a1, sh1)[0]
            base_sum += x0
        full = [(v if v > 0 else None) for v in bs[-(days_n + 10):]]
        maf = sma_fn(_rc._rs_ffill(full), 10)
        sp = _rc._rs_spark(full[-days_n:], maf[-days_n:])
        rows.append({
            "c": c, "n": names_s.get(c, c),
            "contrib": round((s1 / t1v - s0 / t_base) * 1000.0, 3),
            "amv_pct": round((s1 / s0 - 1.0) * 100.0, 2),
            "px_pct": round(px_sum / base_sum * 100.0, 2) if base_sum > 0 else None,
            "bias": sp["bias"] if sp else None, "up": sp["up_last"] if sp else None,
            "sp": {"up": sp["up"], "dn": sp["dn"], "ma": sp["ma"]} if sp else None,
        })
    rows.sort(key=lambda x: -x["contrib"])
    for i, r in enumerate(rows):
        r["rk"] = i + 1
    selset = {r["c"] for r in rows}
    sel = sel_code if sel_code in selset else (rows[0]["c"] if rows else "")
    sel_row = next((r for r in rows if r["c"] == sel), None)
    members, n_members = _rs_build_members_list(
        ctx, base, scope, sel, days_n, i_base, d_base, t_base, t1v, _x1, _a1s1, sma_fn, owner=owner)

    sel_parts = None
    if sel and sel in pools:
        try:
            bsel = bser.get(sel) or []
            amv0 = bsel[i_base] if (0 <= i_base < len(bsel)) else 0.0
            pp, den_raw, _ = _rs_parts_dict(ser, st, pools[sel], i_base, d_base, t_base, t1v,
                                            amv0, _x1, _a1s1, parts_fn)
            sel_parts = {
                "px": round(pp[0] / t1v * 1000.0, 3), "sh": round(pp[1] / t1v * 1000.0, 3),
                "act": round(pp[2] / t1v * 1000.0, 3), "new": round(pp[3] / t1v * 1000.0, 3),
                "susp": round(pp[4] / t1v * 1000.0, 3), "den": round(den_raw / t1v * 1000.0, 3),
                "total": (sel_row or {}).get("contrib"),
                "cover": round((sum(pp) + den_raw) / t1v * 1000.0, 3),
            }
        except Exception:  # noqa: BLE001
            sel_parts = None

    all_parts = None
    if scope == "all":
        try:
            ap, den_all, n_calc = _rs_parts_dict(ser, st, ser, i_base, d_base, t_base, t1v,
                                                 t_base, _x1, _a1s1, parts_fn, skip_bj=True)
            all_parts = {
                "px": round(ap[0] / t1v * 1000.0, 3), "sh": round(ap[1] / t1v * 1000.0, 3),
                "act": round(ap[2] / t1v * 1000.0, 3), "new": round(ap[3] / t1v * 1000.0, 3),
                "susp": round(ap[4] / t1v * 1000.0, 3), "den": round(den_all / t1v * 1000.0, 3),
                "total": round((sum(ap) + den_all) / t1v * 1000.0, 3), "n_calc": n_calc,
            }
        except Exception:  # noqa: BLE001
            all_parts = None

    payload = {
        "ok": True, "asof": (snap.get("asof") if (snap and snap.get("asof")) else d1),
        "prev": d_base, "live_mode": bool(snap),
        "live_date": (snap.get("date") if snap else None),
        "live_err": (live_err or None) if want_live else None,
        "level": lvl, "level_label": label, "n": len(rows),
        "total_pct": round((t1v / t_base - 1.0) * 100.0, 3),
        "note": _rs_note(lvl), "boards": rows, "sel": sel,
        "sel_name": names_s.get(sel, sel),
        "sel_contrib": sel_row["contrib"] if sel_row else None,
        "n_members": n_members, "sel_parts": sel_parts, "members": members, "scope": scope,
    }
    if all_parts is not None:
        payload["all_parts"] = all_parts
    _rc._rs_cache_put(key, payload, owner=owner)
    if not in_rep and not want_live and payload.get("boards") and str(payload.get("asof") or ""):
        _rc._rs_disk_put(ctx, key, disk_ver, payload)
    return payload
