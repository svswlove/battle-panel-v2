# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_amv.py · 回放态 0AMV 板块轨迹与指数贡献演变因果合成模块。

职责与红线：
- 严格只读：仅经 `md.ctx.db_read("amv_board.db")` 与 `md` 历史分钟线接口读取数据，
  严禁 `sqlite3.connect`、严禁网络请求、严禁写 `data/panel/`。
- 严格因果：基线（AMV / 占比 / 核芯成分股 / stock_state）仅取 `date < d8` 的 T-1 收盘数据；
  盘中每 5 分钟帧仅使用 `hhmm <= slot` 的历史分钟线前向填充，查询时按 `ts <= cutoff_ts` O(1) 切片，
  绝不泄露任何未来时点信息。
- 导出接口（供 `sim/replay.py` 与 `sim/replay_preload.py` 接线）：
  - `preload_day(md, sid, d8, half="full") -> dict`
  - `clear_cache(sid=None) -> None`
  - `build_sector_track_doc(md, sim_ctx, raw_panel_doc=None) -> dict | None`
  - `build_amv_live_sectors(md, sim_ctx) -> dict`
  - `build_amv_stocks_snapshot(md, sim_ctx) -> dict | None`
"""
from __future__ import annotations

import contextlib
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.plugins.sim.market_data import date8_to_iso, norm_date8, parse_hhmm

__all__ = [
    "build_amv_live_sectors",
    "build_amv_stocks_snapshot",
    "build_sector_track_doc",
    "clear_cache",
    "preload_day",
]

IDX_CODES_6: tuple[str, ...] = (
    "000001.SH",
    "399006.SZ",
    "000688.SH",
    "000300.SH",
    "000852.SH",
    "399303.SZ",
)
MAX_STOCKS_PER_SECTOR = 6
_CACHE_MAX_DAYS = 16

_LOCK = threading.RLock()
# key = (sid, d8) -> day_bundle dict
_DAY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
# key = (sid, d8) -> in-flight build completion event (prevents duplicate 539-stock builds)
_INFLIGHT: dict[tuple[str, str], threading.Event] = {}


def _slots_3m_max() -> list[int]:
    """标准 A 股盘中因果采样槽（步长 <= 3m，兼顾 5m K 线精确落点与前端 3m 断线口径）。

    上午 09:30..11:30 与下午 13:00..15:00 在每 5m 区间插入 +3m 中继点（09:30, 09:33, 09:35...），
    相邻间隔恒为 2m 或 3m（<= 3m 不触发 caliber.gapBreak 断线），午休 11:30->13:00 保留真实断口。
    """
    out: list[int] = []
    for start_m, end_m in ((9 * 60 + 30, 11 * 60 + 30), (13 * 60, 15 * 60)):
        m = start_m
        while m <= end_m:
            out.append((m // 60) * 100 + (m % 60))
            if m == end_m:
                break
            nxt = m + 3 if (m - start_m) % 5 == 0 else m + 2
            m = min(end_m, nxt)
    return out


_SLOTS_5M: tuple[int, ...] = tuple(_slots_3m_max())


def _hhmm_str(hhmm: int) -> str:
    return f"{hhmm // 100:02d}:{hhmm % 100:02d}"


def _norm_hms(raw: Any, default: str = "15:00:00") -> str:
    s = str(raw or "").strip()
    if not s:
        return default
    hm = parse_hhmm(s)
    hh, mm = max(0, min(23, hm // 100)), max(0, min(59, hm % 100))
    if len(s) >= 8 and s[2] == ":" and s[5] == ":" and s[6:8].isdigit():
        ss = max(0, min(59, int(s[6:8])))
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    return f"{hh:02d}:{mm:02d}:00"


def _stock6_to_ts(code: str) -> str:
    s = str(code or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("6", "9")):
            return f"{s}.SH"
        if s.startswith(("8", "4", "92")):
            return f"{s}.BJ"
        return f"{s}.SZ"
    return s


def _ts_to_stock6(code: str) -> str:
    s = str(code or "").strip().upper()
    if "." in s:
        return s.split(".", 1)[0]
    return s


def _finite(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _open_amv_db(md: Any) -> Any | None:
    ctx = getattr(md, "ctx", None)
    fn = getattr(ctx, "db_read", None) if ctx is not None else None
    if not callable(fn):
        return None
    try:
        return fn("amv_board.db")
    except Exception:  # noqa: BLE001
        return None


def clear_cache(sid: str | None = None) -> None:
    """清理内存缓存（会话停止或单测隔离时调用）。"""
    with _LOCK:
        if sid is None:
            _DAY_CACHE.clear()
            return
        sid_s = str(sid)
        for k in [k for k in _DAY_CACHE if k[0] == sid_s]:
            _DAY_CACHE.pop(k, None)


def _load_t1_baseline(md: Any, d8: str) -> dict[str, Any] | None:
    """从 amv_board.db 严格读取 date < d8 的 T-1 基线（零未来泄露）。"""
    iso = date8_to_iso(d8)
    if not iso:
        return None
    conn = _open_amv_db(md)
    if conn is None:
        return None
    try:
        with contextlib.closing(conn):
            row = conn.execute(
                "SELECT date, total FROM daily_total WHERE date < ? AND total IS NOT NULL ORDER BY date DESC LIMIT 1",
                (iso,),
            ).fetchone()
            if not row or not row[0] or not row[1]:
                return None
            base_date = str(row[0])
            base_total = float(row[1])
            if base_total <= 0:
                return None

            sectors: dict[str, dict[str, Any]] = {}
            for code, name, amv, share in conn.execute(
                "SELECT code, name, amv, share FROM sector_daily "
                "WHERE date = ? AND level = 'L2' AND code <> 'BK9999'",
                (base_date,),
            ):
                amv_f = _finite(amv)
                share_f = _finite(share)
                if amv_f is None or amv_f <= 0:
                    continue
                sectors[str(code)] = {
                    "code": str(code),
                    "name": str(name or code),
                    "amv": amv_f,
                    "share": share_f if share_f is not None else (amv_f / base_total),
                }

            sector_stocks: dict[str, list[tuple[str, float]]] = {}
            stock_to_sector: dict[str, str] = {}
            core_stocks: set[str] = set()
            if sectors:
                for sec_code, stk_code, amt, _rk in conn.execute(
                    "SELECT sector_code, stock_code, amt, rank FROM stock_top "
                    "WHERE date = ? ORDER BY sector_code, rank ASC",
                    (base_date,),
                ):
                    sc = str(sec_code or "")
                    if sc not in sectors:
                        continue
                    lst = sector_stocks.setdefault(sc, [])
                    if len(lst) >= MAX_STOCKS_PER_SECTOR:
                        continue
                    s6 = _ts_to_stock6(str(stk_code or ""))
                    if not s6:
                        continue
                    w = _finite(amt) or 1.0
                    lst.append((s6, max(w, 1.0)))
                    core_stocks.add(s6)
                    if s6 not in stock_to_sector:
                        stock_to_sector[s6] = sc

            # 加载全市场 T-1 stock_amv & stock_state，供 sim_amv_live (research) 合成逐股快照
            stock_amv: dict[str, float] = {}
            for s, a in conn.execute(
                "SELECT stock, amv FROM stock_amv WHERE date = ? AND amv IS NOT NULL AND amv > 0",
                (base_date,),
            ):
                af = _finite(a)
                if af and af > 0:
                    stock_amv[str(s)] = af

            stock_state: dict[str, tuple[float | None, float | None]] = {}
            try:
                for s, al, sh in conn.execute(
                    "SELECT stock, alive, sh FROM stock_state WHERE date = ?",
                    (base_date,),
                ):
                    stock_state[str(s)] = (_finite(al), _finite(sh))
            except Exception:  # noqa: BLE001
                pass

            return {
                "base_date": base_date,
                "base_total": base_total,
                "sectors": sectors,
                "sector_stocks": sector_stocks,
                "stock_to_sector": stock_to_sector,
                "core_stocks": sorted(core_stocks),
                "stock_amv": stock_amv,
                "stock_state": stock_state,
            }
    except Exception:  # noqa: BLE001
        return None


def _extract_bar_hhmm(bar: dict[str, Any]) -> int:
    for key in ("t", "time", "datetime", "hhmm"):
        val = bar.get(key)
        if val is not None:
            s = str(val).strip()
            if len(s) >= 16 and (s[10] == " " or s[10] == "T"):
                s = s[11:16]
            hm = parse_hhmm(s)
            if hm > 0:
                return hm
    return 0


def _fetch_stock_5m_grid(
    md: Any,
    ts_code: str,
    d8: str,
    prev_d8: str,
    sid: str,
    *,
    skip_5m: bool = False,
    miss_5m_counter: list[int] | None = None,
) -> tuple[dict[int, float], dict[int, float]] | None:
    """提取单股/单指数当日 5 分钟槽位 (pct_by_slot, cum_amt_by_slot)，严格仅用当日及之前数据。"""
    pack = None
    bars: list[Any] = []
    if not skip_5m:
        try:
            pack = md.get_intraday_bars(ts_code, d8, as_of_time="15:00:00", freq="5m", session_id=sid)
        except Exception:  # noqa: BLE001
            pack = None
        bars = (pack or {}).get("bars") or []
        if miss_5m_counter is not None:
            if bars:
                miss_5m_counter[0] = 0
            else:
                miss_5m_counter[0] += 1
    if not bars:
        try:
            pack = md.get_intraday_bars(ts_code, d8, as_of_time="15:00:00", freq="auto", session_id=sid)
            bars = (pack or {}).get("bars") or []
        except Exception:  # noqa: BLE001
            bars = []
    if not bars:
        return None

    pre_close = _finite((pack or {}).get("prev_close"))
    if pre_close is None or pre_close <= 0:
        try:
            dbars = md.get_daily_bars(ts_code, prev_d8 or d8, limit=3, adjust="raw") if prev_d8 else []
            for db in reversed(dbars or []):
                bd = norm_date8(db.get("date") or db.get("trade_date"))
                if bd and bd < d8:
                    c = _finite(db.get("close"))
                    if c and c > 0:
                        pre_close = c
                        break
        except Exception:  # noqa: BLE001
            pass
    if pre_close is None or pre_close <= 0:
        first_o = _finite(bars[0].get("open")) or _finite(bars[0].get("close"))
        if first_o and first_o > 0:
            pre_close = first_o
        else:
            return None

    # 聚合到盘中采样槽（仅使用 <= slot 的点，前向填充；09:30 仅用早盘首根 <=09:35 bar 的开盘价，零未来成交额泄露）
    pts: list[tuple[int, float, float]] = []
    first_open_pt: tuple[int, float] | None = None
    for b in bars:
        hm = _extract_bar_hhmm(b)
        c = _finite(b.get("close"))
        if hm < 925 or hm > 1505 or c is None or c <= 0:
            continue
        if 925 <= hm <= 935:
            o = _finite(b.get("open"))
            if o is not None and o > 0 and (first_open_pt is None or hm < first_open_pt[0]):
                first_open_pt = (hm, o)
        amt = _finite(b.get("amount")) or 0.0
        pts.append((hm, c, max(0.0, amt)))
    if not pts:
        return None
    pts.sort(key=lambda x: x[0])
    if first_open_pt is not None and pts[0][0] > 930:
        pts.insert(0, (930, first_open_pt[1], 0.0))

    pct_by_slot: dict[int, float] = {}
    cum_amt_by_slot: dict[int, float] = {}
    idx = 0
    n = len(pts)
    last_c: float | None = None
    cum_amt = 0.0
    for slot in _SLOTS_5M:
        while idx < n and pts[idx][0] <= slot:
            last_c = pts[idx][1]
            cum_amt += pts[idx][2]
            idx += 1
        if last_c is not None:
            pct_by_slot[slot] = round((last_c / pre_close - 1.0) * 100.0, 4)
            cum_amt_by_slot[slot] = cum_amt
    return pct_by_slot, cum_amt_by_slot


def _synthesize_day_bundle(
    md: Any,
    sid: str,
    d8: str,
    *,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any] | None:
    """基于 T-1 amv_board.db + md 当日历史分钟线，因果合成全天 5m 帧与逐股回报矩阵。"""
    iso = date8_to_iso(d8)
    if cancel_event is not None and cancel_event.is_set():
        return None
    base = _load_t1_baseline(md, d8)
    if not base:
        return {
            "ok": False,
            "date": d8,
            "iso": iso,
            "base_date": "",
            "base_total": 0.0,
            "frames": [],
            "stock_pcts": {},
            "stock_amv": {},
            "stock_state": {},
            "stock_to_sector": {},
            "sectors_meta": {},
        }

    prev_d8 = norm_date8(base["base_date"])
    # 1. 拉取核心成分股 5m 网格（实盘 SimMarketData 先探测 5 只判 5m 覆盖，再并发读取加速）
    stock_pcts: dict[str, dict[int, float]] = {}
    stock_amts: dict[str, dict[int, float]] = {}
    has_real_mc = hasattr(md, "mem_cache")
    core_list = list(base["core_stocks"])
    miss_5m = [0]
    probe_n = min(5, len(core_list)) if has_real_mc else len(core_list)
    for s6 in core_list[:probe_n]:
        if cancel_event is not None and cancel_event.is_set():
            return None
        ts = _stock6_to_ts(s6)
        if not ts:
            continue
        grid = _fetch_stock_5m_grid(
            md,
            ts,
            d8,
            prev_d8,
            sid,
            skip_5m=False,
            miss_5m_counter=miss_5m if has_real_mc else None,
        )
        if grid is not None:
            stock_pcts[s6] = grid[0]
            stock_amts[s6] = grid[1]

    rest_stocks = core_list[probe_n:]
    if rest_stocks:
        skip_5m_rest = has_real_mc and miss_5m[0] >= probe_n
        if has_real_mc and len(rest_stocks) >= 16:
            def _fetch_one(s6_item: str) -> tuple[str, tuple[dict[int, float], dict[int, float]] | None]:
                if cancel_event is not None and cancel_event.is_set():
                    return s6_item, None
                ts_item = _stock6_to_ts(s6_item)
                if not ts_item:
                    return s6_item, None
                return s6_item, _fetch_stock_5m_grid(md, ts_item, d8, prev_d8, sid, skip_5m=skip_5m_rest)

            with ThreadPoolExecutor(max_workers=6, thread_name_prefix="sim-amv") as pool:
                for s6_item, grid in pool.map(_fetch_one, rest_stocks):
                    if cancel_event is not None and cancel_event.is_set():
                        return None
                    if grid is not None:
                        stock_pcts[s6_item] = grid[0]
                        stock_amts[s6_item] = grid[1]
        else:
            for s6 in rest_stocks:
                if cancel_event is not None and cancel_event.is_set():
                    return None
                ts = _stock6_to_ts(s6)
                if not ts:
                    continue
                grid = _fetch_stock_5m_grid(md, ts, d8, prev_d8, sid, skip_5m=skip_5m_rest)
                if grid is not None:
                    stock_pcts[s6] = grid[0]
                    stock_amts[s6] = grid[1]

    # 2. 拉取 6 大核心指数 + 全A 880008.SH 的 5m 涨跌网格
    idx_grids: dict[str, dict[int, float]] = {}
    for ic in (*IDX_CODES_6, "880008.SH"):
        if cancel_event is not None and cancel_event.is_set():
            return None
        grid = _fetch_stock_5m_grid(md, ic, d8, prev_d8, sid, skip_5m=has_real_mc)
        if grid is not None:
            idx_grids[ic] = grid[0]

    all_a_grid = idx_grids.get("880008.SH") or {}
    sectors_meta = base["sectors"]
    sector_stocks = base["sector_stocks"]
    base_total = float(base["base_total"])

    frames: list[dict[str, Any]] = []
    for slot in _SLOTS_5M:
        hm_s = _hhmm_str(slot)
        ts_str = f"{iso} {hm_s}:00"
        boards_frame: dict[str, dict[str, Any]] = {}
        sec_amt_raw: dict[str, float] = {}
        total_amt_slot = 0.0
        sum_cur_amv = 0.0
        sum_base_amv = 0.0
        any_real_stock = False

        for sc, smeta in sectors_meta.items():
            members = sector_stocks.get(sc) or []
            eq_vals: list[float] = []
            w_num = 0.0
            w_den = 0.0
            sec_amt = 0.0
            for s6, w_amv in members:
                p_map = stock_pcts.get(s6)
                if p_map is not None and slot in p_map:
                    pv = p_map[slot]
                    eq_vals.append(pv)
                    w_num += w_amv * pv
                    w_den += w_amv
                    any_real_stock = True
                a_map = stock_amts.get(s6)
                if a_map is not None and slot in a_map:
                    sec_amt += a_map[slot]

            if eq_vals and w_den > 0:
                chg_e = sum(eq_vals) / len(eq_vals)
                chg_w = w_num / w_den
                amv_pct = chg_w
            elif slot in all_a_grid:
                chg_e = all_a_grid[slot]
                chg_w = chg_e
                amv_pct = chg_e
            else:
                continue

            b_amv = float(smeta["amv"])
            cur_amv = b_amv * (1.0 + amv_pct / 100.0)
            sum_base_amv += b_amv
            sum_cur_amv += cur_amv
            sec_amt_raw[sc] = sec_amt
            total_amt_slot += sec_amt
            boards_frame[sc] = {
                "name": smeta["name"],
                "amv_pct": round(amv_pct, 4),
                "change_pct": round(chg_e, 4),
                "chg_e": round(chg_e, 4),
                "chg_w": round(chg_w, 4),
                "amt_share": 0.0,
                "_cur_amv": cur_amv,
                "_base_amv": b_amv,
            }

        if not boards_frame and slot not in all_a_grid:
            continue

        if sum_base_amv > 0 and any_real_stock:
            all_pct = (sum_cur_amv / sum_base_amv - 1.0) * 100.0
            all_cur_total = base_total * (1.0 + all_pct / 100.0)
        elif slot in all_a_grid:
            all_pct = all_a_grid[slot]
            all_cur_total = base_total * (1.0 + all_pct / 100.0)
        else:
            all_pct = 0.0
            all_cur_total = base_total

        for sc, bd in boards_frame.items():
            if total_amt_slot > 0:
                bd["amt_share"] = round(sec_amt_raw.get(sc, 0.0) / total_amt_slot * 100.0, 4)
            else:
                bd["amt_share"] = round(float(sectors_meta[sc]["share"]) * 100.0, 4)
            cur_amv = float(bd.pop("_cur_amv"))
            b_amv = float(bd.pop("_base_amv"))
            if all_cur_total > 0 and base_total > 0:
                bd["contrib"] = round((cur_amv / all_cur_total - b_amv / base_total) * 1000.0, 3)

        idx_chg: dict[str, float] = {}
        for ic in IDX_CODES_6:
            g = idx_grids.get(ic)
            if g is not None and slot in g:
                idx_chg[ic] = round(g[slot], 3)

        frame: dict[str, Any] = {
            "ts": ts_str,
            "all": round(all_pct, 4),
            "boards": boards_frame,
        }
        if idx_chg:
            frame["idx_chg"] = idx_chg
        frames.append(frame)

    return {
        "ok": bool(frames),
        "date": d8,
        "iso": iso,
        "base_date": base["base_date"],
        "base_total": base_total,
        "frames": frames,
        "stock_pcts": stock_pcts,
        "stock_amv": base["stock_amv"],
        "stock_state": base["stock_state"],
        "stock_to_sector": base["stock_to_sector"],
        "sectors_meta": sectors_meta,
    }


def _get_or_build_day(
    md: Any,
    sid: str,
    d8: str,
    *,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    key = (str(sid or "default"), norm_date8(d8))
    while True:
        with _LOCK:
            hit = _DAY_CACHE.get(key)
            if hit is not None:
                return hit
            inflight = _INFLIGHT.get(key)
            if inflight is None:
                inflight = threading.Event()
                _INFLIGHT[key] = inflight
                is_owner = True
            else:
                is_owner = False
        if not is_owner:
            inflight.wait(timeout=12.0)
            with _LOCK:
                hit = _DAY_CACHE.get(key)
                if hit is not None:
                    return hit
            if cancel_event is not None and cancel_event.is_set():
                return {"ok": False, "cancelled": True, "date": key[1], "frames": []}
            continue
        try:
            bundle = _synthesize_day_bundle(md, key[0], key[1], cancel_event=cancel_event)
            if bundle is None:
                return {"ok": False, "cancelled": True, "date": key[1], "frames": []}
            with _LOCK:
                if len(_DAY_CACHE) >= _CACHE_MAX_DAYS:
                    oldest = next(iter(_DAY_CACHE))
                    _DAY_CACHE.pop(oldest, None)
                _DAY_CACHE[key] = bundle
            return bundle
        finally:
            with _LOCK:
                _INFLIGHT.pop(key, None)
            inflight.set()


def preload_day(
    md: Any,
    sid: str,
    d8: str,
    half: str = "full",
    *,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """预热指定回放日的 0AMV 板块轨迹与逐股快照缓存（供 replay_preload 并行调用）。"""
    d8_n = norm_date8(d8)
    if not d8_n or md is None:
        return {"ok": False, "date": d8_n, "source": "none", "frames": 0, "boards": 0, "stocks": 0}
    try:
        bundle = _get_or_build_day(md, str(sid or "default"), d8_n, cancel_event=cancel_event)
        if bundle.get("cancelled"):
            return {"ok": False, "cancelled": True, "date": d8_n, "half": str(half or "full"), "source": "cancelled", "frames": 0, "boards": 0, "stocks": 0}
        frames = bundle.get("frames") or []
        boards = len(frames[-1].get("boards") or {}) if frames else 0
        return {
            "ok": bool(bundle.get("ok")),
            "date": d8_n,
            "half": str(half or "full"),
            "source": "synth" if frames else "empty",
            "frames": len(frames),
            "boards": boards,
            "stocks": len(bundle.get("stock_pcts") or {}),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "date": d8_n,
            "half": str(half or "full"),
            "source": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "frames": 0,
            "boards": 0,
            "stocks": 0,
        }


def _latest_slot_at(hms: str) -> int:
    hm = parse_hhmm(hms)
    best = 0
    for slot in _SLOTS_5M:
        if slot <= hm:
            best = slot
        else:
            break
    return best


def _in_session_ts(ts: Any) -> bool:
    hhmm = str(ts or "")[11:16]
    return len(hhmm) == 5 and "09:30" <= hhmm <= "15:00"


def _all_have_nonempty_boards(frames: list[dict[str, Any]]) -> bool:
    return bool(frames) and all(
        isinstance(fr.get("boards"), dict) and bool(fr.get("boards"))
        for fr in frames
    )


def _align_boards_to_all(
    sfr_boards: dict[str, dict[str, Any]],
    synth_all: float | None,
    real_all: float | None,
) -> dict[str, dict[str, Any]]:
    """将合成板块 boards 挂载到真实 1m 帧的 all 水平，严格保持相对份额 (1+amv)/(1+all) 与真实价格涨幅 chg_e/chg_w 不失真。"""
    use_ratio = (
        real_all is not None
        and synth_all is not None
        and (100.0 + synth_all) > 1e-6
    )
    ratio = ((100.0 + real_all) / (100.0 + synth_all)) if use_ratio else 1.0  # type: ignore[operator]
    out: dict[str, dict[str, Any]] = {}
    for sc, bd in sfr_boards.items():
        if not isinstance(bd, dict):
            continue
        item = dict(bd)
        if use_ratio:
            raw_amv = _finite(bd.get("amv_pct"))
            if raw_amv is not None:
                item["amv_pct"] = round((100.0 + raw_amv) * ratio - 100.0, 4)
        out[sc] = item
    return out


def _hydrate_real_frames(
    cut_real: list[dict[str, Any]],
    synth_frames: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """为缺失 boards 的真实历史轨迹帧因果回填合成板块数据（严守 sfr.ts <= rfr.ts，绝不修改输入与缓存）。"""
    if not cut_real or not synth_frames:
        return [dict(fr) for fr in cut_real], False
    out: list[dict[str, Any]] = []
    s_idx = -1
    s_len = len(synth_frames)
    hydrated_any = False
    for rfr in cut_real:
        fr_out = dict(rfr)
        existing_boards = fr_out.get("boards")
        if isinstance(existing_boards, dict) and existing_boards:
            out.append(fr_out)
            continue
        rts = str(fr_out.get("ts") or "")
        while s_idx + 1 < s_len and str(synth_frames[s_idx + 1].get("ts") or "") <= rts:
            s_idx += 1
        if s_idx >= 0:
            sfr = synth_frames[s_idx]
            sfr_boards = sfr.get("boards")
            if isinstance(sfr_boards, dict) and sfr_boards:
                real_all = _finite(fr_out.get("all"))
                synth_all = _finite(sfr.get("all"))
                if real_all is None and synth_all is not None:
                    fr_out["all"] = synth_all
                    real_all = synth_all
                fr_out["boards"] = _align_boards_to_all(sfr_boards, synth_all, real_all)
                hydrated_any = True
        out.append(fr_out)
    return out, hydrated_any


def build_sector_track_doc(
    md: Any,
    sim_ctx: Any,
    raw_panel_doc: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """构建回放态 `amv_live_sector_track` 文档（完整实盘帧直切；剥离 boards 的历史帧因果回填；缺失日因果合成）。"""
    d8 = norm_date8(getattr(sim_ctx, "as_of_date", ""))
    if not d8:
        return None
    hms = _norm_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00")
    sid = str(getattr(sim_ctx, "session_id", None) or "default")
    iso = date8_to_iso(d8)
    cutoff_ts = f"{iso} {hms}"
    hm_now = parse_hhmm(hms)

    sliced: dict[str, Any] = {}
    meta_base: dict[str, Any] = {}
    today_key: str | None = None
    cut_real: list[dict[str, Any]] = []
    if isinstance(raw_panel_doc, dict):
        meta_base = dict(raw_panel_doc.get("meta") or {})
        src_dates = raw_panel_doc.get("dates")
        if isinstance(src_dates, dict):
            for dk, frames in src_dates.items():
                dk8 = norm_date8(dk)
                if not dk8 or dk8 > d8:
                    continue
                if dk8 < d8:
                    sliced[dk] = frames
                elif isinstance(frames, list) and frames:
                    today_key = dk
                    cut_real = [
                        fr for fr in frames
                        if isinstance(fr, dict) and str(fr.get("ts") or "") <= cutoff_ts
                    ]
                    sliced[dk] = cut_real

    in_session_real = [fr for fr in cut_real if _in_session_ts(fr.get("ts"))]
    synthesized = False
    boards_synthesized = False
    source_tag = str(meta_base.get("source") or "sim:replay_track")

    if hm_now >= 930:
        if in_session_real and _all_have_nonempty_boards(in_session_real):
            # 真实盘中快照已含完整 boards：严格截断，不触发合成
            pass
        elif in_session_real and today_key is not None:
            # 历史真实快照仅保留 {ts, all}（boards 已被滚存剥离）：保留真实 1m 帧并严格因果回填 boards
            bundle = _get_or_build_day(md, sid, d8)
            all_frames = bundle.get("frames") or []
            if all_frames:
                hydrated, hydrated_any = _hydrate_real_frames(cut_real, all_frames)
                sliced[today_key] = hydrated
                if hydrated_any:
                    synthesized = True
                    boards_synthesized = True
                    source_tag = "sim:replay_amv_hybrid"
        else:
            # 当日无盘中真实快照（或真实快照仅记录下午而当前在早盘）：完全因果合成
            bundle = _get_or_build_day(md, sid, d8)
            all_frames = bundle.get("frames") or []
            if all_frames:
                cut_frames = [fr for fr in all_frames if str(fr.get("ts") or "") <= cutoff_ts]
                sliced[today_key or d8] = cut_frames
                synthesized = True
                boards_synthesized = True
                source_tag = "sim:replay_amv_synth"

    if not sliced:
        return None

    meta_out = dict(meta_base)
    meta_out.update({
        "replay": True,
        "as_of": cutoff_ts,
        "generated_at": cutoff_ts,
        "synthesized": synthesized,
        "boards_synthesized": boards_synthesized,
        "source": source_tag,
    })
    return {"meta": meta_out, "dates": sliced}


def build_amv_live_sectors(md: Any, sim_ctx: Any) -> dict[str, Any]:
    """返回当前回放时点的全A AMV 与 L2 板块实时快照（供 `_build_amv_live_replay` 丰富 `all`/`sectors`）。"""
    d8 = norm_date8(getattr(sim_ctx, "as_of_date", ""))
    if not d8 or md is None:
        return {}
    hms = _norm_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00")
    sid = str(getattr(sim_ctx, "session_id", None) or "default")
    iso = date8_to_iso(d8)
    cutoff_ts = f"{iso} {hms}"

    bundle = _get_or_build_day(md, sid, d8)
    frames = bundle.get("frames") or []
    latest = None
    for fr in frames:
        if str(fr.get("ts") or "") <= cutoff_ts:
            latest = fr
        else:
            break
    if latest is None:
        return {}

    all_pct = _finite(latest.get("all"))
    base_total = float(bundle.get("base_total") or 0.0)
    cur_amv = round(base_total * (1.0 + (all_pct or 0.0) / 100.0), 2) if base_total > 0 else None
    return {
        "all_amv": cur_amv,
        "amv_pct": round(all_pct, 2) if all_pct is not None else None,
        "base_amv": round(base_total, 2) if base_total > 0 else None,
        "sectors": dict(latest.get("boards") or {}),
    }


def build_amv_stocks_snapshot(md: Any, sim_ctx: Any) -> dict[str, Any] | None:
    """构建因果逐股 AMV 快照（供 `sim_amv_live` / `ctx.amv_live.snapshot()` 及 `/api/p/amv/research` 消费）。"""
    d8 = norm_date8(getattr(sim_ctx, "as_of_date", ""))
    if not d8 or md is None:
        return None
    hms = _norm_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00")
    sid = str(getattr(sim_ctx, "session_id", None) or "default")
    iso = date8_to_iso(d8)
    cutoff_ts = f"{iso} {hms}"

    bundle = _get_or_build_day(md, sid, d8)
    stock_amv: dict[str, float] = bundle.get("stock_amv") or {}
    if not stock_amv:
        return None
    stock_state: dict[str, tuple[float | None, float | None]] = bundle.get("stock_state") or {}
    stock_pcts: dict[str, dict[int, float]] = bundle.get("stock_pcts") or {}
    stock_to_sector: dict[str, str] = bundle.get("stock_to_sector") or {}

    frames = bundle.get("frames") or []
    latest_frame = None
    for fr in frames:
        if str(fr.get("ts") or "") <= cutoff_ts:
            latest_frame = fr
        else:
            break

    slot = _latest_slot_at(hms)
    boards_now = (latest_frame.get("boards") or {}) if latest_frame else {}
    all_pct_now = _finite(latest_frame.get("all")) if latest_frame else 0.0
    if all_pct_now is None:
        all_pct_now = 0.0

    stocks_out: dict[str, tuple[float, float | None, float | None]] = {}
    total_amv = 0.0
    for s6, b_amv in stock_amv.items():
        pct_val: float | None = None
        pmap = stock_pcts.get(s6)
        if pmap is not None and slot > 0 and slot in pmap:
            pct_val = pmap[slot]
        else:
            sc = stock_to_sector.get(s6)
            if sc and sc in boards_now:
                pct_val = _finite(boards_now[sc].get("amv_pct"))
        if pct_val is None:
            pct_val = all_pct_now
        cur_val = max(0.0, b_amv * (1.0 + pct_val / 100.0))
        al, sh = stock_state.get(s6) or (None, None)
        stocks_out[s6] = (cur_val, al, sh)
        total_amv += cur_val

    if total_amv <= 0:
        return None
    return {
        "date": iso,
        "asof": cutoff_ts,
        "all_amv": total_amv,
        "stocks": stocks_out,
        "source": "sim:replay_amv",
    }
