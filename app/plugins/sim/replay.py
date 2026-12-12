# -*- coding: utf-8 -*-
"""app/plugins/sim/replay.py · 模式三：全盘时光机战役引擎 + Core 0.4.0 可插拔钩子提供者。

严守 docs/CONTRACT.md §4.13 契约与双门禁红线：
  - 仅从 app.core.contract / app.core.paths 导入允许符号；
  - 零 sqlite3 直连、零外网请求、零写生产目录；
  - 所有沙箱落盘经 atomic_write_json_file / SimStore 落入 data/panel_v2/sim/universes/<uid>/。
"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import json
import math
import types
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import SimContext, atomic_write_json_file
from app.plugins.sim import analytics as _analytics
from app.plugins.sim.market_data import SimMarketData, date8_to_iso, norm_date8, parse_hhmm
from app.plugins.sim.matching import (
    calc_limit_prices,
    compute_available_qty,
    compute_equity,
    evaluate_cond_orders,
    execute_order,
    match_order,
    normalize_ts_code,
    price_decimals,
    roll_to_date,
    round_price,
    sync_position_fields,
    tick_size,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str

__all__ = [
    "ACTIVE_REPLAY_PLUGINS",
    "DEFAULT_LOCKED_PLUGINS",
    "build_replay_session_payload",
    "get_active_replay",
    "get_windows_and_presets",
    "next_day_campaign",
    "register_sim_hooks",
    "reveal_campaign",
    "save_premarket_note",
    "start_campaign",
    "step_campaign",
    "stop_campaign",
    "update_replay_watchlist",
]

ACTIVE_REPLAY_PLUGINS: tuple[str, ...] = (
    "dashboard",
    "kline",
    "sector",
    "amv",
    "intraday",
    "thermometer",
    "watchlist",
    "review",
    "news",
    "sim",
    "paper",
)
DEFAULT_LOCKED_PLUGINS: list[str] = [
    "concept",
    "valuation",
    "ops",
    "alert",
    "selection",
    "event",
    "daxiao",
]
_TIER_LABELS: dict[str, str] = {
    "full_fidelity": "满血20日",
    "campaign_65d": "65日战役",
    "dojo_2y": "2年道场",
}
_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))


def _read_json_ro(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw) if raw.strip() else None
    except (OSError, ValueError):
        return None


def _open_db(md: SimMarketData, name: str) -> Any | None:
    ctx = getattr(md, "ctx", None)
    fn = getattr(ctx, "db_read", None) if ctx is not None else None
    if not callable(fn):
        return None
    try:
        return fn(name)
    except Exception:  # noqa: BLE001
        return None


def _norm_time_hms(raw: Any, default: str = "08:30:00") -> str:
    s = str(raw or "").strip()
    if not s:
        return default
    hm = parse_hhmm(s)
    hh, mm = max(0, min(23, hm // 100)), max(0, min(59, hm % 100))
    if len(s) >= 8 and s[2] == ":" and s[5] == ":" and s[6:8].isdigit():
        ss = max(0, min(59, int(s[6:8])))
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    return f"{hh:02d}:{mm:02d}:00"


def _to_stream_ts(date8: str, time_hms: str) -> int:
    d8 = norm_date8(date8)
    hms = _norm_time_hms(time_hms, "15:00:00")
    if len(d8) != 8:
        return 0
    try:
        dt = _dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S").replace(tzinfo=_TZ_SH)
        return int(dt.timestamp())
    except ValueError:
        return 0


def _phase_of(time_hms: str, revealed: bool) -> tuple[str, str]:
    if revealed:
        return "revealed", "已揭晓"
    t = _norm_time_hms(time_hms, "08:30:00")
    if t < "09:25:00":
        return "premarket", "盘前晨读"
    if t < "09:30:00":
        return "open_auction", "集合竞价"
    if t < "15:00:00":
        return "intraday", "盘中推演"
    return "closed", "已收盘"


def _classify_date_tier(date8: str, windows: dict[str, Any]) -> tuple[str, str, bool, bool]:
    d8 = norm_date8(date8)
    ff = windows.get("full_fidelity") or {}
    c65 = windows.get("campaign_65d") or {}
    src = windows.get("sources") or {}
    news = src.get("news") or {}
    rev = src.get("daily_review") or {}
    has_news = bool(news.get("available") and news.get("start") and news.get("end") and news["start"] <= d8 <= news["end"])
    has_rev = bool(rev.get("available") and rev.get("start") and rev.get("end") and rev["start"] <= d8 <= rev["end"])
    if ff.get("available") and ff.get("start") <= d8 <= ff.get("end"):
        return "full_fidelity", _TIER_LABELS["full_fidelity"], True, True
    if c65.get("available") and c65.get("start") <= d8 <= c65.get("end"):
        return "campaign_65d", _TIER_LABELS["campaign_65d"], has_news, True
    return "dojo_2y", _TIER_LABELS["dojo_2y"], has_news, has_rev


def _next_trading_date(md: SimMarketData, cur_date8: str) -> str:
    d8 = norm_date8(cur_date8)
    dates = md.list_trading_dates(start_date=d8)
    for d in dates:
        if d > d8:
            return d
    # 兜底：查 track_pool.db::kline 或 sentiment
    conn = _open_db(md, "track_pool.db")
    if conn is not None:
        try:
            with contextlib.closing(conn):
                row = conn.execute(
                    "SELECT MIN(trade_date) FROM sentiment WHERE trade_date > ?", (d8,)
                ).fetchone()
                if row and row[0]:
                    return norm_date8(row[0])
                row2 = conn.execute(
                    "SELECT MIN(trade_date) FROM kline WHERE trade_date > ?", (d8,)
                ).fetchone()
                if row2 and row2[0]:
                    return norm_date8(row2[0])
        except Exception:  # noqa: BLE001
            pass
    return ""


def _build_watchlist_doc_from_codes(codes: list[str], md: SimMarketData) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(codes or []):
        ts = normalize_ts_code(str(raw or ""))
        if not ts or ts in seen:
            continue
        seen.add(ts)
        items.append({
            "kind": "stock",
            "code": ts,
            "name": md.get_stock_name(ts) or ts,
            "added_at": now_str(),
            "order": idx,
            "group": "stock_default",
        })
    return {
        "meta": {
            "schema_version": "1.0.0",
            "document_type": "watchlist",
            "updated_at": now_str(),
            "source": "sim_replay",
        },
        "groups": [
            {"id": "stock_default", "name": "战役自选", "kind": "stock", "order": 0},
            {"id": "sector_default", "name": "板块", "kind": "sector", "order": 100},
        ],
        "items": items,
    }


def _sandbox_watchlist_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "watchlist.json"


def _sandbox_notes_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "ui_notes.json"


# ------------------------------------------------------------ 窗口与预设战役生成


def get_windows_and_presets(md: SimMarketData) -> dict[str, Any]:
    """探测本地三大历史窗口，并从真实历史库自动生成 4~6 个经典预设战役。"""
    windows = md.detect_data_windows()
    ff = windows.get("full_fidelity") or {}
    c65 = windows.get("campaign_65d") or {}
    d2y = windows.get("dojo_2y") or {}

    all_dates = md.list_trading_dates()
    if not all_dates:
        conn = _open_db(md, "track_pool.db")
        if conn is not None:
            try:
                with contextlib.closing(conn):
                    all_dates = [
                        norm_date8(r[0])
                        for r in conn.execute("SELECT DISTINCT trade_date FROM sentiment ORDER BY trade_date ASC").fetchall()
                        if norm_date8(r[0])
                    ]
            except Exception:  # noqa: BLE001
                all_dates = []

    sent_by_date: dict[str, dict[str, Any]] = {}
    conn_tp = _open_db(md, "track_pool.db")
    if conn_tp is not None:
        try:
            with contextlib.closing(conn_tp):
                cur = conn_tp.execute(
                    "SELECT trade_date, stage, zt_total, dt_total, height, up_cnt, down_cnt "
                    "FROM sentiment WHERE ts='close' ORDER BY trade_date DESC LIMIT 200"
                )
                cols = [d[0] for d in (cur.description or [])]
                for row in cur.fetchall():
                    rec = dict(zip(cols, row))
                    d8 = norm_date8(rec.get("trade_date"))
                    if d8:
                        sent_by_date[d8] = rec
        except Exception:  # noqa: BLE001
            pass

    amv_chg: list[tuple[str, float]] = []
    conn_amv = _open_db(md, "amv_board.db")
    if conn_amv is not None:
        try:
            with contextlib.closing(conn_amv):
                rows = conn_amv.execute(
                    "SELECT date, total FROM daily_total ORDER BY date DESC LIMIT 120"
                ).fetchall()
                rows = list(reversed(rows))
                for i in range(1, len(rows)):
                    prev_v = float(rows[i - 1][1] or 0.0)
                    cur_v = float(rows[i][1] or 0.0)
                    if prev_v > 0:
                        amv_chg.append((norm_date8(rows[i][0]), (cur_v / prev_v - 1.0) * 100.0))
        except Exception:  # noqa: BLE001
            pass

    presets: list[dict[str, Any]] = []
    used_dates: set[str] = set()

    def _add_preset(pid: str, title: str, subtitle: str, d8: str, days: int, tags: list[str]) -> None:
        d8 = norm_date8(d8)
        if not d8 or d8 in used_dates:
            return
        tier, tlabel, has_news, has_rev = _classify_date_tier(d8, windows)
        srow = sent_by_date.get(d8) or {}
        used_dates.add(d8)
        presets.append({
            "id": pid,
            "title": title,
            "subtitle": subtitle,
            "start_date": d8,
            "start_date_iso": date8_to_iso(d8),
            "campaign_days": days,
            "data_tier": tier,
            "tier_label": tlabel,
            "tags": tags,
            "sentiment_stage": str(srow.get("stage") or ""),
            "zt_total": srow.get("zt_total"),
            "dt_total": srow.get("dt_total"),
            "has_news": has_news,
            "has_review": has_rev,
        })

    # 1. 满血 20 日窗内：精选最新完整 5 日战役起点 + 情绪高潮/冰点日
    if ff.get("available"):
        ff_dates = [d for d in all_dates if ff["start"] <= d <= ff["end"]]
        if ff_dates:
            idx_recent = max(0, len(ff_dates) - 5)
            _add_preset(
                "ff_recent_5d",
                "满血近端五日战役",
                "全要素 20 日窗口内（含时间戳快讯 + 日复盘 + 1m/5m），沉浸式连续 5 日实战推演。",
                ff_dates[idx_recent],
                min(5, max(1, len(ff_dates) - idx_recent)),
                ["满血20日", "含快讯", "综合实战"],
            )
            ff_sents = [(d, sent_by_date[d]) for d in ff_dates if d in sent_by_date]
            if ff_sents:
                hi_zt = max(ff_sents, key=lambda x: float(x[1].get("zt_total") or 0.0))
                _add_preset(
                    "ff_climax_turn",
                    "近端高潮分歧转折",
                    f"涨停 {int(hi_zt[1].get('zt_total') or 0)} 家高潮窗口切入，考验高位兑现与分歧承接。",
                    hi_zt[0],
                    5,
                    ["满血20日", "高潮分歧"],
                )
                lo_zt = min(ff_sents, key=lambda x: float(x[1].get("zt_total") or 999.0))
                _add_preset(
                    "ff_ice_rebound",
                    "近端冰点情绪修复",
                    f"涨停仅 {int(lo_zt[1].get('zt_total') or 0)} 家低位切入，考验恐慌控仓与次日反核节奏。",
                    lo_zt[0],
                    5,
                    ["满血20日", "冰点反核"],
                )

    # 2. 65 日高保真战役窗：最大 AMV 波动拐点 + 情绪极值日
    scope_lo = c65.get("start") if c65.get("available") else (d2y.get("start") if d2y.get("available") else "")
    scope_hi = c65.get("end") if c65.get("available") else (d2y.get("end") if d2y.get("available") else "")
    if scope_lo and scope_hi:
        scoped_amv = [(d, chg) for d, chg in amv_chg if scope_lo <= d <= scope_hi]
        if scoped_amv:
            big_drop = min(scoped_amv, key=lambda x: x[1])
            _add_preset(
                "c65_amv_shock",
                "活跃市值剧震逃生战",
                f"全市场 AMV 单日异动 {big_drop[1]:+.2f}%，检验三道门风控与次日修复应对。",
                big_drop[0],
                5,
                ["65日战役", "AMV剧震", "风控"],
            )
            big_surge = max(scoped_amv, key=lambda x: x[1])
            _add_preset(
                "c65_amv_surge",
                "主线放量进攻战",
                f"全市场 AMV 单日拉升 {big_surge[1]:+.2f}%，检验主线启动追击与持仓格局。",
                big_surge[0],
                5,
                ["65日战役", "放量进攻"],
            )
        scoped_s = [(d, s) for d, s in sent_by_date.items() if scope_lo <= d <= scope_hi]
        if scoped_s and len(presets) < 6:
            peak_dt = max(scoped_s, key=lambda x: float(x[1].get("dt_total") or 0.0))
            _add_preset(
                "c65_panic_peak",
                "跌停潮退潮防御战",
                f"跌停 {int(peak_dt[1].get('dt_total') or 0)} 家极端退潮窗口，主练空仓克制与冰点抄底。",
                peak_dt[0],
                5,
                ["65日战役", "退潮防御"],
            )

    # 3. 兜底（小测试库至少返回可用交易日预设）
    if not presets and all_dates:
        for i, d8 in enumerate(all_dates[:4]):
            _add_preset(
                f"auto_day_{i + 1}",
                f"历史战役 {date8_to_iso(d8)}",
                "基于本地离线历史行情与环境快照的多日连续推演。",
                d8,
                min(5, max(1, len(all_dates) - i)),
                ["离线回放"],
            )

    return {
        "windows": windows,
        "presets": presets[:6],
        "active_plugins": list(ACTIVE_REPLAY_PLUGINS),
        "locked_plugins": list(DEFAULT_LOCKED_PLUGINS),
    }


# ------------------------------------------------------------ 会话视图装配（100% 对齐 shell_sim.js）


def _mark_prices_for_state(state: dict[str, Any], md: SimMarketData) -> dict[str, float]:
    d8 = str(state.get("trade_date") or "")
    hms = str(state.get("sim_time") or "08:30:00")
    out: dict[str, float] = {}
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        pack = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=5, adjust="raw")
        px = pack.get("last_price")
        if px is not None and float(px) > 0:
            out[code] = float(px)
    return out


def build_replay_session_payload(
    state: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
    *,
    refresh_marks: bool = True,
) -> dict[str, Any]:
    """构造严格对齐 app/web/shell_sim.js 的时光机活跃会话载荷。"""
    uid = str(state["uid"])
    rm = (state.get("meta") or {}).get("replay") or {}
    d8 = norm_date8(state.get("trade_date"))
    hms = _norm_time_hms(state.get("sim_time"), "08:30:00")
    revealed = bool(rm.get("revealed", False))
    phase, phase_label = _phase_of(hms, revealed)
    tier = str(rm.get("data_tier") or "campaign_65d")
    tier_label = str(rm.get("tier_label") or _TIER_LABELS.get(tier, "时光回放"))
    locked = list(rm.get("locked_plugins") or DEFAULT_LOCKED_PLUGINS)

    marks = _mark_prices_for_state(state, md) if refresh_marks else {}
    positions_list: list[dict[str, Any]] = []
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        qty = int(pos["qty"])
        avail = compute_available_qty(pos, d8, code)
        avg_cost = float(pos.get("avg_cost") or 0.0)
        last_p = marks.get(code) or float(pos.get("last_price") or avg_cost)
        mv = round(qty * last_p, 2)
        pnl = round((last_p - avg_cost) * qty, 2)
        pnl_pct = round((last_p / avg_cost - 1.0) * 100.0, 2) if avg_cost > 0 else 0.0
        positions_list.append({
            "ts_code": code,
            "name": pos.get("name") or md.get_stock_name(code) or code,
            "qty": qty,
            "available_qty": avail,
            "avg_cost": round(avg_cost, 3),
            "last_price": round(last_p, 3),
            "market_value": mv,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "stop_loss_1r": pos.get("stop_loss_1r"),
        })

    eq = compute_equity(state, marks if marks else None)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    day_start_eq = float(rm.get("day_start_equity") or init_cash)
    day_pnl_pct = round((eq["equity"] / day_start_eq - 1.0) * 100.0, 2) if day_start_eq > 0 else ret_pct
    pos_cnt = len(positions_list)

    # 战役自选池视图
    wl_codes = list(state.get("watchlist") or [])
    wl_rows: list[dict[str, Any]] = []
    for code in wl_codes:
        ts = normalize_ts_code(str(code))
        if not ts:
            continue
        pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=3, adjust="raw") if refresh_marks else {}
        last_p = pack.get("last_price")
        prev_c = pack.get("prev_close")
        pct = round((float(last_p) / float(prev_c) - 1.0) * 100.0, 2) if (last_p and prev_c and float(prev_c) > 0) else None
        wl_rows.append({
            "code": ts,
            "name": md.get_stock_name(ts) or ts,
            "last": last_p,
            "pct": pct,
        })

    day_index = int(rm.get("day_index") or 1)
    campaign_days = int(rm.get("campaign_days") or 5)
    has_next = bool(_next_trading_date(md, d8))
    can_next = revealed and has_next and day_index < campaign_days

    pm_notes = state.get("premarket_notes") or {}
    today_note = pm_notes.get(d8) if isinstance(pm_notes, dict) else None

    return {
        "session_id": uid,
        "uid": uid,
        "name": str(state.get("name") or uid),
        "mode": "tm_campaign",
        "as_of_date": d8,
        "as_of_date_iso": date8_to_iso(d8),
        "as_of_time": hms,
        "trade_date": d8,
        "sim_time": hms,
        "phase": phase,
        "phase_label": phase_label,
        "reveal": revealed,
        "revealed": revealed,
        "can_next_day": can_next,
        "has_next_trading_day": has_next,
        "data_tier": tier,
        "window_tier": tier,
        "tier_label": tier_label,
        "window_label": tier_label,
        "locked_plugins": locked,
        "news_available": bool(rm.get("news_available", False)),
        "review_available": bool(rm.get("review_available", False)),
        "start_date": str(rm.get("start_date") or d8),
        "day_index": day_index,
        "campaign_days": campaign_days,
        "equity": eq["equity"],
        "nav": eq["equity"],
        "cash": eq["cash"],
        "market_value": eq["market_value"],
        "pnl_pct": ret_pct,
        "return_pct": ret_pct,
        "day_pnl_pct": day_pnl_pct,
        "pos_count": pos_cnt,
        "position_count": pos_cnt,
        "positions": positions_list,
        "account": {
            "initial_cash": round(init_cash, 2),
            "equity": eq["equity"],
            "nav": eq["equity"],
            "cash": eq["cash"],
            "market_value": eq["market_value"],
            "day_pnl_pct": day_pnl_pct,
            "pnl_pct": ret_pct,
            "return_pct": ret_pct,
            "position_count": pos_cnt,
            "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
        },
        "watchlist": wl_rows,
        "watchlist_codes": wl_codes,
        "premarket_note": today_note,
        "breakpoints": list(rm.get("breakpoints") or []),
        "day_history": list(rm.get("day_history") or []),
        "reveal_data": rm.get("reveal_data") if revealed else None,
    }


def _resolve_replay_state(store: SimStore, session_id: str | None = None) -> dict[str, Any] | None:
    if session_id and session_id != "active":
        st = store.get_universe(session_id)
        if st and st.get("mode") == "tm_campaign" and not st.get("archived"):
            return st
        return None
    return store.get_active_universe("replay")


def get_active_replay(store: SimStore, md: SimMarketData, session_id: str | None = None) -> dict[str, Any] | None:
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        return None
    return build_replay_session_payload(st, store, md)


# ------------------------------------------------------------ 四幕剧战役控制流


def start_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    start_date: str,
    campaign_days: int = 5,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    name: str | None = None,
    watchlist: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """第一幕：启动多日全盘时光机战役（默认停在 08:30:00 盘前晨读）。"""
    d8 = norm_date8(start_date)
    if not d8:
        raise ValueError(f"非法起始日期: {start_date!r}（需 YYYYMMDD）")
    windows = md.detect_data_windows()
    tier, tier_label, has_news, has_rev = _classify_date_tier(d8, windows)

    # 初始化战役自选池：优先用户指定，否则取 W_daily 前 5 只活跃股
    wl_codes: list[str] = []
    if isinstance(watchlist, list) and watchlist:
        for raw in watchlist:
            ts = normalize_ts_code(str(raw or ""))
            if ts and ts not in wl_codes:
                wl_codes.append(ts)
    if not wl_codes:
        prev_d8 = md.prev_trading_date(d8)
        conn_amv = _open_db(md, "amv_board.db")
        if conn_amv is not None and prev_d8:
            try:
                with contextlib.closing(conn_amv):
                    rows = conn_amv.execute(
                        "SELECT stock_code FROM stock_top WHERE date = ? ORDER BY amt DESC LIMIT 5",
                        (date8_to_iso(prev_d8),),
                    ).fetchall()
                    for (sc,) in rows:
                        ts = normalize_ts_code(str(sc or ""))
                        if ts and ts not in wl_codes:
                            wl_codes.append(ts)
            except Exception:  # noqa: BLE001
                pass

    camp_name = str(name or f"时光战役 {date8_to_iso(d8)}").strip()
    replay_meta = {
        "start_date": d8,
        "campaign_days": max(1, min(30, int(campaign_days or 5))),
        "day_index": 1,
        "revealed": False,
        "data_tier": tier,
        "tier_label": tier_label,
        "news_available": has_news,
        "review_available": has_rev,
        "locked_plugins": list(DEFAULT_LOCKED_PLUGINS),
        "day_start_equity": round(float(initial_cash), 2),
        "breakpoints": [],
        "day_history": [],
        "reveal_data": None,
    }
    state = store.create_universe(
        name=camp_name,
        mode="tm_campaign",
        initial_cash=initial_cash,
        trade_date=d8,
        sim_time="08:30:00",
        meta={"replay": replay_meta},
        set_active=True,
    )
    state["watchlist"] = wl_codes
    state = store.save_universe(state)

    # 初始化战役沙箱自选文件
    wl_doc = _build_watchlist_doc_from_codes(wl_codes, md)
    atomic_write_json_file(_sandbox_watchlist_path(store, state["uid"]), wl_doc, indent=2)

    session = build_replay_session_payload(state, store, md)
    return session, state


def save_premarket_note(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    lines: list[str] | None = None,
    note: str | None = None,
    content: Any = None,
) -> dict[str, Any]:
    """保存当日盘前 3 行预判卡。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    payload: Any = content
    if payload is None:
        if isinstance(lines, list):
            clean_lines = [str(x or "").strip() for x in lines[:5]]
            payload = {"lines": clean_lines, "text": "\n".join(x for x in clean_lines if x)}
        else:
            txt = str(note or "").strip()
            payload = {"lines": [x.strip() for x in txt.splitlines() if x.strip()][:5], "text": txt}
    updated = store.save_premarket_note(st["uid"], str(st["trade_date"]), payload)
    return {
        "premarket_note": (updated.get("premarket_notes") or {}).get(str(updated["trade_date"])),
        "session": build_replay_session_payload(updated, store, md, refresh_marks=False),
    }


