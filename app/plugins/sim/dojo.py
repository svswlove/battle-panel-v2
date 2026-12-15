# -*- coding: utf-8 -*-
"""app/plugins/sim/dojo.py · 模式二：K 线训练道场引擎。

支持：
  - 7 大经典场景 + 自由指定任意标的/起始日（纯在线 eltdx 零本地库可用）；
  - 双盲脱敏模式 / 自由明牌模式 / 分时图训练 / 日K+分时联动（split）；
  - 分时训练底仓做 T（base_pos_pct=50 等），实时追踪摊薄成本线与做 T 超额收益；
  - 临时存档点（checkpoint / restore）一键回档重练；
  - 道场条件单（支持原生 kline v2 成本线拖拽止盈止损）步进自动触发；
  - 标准 kline v2 同构端点（build_dojo_kline / build_dojo_intraday）。

所有行情与历史环境严格走 SimMarketData / PluginContext 受控通道；
账本落盘严格走 SimStore 封装（零直写文件、零直连库、零外网）。
"""
from __future__ import annotations

import contextlib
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
    SimMarketData,
    build_instant_exec_bar,
    date8_to_iso,
    norm_date8,
    parse_hhmm,
)
from app.plugins.sim.matching import (
    audit_discipline,
    calc_limit_prices,
    compute_available_qty,
    compute_equity,
    evaluate_cond_orders,
    execute_order,
    normalize_ts_code,
    roll_to_date,
    round_price,
    sync_position_fields,
    universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str


def _locked_dojo_uid(fn: Any) -> Any:
    """按道场宇宙 uid 串行化完整读改写事务，防止并发 /step 与 /order 互相覆写丢更新。"""
    @functools.wraps(fn)
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        uid = args[0] if args else kwargs.get("uid", "")
        with universe_lock(str(uid)):
            return fn(*args, **kwargs)
    return _wrapped

__all__ = [
    "DOJO_SCENARIOS",
    "add_dojo_cond_order",
    "build_dojo_intraday",
    "build_dojo_kline",
    "build_dojo_view",
    "cancel_dojo_cond_order",
    "list_scenarios",
    "place_dojo_order",
    "restore_checkpoint",
    "reveal_session",
    "save_checkpoint",
    "start_session",
    "step_session",
]

DOJO_SCENARIOS: tuple[dict[str, Any], ...] = (
    {
        "id": "ice_rebound",
        "name": "冰点反核",
        "badge": "情绪博弈",
        "difficulty": "中级",
        "summary": "情绪冰点或连续退潮后捕捉资金回流反核买点，练先手与止损边界。",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "mainline_divergence",
        "name": "主线分歧",
        "badge": "龙头承接",
        "difficulty": "进阶",
        "summary": "强势主线板块加速后的首次大分歧窗口，检验弱转强识别与仓位节奏。",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "trend_hold",
        "name": "主升格局",
        "badge": "防卖飞",
        "difficulty": "进阶",
        "summary": "趋势主升段震荡洗盘训练，克服盈利焦虑、用 MA5/结构止盈提升 MFE 捕获率。",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "high_fade",
        "name": "高位退潮逃生",
        "badge": "空仓大师",
        "difficulty": "地狱",
        "summary": "高位加速后遇退潮拐点；学会 PASS 空仓观望或果断止损，本场空仓避险可拿 S/A 高分！",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "mistake_retest",
        "name": "错题本匿名重考",
        "badge": "精准纠偏",
        "difficulty": "定制",
        "summary": "从个人错题本抽取真实亏损股并彻底双盲脱敏，和当年的自己正面复考对决！",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "random_blind",
        "name": "随机双盲",
        "badge": "全周期实战",
        "difficulty": "通用",
        "summary": "从历史行情库或在线 eltdx 随机抽取活跃标的与交易窗口，纯盘面与环境盲考。",
        "default_days": 0,
        "unlimited": True,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "mainline_seat",
        "name": "主线多票卡位训练",
        "badge": "选龙卡位",
        "difficulty": "旗舰",
        "summary": "强势板块启动日同屏盲选 4~6 只匿名候选股分配仓位，一键快进 5 日验真龙头与跟风分化！",
        "default_days": 5,
        "unlimited": False,
        "multi_stock": True,
        "supports_intraday": False,
    },
)

_SCENARIO_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in DOJO_SCENARIOS}
_WARMUP_BARS = 60
_DEFAULT_DAILY_DAYS = 120
_DEFAULT_INTRADAY_DAYS = 20
_POST_REVEAL_BARS = 15
_SYNTH_BASE_DATE = _dt.date(2020, 1, 1)
_SYNTH_BASE_IDX = 1000
_VALID_MODES: frozenset[str] = frozenset({"free", "blind", "intraday", "kline"})
_INTRADAY_RECENT_DAYS = 85


def _intraday_slots_241() -> list[str]:
    """标准 A 股分时 241 槽：09:30..11:30（121 槽）+ 13:01..15:00（120 槽）。"""
    slots: list[str] = []
    for m in range(9 * 60 + 30, 11 * 60 + 31):
        slots.append(f"{m // 60:02d}:{m % 60:02d}")
    for m in range(13 * 60 + 1, 15 * 60 + 1):
        slots.append(f"{m // 60:02d}:{m % 60:02d}")
    return slots


_SLOTS_241: tuple[str, ...] = tuple(_intraday_slots_241())


def list_scenarios() -> list[dict[str, Any]]:
    """返回全部 7 种道场场景元数据副本。"""
    return [copy.deepcopy(s) for s in DOJO_SCENARIOS]


def _open_db(md: SimMarketData, name: str) -> Any | None:
    ctx = getattr(md, "ctx", None)
    fn = getattr(ctx, "db_read", None) if ctx is not None else None
    if not callable(fn):
        return None
    try:
        return fn(name)
    except Exception:  # noqa: BLE001
        return None


