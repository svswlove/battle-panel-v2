# -*- coding: utf-8 -*-
"""app/plugins/sim/dojo.py · 模式二：K 线训练道场引擎。

支持 7 大场景 + 自由标的/起始日、双盲脱敏/自由明牌/分时做 T 底仓、存档点回档、
道场条件单步进触发，以及 kline v2 / intraday 同构端点。
行情走 SimMarketData 受控通道，账本走 SimStore 封装。
"""
from __future__ import annotations

import copy
import datetime as _dt
import functools
import hashlib
import random
import uuid
from typing import Any

from app.plugins.sim import analytics as _analytics
from app.plugins.sim.etf_catalog import CURATED_LIQUID_STOCKS
from app.plugins.sim.market_data import (
    SimMarketData, build_instant_exec_bar, date8_to_iso, norm_date8, parse_hhmm,
)
from app.plugins.sim.matching import (
    audit_discipline, calc_limit_prices, compute_available_qty, compute_equity,
    evaluate_cond_orders, execute_order, normalize_ts_code, roll_to_date,
    round_price, sync_frozen_fields, sync_position_fields, universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str

__all__ = [
    "DOJO_SCENARIOS", "add_dojo_cond_order", "build_dojo_intraday", "build_dojo_kline",
    "build_dojo_view", "cancel_dojo_cond_order", "list_scenarios", "place_dojo_order",
    "restore_checkpoint", "reveal_session", "save_checkpoint", "start_session", "step_session",
]

_SCENARIO_KEYS = ("id", "name", "badge", "difficulty", "summary", "default_days", "unlimited", "multi_stock", "supports_intraday")
_SCENARIO_SPECS = (
    ("ice_rebound", "冰点反核", "情绪博弈", "中级", "情绪冰点或连续退潮后捕捉资金回流反核买点，练先手与止损边界。", 0, True, False, True),
    ("mainline_divergence", "主线分歧", "龙头承接", "进阶", "强势主线板块加速后的首次大分歧窗口，检验弱转强识别与仓位节奏。", 0, True, False, True),
    ("trend_hold", "主升格局", "防卖飞", "进阶", "趋势主升段震荡洗盘训练，克服盈利焦虑、用 MA5/结构止盈提升 MFE 捕获率。", 0, True, False, True),
    ("high_fade", "高位退潮逃生", "空仓大师", "地狱", "高位加速后遇退潮拐点；学会 PASS 空仓观望或果断止损，本场空仓避险可拿 S/A 高分！", 0, True, False, True),
    ("mistake_retest", "错题本匿名重考", "精准纠偏", "定制", "从个人错题本抽取真实亏损股并彻底双盲脱敏，和当年的自己正面复考对决！", 0, True, False, True),
    ("random_blind", "随机双盲", "全周期实战", "通用", "从历史行情库或在线 eltdx 随机抽取活跃标的与交易窗口，纯盘面与环境盲考。", 0, True, False, True),
    ("mainline_seat", "主线多票卡位训练", "选龙卡位", "旗舰", "强势板块启动日同屏盲选 4~6 只匿名候选股分配仓位，一键快进 5 日验真龙头与跟风分化！", 5, False, True, False),
)
DOJO_SCENARIOS: tuple[dict[str, Any], ...] = tuple(dict(zip(_SCENARIO_KEYS, r)) for r in _SCENARIO_SPECS)
_SCENARIO_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in DOJO_SCENARIOS}
_WARMUP_BARS, _DEFAULT_DAILY_DAYS, _DEFAULT_INTRADAY_DAYS = 60, 120, 20
_POST_REVEAL_BARS, _SYNTH_BASE_IDX, _INTRADAY_RECENT_DAYS = 15, 1000, 85
_SYNTH_BASE_DATE = _dt.date(2020, 1, 1)
_VALID_MODES: frozenset[str] = frozenset({"free", "blind", "intraday", "kline"})
_SLOTS_241: tuple[str, ...] = tuple(
    [f"{m // 60:02d}:{m % 60:02d}" for m in range(9 * 60 + 30, 11 * 60 + 31)]
    + [f"{m // 60:02d}:{m % 60:02d}" for m in range(13 * 60 + 1, 15 * 60 + 1)]
)
_SENTIMENT_SQL = {
    "ice_rebound": "stage IN ('冰点', '退潮', '分歧') OR zt_total <= 38 OR dt_total >= 15",
    "high_fade": "stage IN ('高潮', '退潮', '加速') OR zt_total >= 80",
}
_SECTOR_COL = {"mainline_seat": "d1", "mainline_divergence": "d5", "trend_hold": "d20"}

def _locked_dojo_uid(fn: Any) -> Any:
    """按道场宇宙 uid 串行化完整读改写事务，防止并发 /step 与 /order 互相覆写。"""
    @functools.wraps(fn)
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        with universe_lock(str(args[0] if args else kwargs.get("uid", ""))):
            return fn(*args, **kwargs)
    return _wrapped

def list_scenarios() -> list[dict[str, Any]]:
    """返回全部 7 种道场场景元数据副本。"""
    return [dict(s) for s in DOJO_SCENARIOS]