def _compute_next_replay_time(
    cur_time: str,
    *,
    minutes: int | None = None,
    target_time: str | None = None,
    step: str | None = None,
) -> str:
    cur_hm = parse_hhmm(cur_time)
    if target_time:
        tgt = max(cur_hm, min(1500, parse_hhmm(target_time)))
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00"
    s = str(step or "").strip().lower()
    if s in ("close", "15:00", "15:00:00"):
        return "15:00:00"
    if s in ("09:25", "10:30", "11:30", "14:30"):
        tgt = max(cur_hm, parse_hhmm(s))
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00"
    delta = minutes
    if delta is None and s.endswith("m") and s[:-1].lstrip("+").isdigit():
        delta = int(s[:-1].lstrip("+"))
    if delta is None:
        delta = 15
    delta = max(1, int(delta))

    if cur_hm < 925:
        return "09:25:00"
    if cur_hm < 930:
        return "09:30:00"
    if cur_hm <= 1130:
        cont = (cur_hm // 100 - 9) * 60 + (cur_hm % 100 - 30)
    elif cur_hm < 1300:
        cont = 120
    else:
        cont = 120 + (cur_hm // 100 - 13) * 60 + (cur_hm % 100)
    nxt = min(240, cont + delta)
    total_m = (9 * 60 + 30 + nxt) if nxt <= 120 else (13 * 60 + (nxt - 120))
    hh, mm = divmod(total_m, 60)
    return f"{hh:02d}:{mm:02d}:00"


def _scan_breakpoints(
    state: dict[str, Any],
    md: SimMarketData,
    d8: str,
    prev_hms: str,
    target_hms: str,
) -> tuple[int | None, list[dict[str, Any]]]:
    """扫描 (prev_hms, target_hms] 区间异动断点：5m 脉冲>=3%、涨跌停/开板、条件单、快讯。"""
    prev_hm = parse_hhmm(prev_hms)
    tgt_hm = parse_hhmm(target_hms)
    if tgt_hm <= prev_hm:
        return None, []

    monitored: list[str] = []
    for code in list((state.get("positions") or {}).keys()) + list(state.get("watchlist") or []):
        ts = normalize_ts_code(str(code))
        if ts and ts not in monitored:
            monitored.append(ts)
    for co in (state.get("cond_orders") or []):
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE":
            ts = normalize_ts_code(str(co.get("ts_code") or ""))
            if ts and ts not in monitored:
                monitored.append(ts)

    events: list[dict[str, Any]] = []
    for code in monitored[:20]:
        name = md.get_stock_name(code) or code
        hist = md.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True)
        prev_c = float(hist[-1]["raw_close"]) if hist else None
        lim_up, lim_dn = calc_limit_prices(prev_c, code, name) if (prev_c and prev_c > 0) else (None, None)
        eps = tick_size(code) * 0.5

        intra = md.get_intraday_bars(code, d8, as_of_time=tgt_hm, freq="auto")
        bars = [b for b in (intra.get("bars") or []) if prev_hm < int(b["hhmm"]) <= tgt_hm]
        prev_bar = None
        for b in (intra.get("bars") or []):
            if int(b["hhmm"]) <= prev_hm:
                prev_bar = b
            else:
                break

        was_sealed_up = bool(prev_bar and lim_up and float(prev_bar["close"]) >= lim_up - eps)
        for b in bars:
            hm = int(b["hhmm"])
            t_lbl = b["time"]
            o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
            ref = float(prev_bar["close"]) if prev_bar else o
            if ref > 0:
                pulse_pct = (c / ref - 1.0) * 100.0
                if abs(pulse_pct) >= 3.0:
                    events.append({
                        "hhmm": hm,
                        "time": t_lbl,
                        "kind": "impulse",
                        "ts_code": code,
                        "name": name,
                        "detail": f"{name}({code}) {t_lbl} 盘中脉冲 {pulse_pct:+.2f}%（现价 {c:.2f}）",
                    })
            if lim_up is not None:
                if h >= lim_up - eps and not was_sealed_up:
                    events.append({
                        "hhmm": hm,
                        "time": t_lbl,
                        "kind": "limit_up",
                        "ts_code": code,
                        "name": name,
                        "detail": f"{name}({code}) {t_lbl} 触及涨停 {lim_up:.2f}",
                    })
                    was_sealed_up = c >= lim_up - eps
                elif was_sealed_up and l < lim_up - eps:
                    events.append({
                        "hhmm": hm,
                        "time": t_lbl,
                        "kind": "seal_break",
                        "ts_code": code,
                        "name": name,
                        "detail": f"{name}({code}) {t_lbl} 涨停开板炸板（低至 {l:.2f}）",
                    })
                    was_sealed_up = False
            if lim_dn is not None and l <= lim_dn + eps:
                events.append({
                    "hhmm": hm,
                    "time": t_lbl,
                    "kind": "limit_down",
                    "ts_code": code,
                    "name": name,
                    "detail": f"{name}({code}) {t_lbl} 触及跌停 {lim_dn:.2f}",
                })
            # 条件单检测
            active_conds = [
                co for co in (state.get("cond_orders") or [])
                if isinstance(co, dict)
                and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
                and normalize_ts_code(str(co.get("ts_code") or "")) == code
            ]
            if active_conds:
                trig = evaluate_cond_orders(active_conds, {code: b}, state=state)
                for item in trig:
                    events.append({
                        "hhmm": hm,
                        "time": t_lbl,
                        "kind": "cond_trigger",
                        "ts_code": code,
                        "name": name,
                        "cond_id": item["cond_id"],
                        "detail": f"{name}({code}) {t_lbl} 条件单触发：{item['detail']}",
                    })
            prev_bar = b

    # 时间戳快讯扫描（近 20 日窗内）
    prev_ts = _to_stream_ts(d8, prev_hms)
    tgt_ts = _to_stream_ts(d8, target_hms)
    if prev_ts > 0 and tgt_ts > prev_ts and monitored:
        conn_news = _open_db(md, "news.db")
        if conn_news is not None:
            code6_set = {c.split(".")[0] for c in monitored}
            try:
                with contextlib.closing(conn_news):
                    rows = conn_news.execute(
                        "SELECT source_ts, time_text, title, stock_codes FROM news_raw "
                        "WHERE source_ts > ? AND source_ts <= ? ORDER BY source_ts ASC LIMIT 80",
                        (prev_ts, tgt_ts),
                    ).fetchall()
                    for sts, ttxt, title, scodes in rows:
                        sc_str = str(scodes or "")
                        hit_c6 = next((c6 for c6 in code6_set if c6 in sc_str), None)
                        if not hit_c6:
                            continue
                        dt_sh = _dt.datetime.fromtimestamp(int(sts), tz=_TZ_SH)
                        hm = dt_sh.hour * 100 + dt_sh.minute
                        ts_code = normalize_ts_code(hit_c6)
                        events.append({
                            "hhmm": hm,
                            "time": str(ttxt or dt_sh.strftime("%H:%M")),
                            "kind": "news",
                            "ts_code": ts_code,
                            "name": md.get_stock_name(ts_code) or ts_code,
                            "detail": f"快讯断点 [{dt_sh.strftime('%H:%M')}] {str(title or '')[:60]}",
                        })
            except Exception:  # noqa: BLE001
                pass

    if not events:
        return None, []
    events.sort(key=lambda e: int(e["hhmm"]))
    earliest_hm = int(events[0]["hhmm"])
    earliest_events = [e for e in events if int(e["hhmm"]) == earliest_hm][:6]
    return earliest_hm, earliest_events


def _process_pending_and_conds(
    state: dict[str, Any],
    store: SimStore,
    md: SimMarketData,
    d8: str,
    hms: str,
) -> list[dict[str, Any]]:
    """推进时钟后在当前时间片补撮合未成交限价挂单与触发活跃条件单。"""
    uid = str(state["uid"])
    filled_events: list[dict[str, Any]] = []

    # 1. 挂单补撮合
    remaining_pending: list[dict[str, Any]] = []
    for ord_item in list(state.get("pending_orders") or []):
        if not isinstance(ord_item, dict):
            continue
        code = normalize_ts_code(str(ord_item.get("ts_code") or ""))
        pack = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=5, adjust="raw")
        bar = pack.get("today_bar")
        if not isinstance(bar, dict):
            remaining_pending.append(ord_item)
            continue
        ex, res = execute_order(state, ord_item, bar=bar, prev_close=pack.get("prev_close"))
        if ex is not None:
            store.append_execution(uid, ex)
            filled_events.append({
                "kind": "pending_filled",
                "ts_code": code,
                "order_id": ord_item.get("order_id"),
                "detail": f"挂单成交 {code} {ex['side']} {ex['qty']}股 @ {ex['price']}",
            })
        else:
            remaining_pending.append(ord_item)
    state["pending_orders"] = remaining_pending

    # 2. 条件单触发评估
    active_conds = [
        co for co in (state.get("cond_orders") or [])
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
    ]
    if active_conds:
        market_by_code: dict[str, dict[str, Any]] = {}
        for co in active_conds:
            code = normalize_ts_code(str(co.get("ts_code") or ""))
            if code and code not in market_by_code:
                pack = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=10, adjust="raw")
                bar = pack.get("today_bar")
                if isinstance(bar, dict):
                    snap = dict(bar)
                    closes = [float(x["close"]) for x in (pack.get("bars") or []) if x.get("close")]
                    if len(closes) >= 5:
                        snap["ma5"] = round(sum(closes[-5:]) / 5.0, 3)
                    market_by_code[code] = snap
        triggered = evaluate_cond_orders(active_conds, market_by_code, state=state)
        for trig in triggered:
            cid = trig["cond_id"]
            if trig.get("t1_blocked"):
                filled_events.append({
                    "kind": "cond_t1_blocked",
                    "ts_code": trig["ts_code"],
                    "cond_id": cid,
                    "detail": f"条件单 {trig['ts_code']} 触发但受 T+1 锁定：{trig['detail']}",
                })
                continue
            code = trig["ts_code"]
            snap = market_by_code.get(code)
            qty = int(trig.get("qty") or 0)
            if qty <= 0 and trig["side"] == "SELL":
                pos = (state.get("positions") or {}).get(code)
                qty = compute_available_qty(pos, d8, code)
            if qty > 0 and isinstance(snap, dict):
                ex, _ = execute_order(
                    state,
                    {
                        "ts_code": code,
                        "name": md.get_stock_name(code) or code,
                        "side": trig["side"],
                        "qty": qty,
                        "order_type": "market",
                        "trade_date": d8,
                        "logic_tag": f"条件单:{trig['type']}",
                    },
                    bar=snap,
                )
                if ex is not None:
                    store.append_execution(uid, ex)
                    for co in state.get("cond_orders") or []:
                        if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                            co["status"] = "TRIGGERED"
                            co["triggered_at"] = f"{date8_to_iso(d8)} {hms}"
                    filled_events.append({
                        "kind": "cond_executed",
                        "ts_code": code,
                        "cond_id": cid,
                        "detail": f"条件单成交 {code} {ex['side']} {ex['qty']}股 @ {ex['price']}",
                    })

    # 同步冻结资金/股数
    state["frozen_cash"] = round(
        sum(
            float(o.get("price") or 0.0) * int(o.get("qty") or 0)
            for o in (state.get("pending_orders") or [])
            if isinstance(o, dict) and str(o.get("side") or "").upper() == "BUY"
        ),
        2,
    )
    for code, pos in (state.get("positions") or {}).items():
        if isinstance(pos, dict):
            pos["frozen_qty"] = sum(
                int(o.get("qty") or 0)
                for o in (state.get("pending_orders") or [])
                if isinstance(o, dict)
                and str(o.get("side") or "").upper() == "SELL"
                and normalize_ts_code(str(o.get("ts_code") or "")) == code
            )
    return filled_events


