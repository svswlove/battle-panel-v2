# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_amv.py · 回放态 0AMV 板块轨迹与指数贡献演变因果合成模块。"""
from __future__ import annotations

import bisect
import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.plugins.sim._helpers import date8_to_iso, finite_float as _finite, glb_to_ts as _stock6_to_ts, norm_date8, norm_hms as _norm_hms, open_db, parse_hhmm
from app.plugins.sim.replay_calendar import is_replay_trading_date

__all__ = ["build_amv_live_sectors", "build_amv_stocks_snapshot", "build_sector_track_doc", "clear_cache", "preload_day"]

IDX_CODES_6: tuple[str, ...] = ("000001.SH", "399006.SZ", "000688.SH", "000300.SH", "000852.SH", "399303.SZ")
MAX_STOCKS_PER_SECTOR, _CACHE_MAX_DAYS = 6, 16
_LOCK = threading.RLock()
_DAY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_INFLIGHT: dict[tuple[str, str], threading.Event] = {}

def _slots_3m_max() -> tuple[int, ...]:
    out: list[int] = []
    for start_m, end_m in ((570, 690), (780, 900)):
        m = start_m
        while m <= end_m:
            out.append((m // 60) * 100 + (m % 60))
            if m == end_m:
                break
            m = min(end_m, m + (3 if (m - start_m) % 5 == 0 else 2))
    return tuple(out)

_SLOTS_5M: tuple[int, ...] = _slots_3m_max()

def clear_cache(sid: str | None = None) -> None:
    with _LOCK:
        if sid is None:
            _DAY_CACHE.clear()
            return
        sid_s = str(sid)
        for k in [k for k in _DAY_CACHE if k[0] == sid_s]:
            _DAY_CACHE.pop(k, None)

def _load_t1_baseline(md: Any, d8: str) -> dict[str, Any] | None:
    """从 amv_board.db 严格读取 date < d8 的 T-1 基线（零未来泄露）。"""
    if not (iso := date8_to_iso(d8)) or (conn := open_db(md, "amv_board.db")) is None:
        return None
    try:
        with contextlib.closing(conn):
            row = conn.execute("SELECT date, total FROM daily_total WHERE date < ? AND total IS NOT NULL ORDER BY date DESC LIMIT 1", (iso,)).fetchone()
            if not row or not row[0] or not row[1] or float(row[1]) <= 0:
                return None
            base_date, base_total = str(row[0]), float(row[1])
            sectors = {
                str(code): {"code": str(code), "name": str(name or code), "amv": af, "share": sf if (sf := _finite(share)) is not None else (af / base_total)}
                for code, name, amv, share in conn.execute("SELECT code, name, amv, share FROM sector_daily WHERE date = ? AND level = 'L2' AND code <> 'BK9999'", (base_date,))
                if (af := _finite(amv)) is not None and af > 0
            }
            sector_stocks: dict[str, list[tuple[str, float]]] = {}
            stock_to_sector: dict[str, str] = {}
            core_stocks: set[str] = set()
            if sectors:
                for sec_code, stk_code, amt, _rk in conn.execute("SELECT sector_code, stock_code, amt, rank FROM stock_top WHERE date = ? ORDER BY sector_code, rank ASC", (base_date,)):
                    sc = str(sec_code or "")
                    if sc in sectors and len(lst := sector_stocks.setdefault(sc, [])) < MAX_STOCKS_PER_SECTOR and (s6 := str(stk_code or "").strip().upper().split(".", 1)[0]):
                        lst.append((s6, max(_finite(amt) or 1.0, 1.0)))
                        core_stocks.add(s6)
                        stock_to_sector.setdefault(s6, sc)
            stock_amv: dict[str, float] = {}
            with contextlib.suppress(Exception):
                stock_amv = {str(s): af for s, a in conn.execute("SELECT stock, amv FROM stock_amv WHERE date = ? AND amv IS NOT NULL AND amv > 0", (base_date,)) if (af := _finite(a)) and af > 0}
            stock_state: dict[str, tuple[float | None, float | None]] = {}
            with contextlib.suppress(Exception):
                stock_state = {str(s): (_finite(al), _finite(sh)) for s, al, sh in conn.execute("SELECT stock, alive, sh FROM stock_state WHERE date = ?", (base_date,))}
            return {
                "base_date": base_date, "base_total": base_total, "sectors": sectors, "sector_stocks": sector_stocks,
                "stock_to_sector": stock_to_sector, "core_stocks": sorted(core_stocks), "stock_amv": stock_amv, "stock_state": stock_state,
            }
    except Exception:  # noqa: BLE001
        return None

def _extract_bar_hhmm(bar: dict[str, Any]) -> int:
    for key in ("t", "time", "datetime", "hhmm"):
        if (val := bar.get(key)) is not None:
            s = str(val).strip()
            if len(s) >= 16 and s[10] in (" ", "T"):
                s = s[11:16]
            if (hm := parse_hhmm(s)) > 0:
                return hm
    return 0

def _batch_load_prev_closes(md: Any, core_s6: list[str], d8: str, prev_d8: str) -> dict[str, float]:
    if not core_s6 or (conn := open_db(md, "track_pool.db")) is None:
        return {}
    ts_list = [ts for s6 in core_s6 if (ts := _stock6_to_ts(s6))]
    out: dict[str, float] = {}
    try:
        with contextlib.closing(conn):
            if ts_list and prev_d8:
                ph = ",".join("?" for _ in ts_list)
                for tc, cl in conn.execute(f"SELECT ts_code, close FROM kline WHERE trade_date = ? AND ts_code IN ({ph})", [prev_d8, *ts_list]):
                    if (cf := _finite(cl)) and cf > 0:
                        out[str(tc).split(".", 1)[0]] = cf
            if missing := [ts for ts in ts_list if ts.split(".", 1)[0] not in out]:
                ph2 = ",".join("?" for _ in missing)
                for tc, _td, cl in conn.execute(f"SELECT ts_code, MAX(trade_date), close FROM kline WHERE trade_date < ? AND ts_code IN ({ph2}) GROUP BY ts_code", [d8, *missing]):
                    if (cf := _finite(cl)) and cf > 0:
                        out[str(tc).split(".", 1)[0]] = cf
    except Exception:  # noqa: BLE001
        return out
    return out


def _fetch_stock_5m_grid(md: Any, ts_code: str, d8: str, prev_d8: str, sid: str, *, skip_5m: bool = False, miss_5m_counter: list[int] | None = None, pre_close_hint: float | None = None) -> tuple[dict[int, float], dict[int, float]] | None:
    pack, bars = None, []
    for freq in (("auto",) if skip_5m else ("5m", "auto")):
        try:
            pack = md.get_intraday_bars(ts_code, d8, as_of_time="15:00:00", freq=freq, session_id=sid)
            bars = (pack or {}).get("bars") or []
        except Exception:  # noqa: BLE001
            pack, bars = None, []
        if freq == "5m" and miss_5m_counter is not None:
            miss_5m_counter[0] = 0 if bars else (miss_5m_counter[0] + 1)
        if bars:
            break
    if not bars:
        return None
    pre_close = _finite((pack or {}).get("prev_close")) or _finite(pre_close_hint)
    if (pre_close is None or pre_close <= 0) and prev_d8:
        with contextlib.suppress(Exception):
            for db in reversed(md.get_daily_bars(ts_code, prev_d8, limit=3, adjust="raw") or []):
                if (bd := norm_date8(db.get("date") or db.get("trade_date"))) and bd < d8 and (c := _finite(db.get("close"))) and c > 0:
                    pre_close = c
                    break
    if (pre_close is None or pre_close <= 0) and not ((pre_close := _finite(bars[0].get("open")) or _finite(bars[0].get("close"))) and pre_close > 0):
        return None
    pts: list[tuple[int, float, float]] = []
    first_open_pt: tuple[int, float] | None = None
    for b in bars:
        hm, c = _extract_bar_hhmm(b), _finite(b.get("close"))
        if 925 <= hm <= 1505 and c is not None and c > 0:
            if 925 <= hm <= 935 and (o := _finite(b.get("open"))) and o > 0 and (first_open_pt is None or hm < first_open_pt[0]):
                first_open_pt = (hm, o)
            pts.append((hm, c, max(0.0, _finite(b.get("amount")) or 0.0)))
    if not pts:
        return None
    pts.sort(key=lambda x: x[0])
    if first_open_pt is not None and pts[0][0] > 930:
        pts.insert(0, (930, first_open_pt[1], 0.0))
    pct_by_slot, cum_amt_by_slot, idx, n, last_c, cum_amt = {}, {}, 0, len(pts), None, 0.0
    for slot in _SLOTS_5M:
        while idx < n and pts[idx][0] <= slot:
            last_c, cum_amt = pts[idx][1], cum_amt + pts[idx][2]
            idx += 1
        if last_c is not None:
            pct_by_slot[slot], cum_amt_by_slot[slot] = round((last_c / pre_close - 1.0) * 100.0, 4), cum_amt
    return pct_by_slot, cum_amt_by_slot

def _synthesize_day_bundle(md: Any, sid: str, d8: str, *, cancel_event: threading.Event | None = None) -> dict[str, Any] | None:
    """基于 T-1 amv_board.db + md 当日历史分钟线，因果合成全天 5m 帧与逐股回报矩阵。"""
    iso = date8_to_iso(d8)
    cancelled = lambda: cancel_event is not None and cancel_event.is_set()
    if cancelled():
        return None
    if not is_replay_trading_date(md, d8) or not (base := _load_t1_baseline(md, d8)):
        return {"ok": False, "date": d8, "iso": iso, "base_date": "", "base_total": 0.0, "frames": [], "frame_ts": []}
    prev_d8, has_real_mc = norm_date8(base["base_date"]), hasattr(md, "mem_cache")
    stock_pcts, stock_amts, core_list, miss_5m = {}, {}, list(base["core_stocks"]), [0]
    prev_closes = _batch_load_prev_closes(md, core_list, d8, prev_d8)
    probe_n = min(5, len(core_list)) if has_real_mc else len(core_list)

    def _fetch_one(s6_item: str, *, skip_5m: bool, counter: list[int] | None = None) -> tuple[str, Any]:
        if cancelled() or not (ts_item := _stock6_to_ts(s6_item)):
            return s6_item, None
        return s6_item, _fetch_stock_5m_grid(md, ts_item, d8, prev_d8, sid, skip_5m=skip_5m, miss_5m_counter=counter, pre_close_hint=prev_closes.get(s6_item))
    for s6 in core_list[:probe_n]:
        if cancelled():
            return None
        if (grid := _fetch_one(s6, skip_5m=False, counter=miss_5m if has_real_mc else None)[1]) is not None:
            stock_pcts[s6], stock_amts[s6] = grid
    if rest := core_list[probe_n:]:
        skip_rest = has_real_mc and miss_5m[0] >= probe_n
        batch_1m_fn = getattr(getattr(md, "mem_cache", None), "batch_load_1m_days", None) if skip_rest else None
        if callable(batch_1m_fn):
            for i in range(0, len(rest), 160):
                if cancelled():
                    return None
                chunk_s6 = rest[i: i + 160]
                if chunk_ts := [ts for s6_c in chunk_s6 if (ts := _stock6_to_ts(s6_c))]:
                    with contextlib.suppress(Exception):
                        batch_1m_fn(sid, chunk_ts, [d8])
                for s6_c in chunk_s6:
                    if cancelled():
                        return None
                    if (grid := _fetch_one(s6_c, skip_5m=True)[1]) is not None:
                        stock_pcts[s6_c], stock_amts[s6_c] = grid
        else:
            with contextlib.ExitStack() as stack:
                results = (
                    stack.enter_context(ThreadPoolExecutor(max_workers=6, thread_name_prefix="sim-amv")).map(lambda x: _fetch_one(x, skip_5m=skip_rest), rest)
                    if (has_real_mc and len(rest) >= 16)
                    else (_fetch_one(x, skip_5m=skip_rest) for x in rest)
                )
                for s6_item, grid in results:
                    if cancelled():
                        return None
                    if grid is not None:
                        stock_pcts[s6_item], stock_amts[s6_item] = grid
    idx_codes = (*IDX_CODES_6, "880008.SH")
    if has_real_mc and callable(bfn_idx := getattr(getattr(md, "mem_cache", None), "batch_load_1m_days", None)):
        with contextlib.suppress(Exception):
            bfn_idx(sid, list(idx_codes), [d8])
    idx_grids: dict[str, dict[int, float]] = {}
    for ic in idx_codes:
        if cancelled():
            return None
        if (grid := _fetch_stock_5m_grid(md, ic, d8, prev_d8, sid, skip_5m=has_real_mc)) is not None:
            idx_grids[ic] = grid[0]
    all_a_grid, sectors_meta, sector_stocks, base_total = idx_grids.get("880008.SH") or {}, base["sectors"], base["sector_stocks"], float(base["base_total"])
    frames, frame_ts = [], []
    for slot in _SLOTS_5M:
        ts_str = f"{iso} {slot // 100:02d}:{slot % 100:02d}:00"
        boards_frame, sec_meta_slot, total_amt_slot, sum_cur_amv, sum_base_amv, any_real = {}, {}, 0.0, 0.0, 0.0, False
        for sc, smeta in sectors_meta.items():
            eq_vals, w_num, w_den, sec_amt = [], 0.0, 0.0, 0.0
            for s6, w_amv in (sector_stocks.get(sc) or ()):
                if (p_map := stock_pcts.get(s6)) is not None and slot in p_map:
                    pv = p_map[slot]
                    eq_vals.append(pv)
                    w_num += w_amv * pv
                    w_den += w_amv
                    any_real = True
                if (a_map := stock_amts.get(s6)) is not None and slot in a_map:
                    sec_amt += a_map[slot]
            if eq_vals and w_den > 0:
                chg_e, chg_w = sum(eq_vals) / len(eq_vals), w_num / w_den
                amv_pct = chg_w
            elif slot in all_a_grid:
                chg_e = chg_w = amv_pct = all_a_grid[slot]
            else:
                continue
            b_amv = float(smeta["amv"])
            cur_amv = b_amv * (1.0 + amv_pct / 100.0)
            sum_base_amv += b_amv
            sum_cur_amv += cur_amv
            total_amt_slot += sec_amt
            sec_meta_slot[sc] = (sec_amt, cur_amv, b_amv)
            boards_frame[sc] = {"name": smeta["name"], "amv_pct": round(amv_pct, 4), "change_pct": round(chg_e, 4), "chg_e": round(chg_e, 4), "chg_w": round(chg_w, 4), "amt_share": 0.0}
        if not boards_frame and slot not in all_a_grid:
            continue
        all_pct = (sum_cur_amv / sum_base_amv - 1.0) * 100.0 if (sum_base_amv > 0 and any_real) else all_a_grid.get(slot, 0.0)
        all_cur_total = base_total * (1.0 + all_pct / 100.0)
        for sc, bd in boards_frame.items():
            sec_amt, cur_amv, b_amv = sec_meta_slot[sc]
            bd["amt_share"] = round((sec_amt / total_amt_slot if total_amt_slot > 0 else float(sectors_meta[sc]["share"])) * 100.0, 4)
            if all_cur_total > 0 and base_total > 0:
                bd["contrib"] = round((cur_amv / all_cur_total - b_amv / base_total) * 1000.0, 3)
        idx_chg = {ic: round(g[slot], 3) for ic in IDX_CODES_6 if (g := idx_grids.get(ic)) is not None and slot in g}
        frames.append({"ts": ts_str, "all": round(all_pct, 4), "boards": boards_frame, **({"idx_chg": idx_chg} if idx_chg else {})})
        frame_ts.append(ts_str)
    return {
        "ok": bool(frames), "date": d8, "iso": iso, "base_date": base["base_date"], "base_total": base_total,
        "frames": frames, "frame_ts": frame_ts, "stock_pcts": stock_pcts, "stock_amv": base["stock_amv"],
        "stock_state": base["stock_state"], "stock_to_sector": base["stock_to_sector"], "sectors_meta": sectors_meta,
    }

def _get_or_build_day(md: Any, sid: str, d8: str, *, cancel_event: threading.Event | None = None) -> dict[str, Any]:
    key = (str(sid or "default"), norm_date8(d8))
    while True:
        with _LOCK:
            if (hit := _DAY_CACHE.get(key)) is not None:
                return hit
            if (inflight := _INFLIGHT.get(key)) is None:
                inflight = _INFLIGHT[key] = threading.Event()
                is_owner = True
            else:
                is_owner = False
        if not is_owner:
            inflight.wait(timeout=12.0)
            with _LOCK:
                if (hit := _DAY_CACHE.get(key)) is not None:
                    return hit
            if cancel_event is not None and cancel_event.is_set():
                return {"ok": False, "cancelled": True, "date": key[1], "frames": []}
            continue
        try:
            if (bundle := _synthesize_day_bundle(md, key[0], key[1], cancel_event=cancel_event)) is None:
                return {"ok": False, "cancelled": True, "date": key[1], "frames": []}
            with _LOCK:
                if len(_DAY_CACHE) >= _CACHE_MAX_DAYS:
                    _DAY_CACHE.pop(next(iter(_DAY_CACHE)), None)
                _DAY_CACHE[key] = bundle
            return bundle
        finally:
            with _LOCK:
                _INFLIGHT.pop(key, None)
            inflight.set()

def preload_day(md: Any, sid: str, d8: str, half: str = "full", *, cancel_event: threading.Event | None = None) -> dict[str, Any]:
    d8_n, half_s = norm_date8(d8), str(half or "full")
    base = {"date": d8_n, "half": half_s, "frames": 0, "boards": 0, "stocks": 0}
    if not d8_n or md is None:
        return {"ok": False, "date": d8_n, "source": "none", "frames": 0, "boards": 0, "stocks": 0}
    try:
        bundle = _get_or_build_day(md, str(sid or "default"), d8_n, cancel_event=cancel_event)
        if bundle.get("cancelled"):
            return {**base, "ok": False, "cancelled": True, "source": "cancelled"}
        frames = bundle.get("frames") or []
        return {**base, "ok": bool(bundle.get("ok")), "source": "synth" if frames else "empty", "frames": len(frames), "boards": len(frames[-1].get("boards") or {}) if frames else 0, "stocks": len(bundle.get("stock_pcts") or {})}
    except Exception as exc:  # noqa: BLE001
        return {**base, "ok": False, "source": "error", "error": f"{type(exc).__name__}: {exc}"}

def _latest_frame_at(bundle: dict[str, Any], cutoff_ts: str) -> dict[str, Any] | None:
    if not (frames := bundle.get("frames") or []):
        return None
    if (ts_list := bundle.get("frame_ts")) and len(ts_list) == len(frames):
        return frames[idx] if (idx := bisect.bisect_right(ts_list, cutoff_ts) - 1) >= 0 else None
    return next((fr for fr in reversed(frames) if str(fr.get("ts") or "") <= cutoff_ts), None)

def _resolve_ctx(sim_ctx: Any) -> tuple[str, str, str, str, str] | None:
    if not (d8 := norm_date8(getattr(sim_ctx, "as_of_date", ""))):
        return None
    hms, sid, iso = _norm_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00"), str(getattr(sim_ctx, "session_id", None) or "default"), date8_to_iso(d8)
    return d8, hms, sid, iso, f"{iso} {hms}"

def _hydrate_real_frames(cut_real: list[dict[str, Any]], synth_frames: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    if not cut_real or not synth_frames:
        return [dict(fr) for fr in cut_real], False
    out, s_idx, s_len, hydrated_any = [], -1, len(synth_frames), False
    for rfr in cut_real:
        fr_out = dict(rfr)
        if not (isinstance(fr_out.get("boards"), dict) and fr_out["boards"]):
            rts = str(fr_out.get("ts") or "")
            while s_idx + 1 < s_len and str(synth_frames[s_idx + 1].get("ts") or "") <= rts:
                s_idx += 1
            if s_idx >= 0 and isinstance(sfr_boards := (sfr := synth_frames[s_idx]).get("boards"), dict) and sfr_boards:
                real_all, synth_all = _finite(fr_out.get("all")), _finite(sfr.get("all"))
                if real_all is None and synth_all is not None:
                    fr_out["all"] = real_all = synth_all
                use_ratio = real_all is not None and synth_all is not None and (100.0 + synth_all) > 1e-6
                ratio = ((100.0 + real_all) / (100.0 + synth_all)) if use_ratio else 1.0  # type: ignore[operator]
                fr_out["boards"] = {
                    sc: ({**bd, "amv_pct": round((100.0 + raw_amv) * ratio - 100.0, 4)} if (use_ratio and (raw_amv := _finite(bd.get("amv_pct"))) is not None) else dict(bd))
                    for sc, bd in sfr_boards.items() if isinstance(bd, dict)
                }
                hydrated_any = True
        out.append(fr_out)
    return out, hydrated_any

def build_sector_track_doc(md: Any, sim_ctx: Any, raw_panel_doc: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """构建回放态 `amv_live_sector_track` 文档（完整实盘帧直切；剥离 boards 的历史帧因果回填；缺失日因果合成）。"""
    if (resolved := _resolve_ctx(sim_ctx)) is None:
        return None
    d8, hms, sid, _iso, cutoff_ts = resolved
    sliced, meta_base, today_key, cut_real = {}, {}, None, []
    if isinstance(raw_panel_doc, dict):
        meta_base = dict(raw_panel_doc.get("meta") or {})
        if isinstance(src_dates := raw_panel_doc.get("dates"), dict):
            for dk, frames in src_dates.items():
                if not (dk8 := norm_date8(dk)) or dk8 > d8:
                    continue
                if dk8 < d8:
                    sliced[dk8] = frames
                elif isinstance(frames, list) and frames:
                    today_key = dk8
                    sliced[dk8] = cut_real = [fr for fr in frames if isinstance(fr, dict) and str(fr.get("ts") or "") <= cutoff_ts]
    in_session_real = [fr for fr in cut_real if len(hh := str(fr.get("ts") or "")[11:16]) == 5 and "09:30" <= hh <= "15:00"]
    synthesized = boards_synthesized = False
    source_tag = str(meta_base.get("source") or "sim:replay_track")
    if parse_hhmm(hms) >= 930 and not (in_session_real and all(isinstance(fr.get("boards"), dict) and bool(fr.get("boards")) for fr in in_session_real)):
        if all_frames := (_get_or_build_day(md, sid, d8).get("frames") or []):
            if in_session_real and today_key is not None:
                sliced[today_key], hydrated_any = _hydrate_real_frames(cut_real, all_frames)
                if hydrated_any:
                    synthesized = boards_synthesized = True
                    source_tag = "sim:replay_amv_hybrid"
            else:
                sliced[today_key or d8] = [fr for fr in all_frames if str(fr.get("ts") or "") <= cutoff_ts]
                synthesized = boards_synthesized = True
                source_tag = "sim:replay_amv_synth"
    return {"meta": {**meta_base, "replay": True, "as_of": cutoff_ts, "generated_at": cutoff_ts, "synthesized": synthesized, "boards_synthesized": boards_synthesized, "source": source_tag}, "dates": sliced} if sliced else None

def build_amv_live_sectors(md: Any, sim_ctx: Any) -> dict[str, Any]:
    if md is None or (resolved := _resolve_ctx(sim_ctx)) is None:
        return {}
    d8, hms, sid, _iso, cutoff_ts = resolved
    if parse_hhmm(hms) < 930:
        return {}
    bundle = _get_or_build_day(md, sid, d8)
    if (latest := _latest_frame_at(bundle, cutoff_ts)) is None:
        return {}
    all_pct, base_total = _finite(latest.get("all")), float(bundle.get("base_total") or 0.0)
    return {"all_amv": round(base_total * (1.0 + (all_pct or 0.0) / 100.0), 2) if base_total > 0 else None, "amv_pct": round(all_pct, 2) if all_pct is not None else None, "base_amv": round(base_total, 2) if base_total > 0 else None, "sectors": dict(latest.get("boards") or {})}

def build_amv_stocks_snapshot(md: Any, sim_ctx: Any) -> dict[str, Any] | None:
    """构建因果逐股 AMV 快照（供 `sim_amv_live` / `/api/p/amv/research` 消费）。"""
    if md is None or (resolved := _resolve_ctx(sim_ctx)) is None:
        return None
    d8, hms, sid, iso, cutoff_ts = resolved
    bundle = _get_or_build_day(md, sid, d8)
    if not (stock_amv := bundle.get("stock_amv") or {}):
        return None
    stock_state, stock_pcts, stock_to_sector = bundle.get("stock_state") or {}, bundle.get("stock_pcts") or {}, bundle.get("stock_to_sector") or {}
    latest_frame = _latest_frame_at(bundle, cutoff_ts)
    slot = _SLOTS_5M[idx] if (idx := bisect.bisect_right(_SLOTS_5M, parse_hhmm(hms)) - 1) >= 0 else 0
    boards_now = (latest_frame.get("boards") or {}) if latest_frame else {}
    all_pct_now = (_finite(latest_frame.get("all")) if latest_frame else None) or 0.0
    stocks_out: dict[str, tuple[float, float | None, float | None]] = {}
    total_amv = 0.0
    for s6, b_amv in stock_amv.items():
        if (pmap := stock_pcts.get(s6)) is not None and slot > 0 and slot in pmap:
            pct_val: float | None = pmap[slot]
        elif (sc := stock_to_sector.get(s6)) and sc in boards_now:
            pct_val = _finite(boards_now[sc].get("amv_pct"))
        else:
            pct_val = None
        cur_val = max(0.0, b_amv * (1.0 + (all_pct_now if pct_val is None else pct_val) / 100.0))
        al, sh = stock_state.get(s6) or (None, None)
        stocks_out[s6] = (cur_val, al, sh)
        total_amv += cur_val
    return {"date": iso, "asof": cutoff_ts, "all_amv": total_amv, "stocks": stocks_out, "source": "sim:replay_amv"} if total_amv > 0 else None
