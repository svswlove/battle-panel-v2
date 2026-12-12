# -*- coding: utf-8 -*-
"""app/plugins/sim/dojo.py · 模式二：K 线训练道场引擎（7 大场景 + 严格双盲 + 揭晓时刻）。

所有行情与历史环境严格走 SimMarketData / PluginContext 受控通道；
账本落盘严格走 SimStore 封装（零直写文件、零直连库、零外网）。
"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import hashlib
import random
from typing import Any

from app.plugins.sim import analytics as _analytics
from app.plugins.sim.market_data import SimMarketData, date8_to_iso, norm_date8, parse_hhmm
from app.plugins.sim.matching import (
    audit_discipline,
    calc_limit_prices,
    compute_available_qty,
    compute_equity,
    execute_order,
    normalize_ts_code,
    roll_to_date,
    round_price,
    sync_position_fields,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str

__all__ = [
    "DOJO_SCENARIOS",
    "build_dojo_view",
    "list_scenarios",
    "place_dojo_order",
    "reveal_session",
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
        "default_days": 20,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "mainline_divergence",
        "name": "主线分歧",
        "badge": "龙头承接",
        "difficulty": "进阶",
        "summary": "强势主线板块加速后的首次大分歧窗口，检验弱转强识别与仓位节奏。",
        "default_days": 20,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "trend_hold",
        "name": "主升格局",
        "badge": "防卖飞",
        "difficulty": "进阶",
        "summary": "趋势主升段震荡洗盘训练，克服盈利焦虑、用 MA5/结构止盈提升 MFE 捕获率。",
        "default_days": 25,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "high_fade",
        "name": "高位退潮逃生",
        "badge": "空仓大师",
        "difficulty": "地狱",
        "summary": "高位加速后遇退潮拐点；学会 PASS 空仓观望或果断止损，本场空仓避险可拿 S/A 高分！",
        "default_days": 15,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "mistake_retest",
        "name": "错题本匿名重考",
        "badge": "精准纠偏",
        "difficulty": "定制",
        "summary": "从个人错题本抽取真实亏损股并彻底双盲脱敏，和当年的自己正面复考对决！",
        "default_days": 20,
        "multi_stock": False,
        "supports_intraday": True,
    },
    {
        "id": "random_blind",
        "name": "随机双盲",
        "badge": "全周期实战",
        "difficulty": "通用",
        "summary": "从本地 2 年分钟库随机抽取高流动性标的与交易窗口，纯盘面与环境盲考。",
        "default_days": 20,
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
        "multi_stock": True,
        "supports_intraday": False,
    },
)

_SCENARIO_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in DOJO_SCENARIOS}
_WARMUP_BARS = 50
_POST_REVEAL_BARS = 15
_SYNTH_BASE_DATE = _dt.date(2020, 1, 1)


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
    """将相对交易日序号映射为无泄露虚拟日期字符串（供图表库 X 轴渲染）。"""
    return (_SYNTH_BASE_DATE + _dt.timedelta(days=max(0, int(day_idx)))).strftime("%Y-%m-%d")


def _avail_5m_codes(md: SimMarketData) -> set[str]:
    pdir = md._get_parquet_dir("tdx_5m")  # noqa: SLF001 - 同插件只读路径复用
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


def _get_forward_dates(md: SimMarketData, ts_code: str, start_date: str, max_days: int) -> list[str]:
    conn = _open_db(md, "track_pool.db")
    if conn is None:
        return []
    code = normalize_ts_code(ts_code)
    s8 = norm_date8(start_date)
    try:
        with contextlib.closing(conn):
            rows = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? AND trade_date >= ? "
                "ORDER BY trade_date ASC LIMIT ?",
                (code, s8, max(1, int(max_days))),
            ).fetchall()
            return [norm_date8(r[0]) for r in rows if norm_date8(r[0])]
    except Exception:  # noqa: BLE001
        return []


def _get_stock_kline_window(
    md: SimMarketData,
    ts_code: str,
    start_date: str,
    *,
    warmup: int = _WARMUP_BARS,
    forward: int = 35,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (<= start_date 历史日线, > start_date 未来日线)，均为未复权原始价。"""
    code = normalize_ts_code(ts_code)
    s8 = norm_date8(start_date)
    hist = md.get_daily_bars(code, s8, limit=warmup, adjust="raw", strict_before=False)
    conn = _open_db(md, "track_pool.db")
    fut: list[dict[str, Any]] = []
    if conn is not None:
        try:
            with contextlib.closing(conn):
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
    return hist, fut