def _make_alias(rng: random.Random, seed_hint: str = "") -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    if seed_hint:
        h = int(hashlib.sha256(seed_hint.encode("utf-8")).hexdigest()[:8], 16)
        letter = letters[h % len(letters)]
        num = 100 + (h // 29) % 899
        return f"代号-{letter}{num}"
    return f"代号-{rng.choice(letters)}{rng.randint(100, 999)}"


def _synth_day_str(day_idx: int) -> str:
    """将相对交易日序号映射为无泄露虚拟日期字符串（YYYY-MM-DD）。"""
    return (_SYNTH_BASE_DATE + _dt.timedelta(days=max(0, int(day_idx)))).strftime("%Y-%m-%d")


def _synth_day8(day_idx: int) -> str:
    return (_SYNTH_BASE_DATE + _dt.timedelta(days=max(0, int(day_idx)))).strftime("%Y%m%d")


def _avail_5m_codes(md: SimMarketData) -> set[str]:
    pdir = md._get_parquet_dir("tdx_5m")  # noqa: SLF001
    if pdir is None:
        return set()
    out: set[str] = set()
    try:
        for p in pdir.glob("*.parquet"):
            stem = p.stem.split(".")[0]
            if len(stem) == 6 and stem.isdigit():
                out.add(stem)
    except OSError:
        return set()
    return out


def _annotate_exec_pnl(execs: list[dict[str, Any]]) -> list[tuple[float | None, float | None]]:
    """为成交列表补齐单笔已实现盈亏（优先复用落盘字段，旧记录按轻量 FIFO 实时补算）。"""
    queues: dict[str, list[list[float]]] = {}
    out: list[tuple[float | None, float | None]] = []
    for ex in execs:
        side = str(ex.get("side") or "").upper()
        code = str(ex.get("ts_code") or "")
        qty = int(ex.get("qty") or 0)
        amt = float(ex.get("amount") or 0.0)
        fee = float(ex.get("fee") or 0.0)
        q = queues.setdefault(code, [])
        if side == "BUY":
            if qty > 0:
                unit_c = (amt + fee) / qty if amt > 0 else float(ex.get("price") or 0.0)
                q.append([float(qty), unit_c])
            out.append((None, None))
            continue
        rem = float(max(0, qty))
        cost_closed = 0.0
        while rem > 0 and q:
            head = q[0]
            take = min(head[0], rem)
            cost_closed += take * head[1]
            head[0] -= take
            rem -= take
            if head[0] <= 1e-6:
                q.pop(0)
        saved_pnl = ex.get("realized_pnl")
        saved_pct = ex.get("realized_pnl_pct")
        if saved_pnl is not None:
            rpnl = round(float(saved_pnl), 2)
            if saved_pct is not None:
                rpct = round(float(saved_pct), 2)
            else:
                cb = float(ex.get("cost_basis") or cost_closed or 0.0)
                rpct = round((rpnl / cb) * 100.0, 2) if cb > 0 else 0.0
            out.append((rpnl, rpct))
        elif cost_closed > 0:
            rpnl = round((amt - fee) - cost_closed, 2)
            rpct = round((rpnl / cost_closed) * 100.0, 2)
            out.append((rpnl, rpct))
        else:
            out.append((None, None))
    return out


def _get_stock_kline_window(
    md: SimMarketData,
    ts_code: str,
    start_date: str,
    *,
    warmup: int = _WARMUP_BARS,
    forward: int | None = _DEFAULT_DAILY_DAYS + _POST_REVEAL_BARS,
    session_id: str = "dojo_sample",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (<= start_date 历史日线, > start_date 未来日线)，本地 DB 优先 + eltdx 在线全覆盖；forward=None 拉取全量后续历史。"""
    code = normalize_ts_code(ts_code)
    s8 = norm_date8(start_date)
    hist = md.get_daily_bars(code, s8, limit=warmup, adjust="raw", strict_before=False, session_id=session_id)
    conn = _open_db(md, "track_pool.db")
    fut: list[dict[str, Any]] = []
    if conn is not None:
        try:
            with contextlib.closing(conn):
                if forward is None:
                    rows = conn.execute(
                        "SELECT trade_date, open, high, low, close, vol, amount FROM kline "
                        "WHERE ts_code = ? AND trade_date > ? ORDER BY trade_date ASC",
                        (code, s8),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT trade_date, open, high, low, close, vol, amount FROM kline "
                        "WHERE ts_code = ? AND trade_date > ? ORDER BY trade_date ASC LIMIT ?",
                        (code, s8, max(1, int(forward))),
                    ).fetchall()
                for td, o, h, l, c, vol, amt in rows:
                    if None in (o, h, l, c):
                        continue
                    fo, fh, fl, fc = float(o), float(h), float(l), float(c)
                    fut.append({
                        "trade_date": norm_date8(td),
                        "open": fo, "high": fh, "low": fl, "close": fc,
                        "raw_open": fo, "raw_high": fh, "raw_low": fl, "raw_close": fc,
                        "volume": float(vol or 0.0),
                        "amount": float(amt or 0.0),
                    })
        except Exception:  # noqa: BLE001
            fut = []

    # 纯在线 eltdx 补齐（零本地库或指定任意标的/起始日均可开箱即用）
    if (not hist or not fut) and md.mem_cache.has_hist_call():
        gap = md.mem_cache.trading_days_gap(s8)
        need_count = 2000 if forward is None else min(2000, max(540, gap + warmup + int(forward) + 20))
        all_online = md.mem_cache.get_daily_pit(
            session_id, code, "20991231", limit=need_count, adjust="raw"
        )
        if all_online:
            if not hist:
                hist = [b for b in all_online if b["trade_date"] <= s8][-warmup:]
            if not fut:
                all_fut = [b for b in all_online if b["trade_date"] > s8]
                fut = all_fut if forward is None else all_fut[: max(1, int(forward))]
    return hist, fut


def _is_zombie_flat_window(hist: list[dict[str, Any]], fut: list[dict[str, Any]]) -> bool:
    """判定是否为僵尸横盘窗口（过滤极低波动/长期停滞样本）。"""
    window = (hist[-5:] + fut[:12]) if fut else hist[-15:]
    if len(window) < 6:
        return False
    highs = [float(b.get("raw_high") or b.get("high") or 0.0) for b in window]
    lows = [float(b.get("raw_low") or b.get("low") or 0.0) for b in window if float(b.get("raw_low") or b.get("low") or 0.0) > 0]
    closes = [float(b.get("raw_close") or b.get("close") or 0.0) for b in window if float(b.get("raw_close") or b.get("close") or 0.0) > 0]
    if not highs or not lows or len(closes) < 5:
        return False
    min_l = min(lows)
    max_h = max(highs)
    span_pct = (max_h - min_l) / min_l * 100.0 if min_l > 0 else 0.0
    rets = [abs(closes[i] / closes[i - 1] - 1.0) * 100.0 for i in range(1, len(closes)) if closes[i - 1] > 0]
    avg_abs_ret = (sum(rets) / len(rets)) if rets else 0.0
    return span_pct < 4.5 or avg_abs_ret < 0.45


def _candidate_stocks_on_date(
    md: SimMarketData,
    date8: str,
    *,
    sector_code: str | None = None,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """毫秒级从 amv_board.db / track_pool.db / 在线高流动池取活跃候选股。"""
    d_iso = date8_to_iso(date8)
    conn = _open_db(md, "amv_board.db")
    out: list[dict[str, Any]] = []
    if conn is not None and d_iso:
        try:
            with contextlib.closing(conn):
                if sector_code:
                    rows = conn.execute(
                        "SELECT stock_code, stock_name, sector_code, amt, contrib, rank "
                        "FROM stock_top WHERE sector_code = ? AND date = ? ORDER BY rank ASC LIMIT ?",
                        (sector_code, d_iso, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT stock_code, stock_name, sector_code, amt, contrib, rank "
                        "FROM stock_top WHERE date = ? ORDER BY amt DESC LIMIT ?",
                        (d_iso, limit),
                    ).fetchall()
                seen: set[str] = set()
                for sc, sn, secc, amt, contrib, rnk in rows:
                    c6 = str(sc or "").strip().split(".")[0]
                    if len(c6) != 6 or not c6.isdigit() or c6 in seen:
                        continue
                    seen.add(c6)
                    ts = normalize_ts_code(c6)
                    out.append({
                        "ts_code": ts,
                        "code6": c6,
                        "name": str(sn or "") or md.get_stock_name(ts),
                        "sector_code": str(secc or ""),
                        "amt": float(amt or 0.0),
                        "contrib": float(contrib or 0.0),
                        "rank": int(rnk or 99),
                    })
        except Exception:  # noqa: BLE001
            out = []
    if out:
        return out

    conn2 = _open_db(md, "track_pool.db")
    if conn2 is not None:
        try:
            with contextlib.closing(conn2):
                rows = conn2.execute(
                    "SELECT DISTINCT ts_code FROM kline WHERE trade_date = ? LIMIT ?",
                    (norm_date8(date8), limit),
                ).fetchall()
                if not rows:
                    rows = conn2.execute("SELECT DISTINCT ts_code FROM kline LIMIT ?", (limit,)).fetchall()
                for (ts,) in rows:
                    nts = normalize_ts_code(str(ts or ""))
                    if not nts:
                        continue
                    out.append({
                        "ts_code": nts,
                        "code6": nts.split(".")[0],
                        "name": md.get_stock_name(nts) or nts,
                        "sector_code": "",
                        "amt": 0.0,
                        "contrib": 0.0,
                        "rank": 1,
                    })
        except Exception:  # noqa: BLE001
            pass
    if out:
        return out

    # 纯在线零本地库兜底：HS300 成分股或精选高流动池
    if md.mem_cache.has_hist_call():
        hs300 = md.mem_cache.get_hs300_members()
        pool = hs300[:limit] if hs300 else list(CURATED_LIQUID_STOCKS[:limit])
        for idx, code in enumerate(pool):
            nts = normalize_ts_code(code)
            if not nts:
                continue
            out.append({
                "ts_code": nts,
                "code6": nts.split(".")[0],
                "name": md.get_stock_name(nts) or nts,
                "sector_code": "",
                "amt": 0.0,
                "contrib": 0.0,
                "rank": idx + 1,
            })
    return out


def _sector_name_lookup(md: SimMarketData, sector_code: str, date8: str) -> str:
    if not sector_code:
        return ""
    conn = _open_db(md, "amv_board.db")
    if conn is None:
        return ""
    try:
        with contextlib.closing(conn):
            row = conn.execute(
                "SELECT name FROM sector_daily WHERE code = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                (sector_code, date8_to_iso(date8)),
            ).fetchone()
            return str(row[0]) if row and row[0] else ""
    except Exception:  # noqa: BLE001
        return ""


def _pick_dates_for_scenario(
    md: SimMarketData,
    scenario: str,
    rng: random.Random,
    *,
    min_forward: int = 10,
    prefer_recent_days: int | None = None,
) -> list[tuple[str, str, str]]:
    """返回候选 [(date8, sector_code, sector_name), ...]。"""
    all_dates = md.list_trading_dates()
    if not all_dates:
        conn_tp = _open_db(md, "track_pool.db")
        if conn_tp is not None:
            try:
                with contextlib.closing(conn_tp):
                    all_dates = [
                        norm_date8(r[0])
                        for r in conn_tp.execute(
                            "SELECT DISTINCT trade_date FROM kline ORDER BY trade_date ASC"
                        ).fetchall()
                        if norm_date8(r[0])
                    ]
            except Exception:  # noqa: BLE001
                all_dates = []
    if not all_dates:
        return []

    win = md.detect_data_windows()
    dojo_win = win.get("dojo_2y") or {}
    if dojo_win.get("available") and dojo_win.get("start") and dojo_win.get("end"):
        scoped = [d for d in all_dates if dojo_win["start"] <= d <= dojo_win["end"]]
        if len(scoped) >= 5:
            all_dates = scoped

    eff_min_fwd = max(1, int(min_forward))
    if len(all_dates) <= eff_min_fwd + _WARMUP_BARS:
        eff_min_fwd = min(eff_min_fwd, max(2, len(all_dates) // 3))
    usable = (
        all_dates[:-eff_min_fwd]
        if len(all_dates) > eff_min_fwd + 2
        else (all_dates[:-1] if len(all_dates) > 1 else all_dates)
    )
    if len(usable) > _WARMUP_BARS + 20:
        usable = usable[_WARMUP_BARS:]
    elif len(usable) > 25:
        usable = usable[15:]
    usable_set = set(usable)
    recent_set: set[str] = set()
    if prefer_recent_days and prefer_recent_days > 0 and usable:
        recent_set = set(usable[-int(prefer_recent_days):])
    candidates: list[tuple[str, str, str]] = []

    if scenario in ("ice_rebound", "high_fade"):
        conn = _open_db(md, "track_pool.db")
        if conn is not None and usable:
            try:
                with contextlib.closing(conn):
                    hi_d8 = usable[-1]
                    if scenario == "ice_rebound":
                        rows = conn.execute(
                            "SELECT trade_date FROM sentiment "
                            "WHERE trade_date <= ? AND (stage IN ('冰点', '退潮', '分歧') OR zt_total <= 38 OR dt_total >= 15) "
                            "ORDER BY trade_date DESC LIMIT 480",
                            (hi_d8,),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT trade_date FROM sentiment "
                            "WHERE trade_date <= ? AND (stage IN ('高潮', '退潮', '加速') OR zt_total >= 80) "
                            "ORDER BY trade_date DESC LIMIT 480",
                            (hi_d8,),
                        ).fetchall()
                    for (td,) in rows:
                        d8 = norm_date8(td)
                        if d8 in usable_set:
                            candidates.append((d8, "", ""))
            except Exception:  # noqa: BLE001
                pass

    if scenario in ("mainline_divergence", "mainline_seat", "trend_hold"):
        conn = _open_db(md, "amv_board.db")
        if conn is not None and usable:
            try:
                with contextlib.closing(conn):
                    lo_iso = date8_to_iso(usable[0])
                    hi_iso = date8_to_iso(usable[-1])
                    if scenario == "mainline_seat":
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d1 > 0 ORDER BY d1 DESC LIMIT 480",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    elif scenario == "mainline_divergence":
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d5 > 0 ORDER BY d5 DESC LIMIT 480",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d20 > 0 ORDER BY d20 DESC LIMIT 480",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    for dt_iso, scode, sname in rows:
                        d8 = norm_date8(dt_iso)
                        if d8 in usable_set:
                            candidates.append((d8, str(scode or ""), str(sname or "")))
            except Exception:  # noqa: BLE001
                pass

    if not candidates:
        if recent_set:
            rec_list = [d for d in usable if d in recent_set]
            old_list = [d for d in usable if d not in recent_set]
            rng.shuffle(rec_list)
            rng.shuffle(old_list)
            sampled = rec_list[:40] + old_list[:20]
        else:
            sampled = list(usable)
            rng.shuffle(sampled)
            sampled = sampled[:40]
        candidates = [(d, "", "") for d in sampled]
    else:
        if recent_set:
            rec_c = [c for c in candidates if c[0] in recent_set]
            old_c = [c for c in candidates if c[0] not in recent_set]
            rng.shuffle(rec_c)
            rng.shuffle(old_c)
            candidates = rec_c + old_c
        else:
            rng.shuffle(candidates)
    return candidates


def _matches_scenario_pattern(scenario: str, hist: list[dict[str, Any]], fut: list[dict[str, Any]]) -> bool:
    if not hist or not fut:
        return False
    closes = [float(b["raw_close"]) for b in hist]
    if len(closes) < 5:
        return True
    c_now = closes[-1]
    if c_now <= 0:
        return False
    if scenario == "high_fade" and len(closes) >= 12:
        ret10 = (c_now / closes[-10] - 1.0) * 100.0
        return ret10 >= 8.0
    if scenario == "trend_hold" and len(closes) >= 15:
        ma10 = sum(closes[-10:]) / 10.0
        return c_now >= ma10 * 0.98
    if scenario == "ice_rebound" and len(closes) >= 8:
        peak5 = max(closes[-6:])
        return (c_now / peak5 - 1.0) * 100.0 <= -2.0
    return True


def _build_explicit_stock_case(
    md: SimMarketData,
    ts_code: str,
    start_date: str | None,
    rng: random.Random,
    *,
    target_days: int = _DEFAULT_DAILY_DAYS,
    prefer_recent_days: int | None = None,
    unlimited: bool = False,
) -> dict[str, Any]:
    """根据用户自由指定的 ts_code + start_date 构建训练样本（纯在线 eltdx 零库可用；unlimited=True 不截断后续历史）。"""
    code = normalize_ts_code(ts_code)
    if not code:
        raise ValueError(f"非法证券代码: {ts_code!r}")
    s8 = norm_date8(start_date) if start_date else ""
    if not s8:
        # 未指定日期时从该标的可用历史日线中随机选一个有足够 warmup(>=60) + 后续可玩空间的起点（分时优先近 ~85 日）
        all_bars = md.get_daily_bars(code, "20991231", limit=2000 if unlimited else 540, adjust="raw")
        if not all_bars:
            raise ValueError(f"无法获取标的 {code} 的历史日线数据")
        n_bars = len(all_bars)
        if unlimited:
            eff_fwd = min(60, max(10, n_bars // 3))
        else:
            eff_fwd = target_days if n_bars >= _WARMUP_BARS + target_days else min(target_days, max(2, n_bars // 2))
        hi_idx = max(0, n_bars - max(2, min(eff_fwd, max(1, n_bars - 1))))
        warm_need = _WARMUP_BARS if n_bars >= _WARMUP_BARS + 20 else min(30, n_bars // 3)
        lo_idx = min(hi_idx, max(0, warm_need))
        if prefer_recent_days and prefer_recent_days > 0:
            rec_lo = max(lo_idx, n_bars - int(prefer_recent_days))
            if rec_lo <= hi_idx:
                lo_idx = rec_lo
        pick_idx = rng.randint(lo_idx, hi_idx)
        s8 = norm_date8(all_bars[pick_idx]["trade_date"])

    hist, fut = _get_stock_kline_window(
        md,
        code,
        s8,
        warmup=_WARMUP_BARS,
        forward=None if unlimited else (target_days + _POST_REVEAL_BARS),
    )
    if not hist:
        raise ValueError(f"标的 {code} 在 {s8} 及之前无可用历史 K 线")
    actual_start = hist[-1]["trade_date"]
    fut_dates = [b["trade_date"] for b in fut]
    run_dates = ([actual_start] + fut_dates) if unlimited else ([actual_start] + fut_dates[: max(0, target_days - 1)])
    return {
        "ts_code": code,
        "name": md.get_stock_name(code) or code,
        "sector_code": "",
        "sector_name": "",
        "start_date": actual_start,
        "run_dates": run_dates,
        "all_future_dates": fut_dates,
        "anchor_raw_close": float(hist[-1]["raw_close"]),
        "prev_raw_close": float(hist[-2]["raw_close"]) if len(hist) >= 2 else float(hist[-1]["raw_open"]),
        "mistake_id": "",
        "mistake_orig_pnl_pct": None,
        "mistake_tags": [],
        "fallback_note": "",
    }


def _sample_single_stock_case(
    md: SimMarketData,
    store: SimStore,
    scenario: str,
    rng: random.Random,
    *,
    mistake_id: str | None = None,
    target_days: int = _DEFAULT_DAILY_DAYS,
    filter_flat: bool = False,
    prefer_recent_days: int | None = None,
    unlimited: bool = False,
) -> dict[str, Any]:
    """为单票道场抽题：返回 {ts_code, name, sector_code, sector_name, start_date, dates, ...}。"""
    if scenario == "mistake_retest":
        mistakes = store.list_mistakes()
        picked = None
        if mistake_id:
            picked = next((m for m in mistakes if m.get("id") == mistake_id), None)
        if picked is None and mistakes:
            picked = rng.choice(mistakes)
        if picked and picked.get("ts_code") and picked.get("entry_date"):
            code = normalize_ts_code(str(picked["ts_code"]))
            d8 = norm_date8(picked["entry_date"])
            hist, fut = _get_stock_kline_window(
                md,
                code,
                d8,
                warmup=_WARMUP_BARS,
                forward=None if unlimited else (target_days + _POST_REVEAL_BARS),
            )
            if hist:
                actual_start = hist[-1]["trade_date"]
                fut_dates = [b["trade_date"] for b in fut]
                run_dates = ([actual_start] + fut_dates) if unlimited else ([actual_start] + fut_dates[: max(1, target_days - 1)])
                return {
                    "ts_code": code,
                    "name": str(picked.get("name") or md.get_stock_name(code) or code),
                    "sector_code": "",
                    "sector_name": "",
                    "start_date": actual_start,
                    "run_dates": run_dates,
                    "all_future_dates": fut_dates,
                    "anchor_raw_close": float(hist[-1]["raw_close"]),
                    "prev_raw_close": float(hist[-2]["raw_close"]) if len(hist) >= 2 else float(hist[-1]["raw_open"]),
                    "mistake_id": str(picked.get("id") or ""),
                    "mistake_orig_pnl_pct": float(picked.get("pnl_pct") or 0.0),
                    "mistake_tags": list(picked.get("mistake_tags") or []),
                    "fallback_note": "",
                }
        fallback = _sample_single_stock_case(
            md,
            store,
            "random_blind",
            rng,
            target_days=target_days,
            filter_flat=filter_flat,
            prefer_recent_days=prefer_recent_days,
            unlimited=unlimited,
        )
        fallback["fallback_note"] = "错题本暂无可重考记录，已自动切换为随机双盲题"
        return fallback

    codes_5m = _avail_5m_codes(md)
    min_fwd = 2 if (prefer_recent_days and prefer_recent_days > 0) else (30 if unlimited else max(2, int(target_days)))
    date_cands = _pick_dates_for_scenario(
        md,
        scenario,
        rng,
        min_forward=min_fwd,
        prefer_recent_days=prefer_recent_days,
    )
    best_fallback: dict[str, Any] | None = None

    for d8, sec_code, sec_name in date_cands[:18]:
        stocks = _candidate_stocks_on_date(md, d8, sector_code=sec_code or None, limit=30)
        if codes_5m:
            in_5m = [s for s in stocks if s["code6"] in codes_5m]
            if in_5m:
                stocks = in_5m
        rng.shuffle(stocks)
        for st in stocks[:8]:
            code = st["ts_code"]
            hist, fut = _get_stock_kline_window(
                md,
                code,
                d8,
                warmup=_WARMUP_BARS,
                forward=None if unlimited else (target_days + _POST_REVEAL_BARS),
            )
            if not hist or not fut:
                continue
            actual_start = hist[-1]["trade_date"]
            fut_dates = [b["trade_date"] for b in fut]
            run_dates = ([actual_start] + fut_dates) if unlimited else ([actual_start] + fut_dates[: max(1, target_days - 1)])
            sec_c = sec_code or st.get("sector_code") or ""
            sec_n = sec_name or _sector_name_lookup(md, sec_c, actual_start)
            case = {
                "ts_code": code,
                "name": st.get("name") or md.get_stock_name(code) or code,
                "sector_code": sec_c,
                "sector_name": sec_n,
                "start_date": actual_start,
                "run_dates": run_dates,
                "all_future_dates": fut_dates,
                "anchor_raw_close": float(hist[-1]["raw_close"]),
                "prev_raw_close": float(hist[-2]["raw_close"]) if len(hist) >= 2 else float(hist[-1]["raw_open"]),
                "mistake_id": "",
                "mistake_orig_pnl_pct": None,
                "mistake_tags": [],
                "fallback_note": "",
            }
            if best_fallback is None:
                best_fallback = case
            if filter_flat and _is_zombie_flat_window(hist, fut):
                continue
            if _matches_scenario_pattern(scenario, hist, fut):
                return case

    if best_fallback is not None:
        return best_fallback
    raise ValueError(f"当前历史行情暂无满足场景 {scenario!r} 的可用 K 线样本")


def _sample_mainline_seat_case(
    md: SimMarketData,
    rng: random.Random,
    *,
    forward_days: int = 5,
) -> dict[str, Any]:
    """主线多票卡位训练：同日同强势板块抽 4~6 只候选股同屏比选并快进 5 日验真。"""
    date_cands = _pick_dates_for_scenario(md, "mainline_seat", rng, min_forward=max(2, forward_days))
    best_pack: dict[str, Any] | None = None

    for d8, sec_code, sec_name in date_cands[:25]:
        stocks = _candidate_stocks_on_date(md, d8, sector_code=sec_code or None, limit=25)
        if len(stocks) < 2:
            continue
        valid_cands: list[dict[str, Any]] = []
        for idx, st in enumerate(stocks[:12]):
            code = st["ts_code"]
            hist, fut = _get_stock_kline_window(md, code, d8, warmup=30, forward=forward_days + 5)
            if len(hist) < 2 or not fut:
                continue
            closes = [float(b["raw_close"]) for b in hist]
            anchor = closes[-1]
            if anchor <= 0:
                continue
            scale = 100.0 / anchor
            prev1 = closes[-2] if len(closes) >= 2 else anchor
            prev5 = closes[-6] if len(closes) >= 6 else closes[0]
            prev20 = closes[-21] if len(closes) >= 21 else closes[0]
            vols = [float(b.get("volume") or 0.0) for b in hist]
            avg5_v = sum(vols[-6:-1]) / max(1, len(vols[-6:-1])) if len(vols) >= 2 else (vols[-1] or 1.0)
            vol_ratio = round(vols[-1] / avg5_v, 2) if avg5_v > 0 else 1.0
            win10 = hist[-10:]
            hi10 = max(float(b["raw_high"]) for b in win10)
            lo10 = min(float(b["raw_low"]) for b in win10)
            tightness = round(max(0.0, 100.0 - ((hi10 - lo10) / max(anchor, 1e-6)) * 100.0), 1)
            f5_idx = min(len(fut) - 1, max(0, forward_days - 1))
            f5_close = float(fut[f5_idx]["raw_close"])
            ret_5d = round((f5_close / anchor - 1.0) * 100.0, 2)
            mini_bars = [
                {
                    "day_index": i + 1,
                    "day_label": f"D-{len(hist) - 1 - i}" if i < len(hist) - 1 else "D0",
                    "o": round(float(b["raw_open"]) * scale, 2),
                    "h": round(float(b["raw_high"]) * scale, 2),
                    "l": round(float(b["raw_low"]) * scale, 2),
                    "c": round(float(b["raw_close"]) * scale, 2),
                    "v": float(b.get("volume") or 0.0),
                }
                for i, b in enumerate(hist[-25:])
            ]
            fut_bars = [
                {
                    "trade_date": b["trade_date"],
                    "day_index": len(mini_bars) + j + 1,
                    "day_label": f"D+{j + 1}",
                    "raw_close": float(b["raw_close"]),
                    "norm_close": round(float(b["raw_close"]) * scale, 2),
                    "o": round(float(b["raw_open"]) * scale, 2),
                    "h": round(float(b["raw_high"]) * scale, 2),
                    "l": round(float(b["raw_low"]) * scale, 2),
                    "c": round(float(b["raw_close"]) * scale, 2),
                }
                for j, b in enumerate(fut[: forward_days + 3])
            ]
            valid_cands.append({
                "candidate_id": f"cand_{len(valid_cands) + 1}",
                "alias": f"候选-{chr(ord('A') + len(valid_cands))}",
                "ts_code": code,
                "name": st.get("name") or md.get_stock_name(code) or code,
                "sector_rank": int(st.get("rank") or (idx + 1)),
                "anchor_raw_close": anchor,
                "scale_factor": scale,
                "day_pct": round((anchor / prev1 - 1.0) * 100.0, 2) if prev1 > 0 else 0.0,
                "prev_5d_pct": round((anchor / prev5 - 1.0) * 100.0, 2) if prev5 > 0 else 0.0,
                "prev_20d_pct": round((anchor / prev20 - 1.0) * 100.0, 2) if prev20 > 0 else 0.0,
                "vol_ratio": vol_ratio,
                "chip_tightness": tightness,
                "mini_bars": mini_bars,
                "future_bars": fut_bars,
                "forward_5d_pct": ret_5d,
                "forward_end_date": fut[f5_idx]["trade_date"],
                "forward_end_raw_close": f5_close,
            })
            if len(valid_cands) >= 6:
                break

        if len(valid_cands) >= 4:
            return {
                "start_date": d8,
                "sector_code": sec_code,
                "sector_name": sec_name or _sector_name_lookup(md, sec_code, d8) or "主线强势板块",
                "forward_days": forward_days,
                "candidates": valid_cands[:6],
            }
        if len(valid_cands) >= 2 and best_pack is None:
            best_pack = {
                "start_date": d8,
                "sector_code": sec_code,
                "sector_name": sec_name or _sector_name_lookup(md, sec_code, d8) or "主线强势板块",
                "forward_days": forward_days,
                "candidates": valid_cands,
            }

    if best_pack is not None:
        return best_pack
    raise ValueError("当前历史行情暂无满足主线多票卡位训练的板块候选样本")


def _anonymize_env_hud(
    env: dict[str, Any],
    *,
    blind: bool,
    revealed: bool,
    stock_sector_code: str = "",
) -> dict[str, Any]:
    """构造防剧透匿名市场环境 HUD（双盲态隐藏日期与真实板块名）。"""
    regime = env.get("regime") or {}
    sent = env.get("sentiment") or {}
    panic = env.get("panic_breadth") or {}
    idx_raw = env.get("index_880008") or []

    idx_norm: list[dict[str, Any]] = []
    base_c = 0.0
    for i, pt in enumerate(idx_raw[-20:]):
        c = float(pt.get("close") or pt.get("c") or 0.0)
        if c <= 0:
            continue
        if base_c <= 0:
            base_c = c
        item: dict[str, Any] = {
            "index": i + 1,
            "value": round(c / base_c * 100.0, 2),
        }
        if not blind or revealed:
            item["date"] = str(pt.get("date") or "")
            item["close"] = c
        idx_norm.append(item)

    sectors_out: list[dict[str, Any]] = []
    for i, sec in enumerate((env.get("top_sectors") or [])[:5]):
        is_own = bool(stock_sector_code and str(sec.get("code") or "") == stock_sector_code)
        sectors_out.append({
            "rank": int(sec.get("rank") or (i + 1)),
            "name": (
                str(sec.get("name") or f"板块#{i + 1}")
                if (not blind or revealed)
                else ("所属主线板块" if is_own else f"强势板块#{i + 1}")
            ),
            "is_own_sector": is_own,
            "d1_pct": round(float(sec.get("d1") or 0.0) * 100.0, 2),
            "d5_pct": round(float(sec.get("d5") or 0.0) * 100.0, 2),
        })

    stock_ranks = env.get("stock_sector_ranks") or []
    own_rank = int(stock_ranks[0]["rank"]) if stock_ranks and stock_ranks[0].get("rank") is not None else None

    return {
        "regime_state": regime.get("state") or "未知",
        "regime_pct": regime.get("pct"),
        "position_cap_pct": env.get("position_cap_pct"),
        "gate_status": env.get("gate_status") or "yellow",
        "sentiment_stage": sent.get("stage") or "未知",
        "sentiment_score": sent.get("score"),
        "zt_total": sent.get("zt_total"),
        "dt_total": sent.get("dt_total"),
        "panic_score": panic.get("panic") if isinstance(panic, dict) else None,
        "panic_state": panic.get("state") if isinstance(panic, dict) else None,
        "index_880008_norm": idx_norm,
        "top_sectors": sectors_out,
        "stock_sector_rank": own_rank,
    }


def _compute_ma_series(values: list[float], n: int) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= n:
            acc -= values[i - n]
        out.append(round(acc / n, 3) if i >= n - 1 else None)
    return out


def _clamp_lunch_hm(hm: int, cur_hm: int) -> int:
    """将午休 11:31–12:59 钳位至 11:30 或 13:00（同时保持不倒流）。"""
    if 1130 < hm < 1300:
        return 1300 if cur_hm >= 1130 else 1130
    return hm


def _norm_start_time_hms(raw: str | None, default: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return default
    hm = max(915, min(1500, parse_hhmm(s)))
    if 1130 < hm < 1300:
        hm = 1300
    ss = 0
    if len(s) >= 8 and s[2] == ":" and s[5] == ":" and s[6:8].isdigit():
        ss = max(0, min(59, int(s[6:8])))
    return f"{hm // 100:02d}:{hm % 100:02d}:{ss:02d}"


def _advance_intraday_time(
    cur_time: str,
    step: str | None = None,
    minutes: int | None = None,
    target_time: str | None = None,
) -> tuple[str, bool]:
    """盘中时间步进，返回 (new_time_hms, reached_close)；禁止同日时间倒流并钳位午休。"""
    cur_hm = parse_hhmm(cur_time)
    if 1130 < cur_hm < 1300:
        cur_hm = 1300
    if target_time:
        raw_tgt = max(915, min(1500, parse_hhmm(target_time)))
        tgt = max(cur_hm, raw_tgt)
        tgt = _clamp_lunch_hm(tgt, cur_hm)
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    s = str(step or "").strip().lower()
    if s in ("close", "15:00", "15:00:00"):
        return "15:00:00", True
    if s[:5] in ("09:20", "09:25", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30"):
        tgt = max(cur_hm, parse_hhmm(s[:5]))
        tgt = _clamp_lunch_hm(tgt, cur_hm)
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    delta = minutes
    if delta is None:
        if s.endswith("m") and s[:-1].lstrip("+").isdigit():
            delta = int(s[:-1].lstrip("+"))
        else:
            delta = 15
    delta = max(1, int(delta))
    if 915 <= cur_hm < 925:
        cur_m = (cur_hm // 100) * 60 + (cur_hm % 100)
        nxt_m = min(9 * 60 + 25, cur_m + delta)
        hh, mm = divmod(nxt_m, 60)
        return f"{hh:02d}:{mm:02d}:00", False
    if 925 <= cur_hm < 930:
        return "09:30:00", False
    if cur_hm < 930:
        cont = 0
    elif cur_hm <= 1130:
        cont = (cur_hm // 100 - 9) * 60 + (cur_hm % 100 - 30)
    elif cur_hm < 1300:
        cont = 120
    else:
        cont = 120 + (cur_hm // 100 - 13) * 60 + (cur_hm % 100)
    nxt_cont = min(240, cont + delta)
    if nxt_cont <= 120:
        total_m = 9 * 60 + 30 + nxt_cont
    else:
        total_m = 13 * 60 + (nxt_cont - 120)
    hh, mm = divmod(total_m, 60)
    return f"{hh:02d}:{mm:02d}:00", nxt_cont >= 240


def _scale_px(raw: float | None, scale: float, blind_active: bool) -> float | None:
    if raw is None:
        return None
    return round(float(raw) * scale, 2) if blind_active else round(float(raw), 3)


def _active_dojo_execs_decs(state: dict[str, Any], store: SimStore) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回当前生效的道场成交与决策列表（兼容存档点回档后无需截断 append-only jsonl）。"""
    uid = str(state["uid"])
    dojo = (state.get("meta") or {}).get("dojo") or {}
    all_execs = store.load_executions(uid)
    all_decs = store.load_decisions(uid)
    if dojo.get("exec_offset") is not None:
        e_off = int(dojo.get("exec_offset") or 0)
        d_off = int(dojo.get("dec_offset") or 0)
        base_e = list(dojo.get("restored_base_execs") or [])
        base_d = list(dojo.get("restored_base_decs") or [])
        return base_e + all_execs[e_off:], base_d + all_decs[d_off:]
    return all_execs, all_decs


def _compute_t_cost_metrics(
    state: dict[str, Any],
    dojo: dict[str, Any],
    last_raw: float,
    *,
    scale: float,
    blind_active: bool,
) -> dict[str, Any] | None:
    """计算分时做 T 底仓的摊薄成本线与超额收益（对比不动底仓基准）。"""
    bp = dojo.get("base_position")
    if not isinstance(bp, dict) or not bp.get("enabled"):
        return None
    base_qty = int(bp.get("qty") or 0)
    init_cost = float(bp.get("init_cost") or 0.0)
    init_val = float(bp.get("init_value") or (base_qty * init_cost))
    if base_qty <= 0 or init_cost <= 0 or init_val <= 0:
        return None

    ts_code = str(dojo.get("ts_code") or "")
    pos = (state.get("positions") or {}).get(ts_code)
    cur_qty = int(pos.get("qty") or 0) if isinstance(pos, dict) else 0
    cash = float(state.get("cash") or 0.0)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ref_px = last_raw if last_raw > 0 else init_cost

    actual_eq = cash + cur_qty * ref_px
    hold_still_eq = (init_cash - init_val) + base_qty * ref_px
    t_pnl = round(actual_eq - hold_still_eq, 2)
    t_alpha_pct = round(t_pnl / init_val * 100.0, 2)

    eff_cost_raw: float | None = None
    eff_cost_disp: float | None = None
    cost_delta: float | None = None
    cost_delta_pct: float | None = None
    init_cost_disp = _scale_px(init_cost, scale, blind_active)
    if cur_qty > 0:
        # 摊薄成本 = (初始总资金 - 当前剩余现金) / 当前持股数（精确计入全部手续费与已实现 T 盈亏）
        eff_cost_raw = round((init_cash - cash) / float(cur_qty), 4)
        eff_cost_disp = _scale_px(eff_cost_raw, scale, blind_active)
        if eff_cost_disp is not None and init_cost_disp is not None:
            cost_delta = round(eff_cost_disp - init_cost_disp, 3)
        cost_delta_pct = round((eff_cost_raw / init_cost - 1.0) * 100.0, 2)

    return {
        "enabled": True,
        "base_pos_pct": bp.get("pct"),
        "base_qty": base_qty,
        "cur_qty": cur_qty,
        "init_cost": init_cost_disp,
        "effective_cost": eff_cost_disp,
        "cost_delta": cost_delta,
        "cost_delta_pct": cost_delta_pct,
        "t_pnl": t_pnl,
        "t_alpha_pct": t_alpha_pct,
        "hold_still_equity": round(hold_still_eq, 2),
        "actual_equity": round(actual_eq, 2),
    }


def _scale_cond_orders_view(
    state: dict[str, Any],
    *,
    alias_code: str,
    scale: float,
    blind_active: bool,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for co in (state.get("cond_orders") or []):
        if not isinstance(co, dict):
            continue
        out.append({
            "cond_id": str(co.get("cond_id") or co.get("id") or ""),
            "code": alias_code if blind_active else str(co.get("ts_code") or co.get("code") or ""),
            "type": str(co.get("type") or "stop_loss"),
            "side": str(co.get("side") or "SELL").upper(),
            "qty": int(co.get("qty") or 0),
            "trigger_price": _scale_px(co.get("trigger_price"), scale, blind_active),
            "trail_pct": co.get("trail_pct"),
            "status": str(co.get("status") or "ACTIVE"),
            "note": str(co.get("note") or ""),
        })
    return out


def _sync_dojo_frozen(state: dict[str, Any]) -> None:
    """按 pending_orders 同步冻结资金与持仓冻结股数，并重算可用数量。"""
    state["frozen_cash"] = round(
        sum(
            float(po.get("price") or 0.0) * max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in (state.get("pending_orders") or [])
            if isinstance(po, dict) and str(po.get("side") or "").upper() == "BUY"
        ),
        2,
    )
    cur_date = str(state.get("trade_date") or "")
    for code, pos in (state.get("positions") or {}).items():
        if isinstance(pos, dict):
            pos["frozen_qty"] = sum(
                max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
                for po in (state.get("pending_orders") or [])
                if isinstance(po, dict)
                and str(po.get("side") or "").upper() == "SELL"
                and normalize_ts_code(str(po.get("ts_code") or "")) == code
            )
            sync_position_fields(pos, cur_date, state=state)


def _scale_pending_orders_view(
    state: dict[str, Any],
    *,
    alias_code: str,
    scale: float,
    blind_active: bool,
    day_idx: int = 0,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for po in (state.get("pending_orders") or []):
        if not isinstance(po, dict):
            continue
        out.append({
            "order_id": str(po.get("order_id") or ""),
            "code": alias_code if blind_active else str(po.get("ts_code") or ""),
            "side": str(po.get("side") or "BUY").upper(),
            "qty": int(po.get("qty") or 0),
            "price": _scale_px(po.get("price"), scale, blind_active),
            "order_type": str(po.get("order_type") or "limit"),
            "status": str(po.get("status") or "PENDING"),
            "trade_date": _synth_day8(day_idx) if blind_active else str(po.get("trade_date") or ""),
            "tif": str(po.get("tif") or "DAY"),
            "note": str(po.get("note") or ""),
        })
    return out


# ------------------------------------------------------------ 会话启动


def start_session(
    store: SimStore,
    md: SimMarketData,
    *,
    scenario: str = "random_blind",
    blind: bool | None = None,
    mode: str | None = None,
    train_view: str | None = None,
    ts_code: str | None = None,
    start_date: str | None = None,
    start_time: str | None = None,
    filter_flat: bool = False,
    base_pos_pct: float = 0.0,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    mistake_id: str | None = None,
    seed: int | None = None,
    target_days: int | None = None,
) -> dict[str, Any]:
    """启动一局新的 K 线/分时训练道场会话（分时训练强制 T+0，移除 split 双屏模式）。"""
    sc = str(scenario or "random_blind").strip()
    if sc not in _SCENARIO_MAP:
        raise ValueError(f"不支持的道场场景: {sc!r}（可选 {list(_SCENARIO_MAP)}）")
    spec = _SCENARIO_MAP[sc]
    rng = random.Random(seed)

    eff_mode = str(mode or "").strip().lower()
    # 移除 split 双屏模式：外部误传 split 按 intraday 规范化
    if eff_mode == "split":
        eff_mode = "intraday"
    if eff_mode and eff_mode not in _VALID_MODES:
        raise ValueError(f"不支持的道场模式 mode: {mode!r}（可选 {sorted(_VALID_MODES)}）")
    if not eff_mode:
        if blind is False:
            eff_mode = "free"
        else:
            eff_mode = "blind"

    if blind is None:
        eff_blind = False if eff_mode == "free" else True
    else:
        eff_blind = bool(blind)

    eff_view = str(train_view or "").strip().lower()
    if eff_view == "split":
        eff_view = "intraday" if eff_mode == "intraday" else "kline"
    if not eff_view:
        eff_view = "intraday" if eff_mode == "intraday" else "kline"
    if eff_mode == "intraday":
        eff_view = "intraday"
    is_intraday_mode = (eff_mode == "intraday") or (eff_view == "intraday")
    t_plus_zero = bool(is_intraday_mode)
    is_unlimited = (not is_intraday_mode) and (sc != "mainline_seat") and (target_days is None)
    default_days = _DEFAULT_INTRADAY_DAYS if (is_intraday_mode and sc != "mainline_seat") else (int(spec["default_days"]) or _DEFAULT_DAILY_DAYS)
    days_n = 0 if is_unlimited else max(1 if is_intraday_mode else 5, int(target_days or default_days))

    if sc == "mainline_seat" and not ts_code:
        pack = _sample_mainline_seat_case(md, rng, forward_days=max(2, min(10, int(target_days or spec["default_days"] or 5))))
        dojo_meta: dict[str, Any] = {
            "scenario": sc,
            "scenario_name": spec["name"],
            "train_mode": eff_mode,
            "train_view": "kline",
            "t_plus_zero": False,
            "multi_stock": True,
            "blind": eff_blind,
            "revealed": False,
            "alias_code": "主线卡位场",
            "sector_code": pack["sector_code"],
            "sector_name": pack["sector_name"],
            "start_date": pack["start_date"],
            "current_date": pack["start_date"],
            "forward_days": pack["forward_days"],
            "day_index": 0,
            "total_days": pack["forward_days"],
            "candidates": pack["candidates"],
            "allocations": {},
            "stepped": False,
            "pass_count": 0,
            "checkpoints": [],
        }
        state = store.create_universe(
            name=f"道场·{spec['name']}",
            mode="dojo_run",
            initial_cash=initial_cash,
            trade_date=pack["start_date"],
            sim_time="15:00:00",
            meta={"dojo": dojo_meta},
        )
        state["rules"] = {"t_plus_zero": False}
        state = store.save_universe(state)
        return build_dojo_view(state, store, md)

    prefer_recent = _INTRADAY_RECENT_DAYS if is_intraday_mode else None
    if ts_code and str(ts_code).strip():
        case = _build_explicit_stock_case(
            md,
            str(ts_code).strip(),
            start_date,
            rng,
            target_days=days_n or 60,
            prefer_recent_days=prefer_recent,
            unlimited=is_unlimited,
        )
    else:
        case = _sample_single_stock_case(
            md,
            store,
            sc,
            rng,
            mistake_id=mistake_id,
            target_days=days_n or 60,
            filter_flat=bool(filter_flat),
            prefer_recent_days=prefer_recent,
            unlimited=is_unlimited,
        )

    alias_code = _make_alias(rng)
    anchor = float(case["anchor_raw_close"])
    scale_factor = 100.0 / anchor if anchor > 0 else 1.0
    default_time = "09:31:00" if is_intraday_mode else "15:00:00"
    init_time = _norm_start_time_hms(start_time, default_time)

    dojo_meta = {
        "scenario": sc,
        "scenario_name": spec["name"],
        "train_mode": eff_mode,
        "train_view": eff_view,
        "t_plus_zero": t_plus_zero,
        "unlimited": bool(is_unlimited),
        "filter_flat": bool(filter_flat),
        "multi_stock": False,
        "blind": eff_blind,
        "revealed": False,
        "alias_code": alias_code,
        "ts_code": case["ts_code"],
        "real_name": case["name"],
        "sector_code": case["sector_code"],
        "sector_name": case["sector_name"],
        "start_date": case["start_date"],
        "current_date": case["start_date"],
        "run_dates": case["run_dates"],
        "all_future_dates": case["all_future_dates"],
        "day_index": 0,
        "total_days": len(case["run_dates"]),
        "anchor_raw_close": anchor,
        "scale_factor": scale_factor,
        "mistake_id": case["mistake_id"],
        "mistake_orig_pnl_pct": case["mistake_orig_pnl_pct"],
        "mistake_tags": case["mistake_tags"],
        "fallback_note": case["fallback_note"],
        "pass_count": 0,
        "checkpoints": [],
        "base_position": None,
    }
    state = store.create_universe(
        name=f"道场·{spec['name']}·{alias_code if eff_blind else case['name']}",
        mode="dojo_run",
        initial_cash=initial_cash,
        trade_date=case["start_date"],
        sim_time=init_time,
        meta={"dojo": dojo_meta},
    )
    state["rules"] = {"t_plus_zero": t_plus_zero}
    uid = str(state["uid"])

    # 预热分时 1m（供分时训练瞬间渲染）
    if is_intraday_mode:
        try:
            md.mem_cache.batch_load_1m_days(uid, [case["ts_code"]], [case["start_date"]])
        except Exception:  # noqa: BLE001
            pass

    # 分时做 T 底仓初始化（例如 base_pos_pct=50 或 0.5）：以昨收价建立隔夜可卖底仓
    bp_raw = float(base_pos_pct or 0.0)
    if bp_raw > 0.0:
        frac = min(0.95, bp_raw / 100.0) if bp_raw > 1.0 else min(0.95, bp_raw)
        base_px = float(case.get("prev_raw_close") or anchor)
        if base_px > 0:
            qty = int((float(initial_cash) * frac) // (base_px * 100.0)) * 100
            if qty <= 0 and float(initial_cash) >= base_px * 100.0:
                qty = 100
            if qty > 0:
                init_val = round(qty * base_px, 2)
                prev_d8 = md.prev_trading_date(case["start_date"]) or "19900101"
                state["cash"] = round(float(state["cash"]) - init_val, 2)
                state.setdefault("positions", {})[case["ts_code"]] = {
                    "ts_code": case["ts_code"],
                    "name": case["name"],
                    "qty": qty,
                    "available_qty": qty,
                    "frozen_qty": 0,
                    "avg_cost": round(base_px, 4),
                    "last_price": round(base_px, 4),
                    "market_value": init_val,
                    "lots": [{"buy_date": prev_d8, "qty": qty, "cost_price": round(base_px, 4), "locked": False}],
                }
                state.setdefault("meta", {}).setdefault("dojo", {})["base_position"] = {
                    "enabled": True,
                    "pct": round(frac * 100.0, 1),
                    "qty": qty,
                    "init_cost": round(base_px, 4),
                    "init_value": init_val,
                    "prev_close": round(base_px, 4),
                }
    state = store.save_universe(state)

    return build_dojo_view(state, store, md)


# ------------------------------------------------------------ 标准道场视图 + kline v2 同构适配


def build_dojo_view(
    state: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
    *,
    include_post_reveal: bool = False,
) -> dict[str, Any]:
    """构建道场对外视图（双盲未揭晓前严格屏蔽任何真实代码、名称、日期与板块名）。"""
    uid = str(state["uid"])
    dojo = (state.get("meta") or {}).get("dojo") or {}
    blind = bool(dojo.get("blind", True))
    revealed = bool(dojo.get("revealed", False))
    blind_active = blind and not revealed
    execs, decs = _active_dojo_execs_decs(state, store)

    if dojo.get("multi_stock"):
        cands_out: list[dict[str, Any]] = []
        for c in (dojo.get("candidates") or []):
            item: dict[str, Any] = {
                "candidate_id": c["candidate_id"],
                "alias": c["alias"],
                "display_code": c["alias"] if blind_active else c["ts_code"],
                "display_name": c["alias"] if blind_active else c["name"],
                "sector_rank": c["sector_rank"],
                "day_pct": c["day_pct"],
                "prev_5d_pct": c["prev_5d_pct"],
                "prev_20d_pct": c["prev_20d_pct"],
                "vol_ratio": c["vol_ratio"],
                "chip_tightness": c["chip_tightness"],
                "mini_bars": c["mini_bars"],
            }
            if dojo.get("stepped") or revealed:
                item["forward_5d_pct"] = c["forward_5d_pct"]
                item["future_bars"] = [
                    {
                        "day_index": fb["day_index"],
                        "day_label": fb["day_label"],
                        "o": fb["o"], "h": fb["h"], "l": fb["l"], "c": fb["c"],
                        **({"trade_date": fb["trade_date"], "raw_close": fb["raw_close"]} if revealed else {}),
                    }
                    for fb in (c.get("future_bars") or [])
                ]
            if revealed:
                item["ts_code"] = c["ts_code"]
                item["name"] = c["name"]
                item["anchor_raw_close"] = c["anchor_raw_close"]
                item["forward_end_raw_close"] = c["forward_end_raw_close"]
            cands_out.append(item)

        env_raw = md.build_env_snapshot(dojo["start_date"], "15:00:00", is_live=False)
        env_hud = _anonymize_env_hud(
            env_raw, blind=blind, revealed=revealed, stock_sector_code=str(dojo.get("sector_code") or "")
        )
        eq = compute_equity(state)
        init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
        ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
        out: dict[str, Any] = {
            "uid": uid,
            "mode": "dojo_run",
            "train_mode": str(dojo.get("train_mode") or ("blind" if blind else "free")),
            "train_view": "kline",
            "t_plus_zero": False,
            "scenario": dojo.get("scenario"),
            "scenario_name": dojo.get("scenario_name"),
            "multi_stock": True,
            "blind": blind,
            "revealed": revealed,
            "stepped": bool(dojo.get("stepped")),
            "day_index": int(dojo.get("day_index") or 0),
            "total_days": int(dojo.get("total_days") or 5),
            "display_sector": "主线强势板块（匿名）" if blind_active else (dojo.get("sector_name") or "主线板块"),
            "candidates": cands_out,
            "allocations": copy.deepcopy(dojo.get("allocations") or {}),
            "env_hud": env_hud,
            "account": {
                "initial_cash": round(init_cash, 2),
                "cash": eq["cash"],
                "market_value": eq["market_value"],
                "equity": eq["equity"],
                "return_pct": ret_pct,
                "position_ratio": eq["position_ratio"],
            },
            "checkpoints": [
                {"id": cp["id"], "label": cp.get("label") or "", "day_index": cp.get("day_index"), "sim_time": cp.get("sim_time")}
                for cp in (dojo.get("checkpoints") or [])
            ],
            "reveal_report": dojo.get("reveal_report") if revealed else None,
        }
        if revealed:
            out["real_info"] = {
                "start_date": dojo.get("start_date"),
                "sector_code": dojo.get("sector_code"),
                "sector_name": dojo.get("sector_name"),
            }
        return out

    # ---- 单票道场 ----
    ts_code = str(dojo.get("ts_code") or "")
    alias_code = str(dojo.get("alias_code") or "代号-X000")
    scale = float(dojo.get("scale_factor") or 1.0)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")

    pack = md.get_bars_with_intraday_synthesis(
        ts_code, cur_date, cur_time, limit=240, adjust="qfq_at_asof", session_id=uid
    )
    raw_bars = list(pack.get("bars") or [])
    last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)

    disp_bars: list[dict[str, Any]] = []
    date_to_day_idx: dict[str, int] = {}
    closes_disp: list[float] = []
    for i, b in enumerate(raw_bars):
        d8 = str(b.get("trade_date") or "")
        date_to_day_idx[d8] = i + 1
        bo = _scale_px(b.get("open"), scale, blind_active) or 0.0
        bh = _scale_px(b.get("high"), scale, blind_active) or 0.0
        bl = _scale_px(b.get("low"), scale, blind_active) or 0.0
        bc = _scale_px(b.get("close"), scale, blind_active) or 0.0
        closes_disp.append(bc)
        row: dict[str, Any] = {
            "day_index": i + 1,
            "day_label": f"Day {i + 1}",
            "time": _synth_day_str(i) if blind_active else date8_to_iso(d8),
            "open": bo, "high": bh, "low": bl, "close": bc,
            "volume": float(b.get("volume") or 0.0),
            "synthesized": bool(b.get("synthesized", False)),
        }
        if not blind_active:
            row["trade_date"] = d8
        disp_bars.append(row)

    ma5 = _compute_ma_series(closes_disp, 5)
    ma10 = _compute_ma_series(closes_disp, 10)
    ma20 = _compute_ma_series(closes_disp, 20)
    for i, row in enumerate(disp_bars):
        row["ma5"] = ma5[i]
        row["ma10"] = ma10[i]
        row["ma20"] = ma20[i]

    intra_disp: list[dict[str, Any]] = []
    for ib in (pack.get("intraday_bars") or []):
        intra_disp.append({
            "time": ib["time"],
            "hhmm": ib["hhmm"],
            "open": _scale_px(ib["open"], scale, blind_active),
            "high": _scale_px(ib["high"], scale, blind_active),
            "low": _scale_px(ib["low"], scale, blind_active),
            "close": _scale_px(ib["close"], scale, blind_active),
            "volume": float(ib.get("volume") or 0.0),
        })

    mark_map = {ts_code: last_raw} if last_raw > 0 else {}
    eq = compute_equity(state, mark_map)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0

    t_plus_zero = bool(
        dojo.get("t_plus_zero")
        or ((state.get("rules") or {}).get("t_plus_zero") if isinstance(state.get("rules"), dict) else False)
    )
    pos_raw = (state.get("positions") or {}).get(ts_code)
    pos_view = None
    if isinstance(pos_raw, dict) and int(pos_raw.get("qty") or 0) > 0:
        qty = int(pos_raw["qty"])
        avail = compute_available_qty(pos_raw, cur_date, ts_code, t_plus_zero=t_plus_zero, state=state)
        avg_cost = float(pos_raw.get("avg_cost") or 0.0)
        if avg_cost <= 0:
            lots_r = [lt for lt in (pos_raw.get("lots") or []) if isinstance(lt, dict) and int(lt.get("qty") or 0) > 0]
            if lots_r:
                q_sum = sum(int(lt["qty"]) for lt in lots_r)
                if q_sum > 0:
                    c_sum = sum(
                        int(lt["qty"]) * float(lt.get("cost_price") if lt.get("cost_price") is not None else (lt.get("cost") or 0.0))
                        for lt in lots_r
                    )
                    avg_cost = round(c_sum / q_sum, 4)
            if avg_cost <= 0:
                bp_d = dojo.get("base_position")
                if isinstance(bp_d, dict) and bp_d.get("enabled") and float(bp_d.get("init_cost") or 0.0) > 0:
                    avg_cost = float(bp_d["init_cost"])
        pnl_amt = round((last_raw - avg_cost) * qty, 2) if last_raw > 0 else 0.0
        pnl_pct = round((last_raw / avg_cost - 1.0) * 100.0, 2) if avg_cost > 0 and last_raw > 0 else 0.0
        pos_view = {
            "code": alias_code if blind_active else ts_code,
            "name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
            "qty": qty,
            "available_qty": avail,
            "t1_locked_qty": max(0, qty - avail),
            "frozen_qty": int(pos_raw.get("frozen_qty") or 0),
            "avg_cost": _scale_px(avg_cost, scale, blind_active),
            "last_price": _scale_px(last_raw, scale, blind_active),
            "stop_loss_1r": _scale_px(pos_raw.get("stop_loss_1r"), scale, blind_active),
            "market_value": round(qty * last_raw, 2),
            "pnl": pnl_amt,
            "pnl_pct": pnl_pct,
        }

    exec_pnls = _annotate_exec_pnl(execs)
    markers: list[dict[str, Any]] = []
    execs_view: list[dict[str, Any]] = []
    for idx_ex, ex in enumerate(execs):
        d8 = str(ex.get("trade_date") or "")
        didx = date_to_day_idx.get(d8, len(disp_bars))
        t_axis = _synth_day_str(max(0, didx - 1)) if blind_active else date8_to_iso(d8)
        px_disp = _scale_px(ex.get("price"), scale, blind_active)
        rpnl, rpnl_pct = exec_pnls[idx_ex]
        sim_t = str(ex.get("sim_time") or "")
        time_lbl = sim_t[:5] if (t_plus_zero and len(sim_t) >= 5) else f"Day {didx}"
        markers.append({
            "time": t_axis,
            "day_index": didx,
            "side": ex.get("side"),
            "price": px_disp,
            "qty": ex.get("qty"),
            "text": f"{'B' if ex.get('side') == 'BUY' else 'S'}@{px_disp}",
        })
        ev_row: dict[str, Any] = {
            "exec_id": ex.get("exec_id"),
            "code": alias_code if blind_active else ex.get("ts_code"),
            "side": ex.get("side"),
            "qty": ex.get("qty"),
            "price": px_disp,
            "amount": ex.get("amount"),
            "fee": ex.get("fee"),
            "realized_pnl": rpnl,
            "realized_pnl_pct": rpnl_pct,
            "sim_time": sim_t,
            "time_label": time_lbl,
            "day_label": f"Day {didx}",
            "logic_tag": ex.get("logic_tag") or ex.get("tag") or "",
            "discipline_flags": ex.get("discipline_flags") or [],
        }
        if not blind_active:
            ev_row["trade_date"] = d8
        execs_view.append(ev_row)

    env_raw = md.build_env_snapshot(cur_date, cur_time, is_live=False, focus_ts_code=ts_code)
    env_hud = _anonymize_env_hud(
        env_raw, blind=blind, revealed=revealed, stock_sector_code=str(dojo.get("sector_code") or "")
    )
    t_cost = _compute_t_cost_metrics(state, dojo, last_raw, scale=scale, blind_active=blind_active)
    conds_view = _scale_cond_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active)

    prev_c_raw = pack.get("prev_close")
    day_chg_pct = (
        round((last_raw / float(prev_c_raw) - 1.0) * 100.0, 2)
        if prev_c_raw and float(prev_c_raw) > 0 and last_raw > 0
        else 0.0
    )

    raw_tm = str(dojo.get("train_mode") or ("blind" if blind else "free")).lower()
    raw_tv = str(dojo.get("train_view") or "kline").lower()
    norm_tm = "intraday" if raw_tm == "split" else raw_tm
    norm_tv = "intraday" if raw_tv == "split" else raw_tv
    cur_day_idx = int(dojo.get("day_index") or 0)
    view: dict[str, Any] = {
        "uid": uid,
        "mode": "dojo_run",
        "train_mode": norm_tm,
        "train_view": norm_tv,
        "t_plus_zero": t_plus_zero,
        "unlimited": bool(dojo.get("unlimited", False)),
        "scenario": dojo.get("scenario"),
        "scenario_name": dojo.get("scenario_name"),
        "multi_stock": False,
        "blind": blind,
        "revealed": revealed,
        "display_code": alias_code if blind_active else ts_code,
        "display_name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
        "day_index": cur_day_idx + 1,
        "total_days": int(dojo.get("total_days") or 1),
        "sim_time": cur_time,
        "can_step": (cur_day_idx + 1) < int(dojo.get("total_days") or 1) or parse_hhmm(cur_time) < 1500,
        "last_price": _scale_px(last_raw, scale, blind_active),
        "prev_close": _scale_px(prev_c_raw, scale, blind_active),
        "day_change_pct": day_chg_pct,
        "limit_up": _scale_px(pack.get("limit_up"), scale, blind_active),
        "limit_down": _scale_px(pack.get("limit_down"), scale, blind_active),
        "bars": disp_bars,
        "intraday_bars": intra_disp,
        "intraday_freq": pack.get("intraday_freq"),
        "markers": markers,
        "position": pos_view,
        "t_cost": t_cost,
        "pending_orders": _scale_pending_orders_view(
            state, alias_code=alias_code, scale=scale, blind_active=blind_active, day_idx=cur_day_idx
        ),
        "cond_orders": conds_view,
        "checkpoints": [
            {"id": cp["id"], "label": cp.get("label") or "", "day_index": cp.get("day_index"), "sim_time": cp.get("sim_time")}
            for cp in (dojo.get("checkpoints") or [])
        ],
        "executions": execs_view,
        "pass_count": int(dojo.get("pass_count") or 0),
        "decision_count": len(decs),
        "env_hud": env_hud,
        "account": {
            "initial_cash": round(init_cash, 2),
            "cash": eq["cash"],
            "frozen_cash": round(float(state.get("frozen_cash") or 0.0), 2),
            "available_cash": round(max(0.0, float(eq["cash"]) - float(state.get("frozen_cash") or 0.0)), 2),
            "market_value": eq["market_value"],
            "equity": eq["equity"],
            "return_pct": ret_pct,
            "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
            "position_ratio": eq["position_ratio"],
        },
        "fallback_note": str(dojo.get("fallback_note") or ""),
        "reveal_report": dojo.get("reveal_report") if revealed else None,
    }
    if not blind_active:
        view["trade_date"] = cur_date
        view["real_info"] = {
            "ts_code": ts_code,
            "name": dojo.get("real_name") or ts_code,
            "sector_code": dojo.get("sector_code") or "",
            "sector_name": dojo.get("sector_name") or "",
            "start_date": dojo.get("start_date") or "",
            "current_date": cur_date,
        }
        if include_post_reveal:
            fut_dates = [d for d in (dojo.get("all_future_dates") or []) if d > cur_date][:_POST_REVEAL_BARS]
            if fut_dates:
                post_all = md.get_daily_bars(
                    ts_code, fut_dates[-1], limit=len(fut_dates) + 5, adjust="qfq_at_asof", session_id=uid
                )
                view["post_reveal_bars"] = [
                    {
                        "trade_date": b["trade_date"],
                        "time": date8_to_iso(b["trade_date"]),
                        "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"],
                        "volume": b["volume"],
                    }
                    for b in post_all
                    if b["trade_date"] > cur_date
                ]
    return view


def _resample_daily_to_weekly(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wbars: list[dict[str, Any]] = []
    cur_wk: tuple[int, int] | None = None
    cur_b: dict[str, Any] | None = None
    for b in bars:
        d8 = norm_date8(b.get("trade_date"))
        if len(d8) != 8:
            continue
        try:
            iso = _dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isocalendar()
            wk = (iso[0], iso[1])
        except ValueError:
            continue
        if wk != cur_wk:
            if cur_b is not None:
                wbars.append(cur_b)
            cur_wk = wk
            cur_b = dict(b)
        else:
            assert cur_b is not None
            cur_b["high"] = max(float(cur_b["high"]), float(b["high"]))
            cur_b["low"] = min(float(cur_b["low"]), float(b["low"]))
            cur_b["close"] = float(b["close"])
            cur_b["volume"] = float(cur_b.get("volume") or 0.0) + float(b.get("volume") or 0.0)
            cur_b["amount"] = float(cur_b.get("amount") or 0.0) + float(b.get("amount") or 0.0)
            cur_b["trade_date"] = d8
    if cur_b is not None:
        wbars.append(cur_b)
    return wbars


def _resample_minute_bars(bars: list[dict[str, Any]], step_min: int) -> list[dict[str, Any]]:
    if step_min <= 1:
        return bars
    buckets: dict[tuple[str, int], dict[str, Any]] = {}
    order: list[tuple[str, int]] = []
    for b in bars:
        d8 = str(b.get("trade_date") or "")
        hm = int(b.get("hhmm") or 0)
        if hm < 930:
            continue
        if hm <= 1130:
            cont = max(1, (hm // 100 - 9) * 60 + (hm % 100 - 30))
        else:
            cont = 120 + max(1, (hm // 100 - 13) * 60 + (hm % 100))
        b_idx = ((cont - 1) // step_min + 1) * step_min
        if b_idx <= 120:
            tm = 9 * 60 + 30 + b_idx
        else:
            tm = 13 * 60 + min(120, b_idx - 120)
        b_hm = (tm // 60) * 100 + (tm % 60)
        key = (d8, b_hm)
        if key not in buckets:
            order.append(key)
            buckets[key] = {
                "trade_date": d8,
                "hhmm": b_hm,
                "time": f"{b_hm // 100:02d}:{b_hm % 60:02d}",
                "open": float(b["open"]),
                "high": float(b["high"]),
                "low": float(b["low"]),
                "close": float(b["close"]),
                "volume": float(b.get("volume") or 0.0),
                "amount": float(b.get("amount") or 0.0),
            }
        else:
            acc = buckets[key]
            acc["high"] = max(acc["high"], float(b["high"]))
            acc["low"] = min(acc["low"], float(b["low"]))
            acc["close"] = float(b["close"])
            acc["volume"] += float(b.get("volume") or 0.0)
            acc["amount"] += float(b.get("amount") or 0.0)
    return [buckets[k] for k in order]


def build_dojo_kline(
    state: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
    *,
    period: str = "d",
    limit: int = 240,
    include_post_reveal: bool = False,
) -> dict[str, Any]:
    """输出与 `/api/kline/{ts_code}` 同构的 JSON（直喂原生 kline v2 引擎，支持盲测脱敏与揭晓还原）。"""
    uid = str(state["uid"])
    dojo = (state.get("meta") or {}).get("dojo") or {}
    if dojo.get("multi_stock"):
        raise ValueError("主线多票卡位会话不支持单票 /kline 适配端点")

    ts_code = str(dojo.get("ts_code") or "")
    alias_code = str(dojo.get("alias_code") or "代号-X000")
    blind = bool(dojo.get("blind", True))
    revealed = bool(dojo.get("revealed", False))
    blind_active = blind and not revealed
    scale = float(dojo.get("scale_factor") or 1.0)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")
    p = str(period or "d").lower()
    if p not in ("d", "w", "m1", "m5", "m15", "m30", "m60"):
        p = "d"
    lim = max(10, min(500, int(limit or 240)))

    execs, _ = _active_dojo_execs_decs(state, store)
    post_reveal_start_t: str | None = None

    if p in ("d", "w"):
        warm = 120
        need = (lim + warm) * (5 if p == "w" else 1)
        pack = md.get_bars_with_intraday_synthesis(
            ts_code, cur_date, cur_time, limit=need, adjust="qfq_at_asof", session_id=uid
        )
        raw_bars = list(pack.get("bars") or [])
        last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)

        # 若已揭晓且请求附带揭晓后走势，在末根之后拼接后续 K 线并记录分界点
        if revealed and include_post_reveal:
            fut_dates = [d for d in (dojo.get("all_future_dates") or []) if d > cur_date][:_POST_REVEAL_BARS]
            if fut_dates:
                post_all = md.get_daily_bars(
                    ts_code, fut_dates[-1], limit=len(fut_dates) + 5, adjust="qfq_at_asof", session_id=uid
                )
                post_only = [b for b in post_all if b["trade_date"] > cur_date]
                if post_only:
                    post_reveal_start_t = str(post_only[0]["trade_date"])
                    raw_bars.extend(post_only)

        work_bars = _resample_daily_to_weekly(raw_bars) if p == "w" else raw_bars
        closes_all = [float(b["close"]) for b in work_bars]
        y_all, w_all = md._yellow_white(closes_all)  # noqa: SLF001

        if len(work_bars) > lim:
            work_bars = work_bars[-lim:]
            y_all = y_all[-lim:]
            w_all = w_all[-lim:]

        # 双盲态稳定时间轴锚点：每根历史 K 线的合成日期恒定，推进新一天仅在右端追加，彻底杜绝全屏错位红绿跳闪
        cur_day_idx = int(dojo.get("day_index") or 0)
        n_wb = len(work_bars)
        start_monday: _dt.date | None = None
        if blind_active and p == "w":
            sd8 = norm_date8(str(dojo.get("start_date") or ""))
            if len(sd8) == 8:
                try:
                    sd_dt = _dt.date(int(sd8[:4]), int(sd8[4:6]), int(sd8[6:8]))
                    start_monday = sd_dt - _dt.timedelta(days=sd_dt.weekday())
                except ValueError:
                    start_monday = None

        date_to_t: dict[str, str] = {}
        out_bars: list[dict[str, Any]] = []
        for i, b in enumerate(work_bars):
            d8 = str(b.get("trade_date") or "")
            if blind_active:
                if p == "w" and start_monday is not None and len(d8) == 8:
                    try:
                        bd_dt = _dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8]))
                        b_mon = bd_dt - _dt.timedelta(days=bd_dt.weekday())
                        abs_idx = max(0, _SYNTH_BASE_IDX + ((b_mon - start_monday).days // 7))
                    except ValueError:
                        abs_idx = max(0, _SYNTH_BASE_IDX - (n_wb - 1 - i))
                else:
                    abs_idx = max(0, _SYNTH_BASE_IDX + cur_day_idx - (n_wb - 1 - i))
                t_str = _synth_day8(abs_idx)
            else:
                t_str = d8
            date_to_t[d8] = t_str
            o1 = _scale_px(b["open"], scale, blind_active) or 0.0
            h1 = _scale_px(b["high"], scale, blind_active) or 0.0
            l1 = _scale_px(b["low"], scale, blind_active) or 0.0
            c1 = _scale_px(b["close"], scale, blind_active) or 0.0
            pc = float(work_bars[i - 1]["close"]) if i >= 1 else None
            c_raw = float(b["close"])
            h_raw = float(b["high"])
            l_raw = float(b["low"])
            out_bars.append({
                "t": t_str,
                "o": o1,
                "h": h1,
                "l": l1,
                "c": c1,
                "v": round(float(b.get("volume") or 0.0), 2),
                "amount": round(float(b.get("amount") or 0.0), 2),
                "yellow": _scale_px(y_all[i], scale, blind_active),
                "white": _scale_px(w_all[i], scale, blind_active),
                "amv": None,
                "amvMa": None,
                "amvWhite": None,
                "chg": round((c_raw / pc - 1.0) * 100.0, 2) if (pc and pc > 0) else None,
                "amp": round((h_raw - l_raw) / pc * 100.0, 2) if (pc and pc > 0) else None,
                "turnover": None,
            })
        prev_c_out = out_bars[-2]["c"] if len(out_bars) >= 2 else _scale_px(pack.get("prev_close"), scale, blind_active)
        yw_y = [b["yellow"] for b in out_bars]
        yw_w = [b["white"] for b in out_bars]
    else:
        step_m = int(p[1:])
        days_back = max(2, min(10, (lim * step_m) // 200 + 2))
        dates = md.list_trading_dates(end_date=cur_date, limit=days_back)
        if cur_date and cur_date not in dates:
            dates = (dates + [cur_date])[-days_back:]
        md.mem_cache.batch_load_1m_days(uid, [ts_code], dates)
        min_bars_all: list[dict[str, Any]] = []
        date_to_synth: dict[str, str] = {}
        for di, td in enumerate(dates):
            date_to_synth[td] = _synth_day8(di)
            cut = cur_time if td == cur_date else "15:00:00"
            ipk = md.get_intraday_bars(ts_code, td, as_of_time=cut, freq="auto", session_id=uid)
            for ib in (ipk.get("bars") or []):
                min_bars_all.append({"trade_date": td, **ib})
        resampled = _resample_minute_bars(min_bars_all, step_m)[-lim:]
        closes_all = [float(b["close"]) for b in resampled]
        y_all, w_all = md._yellow_white(closes_all)  # noqa: SLF001
        last_raw = closes_all[-1] if closes_all else float(dojo.get("anchor_raw_close") or 0.0)
        date_to_t = {}
        out_bars = []
        for i, b in enumerate(resampled):
            td = str(b["trade_date"])
            d_pref = date_to_synth.get(td, _synth_day8(0)) if blind_active else td
            t_str = f"{d_pref} {b['time']}"
            date_to_t[td] = t_str
            o1 = _scale_px(b["open"], scale, blind_active) or 0.0
            h1 = _scale_px(b["high"], scale, blind_active) or 0.0
            l1 = _scale_px(b["low"], scale, blind_active) or 0.0
            c1 = _scale_px(b["close"], scale, blind_active) or 0.0
            pc = float(resampled[i - 1]["close"]) if i >= 1 else None
            out_bars.append({
                "t": t_str,
                "o": o1, "h": h1, "l": l1, "c": c1,
                "v": round(float(b.get("volume") or 0.0), 2),
                "amount": round(float(b.get("amount") or 0.0), 2),
                "yellow": _scale_px(y_all[i], scale, blind_active),
                "white": _scale_px(w_all[i], scale, blind_active),
                "amv": None, "amvMa": None, "amvWhite": None,
                "chg": round((float(b["close"]) / pc - 1.0) * 100.0, 2) if (pc and pc > 0) else None,
                "amp": round((float(b["high"]) - float(b["low"])) / pc * 100.0, 2) if (pc and pc > 0) else None,
                "turnover": None,
            })
        prev_c_out = out_bars[-2]["c"] if len(out_bars) >= 2 else None
        yw_y = [b["yellow"] for b in out_bars]
        yw_w = [b["white"] for b in out_bars]

    trades_out: list[dict[str, Any]] = []
    for ex in execs:
        d8 = str(ex.get("trade_date") or "")
        t_mark = date_to_t.get(d8) or (out_bars[-1]["t"] if out_bars else "")
        px_d = _scale_px(ex.get("price"), scale, blind_active)
        trades_out.append({
            "exec_id": ex.get("exec_id"),
            "t": t_mark,
            "side": ex.get("side"),
            "price": px_d,
            "qty": ex.get("qty"),
            "amount": ex.get("amount"),
            "text": f"{'B' if ex.get('side') == 'BUY' else 'S'}@{px_d}",
        })

    pos_raw = (state.get("positions") or {}).get(ts_code)
    pos_line = None
    if isinstance(pos_raw, dict) and int(pos_raw.get("qty") or 0) > 0:
        pos_line = {
            "qty": int(pos_raw["qty"]),
            "available_qty": compute_available_qty(pos_raw, cur_date, ts_code, state=state),
            "avg_cost": _scale_px(pos_raw.get("avg_cost"), scale, blind_active),
            "stop_loss_1r": _scale_px(pos_raw.get("stop_loss_1r"), scale, blind_active),
        }

    t_cost = _compute_t_cost_metrics(state, dojo, last_raw, scale=scale, blind_active=blind_active)
    disp_code = alias_code if blind_active else ts_code
    disp_name = alias_code if blind_active else (dojo.get("real_name") or ts_code)
    return {
        "ok": True,
        "version": "kline-2",
        "uid": uid,
        "code": disp_code,
        "display_code": disp_code,
        "name": disp_name,
        "period": p,
        "adj": "front",
        "asof": str(out_bars[-1]["t"])[:8] if out_bars else None,
        "stale": len(out_bars) == 0,
        "source": "sim:dojo",
        "vol_unit": "股",
        "prev_close": prev_c_out,
        "blind": blind,
        "revealed": revealed,
        "scale_factor": scale if blind_active else 1.0,
        "boards": [],
        "bars": out_bars,
        "count": len(out_bars),
        "mf": None,
        "indicators": {"yellow": yw_y, "white": yw_w},
        "trades": trades_out,
        "position": pos_line,
        "t_cost": t_cost,
        "cond_orders": _scale_cond_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active),
        "post_reveal_start_t": post_reveal_start_t,
    }


def build_dojo_intraday(
    state: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
) -> dict[str, Any]:
    """输出与 `/api/p/kline/intraday/{ts_code}` 同构的 241 槽分时 JSON（直喂 chart_intraday.js）。"""
    uid = str(state["uid"])
    dojo = (state.get("meta") or {}).get("dojo") or {}
    if dojo.get("multi_stock"):
        raise ValueError("主线多票卡位会话不支持单票 /intraday 适配端点")

    ts_code = str(dojo.get("ts_code") or "")
    alias_code = str(dojo.get("alias_code") or "代号-X000")
    blind = bool(dojo.get("blind", True))
    revealed = bool(dojo.get("revealed", False))
    blind_active = blind and not revealed
    scale = float(dojo.get("scale_factor") or 1.0)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")
    day_idx = int(dojo.get("day_index") or 0)

    pack = md.get_intraday_bars(ts_code, cur_date, as_of_time=cur_time, freq="auto", session_id=uid)
    raw_intra = list(pack.get("bars") or [])
    hist_prev = md.get_daily_bars(ts_code, cur_date, limit=1, adjust="raw", strict_before=True, session_id=uid)
    prev_close_raw = (
        float(hist_prev[-1]["raw_close"])
        if hist_prev
        else (float(pack["prev_close"]) if pack.get("prev_close") else None)
    )

    by_hhmm: dict[str, dict[str, Any]] = {}
    for b in raw_intra:
        tl = str(b.get("time") or "")[:5]
        if "09:30" <= tl <= "15:00":
            by_hhmm[tl] = b

    cum_eff_amt = 0.0
    cum_vol = 0.0
    cum_pv = 0.0
    last_avg_raw: float | None = None
    points: list[dict[str, Any]] = []
    for hhmm in _SLOTS_241:
        b = by_hhmm.get(hhmm)
        if b is None:
            continue
        c_r = float(b.get("close") or 0.0)
        o_r = float(b.get("open") or 0.0) or c_r
        h_r = float(b.get("high") or 0.0) or c_r
        l_r = float(b.get("low") or 0.0) or c_r
        if c_r <= 0:
            continue
        vol = max(0.0, float(b.get("volume") or 0.0))
        amt = max(0.0, float(b.get("amount") or 0.0))
        if vol > 0:
            if amt > 0 and 0.5 <= (amt / vol) / c_r <= 2.0:
                cum_eff_amt += amt
            else:
                # 无有效 amount 或量纲不一致时，按当分钟 price * vol 累计兜底，防分时均价为 0 或偏移
                cum_eff_amt += c_r * vol
            cum_pv += c_r * vol
            cum_vol += vol
        if cum_vol > 0 and cum_eff_amt > 0:
            last_avg_raw = cum_eff_amt / cum_vol
        elif cum_vol > 0 and cum_pv > 0:
            last_avg_raw = cum_pv / cum_vol
        elif last_avg_raw is None or last_avg_raw <= 0:
            last_avg_raw = c_r
        if last_avg_raw is None or last_avg_raw <= 0 or not (0.5 <= (last_avg_raw / c_r) <= 2.0):
            last_avg_raw = (cum_pv / cum_vol) if (cum_vol > 0 and cum_pv > 0) else c_r
        points.append({
            "t": hhmm,
            "open": _scale_px(o_r, scale, blind_active),
            "high": _scale_px(h_r, scale, blind_active),
            "low": _scale_px(l_r, scale, blind_active),
            "close": _scale_px(c_r, scale, blind_active),
            "avg": _scale_px(last_avg_raw, scale, blind_active),
            "volume": round(vol, 2),
            "amount": round(amt, 2),
            "cum_volume": round(cum_vol, 2),
        })

    # 补齐 09:30 首根开盘锚点（与 kline/intraday.py 一致；即使仍在 09:30 或仅 5m 兜底也立即可见，绝不显「暂无分时数据」）
    if points and "09:30" < points[0]["t"] <= "09:35":
        b0 = by_hhmm.get(points[0]["t"])
        if b0 is not None:
            open0_r = float(b0.get("open") or b0.get("close") or 0.0)
            if open0_r > 0:
                o0 = _scale_px(open0_r, scale, blind_active)
                points.insert(0, {
                    "t": "09:30",
                    "open": o0,
                    "high": o0,
                    "low": o0,
                    "close": o0,
                    "avg": o0,
                    "volume": 0.0,
                    "amount": 0.0,
                    "cum_volume": 0.0,
                })
    elif not points and parse_hhmm(cur_time) >= 930:
        # 仅取 09:30 开盘价（零未来收盘/高低泄露），确保开盘首刻分时图立即可绘
        open0_r = 0.0
        probe_pack = md.get_intraday_bars(ts_code, cur_date, as_of_time="09:35:00", freq="auto", session_id=uid)
        probe_bars = probe_pack.get("bars") or []
        if probe_bars:
            open0_r = float(probe_bars[0].get("open") or 0.0)
        if open0_r <= 0:
            day_cur = md.get_daily_bars(ts_code, cur_date, limit=1, adjust="raw", strict_before=False, session_id=uid)
            if day_cur and norm_date8(day_cur[-1].get("trade_date")) == norm_date8(cur_date):
                open0_r = float(day_cur[-1].get("raw_open") or 0.0)
        if open0_r <= 0:
            open0_r = float(prev_close_raw or dojo.get("anchor_raw_close") or 0.0)
        if open0_r > 0:
            o0 = _scale_px(open0_r, scale, blind_active)
            points.append({
                "t": "09:30",
                "open": o0,
                "high": o0,
                "low": o0,
                "close": o0,
                "avg": o0,
                "volume": 0.0,
                "amount": 0.0,
                "cum_volume": 0.0,
            })

    raw_auction = md.get_auction_series(ts_code, cur_date, cur_time, session_id=uid)
    disp_d8 = _synth_day8(day_idx) if blind_active else cur_date
    auction_out: list[dict[str, Any]] = []
    for a in raw_auction:
        t_raw = str(a.get("t") or "")
        tl = t_raw.split(" ", 1)[1] if " " in t_raw else t_raw
        px_disp = _scale_px(a.get("price"), scale, blind_active)
        if px_disp is None or px_disp <= 0:
            continue
        mv = float(a.get("matched") if a.get("matched") is not None else (a.get("volume") or 0.0))
        auction_out.append({
            "t": f"{disp_d8} {tl}" if tl else disp_d8,
            "price": px_disp,
            "matched": round(mv, 2),
            "volume": round(mv, 2),
            "amount": round(px_disp * mv, 2),
            "unmatched": a.get("unmatched"),
            "un_dir": a.get("un_dir"),
        })

    if raw_intra:
        last_raw = float(raw_intra[-1]["close"])
    elif points:
        raw_fallback = float(prev_close_raw or dojo.get("anchor_raw_close") or 0.0)
        p0_c = float(points[-1]["close"] or 0.0)
        last_raw = (p0_c / scale) if (blind_active and scale > 0 and p0_c > 0) else (p0_c if p0_c > 0 else raw_fallback)
    elif raw_auction:
        last_raw = float(raw_auction[-1]["price"])
    else:
        last_raw = float(prev_close_raw or dojo.get("anchor_raw_close") or 0.0)
    pct = (
        round((last_raw / prev_close_raw - 1.0) * 100.0, 4)
        if (prev_close_raw and prev_close_raw > 0 and last_raw > 0)
        else None
    )
    lim_up_r, lim_dn_r = (
        calc_limit_prices(prev_close_raw, ts_code, str(dojo.get("real_name") or ""))
        if (prev_close_raw and prev_close_raw > 0)
        else (None, None)
    )

    execs, _ = _active_dojo_execs_decs(state, store)
    today_trades: list[dict[str, Any]] = []
    for ex in execs:
        if norm_date8(ex.get("trade_date")) != cur_date:
            continue
        ts_raw = str(ex.get("ts") or "")
        hhmm_t = ts_raw[11:16] if len(ts_raw) >= 16 else cur_time[:5]
        today_trades.append({
            "exec_id": ex.get("exec_id"),
            "t": hhmm_t,
            "side": ex.get("side"),
            "price": _scale_px(ex.get("price"), scale, blind_active),
            "qty": ex.get("qty"),
        })

    t_cost = _compute_t_cost_metrics(state, dojo, last_raw, scale=scale, blind_active=blind_active)
    disp_code = alias_code if blind_active else ts_code
    disp_name = alias_code if blind_active else (dojo.get("real_name") or ts_code)
    pre_disp = _scale_px(prev_close_raw, scale, blind_active)
    last_disp = _scale_px(last_raw, scale, blind_active) if last_raw > 0 else None

    t_plus_zero = bool(
        dojo.get("t_plus_zero")
        or ((state.get("rules") or {}).get("t_plus_zero") if isinstance(state.get("rules"), dict) else False)
    )
    return {
        "ok": True,
        "version": "intraday-1",
        "uid": uid,
        "code": disp_code,
        "display_code": disp_code,
        "name": disp_name,
        "date": disp_d8,
        "sim_time": cur_time,
        "adj": "raw",
        "vol_unit": "股",
        "stale": len(points) == 0 and len(auction_out) == 0,
        "source": "sim:dojo_intraday",
        "blind": blind,
        "revealed": revealed,
        "t_plus_zero": t_plus_zero,
        "scale_factor": scale if blind_active else 1.0,
        "session": {
            "start": "09:30",
            "end": "15:00",
            "slots": list(_SLOTS_241),
            "slot_count": len(_SLOTS_241),
        },
        "pre_close": pre_disp,
        "prev_close": pre_disp,
        "last": last_disp,
        "pct": pct,
        "limit_up": _scale_px(lim_up_r, scale, blind_active),
        "limit_down": _scale_px(lim_dn_r, scale, blind_active),
        "points": points,
        "count": len(points),
        "auction": auction_out,
        "trades": today_trades,
        "t_cost": t_cost,
        "cond_orders": _scale_cond_orders_view(state, alias_code=alias_code, scale=scale, blind_active=blind_active),
        "notice": "道场分时时间轴固定 241 槽；双盲态按归一化坐标脱敏",
    }


# ------------------------------------------------------------ 存档点（P）与道场条件单


@_locked_dojo_uid
def save_checkpoint(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    *,
    label: str = "",
) -> dict[str, Any]:
    """保存临时存档点（快捷键 P），支持后续一键回档重练。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    active_execs, active_decs = _active_dojo_execs_decs(state, store)
    cp_id = f"cp_{uuid.uuid4().hex[:8]}"
    day_i = int(dojo.get("day_index") or 0)
    sim_t = str(state.get("sim_time") or "15:00:00")
    cp_label = str(label or f"Day {day_i + 1} {sim_t[:5]}").strip()

    snap = {
        "trade_date": str(state.get("trade_date") or ""),
        "sim_time": sim_t,
        "cash": float(state.get("cash") or 0.0),
        "frozen_cash": float(state.get("frozen_cash") or 0.0),
        "realized_pnl": float(state.get("realized_pnl") or 0.0),
        "positions": copy.deepcopy(state.get("positions") or {}),
        "pending_orders": copy.deepcopy(state.get("pending_orders") or []),
        "cond_orders": copy.deepcopy(state.get("cond_orders") or []),
        "equity_curve": copy.deepcopy(state.get("equity_curve") or []),
        "dojo_fields": {
            "day_index": day_i,
            "current_date": str(dojo.get("current_date") or state.get("trade_date") or ""),
            "pass_count": int(dojo.get("pass_count") or 0),
            "revealed": bool(dojo.get("revealed", False)),
            "reveal_report": copy.deepcopy(dojo.get("reveal_report")),
            "allocations": copy.deepcopy(dojo.get("allocations") or {}),
            "stepped": bool(dojo.get("stepped", False)),
        },
        "active_execs": copy.deepcopy(active_execs),
        "active_decs": copy.deepcopy(active_decs),
    }
    cps = dojo.setdefault("checkpoints", [])
    cps.append({
        "id": cp_id,
        "label": cp_label,
        "created_at": now_str(),
        "day_index": day_i + 1,
        "sim_time": sim_t,
        "snapshot": snap,
    })
    if len(cps) > 10:
        dojo["checkpoints"] = cps[-10:]
    store.save_universe(state)
    return {
        "checkpoint": {"id": cp_id, "label": cp_label, "day_index": day_i + 1, "sim_time": sim_t},
        "session": build_dojo_view(state, store, md),
    }


@_locked_dojo_uid
def restore_checkpoint(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    *,
    checkpoint_id: str | None = None,
) -> dict[str, Any]:
    """回档至指定存档点（默认最近一个），恢复资金/持仓/时钟与干净交易视图。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    cps = list(dojo.get("checkpoints") or [])
    if not cps:
        raise ValueError("当前会话暂无可恢复的存档点")
    target = None
    if checkpoint_id:
        target = next((c for c in cps if str(c.get("id") or "") == str(checkpoint_id)), None)
        if target is None:
            raise KeyError(f"存档点不存在: {checkpoint_id}")
    else:
        target = cps[-1]

    snap = target.get("snapshot") or {}
    state["trade_date"] = str(snap.get("trade_date") or state.get("trade_date") or "")
    state["sim_time"] = str(snap.get("sim_time") or "15:00:00")
    state["cash"] = float(snap.get("cash") or state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    state["frozen_cash"] = float(snap.get("frozen_cash") or 0.0)
    state["realized_pnl"] = float(snap.get("realized_pnl") or 0.0)
    state["positions"] = copy.deepcopy(snap.get("positions") or {})
    for _p in state["positions"].values():
        if isinstance(_p, dict):
            sync_position_fields(_p, state["trade_date"], state=state)
    state["pending_orders"] = copy.deepcopy(snap.get("pending_orders") or [])
    state["cond_orders"] = copy.deepcopy(snap.get("cond_orders") or [])
    state["equity_curve"] = copy.deepcopy(snap.get("equity_curve") or [])

    df = snap.get("dojo_fields") or {}
    dojo["day_index"] = int(df.get("day_index") or 0)
    dojo["current_date"] = str(df.get("current_date") or state["trade_date"])
    dojo["pass_count"] = int(df.get("pass_count") or 0)
    dojo["revealed"] = bool(df.get("revealed", False))
    dojo["reveal_report"] = copy.deepcopy(df.get("reveal_report"))
    if "allocations" in df:
        dojo["allocations"] = copy.deepcopy(df.get("allocations") or {})
    if "stepped" in df:
        dojo["stepped"] = bool(df.get("stepped", False))

    # 逻辑游标定位：保留 append-only jsonl，不污染回档后的成交与归因视图
    dojo["restored_base_execs"] = copy.deepcopy(snap.get("active_execs") or [])
    dojo["restored_base_decs"] = copy.deepcopy(snap.get("active_decs") or [])
    dojo["exec_offset"] = len(store.load_executions(uid))
    dojo["dec_offset"] = len(store.load_decisions(uid))

    store.save_universe(state)
    return {
        "restored": {"id": target["id"], "label": target.get("label") or "", "day_index": target.get("day_index"), "sim_time": target.get("sim_time")},
        "session": build_dojo_view(state, store, md),
    }


@_locked_dojo_uid
def add_dojo_cond_order(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """在道场中挂设条件单（自动将双盲坐标逆映射为真实原始触发价；供 K 线拖拽止盈止损线调用）。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict) or dojo.get("multi_stock"):
        raise ValueError(f"宇宙 {uid} 不支持单票条件单")

    ts_code = str(dojo["ts_code"])
    alias_code = str(dojo.get("alias_code") or ts_code)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    scale = float(dojo.get("scale_factor") or 1.0)

    ctype = str(payload.get("type") or "stop_loss").strip()
    side_u = str(payload.get("side") or ("BUY" if ctype == "breakout_buy" else "SELL")).upper()
    raw_trig: float | None = None
    if payload.get("trigger_price") is not None and float(payload["trigger_price"]) > 0:
        tp_in = float(payload["trigger_price"])
        raw_trig = round_price(tp_in / scale, ts_code) if (blind_active and scale > 0) else round_price(tp_in, ts_code)

    qty = int(payload.get("qty") or 0)
    if qty <= 0 and side_u == "SELL":
        pos = (state.get("positions") or {}).get(ts_code)
        qty = int(pos.get("qty") or 0) if isinstance(pos, dict) else 0

    cid = f"dcond_{uuid.uuid4().hex[:8]}"
    rec = {
        "cond_id": cid,
        "id": cid,
        "ts_code": ts_code,
        "code": ts_code,
        "name": str(dojo.get("real_name") or ts_code),
        "type": ctype,
        "side": side_u,
        "qty": qty,
        "trigger_price": raw_trig,
        "trail_pct": payload.get("trail_pct") if payload.get("trail_pct") is not None else payload.get("pct"),
        "status": "ACTIVE",
        "created_at": f"{date8_to_iso(cur_date)} {cur_time}",
        "note": str(payload.get("note") or ""),
    }
    state.setdefault("cond_orders", []).append(rec)

    # 同步把 stop_loss 类型写到持仓 stop_loss_1r 供复盘归因
    if ctype == "stop_loss" and raw_trig is not None:
        pos = (state.get("positions") or {}).get(ts_code)
        if isinstance(pos, dict):
            pos["stop_loss_1r"] = raw_trig

    store.save_universe(state)
    view_cond = {
        "cond_id": cid,
        "code": alias_code if blind_active else ts_code,
        "type": ctype,
        "side": side_u,
        "qty": qty,
        "trigger_price": _scale_px(raw_trig, scale, blind_active),
        "trail_pct": rec["trail_pct"],
        "status": "ACTIVE",
        "note": rec["note"],
    }
    return {
        "ok": True,
        "cond_order": view_cond,
        "session": build_dojo_view(state, store, md),
    }


@_locked_dojo_uid
def cancel_dojo_cond_order(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    cond_id: str,
) -> dict[str, Any]:
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    found = False
    for co in (state.get("cond_orders") or []):
        if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == str(cond_id):
            co["status"] = "CANCELLED"
            co["closed_at"] = now_str()
            found = True
            break
    if not found:
        raise KeyError(f"条件单不存在: {cond_id}")
    store.save_universe(state)
    return {
        "ok": True,
        "cond_id": cond_id,
        "status": "CANCELLED",
        "session": build_dojo_view(state, store, md),
    }


def _process_dojo_pending_orders(
    state: dict[str, Any],
    dojo: dict[str, Any],
    store: SimStore,
    ts_code: str,
    cur_date: str,
    bar_time: str,
    bar: dict[str, Any] | None,
    *,
    prev_close: float | None = None,
) -> list[dict[str, Any]]:
    """道场步进时按区间分钟/日 Bar 补撮合 pending_orders 限价挂单（防冻结自锁）。"""
    if not isinstance(bar, dict):
        return []
    pending = list(state.get("pending_orders") or [])
    if not pending:
        return []
    uid = str(state["uid"])
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    scale = float(dojo.get("scale_factor") or 1.0)
    ts_str = f"{date8_to_iso(cur_date)} {bar_time}"

    remaining: list[dict[str, Any]] = []
    out_events: list[dict[str, Any]] = []
    for po in pending:
        if not isinstance(po, dict):
            continue
        po_code = normalize_ts_code(str(po.get("ts_code") or ts_code))
        if po_code != ts_code:
            remaining.append(po)
            continue
        rem_qty = max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
        if rem_qty <= 0:
            continue

        # 撮合前先临时释放该笔挂单自身占用的冻结资金/冻结股数，避免满仓/全仓挂单自锁
        po_side = str(po.get("side") or "BUY").upper()
        po_px = float(po.get("price") or 0.0)
        if po_side == "BUY":
            state["frozen_cash"] = round(max(0.0, float(state.get("frozen_cash") or 0.0) - po_px * rem_qty), 2)
        else:
            pos_cur = (state.get("positions") or {}).get(ts_code)
            if isinstance(pos_cur, dict):
                pos_cur["frozen_qty"] = max(0, int(pos_cur.get("frozen_qty") or 0) - rem_qty)

        ord_req = {
            "order_id": po.get("order_id"),
            "ts": ts_str,
            "ts_code": ts_code,
            "name": str(po.get("name") or dojo.get("real_name") or ts_code),
            "side": po_side,
            "qty": rem_qty,
            "order_type": str(po.get("order_type") or "limit"),
            "price": po_px,
            "trade_date": cur_date,
            "stop_loss_1r": po.get("stop_loss_1r"),
            "logic_tag": str(po.get("logic_tag") or ""),
            "mood_tag": str(po.get("mood_tag") or ""),
        }
        ex, res = execute_order(state, ord_req, bar=bar, prev_close=prev_close)
        if ex is not None:
            store.append_execution(uid, ex)
            disp_px = _scale_px(ex["price"], scale, blind_active)
            out_events.append({
                "type": "pending_filled",
                "order_id": po.get("order_id"),
                "side": ex["side"],
                "qty": ex["qty"],
                "price": disp_px,
                "detail": f"限价挂单成交 {ex['side']} {ex['qty']}股 @ {disp_px}",
            })
            left_q = int(res.get("remaining_qty") or 0)
            if res.get("status") == "PARTIAL" and left_q > 0:
                upd_po = dict(po)
                upd_po["filled_qty"] = int(po.get("filled_qty") or 0) + int(ex["qty"])
                remaining.append(upd_po)
        else:
            remaining.append(po)

    state["pending_orders"] = remaining
    _sync_dojo_frozen(state)
    return out_events


def _eval_dojo_cond_orders(
    state: dict[str, Any],
    dojo: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
    ts_code: str,
    cur_date: str,
    cur_time: str,
    bar: dict[str, Any] | None,
    *,
    ma5_val: float | None = None,
) -> list[dict[str, Any]]:
    """道场步进时评估活跃条件单，命中则按当前 Bar 自动成交并回报事件。"""
    if not isinstance(bar, dict):
        return []
    active = [
        co for co in (state.get("cond_orders") or [])
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
    ]
    if not active:
        return []
    uid = str(state["uid"])
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    scale = float(dojo.get("scale_factor") or 1.0)
    snap = dict(bar)
    if ma5_val is not None:
        snap["ma5"] = ma5_val

    triggered = evaluate_cond_orders(active, {ts_code: snap}, state=state)
    out_events: list[dict[str, Any]] = []
    for trig in triggered:
        cid = trig["cond_id"]
        if trig.get("t1_blocked"):
            out_events.append({
                "type": "cond_t1_blocked",
                "cond_id": cid,
                "detail": f"条件单触发但受 T+1 锁定：{trig['detail']}",
            })
            continue
        qty = int(trig.get("qty") or 0)
        if qty <= 0 and trig["side"] == "SELL":
            pos = (state.get("positions") or {}).get(ts_code)
            qty = compute_available_qty(pos, cur_date, ts_code, state=state)
        if qty <= 0:
            continue
        ts_str = f"{date8_to_iso(cur_date)} {cur_time}"
        ex, _ = execute_order(
            state,
            {
                "ts": ts_str,
                "ts_code": ts_code,
                "name": str(dojo.get("real_name") or ts_code),
                "side": trig["side"],
                "qty": qty,
                "order_type": "market",
                "trade_date": cur_date,
                "logic_tag": f"条件单:{trig['type']}",
            },
            bar=snap,
        )
        if ex is not None:
            store.append_execution(uid, ex)
            store.append_decision(uid, {
                "order_id": ex["order_id"],
                "ts": ts_str,
                "trade_date": cur_date,
                "action": trig["side"],
                "ts_code": ts_code,
                "logic_tag": f"条件单:{trig['type']}",
                "mood_tag": "冷静",
                "note": trig["detail"],
            })
            for co in (state.get("cond_orders") or []):
                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                    co["status"] = "TRIGGERED"
                    co["triggered_at"] = ts_str
            disp_px = _scale_px(ex["price"], scale, blind_active)
            out_events.append({
                "type": "cond_executed",
                "cond_id": cid,
                "side": ex["side"],
                "qty": ex["qty"],
                "price": disp_px,
                "detail": f"条件单触发成交 {ex['side']} {ex['qty']}股 @ {disp_px}",
            })
    return out_events


# ------------------------------------------------------------ 步进 / 下单 / 揭晓


@_locked_dojo_uid
def step_session(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    *,
    step: str = "1d",
    minutes: int | None = None,
    target_time: str | None = None,
    pass_action: bool = False,
    allocations: dict[str, float] | None = None,
) -> dict[str, Any]:
    """道场步进：支持盘中 1m/5m/15m/30m/close 与日级 1d/5d，自动评估条件单及 PASS 空仓记账。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    events: list[dict[str, Any]] = []

    if dojo.get("multi_stock"):
        if isinstance(allocations, dict) and allocations:
            clean_alloc: dict[str, float] = {}
            total_w = sum(max(0.0, float(v)) for v in allocations.values())
            for k, v in allocations.items():
                fv = max(0.0, float(v))
                if fv > 0:
                    clean_alloc[str(k)] = round(fv / total_w, 4) if total_w > 1.0001 else round(fv, 4)
            dojo["allocations"] = clean_alloc
        alloc = dojo.get("allocations") or {}
        cands = dojo.get("candidates") or []
        port_ret = 0.0
        for c in cands:
            w = float(alloc.get(c["candidate_id"]) or alloc.get(c["alias"]) or 0.0)
            if w > 0:
                port_ret += w * float(c.get("forward_5d_pct") or 0.0)
        init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
        new_eq = round(init_cash * (1.0 + port_ret / 100.0), 2)
        state["cash"] = new_eq
        state["realized_pnl"] = round(new_eq - init_cash, 2)
        dojo["stepped"] = True
        dojo["day_index"] = int(dojo.get("forward_days") or 5)
        state.setdefault("equity_curve", []).append({
            "date": dojo.get("start_date") or "",
            "time": "15:00:00",
            "equity": new_eq,
            "cash": new_eq,
            "market_value": 0.0,
            "return_pct": round(port_ret, 2),
        })
        store.save_universe(state)
        events.append({"type": "mainline_seat_fast_forward", "portfolio_return_pct": round(port_ret, 2)})
        return {"session": build_dojo_view(state, store, md), "events": events}

    ts_code = str(dojo["ts_code"])
    run_dates: list[str] = list(dojo.get("run_dates") or [])
    cur_idx = int(dojo.get("day_index") or 0)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")

    if pass_action:
        dojo["pass_count"] = int(dojo.get("pass_count") or 0) + 1
        store.append_decision(uid, {
            "trade_date": cur_date,
            "action": "PASS",
            "ts_code": ts_code,
            "logic_tag": "空仓观望",
            "mood_tag": "冷静",
            "note": "道场 PASS 空仓",
        })
        events.append({"type": "pass", "day_index": cur_idx + 1})

    step_s = str(step or "1d").strip().lower()
    is_intraday = (
        minutes is not None
        or target_time is not None
        or step_s in ("1m", "5m", "15m", "30m", "close", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30", "15:00")
        or (step_s.endswith("m") and step_s[:-1].lstrip("+").isdigit())
    )

    if is_intraday:
        rolled_new_day = False
        if parse_hhmm(cur_time) >= 1500:
            if cur_idx + 1 >= len(run_dates):
                store.save_universe(state)
                events.append({"type": "end_of_session", "detail": "已到本场最后一根 K 线，可揭晓复盘"})
                return {"session": build_dojo_view(state, store, md), "events": events}
            nxt_d8 = run_dates[cur_idx + 1]
            cas = md.get_corp_actions([ts_code], cur_date, nxt_d8, session_id=uid)
            roll_res = roll_to_date(state, nxt_d8, corp_actions=cas)
            cur_idx += 1
            cur_date = nxt_d8
            cur_time = "09:30:00"
            state["sim_time"] = cur_time
            dojo["day_index"] = cur_idx
            dojo["current_date"] = cur_date
            rolled_new_day = True
            if roll_res.get("corp_actions_applied"):
                events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})

        prev_hm = 929 if rolled_new_day else parse_hhmm(cur_time)
        new_time, _ = _advance_intraday_time(cur_time, step=step_s, minutes=minutes, target_time=target_time)
        new_hm = parse_hhmm(new_time)
        state["sim_time"] = new_time
        pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, new_time, limit=10, adjust="raw", session_id=uid)
        tbar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
        prev_close = pack.get("prev_close")
        closes_raw = [float(b["close"]) for b in (pack.get("bars") or []) if b.get("close")]
        ma5_val = round(sum(closes_raw[-5:]) / 5.0, 3) if len(closes_raw) >= 5 else None

        # 严格仅扫 (prev_hm, new_hm] 区间分钟 bar 补撮合限价挂单与评估条件单（绝不拿全天 today_bar 倒流撮合）
        intra_all = pack.get("intraday_bars") or []
        step_bars = [b for b in intra_all if prev_hm < int(b.get("hhmm") or 0) <= new_hm]
        if step_bars:
            for sb in step_bars:
                sb_hms = f"{str(sb.get('time') or new_time[:5])[:5]}:00"
                events.extend(
                    _process_dojo_pending_orders(
                        state, dojo, store, ts_code, cur_date, sb_hms, sb, prev_close=prev_close
                    )
                )
                events.extend(
                    _eval_dojo_cond_orders(state, dojo, store, md, ts_code, cur_date, sb_hms, sb, ma5_val=ma5_val)
                )
        elif not intra_all and new_hm >= 1500 and new_hm > prev_hm and isinstance(tbar, dict):
            events.extend(
                _process_dojo_pending_orders(
                    state, dojo, store, ts_code, cur_date, new_time, tbar, prev_close=prev_close
                )
            )
            events.extend(
                _eval_dojo_cond_orders(state, dojo, store, md, ts_code, cur_date, new_time, tbar, ma5_val=ma5_val)
            )

        last_raw = float(pack.get("last_price") or 0.0)
        if last_raw > 0:
            pos = (state.get("positions") or {}).get(ts_code)
            if isinstance(pos, dict):
                sync_position_fields(pos, cur_date, mark_price=last_raw, state=state)
        eq = compute_equity(state, {ts_code: last_raw} if last_raw > 0 else None)
        init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
        state.setdefault("equity_curve", []).append({
            "date": cur_date,
            "time": new_time,
            "equity": eq["equity"],
            "cash": eq["cash"],
            "market_value": eq["market_value"],
            "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
        })
        store.save_universe(state)
        return {"session": build_dojo_view(state, store, md), "events": events}

    # 日级步进（1d / 5d）
    n_days = 5 if step_s == "5d" else (int(step_s[:-1]) if step_s.endswith("d") and step_s[:-1].isdigit() else 1)
    n_days = max(1, min(10, n_days))
    for _ in range(n_days):
        if cur_idx + 1 >= len(run_dates):
            events.append({"type": "end_of_session", "detail": "已到本场最后一根 K 线"})
            break
        nxt_d8 = run_dates[cur_idx + 1]
        cas = md.get_corp_actions([ts_code], cur_date, nxt_d8, session_id=uid)
        bars_nxt = md.get_daily_bars(ts_code, nxt_d8, limit=6, adjust="raw", session_id=uid)
        nxt_bar = bars_nxt[-1] if bars_nxt else None
        nxt_prev_close = float(bars_nxt[-2]["raw_close"]) if len(bars_nxt) >= 2 else None
        mark = {ts_code: float(nxt_bar["raw_close"])} if nxt_bar else None
        roll_res = roll_to_date(state, nxt_d8, corp_actions=cas, mark_prices=mark)
        state["sim_time"] = "15:00:00"
        cur_idx += 1
        cur_date = nxt_d8
        dojo["day_index"] = cur_idx
        dojo["current_date"] = cur_date
        if roll_res.get("corp_actions_applied"):
            events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})
        if nxt_bar is not None:
            events.extend(
                _process_dojo_pending_orders(
                    state, dojo, store, ts_code, cur_date, "15:00:00", nxt_bar, prev_close=nxt_prev_close
                )
            )
            closes_r = [float(b["raw_close"]) for b in bars_nxt if b.get("raw_close")]
            ma5_v = round(sum(closes_r[-5:]) / 5.0, 3) if len(closes_r) >= 5 else None
            events.extend(
                _eval_dojo_cond_orders(state, dojo, store, md, ts_code, cur_date, "15:00:00", nxt_bar, ma5_val=ma5_v)
            )

    store.save_universe(state)
    return {"session": build_dojo_view(state, store, md), "events": events}


@_locked_dojo_uid
def place_dojo_order(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """道场内下单（自动处理双盲归一化坐标 → 真实原始价映射与主线多票仓位分配）。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    if dojo.get("multi_stock"):
        cid = str(payload.get("candidate_id") or payload.get("ts_code") or "").strip()
        weight = float(payload.get("position_pct") or payload.get("weight") or 0.5)
        allocs = dojo.setdefault("allocations", {})
        if cid:
            if str(payload.get("side") or "BUY").upper() == "SELL":
                allocs.pop(cid, None)
            else:
                allocs[cid] = round(max(0.0, min(1.0, weight)), 4)
        store.save_universe(state)
        return {
            "ok": True,
            "status": "ALLOCATED",
            "allocations": copy.deepcopy(allocs),
            "session": build_dojo_view(state, store, md),
        }

    ts_code = str(dojo["ts_code"])
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")
    blind_active = bool(dojo.get("blind", True)) and not bool(dojo.get("revealed", False))
    scale = float(dojo.get("scale_factor") or 1.0)

    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=5, adjust="raw", session_id=uid)
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    if not isinstance(today_bar, dict):
        raise ValueError("当前时间点暂无可用行情 K 线")
    exec_bar = build_instant_exec_bar(pack, cur_time) or today_bar
    raw_last = float(exec_bar.get("raw_close") or exec_bar.get("close") or today_bar.get("raw_close") or today_bar.get("close") or 0.0)
    prev_close = pack.get("prev_close")

    side = str(payload.get("side") or "BUY").upper()
    otype = str(payload.get("order_type") or "market").lower()

    raw_price: float | None = None
    if payload.get("price") is not None and float(payload["price"]) > 0:
        p_in = float(payload["price"])
        raw_price = round_price(p_in / scale, ts_code) if blind_active and scale > 0 else round_price(p_in, ts_code)
    raw_sl: float | None = None
    if payload.get("stop_loss_1r") is not None and float(payload["stop_loss_1r"]) > 0:
        sl_in = float(payload["stop_loss_1r"])
        raw_sl = round_price(sl_in / scale, ts_code) if blind_active and scale > 0 else round_price(sl_in, ts_code)

    qty = int(payload.get("qty") or 0)
    pos_pct = payload.get("position_pct")
    if qty <= 0 and pos_pct is not None and float(pos_pct) > 0:
        frac = min(1.0, float(pos_pct))
        if side == "BUY":
            avail_cash = max(0.0, float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0))
            ref_px = raw_price or raw_last
            if ref_px > 0:
                budget = avail_cash * frac * 0.998
                qty = int(budget // (ref_px * 100.0)) * 100
        else:
            pos = (state.get("positions") or {}).get(ts_code)
            avail_q = compute_available_qty(pos, cur_date, ts_code, state=state)
            if frac >= 0.99:
                qty = avail_q
            else:
                qty = max(100, int((avail_q * frac) // 100) * 100) if avail_q >= 100 else avail_q
                qty = min(qty, avail_q)

    oid = f"dord_{cur_date}_{uuid.uuid4().hex[:8]}"
    ts_str = f"{date8_to_iso(cur_date)} {cur_time}"
    order_req: dict[str, Any] = {
        "order_id": oid,
        "ts": ts_str,
        "ts_code": ts_code,
        "name": str(dojo.get("real_name") or ""),
        "side": side,
        "qty": qty,
        "order_type": otype,
        "price": raw_price,
        "trade_date": cur_date,
        "stop_loss_1r": raw_sl,
        "logic_tag": str(payload.get("logic_tag") or ""),
        "mood_tag": str(payload.get("mood_tag") or ""),
        "in_plan": bool(payload.get("in_plan", False)),
    }

    env_snap = md.build_env_snapshot(cur_date, cur_time, is_live=False, focus_ts_code=ts_code)
    bar_for_audit = dict(exec_bar)
    bar_for_audit["prev_close"] = prev_close
    # 道场训练下单不再因纪律红线返回 needs_confirm 阻断成交，仅附带非阻断 discipline 供事后归因
    disc = audit_discipline(order_req, state, env_snap, quote_or_bar=bar_for_audit)

    order_req["discipline_flags"] = list(disc["flag_codes"])
    execution, match_res = execute_order(state, order_req, bar=exec_bar, prev_close=prev_close)
    status = str(match_res.get("status") or "REJECTED")

    dec_rec = store.append_decision(uid, {
        "order_id": execution["order_id"] if execution else oid,
        "ts": ts_str,
        "trade_date": cur_date,
        "action": side,
        "ts_code": ts_code,
        "logic_tag": order_req["logic_tag"],
        "mood_tag": order_req["mood_tag"],
        "stop_loss_1r": raw_sl,
        "note": str(payload.get("note") or payload.get("override_reason") or ""),
        "discipline_flags": list(disc["flag_codes"]),
        "env_snapshot": {
            "regime": env_snap.get("regime"),
            "sentiment": env_snap.get("sentiment"),
            "gate_status": env_snap.get("gate_status"),
        },
    })
    pending_rec = None
    if execution is not None:
        store.append_execution(uid, execution)
    elif status == "PENDING":
        pending_rec = {
            "order_id": oid,
            "ts_code": ts_code,
            "name": order_req["name"],
            "side": side,
            "qty": qty,
            "filled_qty": 0,
            "price": round_price(float(raw_price or raw_last), ts_code),
            "order_type": otype,
            "trade_date": cur_date,
            "created_at": ts_str,
            "status": "PENDING",
            "tif": "GTC" if parse_hhmm(cur_time) >= 1500 else "DAY",
            "logic_tag": order_req["logic_tag"],
            "mood_tag": order_req["mood_tag"],
            "stop_loss_1r": raw_sl,
            "note": str(payload.get("note") or ""),
        }
        state.setdefault("pending_orders", []).append(pending_rec)
        _sync_dojo_frozen(state)

    eq = compute_equity(state, {ts_code: raw_last} if raw_last > 0 else None)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    state.setdefault("equity_curve", []).append({
        "date": cur_date,
        "time": cur_time,
        "equity": eq["equity"],
        "cash": eq["cash"],
        "market_value": eq["market_value"],
        "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
    })
    store.save_universe(state)

    return {
        "ok": status in ("FILLED", "PARTIAL", "PENDING"),
        "needs_confirm": False,
        "status": status,
        "match": match_res,
        "execution": execution,
        "order": pending_rec or execution,
        "decision": dec_rec,
        "discipline": disc,
        "session": build_dojo_view(state, store, md),
    }


def _diagnose_quadrant_and_grade(
    *,
    scenario: str,
    user_ret: float,
    bh_ret: float | None,
    ma5_ret: float | None,
    summary: dict[str, Any],
    round_trips: list[dict[str, Any]],
    pass_count: int,
) -> tuple[str, str, str, float]:
    """返回 (grade S/A/B/C/D, quadrant_label, diagnosis_text, numeric_score)。"""
    disc = summary.get("discipline_breakdown") or {}
    viol_cnt = int((disc.get("violation") or {}).get("count") or 0)
    trade_cnt = int(summary.get("exec_count") or 0)

    if scenario == "high_fade" and trade_cnt == 0 and (bh_ret is not None and bh_ret < -2.0):
        saved = round(-bh_ret, 2)
        score = min(98.0, 82.0 + saved * 1.2 + min(8.0, pass_count * 2.0))
        grade = "S" if score >= 90 else "A"
        return (
            grade,
            "空仓避险大师",
            f"高位退潮期全程管住手（PASS {pass_count} 次），完美躲过 {bh_ret:.2f}% 下跌，空仓就是顶级 Alpha！",
            round(score, 1),
        )

    score = 68.0
    if bh_ret is not None:
        score += max(-20.0, min(25.0, (user_ret - bh_ret) * 1.5))
    if ma5_ret is not None:
        score += max(-12.0, min(15.0, (user_ret - ma5_ret) * 1.0))
    score += max(-15.0, min(15.0, user_ret * 1.1))
    score -= viol_cnt * 12.0
    if viol_cnt == 0 and trade_cnt > 0:
        score += 5.0
    score = max(10.0, min(100.0, score))

    grade = "S" if score >= 88 else ("A" if score >= 76 else ("B" if score >= 64 else ("C" if score >= 50 else "D")))

    avg_mae = summary.get("avg_mae_pct")
    avg_mfe = summary.get("avg_mfe_pct")
    cap = summary.get("avg_capture_ratio")
    sold_early = int(summary.get("sold_too_early_count") or 0)

    if trade_cnt == 0:
        if bh_ret is not None and bh_ret <= 0:
            return grade, "空仓避险", f"全程空仓避开了 {bh_ret:.2f}% 跌幅，纪律克制。", round(score, 1)
        return grade, "观望踏空", f"本轮全程未出手，错过了标的 {bh_ret or 0.0:+.2f}% 走势。", round(score, 1)

    if sold_early > 0 or (cap is not None and cap < 0.45 and (avg_mfe or 0) > 4.0):
        quad = "拿不住卖飞"
        diag = f"买点尚可（平均 MFE {avg_mfe or 0:.2f}%），但利润捕获率偏低（卖飞 {sold_early} 笔），需用 MA5/结构追踪替代拍脑袋止盈。"
    elif avg_mae is not None and avg_mae <= -5.0 and user_ret >= 0:
        quad = "扛单硬熬"
        diag = f"虽最终获利 {user_ret:+.2f}%，但盘中最大浮亏达 {avg_mae:.2f}%，依赖扛单回本风险极高。"
    elif avg_mae is not None and avg_mae <= -4.0 and user_ret < 0:
        quad = "逆势被套"
        diag = f"进场即承受 {avg_mae:.2f}% 不利偏移且止损滞后，合计收益 {user_ret:+.2f}%，建议严守 1R 事前止损。"
    else:
        quad = "精准狙击"
        diag = f"节奏清晰、回撤受控，本轮收益 {user_ret:+.2f}%（违纪 {viol_cnt} 笔），继续固化买点与退出纪律。"
    return grade, quad, diag, round(score, 1)


@_locked_dojo_uid
def reveal_session(
    uid: str,
    store: SimStore,
    md: SimMarketData,
    *,
    allocations: dict[str, float] | None = None,
) -> dict[str, Any]:
    """揭晓时刻：撕开真实标的/日期/板块、提取历史日复盘、四维基准对比与 S/A/B/C/D 诊断。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    if dojo.get("multi_stock"):
        if not dojo.get("stepped"):
            step_session(uid, store, md, step="5d", allocations=allocations)
            state = store.get_universe(uid) or state
            dojo = state["meta"]["dojo"]
        cands = list(dojo.get("candidates") or [])
        ranked = sorted(cands, key=lambda x: float(x.get("forward_5d_pct") or 0.0), reverse=True)
        dragon = ranked[0] if ranked else None
        avg_ret = round(sum(float(c.get("forward_5d_pct") or 0.0) for c in cands) / max(1, len(cands)), 2)
        eq = compute_equity(state)
        init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
        user_ret = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
        alloc = dojo.get("allocations") or {}
        picked_dragon = bool(
            dragon and (
                float(alloc.get(dragon["candidate_id"]) or 0.0) > 0
                or float(alloc.get(dragon["alias"]) or 0.0) > 0
            )
        )
        alpha = round(user_ret - avg_ret, 2)
        score = 65.0 + alpha * 2.5 + (15.0 if picked_dragon else 0.0)
        score = max(15.0, min(100.0, score))
        grade = "S" if score >= 88 else ("A" if score >= 76 else ("B" if score >= 62 else ("C" if score >= 48 else "D")))
        rev_doc = md.get_daily_review(str(dojo.get("start_date") or ""))
        report = {
            "multi_stock": True,
            "grade": grade,
            "score": round(score, 1),
            "quadrant": "真龙卡位王" if picked_dragon else ("板块共振" if alpha >= 0 else "误选跟风"),
            "diagnosis": (
                f"组合 5 日收益 {user_ret:+.2f}% vs 板块等权均值 {avg_ret:+.2f}%（超额 {alpha:+.2f}%）。"
                + (
                    f"成功命中真龙 {dragon['name']}({dragon['ts_code']}) +{dragon['forward_5d_pct']:.2f}%！"
                    if (picked_dragon and dragon)
                    else (f"真龙实为 {dragon['name']}({dragon['ts_code']}) {dragon['forward_5d_pct']:+.2f}%。" if dragon else "")
                )
            ),
            "sector_code": dojo.get("sector_code") or "",
            "sector_name": dojo.get("sector_name") or "",
            "start_date": dojo.get("start_date") or "",
            "benchmarks": {
                "user_return_pct": user_ret,
                "sector_equal_weight_pct": avg_ret,
                "dragon_return_pct": float(dragon["forward_5d_pct"]) if dragon else None,
                "alpha_vs_sector_pct": alpha,
            },
            "ranking": [
                {
                    "rank": idx + 1,
                    "candidate_id": c["candidate_id"],
                    "alias": c["alias"],
                    "ts_code": c["ts_code"],
                    "name": c["name"],
                    "forward_5d_pct": c["forward_5d_pct"],
                    "user_weight": float(alloc.get(c["candidate_id"]) or alloc.get(c["alias"]) or 0.0),
                    "is_dragon": idx == 0,
                }
                for idx, c in enumerate(ranked)
            ],
            "daily_review": {
                "found": bool(rev_doc.get("found")),
                "trade_date": rev_doc.get("trade_date") or "",
                "excerpt": str(rev_doc.get("content") or "")[:1200],
            },
        }
        dojo["revealed"] = True
        dojo["reveal_report"] = report
        store.save_universe(state)
        return {"reveal": report, "session": build_dojo_view(state, store, md, include_post_reveal=True)}

    ts_code = str(dojo["ts_code"])
    start_date = str(dojo["start_date"])
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or start_date)
    cur_time = str(state.get("sim_time") or "15:00:00")

    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=240, adjust="qfq_at_asof", session_id=uid)
    last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)
    if last_raw > 0:
        pos = (state.get("positions") or {}).get(ts_code)
        if isinstance(pos, dict):
            sync_position_fields(pos, cur_date, mark_price=last_raw, state=state)

    execs, decs = _active_dojo_execs_decs(state, store)

    def _price_series(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
        bars_all = md.get_daily_bars(code, e8, limit=260, adjust="raw", session_id=uid)
        return [b for b in bars_all if b["trade_date"] >= norm_date8(s8)]

    round_trips = _analytics.build_round_trips(execs, decs, price_series_fn=_price_series)
    bench_bars = _price_series(ts_code, start_date, cur_date)
    summary = _analytics.compute_summary(state, execs, decs, round_trips, benchmark_bars=bench_bars)
    user_ret = float(summary.get("total_return_pct") or 0.0)
    bench = summary.get("benchmarks") or {}
    bh_ret = bench.get("buy_and_hold_pct")
    ma5_ret = bench.get("ma5_stop_pct")
    orig_pnl = dojo.get("mistake_orig_pnl_pct")

    grade, quad, diag, num_score = _diagnose_quadrant_and_grade(
        scenario=str(dojo.get("scenario") or ""),
        user_ret=user_ret,
        bh_ret=bh_ret,
        ma5_ret=ma5_ret,
        summary=summary,
        round_trips=round_trips,
        pass_count=int(dojo.get("pass_count") or 0),
    )

    rev_doc = md.get_daily_review(cur_date)
    if not rev_doc.get("found"):
        rev_doc = md.get_daily_review(start_date)

    retest_updated = None
    if dojo.get("mistake_id"):
        retest_updated = store.record_retest_result(str(dojo["mistake_id"]), user_ret)

    t_cost = _compute_t_cost_metrics(state, dojo, last_raw, scale=1.0, blind_active=False)
    postmortem_md = _analytics.generate_postmortem_markdown(state, summary, round_trips)
    report = {
        "multi_stock": False,
        "ts_code": ts_code,
        "name": dojo.get("real_name") or md.get_stock_name(ts_code) or ts_code,
        "sector_code": dojo.get("sector_code") or "",
        "sector_name": dojo.get("sector_name") or "",
        "start_date": start_date,
        "current_date": cur_date,
        "grade": grade,
        "score": num_score,
        "quadrant": quad,
        "diagnosis": diag,
        "benchmarks": {
            "user_return_pct": user_ret,
            "buy_and_hold_pct": bh_ret,
            "ma5_stop_pct": ma5_ret,
            "mistake_orig_pnl_pct": orig_pnl,
            "alpha_vs_bh_pct": round(user_ret - float(bh_ret), 2) if bh_ret is not None else None,
            "alpha_vs_ma5_pct": round(user_ret - float(ma5_ret), 2) if ma5_ret is not None else None,
            "alpha_vs_orig_pct": round(user_ret - float(orig_pnl), 2) if orig_pnl is not None else None,
        },
        "t_cost": t_cost,
        "summary": summary,
        "round_trips": round_trips,
        "daily_review": {
            "found": bool(rev_doc.get("found")),
            "trade_date": rev_doc.get("trade_date") or "",
            "filename": rev_doc.get("filename") or "",
            "excerpt": str(rev_doc.get("content") or "")[:1200],
        },
        "retest_mistake": retest_updated,
        "postmortem_markdown": postmortem_md,
    }
    dojo["revealed"] = True
    dojo["reveal_report"] = report
    store.save_universe(state)
    return {
        "reveal": report,
        "session": build_dojo_view(state, store, md, include_post_reveal=True),
    }