def _load_dojo_state(uid: str, store: SimStore, *, require_single: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")
    if require_single and dojo.get("multi_stock"):
        raise ValueError(f"宇宙 {uid} 不支持单票操作")
    return state, dojo

def _dojo_ctx(state: dict[str, Any], dojo: dict[str, Any]) -> tuple[str, str, bool, bool, bool, float, str, str]:
    blind, revealed = bool(dojo.get("blind", True)), bool(dojo.get("revealed", False))
    return (
        str(dojo.get("ts_code") or ""), str(dojo.get("alias_code") or "代号-X000"),
        blind, revealed, blind and not revealed, float(dojo.get("scale_factor") or 1.0),
        str(state.get("trade_date") or dojo.get("current_date") or ""),
        str(state.get("sim_time") or "15:00:00"),
    )

def _is_t0(state: dict[str, Any], dojo: dict[str, Any]) -> bool:
    rules = state.get("rules")
    return bool(dojo.get("t_plus_zero") or (isinstance(rules, dict) and rules.get("t_plus_zero")))

def _db_query(md: SimMarketData, db_name: str, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """通过 ctx.db_read 安全执行只读 SQL，异常时返回空列表。"""
    fn = getattr(getattr(md, "ctx", None), "db_read", None)
    if not callable(fn):
        return []
    conn = None
    try:
        conn = fn(db_name)
        return list(conn.execute(sql, params).fetchall()) if conn is not None else []
    except Exception:  # noqa: BLE001
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

def _make_alias(rng: random.Random, seed_hint: str = "") -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    if seed_hint:
        h = int(hashlib.sha256(seed_hint.encode("utf-8")).hexdigest()[:8], 16)
        return f"代号-{letters[h % len(letters)]}{100 + (h // 29) % 899}"
    return f"代号-{rng.choice(letters)}{rng.randint(100, 999)}"

def _synth_day(day_idx: int, *, iso: bool = False) -> str:
    return (_SYNTH_BASE_DATE + _dt.timedelta(days=max(0, int(day_idx)))).strftime("%Y-%m-%d" if iso else "%Y%m%d")

def _synth_day_str(day_idx: int) -> str:
    return _synth_day(day_idx, iso=True)

def _synth_day8(day_idx: int) -> str:
    return _synth_day(day_idx, iso=False)

def _scale_px(raw: float | None, scale: float, blind_active: bool) -> float | None:
    return None if raw is None else (round(float(raw) * scale, 2) if blind_active else round(float(raw), 3))

def _unscale_px(val: Any, ts_code: str, scale: float, blind_active: bool) -> float | None:
    if val is None or float(val) <= 0:
        return None
    fv = float(val)
    return round_price(fv / scale, ts_code) if (blind_active and scale > 0) else round_price(fv, ts_code)

def _cp_brief(cp: dict[str, Any]) -> dict[str, Any]:
    return {"id": cp["id"], "label": cp.get("label") or "", "day_index": cp.get("day_index"), "sim_time": cp.get("sim_time")}

def _mark_pos(state: dict[str, Any], ts_code: str, cur_date: str, last_raw: float) -> None:
    if last_raw > 0 and isinstance(pos := (state.get("positions") or {}).get(ts_code), dict):
        sync_position_fields(pos, cur_date, mark_price=last_raw, state=state)

def _append_equity_point(state: dict[str, Any], date8: str, sim_time: str, eq: dict[str, Any]) -> None:
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    state.setdefault("equity_curve", []).append({
        "date": date8, "time": sim_time, "equity": eq["equity"],
        "cash": eq["cash"], "market_value": eq["market_value"],
        "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
    })

def _account_dict(state: dict[str, Any], eq: dict[str, Any], *, detailed: bool = False) -> dict[str, Any]:
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    out: dict[str, Any] = {
        "initial_cash": round(init_cash, 2), "cash": eq["cash"],
        "market_value": eq["market_value"], "equity": eq["equity"],
        "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
        "position_ratio": eq["position_ratio"],
    }
    if detailed:
        frozen_c = round(float(state.get("frozen_cash") or 0.0), 2)
        out.update({
            "frozen_cash": frozen_c, "available_cash": round(max(0.0, float(eq["cash"]) - frozen_c), 2),
            "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
        })
    return out

def _avail_5m_codes(md: SimMarketData) -> set[str]:
    pdir = md._get_parquet_dir("tdx_5m")  # noqa: SLF001
    if pdir is None:
        return set()
    try:
        return {s for p in pdir.glob("*.parquet") if len(s := p.stem.split(".")[0]) == 6 and s.isdigit()}
    except OSError:
        return set()

def _annotate_exec_pnl(execs: list[dict[str, Any]]) -> list[tuple[float | None, float | None]]:
    """为成交列表补齐单笔已实现盈亏（优先复用落盘字段，旧记录按轻量 FIFO 实时补算）。"""
    queues: dict[str, list[list[float]]] = {}
    out: list[tuple[float | None, float | None]] = []
    for ex in execs:
        side, code = str(ex.get("side") or "").upper(), str(ex.get("ts_code") or "")
        qty, amt, fee = int(ex.get("qty") or 0), float(ex.get("amount") or 0.0), float(ex.get("fee") or 0.0)
        q = queues.setdefault(code, [])
        if side == "BUY":
            if qty > 0:
                q.append([float(qty), (amt + fee) / qty if amt > 0 else float(ex.get("price") or 0.0)])
            out.append((None, None))
            continue
        rem, cost_closed = float(max(0, qty)), 0.0
        while rem > 0 and q:
            take = min(q[0][0], rem)
            cost_closed += take * q[0][1]
            q[0][0] -= take
            rem -= take
            if q[0][0] <= 1e-6:
                q.pop(0)
        saved_pnl, saved_pct = ex.get("realized_pnl"), ex.get("realized_pnl_pct")
        if saved_pnl is not None:
            rpnl = round(float(saved_pnl), 2)
            cb = float(ex.get("cost_basis") or cost_closed or 0.0)
            rpct = round(float(saved_pct), 2) if saved_pct is not None else (round(rpnl / cb * 100.0, 2) if cb > 0 else 0.0)
            out.append((rpnl, rpct))
        elif cost_closed > 0:
            rpnl = round((amt - fee) - cost_closed, 2)
            out.append((rpnl, round(rpnl / cost_closed * 100.0, 2)))
        else:
            out.append((None, None))
    return out

def _get_stock_kline_window(
    md: SimMarketData, ts_code: str, start_date: str, *,
    warmup: int = _WARMUP_BARS, forward: int | None = _DEFAULT_DAILY_DAYS + _POST_REVEAL_BARS,
    session_id: str = "dojo_sample",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (<= start_date 历史日线, > start_date 未来日线)，本地 DB 优先 + eltdx 在线补齐。"""
    code, s8 = normalize_ts_code(ts_code), norm_date8(start_date)
    hist = md.get_daily_bars(code, s8, limit=warmup, adjust="raw", strict_before=False, session_id=session_id)
    sql = "SELECT trade_date, open, high, low, close, vol, amount FROM kline WHERE ts_code = ? AND trade_date > ? ORDER BY trade_date ASC"
    rows = _db_query(md, "track_pool.db", sql if forward is None else sql + " LIMIT ?",
                     (code, s8) if forward is None else (code, s8, max(1, int(forward))))
    fut = [
        {"trade_date": norm_date8(td), "open": float(o), "high": float(h), "low": float(l), "close": float(c),
         "raw_open": float(o), "raw_high": float(h), "raw_low": float(l), "raw_close": float(c),
         "volume": float(vol or 0.0), "amount": float(amt or 0.0)}
        for td, o, h, l, c, vol, amt in rows if None not in (o, h, l, c)
    ]
    if (not hist or not fut) and md.mem_cache.has_hist_call():
        need = 2000 if forward is None else min(2000, max(540, md.mem_cache.trading_days_gap(s8) + warmup + int(forward) + 20))
        all_online = md.mem_cache.get_daily_pit(session_id, code, "20991231", limit=need, adjust="raw")
        if all_online:
            hist = hist or [b for b in all_online if b["trade_date"] <= s8][-warmup:]
            if not fut:
                all_fut = [b for b in all_online if b["trade_date"] > s8]
                fut = all_fut if forward is None else all_fut[: max(1, int(forward))]
    return hist, fut

def _is_zombie_flat_window(hist: list[dict[str, Any]], fut: list[dict[str, Any]]) -> bool:
    window = (hist[-5:] + fut[:12]) if fut else hist[-15:]
    if len(window) < 6:
        return False
    highs = [float(b.get("raw_high") or b.get("high") or 0.0) for b in window]
    lows = [v for b in window if (v := float(b.get("raw_low") or b.get("low") or 0.0)) > 0]
    closes = [v for b in window if (v := float(b.get("raw_close") or b.get("close") or 0.0)) > 0]
    if not highs or not lows or len(closes) < 5:
        return False
    rets = [abs(closes[i] / closes[i - 1] - 1.0) * 100.0 for i in range(1, len(closes)) if closes[i - 1] > 0]
    return ((max(highs) - min(lows)) / min(lows) * 100.0) < 4.5 or ((sum(rets) / len(rets)) if rets else 0.0) < 0.45

def _candidate_stocks_on_date(
    md: SimMarketData, date8: str, *, sector_code: str | None = None, limit: int = 40,
) -> list[dict[str, Any]]:
    """从 amv_board.db / track_pool.db / 在线高流动池取活跃候选股。"""
    d_iso = date8_to_iso(date8)
    if d_iso:
        sql = (
            "SELECT stock_code, stock_name, sector_code, amt, contrib, rank FROM stock_top WHERE sector_code = ? AND date = ? ORDER BY rank ASC LIMIT ?"
            if sector_code else
            "SELECT stock_code, stock_name, sector_code, amt, contrib, rank FROM stock_top WHERE date = ? ORDER BY amt DESC LIMIT ?"
        )
        rows = _db_query(md, "amv_board.db", sql, (sector_code, d_iso, limit) if sector_code else (d_iso, limit))
        seen: set[str] = set()
        out = []
        for sc, sn, secc, amt, contrib, rnk in rows:
            c6 = str(sc or "").strip().split(".")[0]
            if len(c6) == 6 and c6.isdigit() and c6 not in seen:
                seen.add(c6)
                ts = normalize_ts_code(c6)
                out.append({
                    "ts_code": ts, "code6": c6, "name": str(sn or "") or md.get_stock_name(ts),
                    "sector_code": str(secc or ""), "amt": float(amt or 0.0),
                    "contrib": float(contrib or 0.0), "rank": int(rnk or 99),
                })
        if out:
            return out

    def _mk(code: str, rank: int = 1) -> dict[str, Any] | None:
        nts = normalize_ts_code(code)
        return (
            {"ts_code": nts, "code6": nts.split(".")[0], "name": md.get_stock_name(nts) or nts,
             "sector_code": "", "amt": 0.0, "contrib": 0.0, "rank": rank}
            if nts else None
        )
    tp_rows = _db_query(md, "track_pool.db", "SELECT DISTINCT ts_code FROM kline WHERE trade_date = ? LIMIT ?", (norm_date8(date8), limit))
    tp_rows = tp_rows or _db_query(md, "track_pool.db", "SELECT DISTINCT ts_code FROM kline LIMIT ?", (limit,))
    if tp_rows:
        return [it for (ts,) in tp_rows if (it := _mk(str(ts or "")))]
    if md.mem_cache.has_hist_call():
        pool = (md.mem_cache.get_hs300_members() or list(CURATED_LIQUID_STOCKS))[:limit]
        return [it for idx, code in enumerate(pool) if (it := _mk(code, idx + 1))]
    return []

def _sector_name_lookup(md: SimMarketData, sector_code: str, date8: str) -> str:
    if not sector_code:
        return ""
    rows = _db_query(md, "amv_board.db", "SELECT name FROM sector_daily WHERE code = ? AND date <= ? ORDER BY date DESC LIMIT 1", (sector_code, date8_to_iso(date8)))
    return str(rows[0][0]) if rows and rows[0][0] else ""

def _pick_dates_for_scenario(
    md: SimMarketData, scenario: str, rng: random.Random, *,
    min_forward: int = 10, prefer_recent_days: int | None = None,
) -> list[tuple[str, str, str]]:
    """返回候选 [(date8, sector_code, sector_name), ...]。"""
    all_dates = md.list_trading_dates() or [
        d for (r,) in _db_query(md, "track_pool.db", "SELECT DISTINCT trade_date FROM kline ORDER BY trade_date ASC") if (d := norm_date8(r))
    ]
    if not all_dates:
        return []
    dojo_win = md.detect_data_windows().get("dojo_2y") or {}
    if dojo_win.get("available") and dojo_win.get("start") and dojo_win.get("end"):
        scoped = [d for d in all_dates if dojo_win["start"] <= d <= dojo_win["end"]]
        if len(scoped) >= 5:
            all_dates = scoped
    eff_fwd = max(1, int(min_forward))
    if len(all_dates) <= eff_fwd + _WARMUP_BARS:
        eff_fwd = min(eff_fwd, max(2, len(all_dates) // 3))
    usable = all_dates[:-eff_fwd] if len(all_dates) > eff_fwd + 2 else (all_dates[:-1] if len(all_dates) > 1 else all_dates)
    usable = usable[_WARMUP_BARS:] if len(usable) > _WARMUP_BARS + 20 else (usable[15:] if len(usable) > 25 else usable)
    usable_set = set(usable)
    recent_set = set(usable[-int(prefer_recent_days):]) if (prefer_recent_days and prefer_recent_days > 0 and usable) else set()
    candidates: list[tuple[str, str, str]] = []
    if scenario in _SENTIMENT_SQL and usable:
        rows = _db_query(md, "track_pool.db", f"SELECT trade_date FROM sentiment WHERE trade_date <= ? AND ({_SENTIMENT_SQL[scenario]}) ORDER BY trade_date DESC LIMIT 480", (usable[-1],))
        candidates.extend((d8, "", "") for (td,) in rows if (d8 := norm_date8(td)) in usable_set)
    if scenario in _SECTOR_COL and usable:
        col = _SECTOR_COL[scenario]
        rows = _db_query(md, "amv_board.db", f"SELECT date, code, name FROM sector_daily WHERE date >= ? AND date <= ? AND level = 'L2' AND rank <= 20 AND {col} > 0 ORDER BY {col} DESC LIMIT 480", (date8_to_iso(usable[0]), date8_to_iso(usable[-1])))
        candidates.extend((d8, str(sc or ""), str(sn or "")) for dt_iso, sc, sn in rows if (d8 := norm_date8(dt_iso)) in usable_set)
    is_fallback = not candidates
    if is_fallback:
        candidates = [(d, "", "") for d in usable]
    if recent_set:
        rec, old = [c for c in candidates if c[0] in recent_set], [c for c in candidates if c[0] not in recent_set]
        rng.shuffle(rec)
        rng.shuffle(old)
        return (rec[:40] + old[:20]) if is_fallback else (rec + old)
    rng.shuffle(candidates)
    return candidates[:40] if is_fallback else candidates

def _matches_scenario_pattern(scenario: str, hist: list[dict[str, Any]], fut: list[dict[str, Any]]) -> bool:
    if not hist or not fut:
        return False
    closes = [float(b["raw_close"]) for b in hist]
    if len(closes) < 5:
        return True
    if (c_now := closes[-1]) <= 0:
        return False
    if scenario == "high_fade" and len(closes) >= 12:
        return (c_now / closes[-10] - 1.0) * 100.0 >= 8.0
    if scenario == "trend_hold" and len(closes) >= 15:
        return c_now >= (sum(closes[-10:]) / 10.0) * 0.98
    if scenario == "ice_rebound" and len(closes) >= 8:
        return (c_now / max(closes[-6:]) - 1.0) * 100.0 <= -2.0
    return True

def _make_single_case(
    code: str, name: str, hist: list[dict[str, Any]], fut: list[dict[str, Any]], *,
    unlimited: bool, target_days: int, min_fut_slice: int = 1,
    sector_code: str = "", sector_name: str = "", mistake_id: str = "",
    mistake_orig_pnl_pct: float | None = None, mistake_tags: list[str] | None = None,
) -> dict[str, Any]:
    actual_start, fut_dates = hist[-1]["trade_date"], [b["trade_date"] for b in fut]
    return {
        "ts_code": code, "name": name, "sector_code": sector_code, "sector_name": sector_name,
        "start_date": actual_start,
        "run_dates": ([actual_start] + fut_dates) if unlimited else ([actual_start] + fut_dates[: max(min_fut_slice, target_days - 1)]),
        "all_future_dates": fut_dates,
        "anchor_raw_close": float(hist[-1]["raw_close"]),
        "prev_raw_close": float(hist[-2]["raw_close"]) if len(hist) >= 2 else float(hist[-1]["raw_open"]),
        "mistake_id": mistake_id, "mistake_orig_pnl_pct": mistake_orig_pnl_pct,
        "mistake_tags": list(mistake_tags or []), "fallback_note": "",
    }

def _build_explicit_stock_case(
    md: SimMarketData, ts_code: str, start_date: str | None, rng: random.Random, *,
    target_days: int = _DEFAULT_DAILY_DAYS, prefer_recent_days: int | None = None, unlimited: bool = False,
) -> dict[str, Any]:
    code = normalize_ts_code(ts_code)
    if not code:
        raise ValueError(f"非法证券代码: {ts_code!r}")
    s8 = norm_date8(start_date) if start_date else ""
    if not s8:
        all_bars = md.get_daily_bars(code, "20991231", limit=2000 if unlimited else 540, adjust="raw")
        if not all_bars:
            raise ValueError(f"无法获取标的 {code} 的历史日线数据")
        n = len(all_bars)
        eff_fwd = min(60, max(10, n // 3)) if unlimited else (target_days if n >= _WARMUP_BARS + target_days else min(target_days, max(2, n // 2)))
        hi_idx = max(0, n - max(2, min(eff_fwd, max(1, n - 1))))
        lo_idx = min(hi_idx, max(0, _WARMUP_BARS if n >= _WARMUP_BARS + 20 else min(30, n // 3)))
        if prefer_recent_days and prefer_recent_days > 0 and (rec_lo := max(lo_idx, n - int(prefer_recent_days))) <= hi_idx:
            lo_idx = rec_lo
        s8 = norm_date8(all_bars[rng.randint(lo_idx, hi_idx)]["trade_date"])
    hist, fut = _get_stock_kline_window(md, code, s8, warmup=_WARMUP_BARS, forward=None if unlimited else (target_days + _POST_REVEAL_BARS))
    if not hist:
        raise ValueError(f"标的 {code} 在 {s8} 及之前无可用历史 K 线")
    return _make_single_case(code, md.get_stock_name(code) or code, hist, fut, unlimited=unlimited, target_days=target_days, min_fut_slice=0)

def _sample_single_stock_case(
    md: SimMarketData, store: SimStore, scenario: str, rng: random.Random, *,
    mistake_id: str | None = None, target_days: int = _DEFAULT_DAILY_DAYS,
    filter_flat: bool = False, prefer_recent_days: int | None = None, unlimited: bool = False,
) -> dict[str, Any]:
    if scenario == "mistake_retest":
        mistakes = store.list_mistakes()
        picked = next((m for m in mistakes if mistake_id and m.get("id") == mistake_id), None) or (rng.choice(mistakes) if mistakes else None)
        if picked and picked.get("ts_code") and picked.get("entry_date"):
            code = normalize_ts_code(str(picked["ts_code"]))
            hist, fut = _get_stock_kline_window(md, code, norm_date8(picked["entry_date"]), warmup=_WARMUP_BARS, forward=None if unlimited else (target_days + _POST_REVEAL_BARS))
            if hist:
                return _make_single_case(
                    code, str(picked.get("name") or md.get_stock_name(code) or code), hist, fut,
                    unlimited=unlimited, target_days=target_days, mistake_id=str(picked.get("id") or ""),
                    mistake_orig_pnl_pct=float(picked.get("pnl_pct") or 0.0), mistake_tags=list(picked.get("mistake_tags") or []),
                )
        fb = _sample_single_stock_case(md, store, "random_blind", rng, target_days=target_days, filter_flat=filter_flat, prefer_recent_days=prefer_recent_days, unlimited=unlimited)
        fb["fallback_note"] = "错题本暂无可重考记录，已自动切换为随机双盲题"
        return fb
    codes_5m = _avail_5m_codes(md)
    min_fwd = 2 if (prefer_recent_days and prefer_recent_days > 0) else (30 if unlimited else max(2, int(target_days)))
    best_fallback: dict[str, Any] | None = None
    for d8, sec_code, sec_name in _pick_dates_for_scenario(md, scenario, rng, min_forward=min_fwd, prefer_recent_days=prefer_recent_days)[:18]:
        stocks = _candidate_stocks_on_date(md, d8, sector_code=sec_code or None, limit=30)
        if codes_5m:
            stocks = [s for s in stocks if s["code6"] in codes_5m] or stocks
        rng.shuffle(stocks)
        for st in stocks[:8]:
            code = st["ts_code"]
            hist, fut = _get_stock_kline_window(md, code, d8, warmup=_WARMUP_BARS, forward=None if unlimited else (target_days + _POST_REVEAL_BARS))
            if not hist or not fut:
                continue
            sec_c = sec_code or st.get("sector_code") or ""
            case = _make_single_case(
                code, st.get("name") or md.get_stock_name(code) or code, hist, fut,
                unlimited=unlimited, target_days=target_days,
                sector_code=sec_c, sector_name=sec_name or _sector_name_lookup(md, sec_c, hist[-1]["trade_date"]),
            )
            best_fallback = best_fallback or case
            if not (filter_flat and _is_zombie_flat_window(hist, fut)) and _matches_scenario_pattern(scenario, hist, fut):
                return case
    if best_fallback is not None:
        return best_fallback
    raise ValueError(f"当前历史行情暂无满足场景 {scenario!r} 的可用 K 线样本")

def _sample_mainline_seat_case(md: SimMarketData, rng: random.Random, *, forward_days: int = 5) -> dict[str, Any]:
    """主线多票卡位训练：同日同强势板块抽 4~6 只候选股同屏比选并快进 5 日验真。"""
    best_pack: dict[str, Any] | None = None
    for d8, sec_code, sec_name in _pick_dates_for_scenario(md, "mainline_seat", rng, min_forward=max(2, forward_days))[:25]:
        stocks = _candidate_stocks_on_date(md, d8, sector_code=sec_code or None, limit=25)
        if len(stocks) < 2:
            continue
        valid_cands: list[dict[str, Any]] = []
        for idx, st in enumerate(stocks[:12]):
            code = st["ts_code"]
            hist, fut = _get_stock_kline_window(md, code, d8, warmup=30, forward=forward_days + 5)
            if len(hist) < 2 or not fut or (anchor := float(hist[-1]["raw_close"])) <= 0:
                continue
            closes, scale = [float(b["raw_close"]) for b in hist], 100.0 / anchor
            vols = [float(b.get("volume") or 0.0) for b in hist]
            avg5_v = sum(vols[-6:-1]) / max(1, len(vols[-6:-1])) if len(vols) >= 2 else (vols[-1] or 1.0)
            hi10, lo10 = max(float(b["raw_high"]) for b in hist[-10:]), min(float(b["raw_low"]) for b in hist[-10:])
            f5_idx = min(len(fut) - 1, max(0, forward_days - 1))
            f5_close = float(fut[f5_idx]["raw_close"])
            _ohlc = lambda b: {
                "o": round(float(b["raw_open"]) * scale, 2), "h": round(float(b["raw_high"]) * scale, 2),
                "l": round(float(b["raw_low"]) * scale, 2), "c": round(float(b["raw_close"]) * scale, 2),
            }
            mini_bars = [
                {"day_index": i + 1, "day_label": f"D-{len(hist) - 1 - i}" if i < len(hist) - 1 else "D0", **_ohlc(b), "v": float(b.get("volume") or 0.0)}
                for i, b in enumerate(hist[-25:])
            ]
            fut_bars = [
                {"trade_date": b["trade_date"], "day_index": len(mini_bars) + j + 1, "day_label": f"D+{j + 1}",
                 "raw_close": float(b["raw_close"]), "norm_close": round(float(b["raw_close"]) * scale, 2), **_ohlc(b)}
                for j, b in enumerate(fut[: forward_days + 3])
            ]
            p1, p5, p20 = closes[-2], (closes[-6] if len(closes) >= 6 else closes[0]), (closes[-21] if len(closes) >= 21 else closes[0])
            valid_cands.append({
                "candidate_id": f"cand_{len(valid_cands) + 1}", "alias": f"候选-{chr(ord('A') + len(valid_cands))}",
                "ts_code": code, "name": st.get("name") or md.get_stock_name(code) or code,
                "sector_rank": int(st.get("rank") or (idx + 1)), "anchor_raw_close": anchor, "scale_factor": scale,
                "day_pct": round((anchor / p1 - 1.0) * 100.0, 2) if p1 > 0 else 0.0,
                "prev_5d_pct": round((anchor / p5 - 1.0) * 100.0, 2) if p5 > 0 else 0.0,
                "prev_20d_pct": round((anchor / p20 - 1.0) * 100.0, 2) if p20 > 0 else 0.0,
                "vol_ratio": round(vols[-1] / avg5_v, 2) if avg5_v > 0 else 1.0,
                "chip_tightness": round(max(0.0, 100.0 - ((hi10 - lo10) / max(anchor, 1e-6)) * 100.0), 1),
                "mini_bars": mini_bars, "future_bars": fut_bars,
                "forward_5d_pct": round((f5_close / anchor - 1.0) * 100.0, 2),
                "forward_end_date": fut[f5_idx]["trade_date"], "forward_end_raw_close": f5_close,
            })
            if len(valid_cands) >= 6:
                break
        if len(valid_cands) >= 2:
            pack = {
                "start_date": d8, "sector_code": sec_code,
                "sector_name": sec_name or _sector_name_lookup(md, sec_code, d8) or "主线强势板块",
                "forward_days": forward_days, "candidates": valid_cands[:6],
            }
            if len(valid_cands) >= 4:
                return pack
            best_pack = best_pack or pack
    if best_pack is not None:
        return best_pack
    raise ValueError("当前历史行情暂无满足主线多票卡位训练的板块候选样本")

def _anonymize_env_hud(env: dict[str, Any], *, blind: bool, revealed: bool, stock_sector_code: str = "") -> dict[str, Any]:
    """构造防剧透匿名市场环境 HUD（双盲态隐藏日期与真实板块名）。"""
    regime, sent, panic = env.get("regime") or {}, env.get("sentiment") or {}, env.get("panic_breadth") or {}
    show_real = (not blind) or revealed
    idx_norm, base_c = [], 0.0
    for i, pt in enumerate((env.get("index_880008") or [])[-20:]):
        if (c := float(pt.get("close") or pt.get("c") or 0.0)) <= 0:
            continue
        base_c = base_c or c
        item: dict[str, Any] = {"index": i + 1, "value": round(c / base_c * 100.0, 2)}
        if show_real:
            item.update({"date": str(pt.get("date") or ""), "close": c})
        idx_norm.append(item)
    sectors_out = [
        {"rank": int(sec.get("rank") or (i + 1)),
         "name": str(sec.get("name") or f"板块#{i + 1}") if show_real else ("所属主线板块" if is_own else f"强势板块#{i + 1}"),
         "is_own_sector": is_own, "d1_pct": round(float(sec.get("d1") or 0.0) * 100.0, 2),
         "d5_pct": round(float(sec.get("d5") or 0.0) * 100.0, 2)}
        for i, sec in enumerate((env.get("top_sectors") or [])[:5])
        for is_own in (bool(stock_sector_code and str(sec.get("code") or "") == stock_sector_code),)
    ]
    sr = env.get("stock_sector_ranks") or []
    return {
        "regime_state": regime.get("state") or "未知", "regime_pct": regime.get("pct"),
        "position_cap_pct": env.get("position_cap_pct"), "gate_status": env.get("gate_status") or "yellow",
        "sentiment_stage": sent.get("stage") or "未知", "sentiment_score": sent.get("score"),
        "zt_total": sent.get("zt_total"), "dt_total": sent.get("dt_total"),
        "panic_score": panic.get("panic") if isinstance(panic, dict) else None,
        "panic_state": panic.get("state") if isinstance(panic, dict) else None,
        "index_880008_norm": idx_norm, "top_sectors": sectors_out,
        "stock_sector_rank": int(sr[0]["rank"]) if sr and sr[0].get("rank") is not None else None,
    }

def _compute_ma_series(values: list[float], n: int) -> list[float | None]:
    out, acc = [], 0.0
    for i, v in enumerate(values):
        acc += v - (values[i - n] if i >= n else 0.0)
        out.append(round(acc / n, 3) if i >= n - 1 else None)
    return out

def _norm_start_time_hms(raw: str | None, default: str) -> str:
    if not (s := str(raw or "").strip()):
        return default
    hm = max(915, min(1500, parse_hhmm(s)))
    hm = 1300 if 1130 < hm < 1300 else hm
    ss = max(0, min(59, int(s[6:8]))) if (len(s) >= 8 and s[2] == ":" and s[5] == ":" and s[6:8].isdigit()) else 0
    return f"{hm // 100:02d}:{hm % 100:02d}:{ss:02d}"

def _advance_intraday_time(
    cur_time: str, step: str | None = None, minutes: int | None = None, target_time: str | None = None,
) -> tuple[str, bool]:
    """盘中时间步进，返回 (new_time_hms, reached_close)；禁止同日时间倒流并钳位午休。"""
    cur_hm = parse_hhmm(cur_time)
    cur_hm = 1300 if 1130 < cur_hm < 1300 else cur_hm
    _clamp = lambda hm: (1300 if cur_hm >= 1130 else 1130) if 1130 < hm < 1300 else hm
    if target_time:
        tgt = _clamp(max(cur_hm, max(915, min(1500, parse_hhmm(target_time)))))
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    s = str(step or "").strip().lower()
    if s in ("close", "15:00", "15:00:00"):
        return "15:00:00", True
    if s[:5] in ("09:20", "09:25", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30"):
        tgt = _clamp(max(cur_hm, parse_hhmm(s[:5])))
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    delta = max(1, int(minutes if minutes is not None else (int(s[:-1].lstrip("+")) if s.endswith("m") and s[:-1].lstrip("+").isdigit() else 15)))
    if 915 <= cur_hm < 925:
        hh, mm = divmod(min(9 * 60 + 25, (cur_hm // 100) * 60 + (cur_hm % 100) + delta), 60)
        return f"{hh:02d}:{mm:02d}:00", False
    if 925 <= cur_hm < 930:
        return "09:30:00", False
    cont = (
        0 if cur_hm < 930 else
        ((cur_hm // 100 - 9) * 60 + (cur_hm % 100 - 30) if cur_hm <= 1130 else
         (120 if cur_hm < 1300 else 120 + (cur_hm // 100 - 13) * 60 + (cur_hm % 100)))
    )
    nxt = min(240, cont + delta)
    hh, mm = divmod((9 * 60 + 30 + nxt) if nxt <= 120 else (13 * 60 + nxt - 120), 60)
    return f"{hh:02d}:{mm:02d}:00", nxt >= 240

def _active_dojo_execs_decs(state: dict[str, Any], store: SimStore) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回当前生效的道场成交与决策列表（兼容存档点回档后无需截断 append-only jsonl）。"""
    uid, dojo = str(state["uid"]), (state.get("meta") or {}).get("dojo") or {}
    all_execs, all_decs = store.load_executions(uid), store.load_decisions(uid)
    if dojo.get("exec_offset") is not None:
        return (
            list(dojo.get("restored_base_execs") or []) + all_execs[int(dojo.get("exec_offset") or 0):],
            list(dojo.get("restored_base_decs") or []) + all_decs[int(dojo.get("dec_offset") or 0):],
        )
    return all_execs, all_decs

def _compute_t_cost_metrics(
    state: dict[str, Any], dojo: dict[str, Any], last_raw: float, *, scale: float, blind_active: bool,
) -> dict[str, Any] | None:
    """计算分时做 T 底仓的摊薄成本线与超额收益（对比不动底仓基准）。"""
    bp = dojo.get("base_position")
    if not isinstance(bp, dict) or not bp.get("enabled"):
        return None
    base_qty, init_cost = int(bp.get("qty") or 0), float(bp.get("init_cost") or 0.0)
    init_val = float(bp.get("init_value") or (base_qty * init_cost))
    if base_qty <= 0 or init_cost <= 0 or init_val <= 0:
        return None
    pos = (state.get("positions") or {}).get(str(dojo.get("ts_code") or ""))
    cur_qty = int(pos.get("qty") or 0) if isinstance(pos, dict) else 0
    cash, init_cash = float(state.get("cash") or 0.0), float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ref_px = last_raw if last_raw > 0 else init_cost
    actual_eq, hold_still_eq = cash + cur_qty * ref_px, (init_cash - init_val) + base_qty * ref_px
    t_pnl = round(actual_eq - hold_still_eq, 2)
    init_cost_disp = _scale_px(init_cost, scale, blind_active)
    eff_cost_disp = cost_delta = cost_delta_pct = None
    if cur_qty > 0:
        eff_raw = round((init_cash - cash) / float(cur_qty), 4)
        eff_cost_disp = _scale_px(eff_raw, scale, blind_active)
        if eff_cost_disp is not None and init_cost_disp is not None:
            cost_delta = round(eff_cost_disp - init_cost_disp, 3)
        cost_delta_pct = round((eff_raw / init_cost - 1.0) * 100.0, 2)
    return {
        "enabled": True, "base_pos_pct": bp.get("pct"), "base_qty": base_qty, "cur_qty": cur_qty,
        "init_cost": init_cost_disp, "effective_cost": eff_cost_disp, "cost_delta": cost_delta,
        "cost_delta_pct": cost_delta_pct, "t_pnl": t_pnl, "t_alpha_pct": round(t_pnl / init_val * 100.0, 2),
        "hold_still_equity": round(hold_still_eq, 2), "actual_equity": round(actual_eq, 2),
    }

def _scale_cond_orders_view(state: dict[str, Any], *, alias_code: str, scale: float, blind_active: bool) -> list[dict[str, Any]]:
    return [
        {"cond_id": str(co.get("cond_id") or co.get("id") or ""),
         "code": alias_code if blind_active else str(co.get("ts_code") or co.get("code") or ""),
         "type": str(co.get("type") or "stop_loss"), "side": str(co.get("side") or "SELL").upper(),
         "qty": int(co.get("qty") or 0), "trigger_price": _scale_px(co.get("trigger_price"), scale, blind_active),
         "trail_pct": co.get("trail_pct"), "status": str(co.get("status") or "ACTIVE"), "note": str(co.get("note") or "")}
        for co in (state.get("cond_orders") or []) if isinstance(co, dict)
    ]

def _scale_pending_orders_view(
    state: dict[str, Any], *, alias_code: str, scale: float, blind_active: bool, day_idx: int = 0,
) -> list[dict[str, Any]]:
    return [
        {"order_id": str(po.get("order_id") or ""), "code": alias_code if blind_active else str(po.get("ts_code") or ""),
         "side": str(po.get("side") or "BUY").upper(), "qty": int(po.get("qty") or 0),
         "price": _scale_px(po.get("price"), scale, blind_active), "order_type": str(po.get("order_type") or "limit"),
         "status": str(po.get("status") or "PENDING"),
         "trade_date": _synth_day(day_idx) if blind_active else str(po.get("trade_date") or ""),
         "tif": str(po.get("tif") or "DAY"), "note": str(po.get("note") or "")}
        for po in (state.get("pending_orders") or []) if isinstance(po, dict)
    ]

def _fetch_post_reveal_bars(md: SimMarketData, dojo: dict[str, Any], ts_code: str, cur_date: str, uid: str) -> list[dict[str, Any]]:
    fut_dates = [d for d in (dojo.get("all_future_dates") or []) if d > cur_date][:_POST_REVEAL_BARS]
    if not fut_dates:
        return []
    return [b for b in md.get_daily_bars(ts_code, fut_dates[-1], limit=len(fut_dates) + 5, adjust="qfq_at_asof", session_id=uid) if b["trade_date"] > cur_date]

# ------------------------------------------------------------ 会话启动

def start_session(
    store: SimStore, md: SimMarketData, *, scenario: str = "random_blind", blind: bool | None = None,
    mode: str | None = None, train_view: str | None = None, ts_code: str | None = None,
    start_date: str | None = None, start_time: str | None = None, filter_flat: bool = False,
    base_pos_pct: float = 0.0, initial_cash: float = DEFAULT_INITIAL_CASH,
    mistake_id: str | None = None, seed: int | None = None, target_days: int | None = None,
) -> dict[str, Any]:
    """启动一局新的 K 线/分时训练道场会话（分时训练强制 T+0）。"""
    sc = str(scenario or "random_blind").strip()
    if sc not in _SCENARIO_MAP:
        raise ValueError(f"不支持的道场场景: {sc!r}（可选 {list(_SCENARIO_MAP)}）")
    spec, rng = _SCENARIO_MAP[sc], random.Random(seed)
    eff_mode = "intraday" if (m := str(mode or "").strip().lower()) == "split" else m
    if eff_mode and eff_mode not in _VALID_MODES:
        raise ValueError(f"不支持的道场模式 mode: {mode!r}（可选 {sorted(_VALID_MODES)}）")
    eff_mode = eff_mode or ("free" if blind is False else "blind")
    eff_blind = (eff_mode != "free") if blind is None else bool(blind)
    eff_view = str(train_view or "").strip().lower()
    if not eff_view or eff_view == "split" or eff_mode == "intraday":
        eff_view = "intraday" if eff_mode == "intraday" else "kline"
    is_intraday = (eff_mode == "intraday") or (eff_view == "intraday")
    is_unlimited = (not is_intraday) and (sc != "mainline_seat") and (target_days is None)
    default_days = _DEFAULT_INTRADAY_DAYS if (is_intraday and sc != "mainline_seat") else (int(spec["default_days"]) or _DEFAULT_DAILY_DAYS)
    days_n = 0 if is_unlimited else max(1 if is_intraday else 5, int(target_days or default_days))
    base_meta: dict[str, Any] = {
        "scenario": sc, "scenario_name": spec["name"], "train_mode": eff_mode,
        "blind": eff_blind, "revealed": False, "day_index": 0, "pass_count": 0, "checkpoints": [],
    }
    if sc == "mainline_seat" and not ts_code:
        pack = _sample_mainline_seat_case(md, rng, forward_days=max(2, min(10, int(target_days or spec["default_days"] or 5))))
        dojo_meta = {
            **base_meta, "train_view": "kline", "t_plus_zero": False, "multi_stock": True, "alias_code": "主线卡位场",
            "sector_code": pack["sector_code"], "sector_name": pack["sector_name"], "start_date": pack["start_date"],
            "current_date": pack["start_date"], "forward_days": pack["forward_days"], "total_days": pack["forward_days"],
            "candidates": pack["candidates"], "allocations": {}, "stepped": False,
        }
        state = store.create_universe(name=f"道场·{spec['name']}", mode="dojo_run", initial_cash=initial_cash, trade_date=pack["start_date"], sim_time="15:00:00", meta={"dojo": dojo_meta})
        state["rules"] = {"t_plus_zero": False}
        return build_dojo_view(store.save_universe(state), store, md)
    prefer_recent = _INTRADAY_RECENT_DAYS if is_intraday else None
    case = (
        _build_explicit_stock_case(md, str(ts_code).strip(), start_date, rng, target_days=days_n or 60, prefer_recent_days=prefer_recent, unlimited=is_unlimited)
        if (ts_code and str(ts_code).strip()) else
        _sample_single_stock_case(md, store, sc, rng, mistake_id=mistake_id, target_days=days_n or 60, filter_flat=bool(filter_flat), prefer_recent_days=prefer_recent, unlimited=is_unlimited)
    )
    alias_code, anchor = _make_alias(rng), float(case["anchor_raw_close"])
    dojo_meta = {
        **base_meta, "train_view": eff_view, "t_plus_zero": bool(is_intraday), "unlimited": bool(is_unlimited),
        "filter_flat": bool(filter_flat), "multi_stock": False, "alias_code": alias_code, "ts_code": case["ts_code"],
        "real_name": case["name"], "sector_code": case["sector_code"], "sector_name": case["sector_name"],
        "start_date": case["start_date"], "current_date": case["start_date"], "run_dates": case["run_dates"],
        "all_future_dates": case["all_future_dates"], "total_days": len(case["run_dates"]), "anchor_raw_close": anchor,
        "scale_factor": (100.0 / anchor if anchor > 0 else 1.0), "mistake_id": case["mistake_id"],
        "mistake_orig_pnl_pct": case["mistake_orig_pnl_pct"], "mistake_tags": case["mistake_tags"],
        "fallback_note": case["fallback_note"], "base_position": None,
    }
    state = store.create_universe(
        name=f"道场·{spec['name']}·{alias_code if eff_blind else case['name']}", mode="dojo_run",
        initial_cash=initial_cash, trade_date=case["start_date"],
        sim_time=_norm_start_time_hms(start_time, "09:31:00" if is_intraday else "15:00:00"),
        meta={"dojo": dojo_meta},
    )
    state["rules"] = {"t_plus_zero": bool(is_intraday)}
    if is_intraday:
        try:
            md.mem_cache.batch_load_1m_days(str(state["uid"]), [case["ts_code"]], [case["start_date"]])
        except Exception:  # noqa: BLE001
            pass
    if (bp_raw := float(base_pos_pct or 0.0)) > 0.0 and (base_px := float(case.get("prev_raw_close") or anchor)) > 0:
        frac = min(0.95, bp_raw / 100.0 if bp_raw > 1.0 else bp_raw)
        qty = int((float(initial_cash) * frac) // (base_px * 100.0)) * 100
        qty = 100 if (qty <= 0 and float(initial_cash) >= base_px * 100.0) else qty
        if qty > 0:
            init_val, px4 = round(qty * base_px, 2), round(base_px, 4)
            state["cash"] = round(float(state["cash"]) - init_val, 2)
            state.setdefault("positions", {})[case["ts_code"]] = {
                "ts_code": case["ts_code"], "name": case["name"], "qty": qty, "available_qty": qty, "frozen_qty": 0,
                "avg_cost": px4, "last_price": px4, "market_value": init_val,
                "lots": [{"buy_date": md.prev_trading_date(case["start_date"]) or "19900101", "qty": qty, "cost_price": px4, "locked": False}],
            }
            state["meta"]["dojo"]["base_position"] = {
                "enabled": True, "pct": round(frac * 100.0, 1), "qty": qty,
                "init_cost": px4, "init_value": init_val, "prev_close": px4,
            }
    return build_dojo_view(store.save_universe(state), store, md)

# ------------------------------------------------------------ 标准道场视图 + kline v2 同构适配

def build_dojo_view(state: dict[str, Any], store: SimStore, md: SimMarketData, *, include_post_reveal: bool = False) -> dict[str, Any]:
    """构建道场对外视图（双盲未揭晓前严格屏蔽任何真实代码、名称、日期与板块名）。"""
    uid, dojo = str(state["uid"]), (state.get("meta") or {}).get("dojo") or {}
    ts_code, alias_code, blind, revealed, blind_active, scale, cur_date, cur_time = _dojo_ctx(state, dojo)
    execs, decs = _active_dojo_execs_decs(state, store)
    cps_view = [_cp_brief(cp) for cp in (dojo.get("checkpoints") or [])]
    base_view: dict[str, Any] = {
        "uid": uid, "mode": "dojo_run", "scenario": dojo.get("scenario"), "scenario_name": dojo.get("scenario_name"),
        "blind": blind, "revealed": revealed, "checkpoints": cps_view,
        "reveal_report": dojo.get("reveal_report") if revealed else None,
    }
    if dojo.get("multi_stock"):
        cands_out = []
        for c in (dojo.get("candidates") or []):
            item: dict[str, Any] = {
                "candidate_id": c["candidate_id"], "alias": c["alias"],
                "display_code": c["alias"] if blind_active else c["ts_code"],
                "display_name": c["alias"] if blind_active else c["name"],
                **{k: c[k] for k in ("sector_rank", "day_pct", "prev_5d_pct", "prev_20d_pct", "vol_ratio", "chip_tightness", "mini_bars")},
            }
            if dojo.get("stepped") or revealed:
                item["forward_5d_pct"] = c["forward_5d_pct"]
                item["future_bars"] = [
                    {**{k: fb[k] for k in ("day_index", "day_label", "o", "h", "l", "c")},
                     **({"trade_date": fb["trade_date"], "raw_close": fb["raw_close"]} if revealed else {})}
                    for fb in (c.get("future_bars") or [])
                ]
            if revealed:
                item.update({k: c[k] for k in ("ts_code", "name", "anchor_raw_close", "forward_end_raw_close")})
            cands_out.append(item)
        out: dict[str, Any] = {
            **base_view, "train_mode": str(dojo.get("train_mode") or ("blind" if blind else "free")),
            "train_view": "kline", "t_plus_zero": False, "multi_stock": True, "stepped": bool(dojo.get("stepped")),
            "day_index": int(dojo.get("day_index") or 0), "total_days": int(dojo.get("total_days") or 5),
            "display_sector": "主线强势板块（匿名）" if blind_active else (dojo.get("sector_name") or "主线板块"),
            "candidates": cands_out, "allocations": dict(dojo.get("allocations") or {}),
            "env_hud": _anonymize_env_hud(md.build_env_snapshot(dojo["start_date"], "15:00:00", is_live=False), blind=blind, revealed=revealed, stock_sector_code=str(dojo.get("sector_code") or "")),
            "account": _account_dict(state, compute_equity(state)),
        }
        if revealed:
            out["real_info"] = {k: dojo.get(k) for k in ("start_date", "sector_code", "sector_name")}
        return out
    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=240, adjust="qfq_at_asof", session_id=uid)
    raw_bars, last_raw = list(pack.get("bars") or []), float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)
    disp_bars, date_to_day_idx, closes_disp = [], {}, []
    for i, b in enumerate(raw_bars):
        d8, bc = str(b.get("trade_date") or ""), _scale_px(b.get("close"), scale, blind_active) or 0.0
        date_to_day_idx[d8] = i + 1
        closes_disp.append(bc)
        row: dict[str, Any] = {
            "day_index": i + 1, "day_label": f"Day {i + 1}",
            "time": _synth_day(i, iso=True) if blind_active else date8_to_iso(d8),
            "open": _scale_px(b.get("open"), scale, blind_active) or 0.0,
            "high": _scale_px(b.get("high"), scale, blind_active) or 0.0,
            "low": _scale_px(b.get("low"), scale, blind_active) or 0.0,
            "close": bc, "volume": float(b.get("volume") or 0.0), "synthesized": bool(b.get("synthesized", False)),
        }
        if not blind_active:
            row["trade_date"] = d8
        disp_bars.append(row)
    for k, ma in (("ma5", _compute_ma_series(closes_disp, 5)), ("ma10", _compute_ma_series(closes_disp, 10)), ("ma20", _compute_ma_series(closes_disp, 20))):
        for row, v in zip(disp_bars, ma):
            row[k] = v
    intra_disp = [
        {"time": ib["time"], "hhmm": ib["hhmm"], "open": _scale_px(ib["open"], scale, blind_active),
         "high": _scale_px(ib["high"], scale, blind_active), "low": _scale_px(ib["low"], scale, blind_active),
         "close": _scale_px(ib["close"], scale, blind_active), "volume": float(ib.get("volume") or 0.0)}
        for ib in (pack.get("intraday_bars") or [])
    ]
    t_plus_zero = _is_t0(state, dojo)
    pos_raw, pos_view = (state.get("positions") or {}).get(ts_code), None
    if isinstance(pos_raw, dict) and int(pos_raw.get("qty") or 0) > 0:
        qty = int(pos_raw["qty"])
        avail = compute_available_qty(pos_raw, cur_date, ts_code, t_plus_zero=t_plus_zero, state=state)
        avg_cost = float(pos_raw.get("avg_cost") or 0.0)
        if avg_cost <= 0:
            lots_r = [lt for lt in (pos_raw.get("lots") or []) if isinstance(lt, dict) and int(lt.get("qty") or 0) > 0]
            if (q_sum := sum(int(lt["qty"]) for lt in lots_r)) > 0:
                avg_cost = round(sum(int(lt["qty"]) * float(lt.get("cost_price") if lt.get("cost_price") is not None else (lt.get("cost") or 0.0)) for lt in lots_r) / q_sum, 4)
            elif isinstance(bp_d := dojo.get("base_position"), dict) and bp_d.get("enabled") and float(bp_d.get("init_cost") or 0.0) > 0:
                avg_cost = float(bp_d["init_cost"])
        pos_view = {
            "code": alias_code if blind_active else ts_code,
            "name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
            "qty": qty, "available_qty": avail, "t1_locked_qty": max(0, qty - avail),
            "frozen_qty": int(pos_raw.get("frozen_qty") or 0),
            "avg_cost": _scale_px(avg_cost, scale, blind_active), "last_price": _scale_px(last_raw, scale, blind_active),
            "stop_loss_1r": _scale_px(pos_raw.get("stop_loss_1r"), scale, blind_active),
            "market_value": round(qty * last_raw, 2),
            "pnl": round((last_raw - avg_cost) * qty, 2) if last_raw > 0 else 0.0,
            "pnl_pct": round((last_raw / avg_cost - 1.0) * 100.0, 2) if avg_cost > 0 and last_raw > 0 else 0.0,
        }
    markers, execs_view = [], []
    for ex, (rpnl, rpnl_pct) in zip(execs, _annotate_exec_pnl(execs)):
        d8, sim_t = str(ex.get("trade_date") or ""), str(ex.get("sim_time") or "")
        didx, px_disp = date_to_day_idx.get(d8, len(disp_bars)), _scale_px(ex.get("price"), scale, blind_active)
        markers.append({
            "time": _synth_day(max(0, didx - 1), iso=True) if blind_active else date8_to_iso(d8),
            "day_index": didx, "side": ex.get("side"), "price": px_disp, "qty": ex.get("qty"),
            "text": f"{'B' if ex.get('side') == 'BUY' else 'S'}@{px_disp}",
        })
        ev_row: dict[str, Any] = {
            "exec_id": ex.get("exec_id"), "code": alias_code if blind_active else ex.get("ts_code"),
            "side": ex.get("side"), "qty": ex.get("qty"), "price": px_disp, "amount": ex.get("amount"), "fee": ex.get("fee"),
            "realized_pnl": rpnl, "realized_pnl_pct": rpnl_pct, "sim_time": sim_t,
            "time_label": sim_t[:5] if (t_plus_zero and len(sim_t) >= 5) else f"Day {didx}",
            "day_label": f"Day {didx}", "logic_tag": ex.get("logic_tag") or ex.get("tag") or "",
            "discipline_flags": ex.get("discipline_flags") or [],
        }
        if not blind_active:
            ev_row["trade_date"] = d8
        execs_view.append(ev_row)
    prev_c_raw, cur_day_idx = pack.get("prev_close"), int(dojo.get("day_index") or 0)
    raw_tm, raw_tv = str(dojo.get("train_mode") or ("blind" if blind else "free")).lower(), str(dojo.get("train_view") or "kline").lower()
    view: dict[str, Any] = {
        **base_view, "train_mode": "intraday" if raw_tm == "split" else raw_tm,
        "train_view": "intraday" if raw_tv == "split" else raw_tv,
        "t_plus_zero": t_plus_zero, "unlimited": bool(dojo.get("unlimited", False)), "multi_stock": False,
        "display_code": alias_code if blind_active else ts_code,
        "display_name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
        "day_index": cur_day_idx + 1, "total_days": int(dojo.get("total_days") or 1), "sim_time": cur_time,
        "can_step": (cur_day_idx + 1) < int(dojo.get("total_days") or 1) or parse_hhmm(cur_time) < 1500,
        "last_price": _scale_px(last_raw, scale, blind_active), "prev_close": _scale_px(prev_c_raw, scale, blind_active),
        "day_change_pct": round((last_raw / float(prev_c_raw) - 1.0) * 100.0, 2) if (prev_c_raw and float(prev_c_raw) > 0 and last_raw > 0) else 0.0,
        "limit_up": _scale_px(pack.get("limit_up"), scale, blind_active), "limit_down": _scale_px(pack.get("limit_down"), scale, blind_active),
        "bars": disp_bars, "intraday_bars": intra_disp, "intraday_freq": pack.get("intraday_freq"),
        "markers": markers, "position": pos_view,
        "t_cost": _compute_t_cost_metrics(state, dojo, last_raw, scale=scale, blind_active=blind_active),
        "pending_orders": _scale_pending_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active, day_idx=cur_day_idx),
        "cond_orders": _scale_cond_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active),
        "executions": execs_view, "pass_count": int(dojo.get("pass_count") or 0), "decision_count": len(decs),
        "env_hud": _anonymize_env_hud(md.build_env_snapshot(cur_date, cur_time, is_live=False, focus_ts_code=ts_code), blind=blind, revealed=revealed, stock_sector_code=str(dojo.get("sector_code") or "")),
        "account": _account_dict(state, compute_equity(state, {ts_code: last_raw} if last_raw > 0 else {}), detailed=True),
        "fallback_note": str(dojo.get("fallback_note") or ""),
    }
    if not blind_active:
        view["trade_date"] = cur_date
        view["real_info"] = {
            "ts_code": ts_code, "name": dojo.get("real_name") or ts_code,
            "sector_code": dojo.get("sector_code") or "", "sector_name": dojo.get("sector_name") or "",
            "start_date": dojo.get("start_date") or "", "current_date": cur_date,
        }
        if include_post_reveal and (post_only := _fetch_post_reveal_bars(md, dojo, ts_code, cur_date, uid)):
            view["post_reveal_bars"] = [
                {"trade_date": b["trade_date"], "time": date8_to_iso(b["trade_date"]),
                 "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"], "volume": b["volume"]}
                for b in post_only
            ]
    return view