def step_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    minutes: int | None = None,
    target_time: str | None = None,
    step: str | None = None,
    ignore_breakpoints: bool = False,
) -> dict[str, Any]:
    """第二/三幕：盘中时间推演，支持智能异动断点急停 + 挂单/条件单撮合。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    rm = st.setdefault("meta", {}).setdefault("replay", {})
    d8 = norm_date8(st.get("trade_date"))
    prev_hms = _norm_time_hms(st.get("sim_time"), "08:30:00")
    planned_hms = _compute_next_replay_time(prev_hms, minutes=minutes, target_time=target_time, step=step)

    bp_hit = False
    bp_msg = ""
    bp_events: list[dict[str, Any]] = []
    final_hms = planned_hms

    if not ignore_breakpoints and parse_hhmm(planned_hms) > parse_hhmm(prev_hms) and parse_hhmm(planned_hms) >= 930:
        bp_hm, found = _scan_breakpoints(st, md, d8, prev_hms, planned_hms)
        if bp_hm is not None and bp_hm < parse_hhmm(planned_hms):
            final_hms = f"{bp_hm // 100:02d}:{bp_hm % 100:02d}:00"
            bp_hit = True
            bp_events = found
            bp_msg = f"⚡ 异动急停 @ {final_hms[:5]}：{found[0]['detail']}"
        elif bp_hm is not None:
            bp_events = found

    st["sim_time"] = final_hms
    fill_events = _process_pending_and_conds(st, store, md, d8, final_hms)
    all_events = bp_events + fill_events

    marks = _mark_prices_for_state(st, md)
    for code, px in marks.items():
        pos = (st.get("positions") or {}).get(code)
        if isinstance(pos, dict):
            sync_position_fields(pos, d8, mark_price=px)
    eq = compute_equity(st, marks)
    init_cash = float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    st.setdefault("equity_curve", []).append({
        "date": d8,
        "time": final_hms,
        "equity": eq["equity"],
        "cash": eq["cash"],
        "market_value": eq["market_value"],
        "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
    })

    if all_events:
        hist_bp = rm.setdefault("breakpoints", [])
        for ev in all_events:
            hist_bp.append({"at": final_hms, **ev})
        rm["breakpoints"] = hist_bp[-50:]

    st = store.save_universe(st)
    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    notice = bp_msg or (fill_events[0]["detail"] if fill_events else "")
    return {
        "session": session,
        "breakpoint_hit": bp_hit,
        "breakpoint_msg": bp_msg,
        "notice": notice,
        "events": all_events,
    }


def reveal_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    """第四幕：15:00 破壁揭晓（左屏盘前预判 + 今日操作纪律审计 vs 右屏当年真实日复盘与六格）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    uid = str(st["uid"])
    d8 = norm_date8(st.get("trade_date"))
    rm = st.setdefault("meta", {}).setdefault("replay", {})

    if parse_hhmm(st.get("sim_time")) < 1500:
        st["sim_time"] = "15:00:00"
        _process_pending_and_conds(st, store, md, d8, "15:00:00")

    marks = _mark_prices_for_state(st, md)
    for code, px in marks.items():
        pos = (st.get("positions") or {}).get(code)
        if isinstance(pos, dict):
            sync_position_fields(pos, d8, mark_price=px)
    eq = compute_equity(st, marks)

    execs = store.load_executions(uid)
    decs = store.load_decisions(uid)
    today_execs = [e for e in execs if norm_date8(e.get("trade_date")) == d8]
    today_decs = [d for d in decs if norm_date8(d.get("trade_date")) == d8]
    rts = _analytics.build_round_trips(execs, decs)
    summary = _analytics.compute_summary(st, execs, decs, rts)

    pm_note = (st.get("premarket_notes") or {}).get(d8)
    pm_text = ""
    if isinstance(pm_note, dict):
        cnt = pm_note.get("content")
        pm_text = cnt.get("text", "") if isinstance(cnt, dict) else str(cnt or "")

    rev_md = md.get_daily_review(d8)
    close_env = md.build_env_snapshot(d8, "15:00:00", is_live=False)
    day_start = float(rm.get("day_start_equity") or st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    day_pnl = round(eq["equity"] - day_start, 2)
    day_pnl_pct = round((eq["equity"] / day_start - 1.0) * 100.0, 2) if day_start > 0 else 0.0

    viol_decs = [d for d in today_decs if d.get("discipline_flags")]
    reveal_data = {
        "trade_date": d8,
        "trade_date_iso": date8_to_iso(d8),
        "left_pane": {
            "premarket_note": pm_note,
            "premarket_text": pm_text,
            "today_executions": today_execs,
            "today_decisions": today_decs,
            "day_pnl": day_pnl,
            "day_pnl_pct": day_pnl_pct,
            "violation_count": len(viol_decs),
            "discipline_clean": len(viol_decs) == 0,
            "tilt_score": (summary.get("tiltmeter") or {}).get("current_score", 0.0),
            "postmortem_markdown": _analytics.generate_postmortem_markdown(st, summary, rts, premarket_note=pm_text),
        },
        "right_pane": {
            "daily_review": rev_md,
            "six_grid": {
                "regime": close_env.get("regime"),
                "position_cap": close_env.get("position_cap"),
                "sentiment": close_env.get("sentiment"),
                "panic_breadth": close_env.get("panic_breadth"),
                "top_sectors": close_env.get("top_sectors") or [],
                "gate_status": close_env.get("gate_status"),
            },
        },
    }

    rm["revealed"] = True
    rm["reveal_data"] = reveal_data
    st = store.save_universe(st)
    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    return {
        "session": session,
        "reveal": reveal_data,
        "notice": f"🔓 已破壁揭晓 {date8_to_iso(d8)} 真实复盘与当日纪律审计",
    }


def next_day_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    """推进至下一个交易日 08:30:00（T+1 解锁 + 除权结算 + 清理旧日挂单）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    cur_d8 = norm_date8(st.get("trade_date"))
    nxt_d8 = _next_trading_date(md, cur_d8)
    if not nxt_d8:
        raise ValueError(f"{cur_d8} 之后暂无更多本地历史交易日可推进")

    rm = st.setdefault("meta", {}).setdefault("replay", {})
    held_codes = list((st.get("positions") or {}).keys())
    cas = md.get_corp_actions(held_codes, cur_d8, nxt_d8) if held_codes else []

    prev_marks = _mark_prices_for_state(st, md)
    eq_before = compute_equity(st, prev_marks)
    rm.setdefault("day_history", []).append({
        "day_index": int(rm.get("day_index") or 1),
        "trade_date": cur_d8,
        "end_equity": eq_before["equity"],
        "revealed": bool(rm.get("revealed")),
    })

    roll_res = roll_to_date(st, nxt_d8, corp_actions=cas, mark_prices=prev_marks)
    st["sim_time"] = "08:30:00"
    rm["day_index"] = int(rm.get("day_index") or 1) + 1
    rm["revealed"] = False
    rm["reveal_data"] = None
    rm["breakpoints"] = []
    rm["day_start_equity"] = eq_before["equity"]

    windows = md.detect_data_windows()
    tier, tier_label, has_news, has_rev = _classify_date_tier(nxt_d8, windows)
    rm["data_tier"] = tier
    rm["tier_label"] = tier_label
    rm["news_available"] = has_news
    rm["review_available"] = has_rev

    st = store.save_universe(st)
    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    return {
        "session": session,
        "roll_result": roll_res,
        "notice": f"⏭ 已推进至第 {rm['day_index']} 日 {date8_to_iso(nxt_d8)} 08:30 盘前晨读",
    }


def stop_campaign(store: SimStore, *, session_id: str | None = None) -> dict[str, Any]:
    """停止当前活跃时光机回放（清空 active_replay_id，保留账本历史归档可查）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    stopped_uid = st["uid"] if st else None
    store.set_active_universe("replay", None)
    return {"stopped_uid": stopped_uid, "active": False}


def update_replay_watchlist(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    action: str = "add",
    ts_code: str | None = None,
    codes: list[str] | None = None,
) -> dict[str, Any]:
    """维护活跃战役独立自选池（同步写入战役沙箱 watchlist.json）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    wl = [normalize_ts_code(str(c)) for c in (st.get("watchlist") or []) if normalize_ts_code(str(c))]
    act = str(action or "add").lower()
    if act == "set" and isinstance(codes, list):
        wl = []
        for raw in codes:
            c = normalize_ts_code(str(raw or ""))
            if c and c not in wl:
                wl.append(c)
    elif act == "remove":
        target = normalize_ts_code(str(ts_code or ""))
        wl = [c for c in wl if c != target]
    else:
        target = normalize_ts_code(str(ts_code or ""))
        if target and target not in wl:
            wl.append(target)
    st["watchlist"] = wl
    st = store.save_universe(st)
    wl_doc = _build_watchlist_doc_from_codes(wl, md)
    atomic_write_json_file(_sandbox_watchlist_path(store, st["uid"]), wl_doc, indent=2)
    return {
        "watchlist_codes": wl,
        "session": build_replay_session_payload(st, store, md, refresh_marks=True),
    }


# ------------------------------------------------------------ Core 0.4.0 5+1 可插拔钩子实现


def _glb_to_ts(raw: Any) -> str:
    s = str(raw or "").strip()
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return f"{low[2:8]}.{low[:2].upper()}"
    return normalize_ts_code(s)


def _make_bar_obj(
    d8: str,
    hhmm: int | None,
    o: float,
    h: float,
    l: float,
    c: float,
    vol_lots: float,
    amount: float,
    prev_close: float | None = None,
) -> Any:
    if hhmm is not None:
        dt = _dt.datetime.strptime(f"{d8} {hhmm // 100:02d}:{hhmm % 100:02d}", "%Y%m%d %H:%M")
    else:
        dt = _dt.datetime.strptime(d8, "%Y%m%d")
    return types.SimpleNamespace(
        time=dt,
        open=float(o),
        high=float(h),
        low=float(l),
        close=float(c),
        open_price=float(o),
        high_price=float(h),
        low_price=float(l),
        close_price=float(c),
        volume_lots=float(vol_lots),
        volume=float(vol_lots) * 100.0,
        amount=float(amount),
        prev_close=prev_close,
    )


def _synth_depth_record(ts_code: str, pack: dict[str, Any]) -> Any | None:
    last = pack.get("last_price")
    if last is None or float(last) <= 0:
        return None
    px = float(last)
    pre = float(pack.get("prev_close") or px)
    tbar = pack.get("today_bar") or {}
    o = float(tbar.get("open") or px)
    h = float(tbar.get("high") or px)
    l = float(tbar.get("low") or px)
    vol_lots = int(round(float(tbar.get("vol_lots") or (float(tbar.get("volume") or 0.0) / 100.0))))
    lim_up = pack.get("limit_up")
    lim_dn = pack.get("limit_down")
    tk = tick_size(ts_code)
    eps = tk * 0.5
    dec = price_decimals(ts_code)

    sealed_up = bool(lim_up is not None and px >= float(lim_up) - eps and l >= float(lim_up) - eps)
    sealed_dn = bool(lim_dn is not None and px <= float(lim_dn) + eps and h <= float(lim_dn) + eps)

    base_vol = max(20, int(vol_lots * 0.015)) if vol_lots > 0 else 120
    buy_levels = []
    if not sealed_dn:
        for i in range(5):
            bp = round_price(max(tk, px - i * tk), ts_code, decimals=dec)
            if lim_dn is not None and bp < float(lim_dn) - eps:
                continue
            buy_levels.append(types.SimpleNamespace(price=bp, volume=base_vol + i * 30))

    sell_levels = []
    if not sealed_up:
        for i in range(5):
            sp = round_price(px + (i + 1) * tk, ts_code, decimals=dec)
            if lim_up is not None and sp > float(lim_up) + eps:
                continue
            sell_levels.append(types.SimpleNamespace(price=sp, volume=base_vol + i * 25))

    hm = parse_hhmm(pack.get("as_of_time") or "15:00")
    upd_raw = hm * 100
    return types.SimpleNamespace(
        last_price=round(px, dec),
        last_close_price=round(pre, dec),
        pre_close_price=round(pre, dec),
        open_price=round(o, dec),
        high_price=round(h, dec),
        low_price=round(l, dec),
        total_hand=vol_lots,
        current_hand=max(1, int(vol_lots * 0.005)) if vol_lots > 0 else 0,
        outer_disc=vol_lots // 2,
        inside_dish=vol_lots - vol_lots // 2,
        update_time_raw=upd_raw,
        buy_levels=buy_levels,
        sell_levels=sell_levels,
    )


def _compute_atr14_ma5(bars: list[dict[str, Any]]) -> dict[str, float | None]:
    if not bars:
        return {"atr14": None, "ma5": None}
    closes = [float(b["close"]) for b in bars if b.get("close")]
    ma5 = round(sum(closes[-5:]) / 5.0, 3) if len(closes) >= 5 else None
    atr14: float | None = None
    if len(bars) >= 15:
        trs: list[float] = []
        pc: float | None = None
        for b in bars[-30:]:
            h, l, c = float(b["high"]), float(b["low"]), float(b["close"])
            if pc is None:
                trs.append(h - l)
            else:
                trs.append(max(h - l, abs(h - pc), abs(l - pc)))
            pc = c
        if len(trs) >= 14:
            atr14 = round(sum(trs[-14:]) / 14.0, 4)
    return {"atr14": atr14, "ma5": ma5}


def _rebuilt_regime_and_cap(md: SimMarketData, sim_ctx: SimContext) -> tuple[dict[str, Any], dict[str, Any]]:
    """无递归重建回放态 amv_regime_latest 与 position_cap_latest（零读取实时快照）。"""
    d8 = norm_date8(sim_ctx.as_of_date)
    hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
    w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
    amv = md._rebuild_historical_amv(w_daily)  # noqa: SLF001 - 同插件只读计算复用
    sent = md._query_sentiment_at(w_daily)  # noqa: SLF001
    reg = amv.get("regime") or {}
    reg_state = reg.get("state")
    sent_stage = (sent or {}).get("stage")
    base_pct = 70 if reg_state == "多" else (30 if reg_state == "空" else 50)
    raw_cap = float(base_pct)
    if sent_stage == "退潮":
        raw_cap *= 0.8
    final_pct = int((raw_cap + 1e-9) // 5) * 5
    if reg_state == "空" and sent_stage in ("退潮", "冰点"):
        final_pct = min(final_pct, 20)

    iso = date8_to_iso(w_daily)
    regime_doc = {
        "date": reg.get("date") or iso,
        "state": reg_state or "转换期",
        "resonance": False,
        "ma10": reg.get("ma10"),
        "pct": reg.get("pct"),
        "amv": reg.get("amv"),
        "last_switch": reg.get("last_switch"),
        "recent_switches": [reg["last_switch"]] if reg.get("last_switch") else [],
        "caliber": "sim_replay",
        "source": "sim:amv_board.db+amv_regime",
    }
    cap_doc = {
        "meta": {
            "schema_version": "1.0.0",
            "document_type": "position_cap",
            "producer": "sim_replay",
            "source": "sim:amv_board.db+sentiment",
        },
        "trade_date": iso,
        "computed_at": f"{date8_to_iso(d8)} {hms}",
        "regime": reg_state or "转换期",
        "warn_count": 0,
        "base_pct": base_pct,
        "factors": {"sentiment_stage": sent_stage},
        "extreme": {},
        "final_pct": final_pct,
        "cap_amount": None,
    }
    return regime_doc, cap_doc


def register_sim_hooks(ctx: Any, store: SimStore, md: SimMarketData) -> dict[str, Any]:
    """注册 Core 0.4.0 全部 5+1 (+state_json) 可插拔时光机钩子，返回钩子字典便于测试。"""

    def clock_resolve(params_or_headers: Any, query: Any = None) -> SimContext | None:
        if query is not None:
            hdrs = {str(k).lower(): str(v) for k, v in dict(params_or_headers or {}).items()}
            q = dict(query or {})
            sid = (hdrs.get("x-sim-session") or str(q.get("sim_session") or "")).strip()
            sdate = (hdrs.get("x-sim-date") or str(q.get("sim_date") or "")).strip()
            stime = (hdrs.get("x-sim-time") or str(q.get("sim_time") or "")).strip()
            srev = (hdrs.get("x-sim-reveal") or str(q.get("sim_reveal") or "")).strip()
            sblind = (hdrs.get("x-sim-blind") or str(q.get("sim_blind") or "")).strip()
        else:
            p = dict(params_or_headers or {})
            sid = str(p.get("session_id") or p.get("X-Sim-Session") or p.get("x-sim-session") or "").strip()
            sdate = str(p.get("as_of_date") or p.get("X-Sim-Date") or p.get("x-sim-date") or "").strip()
            stime = str(p.get("as_of_time") or p.get("X-Sim-Time") or p.get("x-sim-time") or "").strip()
            srev = str(p.get("reveal") or p.get("X-Sim-Reveal") or p.get("x-sim-reveal") or "").strip()
            sblind = str(p.get("blind") or p.get("X-Sim-Blind") or p.get("x-sim-blind") or "").strip()

        st = _resolve_replay_state(store, session_id=sid) if sid else None
        if st is not None:
            rm = (st.get("meta") or {}).get("replay") or {}
            d8 = norm_date8(sdate) or norm_date8(st.get("trade_date"))
            hms = _norm_time_hms(stime, _norm_time_hms(st.get("sim_time"), "08:30:00")) if stime else _norm_time_hms(st.get("sim_time"), "08:30:00")
            rev_val = (srev.lower() in ("1", "true", "yes", "on")) if srev != "" else bool(rm.get("revealed", False))
            blind_val = sblind.lower() in ("1", "true", "yes", "on")
            if d8:
                return SimContext(
                    mode="replay",
                    session_id=str(st["uid"]),
                    as_of_date=d8,
                    as_of_time=hms,
                    reveal=rev_val,
                    blind=blind_val,
                )
        d8_only = norm_date8(sdate)
        if not d8_only:
            return None
        return SimContext(
            mode="replay",
            session_id=sid or "adhoc",
            as_of_date=d8_only,
            as_of_time=_norm_time_hms(stime, "15:00:00"),
            reveal=srev.lower() in ("1", "true", "yes", "on"),
            blind=sblind.lower() in ("1", "true", "yes", "on"),
        )

    def sim_quotes(method: str, sim_ctx: SimContext, *args: Any, **kwargs: Any) -> Any:
        d8 = norm_date8(sim_ctx.as_of_date)
        hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        iso = date8_to_iso(d8)
        if not d8:
            return None

        if method == "live_snapshot":
            raw_codes = args[0] if args else kwargs.get("codes")
            if isinstance(raw_codes, str):
                code_list = [_glb_to_ts(raw_codes)]
            elif raw_codes is not None:
                code_list = [_glb_to_ts(c) for c in raw_codes if _glb_to_ts(c)]
            else:
                st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
                code_list = list((st.get("positions") or {}).keys()) + list((st.get("watchlist") or [])) if st else []
                code_list = list(dict.fromkeys(_glb_to_ts(c) for c in code_list if _glb_to_ts(c)))[:40]
            out_q: dict[str, dict[str, Any]] = {}
            for ts in code_list:
                pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw")
                px = pack.get("last_price")
                if px is None or float(px) <= 0:
                    continue
                pre = pack.get("prev_close")
                tbar = pack.get("today_bar") or {}
                pct = round((float(px) - float(pre)) / float(pre) * 100.0, 2) if (pre and float(pre) > 0) else None
                chg = round((float(px) - float(pre)) / float(pre) * 100.0, 4) if (pre and float(pre) > 0) else None
                out_q[ts] = {
                    "code": ts,
                    "price": round(float(px), 4),
                    "last": round(float(px), 4),
                    "pre_close": round(float(pre), 4) if pre else None,
                    "pct": pct,
                    "change_pct": chg,
                    "pct_5m": None,
                    "pct_5m_source": None,
                    "open": tbar.get("open"),
                    "high": tbar.get("high"),
                    "low": tbar.get("low"),
                    "volume": tbar.get("volume"),
                    "amount": tbar.get("amount"),
                    "quote_time": hms,
                    "asof": f"{iso} {hms}",
                    "source": "sim:replay",
                }
            return {
                "trade_date": d8,
                "asof": f"{iso} {hms}",
                "phase": "post_close" if parse_hhmm(hms) >= 1500 else "continuous",
                "frozen_close": parse_hhmm(hms) >= 1500,
                "source": "sim:replay",
                "count": len(out_q),
                "quotes": out_q,
            }

        if method == "depth":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return None
            pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw")
            return _synth_depth_record(ts, pack)

        if method == "stock_aux":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
            hist = md.get_daily_bars(ts, d8, limit=6, adjust="raw", strict_before=True)
            avg5 = None
            if len(hist) >= 5:
                avg5 = round(sum(float(b.get("volume") or 0.0) / 100.0 for b in hist[-5:]) / 5.0, 2)
            prev_c = float(hist[-1]["raw_close"]) if hist else None
            lu, ld = calc_limit_prices(prev_c, ts, md.get_stock_name(ts)) if (prev_c and prev_c > 0) else (None, None)
            circ = None
            conn_a = _open_db(md, "amv_board.db")
            if conn_a is not None:
                try:
                    with contextlib.closing(conn_a):
                        row = conn_a.execute(
                            "SELECT sh FROM stock_state WHERE stock = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                            (ts.split(".")[0], date8_to_iso(w_daily)),
                        ).fetchone()
                        if row and row[0]:
                            circ = float(row[0])
                except Exception:  # noqa: BLE001
                    circ = None
            return {"avg5": avg5, "circ": circ, "limit_up": lu, "limit_down": ld}

        if method == "order_metrics":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return {"atr14": None, "ma5": None}
            bars = md.get_daily_bars(ts, w_daily, limit=35, adjust="qfq_at_asof")
            return _compute_atr14_ma5(bars)

        if method == "order_quote":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return {}
            pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=35, adjust="raw")
            rec = _synth_depth_record(ts, pack)
            if rec is None:
                return {}
            metrics = _compute_atr14_ma5(pack.get("bars") or [])
            pre = pack.get("prev_close")
            last = float(rec.last_price)
            ch = round(last - float(pre), 3) if pre else None
            ch_pct = round(ch / float(pre) * 100.0, 3) if (ch is not None and pre and float(pre) > 0) else None
            return {
                "code": ts,
                "last": last,
                "pre_close": round(float(pre), 3) if pre else None,
                "change": ch,
                "change_pct": ch_pct,
                "high": rec.high_price,
                "low": rec.low_price,
                "limit_up": pack.get("limit_up"),
                "limit_down": pack.get("limit_down"),
                "quote_time": hms,
                "asks": [{"price": lv.price, "vol": lv.volume} for lv in rec.sell_levels],
                "bids": [{"price": lv.price, "vol": lv.volume} for lv in rec.buy_levels],
                "stats": {"total_vol": rec.total_hand, "now_vol": rec.current_hand, "outer": rec.outer_disc, "inner": rec.inside_dish, "turnover": None, "vol_ratio": None},
                "ticks": [],
                "asof": f"{iso} {hms}",
                "source": "sim:replay",
                "src": "sim:replay",
                "fresh": True,
                "atr14": metrics["atr14"],
                "ma5": metrics["ma5"],
            }

        if method == "minute_bars":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return []
            pack = md.get_intraday_bars(ts, d8, as_of_time=hms, freq="auto")
            hist = md.get_daily_bars(ts, d8, limit=1, adjust="raw", strict_before=True)
            pc = float(hist[-1]["raw_close"]) if hist else None
            return [
                _make_bar_obj(d8, int(b["hhmm"]), b["open"], b["high"], b["low"], b["close"], b["vol_lots"], b["amount"], prev_close=pc)
                for b in (pack.get("bars") or [])
            ]

        if method == "minute_bars_history":
            ts = _glb_to_ts(args[0]) if args else ""
            req_d8 = norm_date8(kwargs.get("date8") or (args[1] if len(args) > 1 else d8))
            if not ts or not req_d8 or req_d8 > d8:
                return []
            cutoff = hms if req_d8 == d8 else "15:00:00"
            pack = md.get_intraday_bars(ts, req_d8, as_of_time=cutoff, freq="auto")
            hist = md.get_daily_bars(ts, req_d8, limit=1, adjust="raw", strict_before=True)
            pc = float(hist[-1]["raw_close"]) if hist else None
            return [
                {
                    "t": f"{req_d8} {b['time']}",
                    "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"],
                    "v": b["volume"], "amount": b["amount"],
                    **({"pc": pc} if pc else {}),
                }
                for b in (pack.get("bars") or [])
            ]

        if method == "minute_bars_days":
            ts = _glb_to_ts(args[0]) if args else ""
            days_n = max(1, min(10, int(kwargs.get("days") or (args[1] if len(args) > 1 else 5))))
            if not ts:
                return {}
            dates = md.list_trading_dates(end_date=d8, limit=days_n)
            if d8 not in dates:
                dates = (dates + [d8])[-days_n:]
            out_days: dict[str, list[Any]] = {}
            for td in dates:
                cut = hms if td == d8 else "15:00:00"
                pack = md.get_intraday_bars(ts, td, as_of_time=cut, freq="auto")
                if pack.get("bars"):
                    out_days[td] = [
                        _make_bar_obj(td, int(b["hhmm"]), b["open"], b["high"], b["low"], b["close"], b["vol_lots"], b["amount"])
                        for b in pack["bars"]
                    ]
            return out_days

        if method == "daily_bars":
            ts = _glb_to_ts(args[0]) if args else ""
            count = max(1, int(kwargs.get("count") or (args[1] if len(args) > 1 else 8)))
            adj = kwargs.get("adjust") if "adjust" in kwargs else (args[2] if len(args) > 2 else None)
            if not ts:
                return []
            pack = md.get_bars_with_intraday_synthesis(
                ts, d8, hms, limit=count, adjust=("qfq_at_asof" if adj == "qfq" else "raw")
            )
            return [
                _make_bar_obj(
                    str(b["trade_date"]),
                    None,
                    b["open"],
                    b["high"],
                    b["low"],
                    b["close"],
                    float(b.get("vol_lots") if b.get("vol_lots") is not None else float(b.get("volume") or 0.0) / 100.0),
                    float(b.get("amount") or 0.0),
                )
                for b in (pack.get("bars") or [])
            ]

        if method == "index_daily_bars":
            ts = _glb_to_ts(args[0]) if args else ""
            count = max(1, int(kwargs.get("count") or (args[1] if len(args) > 1 else 40)))
            if ts.startswith("880008"):
                ser = md._query_index_880008_at(w_daily, limit=count)  # noqa: SLF001
                return [
                    {
                        "date8": norm_date8(r.get("date")),
                        "o": float(r.get("open") or r.get("close") or 0.0),
                        "h": float(r.get("high") or r.get("close") or 0.0),
                        "l": float(r.get("low") or r.get("close") or 0.0),
                        "c": float(r.get("close") or 0.0),
                        "amount": float(r.get("amount") or 0.0) or None,
                    }
                    for r in ser
                    if float(r.get("close") or 0.0) > 0
                ]
            bars = md.get_daily_bars(ts, w_daily, limit=count, adjust="raw")
            return [
                {"date8": b["trade_date"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"], "amount": b.get("amount")}
                for b in bars
            ]

        if method == "today_ticks":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return []
            pack = md.get_intraday_bars(ts, d8, as_of_time=hms, freq="auto")
            return [
                types.SimpleNamespace(
                    time_label=b["time"],
                    price=float(b["close"]),
                    volume=max(1, int(round(float(b.get("vol_lots") or 0.0)))),
                    side="B" if float(b["close"]) >= float(b["open"]) else "S",
                    order_count=1,
                    event_kind="trade",
                )
                for b in (pack.get("bars") or [])
            ]

        if method == "xdxr":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return []
            cas = md.get_corp_actions([ts], "19900101", w_daily)
            return [
                {
                    "date": str(ca["event_date"]),
                    "category": 1,
                    "type": "除权除息",
                    "fenhong": round(float(ca.get("c") or 0.0) * 10.0, 4),
                    "songzhuangu": round((float(ca.get("m") or 1.0) - 1.0) * 10.0, 4),
                    "peigu": None,
                    "peigujia": None,
                }
                for ca in cas
            ]

        if method == "free_float":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return None
            conn_a = _open_db(md, "amv_board.db")
            if conn_a is not None:
                try:
                    with contextlib.closing(conn_a):
                        row = conn_a.execute(
                            "SELECT sh FROM stock_state WHERE stock = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                            (ts.split(".")[0], date8_to_iso(w_daily)),
                        ).fetchone()
                        return float(row[0]) if row and row[0] else None
                except Exception:  # noqa: BLE001
                    return None
            return None

        return None

    def sim_panel_json(name: str, sim_ctx: SimContext) -> dict[str, Any] | None:
        d8 = norm_date8(sim_ctx.as_of_date)
        hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        if not d8:
            return None

        # 1. 优先命中历史归档 data/panel_v2/panel_history/<date>/<name>.json
        for arch_d in (w_daily, d8 if (parse_hhmm(hms) >= 1500 or sim_ctx.reveal) else ""):
            if arch_d:
                arch_file = _paths.PANEL_HISTORY_DIR / arch_d / f"{name}.json"
                doc = _read_json_ro(arch_file)
                if isinstance(doc, dict):
                    return doc

        # 2. 按契约重建可回放快照
        if name == "amv_regime_latest":
            reg_doc, _ = _rebuilt_regime_and_cap(md, sim_ctx)
            return reg_doc

        if name == "position_cap_latest":
            _, cap_doc = _rebuilt_regime_and_cap(md, sim_ctx)
            return cap_doc

        if name == "panic_breadth":
            raw = _read_json_ro(_paths.panel_path("panic_breadth"))
            if not isinstance(raw, dict):
                return None
            ser = [
                r for r in (raw.get("series") or [])
                if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= w_daily
            ]
            return {"meta": dict(raw.get("meta") or {}, replay_watermark=w_daily), "series": ser}

        if name == "index_flow_series_880008":
            raw = _read_json_ro(_paths.panel_path("index_flow_series_880008"))
            if not isinstance(raw, dict):
                return None
            ser = [
                r for r in (raw.get("series") or [])
                if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= w_daily
            ]
            latest = dict(ser[-1]) if ser else {}
            return {
                "meta": dict(raw.get("meta") or {}, last=(ser[-1]["date"] if ser else ""), n=len(ser), replay=True),
                "latest": latest,
                "series": ser,
            }

        if name == "amv_live_sector_track":
            raw = _read_json_ro(_paths.panel_path("amv_live_sector_track"))
            if not isinstance(raw, dict):
                return None
            src_dates = raw.get("dates")
            if not isinstance(src_dates, dict):
                return None
            cutoff_ts = f"{date8_to_iso(d8)} {hms}"
            sliced: dict[str, Any] = {}
            for dk, frames in src_dates.items():
                dk8 = norm_date8(dk)
                if not dk8 or dk8 > d8:
                    continue
                if dk8 < d8:
                    sliced[dk] = frames
                elif isinstance(frames, list):
                    sliced[dk] = [
                        fr for fr in frames
                        if isinstance(fr, dict) and str(fr.get("ts") or "") <= cutoff_ts
                    ]
            return {"meta": dict(raw.get("meta") or {}, replay=True, as_of=cutoff_ts), "dates": sliced}

        if name == "watchlist":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            if st is None:
                return _build_watchlist_doc_from_codes([], md)
            sb = _read_json_ro(_sandbox_watchlist_path(store, st["uid"]))
            if isinstance(sb, dict):
                return sb
            return _build_watchlist_doc_from_codes(list(st.get("watchlist") or []), md)

        if name == "watchlist_quotes":
            wl_doc = sim_panel_json("watchlist", sim_ctx) or {}
            codes = [
                str(it.get("code") or "")
                for it in (wl_doc.get("items") or [])
                if isinstance(it, dict) and it.get("kind", "stock") == "stock" and it.get("code")
            ]
            snap = sim_quotes("live_snapshot", sim_ctx, codes) or {}
            return {
                "meta": {"schema_version": "1.0.0", "source": "sim:replay"},
                "asof": f"{date8_to_iso(d8)} {hms}",
                "quotes": snap.get("quotes") or {},
            }

        # 其余覆写 _latest.json 一律返回 None，让 Core Fail-Closed 防剧透！
        return None

    def sim_state_json(name: str, sim_ctx: SimContext) -> dict[str, Any] | None:
        if name != "ui_notes":
            return None
        st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
        if st is None:
            return {"notes": []}
        doc = _read_json_ro(_sandbox_notes_path(store, st["uid"]))
        return doc if isinstance(doc, dict) else {"notes": []}

    def sim_write_sandbox(kind: str, name: str, payload: Any, sim_ctx: SimContext) -> Any:
        st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
        if st is None:
            return None
        uid = str(st["uid"])
        if name == "watchlist" and kind in ("panel_write", "panel_lock"):
            target = _sandbox_watchlist_path(store, uid)
            if kind == "panel_lock":
                return target
            if isinstance(payload, dict):
                atomic_write_json_file(target, payload, indent=2)
                codes = [
                    normalize_ts_code(str(it.get("code") or ""))
                    for it in (payload.get("items") or [])
                    if isinstance(it, dict) and it.get("kind", "stock") == "stock" and it.get("code")
                ]
                st["watchlist"] = [c for c in codes if c]
                store.save_universe(st)
                return target
            return None
        if name == "ui_notes" and kind == "state_write" and isinstance(payload, dict):
            target = _sandbox_notes_path(store, uid)
            atomic_write_json_file(target, payload, indent=2)
            return target
        return None

    def sim_kline_intraday_bar(ts_code: str, sim_ctx: SimContext) -> dict[str, Any]:
        d8 = norm_date8(sim_ctx.as_of_date)
        hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
        return md.get_bars_with_intraday_synthesis(ts_code, d8, hms, limit=120, adjust="qfq_at_asof")

    def sim_amv_live(_sim_ctx: SimContext) -> None:
        return None

    hooks = {
        "sim.clock_resolve": clock_resolve,
        "sim.quotes": sim_quotes,
        "sim.panel_json": sim_panel_json,
        "sim.state_json": sim_state_json,
        "sim.write_sandbox": sim_write_sandbox,
        "sim.kline_intraday_bar": sim_kline_intraday_bar,
        "sim.amv_live": sim_amv_live,
    }
    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        for hname, hfn in hooks.items():
            reg(hname, hfn)
    return hooks