def _candidate_stocks_on_date(
    md: SimMarketData,
    date8: str,
    *,
    sector_code: str | None = None,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """毫秒级从 amv_board.db::stock_top 按日期/板块取活跃候选股。"""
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
    # 兜底：小测试库无 stock_top 时直接从 track_pool.db::kline 枚举少量不同标的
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

    # 留出尾部未来窗口
    usable = all_dates[:-min_forward] if len(all_dates) > min_forward + 2 else all_dates[:-1] if len(all_dates) > 1 else all_dates
    if len(usable) > 25:
        usable = usable[15:]
    usable_set = set(usable)
    candidates: list[tuple[str, str, str]] = []

    if scenario in ("ice_rebound", "high_fade"):
        conn = _open_db(md, "track_pool.db")
        if conn is not None:
            try:
                with contextlib.closing(conn):
                    if scenario == "ice_rebound":
                        rows = conn.execute(
                            "SELECT trade_date FROM sentiment "
                            "WHERE stage IN ('冰点', '退潮', '分歧') OR zt_total <= 38 OR dt_total >= 15 "
                            "ORDER BY trade_date DESC LIMIT 120"
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT trade_date FROM sentiment "
                            "WHERE stage IN ('高潮', '退潮', '加速') OR zt_total >= 80 "
                            "ORDER BY trade_date DESC LIMIT 120"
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
                    # 注意：amv_board.db::sector_daily 的 d1/d5/d20 为全市场 AMV 占比变化（典型量级 0.001~0.015），
                    # 优先选 L2 细分行业板块（避开 沪股通/融资融券 等超大宽基概念）确保同屏 4~6 只真板块成分股。
                    if scenario == "mainline_seat":
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d1 > 0 ORDER BY d1 DESC LIMIT 240",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    elif scenario == "mainline_divergence":
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d5 > 0 ORDER BY d5 DESC LIMIT 240",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT date, code, name FROM sector_daily "
                            "WHERE date >= ? AND date <= ? AND level = 'L2' "
                            "AND rank <= 20 AND d20 > 0 ORDER BY d20 DESC LIMIT 240",
                            (lo_iso, hi_iso),
                        ).fetchall()
                    for dt_iso, scode, sname in rows:
                        d8 = norm_date8(dt_iso)
                        if d8 in usable_set:
                            candidates.append((d8, str(scode or ""), str(sname or "")))
            except Exception:  # noqa: BLE001
                pass

    if not candidates:
        sampled = list(usable)
        rng.shuffle(sampled)
        candidates = [(d, "", "") for d in sampled[:40]]
    else:
        rng.shuffle(candidates)
    return candidates


def _matches_scenario_pattern(scenario: str, hist: list[dict[str, Any]], fut: list[dict[str, Any]]) -> bool:
    """轻量盘面特征校验（在数据稀缺的测试夹具中自动放宽，保障毫秒抽题）。"""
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


def _sample_single_stock_case(
    md: SimMarketData,
    store: SimStore,
    scenario: str,
    rng: random.Random,
    *,
    mistake_id: str | None = None,
    target_days: int = 20,
) -> dict[str, Any]:
    """为单票道场抽题：返回 {ts_code, name, sector_code, sector_name, start_date, dates, ...}。"""
    # 1. 错题本重考优先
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
            hist, fut = _get_stock_kline_window(md, code, d8, warmup=_WARMUP_BARS, forward=target_days + _POST_REVEAL_BARS)
            if hist:
                actual_start = hist[-1]["trade_date"]
                fut_dates = [b["trade_date"] for b in fut]
                run_dates = [actual_start] + fut_dates[: max(1, target_days - 1)]
                return {
                    "ts_code": code,
                    "name": str(picked.get("name") or md.get_stock_name(code) or code),
                    "sector_code": "",
                    "sector_name": "",
                    "start_date": actual_start,
                    "run_dates": run_dates,
                    "all_future_dates": fut_dates,
                    "anchor_raw_close": float(hist[-1]["raw_close"]),
                    "mistake_id": str(picked.get("id") or ""),
                    "mistake_orig_pnl_pct": float(picked.get("pnl_pct") or 0.0),
                    "mistake_tags": list(picked.get("mistake_tags") or []),
                    "fallback_note": "",
                }
        # 错题本为空或数据缺口：降级为高位/随机盲考并明示
        fallback = _sample_single_stock_case(md, store, "random_blind", rng, target_days=target_days)
        fallback["fallback_note"] = "错题本暂无可重考记录，已自动切换为随机双盲题"
        return fallback

    codes_5m = _avail_5m_codes(md)
    date_cands = _pick_dates_for_scenario(md, scenario, rng, min_forward=min(10, max(2, target_days // 2)))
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
                md, code, d8, warmup=_WARMUP_BARS, forward=target_days + _POST_REVEAL_BARS
            )
            if not hist or not fut:
                continue
            actual_start = hist[-1]["trade_date"]
            fut_dates = [b["trade_date"] for b in fut]
            run_dates = [actual_start] + fut_dates[: max(1, target_days - 1)]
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
                "mistake_id": "",
                "mistake_orig_pnl_pct": None,
                "mistake_tags": [],
                "fallback_note": "",
            }
            if best_fallback is None:
                best_fallback = case
            if _matches_scenario_pattern(scenario, hist, fut):
                return case

    if best_fallback is not None:
        return best_fallback
    raise ValueError(f"当前本地历史库暂无满足场景 {scenario!r} 的可用 K 线样本")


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
    raise ValueError("当前本地历史库暂无满足主线多票卡位训练的板块候选样本")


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

    # 880008 归一化至首点 100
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


def _advance_intraday_time(cur_time: str, step: str | None = None, minutes: int | None = None, target_time: str | None = None) -> tuple[str, bool]:
    """盘中时间步进，返回 (new_time_hms, reached_close)。"""
    cur_hm = parse_hhmm(cur_time)
    if target_time:
        tgt = parse_hhmm(target_time)
        tgt = max(925, min(1500, tgt))
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    s = str(step or "").strip().lower()
    if s == "close":
        return "15:00:00", True
    delta = minutes
    if delta is None:
        if s.endswith("m") and s[:-1].lstrip("+").isdigit():
            delta = int(s[:-1].lstrip("+"))
        else:
            delta = 15
    delta = max(1, int(delta))
    # 映射到连续交易分钟 [0..240]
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


def start_session(
    store: SimStore,
    md: SimMarketData,
    *,
    scenario: str = "random_blind",
    blind: bool = True,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    mistake_id: str | None = None,
    seed: int | None = None,
    target_days: int | None = None,
) -> dict[str, Any]:
    """启动一局新的 K 线道场训练会话。"""
    sc = str(scenario or "random_blind").strip()
    if sc not in _SCENARIO_MAP:
        raise ValueError(f"不支持的道场场景: {sc!r}（可选 {list(_SCENARIO_MAP)}）")
    spec = _SCENARIO_MAP[sc]
    rng = random.Random(seed)
    days_n = int(target_days or spec["default_days"])

    if sc == "mainline_seat":
        pack = _sample_mainline_seat_case(md, rng, forward_days=max(2, min(10, days_n)))
        dojo_meta: dict[str, Any] = {
            "scenario": sc,
            "scenario_name": spec["name"],
            "multi_stock": True,
            "blind": bool(blind),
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
        }
        state = store.create_universe(
            name=f"道场·{spec['name']}",
            mode="dojo_run",
            initial_cash=initial_cash,
            trade_date=pack["start_date"],
            sim_time="15:00:00",
            meta={"dojo": dojo_meta},
        )
        return build_dojo_view(state, store, md)

    case = _sample_single_stock_case(
        md, store, sc, rng, mistake_id=mistake_id, target_days=max(5, min(60, days_n))
    )
    alias_code = _make_alias(rng)
    anchor = float(case["anchor_raw_close"])
    scale_factor = 100.0 / anchor if anchor > 0 else 1.0
    dojo_meta = {
        "scenario": sc,
        "scenario_name": spec["name"],
        "multi_stock": False,
        "blind": bool(blind),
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
    }
    state = store.create_universe(
        name=f"道场·{spec['name']}·{alias_code if blind else case['name']}",
        mode="dojo_run",
        initial_cash=initial_cash,
        trade_date=case["start_date"],
        sim_time="15:00:00",
        meta={"dojo": dojo_meta},
    )
    return build_dojo_view(state, store, md)


def _scale_px(raw: float | None, scale: float, blind_active: bool) -> float | None:
    if raw is None:
        return None
    return round(float(raw) * scale, 2) if blind_active else round(float(raw), 3)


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
    execs = store.load_executions(uid)
    decs = store.load_decisions(uid)

    # ---- 分支 A：主线多票卡位训练 ----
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
            "reveal_report": dojo.get("reveal_report") if revealed else None,
        }
        if revealed:
            out["real_info"] = {
                "start_date": dojo.get("start_date"),
                "sector_code": dojo.get("sector_code"),
                "sector_name": dojo.get("sector_name"),
            }
        return out

    # ---- 分支 B：单票道场 ----
    ts_code = str(dojo.get("ts_code") or "")
    alias_code = str(dojo.get("alias_code") or "代号-X000")
    scale = float(dojo.get("scale_factor") or 1.0)
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or "")
    cur_time = str(state.get("sim_time") or "15:00:00")

    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=120, adjust="qfq_at_asof")
    raw_bars = list(pack.get("bars") or [])
    last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)

    # 构造展示 K 线（双盲态归一化 + 虚拟时间轴；揭晓后真实价 + 真实日期）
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

    # 盘中分时小图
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

    # 持仓与账本视图
    mark_map = {ts_code: last_raw} if last_raw > 0 else {}
    eq = compute_equity(state, mark_map)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0

    pos_raw = (state.get("positions") or {}).get(ts_code)
    pos_view = None
    if isinstance(pos_raw, dict) and int(pos_raw.get("qty") or 0) > 0:
        qty = int(pos_raw["qty"])
        avail = compute_available_qty(pos_raw, cur_date, ts_code)
        avg_cost = float(pos_raw.get("avg_cost") or 0.0)
        pnl_amt = round((last_raw - avg_cost) * qty, 2) if last_raw > 0 else 0.0
        pnl_pct = round((last_raw / avg_cost - 1.0) * 100.0, 2) if avg_cost > 0 and last_raw > 0 else 0.0
        pos_view = {
            "code": alias_code if blind_active else ts_code,
            "name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
            "qty": qty,
            "available_qty": avail,
            "t1_locked_qty": max(0, qty - avail),
            "avg_cost": _scale_px(avg_cost, scale, blind_active),
            "last_price": _scale_px(last_raw, scale, blind_active),
            "stop_loss_1r": _scale_px(pos_raw.get("stop_loss_1r"), scale, blind_active),
            "market_value": round(qty * last_raw, 2),
            "pnl": pnl_amt,
            "pnl_pct": pnl_pct,
        }

    # 买卖标记（脱敏）
    markers: list[dict[str, Any]] = []
    execs_view: list[dict[str, Any]] = []
    for ex in execs:
        d8 = str(ex.get("trade_date") or "")
        didx = date_to_day_idx.get(d8, len(disp_bars))
        t_axis = _synth_day_str(max(0, didx - 1)) if blind_active else date8_to_iso(d8)
        px_disp = _scale_px(ex.get("price"), scale, blind_active)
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

    prev_c_raw = pack.get("prev_close")
    day_chg_pct = (
        round((last_raw / float(prev_c_raw) - 1.0) * 100.0, 2)
        if prev_c_raw and float(prev_c_raw) > 0 and last_raw > 0
        else 0.0
    )

    view: dict[str, Any] = {
        "uid": uid,
        "mode": "dojo_run",
        "scenario": dojo.get("scenario"),
        "scenario_name": dojo.get("scenario_name"),
        "multi_stock": False,
        "blind": blind,
        "revealed": revealed,
        "display_code": alias_code if blind_active else ts_code,
        "display_name": alias_code if blind_active else (dojo.get("real_name") or ts_code),
        "day_index": int(dojo.get("day_index") or 0) + 1,
        "total_days": int(dojo.get("total_days") or 1),
        "sim_time": cur_time,
        "can_step": (int(dojo.get("day_index") or 0) + 1) < int(dojo.get("total_days") or 1) or parse_hhmm(cur_time) < 1500,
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
        "executions": execs_view,
        "pass_count": int(dojo.get("pass_count") or 0),
        "decision_count": len(decs),
        "env_hud": env_hud,
        "account": {
            "initial_cash": round(init_cash, 2),
            "cash": eq["cash"],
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
                post_all = md.get_daily_bars(ts_code, fut_dates[-1], limit=len(fut_dates) + 5, adjust="qfq_at_asof")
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
    """道场步进：支持盘中 5m/15m/30m/close 与日级 1d/5d，及 PASS 空仓记账。"""
    state = store.get_universe(uid)
    if state is None:
        raise KeyError(f"道场宇宙不存在: {uid}")
    dojo = (state.get("meta") or {}).get("dojo")
    if not isinstance(dojo, dict):
        raise ValueError(f"宇宙 {uid} 不是道场训练会话")

    events: list[dict[str, Any]] = []

    # ---- 主线多票卡位训练快进 5 日 ----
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

    # ---- 单票道场步进 ----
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
        or step_s in ("5m", "15m", "30m", "close")
        or (step_s.endswith("m") and step_s[:-1].lstrip("+").isdigit())
    )

    if is_intraday:
        # 若当前已在 15:00，先推进到下一交易日 09:30 再盘中步进
        if parse_hhmm(cur_time) >= 1500:
            if cur_idx + 1 >= len(run_dates):
                store.save_universe(state)
                events.append({"type": "end_of_session", "detail": "已到本场最后一根 K 线，可揭晓复盘"})
                return {"session": build_dojo_view(state, store, md), "events": events}
            nxt_d8 = run_dates[cur_idx + 1]
            cas = md.get_corp_actions([ts_code], cur_date, nxt_d8)
            roll_res = roll_to_date(state, nxt_d8, corp_actions=cas)
            cur_idx += 1
            cur_date = nxt_d8
            cur_time = "09:30:00"
            state["sim_time"] = cur_time
            dojo["day_index"] = cur_idx
            dojo["current_date"] = cur_date
            if roll_res.get("corp_actions_applied"):
                events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})

        new_time, _ = _advance_intraday_time(cur_time, step=step_s, minutes=minutes, target_time=target_time)
        state["sim_time"] = new_time
        pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, new_time, limit=5, adjust="qfq_at_asof")
        last_raw = float(pack.get("last_price") or 0.0)
        if last_raw > 0:
            pos = (state.get("positions") or {}).get(ts_code)
            if isinstance(pos, dict):
                sync_position_fields(pos, cur_date, mark_price=last_raw)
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
        cas = md.get_corp_actions([ts_code], cur_date, nxt_d8)
        bars_nxt = md.get_daily_bars(ts_code, nxt_d8, limit=1, adjust="raw")
        mark = {ts_code: float(bars_nxt[-1]["raw_close"])} if bars_nxt else None
        roll_res = roll_to_date(state, nxt_d8, corp_actions=cas, mark_prices=mark)
        state["sim_time"] = "15:00:00"
        cur_idx += 1
        cur_date = nxt_d8
        dojo["day_index"] = cur_idx
        dojo["current_date"] = cur_date
        if roll_res.get("corp_actions_applied"):
            events.append({"type": "corp_action", "items": roll_res["corp_actions_applied"]})

    store.save_universe(state)
    return {"session": build_dojo_view(state, store, md), "events": events}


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

    # 主线多票卡位训练：记录候选仓位分配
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

    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=5, adjust="raw")
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    if not isinstance(today_bar, dict):
        raise ValueError("当前时间点暂无可用行情 K 线")
    raw_last = float(today_bar.get("raw_close") or today_bar.get("close") or 0.0)
    prev_close = pack.get("prev_close")

    side = str(payload.get("side") or "BUY").upper()
    otype = str(payload.get("order_type") or "market").lower()

    # 将双盲展示价逆映射回真实原始价
    raw_price: float | None = None
    if payload.get("price") is not None and float(payload["price"]) > 0:
        p_in = float(payload["price"])
        raw_price = round_price(p_in / scale, ts_code) if blind_active and scale > 0 else round_price(p_in, ts_code)
    raw_sl: float | None = None
    if payload.get("stop_loss_1r") is not None and float(payload["stop_loss_1r"]) > 0:
        sl_in = float(payload["stop_loss_1r"])
        raw_sl = round_price(sl_in / scale, ts_code) if blind_active and scale > 0 else round_price(sl_in, ts_code)

    # 支持按仓位比例快捷下单（如 0.25 / 0.5 / 1.0）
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
            avail_q = compute_available_qty(pos, cur_date, ts_code)
            if frac >= 0.99:
                qty = avail_q
            else:
                qty = max(100, int((avail_q * frac) // 100) * 100) if avail_q >= 100 else avail_q
                qty = min(qty, avail_q)

    order_req: dict[str, Any] = {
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
    bar_for_audit = dict(today_bar)
    bar_for_audit["prev_close"] = prev_close
    disc = audit_discipline(order_req, state, env_snap, quote_or_bar=bar_for_audit)
    if disc["requires_cooldown"] and not bool(payload.get("force_override", False)):
        return {
            "ok": False,
            "needs_confirm": True,
            "discipline": disc,
            "session": build_dojo_view(state, store, md),
        }

    order_req["discipline_flags"] = list(disc["flag_codes"])
    execution, match_res = execute_order(state, order_req, bar=today_bar, prev_close=prev_close)

    dec_rec = store.append_decision(uid, {
        "order_id": execution["order_id"] if execution else "",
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
    if execution is not None:
        store.append_execution(uid, execution)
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
        "ok": match_res["status"] in ("FILLED", "PARTIAL"),
        "status": match_res["status"],
        "match": match_res,
        "execution": execution,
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

    # 高位退潮逃生空仓奖励机制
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

    # ---- 主线多票卡位揭晓 ----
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
                + (f"成功命中真龙 {dragon['name']}({dragon['ts_code']}) +{dragon['forward_5d_pct']:.2f}%！" if (picked_dragon and dragon)
                   else (f"真龙实为 {dragon['name']}({dragon['ts_code']}) {dragon['forward_5d_pct']:+.2f}%。" if dragon else ""))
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

    # ---- 单票道场揭晓 ----
    ts_code = str(dojo["ts_code"])
    start_date = str(dojo["start_date"])
    cur_date = str(state.get("trade_date") or dojo.get("current_date") or start_date)
    cur_time = str(state.get("sim_time") or "15:00:00")

    pack = md.get_bars_with_intraday_synthesis(ts_code, cur_date, cur_time, limit=120, adjust="qfq_at_asof")
    last_raw = float(pack.get("last_price") or dojo.get("anchor_raw_close") or 0.0)
    if last_raw > 0:
        pos = (state.get("positions") or {}).get(ts_code)
        if isinstance(pos, dict):
            sync_position_fields(pos, cur_date, mark_price=last_raw)

    execs = store.load_executions(uid)
    decs = store.load_decisions(uid)

    def _price_series(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
        bars_all = md.get_daily_bars(code, e8, limit=90, adjust="raw")
        return [b for b in bars_all if b["trade_date"] >= norm_date8(s8)]

    round_trips = _analytics.build_round_trips(execs, decs, price_series_fn=_price_series)

    # 训练窗口内标的行情作为基准（Buy & Hold + 机械 MA5）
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

    # 若属错题本重考，回写重考成绩
    retest_updated = None
    if dojo.get("mistake_id"):
        retest_updated = store.record_retest_result(str(dojo["mistake_id"]), user_ret)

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