def _merge_ohlcv(acc: dict[str, Any], b: dict[str, Any]) -> None:
    acc["high"], acc["low"], acc["close"] = max(float(acc["high"]), float(b["high"])), min(float(acc["low"]), float(b["low"])), float(b["close"])
    acc["volume"] = float(acc.get("volume") or 0.0) + float(b.get("volume") or 0.0)
    acc["amount"] = float(acc.get("amount") or 0.0) + float(b.get("amount") or 0.0)

def _resample_daily_to_weekly(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[tuple[int, int], dict[str, Any]] = {}
    for b in bars:
        if len(d8 := norm_date8(b.get("trade_date"))) != 8:
            continue
        try:
            iso = _dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isocalendar()
            wk = (iso[0], iso[1])
        except ValueError:
            continue
        if wk not in buckets:
            buckets[wk] = dict(b)
        else:
            _merge_ohlcv(buckets[wk], b)
            buckets[wk]["trade_date"] = d8
    return list(buckets.values())

def _resample_minute_bars(bars: list[dict[str, Any]], step_min: int) -> list[dict[str, Any]]:
    if step_min <= 1:
        return bars
    buckets: dict[tuple[str, int], dict[str, Any]] = {}
    for b in bars:
        d8, hm = str(b.get("trade_date") or ""), int(b.get("hhmm") or 0)
        if hm < 930:
            continue
        cont = max(1, (hm // 100 - 9) * 60 + (hm % 100 - 30)) if hm <= 1130 else 120 + max(1, (hm // 100 - 13) * 60 + (hm % 100))
        b_idx = ((cont - 1) // step_min + 1) * step_min
        tm = (9 * 60 + 30 + b_idx) if b_idx <= 120 else (13 * 60 + min(120, b_idx - 120))
        b_hm = (tm // 60) * 100 + (tm % 60)
        key = (d8, b_hm)
        if key not in buckets:
            buckets[key] = {
                "trade_date": d8, "hhmm": b_hm, "time": f"{b_hm // 100:02d}:{b_hm % 60:02d}",
                "open": float(b["open"]), "high": float(b["high"]), "low": float(b["low"]), "close": float(b["close"]),
                "volume": float(b.get("volume") or 0.0), "amount": float(b.get("amount") or 0.0),
            }
        else:
            _merge_ohlcv(buckets[key], b)
    return list(buckets.values())

def _format_kline_bar(b: dict[str, Any], t_str: str, prev_c: float | None, y_val: float | None, w_val: float | None, scale: float, blind_active: bool) -> dict[str, Any]:
    c_raw, h_raw, l_raw = float(b["close"]), float(b["high"]), float(b["low"])
    return {
        "t": t_str, "o": _scale_px(b["open"], scale, blind_active) or 0.0,
        "h": _scale_px(h_raw, scale, blind_active) or 0.0, "l": _scale_px(l_raw, scale, blind_active) or 0.0,
        "c": _scale_px(c_raw, scale, blind_active) or 0.0,
        "v": round(float(b.get("volume") or 0.0), 2), "amount": round(float(b.get("amount") or 0.0), 2),
        "yellow": _scale_px(y_val, scale, blind_active), "white": _scale_px(w_val, scale, blind_active),
        "amv": None, "amvMa": None, "amvWhite": None, "turnover": None,
        "chg": round((c_raw / prev_c - 1.0) * 100.0, 2) if (prev_c and prev_c > 0) else None,
        "amp": round((h_raw - l_raw) / prev_c * 100.0, 2) if (prev_c and prev_c > 0) else None,
    }

def _chart_common(state: dict[str, Any], dojo: dict[str, Any], ts_code: str, alias_code: str, blind: bool, revealed: bool, blind_active: bool, scale: float, last_raw: float) -> dict[str, Any]:
    disp_code = alias_code if blind_active else ts_code
    return {
        "ok": True, "uid": str(state["uid"]), "code": disp_code, "display_code": disp_code,
        "name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
        "vol_unit": "股", "blind": blind, "revealed": revealed, "scale_factor": scale if blind_active else 1.0,
        "t_cost": _compute_t_cost_metrics(state, dojo, last_raw, scale=scale, blind_active=blind_active),
        "cond_orders": _scale_cond_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active),
    }

def build_dojo_kline(
    state: dict[str, Any], store: SimStore, md: SimMarketData, *,
    period: str = "d", limit: int = 240, include_post_reveal: bool = False,
) -> dict[str, Any]:
    """输出与 /api/kline/{ts_code} 同构的 JSON（直喂原生 kline v2 引擎，支持盲测脱敏与揭晓还原）。"""
    uid, dojo = str(state["uid"]), (state.get("meta") or {}).get("dojo") or {}
    if dojo.get("multi_stock"):
        raise ValueError("主线多票卡位会话不支持单票 /kline 适配端点")
    ts_code, alias_code, blind, revealed, blind_active, scale, cur_date, cur_time = _dojo_ctx(state, dojo)
    p = p0 if (p0 := str(period or "d").lower()) in ("d", "w", "m1", "m5", "m15", "m30", "m60") else "d"
    lim = max(10, min(500, int(limit or 240)))
    execs, _ = _active_dojo_execs_decs(state, store)
    post_reveal_start_t, date_to_t, out_bars = None, {}, []
    if p in ("d", "w"):
        pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=(lim + 120) * (5 if p == "w" else 1), adjust="qfq_at_asof", session_id=uid)
        raw_bars, last_raw = list(pack.get("bars") or []), float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)
        if revealed and include_post_reveal and (post_only := _fetch_post_reveal_bars(md, dojo, ts_code, cur_date, uid)):
            post_reveal_start_t = str(post_only[0]["trade_date"])
            raw_bars.extend(post_only)
        work_bars = _resample_daily_to_weekly(raw_bars) if p == "w" else raw_bars
        y_all, w_all = md._yellow_white([float(b["close"]) for b in work_bars])  # noqa: SLF001
        work_bars, y_all, w_all = work_bars[-lim:], y_all[-lim:], w_all[-lim:]
        cur_day_idx, n_wb, start_monday = int(dojo.get("day_index") or 0), len(work_bars), None
        if blind_active and p == "w" and len(sd8 := norm_date8(str(dojo.get("start_date") or ""))) == 8:
            try:
                sd_dt = _dt.date(int(sd8[:4]), int(sd8[4:6]), int(sd8[6:8]))
                start_monday = sd_dt - _dt.timedelta(days=sd_dt.weekday())
            except ValueError:
                pass
        t_list = []
        for i, b in enumerate(work_bars):
            d8 = str(b.get("trade_date") or "")
            if blind_active:
                if p == "w" and start_monday is not None and len(d8) == 8:
                    try:
                        bd = _dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8]))
                        abs_idx = max(0, _SYNTH_BASE_IDX + ((bd - _dt.timedelta(days=bd.weekday()) - start_monday).days // 7))
                    except ValueError:
                        abs_idx = max(0, _SYNTH_BASE_IDX - (n_wb - 1 - i))
                else:
                    abs_idx = max(0, _SYNTH_BASE_IDX + cur_day_idx - (n_wb - 1 - i))
                t_str = _synth_day(abs_idx)
            else:
                t_str = d8
            date_to_t[d8] = t_str
            t_list.append(t_str)
        prev_c_fb = _scale_px(pack.get("prev_close"), scale, blind_active)
    else:
        step_m = int(p[1:])
        days_back = max(2, min(10, (lim * step_m) // 200 + 2))
        dates = md.list_trading_dates(end_date=cur_date, limit=days_back)
        if cur_date and cur_date not in dates:
            dates = (dates + [cur_date])[-days_back:]
        md.mem_cache.batch_load_1m_days(uid, [ts_code], dates)
        date_to_synth = {td: _synth_day(di) for di, td in enumerate(dates)}
        min_bars = [
            {"trade_date": td, **ib} for td in dates
            for ib in (md.get_intraday_bars(ts_code, td, as_of_time=(cur_time if td == cur_date else "15:00:00"), freq="auto", session_id=uid).get("bars") or [])
        ]
        work_bars = _resample_minute_bars(min_bars, step_m)[-lim:]
        closes_all = [float(b["close"]) for b in work_bars]
        y_all, w_all = md._yellow_white(closes_all)  # noqa: SLF001
        last_raw = closes_all[-1] if closes_all else float(dojo.get("anchor_raw_close") or 0.0)
        t_list = []
        for b in work_bars:
            td = str(b["trade_date"])
            t_str = f"{date_to_synth.get(td, _synth_day(0)) if blind_active else td} {b['time']}"
            date_to_t[td] = t_str
            t_list.append(t_str)
        prev_c_fb = None
    out_bars = [
        _format_kline_bar(b, t_list[i], float(work_bars[i - 1]["close"]) if i >= 1 else None, y_all[i], w_all[i], scale, blind_active)
        for i, b in enumerate(work_bars)
    ]
    prev_c_out = out_bars[-2]["c"] if len(out_bars) >= 2 else prev_c_fb
    trades_out = [
        {"exec_id": ex.get("exec_id"), "t": date_to_t.get(str(ex.get("trade_date") or "")) or (out_bars[-1]["t"] if out_bars else ""),
         "side": ex.get("side"), "price": (px_d := _scale_px(ex.get("price"), scale, blind_active)),
         "qty": ex.get("qty"), "amount": ex.get("amount"), "text": f"{'B' if ex.get('side') == 'BUY' else 'S'}@{px_d}"}
        for ex in execs
    ]
    pos_raw = (state.get("positions") or {}).get(ts_code)
    pos_line = (
        {"qty": int(pos_raw["qty"]), "available_qty": compute_available_qty(pos_raw, cur_date, ts_code, state=state),
         "avg_cost": _scale_px(pos_raw.get("avg_cost"), scale, blind_active),
         "stop_loss_1r": _scale_px(pos_raw.get("stop_loss_1r"), scale, blind_active)}
        if isinstance(pos_raw, dict) and int(pos_raw.get("qty") or 0) > 0 else None
    )
    return {
        **_chart_common(state, dojo, ts_code, alias_code, blind, revealed, blind_active, scale, last_raw),
        "version": "kline-2", "period": p, "adj": "front", "asof": str(out_bars[-1]["t"])[:8] if out_bars else None,
        "stale": not out_bars, "source": "sim:dojo", "prev_close": prev_c_out, "boards": [],
        "bars": out_bars, "count": len(out_bars), "mf": None,
        "indicators": {"yellow": [b["yellow"] for b in out_bars], "white": [b["white"] for b in out_bars]},
        "trades": trades_out, "position": pos_line, "post_reveal_start_t": post_reveal_start_t,
    }

def build_dojo_intraday(state: dict[str, Any], store: SimStore, md: SimMarketData) -> dict[str, Any]:
    """输出与 /api/p/kline/intraday/{ts_code} 同构的 241 槽分时 JSON（直喂 chart_intraday.js）。"""
    uid, dojo = str(state["uid"]), (state.get("meta") or {}).get("dojo") or {}
    if dojo.get("multi_stock"):
        raise ValueError("主线多票卡位会话不支持单票 /intraday 适配端点")
    ts_code, alias_code, blind, revealed, blind_active, scale, cur_date, cur_time = _dojo_ctx(state, dojo)
    day_idx = int(dojo.get("day_index") or 0)
    pack = md.get_intraday_bars(ts_code, cur_date, as_of_time=cur_time, freq="auto", session_id=uid)
    raw_intra = list(pack.get("bars") or [])
    hist_prev = md.get_daily_bars(ts_code, cur_date, limit=1, adjust="raw", strict_before=True, session_id=uid)
    prev_close_raw = float(hist_prev[-1]["raw_close"]) if hist_prev else (float(pack["prev_close"]) if pack.get("prev_close") else None)
    by_hhmm = {tl: b for b in raw_intra if "09:30" <= (tl := str(b.get("time") or "")[:5]) <= "15:00"}
    cum_eff_amt = cum_vol = cum_pv = 0.0
    last_avg_raw: float | None = None
    points: list[dict[str, Any]] = []
    for hhmm in _SLOTS_241:
        b = by_hhmm.get(hhmm)
        if b is None or (c_r := float(b.get("close") or 0.0)) <= 0:
            continue
        vol, amt = max(0.0, float(b.get("volume") or 0.0)), max(0.0, float(b.get("amount") or 0.0))
        if vol > 0:
            cum_eff_amt += amt if (amt > 0 and 0.5 <= (amt / vol) / c_r <= 2.0) else (c_r * vol)
            cum_pv += c_r * vol
            cum_vol += vol
        last_avg_raw = (cum_eff_amt / cum_vol) if (cum_vol > 0 and cum_eff_amt > 0) else ((cum_pv / cum_vol) if (cum_vol > 0 and cum_pv > 0) else (last_avg_raw if (last_avg_raw and last_avg_raw > 0) else c_r))
        if last_avg_raw <= 0 or not (0.5 <= (last_avg_raw / c_r) <= 2.0):
            last_avg_raw = (cum_pv / cum_vol) if (cum_vol > 0 and cum_pv > 0) else c_r
        points.append({
            "t": hhmm, "open": _scale_px(float(b.get("open") or 0.0) or c_r, scale, blind_active),
            "high": _scale_px(float(b.get("high") or 0.0) or c_r, scale, blind_active),
            "low": _scale_px(float(b.get("low") or 0.0) or c_r, scale, blind_active),
            "close": _scale_px(c_r, scale, blind_active), "avg": _scale_px(last_avg_raw, scale, blind_active),
            "volume": round(vol, 2), "amount": round(amt, 2), "cum_volume": round(cum_vol, 2),
        })
    _anchor_pt = lambda o0: {"t": "09:30", "open": o0, "high": o0, "low": o0, "close": o0, "avg": o0, "volume": 0.0, "amount": 0.0, "cum_volume": 0.0}
    if points and "09:30" < points[0]["t"] <= "09:35":
        b0 = by_hhmm.get(points[0]["t"])
        if b0 and (open0_r := float(b0.get("open") or b0.get("close") or 0.0)) > 0:
            points.insert(0, _anchor_pt(_scale_px(open0_r, scale, blind_active)))
    elif not points and parse_hhmm(cur_time) >= 930:
        probe = md.get_intraday_bars(ts_code, cur_date, as_of_time="09:35:00", freq="auto", session_id=uid).get("bars") or []
        open0_r = float(probe[0].get("open") or 0.0) if probe else 0.0
        if open0_r <= 0:
            day_cur = md.get_daily_bars(ts_code, cur_date, limit=1, adjust="raw", strict_before=False, session_id=uid)
            if day_cur and norm_date8(day_cur[-1].get("trade_date")) == norm_date8(cur_date):
                open0_r = float(day_cur[-1].get("raw_open") or 0.0)
        if (open0_r := open0_r if open0_r > 0 else float(prev_close_raw or dojo.get("anchor_raw_close") or 0.0)) > 0:
            points.append(_anchor_pt(_scale_px(open0_r, scale, blind_active)))
    raw_auction = md.get_auction_series(ts_code, cur_date, cur_time, session_id=uid)
    disp_d8 = _synth_day(day_idx) if blind_active else cur_date
    auction_out = []
    for a in raw_auction:
        if (px_disp := _scale_px(a.get("price"), scale, blind_active)) is None or px_disp <= 0:
            continue
        t_raw = str(a.get("t") or "")
        tl = t_raw.split(" ", 1)[1] if " " in t_raw else t_raw
        mv = float(a.get("matched") if a.get("matched") is not None else (a.get("volume") or 0.0))
        auction_out.append({
            "t": f"{disp_d8} {tl}" if tl else disp_d8, "price": px_disp,
            "matched": round(mv, 2), "volume": round(mv, 2), "amount": round(px_disp * mv, 2),
            "unmatched": a.get("unmatched"), "un_dir": a.get("un_dir"),
        })
    fb_raw = float(prev_close_raw or dojo.get("anchor_raw_close") or 0.0)
    if raw_intra:
        last_raw = float(raw_intra[-1]["close"])
    elif points:
        p0_c = float(points[-1]["close"] or 0.0)
        last_raw = (p0_c / scale) if (blind_active and scale > 0 and p0_c > 0) else (p0_c if p0_c > 0 else fb_raw)
    else:
        last_raw = float(raw_auction[-1]["price"]) if raw_auction else fb_raw
    lim_up_r, lim_dn_r = calc_limit_prices(prev_close_raw, ts_code, str(dojo.get("real_name") or "")) if (prev_close_raw and prev_close_raw > 0) else (None, None)
    execs, _ = _active_dojo_execs_decs(state, store)
    today_trades = [
        {"exec_id": ex.get("exec_id"), "t": (ts_r[11:16] if len(ts_r := str(ex.get("ts") or "")) >= 16 else cur_time[:5]),
         "side": ex.get("side"), "price": _scale_px(ex.get("price"), scale, blind_active), "qty": ex.get("qty")}
        for ex in execs if norm_date8(ex.get("trade_date")) == cur_date
    ]
    pre_disp = _scale_px(prev_close_raw, scale, blind_active)
    return {
        **_chart_common(state, dojo, ts_code, alias_code, blind, revealed, blind_active, scale, last_raw),
        "version": "intraday-1", "date": disp_d8, "sim_time": cur_time, "adj": "raw",
        "stale": not points and not auction_out, "source": "sim:dojo_intraday", "t_plus_zero": _is_t0(state, dojo),
        "session": {"start": "09:30", "end": "15:00", "slots": list(_SLOTS_241), "slot_count": len(_SLOTS_241)},
        "pre_close": pre_disp, "prev_close": pre_disp,
        "last": _scale_px(last_raw, scale, blind_active) if last_raw > 0 else None,
        "pct": round((last_raw / prev_close_raw - 1.0) * 100.0, 4) if (prev_close_raw and prev_close_raw > 0 and last_raw > 0) else None,
        "limit_up": _scale_px(lim_up_r, scale, blind_active), "limit_down": _scale_px(lim_dn_r, scale, blind_active),
        "points": points, "count": len(points), "auction": auction_out, "trades": today_trades,
        "notice": "道场分时时间轴固定 241 槽；双盲态按归一化坐标脱敏",
    }

# ------------------------------------------------------------ 存档点（P）与道场条件单

@_locked_dojo_uid
def save_checkpoint(uid: str, store: SimStore, md: SimMarketData, *, label: str = "") -> dict[str, Any]:
    """保存临时存档点（快捷键 P），支持后续一键回档重练。"""
    state, dojo = _load_dojo_state(uid, store)
    active_execs, active_decs = _active_dojo_execs_decs(state, store)
    cp_id, day_i, sim_t = f"cp_{uuid.uuid4().hex[:8]}", int(dojo.get("day_index") or 0), str(state.get("sim_time") or "15:00:00")
    cp_label = str(label or f"Day {day_i + 1} {sim_t[:5]}").strip()
    snap = {
        "trade_date": str(state.get("trade_date") or ""), "sim_time": sim_t,
        "cash": float(state.get("cash") or 0.0), "frozen_cash": float(state.get("frozen_cash") or 0.0),
        "realized_pnl": float(state.get("realized_pnl") or 0.0),
        **{k: copy.deepcopy(state.get(k) or ({} if k == "positions" else [])) for k in ("positions", "pending_orders", "cond_orders")},
        "equity_curve": [dict(x) for x in (state.get("equity_curve") or []) if isinstance(x, dict)],
        "dojo_fields": {
            "day_index": day_i, "current_date": str(dojo.get("current_date") or state.get("trade_date") or ""),
            "pass_count": int(dojo.get("pass_count") or 0), "revealed": bool(dojo.get("revealed", False)),
            "reveal_report": copy.deepcopy(dojo.get("reveal_report")),
            "allocations": dict(dojo.get("allocations") or {}), "stepped": bool(dojo.get("stepped", False)),
        },
        "active_execs": [dict(x) for x in active_execs], "active_decs": [dict(x) for x in active_decs],
    }
    cps = dojo.setdefault("checkpoints", [])
    cps.append({"id": cp_id, "label": cp_label, "created_at": now_str(), "day_index": day_i + 1, "sim_time": sim_t, "snapshot": snap})
    dojo["checkpoints"] = cps[-10:]
    store.save_universe(state)
    return {"checkpoint": {"id": cp_id, "label": cp_label, "day_index": day_i + 1, "sim_time": sim_t}, "session": build_dojo_view(state, store, md)}

@_locked_dojo_uid
def restore_checkpoint(uid: str, store: SimStore, md: SimMarketData, *, checkpoint_id: str | None = None) -> dict[str, Any]:
    """回档至指定存档点（默认最近一个），恢复资金/持仓/时钟与干净交易视图。"""
    state, dojo = _load_dojo_state(uid, store)
    if not (cps := list(dojo.get("checkpoints") or [])):
        raise ValueError("当前会话暂无可恢复的存档点")
    target = next((c for c in cps if str(c.get("id") or "") == str(checkpoint_id)), None) if checkpoint_id else cps[-1]
    if target is None:
        raise KeyError(f"存档点不存在: {checkpoint_id}")
    snap, df = target.get("snapshot") or {}, (target.get("snapshot") or {}).get("dojo_fields") or {}
    state.update({
        "trade_date": str(snap.get("trade_date") or state.get("trade_date") or ""),
        "sim_time": str(snap.get("sim_time") or "15:00:00"),
        "cash": float(snap.get("cash") or state.get("initial_cash") or DEFAULT_INITIAL_CASH),
        "frozen_cash": float(snap.get("frozen_cash") or 0.0),
        "realized_pnl": float(snap.get("realized_pnl") or 0.0),
        **{k: copy.deepcopy(snap.get(k) or ({} if k == "positions" else [])) for k in ("positions", "pending_orders", "cond_orders")},
        "equity_curve": [dict(x) for x in (snap.get("equity_curve") or []) if isinstance(x, dict)],
    })
    for _p in state["positions"].values():
        if isinstance(_p, dict):
            sync_position_fields(_p, state["trade_date"], state=state)
    dojo.update({
        "day_index": int(df.get("day_index") or 0), "current_date": str(df.get("current_date") or state["trade_date"]),
        "pass_count": int(df.get("pass_count") or 0), "revealed": bool(df.get("revealed", False)),
        "reveal_report": copy.deepcopy(df.get("reveal_report")),
        "restored_base_execs": [dict(x) for x in (snap.get("active_execs") or [])],
        "restored_base_decs": [dict(x) for x in (snap.get("active_decs") or [])],
        "exec_offset": len(store.load_executions(uid)), "dec_offset": len(store.load_decisions(uid)),
        **({"allocations": dict(df.get("allocations") or {})} if "allocations" in df else {}),
        **({"stepped": bool(df.get("stepped", False))} if "stepped" in df else {}),
    })
    store.save_universe(state)
    return {"restored": _cp_brief(target), "session": build_dojo_view(state, store, md)}

@_locked_dojo_uid
def add_dojo_cond_order(uid: str, store: SimStore, md: SimMarketData, payload: dict[str, Any]) -> dict[str, Any]:
    """在道场中挂设条件单（自动将双盲坐标逆映射为真实原始触发价）。"""
    state, dojo = _load_dojo_state(uid, store, require_single=True)
    ts_code, alias_code, _, _, blind_active, scale, cur_date, cur_time = _dojo_ctx(state, dojo)
    ctype = str(payload.get("type") or "stop_loss").strip()
    side_u = str(payload.get("side") or ("BUY" if ctype == "breakout_buy" else "SELL")).upper()
    raw_trig = _unscale_px(payload.get("trigger_price"), ts_code, scale, blind_active)
    qty = int(payload.get("qty") or 0)
    if qty <= 0 and side_u == "SELL" and isinstance(pos := (state.get("positions") or {}).get(ts_code), dict):
        qty = int(pos.get("qty") or 0)
    cid = f"dcond_{uuid.uuid4().hex[:8]}"
    rec = {
        "cond_id": cid, "id": cid, "ts_code": ts_code, "code": ts_code, "name": str(dojo.get("real_name") or ts_code),
        "type": ctype, "side": side_u, "qty": qty, "trigger_price": raw_trig,
        "trail_pct": payload.get("trail_pct") if payload.get("trail_pct") is not None else payload.get("pct"),
        "status": "ACTIVE", "created_at": f"{date8_to_iso(cur_date)} {cur_time}", "note": str(payload.get("note") or ""),
    }
    state.setdefault("cond_orders", []).append(rec)
    if ctype == "stop_loss" and raw_trig is not None and isinstance(pos := (state.get("positions") or {}).get(ts_code), dict):
        pos["stop_loss_1r"] = raw_trig
    store.save_universe(state)
    return {
        "ok": True,
        "cond_order": _scale_cond_orders_view({"cond_orders": [rec]}, alias_code=alias_code, scale=scale, blind_active=blind_active)[0],
        "session": build_dojo_view(state, store, md),
    }

@_locked_dojo_uid
def cancel_dojo_cond_order(uid: str, store: SimStore, md: SimMarketData, cond_id: str) -> dict[str, Any]:
    state, _ = _load_dojo_state(uid, store)
    target = next((co for co in (state.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == str(cond_id)), None)
    if target is None:
        raise KeyError(f"条件单不存在: {cond_id}")
    target["status"], target["closed_at"] = "CANCELLED", now_str()
    store.save_universe(state)
    return {"ok": True, "cond_id": cond_id, "status": "CANCELLED", "session": build_dojo_view(state, store, md)}

def _process_dojo_pending_orders(
    state: dict[str, Any], dojo: dict[str, Any], store: SimStore, ts_code: str,
    cur_date: str, bar_time: str, bar: dict[str, Any] | None, *, prev_close: float | None = None,
) -> list[dict[str, Any]]:
    pending = list(state.get("pending_orders") or [])
    if not isinstance(bar, dict) or not pending:
        return []
    uid, scale = str(state["uid"]), float(dojo.get("scale_factor") or 1.0)
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    ts_str, remaining, out_events = f"{date8_to_iso(cur_date)} {bar_time}", [], []
    for po in pending:
        if not isinstance(po, dict):
            continue
        if normalize_ts_code(str(po.get("ts_code") or ts_code)) != ts_code:
            remaining.append(po)
            continue
        if (rem_qty := max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))) <= 0:
            continue
        po_side, po_px = str(po.get("side") or "BUY").upper(), float(po.get("price") or 0.0)
        if po_side == "BUY":
            state["frozen_cash"] = round(max(0.0, float(state.get("frozen_cash") or 0.0) - po_px * rem_qty), 2)
        elif isinstance(pos_cur := (state.get("positions") or {}).get(ts_code), dict):
            pos_cur["frozen_qty"] = max(0, int(pos_cur.get("frozen_qty") or 0) - rem_qty)
        ex, res = execute_order(state, {
            "order_id": po.get("order_id"), "ts": ts_str, "ts_code": ts_code,
            "name": str(po.get("name") or dojo.get("real_name") or ts_code), "side": po_side, "qty": rem_qty,
            "order_type": str(po.get("order_type") or "limit"), "price": po_px, "trade_date": cur_date,
            "stop_loss_1r": po.get("stop_loss_1r"), "logic_tag": str(po.get("logic_tag") or ""), "mood_tag": str(po.get("mood_tag") or ""),
        }, bar=bar, prev_close=prev_close)
        if ex is not None:
            store.append_execution(uid, ex)
            disp_px = _scale_px(ex["price"], scale, blind_active)
            out_events.append({"type": "pending_filled", "order_id": po.get("order_id"), "side": ex["side"], "qty": ex["qty"], "price": disp_px, "detail": f"限价挂单成交 {ex['side']} {ex['qty']}股 @ {disp_px}"})
            if res.get("status") == "PARTIAL" and int(res.get("remaining_qty") or 0) > 0:
                remaining.append({**po, "filled_qty": int(po.get("filled_qty") or 0) + int(ex["qty"])})
        else:
            remaining.append(po)
    state["pending_orders"] = remaining
    sync_frozen_fields(state)
    return out_events

def _eval_dojo_cond_orders(
    state: dict[str, Any], dojo: dict[str, Any], store: SimStore, ts_code: str,
    cur_date: str, cur_time: str, bar: dict[str, Any] | None, *, ma5_val: float | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(bar, dict):
        return []
    active = [co for co in (state.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"]
    if not active:
        return []
    uid, scale = str(state["uid"]), float(dojo.get("scale_factor") or 1.0)
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    snap = {**bar, **({"ma5": ma5_val} if ma5_val is not None else {})}
    out_events: list[dict[str, Any]] = []
    for trig in evaluate_cond_orders(active, {ts_code: snap}, state=state):
        cid = trig["cond_id"]
        if trig.get("t1_blocked"):
            out_events.append({"type": "cond_t1_blocked", "cond_id": cid, "detail": f"条件单触发但受 T+1 锁定：{trig['detail']}"})
            continue
        qty = int(trig.get("qty") or 0)
        if qty <= 0 and trig["side"] == "SELL":
            qty = compute_available_qty((state.get("positions") or {}).get(ts_code), cur_date, ts_code, state=state)
        if qty <= 0:
            continue
        ts_str = f"{date8_to_iso(cur_date)} {cur_time}"
        ex, _ = execute_order(state, {
            "ts": ts_str, "ts_code": ts_code, "name": str(dojo.get("real_name") or ts_code),
            "side": trig["side"], "qty": qty, "order_type": "market", "trade_date": cur_date, "logic_tag": f"条件单:{trig['type']}",
        }, bar=snap)
        if ex is not None:
            store.append_execution(uid, ex)
            store.append_decision(uid, {
                "order_id": ex["order_id"], "ts": ts_str, "trade_date": cur_date, "action": trig["side"],
                "ts_code": ts_code, "logic_tag": f"条件单:{trig['type']}", "mood_tag": "冷静", "note": trig["detail"],
            })
            for co in (state.get("cond_orders") or []):
                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                    co["status"], co["triggered_at"] = "TRIGGERED", ts_str
            disp_px = _scale_px(ex["price"], scale, blind_active)
            out_events.append({"type": "cond_executed", "cond_id": cid, "side": ex["side"], "qty": ex["qty"], "price": disp_px, "detail": f"条件单触发成交 {ex['side']} {ex['qty']}股 @ {disp_px}"})
    return out_events

def _step_bar_events(
    state: dict[str, Any], dojo: dict[str, Any], store: SimStore, ts_code: str, cur_date: str,
    bar_time: str, bar: dict[str, Any] | None, *, prev_close: float | None = None, ma5_val: float | None = None,
) -> list[dict[str, Any]]:
    return (
        _process_dojo_pending_orders(state, dojo, store, ts_code, cur_date, bar_time, bar, prev_close=prev_close)
        + _eval_dojo_cond_orders(state, dojo, store, ts_code, cur_date, bar_time, bar, ma5_val=ma5_val)
    )

# ------------------------------------------------------------ 步进 / 下单 / 揭晓

def _fast_forward_multi_stock(state: dict[str, Any], dojo: dict[str, Any], allocations: dict[str, float] | None) -> float:
    if isinstance(allocations, dict) and allocations:
        total_w = sum(max(0.0, float(v)) for v in allocations.values())
        dojo["allocations"] = {str(k): round((fv / total_w) if total_w > 1.0001 else fv, 4) for k, v in allocations.items() if (fv := max(0.0, float(v))) > 0}
    alloc = dojo.get("allocations") or {}
    port_ret = sum(float(alloc.get(c["candidate_id"]) or alloc.get(c["alias"]) or 0.0) * float(c.get("forward_5d_pct") or 0.0) for c in (dojo.get("candidates") or []))
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    new_eq = round(init_cash * (1.0 + port_ret / 100.0), 2)
    state["cash"], state["realized_pnl"] = new_eq, round(new_eq - init_cash, 2)
    dojo["stepped"], dojo["day_index"] = True, int(dojo.get("forward_days") or 5)
    _append_equity_point(state, dojo.get("start_date") or "", "15:00:00", {"equity": new_eq, "cash": new_eq, "market_value": 0.0})
    return round(port_ret, 2)

@_locked_dojo_uid
def step_session(
    uid: str, store: SimStore, md: SimMarketData, *, step: str = "1d", minutes: int | None = None,
    target_time: str | None = None, pass_action: bool = False, allocations: dict[str, float] | None = None,
) -> dict[str, Any]:
    """道场步进：支持盘中 1m/5m/15m/30m/close 与日级 1d/5d，自动评估条件单及 PASS 空仓记账。"""
    state, dojo = _load_dojo_state(uid, store)
    if dojo.get("multi_stock"):
        port_ret = _fast_forward_multi_stock(state, dojo, allocations)
        store.save_universe(state)
        return {"session": build_dojo_view(state, store, md), "events": [{"type": "mainline_seat_fast_forward", "portfolio_return_pct": port_ret}]}
    ts_code, run_dates = str(dojo["ts_code"]), list(dojo.get("run_dates") or [])
    cur_idx, cur_date = int(dojo.get("day_index") or 0), str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time, events = str(state.get("sim_time") or "15:00:00"), []
    if pass_action:
        dojo["pass_count"] = int(dojo.get("pass_count") or 0) + 1
        store.append_decision(uid, {"trade_date": cur_date, "action": "PASS", "ts_code": ts_code, "logic_tag": "空仓观望", "mood_tag": "冷静", "note": "道场 PASS 空仓"})
        events.append({"type": "pass", "day_index": cur_idx + 1})
    step_s = str(step or "1d").strip().lower()
    is_intraday = (
        minutes is not None or target_time is not None
        or step_s in ("1m", "5m", "15m", "30m", "close", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30", "15:00")
        or (step_s.endswith("m") and step_s[:-1].lstrip("+").isdigit())
    )
    if is_intraday:
        rolled_new_day = False
        if parse_hhmm(cur_time) >= 1500:
            if cur_idx + 1 >= len(run_dates):
                store.save_universe(state)
                return {"session": build_dojo_view(state, store, md), "events": events + [{"type": "end_of_session", "detail": "已到本场最后一根 K 线，可揭晓复盘"}]}
            nxt_d8 = run_dates[cur_idx + 1]
            roll_res = roll_to_date(state, nxt_d8, corp_actions=md.get_corp_actions([ts_code], cur_date, nxt_d8, session_id=uid))
            cur_idx, cur_date, cur_time, rolled_new_day = cur_idx + 1, nxt_d8, "09:30:00", True
            state["sim_time"], dojo["day_index"], dojo["current_date"] = cur_time, cur_idx, cur_date
            if roll_res.get("corp_actions_applied"):
                events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})
        prev_hm = 929 if rolled_new_day else parse_hhmm(cur_time)
        new_time, _ = _advance_intraday_time(cur_time, step=step_s, minutes=minutes, target_time=target_time)
        new_hm = parse_hhmm(new_time)
        state["sim_time"] = new_time
        pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, new_time, limit=10, adjust="raw", session_id=uid)
        if state.get("pending_orders") or any(isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" for co in (state.get("cond_orders") or [])):
            tbar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
            closes_raw = [float(b["close"]) for b in (pack.get("bars") or []) if b.get("close")]
            ma5_val = round(sum(closes_raw[-5:]) / 5.0, 3) if len(closes_raw) >= 5 else None
            intra_all = pack.get("intraday_bars") or []
            step_bars = [b for b in intra_all if prev_hm < int(b.get("hhmm") or 0) <= new_hm]
            scan = [(f"{str(sb.get('time') or new_time[:5])[:5]}:00", sb) for sb in step_bars] if step_bars else (
                [(new_time, tbar)] if (not intra_all and new_hm >= 1500 and new_hm > prev_hm and isinstance(tbar, dict)) else []
            )
            for sb_hms, sb in scan:
                events.extend(_step_bar_events(state, dojo, store, ts_code, cur_date, sb_hms, sb, prev_close=pack.get("prev_close"), ma5_val=ma5_val))
        last_raw = float(pack.get("last_price") or 0.0)
        _mark_pos(state, ts_code, cur_date, last_raw)
        _append_equity_point(state, cur_date, new_time, compute_equity(state, {ts_code: last_raw} if last_raw > 0 else None))
        store.save_universe(state)
        return {"session": build_dojo_view(state, store, md), "events": events}
    n_days = max(1, min(10, 5 if step_s == "5d" else (int(step_s[:-1]) if step_s.endswith("d") and step_s[:-1].isdigit() else 1)))
    for _ in range(n_days):
        if cur_idx + 1 >= len(run_dates):
            events.append({"type": "end_of_session", "detail": "已到本场最后一根 K 线"})
            break
        nxt_d8 = run_dates[cur_idx + 1]
        bars_nxt = md.get_daily_bars(ts_code, nxt_d8, limit=6, adjust="raw", session_id=uid)
        nxt_bar = bars_nxt[-1] if bars_nxt else None
        roll_res = roll_to_date(
            state, nxt_d8, corp_actions=md.get_corp_actions([ts_code], cur_date, nxt_d8, session_id=uid),
            mark_prices=({ts_code: float(nxt_bar["raw_close"])} if nxt_bar else None),
        )
        state["sim_time"], cur_idx, cur_date = "15:00:00", cur_idx + 1, nxt_d8
        dojo["day_index"], dojo["current_date"] = cur_idx, cur_date
        if roll_res.get("corp_actions_applied"):
            events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})
        if nxt_bar is not None:
            closes_r = [float(b["raw_close"]) for b in bars_nxt if b.get("raw_close")]
            events.extend(_step_bar_events(
                state, dojo, store, ts_code, cur_date, "15:00:00", nxt_bar,
                prev_close=float(bars_nxt[-2]["raw_close"]) if len(bars_nxt) >= 2 else None,
                ma5_val=round(sum(closes_r[-5:]) / 5.0, 3) if len(closes_r) >= 5 else None,
            ))
    store.save_universe(state)
    return {"session": build_dojo_view(state, store, md), "events": events}

@_locked_dojo_uid
def place_dojo_order(uid: str, store: SimStore, md: SimMarketData, payload: dict[str, Any]) -> dict[str, Any]:
    """道场内下单（自动处理双盲归一化坐标 → 真实原始价映射与主线多票仓位分配）。"""
    state, dojo = _load_dojo_state(uid, store)
    if dojo.get("multi_stock"):
        cid, allocs = str(payload.get("candidate_id") or payload.get("ts_code") or "").strip(), dojo.setdefault("allocations", {})
        if cid:
            if str(payload.get("side") or "BUY").upper() == "SELL":
                allocs.pop(cid, None)
            else:
                allocs[cid] = round(max(0.0, min(1.0, float(payload.get("position_pct") or payload.get("weight") or 0.5))), 4)
        store.save_universe(state)
        return {"ok": True, "status": "ALLOCATED", "allocations": dict(allocs), "session": build_dojo_view(state, store, md)}
    ts_code, _, _, _, blind_active, scale, cur_date, cur_time = _dojo_ctx(state, dojo)
    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=5, adjust="raw", session_id=uid)
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    if not isinstance(today_bar, dict):
        raise ValueError("当前时间点暂无可用行情 K 线")
    exec_bar = build_instant_exec_bar(pack, cur_time) or today_bar
    raw_last = float(exec_bar.get("raw_close") or exec_bar.get("close") or today_bar.get("raw_close") or today_bar.get("close") or 0.0)
    prev_close = pack.get("prev_close")
    side, otype = str(payload.get("side") or "BUY").upper(), str(payload.get("order_type") or "market").lower()
    raw_price, raw_sl = _unscale_px(payload.get("price"), ts_code, scale, blind_active), _unscale_px(payload.get("stop_loss_1r"), ts_code, scale, blind_active)
    qty, pos_pct = int(payload.get("qty") or 0), payload.get("position_pct")
    if qty <= 0 and pos_pct is not None and float(pos_pct) > 0:
        frac = min(1.0, float(pos_pct))
        if side == "BUY":
            if (ref_px := raw_price or raw_last) > 0:
                qty = int((max(0.0, float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0)) * frac * 0.998) // (ref_px * 100.0)) * 100
        else:
            avail_q = compute_available_qty((state.get("positions") or {}).get(ts_code), cur_date, ts_code, state=state)
            qty = avail_q if frac >= 0.99 else min(avail_q, max(100, int((avail_q * frac) // 100) * 100) if avail_q >= 100 else avail_q)
    oid, ts_str = f"dord_{cur_date}_{uuid.uuid4().hex[:8]}", f"{date8_to_iso(cur_date)} {cur_time}"
    order_req: dict[str, Any] = {
        "order_id": oid, "ts": ts_str, "ts_code": ts_code, "name": str(dojo.get("real_name") or ""),
        "side": side, "qty": qty, "order_type": otype, "price": raw_price, "trade_date": cur_date,
        "stop_loss_1r": raw_sl, "logic_tag": str(payload.get("logic_tag") or ""),
        "mood_tag": str(payload.get("mood_tag") or ""), "in_plan": bool(payload.get("in_plan", False)),
    }
    env_snap = md.build_env_snapshot(cur_date, cur_time, is_live=False, focus_ts_code=ts_code)
    disc = audit_discipline(order_req, state, env_snap, quote_or_bar={**exec_bar, "prev_close": prev_close})
    order_req["discipline_flags"] = list(disc["flag_codes"])
    execution, match_res = execute_order(state, order_req, bar=exec_bar, prev_close=prev_close)
    status = str(match_res.get("status") or "REJECTED")
    dec_rec = store.append_decision(uid, {
        "order_id": execution["order_id"] if execution else oid, "ts": ts_str, "trade_date": cur_date,
        "action": side, "ts_code": ts_code, "logic_tag": order_req["logic_tag"], "mood_tag": order_req["mood_tag"],
        "stop_loss_1r": raw_sl, "note": str(payload.get("note") or payload.get("override_reason") or ""),
        "discipline_flags": list(disc["flag_codes"]),
        "env_snapshot": {"regime": env_snap.get("regime"), "sentiment": env_snap.get("sentiment"), "gate_status": env_snap.get("gate_status")},
    })
    pending_rec = None
    if execution is not None:
        store.append_execution(uid, execution)
    elif status == "PENDING":
        pending_rec = {
            "order_id": oid, "ts_code": ts_code, "name": order_req["name"], "side": side, "qty": qty,
            "filled_qty": 0, "price": round_price(float(raw_price or raw_last), ts_code),
            "order_type": otype, "trade_date": cur_date, "created_at": ts_str, "status": "PENDING",
            "tif": "GTC" if parse_hhmm(cur_time) >= 1500 else "DAY",
            "logic_tag": order_req["logic_tag"], "mood_tag": order_req["mood_tag"],
            "stop_loss_1r": raw_sl, "note": str(payload.get("note") or ""),
        }
        state.setdefault("pending_orders", []).append(pending_rec)
        sync_frozen_fields(state)
    _append_equity_point(state, cur_date, cur_time, compute_equity(state, {ts_code: raw_last} if raw_last > 0 else None))
    store.save_universe(state)
    return {
        "ok": status in ("FILLED", "PARTIAL", "PENDING"), "needs_confirm": False, "status": status,
        "match": match_res, "execution": execution, "order": pending_rec or execution,
        "decision": dec_rec, "discipline": disc, "session": build_dojo_view(state, store, md),
    }

def _score_to_grade(score: float, thresholds: tuple[float, float, float, float] = (88, 76, 64, 50)) -> str:
    return next((g for g, th in zip(("S", "A", "B", "C"), thresholds) if score >= th), "D")

def _review_dict(rev_doc: dict[str, Any], *, with_filename: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"found": bool(rev_doc.get("found")), "trade_date": rev_doc.get("trade_date") or "", "excerpt": str(rev_doc.get("content") or "")[:1200]}
    if with_filename:
        out["filename"] = rev_doc.get("filename") or ""
    return out

def _diagnose_quadrant_and_grade(
    *, scenario: str, user_ret: float, bh_ret: float | None, ma5_ret: float | None,
    summary: dict[str, Any], round_trips: list[dict[str, Any]], pass_count: int,
) -> tuple[str, str, str, float]:
    """返回 (grade S/A/B/C/D, quadrant_label, diagnosis_text, numeric_score)。"""
    viol_cnt = int(((summary.get("discipline_breakdown") or {}).get("violation") or {}).get("count") or 0)
    trade_cnt = int(summary.get("exec_count") or 0)
    if scenario == "high_fade" and trade_cnt == 0 and (bh_ret is not None and bh_ret < -2.0):
        score = min(98.0, 82.0 + round(-bh_ret, 2) * 1.2 + min(8.0, pass_count * 2.0))
        return ("S" if score >= 90 else "A"), "空仓避险大师", f"高位退潮期全程管住手（PASS {pass_count} 次），完美躲过 {bh_ret:.2f}% 下跌，空仓就是顶级 Alpha！", round(score, 1)
    score = 68.0 + (max(-20.0, min(25.0, (user_ret - bh_ret) * 1.5)) if bh_ret is not None else 0.0) + (max(-12.0, min(15.0, (user_ret - ma5_ret) * 1.0)) if ma5_ret is not None else 0.0)
    score = max(10.0, min(100.0, score + max(-15.0, min(15.0, user_ret * 1.1)) - viol_cnt * 12.0 + (5.0 if viol_cnt == 0 and trade_cnt > 0 else 0.0)))
    grade, avg_mae, avg_mfe, cap, sold_early = _score_to_grade(score), summary.get("avg_mae_pct"), summary.get("avg_mfe_pct"), summary.get("avg_capture_ratio"), int(summary.get("sold_too_early_count") or 0)
    if trade_cnt == 0:
        return (grade, "空仓避险", f"全程空仓避开了 {bh_ret:.2f}% 跌幅，纪律克制。", round(score, 1)) if (bh_ret is not None and bh_ret <= 0) else (grade, "观望踏空", f"本轮全程未出手，错过了标的 {bh_ret or 0.0:+.2f}% 走势。", round(score, 1))
    if sold_early > 0 or (cap is not None and cap < 0.45 and (avg_mfe or 0) > 4.0):
        return grade, "拿不住卖飞", f"买点尚可（平均 MFE {avg_mfe or 0:.2f}%），但利润捕获率偏低（卖飞 {sold_early} 笔），需用 MA5/结构追踪替代拍脑袋止盈。", round(score, 1)
    if avg_mae is not None and avg_mae <= -5.0 and user_ret >= 0:
        return grade, "扛单硬熬", f"虽最终获利 {user_ret:+.2f}%，但盘中最大浮亏达 {avg_mae:.2f}%，依赖扛单回本风险极高。", round(score, 1)
    if avg_mae is not None and avg_mae <= -4.0 and user_ret < 0:
        return grade, "逆势被套", f"进场即承受 {avg_mae:.2f}% 不利偏移且止损滞后，合计收益 {user_ret:+.2f}%，建议严守 1R 事前止损。", round(score, 1)
    return grade, "精准狙击", f"节奏清晰、回撤受控，本轮收益 {user_ret:+.2f}%（违纪 {viol_cnt} 笔），继续固化买点与退出纪律。", round(score, 1)

@_locked_dojo_uid
def reveal_session(uid: str, store: SimStore, md: SimMarketData, *, allocations: dict[str, float] | None = None) -> dict[str, Any]:
    """揭晓时刻：撕开真实标的/日期/板块、提取历史日复盘、四维基准对比与 S/A/B/C/D 诊断。"""
    state, dojo = _load_dojo_state(uid, store)
    if dojo.get("multi_stock"):
        if not dojo.get("stepped"):
            _fast_forward_multi_stock(state, dojo, allocations)
        cands = list(dojo.get("candidates") or [])
        ranked = sorted(cands, key=lambda x: float(x.get("forward_5d_pct") or 0.0), reverse=True)
        dragon = ranked[0] if ranked else None
        avg_ret = round(sum(float(c.get("forward_5d_pct") or 0.0) for c in cands) / max(1, len(cands)), 2)
        eq, init_cash = compute_equity(state), float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
        user_ret = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
        alloc = dojo.get("allocations") or {}
        picked_dragon = bool(dragon and (float(alloc.get(dragon["candidate_id"]) or 0.0) > 0 or float(alloc.get(dragon["alias"]) or 0.0) > 0))
        alpha = round(user_ret - avg_ret, 2)
        score = max(15.0, min(100.0, 65.0 + alpha * 2.5 + (15.0 if picked_dragon else 0.0)))
        report = {
            "multi_stock": True, "grade": _score_to_grade(score, (88, 76, 62, 48)), "score": round(score, 1),
            "quadrant": "真龙卡位王" if picked_dragon else ("板块共振" if alpha >= 0 else "误选跟风"),
            "diagnosis": f"组合 5 日收益 {user_ret:+.2f}% vs 板块等权均值 {avg_ret:+.2f}%（超额 {alpha:+.2f}%）。" + (
                f"成功命中真龙 {dragon['name']}({dragon['ts_code']}) +{dragon['forward_5d_pct']:.2f}%！" if (picked_dragon and dragon)
                else (f"真龙实为 {dragon['name']}({dragon['ts_code']}) {dragon['forward_5d_pct']:+.2f}%。" if dragon else "")
            ),
            "sector_code": dojo.get("sector_code") or "", "sector_name": dojo.get("sector_name") or "", "start_date": dojo.get("start_date") or "",
            "benchmarks": {"user_return_pct": user_ret, "sector_equal_weight_pct": avg_ret, "dragon_return_pct": float(dragon["forward_5d_pct"]) if dragon else None, "alpha_vs_sector_pct": alpha},
            "ranking": [
                {"rank": idx + 1, "candidate_id": c["candidate_id"], "alias": c["alias"], "ts_code": c["ts_code"],
                 "name": c["name"], "forward_5d_pct": c["forward_5d_pct"],
                 "user_weight": float(alloc.get(c["candidate_id"]) or alloc.get(c["alias"]) or 0.0), "is_dragon": idx == 0}
                for idx, c in enumerate(ranked)
            ],
            "daily_review": _review_dict(md.get_daily_review(str(dojo.get("start_date") or ""))),
        }
    else:
        ts_code, start_date = str(dojo["ts_code"]), str(dojo["start_date"])
        cur_date, cur_time = str(state.get("trade_date") or dojo.get("current_date") or start_date), str(state.get("sim_time") or "15:00:00")
        pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=240, adjust="qfq_at_asof", session_id=uid)
        last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)
        _mark_pos(state, ts_code, cur_date, last_raw)
        execs, decs = _active_dojo_execs_decs(state, store)
        _price_series = lambda code, s8, e8: [b for b in md.get_daily_bars(code, e8, limit=260, adjust="raw", session_id=uid) if b["trade_date"] >= norm_date8(s8)]
        round_trips = _analytics.build_round_trips(execs, decs, price_series_fn=_price_series)
        summary = _analytics.compute_summary(state, execs, decs, round_trips, benchmark_bars=_price_series(ts_code, start_date, cur_date))
        user_ret, bench = float(summary.get("total_return_pct") or 0.0), summary.get("benchmarks") or {}
        bh_ret, ma5_ret, orig_pnl = bench.get("buy_and_hold_pct"), bench.get("ma5_stop_pct"), dojo.get("mistake_orig_pnl_pct")
        grade, quad, diag, num_score = _diagnose_quadrant_and_grade(
            scenario=str(dojo.get("scenario") or ""), user_ret=user_ret, bh_ret=bh_ret, ma5_ret=ma5_ret,
            summary=summary, round_trips=round_trips, pass_count=int(dojo.get("pass_count") or 0),
        )
        rev_doc = md.get_daily_review(cur_date)
        rev_doc = rev_doc if rev_doc.get("found") else md.get_daily_review(start_date)
        report = {
            "multi_stock": False, "ts_code": ts_code, "name": dojo.get("real_name") or md.get_stock_name(ts_code) or ts_code,
            "sector_code": dojo.get("sector_code") or "", "sector_name": dojo.get("sector_name") or "",
            "start_date": start_date, "current_date": cur_date, "grade": grade, "score": num_score, "quadrant": quad, "diagnosis": diag,
            "benchmarks": {
                "user_return_pct": user_ret, "buy_and_hold_pct": bh_ret, "ma5_stop_pct": ma5_ret, "mistake_orig_pnl_pct": orig_pnl,
                "alpha_vs_bh_pct": round(user_ret - float(bh_ret), 2) if bh_ret is not None else None,
                "alpha_vs_ma5_pct": round(user_ret - float(ma5_ret), 2) if ma5_ret is not None else None,
                "alpha_vs_orig_pct": round(user_ret - float(orig_pnl), 2) if orig_pnl is not None else None,
            },
            "t_cost": _compute_t_cost_metrics(state, dojo, last_raw, scale=1.0, blind_active=False),
            "summary": summary, "round_trips": round_trips, "daily_review": _review_dict(rev_doc, with_filename=True),
            "retest_mistake": store.record_retest_result(str(dojo["mistake_id"]), user_ret) if dojo.get("mistake_id") else None,
            "postmortem_markdown": _analytics.generate_postmortem_markdown(state, summary, round_trips),
        }
    dojo["revealed"], dojo["reveal_report"] = True, report
    store.save_universe(state)
    return {"reveal": report, "session": build_dojo_view(state, store, md, include_post_reveal=True)}
