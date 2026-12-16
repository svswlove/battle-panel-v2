# -*- coding: utf-8 -*-
"""app/plugins/sim/replay.py · 模式三：全盘时光机战役引擎 + Core 0.4.0 可插拔钩子提供者。"""
from __future__ import annotations

import bisect
import contextlib
import datetime as _dt
import functools
import json
import threading
import types
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import SimContext, append_jsonl_line, atomic_write_json_file
from app.plugins.sim import analytics as _analytics
from app.plugins.sim import replay_preload as _preload
from app.plugins.sim.market_data import (
    BREADTH_CODES, INDEX_CODES_10, INDEX_NAMES, SimMarketData,
    build_instant_exec_bar, date8_to_iso, norm_date8, parse_hhmm,
)
from app.plugins.sim.matching import (
    apply_fill_to_state, calc_fees, calc_limit_prices, calc_pending_buy_fees,
    compute_available_qty, compute_equity, evaluate_cond_orders, execute_order,
    normalize_ts_code, price_decimals, roll_to_date, round_price,
    sync_frozen_fields, sync_position_fields, tick_size, universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str
from app.shared.ashare_matching import is_bar_in_trading_session, match_open_auction

__all__ = [
    "ACTIVE_REPLAY_PLUGINS", "DEFAULT_LOCKED_PLUGINS", "build_replay_session_payload",
    "flush_campaign", "get_active_replay", "get_windows_and_presets", "invalidate_fast_state",
    "jump_anomaly_campaign", "next_day_campaign", "register_sim_hooks", "reveal_campaign",
    "save_premarket_note", "start_campaign", "step_campaign", "stop_campaign",
    "sync_fast_state_to_disk", "update_replay_watchlist",
]

ACTIVE_REPLAY_PLUGINS: tuple[str, ...] = (
    "dashboard", "kline", "sector", "amv", "intraday", "thermometer",
    "watchlist", "review", "news", "alert", "selection", "sim", "paper",
)
DEFAULT_LOCKED_PLUGINS: list[str] = ["concept", "valuation", "ops", "daxiao"]
_TIER_LABELS: dict[str, str] = {"full_fidelity": "满血20日", "campaign_65d": "65日战役", "dojo_2y": "2年道场", "online_eltdx": "在线全历史"}
_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))
_FAST_LOCK = threading.RLock()
_FAST_STATE_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}
_FAST_DIRTY_STEPS: dict[str, int] = {}
_FAST_FLUSH_INTERVAL = 5
_SESSION_JUMP_TARGETS: frozenset[str] = frozenset({"09:25", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30", "15:00"})
_SANDBOX_FILES: dict[str, str] = {
    "watchlist": "watchlist.json", "ui_notes": "ui_notes.json", "alert_plan": "sim_alerts.json",
    "alert_flow": "sim_alert_flow.jsonl", "selection_pool": "selection_pool.json", "selection_filter": "selection_filter.json",
}
_read_json_ro = _preload._read_json_ro


def _sandbox_path(store: SimStore, uid: str, key: str) -> Path:
    return store.universe_dir(uid) / _SANDBOX_FILES[key]


def _clone_state(st: dict[str, Any]) -> dict[str, Any]:
    """轻量结构克隆回放态字典，避免每步对 600+ 条 equity_curve 做深拷贝。"""
    out = dict(st)
    if isinstance(pos := st.get("positions"), dict):
        out["positions"] = {k: (dict(v) if isinstance(v, dict) else v) for k, v in pos.items()}
    for lk in ("pending_orders", "cond_orders"):
        if isinstance(lst := st.get(lk), list):
            out[lk] = [dict(x) if isinstance(x, dict) else x for x in lst]
    if isinstance(wl := st.get("watchlist"), list):
        out["watchlist"] = list(wl)
    if isinstance(ec := st.get("equity_curve"), list):
        out["equity_curve"] = list(ec)
    if isinstance(meta := st.get("meta"), dict):
        meta_c = dict(meta)
        if isinstance(rm := meta.get("replay"), dict):
            rm_c = dict(rm)
            for rk in ("breakpoints", "day_history", "locked_plugins"):
                if isinstance(rm.get(rk), list):
                    rm_c[rk] = list(rm[rk])
            meta_c["replay"] = rm_c
        out["meta"] = meta_c
    return out


def _state_disk_mtime_ns(store: SimStore, uid: str) -> int:
    try:
        return int((store.universe_dir(uid) / "state.json").stat().st_mtime_ns)
    except OSError:
        return -1


def invalidate_fast_state(uid: str | None = None) -> None:
    """清理指定宇宙的 Turbo 内存态脏缓存。"""
    with _FAST_LOCK:
        if uid is None:
            _FAST_STATE_CACHE.clear()
            _FAST_DIRTY_STEPS.clear()
        else:
            _FAST_STATE_CACHE.pop(str(uid), None)
            _FAST_DIRTY_STEPS.pop(str(uid), None)


_invalidate_fast_state = invalidate_fast_state


def sync_fast_state_to_disk(store: SimStore, uid: str) -> bool:
    """将指定宇宙可能尚未落盘的 Turbo 脏态安全刷入磁盘。"""
    uid_s = str(uid or "").strip()
    if not uid_s:
        return False
    with universe_lock(uid_s), _FAST_LOCK:
        hit = _FAST_STATE_CACHE.pop(uid_s, None)
        _FAST_DIRTY_STEPS.pop(uid_s, None)
        if hit is None:
            return False
        cached_mtime, cached_st = hit
        if _state_disk_mtime_ns(store, uid_s) == cached_mtime and cached_st.get("mode") == "tm_campaign" and not cached_st.get("archived"):
            store.save_universe(cached_st)
            return True
    return False


def _resolve_replay_uid(store: SimStore, session_id: str | None = None) -> str | None:
    if session_id and session_id != "active":
        return str(session_id)
    uid = store.get_index().get("active_replay_id")
    return str(uid) if uid else None


def _locked_replay_uid(fn: Any) -> Any:
    """先解析时光机真实宇宙 uid，再持 universe_lock(uid) 串行化完整读改写事务。"""
    @functools.wraps(fn)
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        store_arg = args[0] if args else kwargs.get("store")
        sid = kwargs.get("session_id")
        uid = _resolve_replay_uid(store_arg, session_id=sid) if store_arg is not None else (str(sid) if sid else None)
        if uid:
            with universe_lock(uid):
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)
    return _wrapped


def _open_db(md: SimMarketData, name: str) -> Any | None:
    fn = getattr(getattr(md, "ctx", None), "db_read", None)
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
    ss = max(0, min(59, int(s[6:8]))) if (len(s) >= 8 and s[2] == ":" and s[5] == ":" and s[6:8].isdigit()) else 0
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def _to_stream_ts(date8: str, time_hms: str) -> int:
    d8, hms = norm_date8(date8), _norm_time_hms(time_hms, "15:00:00")
    if len(d8) != 8:
        return 0
    try:
        return int(_dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S").replace(tzinfo=_TZ_SH).timestamp())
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
    return ("intraday", "盘中推演") if t < "15:00:00" else ("closed", "已收盘")


def _live_quote_phase(hms: str) -> str:
    hm = parse_hhmm(hms)
    return "post_close" if hm >= 1500 else ("pre_open" if hm < 925 else "intraday")


def _elapsed_trading_minutes(hms_or_hm: Any) -> int:
    hm = parse_hhmm(hms_or_hm)
    if hm < 930:
        return 0
    if hm <= 1130:
        return max(1, (hm // 100 - 9) * 60 + (hm % 100 - 30))
    if hm < 1300:
        return 120
    return 240 if hm >= 1500 else min(240, 120 + (hm // 100 - 13) * 60 + (hm % 100))


def _in_win(d8: str, win: dict[str, Any]) -> bool:
    return bool(win.get("available") and win.get("start") and win.get("end") and win["start"] <= d8 <= win["end"])


def _classify_date_tier(date8: str, windows: dict[str, Any]) -> tuple[str, str, bool, bool]:
    d8 = norm_date8(date8)
    src = windows.get("sources") or {}
    has_news = _in_win(d8, src.get("news") or {})
    has_rev = _in_win(d8, src.get("daily_review") or {})
    if _in_win(d8, windows.get("full_fidelity") or {}):
        return "full_fidelity", _TIER_LABELS["full_fidelity"], True, True
    if _in_win(d8, windows.get("campaign_65d") or {}):
        return "campaign_65d", _TIER_LABELS["campaign_65d"], has_news, True
    if _in_win(d8, windows.get("dojo_2y") or {}):
        return "dojo_2y", _TIER_LABELS["dojo_2y"], has_news, has_rev
    if (windows.get("online_eltdx") or {}).get("available"):
        return "online_eltdx", _TIER_LABELS["online_eltdx"], has_news, has_rev
    return "dojo_2y", _TIER_LABELS["dojo_2y"], has_news, has_rev


def _next_trading_date(md: SimMarketData, cur_date8: str) -> str:
    d8 = norm_date8(cur_date8)
    if nxt := md.next_trading_date(d8):
        return nxt
    conn = _open_db(md, "track_pool.db")
    if conn is not None:
        try:
            with contextlib.closing(conn):
                for tbl in ("sentiment", "kline"):
                    row = conn.execute(f"SELECT MIN(trade_date) FROM {tbl} WHERE trade_date > ?", (d8,)).fetchone()
                    if row and row[0]:
                        return norm_date8(row[0])
        except Exception:  # noqa: BLE001
            pass
    return ""


def _build_watchlist_doc_from_codes(codes: list[str], md: SimMarketData) -> dict[str, Any]:
    ts_now = now_str()
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for idx, raw in enumerate(codes or []):
        ts = normalize_ts_code(str(raw or ""))
        if ts and ts not in seen:
            seen.add(ts)
            items.append({
                "kind": "stock", "code": ts, "name": md.get_stock_name(ts) or ts,
                "added_at": ts_now, "order": idx, "group": "stock_default",
            })
    return {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "updated_at": ts_now, "source": "sim_replay"},
        "groups": [
            {"id": "stock_default", "name": "战役自选", "kind": "stock", "order": 0},
            {"id": "sector_default", "name": "板块", "kind": "sector", "order": 100},
        ],
        "items": items,
    }


def _empty_sim_alerts_doc(d8: str, hms: str) -> dict[str, Any]:
    ts_str = f"{date8_to_iso(d8)} {hms}" if d8 else now_str()
    return {
        "meta": {
            "schema_version": 2, "persistent": True, "trade_date": d8,
            "channels": {"page": True, "sound": True, "qq": False, "auto_pause": True},
            "created_at": ts_str, "updated_at": ts_str, "generated_at": ts_str, "source": "sim:replay",
        },
        "plans": [],
    }


def _normalize_sim_alerts_doc(raw: Any, d8: str, hms: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("plans"), list):
        return _empty_sim_alerts_doc(d8, hms)
    doc = dict(raw)
    doc["plans"] = [dict(p) if isinstance(p, dict) else p for p in raw["plans"]]
    meta = dict(raw.get("meta") or {})
    meta.setdefault("schema_version", 2)
    meta["persistent"] = True
    meta.setdefault("trade_date", d8)
    ch = meta.get("channels") if isinstance(meta.get("channels"), dict) else {}
    meta["channels"] = {
        "page": bool(ch.get("page", True)), "sound": bool(ch.get("sound", True)),
        "qq": False, "auto_pause": bool(ch.get("auto_pause", True)),
    }
    doc["meta"] = meta
    return doc


def _load_sim_alerts(store: SimStore, uid: str, d8: str, hms: str) -> dict[str, Any]:
    return _normalize_sim_alerts_doc(_read_json_ro(_sandbox_path(store, uid, "alert_plan")), d8, hms)


def _read_sim_alert_flow(store: SimStore, uid: str, *, n: int = 200, trade_date: str | None = None) -> list[dict[str, Any]]:
    path = _sandbox_path(store, uid, "alert_flow")
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out, limit, want_td = [], max(1, int(n or 200)), (norm_date8(trade_date) if trade_date else "")
    for ln in reversed(lines):
        if not (s := ln.strip()):
            continue
        try:
            rec = json.loads(s)
        except ValueError:
            continue
        if isinstance(rec, dict) and (not want_td or norm_date8(rec.get("trade_date")) == want_td):
            out.append(rec)
            if len(out) >= limit:
                break
    return out


# ------------------------------------------------------------ 窗口与预设战役生成


def get_windows_and_presets(md: SimMarketData) -> dict[str, Any]:
    """探测本地三大历史窗口 + 纯在线 eltdx，并自动生成经典预设战役。"""
    windows = md.detect_data_windows()
    ff, c65, d2y = windows.get("full_fidelity") or {}, windows.get("campaign_65d") or {}, windows.get("dojo_2y") or {}
    all_dates = md.list_trading_dates()
    sent_by_date: dict[str, dict[str, Any]] = {}
    if (conn_tp := _open_db(md, "track_pool.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn_tp):
            if not all_dates:
                all_dates = [d for (r0,) in conn_tp.execute("SELECT DISTINCT trade_date FROM sentiment ORDER BY trade_date ASC").fetchall() if (d := norm_date8(r0))]
            cur = conn_tp.execute("SELECT trade_date, stage, zt_total, dt_total, height, up_cnt, down_cnt FROM sentiment WHERE ts='close' ORDER BY trade_date DESC LIMIT 200")
            cols = [d[0] for d in (cur.description or [])]
            for row in cur.fetchall():
                rec = dict(zip(cols, row))
                if d8 := norm_date8(rec.get("trade_date")):
                    sent_by_date[d8] = rec

    amv_chg: list[tuple[str, float]] = []
    if (conn_amv := _open_db(md, "amv_board.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn_amv):
            rows = list(reversed(conn_amv.execute("SELECT date, total FROM daily_total ORDER BY date DESC LIMIT 120").fetchall()))
            amv_chg = [(norm_date8(rows[i][0]), (float(rows[i][1] or 0.0) / pv - 1.0) * 100.0) for i in range(1, len(rows)) if (pv := float(rows[i - 1][1] or 0.0)) > 0]

    presets, used_dates = [], set()

    def _add(pid: str, title: str, subtitle: str, d8: str, days: int, tags: list[str]) -> None:
        if not (d8 := norm_date8(d8)) or d8 in used_dates:
            return
        tier, tlabel, has_news, has_rev = _classify_date_tier(d8, windows)
        srow = sent_by_date.get(d8) or {}
        used_dates.add(d8)
        presets.append({
            "id": pid, "title": title, "subtitle": subtitle, "start_date": d8, "start_date_iso": date8_to_iso(d8),
            "campaign_days": days, "data_tier": tier, "tier_label": tlabel, "tags": tags,
            "sentiment_stage": str(srow.get("stage") or ""), "zt_total": srow.get("zt_total"), "dt_total": srow.get("dt_total"),
            "has_news": has_news, "has_review": has_rev,
        })

    if ff.get("available") and (ff_dates := [d for d in all_dates if ff["start"] <= d <= ff["end"]]):
        idx_r = max(0, len(ff_dates) - 5)
        _add("ff_recent_5d", "满血近端五日战役", "全要素 20 日窗口内（含时间戳快讯 + 日复盘 + 1m/5m），沉浸式连续 5 日实战推演。", ff_dates[idx_r], min(5, max(1, len(ff_dates) - idx_r)), ["满血20日", "含快讯", "综合实战"])
        if ff_sents := [(d, sent_by_date[d]) for d in ff_dates if d in sent_by_date]:
            hi_zt = max(ff_sents, key=lambda x: float(x[1].get("zt_total") or 0.0))
            lo_zt = min(ff_sents, key=lambda x: float(x[1].get("zt_total") or 999.0))
            _add("ff_climax_turn", "近端高潮分歧转折", f"涨停 {int(hi_zt[1].get('zt_total') or 0)} 家高潮窗口切入，考验高位兑现与分歧承接。", hi_zt[0], 5, ["满血20日", "高潮分歧"])
            _add("ff_ice_rebound", "近端冰点情绪修复", f"涨停仅 {int(lo_zt[1].get('zt_total') or 0)} 家低位切入，考验恐慌控仓与次日反核节奏。", lo_zt[0], 5, ["满血20日", "冰点反核"])

    scope = c65 if c65.get("available") else (d2y if d2y.get("available") else {})
    if (scope_lo := scope.get("start")) and (scope_hi := scope.get("end")):
        if scoped_amv := [(d, chg) for d, chg in amv_chg if scope_lo <= d <= scope_hi]:
            big_drop, big_surge = min(scoped_amv, key=lambda x: x[1]), max(scoped_amv, key=lambda x: x[1])
            _add("c65_amv_shock", "活跃市值剧震逃生战", f"全市场 AMV 单日异动 {big_drop[1]:+.2f}%，检验三道门风控与次日修复应对。", big_drop[0], 5, ["65日战役", "AMV剧震", "风控"])
            _add("c65_amv_surge", "主线放量进攻战", f"全市场 AMV 单日拉升 {big_surge[1]:+.2f}%，检验主线启动追击与持仓格局。", big_surge[0], 5, ["65日战役", "放量进攻"])
        if len(presets) < 6 and (scoped_s := [(d, s) for d, s in sent_by_date.items() if scope_lo <= d <= scope_hi]):
            peak_dt = max(scoped_s, key=lambda x: float(x[1].get("dt_total") or 0.0))
            _add("c65_panic_peak", "跌停潮退潮防御战", f"跌停 {int(peak_dt[1].get('dt_total') or 0)} 家极端退潮窗口，主练空仓克制与冰点抄底。", peak_dt[0], 5, ["65日战役", "退潮防御"])

    if not presets and all_dates:
        for i, d8 in enumerate((all_dates[-10:] if len(all_dates) > 10 else all_dates)[:4]):
            _add(f"auto_day_{i + 1}", f"历史战役 {date8_to_iso(d8)}", "基于历史 1m/日线行情的多日连续推演。", d8, min(5, max(1, len(all_dates) - all_dates.index(d8))), ["历史回放"])
    return {"windows": windows, "presets": presets[:6], "active_plugins": list(ACTIVE_REPLAY_PLUGINS), "locked_plugins": list(DEFAULT_LOCKED_PLUGINS)}


# ------------------------------------------------------------ 会话视图装配


def _mark_prices_for_state(state: dict[str, Any], md: SimMarketData) -> dict[str, float]:
    uid, d8, hms = str(state.get("uid") or "default"), str(state.get("trade_date") or ""), str(state.get("sim_time") or "08:30:00")
    out: dict[str, float] = {}
    for code, pos in (state.get("positions") or {}).items():
        if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0:
            px = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=5, adjust="raw", session_id=uid).get("last_price")
            if px is not None and float(px) > 0:
                out[code] = float(px)
    return out


def build_replay_session_payload(
    state: dict[str, Any], store: SimStore, md: SimMarketData,
    *, refresh_marks: bool = True, marks: dict[str, float] | None = None,
) -> dict[str, Any]:
    """构造严格对齐 app/web/shell_sim.js 的时光机活跃会话载荷。"""
    uid, rm = str(state["uid"]), (state.get("meta") or {}).get("replay") or {}
    d8, hms = norm_date8(state.get("trade_date")), _norm_time_hms(state.get("sim_time"), "08:30:00")
    revealed = bool(rm.get("revealed", False))
    phase, phase_label = _phase_of(hms, revealed)
    tier = str(rm.get("data_tier") or "campaign_65d")
    tier_label = str(rm.get("tier_label") or _TIER_LABELS.get(tier, "时光回放"))
    locked = [p for p in (rm.get("locked_plugins") or DEFAULT_LOCKED_PLUGINS) if p not in ("alert", "selection", "event")]

    eff_marks = marks if marks is not None else (_mark_prices_for_state(state, md) if refresh_marks else {})
    positions_list = [
        {
            "ts_code": code, "name": pos.get("name") or md.get_stock_name(code) or code,
            "qty": (qty := int(pos["qty"])), "available_qty": compute_available_qty(pos, d8, code),
            "avg_cost": round(avg_cost := float(pos.get("avg_cost") or 0.0), 3),
            "last_price": round(last_p := (eff_marks.get(code) or float(pos.get("last_price") or avg_cost)), 3),
            "market_value": round(qty * last_p, 2), "pnl": round((last_p - avg_cost) * qty, 2),
            "pnl_pct": round((last_p / avg_cost - 1.0) * 100.0, 2) if avg_cost > 0 else 0.0,
            "stop_loss_1r": pos.get("stop_loss_1r"),
        }
        for code, pos in (state.get("positions") or {}).items()
        if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0
    ]
    eq = compute_equity(state, eff_marks or None)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    day_start_eq = float(rm.get("day_start_equity") or init_cash)
    day_pnl_pct = round((eq["equity"] / day_start_eq - 1.0) * 100.0, 2) if day_start_eq > 0 else ret_pct
    pos_cnt = len(positions_list)

    wl_codes = list(state.get("watchlist") or [])
    wl_rows = []
    for code in wl_codes:
        if ts := normalize_ts_code(str(code)):
            pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=3, adjust="raw", session_id=uid) if refresh_marks else {}
            lp, pc = pack.get("last_price"), pack.get("prev_close")
            wl_rows.append({"code": ts, "name": md.get_stock_name(ts) or ts, "last": lp, "pct": round((float(lp) / float(pc) - 1.0) * 100.0, 2) if (lp and pc and float(pc) > 0) else None})

    day_index, campaign_days = int(rm.get("day_index") or 1), int(rm.get("campaign_days") or 5)
    has_next = bool(_next_trading_date(md, d8))
    pm_notes = state.get("premarket_notes") or {}
    acct = {
        "initial_cash": round(init_cash, 2), "equity": eq["equity"], "nav": eq["equity"],
        "cash": eq["cash"], "market_value": eq["market_value"], "day_pnl_pct": day_pnl_pct,
        "pnl_pct": ret_pct, "return_pct": ret_pct, "position_count": pos_cnt,
        "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
    }
    return {
        "session_id": uid, "uid": uid, "name": str(state.get("name") or uid), "mode": "tm_campaign",
        "as_of_date": d8, "as_of_date_iso": date8_to_iso(d8), "as_of_time": hms, "trade_date": d8, "sim_time": hms,
        "phase": phase, "phase_label": phase_label, "reveal": revealed, "revealed": revealed,
        "can_next_day": revealed and has_next and day_index < campaign_days, "has_next_trading_day": has_next,
        "data_tier": tier, "window_tier": tier, "tier_label": tier_label, "window_label": tier_label,
        "locked_plugins": locked, "news_available": bool(rm.get("news_available", False)), "review_available": bool(rm.get("review_available", False)),
        "start_date": str(rm.get("start_date") or d8), "day_index": day_index, "campaign_days": campaign_days,
        "equity": eq["equity"], "nav": eq["equity"], "cash": eq["cash"], "market_value": eq["market_value"],
        "pnl_pct": ret_pct, "return_pct": ret_pct, "day_pnl_pct": day_pnl_pct,
        "pos_count": pos_cnt, "position_count": pos_cnt, "positions": positions_list, "account": acct,
        "watchlist": wl_rows, "watchlist_codes": wl_codes,
        "premarket_note": pm_notes.get(d8) if isinstance(pm_notes, dict) else None,
        "breakpoints": list(rm.get("breakpoints") or []), "day_history": list(rm.get("day_history") or []),
        "reveal_data": rm.get("reveal_data") if revealed else None, "preload": _preload.get_preload_status(uid),
    }


def _resolve_replay_state(store: SimStore, session_id: str | None = None) -> dict[str, Any] | None:
    uid_hint = _resolve_replay_uid(store, session_id=session_id)
    if not uid_hint:
        return None
    with _FAST_LOCK:
        if (hit := _FAST_STATE_CACHE.get(uid_hint)) is not None:
            cached_mtime, cached_st = hit
            if _state_disk_mtime_ns(store, uid_hint) == cached_mtime and cached_st.get("mode") == "tm_campaign" and not cached_st.get("archived"):
                return _clone_state(cached_st)
            _FAST_STATE_CACHE.pop(uid_hint, None)
            _FAST_DIRTY_STEPS.pop(uid_hint, None)
    st = store.get_universe(uid_hint)
    return st if (st and st.get("mode") == "tm_campaign" and not st.get("archived")) else None


def _require_replay_state(store: SimStore, session_id: str | None = None) -> dict[str, Any]:
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    return st


def get_active_replay(store: SimStore, md: SimMarketData, session_id: str | None = None) -> dict[str, Any] | None:
    st = _resolve_replay_state(store, session_id=session_id)
    return build_replay_session_payload(st, store, md) if st is not None else None


# ------------------------------------------------------------ 四幕剧战役控制流


def start_campaign(
    store: SimStore, md: SimMarketData, *, start_date: str, campaign_days: int = 5,
    initial_cash: float = DEFAULT_INITIAL_CASH, name: str | None = None,
    watchlist: list[str] | None = None, preload_half: str = "full",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """第一幕：启动多日全盘时光机战役（默认停在 08:30:00 盘前晨读，并预热当日全景缓存）。"""
    d8 = norm_date8(start_date)
    if not d8:
        raise ValueError(f"非法起始日期: {start_date!r}（需 YYYYMMDD）")

    if (prev_active := store.get_active_universe("replay")) is not None:
        prev_uid = str(prev_active.get("uid") or "")
        with universe_lock(prev_uid):
            _invalidate_fast_state(prev_uid)
            md.clear_mem_cache(prev_uid)
            _preload.clear_session_preload(prev_uid)

    tier, tier_label, has_news, has_rev = _classify_date_tier(d8, md.detect_data_windows())
    wl_codes = list(dict.fromkeys(
        ts for raw in (watchlist or []) if isinstance(watchlist, list) and (ts := normalize_ts_code(str(raw or "")))
    ))
    if not wl_codes and (prev_d8 := md.prev_trading_date(d8)) and (conn_amv := _open_db(md, "amv_board.db")) is not None:
        try:
            with contextlib.closing(conn_amv):
                rows = conn_amv.execute("SELECT stock_code FROM stock_top WHERE date = ? ORDER BY amt DESC LIMIT 5", (date8_to_iso(prev_d8),)).fetchall()
                wl_codes = list(dict.fromkeys(ts for (sc,) in rows if (ts := normalize_ts_code(str(sc or "")))))
        except Exception:  # noqa: BLE001
            pass

    replay_meta = {
        "start_date": d8, "campaign_days": max(1, min(30, int(campaign_days or 5))), "day_index": 1,
        "revealed": False, "data_tier": tier, "tier_label": tier_label,
        "news_available": has_news, "review_available": has_rev,
        "locked_plugins": list(DEFAULT_LOCKED_PLUGINS), "day_start_equity": round(float(initial_cash), 2),
        "breakpoints": [], "day_history": [], "reveal_data": None,
    }
    state = store.create_universe(
        name=str(name or f"时光战役 {date8_to_iso(d8)}").strip(),
        mode="tm_campaign", initial_cash=initial_cash, trade_date=d8, sim_time="08:30:00",
        meta={"replay": replay_meta}, set_active=True,
    )
    state["watchlist"] = wl_codes
    state = store.save_universe(state)
    uid = str(state["uid"])
    _invalidate_fast_state(uid)
    atomic_write_json_file(_sandbox_path(store, uid, "watchlist"), _build_watchlist_doc_from_codes(wl_codes, md), indent=2)

    try:
        _preload.preload_replay_day(store, md, uid, d8, half=preload_half, watch_codes=wl_codes, wait_budget_s=5.0)
    except Exception:  # noqa: BLE001
        try:
            md.prewarm_day(uid, d8, watch_codes=wl_codes)
        except Exception:  # noqa: BLE001
            pass

    return build_replay_session_payload(state, store, md), state


@_locked_replay_uid
def save_premarket_note(
    store: SimStore, md: SimMarketData, *, session_id: str | None = None,
    lines: list[str] | None = None, note: str | None = None, content: Any = None,
) -> dict[str, Any]:
    """保存当日盘前 3 行预判卡。"""
    st = _require_replay_state(store, session_id=session_id)
    payload: Any = content
    if payload is None:
        if isinstance(lines, list):
            clean_lines = [str(x or "").strip() for x in lines[:5]]
            payload = {"lines": clean_lines, "text": "\n".join(x for x in clean_lines if x)}
        else:
            txt = str(note or "").strip()
            payload = {"lines": [x.strip() for x in txt.splitlines() if x.strip()][:5], "text": txt}
    updated = store.save_premarket_note(st["uid"], str(st["trade_date"]), payload)
    _invalidate_fast_state(st["uid"])
    return {
        "premarket_note": (updated.get("premarket_notes") or {}).get(str(updated["trade_date"])),
        "session": build_replay_session_payload(updated, store, md, refresh_marks=False),
    }


def _compute_next_replay_time(
    cur_time: str, *, minutes: int | None = None, target_time: str | None = None, step: str | None = None,
) -> str:
    cur_hm = parse_hhmm(cur_time)
    if 1130 < cur_hm < 1300:
        cur_hm = 1300
    s = str(step or "").strip().lower()
    s_hhmm = s[:5] if len(s) >= 5 and s[2:3] == ":" else s
    if target_time or s_hhmm in _SESSION_JUMP_TARGETS or s in ("close", "15:00", "15:00:00"):
        if s in ("close", "15:00", "15:00:00") and not target_time:
            return "15:00:00"
        raw_tgt = max(830, min(1500, parse_hhmm(target_time or s_hhmm)))
        tgt = max(cur_hm, raw_tgt)
        if 1130 < tgt < 1300:
            tgt = 1300 if cur_hm >= 1130 else 1130
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00"

    delta = minutes if minutes is not None else (int(s[:-1].lstrip("+")) if s.endswith("m") and s[:-1].lstrip("+").isdigit() else 15)
    delta = max(1, int(delta))
    if cur_hm < 925:
        return "09:25:00"
    if cur_hm < 930:
        return "09:30:00"
    cont = (cur_hm // 100 - 9) * 60 + (cur_hm % 100 - 30) if cur_hm <= 1130 else (120 + (cur_hm // 100 - 13) * 60 + (cur_hm % 100))
    nxt = min(240, cont + delta)
    hh, mm = divmod((570 + nxt) if nxt <= 120 else (780 + nxt - 120), 60)
    return f"{hh:02d}:{mm:02d}:00"


# ------------------------------------------------------------ 回放实时模拟预警与断点评估

_CMP_OPS: dict[str, Any] = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "==": lambda a, b: abs(a - b) <= 1e-6,
    "!=": lambda a, b: abs(a - b) > 1e-6,
}


def _cmp_op(val: float, op: str, thr: float) -> bool:
    fn = _CMP_OPS.get(op)
    return bool(fn(val, thr)) if fn is not None else False


def _in_alert_window(hhmm_str: str, window: Any) -> bool:
    w = str(window or "").strip()
    if "-" not in w:
        return True
    lo, hi = (p.strip()[:5] for p in w.split("-", 1))
    return (lo <= hhmm_str <= hi) if (len(lo) == 5 and len(hi) == 5) else True


def _extract_alert_terms(plan: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    cond = plan.get("condition")
    if isinstance(cond, dict) and isinstance(cond.get("terms"), list) and cond["terms"]:
        return str(cond.get("logic") or "AND").upper(), [t for t in cond["terms"] if isinstance(t, dict)]
    kind = str(plan.get("kind") or "").upper()
    val = plan.get("value") if plan.get("value") is not None else plan.get("target")
    if not kind or val is None:
        return "AND", []
    code, op = str(plan.get("code") or plan.get("ts_code") or "").strip(), str(plan.get("op") or "").strip()
    fv = float(val)
    if kind in ("MA_BELOW", "MA_ABOVE"):
        return "AND", [{"metric": "price_vs_line", "code": code, "line": str(plan.get("line") or plan.get("ma") or "ma5"),
                        "op": op or ("<" if kind == "MA_BELOW" else ">"), "value": 0.0}]
    flat_map = {
        "PRICE_ABOVE": ("stock_price", code, ">="),
        "PRICE_BELOW": ("stock_price", code, "<="),
        "CHANGE_PCT": ("change_pct", code, ">=" if fv >= 0 else "<="),
        "INDEX_PCT_BELOW": ("index_pct", code or "880008.SH", "<"),
        "INDEX_PRICE_BELOW": ("index_price", code or "880008.SH", "<"),
    }
    if spec := flat_map.get(kind):
        return "AND", [{"metric": spec[0], "code": spec[1], "op": op or spec[2], "value": fv}]
    return "AND", []


def _compute_line_ref(
    md: SimMarketData, code: str, d8: str, line_kind: str, cur_close: float,
    *, session_id: str, hist_cache: dict[str, list[float]],
) -> float | None:
    if code not in hist_cache:
        bars = md.get_daily_bars(code, d8, limit=160, adjust="qfq_at_asof", strict_before=True, session_id=session_id)
        hist_cache[code] = [float(b["close"]) for b in bars if float(b.get("close") or 0) > 0]
    closes = hist_cache[code] + ([cur_close] if cur_close > 0 else [])
    if not closes:
        return None
    lk = str(line_kind or "").lower()
    if lk.startswith("ma") and lk[2:].isdigit():
        n = int(lk[2:])
        return sum(closes[-n:]) / float(n) if (n > 0 and len(closes) >= n) else None
    if lk in ("yellow", "white"):
        y_ser, w_ser = md._yellow_white(closes)  # noqa: SLF001
        ser = y_ser if lk == "yellow" else w_ser
        return float(ser[-1]) if (ser and ser[-1] is not None) else None
    return None


def _scan_sim_alerts(
    store: SimStore, md: SimMarketData, uid: str, d8: str, prev_hms: str, target_hms: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """扫描 (prev_hms, target_hms] 内所有候选命中的模拟预警，按最早触发时刻升序返回。"""
    doc = _load_sim_alerts(store, uid, d8, target_hms)
    plans = [p for p in (doc.get("plans") or []) if isinstance(p, dict) and p.get("enabled") is not False and str(p.get("state") or "PENDING").upper() in ("PENDING", "MONITORING")]
    prev_hm, tgt_hm = parse_hhmm(prev_hms), parse_hhmm(target_hms)
    if not plans or tgt_hm <= prev_hm:
        return doc, []
    needed_codes = {c for p in plans for t in _extract_alert_terms(p)[1] if (c := normalize_ts_code(str(t.get("code") or "")))}
    if needed_codes:
        md.mem_cache.batch_load_1m_days(uid, sorted(needed_codes), [d8])

    bars_by_code, bar_hms_by_code, bar_idx, day_low_idx, prev_close_by_code, hist_cache, all_hms = {}, {}, {}, {}, {}, {}, set()
    for c in needed_codes:
        pack = md.get_intraday_bars(c, d8, as_of_time=tgt_hm, freq="auto", session_id=uid)
        blist = list(pack.get("bars") or [])
        bars_by_code[c] = blist
        hist = md.get_daily_bars(c, d8, limit=1, adjust="raw", strict_before=True, session_id=uid)
        prev_close_by_code[c] = float(hist[-1]["raw_close"]) if hist else (float(pack["prev_close"]) if pack.get("prev_close") else None)
        cmap, dlmap, hms_c, run_low = {}, {}, [], float("inf")
        for b in blist:
            hm, lo = int(b["hhmm"]), float(b["low"])
            if lo > 0:
                run_low = min(run_low, lo)
            cmap[hm], dlmap[hm] = b, (run_low if run_low < float("inf") else lo)
            hms_c.append(hm)
            if prev_hm < hm <= tgt_hm:
                all_hms.add(hm)
        bar_idx[c], day_low_idx[c], bar_hms_by_code[c] = cmap, dlmap, hms_c
    if not all_hms:
        return doc, []

    hits, hit_dp_ids = [], set()
    for hm in sorted(all_hms):
        hhmm_str = f"{hm // 100:02d}:{hm % 100:02d}"
        for p in plans:
            dp_id = str(p.get("dp_id") or "")
            if not dp_id or dp_id in hit_dp_ids or not _in_alert_window(hhmm_str, p.get("window")):
                continue
            logic, terms = _extract_alert_terms(p)
            if not terms:
                continue
            results, trig_vals, first_code, first_price = [], [], "", None
            for t in terms:
                metric, op, thr = str(t.get("metric") or "").lower(), str(t.get("op") or "<"), float(t.get("value") or 0.0)
                c = normalize_ts_code(str(t.get("code") or "880008.SH"))
                first_code = first_code or c
                b = (bar_idx.get(c) or {}).get(hm)
                if b is None and (hms_c := bar_hms_by_code.get(c)) and (pos := bisect.bisect_right(hms_c, hm) - 1) >= 0:
                    b = bars_by_code[c][pos]
                if b is None:
                    results.append(False)
                    continue
                h, l, cl = float(b["high"]), float(b["low"]), float(b["close"])
                first_price = cl if first_price is None else first_price
                probe = h if op in (">", ">=") else (l if op in ("<", "<=") else cl)
                actual: float | None = None
                if metric in ("stock_price", "index_price"):
                    actual = probe
                elif metric == "day_low":
                    dl = (day_low_idx.get(c) or {}).get(hm, l)
                    actual = ((dl - ref) if (ref := _compute_line_ref(md, c, d8, str(t["line"]), cl, session_id=uid, hist_cache=hist_cache)) is not None else None) if t.get("line") else dl
                elif metric in ("change_pct", "index_pct") and (pc := prev_close_by_code.get(c)) and pc > 0:
                    actual = round((probe / pc - 1.0) * 100.0, 4)
                elif metric == "price_vs_line" and (ref := _compute_line_ref(md, c, d8, str(t.get("line") or "ma5"), cl, session_id=uid, hist_cache=hist_cache)) is not None:
                    actual = round(probe - ref, 4)
                elif metric == "breadth_up":
                    td_br = md.get_breadth_880_replay(d8, hhmm_str, session_id=uid).get("today") or {}
                    if td_br.get("up") is not None and td_br.get("total"):
                        actual = round(float(td_br["up"]) / float(td_br["total"]) * 100.0, 2)
                ok = actual is not None and _cmp_op(actual, op, thr)
                results.append(ok)
                if ok:
                    trig_vals.append({"metric": metric, "code": c, "op": op, "threshold": thr, "actual": round(float(actual), 4)})
            if results and (all(results) if logic == "AND" else any(results)):
                hit_dp_ids.add(dp_id)
                theme = str(p.get("theme") or dp_id)
                hits.append({
                    "hhmm": hm, "time": hhmm_str, "time_hms": f"{hhmm_str}:00", "dp_id": dp_id,
                    "kind": str(p.get("kind") or ""), "code": first_code, "ts_code": first_code,
                    "theme": theme, "severity": str(p.get("severity") or "notify"),
                    "price": first_price, "trigger_values": trig_vals, "detail": f"🔔 预警命中 [{hhmm_str}] {theme}",
                })
    return doc, hits


def _commit_sim_alert_hits(store: SimStore, uid: str, d8: str, doc: dict[str, Any], hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not hits:
        return []
    iso, by_dp, changed = date8_to_iso(d8), {h["dp_id"]: h for h in hits}, False
    for p in doc.get("plans") or []:
        if not isinstance(p, dict) or (hit := by_dp.get(dp_id := str(p.get("dp_id") or ""))) is None:
            continue
        prev_state, hit_ts = str(p.get("state") or "PENDING"), f"{iso} {hit['time_hms']}"
        p.update({
            "state": "HIT", "state_since": hit_ts, "updated_at": hit_ts,
            "last_hit": {"ts": hit_ts, "trade_date": d8, "time": hit["time"], "price": hit.get("price"), "trigger_values": hit.get("trigger_values") or []},
        })
        changed = True
        append_jsonl_line(
            _sandbox_path(store, uid, "alert_flow"),
            json.dumps({
                "ts": hit_ts, "trade_date": d8, "dp_id": dp_id, "theme": p.get("theme") or "",
                "from": prev_state, "to": "HIT", "reason": hit["detail"], "exit": p.get("exit") or "L2",
                "by": "sim_replay", "trigger_values": hit.get("trigger_values") or [],
                "delivery": {"silent": False, "status": "confirmed", "status_cn": "已确认", "sim": True},
            }, ensure_ascii=False),
        )
    if changed:
        last_ts = f"{iso} {hits[-1]['time_hms']}"
        meta = doc.setdefault("meta", {})
        meta["updated_at"] = meta["generated_at"] = last_ts
        meta.setdefault("channels", {})["qq"] = False
        atomic_write_json_file(_sandbox_path(store, uid, "alert_plan"), doc, indent=2)
    return hits


def _collect_monitored_codes(state: dict[str, Any], *, alerts_doc: dict[str, Any] | None = None) -> list[str]:
    raw_pool = list((state.get("positions") or {}).keys()) + list(state.get("watchlist") or [])
    for co in (state.get("cond_orders") or []):
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE":
            raw_pool.append(co.get("ts_code") or "")
    if isinstance(alerts_doc, dict):
        for p in (alerts_doc.get("plans") or []):
            if isinstance(p, dict) and p.get("enabled") is not False:
                raw_pool.extend(t.get("code") or "" for t in _extract_alert_terms(p)[1])
    return list(dict.fromkeys(ts for c in raw_pool if (ts := normalize_ts_code(str(c or "")))))


def _scan_breakpoints(
    state: dict[str, Any], md: SimMarketData, d8: str, prev_hms: str, target_hms: str,
) -> tuple[int | None, list[dict[str, Any]]]:
    """扫描 (prev_hms, target_hms] 区间异动断点：5m 脉冲>=3%、涨跌停/开板、条件单、快讯。"""
    prev_hm, tgt_hm = parse_hhmm(prev_hms), parse_hhmm(target_hms)
    if tgt_hm <= prev_hm:
        return None, []
    uid = str(state.get("uid") or "default")
    monitored = _collect_monitored_codes(state)
    events: list[dict[str, Any]] = []

    def _ev(hm: int, t_lbl: str, kind: str, code: str, name: str, detail: str, **extra: Any) -> None:
        events.append({"hhmm": hm, "time": t_lbl, "kind": kind, "ts_code": code, "name": name, "detail": detail, **extra})

    for code in monitored[:20]:
        name = md.get_stock_name(code) or code
        hist = md.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=uid)
        prev_c = float(hist[-1]["raw_close"]) if hist else None
        lim_up, lim_dn = calc_limit_prices(prev_c, code, name) if (prev_c and prev_c > 0) else (None, None)
        eps = tick_size(code) * 0.5
        all_bars = md.get_intraday_bars(code, d8, as_of_time=tgt_hm, freq="auto", session_id=uid).get("bars") or []
        prev_bar = next((b for b in reversed(all_bars) if int(b["hhmm"]) <= prev_hm), None)
        was_sealed_up = bool(prev_bar and lim_up and float(prev_bar["close"]) >= lim_up - eps)
        active_conds = [
            co for co in (state.get("cond_orders") or [])
            if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
            and normalize_ts_code(str(co.get("ts_code") or "")) == code
        ]
        for b in all_bars:
            hm = int(b["hhmm"])
            if not (prev_hm < hm <= tgt_hm):
                continue
            t_lbl = b["time"]
            o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
            ref = float(prev_bar["close"]) if prev_bar else o
            if ref > 0 and abs(pulse_pct := (c / ref - 1.0) * 100.0) >= 3.0:
                _ev(hm, t_lbl, "impulse", code, name, f"{name}({code}) {t_lbl} 盘中脉冲 {pulse_pct:+.2f}%（现价 {c:.2f}）")
            if lim_up is not None:
                if h >= lim_up - eps and not was_sealed_up:
                    _ev(hm, t_lbl, "limit_up", code, name, f"{name}({code}) {t_lbl} 触及涨停 {lim_up:.2f}")
                    was_sealed_up = c >= lim_up - eps
                elif was_sealed_up and l < lim_up - eps:
                    _ev(hm, t_lbl, "seal_break", code, name, f"{name}({code}) {t_lbl} 涨停开板炸板（低至 {l:.2f}）")
                    was_sealed_up = False
            if lim_dn is not None and l <= lim_dn + eps:
                _ev(hm, t_lbl, "limit_down", code, name, f"{name}({code}) {t_lbl} 触及跌停 {lim_dn:.2f}")
            if active_conds:
                for item in evaluate_cond_orders(active_conds, {code: b}, state=state):
                    _ev(hm, t_lbl, "cond_trigger", code, name, f"{name}({code}) {t_lbl} 条件单触发：{item['detail']}", cond_id=item["cond_id"])
            prev_bar = b

    prev_ts, tgt_ts = _to_stream_ts(d8, prev_hms), _to_stream_ts(d8, target_hms)
    if prev_ts > 0 and tgt_ts > prev_ts and monitored and (conn_news := _open_db(md, "news.db")) is not None:
        code6_set = {c.split(".")[0] for c in monitored}
        try:
            with contextlib.closing(conn_news):
                rows = conn_news.execute(
                    "SELECT source_ts, time_text, title, stock_codes FROM news_raw "
                    "WHERE source_ts > ? AND source_ts <= ? ORDER BY source_ts ASC LIMIT 80",
                    (prev_ts, tgt_ts),
                ).fetchall()
                for sts, ttxt, title, scodes in rows:
                    if not (hit_c6 := next((c6 for c6 in code6_set if c6 in str(scodes or "")), None)):
                        continue
                    dt_sh = _dt.datetime.fromtimestamp(int(sts), tz=_TZ_SH)
                    ts_code = normalize_ts_code(hit_c6)
                    _ev(dt_sh.hour * 100 + dt_sh.minute, str(ttxt or dt_sh.strftime("%H:%M")), "news",
                        ts_code, md.get_stock_name(ts_code) or ts_code, f"快讯断点 [{dt_sh.strftime('%H:%M')}] {str(title or '')[:60]}")
        except Exception:  # noqa: BLE001
            pass

    if not events:
        return None, []
    events.sort(key=lambda e: int(e["hhmm"]))
    earliest_hm = int(events[0]["hhmm"])
    return earliest_hm, [e for e in events if int(e["hhmm"]) == earliest_hm][:6]


def _bar_num(b: dict[str, Any] | None, field: str, default: float = 0.0) -> float:
    if not isinstance(b, dict):
        return default
    raw = b.get(f"raw_{field}")
    return float(raw if raw is not None else (b.get(field) or default))


def _process_pending_and_conds(
    state: dict[str, Any], store: SimStore, md: SimMarketData, d8: str, hms: str, *, prev_hms: str | None = None,
) -> list[dict[str, Any]]:
    """推进时钟后严格按 (prev_hms, hms] 区间分钟 Bar 补撮合未成交限价挂单与评估条件单（防倒流撮合）。"""
    uid, iso = str(state["uid"]), date8_to_iso(d8)
    prev_hm, final_hm = (parse_hhmm(prev_hms) if prev_hms is not None else None), parse_hhmm(hms)
    filled_events, pack_cache, step_bars_cache = [], {}, {}

    def _get_step_bars(code: str) -> tuple[list[dict[str, Any]], float | None, list[float]]:
        if code not in pack_cache:
            pack = pack_cache[code] = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=10, adjust="raw", session_id=uid)
            intra_all = pack.get("intraday_bars") or []
            if prev_hm is not None:
                s_bars = [b for b in intra_all if prev_hm < int(b.get("hhmm") or 0) <= final_hm and is_bar_in_trading_session(int(b.get("hhmm") or 0))]
                if not s_bars and not intra_all and final_hm >= 1500 and prev_hm < 1500 and isinstance(tbar := pack.get("today_bar"), dict):
                    s_bars = [tbar]
            else:
                s_bars = [ib] if (is_bar_in_trading_session(final_hm) and isinstance(ib := build_instant_exec_bar(pack, hms), dict)) else []
            step_bars_cache[code] = s_bars
        pack = pack_cache[code]
        return step_bars_cache[code], pack.get("prev_close"), [float(x["close"]) for x in (pack.get("bars") or []) if x.get("close") and norm_date8(x.get("trade_date")) < d8]

    def _resolve_open_auction_info(code: str, pc_val: float | None) -> tuple[float, bool, bool]:
        pack = pack_cache.get(code) or {}
        tbar = pack.get("today_bar")
        first_bar = next((b for b in (pack.get("intraday_bars") or []) if isinstance(b, dict) and 930 <= int(b.get("hhmm") or 0) <= 1130), None)
        open_px = _bar_num(tbar, "open") or _bar_num(first_bar, "open")
        if open_px <= 0:
            with contextlib.suppress(Exception):
                if (early := md.get_intraday_1m(code, d8, as_of_time=935, session_id=uid, allow_5m_fallback=True).get("bars") or []) and isinstance(early[0], dict):
                    first_bar, open_px = early[0], _bar_num(early[0], "open")
        if open_px <= 0:
            with contextlib.suppress(Exception):
                for db in reversed(md.get_daily_bars(code, d8, limit=2, adjust="raw", session_id=uid) or []):
                    if norm_date8(db.get("trade_date")) == d8:
                        open_px, first_bar = _bar_num(db, "open"), (first_bar or db)
                        break
        if open_px <= 0:
            return 0.0, False, False
        sealed_up = sealed_down = False
        ref_b = first_bar if isinstance(first_bar, dict) else (tbar if isinstance(tbar, dict) else None)
        if pc_val is not None and float(pc_val) > 0 and isinstance(ref_b, dict):
            lu, ld = calc_limit_prices(float(pc_val), code, str(pack.get("name") or md.get_stock_name(code) or ""))
            eps = tick_size(code) * 0.5
            sealed_up = open_px >= lu - eps and _bar_num(ref_b, "low", open_px) >= lu - eps
            sealed_down = open_px <= ld + eps and _bar_num(ref_b, "high", open_px) <= ld + eps
        return open_px, sealed_up, sealed_down

    def _record_pending_fill(cur_ord: dict[str, Any], ex: dict[str, Any], code: str, label: str) -> int:
        store.append_execution(uid, ex)
        filled_events.append({"kind": "pending_filled", "ts_code": code, "order_id": cur_ord.get("order_id"), "price": ex["price"], "qty": ex["qty"], "detail": f"{label} {code} {ex['side']} {ex['qty']}股 @ {ex['price']}"})
        prev_fq, prev_fp = int(cur_ord.get("filled_qty") or 0), float(cur_ord.get("filled_price") or 0.0)
        new_fq = prev_fq + int(ex["qty"])
        cur_ord["filled_qty"] = new_fq
        cur_ord["filled_price"] = round_price((prev_fq * prev_fp + int(ex["qty"]) * float(ex["price"])) / new_fq, code) if new_fq > 0 else float(ex["price"])
        if (rem := max(0, int(cur_ord.get("qty") or 0) - new_fq)) > 0:
            cur_ord["status"] = "PARTIAL"
        return rem

    def _mark_cond_triggered(cid: str, ts_str: str) -> None:
        for co in state.get("cond_orders") or []:
            if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                co["status"], co["triggered_at"] = "TRIGGERED", ts_str

    crossed_open = prev_hm is not None and prev_hm < 925 and final_hm >= 925
    pending_queue = [o for o in list(state.get("pending_orders") or []) if isinstance(o, dict)]
    remaining_pending: list[dict[str, Any]] = []

    for idx_ord, ord_item in enumerate(pending_queue):
        code = normalize_ts_code(str(ord_item.get("ts_code") or ""))
        s_bars, pc, _ = _get_step_bars(code)
        cur_ord = dict(ord_item)
        if (rem_qty := max(0, int(cur_ord.get("qty") or 0) - int(cur_ord.get("filled_qty") or 0))) <= 0:
            continue
        state["pending_orders"] = remaining_pending + pending_queue[idx_ord + 1:]
        sync_frozen_fields(state)

        if crossed_open:
            c_str = str(cur_ord.get("created_at") or "")
            if (norm_date8(c_str[:10]) or norm_date8(cur_ord.get("trade_date")) or d8) < d8 or (parse_hhmm(c_str[11:19]) if len(c_str) >= 16 else 0) < 925:
                open_px, sealed_up, sealed_down = _resolve_open_auction_info(code, pc)
                if open_px > 0:
                    lu_auc, ld_auc = calc_limit_prices(float(pc), code, str(cur_ord.get("name") or "")) if (pc and float(pc) > 0) else (None, None)
                    auc_res = match_open_auction(
                        str(cur_ord.get("side") or ""), rem_qty, order_type=str(cur_ord.get("order_type") or "limit"),
                        limit_price=cur_ord.get("price") or cur_ord.get("limit_price"), open_price=open_px,
                        ts_code=code, limit_up=lu_auc, limit_down=ld_auc, sealed_up=sealed_up, sealed_down=sealed_down,
                    )
                    if auc_res.get("status") in ("FILLED", "PARTIAL") and (auc_fq := int(auc_res.get("filled_qty") or 0)) > 0:
                        auc_px, side_u = float(auc_res["filled_price"]), str(cur_ord.get("side") or "").upper()
                        auc_amt = round(auc_fq * auc_px, 2)
                        auc_fees = calc_fees(side_u, auc_amt, code, state.get("config"))
                        can_settle = (
                            (auc_amt + auc_fees["total"] <= float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0) - calc_pending_buy_fees(state, exclude_order_id=cur_ord.get("order_id"), config=state.get("config")) + 1e-6)
                            if side_u == "BUY" else (compute_available_qty((state.get("positions") or {}).get(code), d8, code, state=state) >= auc_fq if side_u == "SELL" else True)
                        )
                        if can_settle:
                            ex_auc = apply_fill_to_state(state, {**cur_ord, "ts": f"{iso} 09:25:00", "qty": rem_qty, "trade_date": d8}, {"status": auc_res["status"], "filled_qty": auc_fq, "filled_price": auc_px, "amount": auc_amt, "fees": auc_fees, "slippage_bps": 0.0, "reason": str(auc_res.get("reason") or "open_auction")})
                            rem_qty = _record_pending_fill(cur_ord, ex_auc, code, "开盘集合竞价成交")

        for sb in (s_bars if rem_qty > 0 else ()):
            if rem_qty <= 0:
                break
            sb_hms = f"{str(sb.get('time') or hms[:5])[:5]}:00"
            if (ex := execute_order(state, {**cur_ord, "ts": f"{iso} {sb_hms}", "qty": rem_qty, "trade_date": d8, "_pending_recheck": True}, bar=sb, prev_close=pc)[0]) is not None:
                rem_qty = _record_pending_fill(cur_ord, ex, code, "挂单成交")
        if rem_qty > 0:
            remaining_pending.append(cur_ord)

    state["pending_orders"] = remaining_pending
    sync_frozen_fields(state)

    conds_by_code: dict[str, list[dict[str, Any]]] = {}
    for co in (state.get("cond_orders") or []):
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" and (c := normalize_ts_code(str(co.get("ts_code") or ""))):
            conds_by_code.setdefault(c, []).append(co)

    for code, code_conds in conds_by_code.items():
        s_bars, pc, hist_closes = _get_step_bars(code)
        for sb in s_bars:
            if not (still_active := [co for co in code_conds if str(co.get("status") or "ACTIVE").upper() == "ACTIVE"]):
                break
            snap = dict(sb)
            if (c_val := float(sb.get("close") or 0.0)) > 0 and len(hist_closes) >= 4:
                snap["ma5"] = round((sum(hist_closes[-4:]) + c_val) / 5.0, 3)
            ts_str = f"{iso} {str(sb.get('time') or hms[:5])[:5]}:00"
            for trig in evaluate_cond_orders(still_active, {code: snap}, state=state):
                cid = trig["cond_id"]
                if trig.get("t1_blocked"):
                    filled_events.append({"kind": "cond_t1_blocked", "ts_code": trig["ts_code"], "cond_id": cid, "detail": f"条件单 {trig['ts_code']} 触发但受 T+1 锁定：{trig['detail']}"})
                    continue
                qty = int(trig.get("qty") or 0) or (compute_available_qty((state.get("positions") or {}).get(code), d8, code, state=state) if trig["side"] == "SELL" else 0)
                if qty <= 0:
                    continue
                c_otype = o if (o := str(trig.get("order_type") or "market").strip().lower()) in ("limit", "market") else "market"
                c_lp = trig.get("limit_price")
                c_lp = trig.get("trigger_price") if (c_otype == "limit" and (c_lp is None or float(c_lp) <= 0)) else c_lp
                cond_req: dict[str, Any] = {
                    "ts": ts_str, "ts_code": code, "name": md.get_stock_name(code) or code, "side": trig["side"],
                    "qty": qty, "order_type": c_otype, "trade_date": d8, "logic_tag": f"条件单:{trig['type']}",
                    **({"price": float(c_lp)} if (c_otype == "limit" and c_lp is not None) else {}),
                }
                ex, res_c = execute_order(state, cond_req, bar=snap, prev_close=pc)
                if ex is not None:
                    store.append_execution(uid, ex)
                    _mark_cond_triggered(cid, ts_str)
                    filled_events.append({"kind": "cond_executed", "ts_code": code, "cond_id": cid, "detail": f"条件单成交 {code} {ex['side']} {ex['qty']}股 @ {ex['price']}"})
                elif str(res_c.get("status") or "") == "PENDING" and c_otype == "limit" and c_lp is not None:
                    px_lim = round_price(float(c_lp), code)
                    state.setdefault("pending_orders", []).append({
                        "order_id": f"cond_{d8}_{cid[-6:]}", "ts_code": code, "name": cond_req["name"],
                        "side": trig["side"], "qty": qty, "filled_qty": 0, "price": px_lim, "order_type": "limit",
                        "trade_date": d8, "created_at": ts_str, "status": "REPORTED", "tif": "DAY", "source": "conditional", "note": trig.get("detail") or "",
                    })
                    sync_frozen_fields(state)
                    _mark_cond_triggered(cid, ts_str)
                    filled_events.append({"kind": "cond_pending", "ts_code": code, "cond_id": cid, "detail": f"条件单触发挂限价单 {code} {trig['side']} {qty}股 @ {px_lim}"})

    sync_frozen_fields(state)
    return filled_events


@_locked_replay_uid
def step_campaign(
    store: SimStore, md: SimMarketData, *, session_id: str | None = None,
    minutes: int | None = None, delta_min: int | None = None, target_time: str | None = None,
    step: str | None = None, ignore_breakpoints: bool = False, fast: bool = False, auto_pause: bool | None = None,
) -> dict[str, Any]:
    """第二/三幕：盘中时间推演（1m 丝滑步进 + 实时模拟预警评估 + 异动急停 + Turbo 写盘节流）。"""
    st = _require_replay_state(store, session_id=session_id)
    uid, rm, d8 = str(st["uid"]), st.setdefault("meta", {}).setdefault("replay", {}), norm_date8(st.get("trade_date"))
    prev_hms = _norm_time_hms(st.get("sim_time"), "08:30:00")
    planned_hms = _compute_next_replay_time(prev_hms, minutes=minutes if minutes is not None else delta_min, target_time=target_time, step=step)
    planned_hm, prev_hm = parse_hhmm(planned_hms), parse_hhmm(prev_hms)

    bp_hit, bp_msg, bp_events, final_hms = False, "", [], planned_hms
    bp_hm, bp_found = _scan_breakpoints(st, md, d8, prev_hms, planned_hms) if (not ignore_breakpoints and planned_hm > prev_hm and planned_hm >= 930) else (None, [])

    alert_doc, alert_candidates = _scan_sim_alerts(store, md, uid, d8, prev_hms, planned_hms)
    eff_auto_pause = bool(((alert_doc.get("meta") or {}).get("channels") or {}).get("auto_pause", True)) if auto_pause is None else bool(auto_pause)
    alert_hm = int(alert_candidates[0]["hhmm"]) if alert_candidates else None

    stop_cands = [
        *(([(bp_hm, "bp")] if (bp_hm is not None and bp_hm <= planned_hm) else [])),
        *(([(alert_hm, "alert")] if (eff_auto_pause and alert_hm is not None and alert_hm <= planned_hm) else [])),
    ]
    if stop_cands:
        stop_hm, stop_src = min(stop_cands, key=lambda x: x[0])
        final_hms, bp_hit = f"{stop_hm // 100:02d}:{stop_hm % 100:02d}:00", True
        if stop_src == "alert":
            first_al = next(a for a in alert_candidates if int(a["hhmm"]) == stop_hm)
            bp_msg = f"🔔 预警急停 @ {final_hms[:5]}：{first_al['theme']}"
        else:
            bp_events = bp_found
            bp_msg = f"⚡ 异动急停 @ {final_hms[:5]}：{bp_found[0]['detail']}"
    elif bp_hm is not None:
        bp_events = bp_found

    final_hm = parse_hhmm(final_hms)
    triggered_alerts = _commit_sim_alert_hits(store, uid, d8, alert_doc, [a for a in alert_candidates if int(a["hhmm"]) <= final_hm])
    st["sim_time"] = final_hms

    if prev_hm <= 1130 and final_hm >= 1300:
        with contextlib.suppress(Exception):
            watch_step = list(dict.fromkeys(list((st.get("positions") or {}).keys()) + list(st.get("watchlist") or [])))
            _preload.ensure_half_preloaded(store, md, uid, d8, final_hm, watch_codes=watch_step)

    fill_events = _process_pending_and_conds(st, store, md, d8, final_hms, prev_hms=prev_hms)
    alert_events = [{"hhmm": a["hhmm"], "time": a["time"], "kind": "alert_hit", "dp_id": a["dp_id"], "ts_code": a["ts_code"], "detail": a["detail"]} for a in triggered_alerts]
    all_events = bp_events + alert_events + fill_events

    marks = _mark_prices_for_state(st, md)
    for code, px in marks.items():
        if isinstance(pos := (st.get("positions") or {}).get(code), dict):
            sync_position_fields(pos, d8, mark_price=px)
    eq = compute_equity(st, marks)
    init_cash = float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    ec = st.setdefault("equity_curve", [])
    ec.append({"date": d8, "time": final_hms, "equity": eq["equity"], "cash": eq["cash"], "market_value": eq["market_value"], "return_pct": round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0})
    if len(ec) > 600:
        st["equity_curve"] = ec[-600:]
    if all_events:
        hist_bp = rm.setdefault("breakpoints", [])
        hist_bp.extend({"at": final_hms, **ev} for ev in all_events)
        rm["breakpoints"] = hist_bp[-50:]

    must_flush = (not fast) or bp_hit or bool(triggered_alerts) or bool(fill_events) or final_hm >= 1500
    persisted = False
    with _FAST_LOCK:
        dirty_n = _FAST_DIRTY_STEPS.get(uid, 0) + 1
        if must_flush or dirty_n >= _FAST_FLUSH_INTERVAL:
            st = store.save_universe(st)
            _FAST_STATE_CACHE.pop(uid, None)
            _FAST_DIRTY_STEPS.pop(uid, None)
            persisted = True
        else:
            st["updated_at"] = now_str()
            _FAST_STATE_CACHE[uid] = (_state_disk_mtime_ns(store, uid), _clone_state(st))
            _FAST_DIRTY_STEPS[uid] = dirty_n

    notice = bp_msg or (triggered_alerts[0]["detail"] if triggered_alerts else (fill_events[0]["detail"] if fill_events else ""))
    return {"session": build_replay_session_payload(st, store, md, refresh_marks=True, marks=marks), "breakpoint_hit": bp_hit, "breakpoint_msg": bp_msg, "notice": notice, "events": all_events, "triggered_alerts": triggered_alerts, "persisted": persisted}


@_locked_replay_uid
def flush_campaign(store: SimStore, md: SimMarketData, *, session_id: str | None = None) -> dict[str, Any]:
    """立即把 Turbo 内存态脏缓存刷盘。"""
    st = _require_replay_state(store, session_id=session_id)
    uid, flushed = str(st["uid"]), False
    with _FAST_LOCK:
        if uid in _FAST_STATE_CACHE or _FAST_DIRTY_STEPS.get(uid, 0) > 0:
            st = store.save_universe(st)
            _FAST_STATE_CACHE.pop(uid, None)
            _FAST_DIRTY_STEPS.pop(uid, None)
            flushed = True
    return {"flushed": flushed, "uid": uid, "session": build_replay_session_payload(st, store, md, refresh_marks=True)}


@_locked_replay_uid
def jump_anomaly_campaign(
    store: SimStore, md: SimMarketData, *, session_id: str | None = None, amp_pct: float = 1.5, vol_mult: float = 3.0,
) -> dict[str, Any]:
    """⚡ 跳下一次异动：扫描当前关注标的 1m 内存数组，直跳下一根显著异动时刻。"""
    st = _require_replay_state(store, session_id=session_id)
    uid, d8, cur_hms = str(st["uid"]), norm_date8(st.get("trade_date")), _norm_time_hms(st.get("sim_time"), "08:30:00")
    codes = _collect_monitored_codes(st, alerts_doc=_load_sim_alerts(store, uid, d8, cur_hms)) or ["880008.SH", "000001.SH"]
    hit = md.find_next_anomaly_time(codes, d8, cur_hms, session_id=uid, amp_pct_threshold=amp_pct, vol_mult_threshold=vol_mult)
    if hit is None:
        return {
            "found": False, "anomaly": None, "session": build_replay_session_payload(st, store, md, refresh_marks=True),
            "breakpoint_hit": False, "breakpoint_msg": "", "triggered_alerts": [], "events": [], "notice": "今日后续无显著异动",
        }
    step_res = step_campaign(store, md, session_id=uid, target_time=hit["time_hms"], ignore_breakpoints=True, fast=False)
    step_res.setdefault("notice", "")
    if not step_res["notice"]:
        step_res["notice"] = f"⚡ 跳转异动 @ {hit['time']}：{hit['detail']}"
    return {"found": True, "anomaly": hit, **step_res}


@_locked_replay_uid
def reveal_campaign(store: SimStore, md: SimMarketData, *, session_id: str | None = None) -> dict[str, Any]:
    """第四幕：15:00 破壁揭晓（左屏盘前预判 + 今日操作纪律审计 vs 右屏当年真实日复盘与六格）。"""
    st = _require_replay_state(store, session_id=session_id)
    uid, d8, rm = str(st["uid"]), norm_date8(st.get("trade_date")), st.setdefault("meta", {}).setdefault("replay", {})
    prev_sim_t = _norm_time_hms(st.get("sim_time"), "08:30:00")
    if parse_hhmm(prev_sim_t) < 1500:
        st["sim_time"] = "15:00:00"
        _process_pending_and_conds(st, store, md, d8, "15:00:00", prev_hms=prev_sim_t)

    marks = _mark_prices_for_state(st, md)
    for code, px in marks.items():
        if isinstance(pos := (st.get("positions") or {}).get(code), dict):
            sync_position_fields(pos, d8, mark_price=px)
    eq = compute_equity(st, marks)

    execs, decs = store.load_executions(uid), store.load_decisions(uid)
    today_execs = [e for e in execs if norm_date8(e.get("trade_date")) == d8]
    today_decs = [d for d in decs if norm_date8(d.get("trade_date")) == d8]
    rts = _analytics.build_round_trips(execs, decs)
    summary = _analytics.compute_summary(st, execs, decs, rts)

    pm_note = (st.get("premarket_notes") or {}).get(d8)
    cnt = pm_note.get("content") if isinstance(pm_note, dict) else None
    pm_text = cnt.get("text", "") if isinstance(cnt, dict) else str(cnt or "")

    close_env = md.build_env_snapshot(d8, "15:00:00", is_live=False)
    day_start = float(rm.get("day_start_equity") or st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    viol_cnt = sum(1 for d in today_decs if d.get("discipline_flags"))
    reveal_data = {
        "trade_date": d8, "trade_date_iso": date8_to_iso(d8),
        "left_pane": {
            "premarket_note": pm_note, "premarket_text": pm_text,
            "today_executions": today_execs, "today_decisions": today_decs,
            "day_pnl": round(eq["equity"] - day_start, 2),
            "day_pnl_pct": round((eq["equity"] / day_start - 1.0) * 100.0, 2) if day_start > 0 else 0.0,
            "violation_count": viol_cnt, "discipline_clean": viol_cnt == 0,
            "tilt_score": (summary.get("tiltmeter") or {}).get("current_score", 0.0),
            "postmortem_markdown": _analytics.generate_postmortem_markdown(st, summary, rts, premarket_note=pm_text),
        },
        "right_pane": {
            "daily_review": md.get_daily_review(d8),
            "six_grid": {k: close_env.get(k) for k in ("regime", "position_cap", "sentiment", "panic_breadth", "gate_status")}
            | {"top_sectors": close_env.get("top_sectors") or []},
        },
    }
    rm["revealed"], rm["reveal_data"] = True, reveal_data
    st = store.save_universe(st)
    _invalidate_fast_state(uid)
    return {
        "session": build_replay_session_payload(st, store, md, refresh_marks=True, marks=marks),
        "reveal": reveal_data, "notice": f"🔓 已破壁揭晓 {date8_to_iso(d8)} 真实复盘与当日纪律审计",
    }


@_locked_replay_uid
def next_day_campaign(
    store: SimStore, md: SimMarketData, *, session_id: str | None = None, preload_half: str = "full",
) -> dict[str, Any]:
    """推进至下一个交易日 08:30:00（T+1 解锁 + 除权结算 + 清理旧日挂单 + 预热次日全景缓存）。"""
    st = _require_replay_state(store, session_id=session_id)
    uid, cur_d8 = str(st["uid"]), norm_date8(st.get("trade_date"))
    if not (nxt_d8 := _next_trading_date(md, cur_d8)):
        raise ValueError(f"{cur_d8} 之后暂无更多历史交易日可推进")

    rm = st.setdefault("meta", {}).setdefault("replay", {})
    held_codes = list((st.get("positions") or {}).keys())
    cas = md.get_corp_actions(held_codes, cur_d8, nxt_d8, session_id=uid) if held_codes else []
    prev_marks = _mark_prices_for_state(st, md)
    eq_before = compute_equity(st, prev_marks)
    rm.setdefault("day_history", []).append({
        "day_index": int(rm.get("day_index") or 1), "trade_date": cur_d8,
        "end_equity": eq_before["equity"], "revealed": bool(rm.get("revealed")),
    })

    roll_res = roll_to_date(st, nxt_d8, corp_actions=cas, mark_prices=prev_marks)
    tier, tier_label, has_news, has_rev = _classify_date_tier(nxt_d8, md.detect_data_windows())
    st["sim_time"] = "08:30:00"
    rm.update({
        "day_index": int(rm.get("day_index") or 1) + 1, "revealed": False, "reveal_data": None,
        "breakpoints": [], "day_start_equity": eq_before["equity"], "locked_plugins": list(DEFAULT_LOCKED_PLUGINS),
        "data_tier": tier, "tier_label": tier_label, "news_available": has_news, "review_available": has_rev,
    })
    st = store.save_universe(st)
    _invalidate_fast_state(uid)

    watch = list(dict.fromkeys(held_codes + list(st.get("watchlist") or [])))
    try:
        _preload.preload_replay_day(store, md, uid, nxt_d8, half=preload_half, watch_codes=watch, wait_budget_s=5.0)
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            md.prewarm_day(uid, nxt_d8, watch_codes=watch)
    return {"session": build_replay_session_payload(st, store, md, refresh_marks=True), "roll_result": roll_res, "notice": f"⏭ 已推进至第 {rm['day_index']} 日 {date8_to_iso(nxt_d8)} 08:30 盘前晨读"}


@_locked_replay_uid
def stop_campaign(store: SimStore, *, session_id: str | None = None, md: SimMarketData | None = None) -> dict[str, Any]:
    """停止当前活跃时光机回放（刷盘残留脏态、清空 active_replay_id 与纯内存 LRU 缓存）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if stopped_uid := (str(st["uid"]) if st else None):
        with _FAST_LOCK:
            if stopped_uid in _FAST_STATE_CACHE:
                with contextlib.suppress(Exception):
                    store.save_universe(st)  # type: ignore[arg-type]
                _FAST_STATE_CACHE.pop(stopped_uid, None)
                _FAST_DIRTY_STEPS.pop(stopped_uid, None)
        if md is not None:
            md.clear_mem_cache(stopped_uid)
        _preload.clear_session_preload(stopped_uid)
    store.set_active_universe("replay", None)
    return {"stopped_uid": stopped_uid, "active": False}


@_locked_replay_uid
def update_replay_watchlist(
    store: SimStore, md: SimMarketData, *, session_id: str | None = None,
    action: str = "add", ts_code: str | None = None, codes: list[str] | None = None,
) -> dict[str, Any]:
    """维护活跃战役独立自选池（同步写入战役沙箱 watchlist.json）。"""
    st = _require_replay_state(store, session_id=session_id)
    wl = [c for raw in (st.get("watchlist") or []) if (c := normalize_ts_code(str(raw)))]
    act = str(action or "add").lower()
    if act == "set" and isinstance(codes, list):
        wl = list(dict.fromkeys(c for raw in codes if (c := normalize_ts_code(str(raw or "")))))
    elif act == "remove":
        target = normalize_ts_code(str(ts_code or ""))
        wl = [c for c in wl if c != target]
    else:
        target = normalize_ts_code(str(ts_code or ""))
        if target and target not in wl:
            wl.append(target)
    st["watchlist"] = wl
    st = store.save_universe(st)
    _invalidate_fast_state(st["uid"])
    atomic_write_json_file(_sandbox_path(store, st["uid"], "watchlist"), _build_watchlist_doc_from_codes(wl, md), indent=2)
    return {"watchlist_codes": wl, "session": build_replay_session_payload(st, store, md, refresh_marks=True)}


# ------------------------------------------------------------ Core 0.4.0 可插拔钩子实现


def _glb_to_ts(raw: Any) -> str:
    s = str(raw or "").strip()
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return f"{low[2:8]}.{low[:2].upper()}"
    return normalize_ts_code(s)


def _make_bar_obj(
    d8: str, hhmm: int | None, o: float, h: float, l: float, c: float,
    vol_lots: float, amount: float, prev_close: float | None = None,
) -> Any:
    dt = _dt.datetime.strptime(f"{d8} {hhmm // 100:02d}:{hhmm % 100:02d}", "%Y%m%d %H:%M") if hhmm is not None else _dt.datetime.strptime(d8, "%Y%m%d")
    fo, fh, fl, fc, fv = float(o), float(h), float(l), float(c), float(vol_lots)
    return types.SimpleNamespace(
        time=dt, open=fo, high=fh, low=fl, close=fc,
        open_price=fo, high_price=fh, low_price=fl, close_price=fc,
        volume_lots=fv, volume=fv * 100.0, amount=float(amount), prev_close=prev_close,
    )


def _synth_depth_record(ts_code: str, pack: dict[str, Any]) -> Any | None:
    last = pack.get("last_price")
    if last is None or float(last) <= 0:
        return None
    px, pre = float(last), float(pack.get("prev_close") or last)
    tbar = pack.get("today_bar") or {}
    o, h, l = float(tbar.get("open") or px), float(tbar.get("high") or px), float(tbar.get("low") or px)
    vol_lots = int(round(float(tbar.get("vol_lots") or (float(tbar.get("volume") or 0.0) / 100.0))))
    lim_up, lim_dn = pack.get("limit_up"), pack.get("limit_down")
    tk, dec = tick_size(ts_code), price_decimals(ts_code)
    eps = tk * 0.5
    sealed_up = bool(lim_up is not None and px >= float(lim_up) - eps and l >= float(lim_up) - eps)
    sealed_dn = bool(lim_dn is not None and px <= float(lim_dn) + eps and h <= float(lim_dn) + eps)
    base_vol = max(20, int(vol_lots * 0.015)) if vol_lots > 0 else 120

    buy_levels = [] if sealed_dn else [
        types.SimpleNamespace(price=bp, volume=base_vol + i * 30)
        for i in range(5)
        if not (lim_dn is not None and (bp := round_price(max(tk, px - i * tk), ts_code, decimals=dec)) < float(lim_dn) - eps)
    ]
    sell_levels = [] if sealed_up else [
        types.SimpleNamespace(price=sp, volume=base_vol + i * 25)
        for i in range(5)
        if not (lim_up is not None and (sp := round_price(px + (i + 1) * tk, ts_code, decimals=dec)) > float(lim_up) + eps)
    ]
    return types.SimpleNamespace(
        last_price=round(px, dec), last_close_price=round(pre, dec), pre_close_price=round(pre, dec),
        open_price=round(o, dec), high_price=round(h, dec), low_price=round(l, dec),
        total_hand=vol_lots, current_hand=max(1, int(vol_lots * 0.005)) if vol_lots > 0 else 0,
        outer_disc=vol_lots // 2, inside_dish=vol_lots - vol_lots // 2,
        update_time_raw=parse_hhmm(pack.get("as_of_time") or "15:00") * 100,
        buy_levels=buy_levels, sell_levels=sell_levels,
    )


def _compute_atr14_ma5(bars: list[dict[str, Any]]) -> dict[str, float | None]:
    if not bars:
        return {"atr14": None, "ma5": None}
    closes = [float(b["close"]) for b in bars if b.get("close")]
    ma5 = round(sum(closes[-5:]) / 5.0, 3) if len(closes) >= 5 else None
    atr14: float | None = None
    if len(bars) >= 15:
        trs, pc = [], None
        for b in bars[-30:]:
            h, l, c = float(b["high"]), float(b["low"]), float(b["close"])
            trs.append((h - l) if pc is None else max(h - l, abs(h - pc), abs(l - pc)))
            pc = c
        if len(trs) >= 14:
            atr14 = round(sum(trs[-14:]) / 14.0, 4)
    return {"atr14": atr14, "ma5": ma5}


def _rebuilt_regime_and_cap(md: SimMarketData, sim_ctx: SimContext) -> tuple[dict[str, Any], dict[str, Any]]:
    """无递归重建回放态 amv_regime_latest 与 position_cap_latest（零读取实时快照）。"""
    d8, hms = norm_date8(sim_ctx.as_of_date), _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
    w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
    reg = md._rebuild_historical_amv(w_daily).get("regime") or {}  # noqa: SLF001
    sent_stage = (md._query_sentiment_at(w_daily) or {}).get("stage")  # noqa: SLF001
    reg_state = reg.get("state")
    base_pct = 70 if reg_state == "多" else (30 if reg_state == "空" else 50)
    raw_cap = float(base_pct) * (0.8 if sent_stage == "退潮" else 1.0)
    final_pct = int((raw_cap + 1e-9) // 5) * 5
    if reg_state == "空" and sent_stage in ("退潮", "冰点"):
        final_pct = min(final_pct, 20)
    iso = date8_to_iso(w_daily)
    regime_doc = {
        "date": reg.get("date") or iso, "state": reg_state or "转换期", "resonance": False,
        "ma10": reg.get("ma10"), "pct": reg.get("pct"), "amv": reg.get("amv"),
        "last_switch": reg.get("last_switch"),
        "recent_switches": [reg["last_switch"]] if reg.get("last_switch") else [],
        "caliber": "sim_replay", "source": "sim:amv_board.db+amv_regime",
    }
    cap_doc = {
        "meta": {"schema_version": "1.0.0", "document_type": "position_cap", "producer": "sim_replay", "source": "sim:amv_board.db+sentiment"},
        "trade_date": iso, "computed_at": f"{date8_to_iso(d8)} {hms}", "regime": reg_state or "转换期",
        "warn_count": 0, "base_pct": base_pct, "factors": {"sentiment_stage": sent_stage},
        "extreme": {}, "final_pct": final_pct, "cap_amount": None,
    }
    return regime_doc, cap_doc


def _build_amv_live_replay(store: SimStore, md: SimMarketData, sim_ctx: SimContext) -> dict[str, Any]:
    """内存实时合成回放态 amv_live.json。"""
    d8, hms, sid = norm_date8(sim_ctx.as_of_date), _norm_time_hms(sim_ctx.as_of_time, "15:00:00"), str(sim_ctx.session_id or "default")
    w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
    iso, w_iso = date8_to_iso(d8), date8_to_iso(w_daily)
    p880 = md.get_bars_with_intraday_synthesis("880008.SH", d8, hms, limit=3, adjust="raw", session_id=sid)
    l8, p8 = p880.get("last_price"), p880.get("prev_close")
    amv_pct = round((float(l8) / float(p8) - 1.0) * 100.0, 2) if (l8 and p8 and float(p8) > 0) else None
    reg_amv = (md._rebuild_historical_amv(w_daily).get("regime") or {}).get("amv")  # noqa: SLF001
    base_amv = float(reg_amv) if reg_amv is not None else None
    cur_amv = round(base_amv * (1.0 + (amv_pct or 0.0) / 100.0), 2) if base_amv is not None else None

    holdings: list[dict[str, Any]] = []
    if (st := _resolve_replay_state(store, session_id=sim_ctx.session_id)) is not None:
        for code, pos in (st.get("positions") or {}).items():
            if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
                continue
            cost = float(pos.get("avg_cost") or 0.0)
            pk = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=3, adjust="raw", session_id=sid)
            px = float(pk["last_price"]) if pk.get("last_price") else float(pos.get("last_price") or cost)
            sl = pos.get("stop_loss_1r")
            holdings.append({
                "code": code, "name": pos.get("name") or md.get_stock_name(code) or code, "qty": int(pos["qty"]),
                "price": round(px, 3), "cost": round(cost, 3),
                "pnl_pct": round((px / cost - 1.0) * 100.0, 2) if (cost > 0 and px > 0) else 0.0,
                "stop_price": round(float(sl), 3) if sl is not None else None,
                "dist_stop_pct": round((px / float(sl) - 1.0) * 100.0, 2) if (sl is not None and float(sl) > 0 and px > 0) else None,
            })

    indices_out = []
    for idx_code in INDEX_CODES_10[:6]:
        pk = md.get_bars_with_intraday_synthesis(idx_code, d8, hms, limit=2, adjust="raw", session_id=sid)
        lp, pc = pk.get("last_price"), pk.get("prev_close")
        indices_out.append({"code": idx_code, "name": INDEX_NAMES.get(idx_code, idx_code), "price": round(float(lp), 2) if lp else None, "pct": round((float(lp) / float(pc) - 1.0) * 100.0, 2) if (lp and pc and float(pc) > 0) else None})

    sectors_out: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
        if callable(sec_fn := getattr(_replay_amv, "build_amv_live_sectors", None)) and isinstance(sec_info := sec_fn(md, sim_ctx), dict):
            if isinstance(sec_info.get("sectors"), dict):
                sectors_out = sec_info["sectors"]
            cur_amv = sec_info["all_amv"] if sec_info.get("all_amv") is not None else cur_amv
            amv_pct = sec_info["amv_pct"] if sec_info.get("amv_pct") is not None else amv_pct
            base_amv = sec_info["base_amv"] if sec_info.get("base_amv") is not None else base_amv

    return {
        "asof": f"{iso} {hms}", "trade_date": iso, "state_date": w_iso or iso, "phase": _live_quote_phase(hms), "stale": False,
        "all": {"amv": cur_amv, "amv_pct": amv_pct, "base_amv": base_amv}, "holdings": holdings, "indices": indices_out,
        "sectors": sectors_out, "breadth": md.get_breadth_880_replay(d8, hms, session_id=sid).get("today") or {},
        "coverage": {"ratio": 1.0, "covered": len(holdings), "total": len(holdings)}, "forecast": {}, "source": "sim:replay",
    }


def _build_intraday_panel_replay(md: SimMarketData, sim_ctx: SimContext) -> dict[str, Any]:
    """内存实时合成回放态 intraday.json（10 大指数 + 两市今昨成交额分时对比）。"""
    d8, hms, sid = norm_date8(sim_ctx.as_of_date), _norm_time_hms(sim_ctx.as_of_time, "15:00:00"), str(sim_ctx.session_id or "default")
    iso, cutoff = date8_to_iso(d8), parse_hhmm(hms)
    md.mem_cache.batch_load_1m_days(sid, list(INDEX_CODES_10), [d8])
    market_quotes = []
    for idx_code in INDEX_CODES_10:
        pk = md.get_bars_with_intraday_synthesis(idx_code, d8, hms, limit=2, adjust="raw", session_id=sid)
        lp, pc, tbar = pk.get("last_price"), pk.get("prev_close"), pk.get("today_bar") or {}
        pct = round((float(lp) / float(pc) - 1.0) * 100.0, 2) if (lp and pc and float(pc) > 0) else None
        lp_r = round(float(lp), 2) if lp else None
        market_quotes.append({
            "code": idx_code, "name": INDEX_NAMES.get(idx_code, idx_code), "price": lp_r, "last": lp_r,
            "pre_close": round(float(pc), 2) if pc else None, "pct": pct, "change_pct": pct,
            "open": tbar.get("open"), "high": tbar.get("high"), "low": tbar.get("low"),
            "volume": tbar.get("vol_lots"), "amount": tbar.get("amount"), "quote_time": hms, "source": "sim:replay",
        })

    two_day = md.get_index_2day_1m("880005.SH", d8, hms, session_id=sid)
    today_bars, prev_bars = two_day.get("today_bars") or [], two_day.get("prev_bars") or []
    if not any(float(b.get("amount") or 0.0) > 0 for b in today_bars):
        two_day_fb = md.get_index_2day_1m("880008.SH", d8, hms, session_id=sid)
        if any(float(b.get("amount") or 0.0) > 0 for b in (two_day_fb.get("today_bars") or [])):
            two_day, today_bars, prev_bars = two_day_fb, two_day_fb.get("today_bars") or [], two_day_fb.get("prev_bars") or []

    series_today, series_prev, cum_t, cum_p, prev_same_time = [], [], 0.0, 0.0, None
    for b in today_bars:
        cum_t += float(b.get("amount") or 0.0)
        series_today.append({"t": b["time"], "a": round(cum_t, 2)})
    for b in prev_bars:
        cum_p += float(b.get("amount") or 0.0)
        series_prev.append({"t": b["time"], "a": round(cum_p, 2)})
        if int(b["hhmm"]) <= cutoff:
            prev_same_time = round(cum_p, 2)

    progress = round(min(1.0, _elapsed_trading_minutes(cutoff) / 240.0), 4)
    total_amt = round(cum_t, 2) if cum_t > 0 else None
    if total_amt is None:
        br = md.get_breadth_880_replay(d8, hms, session_id=sid)
        if (br.get("today") or {}).get("amount"):
            total_amt = round(float(br["today"]["amount"]), 2)
        if prev_same_time is None and cutoff >= 1500 and (br.get("prev") or {}).get("amount"):
            prev_same_time = round(float(br["prev"]["amount"]), 2)
    forecast_amt = (round(total_amt / progress, 2) if 0.0 < progress < 1.0 else total_amt) if (total_amt and total_amt > 0) else None
    has_diff = total_amt is not None and prev_same_time and prev_same_time > 0
    return {
        "trade_date": iso, "asof": f"{iso} {hms}", "phase": _live_quote_phase(hms), "market_quotes": market_quotes,
        "market_turnover": {
            "total_amount": total_amt, "progress": progress, "estimated": bool(progress < 1.0),
            "estimate_method": "linear", "source": "sim:eltdx-1m", "asof": f"{iso} {hms}",
            "series_today": series_today, "series_prev": series_prev, "forecast_full_day_amount": forecast_amt,
            "prev_same_time_amount": prev_same_time,
            "prev_same_time_diff": round(total_amt - prev_same_time, 2) if has_diff else None,  # type: ignore[operator]
            "prev_same_time_diff_pct": round((total_amt / prev_same_time - 1.0) * 100.0, 2) if has_diff else None,  # type: ignore[operator]
            "prev_time_source": "qmt-1m" if prev_same_time is not None else None, "prev_date": two_day.get("prev_date") or "",
        },
        "source": "sim:replay",
    }


# ------------------------------------------------------------ 回放态实时恐慌度与当日分时冰点曲线

_PANIC_HIST_KEYS: tuple[str, ...] = (
    "q_limit_down_count", "up", "down", "up_pct", "limit_down", "limit_down_pct",
    "median_pct", "amount_ratio", "amount_kind", "limit_up", "q_limit_up",
)
_PANIC_NOTE = (
    "恐慌广度=价三维（跌停占比/上涨占比/全A中位）+ 量一维（当日全天额÷昨日全天额，"
    "盘中用预估、只在下跌日计入）250 日滚动分位（越高越恐慌）反向均值；低值=恐慌；"
    "涨停家数为展示项，不进分数"
)


def _panic_vol_confirm(value: Any, ratio: Any) -> str | None:
    if value is None or ratio is None:
        return None
    try:
        v, r = float(value), float(ratio)
    except (TypeError, ValueError):
        return None
    return ("放量确认" if r >= 1.0 else "缩量未出清") if v < 25.0 else None


def _panic_vol_state(row: dict[str, Any]) -> str:
    if row.get("q_amount") is not None:
        return "in"
    if row.get("amount_ratio") is None:
        return "no_amount"
    med = row.get("median_pct")
    return "up_day" if (med is not None and float(med) >= 0) else "thin_sample"


def _assemble_panic_payload(
    row: dict[str, Any], series_rows: list[dict[str, Any]], intraday_pts: list[dict[str, Any]],
    *, mode: str, live: bool, source: str, asof_str: str, stage_info: dict[str, Any] | None, legacy: Any,
) -> dict[str, Any]:
    value = row.get("panic")
    vol_state = _panic_vol_state(row)
    items = [
        {"key": "limit_down", "label": "跌停占比", "unit": "%", "value": row.get("limit_down_pct"), "count": row.get("limit_down"), "percentile": row.get("q_limit_down")},
        {"key": "up_ratio", "label": "上涨占比", "unit": "%", "value": row.get("up_pct"), "count": row.get("up"), "percentile": row.get("q_up")},
        {"key": "median", "label": "全A中位涨跌", "unit": "%", "value": row.get("median_pct"), "count": None, "percentile": row.get("q_median")},
        {
            "key": "amount", "label": "量能（成交额/昨日）", "unit": "×",
            "value": row.get("amount_ratio"), "count": None, "percentile": row.get("q_amount"),
            "confirm": _panic_vol_confirm(value, row.get("amount_ratio")), "kind": row.get("amount_kind"),
            "active": False, "state": vol_state, "amount": row.get("amount"),
            "prev_amount": row.get("amount_prev"), "ratio_same_time": row.get("amount_ratio_same_time"),
        },
    ]

    def _hist_row(item: dict[str, Any]) -> dict[str, Any]:
        return {"date": item.get("date"), "value": item.get("panic"), **{k: item.get(k) for k in _PANIC_HIST_KEYS}}

    hist = [_hist_row(r) for r in series_rows if r.get("panic") is not None]
    if not series_rows or str(series_rows[-1].get("date") or "") != str(row.get("date") or ""):
        hist.append(_hist_row(row))

    return {
        "ok": True, "asof": asof_str, "trade_date": row.get("date"), "mode": mode, "live": bool(live),
        "source": source, "window": int(getattr(legacy, "WINDOW", 250) or 250),
        "value": value, "state": row.get("state") or _preload._panic_state_of(legacy, value),
        "items": items, "series": hist[-120:], "stage": stage_info or None,
        "volume": {
            "amount": row.get("amount"), "kind": row.get("amount_kind"), "prev_day_amount": row.get("amount_prev"),
            "ratio": row.get("amount_ratio"), "ratio_same_time": row.get("amount_ratio_same_time"),
            "percentile": row.get("q_amount"), "state": vol_state, "source": row.get("amount_source"),
        },
        "intraday_series": intraday_pts, "note": _PANIC_NOTE,
    }


def _build_panic_live_replay(
    md: SimMarketData, store_doc: dict[str, Any] | None, stage_info: dict[str, Any] | None, legacy: Any, sim_ctx: SimContext,
) -> dict[str, Any] | None:
    """回放态实时恐慌度 + 当日分时冰点曲线引擎（复用 replay_preload 共享口径与 O(log N) 缓存切片）。"""
    if not (d8 := norm_date8(getattr(sim_ctx, "as_of_date", ""))):
        return None
    hms, sid = _norm_time_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00"), str(getattr(sim_ctx, "session_id", "") or "default")
    cutoff, asof_str = parse_hhmm(hms), f"{date8_to_iso(d8)} {hms}"
    _ret = lambda row, ser, pts, mode, live, src: _assemble_panic_payload(row, ser, pts, mode=mode, live=live, source=src, asof_str=asof_str, stage_info=stage_info, legacy=legacy)

    if cutoff < 930:
        hist_before = _preload.panic_extract_windows(store_doc, d8, legacy)[1]
        return _ret(dict(hist_before[-1]), hist_before[-130:], [], "closed", False, "store") if hist_before else {"ok": False, "error": "no_data", "asof": asof_str}

    cutoff_eff = min(cutoff, 1500)
    cached = _preload.get_panic_day_cache(sid, d8, cutoff_hhmm=cutoff_eff, store_doc=store_doc, legacy=legacy) or _preload.build_panic_day_table(md, sid, d8, store_doc=store_doc, legacy=legacy, max_hhmm=1500)
    if cached is not None:
        raw_series, hist_before, today_stored = cached["raw_series_tail"], cached["hist_before_tail"], cached["today_stored"]
        min_sample, wins, freq5, pc9, prev_day_amt = int(cached["min_sample"]), cached["wins"], str(cached.get("freq5") or "none"), cached.get("pc9"), cached.get("prev_day_amt")
        intraday_pts, last_raw, cum_amt, prev_same_amt = _preload.slice_panic_day_cache(cached, cutoff_eff)
    else:
        raw_series, hist_before, today_stored, _, min_sample, wins = _preload.panic_extract_windows(store_doc, d8, legacy)
        with contextlib.suppress(Exception):
            md.mem_cache.batch_load_1m_days(sid, list(BREADTH_CODES), [d8])
        freq5, pc9, _, intraday_pts, raw_pts, cum_amt_list = _preload.panic_compute_intraday(md, sid, d8, cutoff_eff, hist_before, legacy, wins, min_sample, allow_fallback_max=True)  # type: ignore[misc]
        last_raw, cum_amt = (raw_pts[-1] if raw_pts else None), (cum_amt_list[-1] if cum_amt_list else 0.0)
        prev_day_amt = _preload.panic_prev_day_amt(md, sid, d8, hist_before)
        prev_d8, prev_same_amt = md.prev_trading_date(d8), None
        if prev_d8 and prev_d8 != d8 and cum_amt > 0:
            ps = sum(float(x.get("amount") or 0.0) for x in (md.get_intraday_1m("880005.SH", prev_d8, as_of_time=cutoff_eff, session_id=sid).get("bars") or []))
            prev_same_amt = ps if ps > 0 else None

    em = _elapsed_trading_minutes(cutoff_eff)
    progress = min(1.0, em / 240.0) if em > 0 else 0.0
    ratio_same_time = round(cum_amt / prev_same_amt, 4) if (cum_amt > 0 and prev_same_amt and prev_same_amt > 0) else None
    score_fn = lambda r: _preload.panic_score_safe(legacy, wins, min_sample, r)
    _amt_fields = lambda amt, kind, src: {
        "amount": round(amt, 2) if amt is not None else None, "amount_kind": kind if amt is not None else None,
        "amount_prev": round(prev_day_amt, 2) if prev_day_amt is not None else None,
        "amount_ratio": round(amt / prev_day_amt, 4) if (amt and prev_day_amt and prev_day_amt > 0) else None,
        "amount_ratio_same_time": ratio_same_time, "amount_source": src if amt is not None else None,
    }

    if cutoff < 1500:
        if last_raw is None:
            return _ret(dict(hist_before[-1]), hist_before, [], "closed", False, "store") if hist_before else {"ok": False, "error": "no_data", "asof": asof_str}
        prev_w = (prev_same_amt / prev_day_amt) if (prev_same_amt and prev_day_amt and prev_day_amt > 0) else None
        forecast_amt = round(cum_amt / prev_w, 2) if (cum_amt > 0 and prev_w is not None and 0.02 <= prev_w <= 1.0) else (round(cum_amt / progress, 2) if (cum_amt > 0 and progress > 0) else None)
        head_raw = {**last_raw, **_amt_fields(forecast_amt, "forecast", "sim:880005-1m-forecast|prev=store")}
        src_tag = ("sim:eltdx-1m(2d)" if freq5 == "1m" else "sim:eltdx-1m-hist(2d)") if head_raw.get("median_pct") is not None else "sim:eltdx-1m(1d-up)"
        return _ret({**head_raw, **score_fn(head_raw), "date": d8, "live": True}, hist_before, intraday_pts, "live", True, src_tag)

    if today_stored is not None:
        row_c = dict(today_stored, live=False)
        if row_c.get("amount_ratio_same_time") is None and ratio_same_time is not None:
            row_c["amount_ratio_same_time"] = ratio_same_time
        return _ret(row_c, raw_series, intraday_pts, "close", False, "store")

    _today_daily = lambda code: next((r for r in reversed(md.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=False, session_id=sid)) if r.get("trade_date") == d8), None)
    if (d5 := _today_daily("880005.SH")) is not None:
        d6, d9 = _today_daily("880006.SH"), _today_daily("880009.SH")
        up_c, down_c = int(round(float(d5["raw_close"]))), int(round(float(d5["raw_open"])))
        denom_c, ld_c = up_c + down_c, (int(round(float(d6["raw_open"]))) if d6 else None)
        pc9_c = (pc9 or md.mem_cache.get_880009_prev_close(sid, d8)) if d9 else None
        med_c = round((float(d9["raw_close"]) / pc9_c - 1.0) * 100.0, 4) if (d9 and pc9_c and pc9_c > 0) else (last_raw.get("median_pct") if last_raw else None)
        day_amt = float(d5.get("amount") or 0.0) or (round(cum_amt, 2) if cum_amt > 0 else None)
        close_raw = {
            "up": up_c, "down": down_c, "up_pct": round(up_c / denom_c * 100.0, 4) if denom_c > 0 else None,
            "limit_up": int(round(float(d6["raw_close"]))) if d6 else (last_raw.get("limit_up") if last_raw else None),
            "limit_down": ld_c, "limit_down_pct": round(ld_c / denom_c * 100.0, 4) if (ld_c is not None and denom_c > 0) else None,
            "median_pct": med_c, **_amt_fields(day_amt, "actual", "sim:880005-day|prev=store"),
        }
        return _ret({**close_raw, **score_fn(close_raw), "date": d8, "live": False}, hist_before, intraday_pts, "close", False, "sim:eltdx-day(3d)" if ld_c is not None else "sim:eltdx-day(2d)")

    if last_raw is not None:
        fb_raw = {**last_raw, **_amt_fields(round(cum_amt, 2) if cum_amt > 0 else None, "actual", "sim:880005-1m-actual|prev=store")}
        return _ret({**fb_raw, **score_fn(fb_raw), "date": d8, "live": False}, hist_before, intraday_pts, "close", False, "sim:eltdx-1m(2d)" if fb_raw.get("median_pct") is not None else "sim:eltdx-1m(1d-up)")
    return _ret(dict(hist_before[-1]), hist_before, intraday_pts, "close", False, "store") if hist_before else {"ok": False, "error": "no_data", "asof": asof_str}


def _query_free_float(md: SimMarketData, ts: str, w_daily: str) -> float | None:
    if (conn_a := _open_db(md, "amv_board.db")) is None:
        return None
    try:
        with contextlib.closing(conn_a):
            row = conn_a.execute(
                "SELECT sh FROM stock_state WHERE stock = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                (ts.split(".")[0], date8_to_iso(w_daily)),
            ).fetchone()
            return float(row[0]) if row and row[0] else None
    except Exception:  # noqa: BLE001
        return None


def _filter_series_le(raw: Any, w_daily: str) -> list[dict[str, Any]]:
    return [
        r for r in (raw.get("series") or [])
        if isinstance(r, dict) and (rd := norm_date8(r.get("date"))) and rd <= w_daily
    ]


def register_sim_hooks(ctx: Any, store: SimStore, md: SimMarketData) -> dict[str, Any]:
    """注册 Core 0.4.0 全部时光机钩子（含 sim.alert_flow_read），返回钩子字典便于测试。"""

    def clock_resolve(params_or_headers: Any, query: Any = None) -> SimContext | None:
        if query is not None:
            hdrs = {str(k).lower(): str(v) for k, v in dict(params_or_headers or {}).items()}
            q = dict(query or {})
            get_f = lambda hk, qk: (hdrs.get(hk) or str(q.get(qk) or "")).strip()
            sid, sdate, stime, srev, sblind = (
                get_f("x-sim-session", "sim_session"), get_f("x-sim-date", "sim_date"),
                get_f("x-sim-time", "sim_time"), get_f("x-sim-reveal", "sim_reveal"), get_f("x-sim-blind", "sim_blind"),
            )
        else:
            p = dict(params_or_headers or {})
            get_p = lambda *ks: str(next((p[k] for k in ks if p.get(k) not in (None, "")), "")).strip()
            sid = get_p("session_id", "X-Sim-Session", "x-sim-session")
            sdate = get_p("as_of_date", "X-Sim-Date", "x-sim-date")
            stime = get_p("as_of_time", "X-Sim-Time", "x-sim-time")
            srev = get_p("reveal", "X-Sim-Reveal", "x-sim-reveal")
            sblind = get_p("blind", "X-Sim-Blind", "x-sim-blind")

        truthy = lambda v: v.lower() in ("1", "true", "yes", "on")
        if sid and (st := _resolve_replay_state(store, session_id=sid)) is not None:
            rm = (st.get("meta") or {}).get("replay") or {}
            if d8 := (norm_date8(sdate) or norm_date8(st.get("trade_date"))):
                st_hms = _norm_time_hms(st.get("sim_time"), "08:30:00")
                return SimContext(
                    mode="replay", session_id=str(st["uid"]), as_of_date=d8,
                    as_of_time=_norm_time_hms(stime, st_hms) if stime else st_hms,
                    reveal=truthy(srev) if srev != "" else bool(rm.get("revealed", False)),
                    blind=truthy(sblind),
                )
        if not (d8_only := norm_date8(sdate)):
            return None
        return SimContext(
            mode="replay", session_id=sid or "adhoc", as_of_date=d8_only,
            as_of_time=_norm_time_hms(stime, "15:00:00"), reveal=truthy(srev), blind=truthy(sblind),
        )

    def sim_quotes(method: str, sim_ctx: SimContext, *args: Any, **kwargs: Any) -> Any:
        if not (d8 := norm_date8(sim_ctx.as_of_date)):
            return None
        hms, sid = _norm_time_hms(sim_ctx.as_of_time, "15:00:00"), str(sim_ctx.session_id or "default")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        asof_s, ts0 = f"{date8_to_iso(d8)} {hms}", (_glb_to_ts(args[0]) if args else "")

        def _intra_with_pc(ts: str, td: str, cut: str) -> tuple[list[dict[str, Any]], float | None]:
            pack = md.get_intraday_bars(ts, td, as_of_time=cut, freq="auto", session_id=sid)
            hist = md.get_daily_bars(ts, td, limit=1, adjust="raw", strict_before=True, session_id=sid)
            return list(pack.get("bars") or []), (float(hist[-1]["raw_close"]) if hist else pack.get("prev_close"))

        if method == "live_snapshot":
            raw_codes = args[0] if args else kwargs.get("codes")
            if isinstance(raw_codes, str):
                code_list = [_glb_to_ts(raw_codes)]
            elif raw_codes is not None:
                code_list = list(dict.fromkeys(c for x in raw_codes if (c := _glb_to_ts(x))))
            else:
                st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
                raw_pool = list((st.get("positions") or {}).keys()) + list(st.get("watchlist") or []) if st else []
                code_list = list(dict.fromkeys(c for x in raw_pool if (c := _glb_to_ts(x))))[:40]
            br_pack = md.get_breadth_880_replay(d8, hms, session_id=sid) if any(c in ("880005.SH", "880006.SH") for c in code_list) else None
            if normal_codes := [c for c in code_list if c not in ("880005.SH", "880006.SH")]:
                md.mem_cache.batch_load_1m_days(sid, normal_codes, [d8])
            out_q: dict[str, dict[str, Any]] = {}
            for ts in code_list:
                if ts in ("880005.SH", "880006.SH") and isinstance(br_pack, dict):
                    td_br, pr_br = br_pack.get("today") or {}, br_pack.get("prev") or {}
                    fk, ok, hk, lk = ("up", "down", "total", "flat") if ts == "880005.SH" else ("limit_up", "limit_down", "limit_up", "limit_down")
                    if td_br.get(fk) is not None:
                        out_q[ts] = {
                            "code": ts, "price": float(td_br[fk]), "last": float(td_br[fk]),
                            "pre_close": float(pr_br[fk]) if pr_br.get(fk) is not None else None,
                            "open": float(td_br[ok]) if td_br.get(ok) is not None else 0.0,
                            "high": float(td_br[hk]) if td_br.get(hk) is not None else None,
                            "low": float(td_br[lk]) if td_br.get(lk) is not None else (None if ts == "880005.SH" else 0.0),
                            "volume": 0.0, "amount": (float(td_br["amount"]) if td_br.get("amount") is not None else None) if ts == "880005.SH" else 0.0,
                            "pct": None, "change_pct": None, "pct_5m": None, "pct_5m_source": None,
                            "vol_avg20": None, "quote_time": hms, "asof": asof_s, "source": "sim:replay",
                        }
                    continue
                pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw", session_id=sid)
                if (px := pack.get("last_price")) is None or float(px) <= 0:
                    continue
                pre, tbar = pack.get("prev_close"), pack.get("today_bar") or {}
                has_pre = bool(pre and float(pre) > 0)
                pct_5m = md.compute_pct_5m_from_1m(ts, d8, hms, session_id=sid)
                vol_lots = tbar.get("vol_lots") if tbar.get("vol_lots") is not None else (round(float(tbar["volume"]) / 100.0, 2) if tbar.get("volume") is not None else None)
                px_r = round(float(px), 4)
                out_q[ts] = {
                    "code": ts, "price": px_r, "last": px_r, "pre_close": round(float(pre), 4) if pre else None,
                    "pct": round((float(px) - float(pre)) / float(pre) * 100.0, 2) if has_pre else None,
                    "change_pct": round((float(px) - float(pre)) / float(pre) * 100.0, 4) if has_pre else None,
                    "pct_5m": pct_5m, "pct_5m_source": "sim:1m" if pct_5m is not None else None,
                    "open": tbar.get("open"), "high": tbar.get("high"), "low": tbar.get("low"),
                    "volume": vol_lots, "vol_avg20": md.compute_vol_avg20_lots(ts, d8, session_id=sid),
                    "amount": tbar.get("amount"), "quote_time": hms, "asof": asof_s, "source": "sim:replay",
                }
            return {"trade_date": d8, "asof": asof_s, "phase": _live_quote_phase(hms), "frozen_close": parse_hhmm(hms) >= 1500, "source": "sim:replay", "count": len(out_q), "quotes": out_q}

        if method == "depth":
            return _synth_depth_record(ts0, md.get_bars_with_intraday_synthesis(ts0, d8, hms, limit=5, adjust="raw", session_id=sid)) if ts0 else None
        if method == "stock_aux":
            if not ts0:
                return {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
            hist = md.get_daily_bars(ts0, d8, limit=6, adjust="raw", strict_before=True, session_id=sid)
            avg5 = round(sum(float(b.get("volume") or 0.0) / 100.0 for b in hist[-5:]) / 5.0, 2) if len(hist) >= 5 else None
            prev_c = float(hist[-1]["raw_close"]) if hist else None
            lu, ld = calc_limit_prices(prev_c, ts0, md.get_stock_name(ts0)) if (prev_c and prev_c > 0) else (None, None)
            return {"avg5": avg5, "circ": _query_free_float(md, ts0, w_daily), "limit_up": lu, "limit_down": ld}
        if method == "order_metrics":
            return _compute_atr14_ma5(md.get_daily_bars(ts0, w_daily, limit=35, adjust="qfq_at_asof", session_id=sid)) if ts0 else {"atr14": None, "ma5": None}
        if method == "order_quote":
            if not ts0 or (rec := _synth_depth_record(ts0, pack := md.get_bars_with_intraday_synthesis(ts0, d8, hms, limit=35, adjust="raw", session_id=sid))) is None:
                return {}
            metrics, pre, last = _compute_atr14_ma5(pack.get("bars") or []), pack.get("prev_close"), float(rec.last_price)
            ch = round(last - float(pre), 3) if pre else None
            return {
                "code": ts0, "last": last, "pre_close": round(float(pre), 3) if pre else None,
                "change": ch, "change_pct": round(ch / float(pre) * 100.0, 3) if (ch is not None and pre and float(pre) > 0) else None,
                "high": rec.high_price, "low": rec.low_price, "limit_up": pack.get("limit_up"), "limit_down": pack.get("limit_down"),
                "quote_time": hms, "asks": [{"price": lv.price, "vol": lv.volume} for lv in rec.sell_levels],
                "bids": [{"price": lv.price, "vol": lv.volume} for lv in rec.buy_levels],
                "stats": {"total_vol": rec.total_hand, "now_vol": rec.current_hand, "outer": rec.outer_disc, "inner": rec.inside_dish, "turnover": None, "vol_ratio": None},
                "ticks": [], "asof": asof_s, "source": "sim:replay", "src": "sim:replay", "fresh": True,
                "atr14": metrics["atr14"], "ma5": metrics["ma5"],
            }
        if method == "minute_bars":
            if not ts0:
                return []
            bars, pc = _intra_with_pc(ts0, d8, hms)
            return [_make_bar_obj(d8, int(b["hhmm"]), b["open"], b["high"], b["low"], b["close"], b["vol_lots"], b["amount"], prev_close=pc) for b in bars]
        if method == "minute_bars_history":
            req_d8 = norm_date8(kwargs.get("date8") or (args[1] if len(args) > 1 else d8))
            if not ts0 or not req_d8 or req_d8 > d8:
                return []
            bars, pc = _intra_with_pc(ts0, req_d8, hms if req_d8 == d8 else "15:00:00")
            return [{"t": f"{req_d8} {b['time']}", "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"], "v": b["volume"], "amount": b["amount"], **({"pc": pc} if pc else {})} for b in bars]
        if method == "minute_bars_days":
            if not ts0:
                return {}
            days_n = max(1, min(10, int(kwargs.get("days") or (args[1] if len(args) > 1 else 5))))
            dates = md.list_trading_dates(end_date=d8, limit=days_n)
            dates = (dates + [d8])[-days_n:] if d8 not in dates else dates
            md.mem_cache.batch_load_1m_days(sid, [ts0], dates)
            return {
                td: [_make_bar_obj(td, int(b["hhmm"]), b["open"], b["high"], b["low"], b["close"], b["vol_lots"], b["amount"]) for b in bars]
                for td in dates if (bars := md.get_intraday_bars(ts0, td, as_of_time=hms if td == d8 else "15:00:00", freq="auto", session_id=sid).get("bars") or [])
            }
        if method == "daily_bars":
            if not ts0:
                return []
            count = max(1, int(kwargs.get("count") or (args[1] if len(args) > 1 else 8)))
            adj = kwargs.get("adjust") if "adjust" in kwargs else (args[2] if len(args) > 2 else None)
            if ts0 in ("880005.SH", "880006.SH"):
                return [_make_bar_obj(str(b["trade_date"]), None, b["raw_open"], b["raw_high"], b["raw_low"], b["raw_close"], float(b.get("volume") or 0.0) / 100.0, float(b.get("amount") or 0.0)) for b in md.get_daily_bars(ts0, w_daily, limit=count, adjust="raw", session_id=sid)]
            pack = md.get_bars_with_intraday_synthesis(ts0, d8, hms, limit=count, adjust=("qfq_at_asof" if adj == "qfq" else "raw"), session_id=sid)
            return [_make_bar_obj(str(b["trade_date"]), None, b["open"], b["high"], b["low"], b["close"], float(b["vol_lots"]) if b.get("vol_lots") is not None else float(b.get("volume") or 0.0) / 100.0, float(b.get("amount") or 0.0)) for b in (pack.get("bars") or [])]
        if method == "index_daily_bars":
            count = max(1, int(kwargs.get("count") or (args[1] if len(args) > 1 else 40)))
            if ts0.startswith("880008"):
                return [{"date8": norm_date8(r.get("date")), "o": float(r.get("open") or r.get("close") or 0.0), "h": float(r.get("high") or r.get("close") or 0.0), "l": float(r.get("low") or r.get("close") or 0.0), "c": float(r.get("close") or 0.0), "amount": float(r.get("amount") or 0.0) or None} for r in md._query_index_880008_at(w_daily, limit=count, session_id=sid) if float(r.get("close") or 0.0) > 0]  # noqa: SLF001
            return [{"date8": b["trade_date"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"], "amount": b.get("amount")} for b in md.get_daily_bars(ts0, w_daily, limit=count, adjust="raw", session_id=sid)]
        if method == "today_ticks":
            return [types.SimpleNamespace(time_label=b["time"], price=float(b["close"]), volume=max(1, int(round(float(b.get("vol_lots") or 0.0)))), side="B" if float(b["close"]) >= float(b["open"]) else "S", order_count=1, event_kind="trade") for b in (md.get_intraday_bars(ts0, d8, as_of_time=hms, freq="auto", session_id=sid).get("bars") or [])] if ts0 else []
        if method == "xdxr":
            return [{"date": str(ca["event_date"]), "category": 1, "type": "除权除息", "fenhong": round(float(ca.get("c") or 0.0) * 10.0, 4), "songzhuangu": round((float(ca.get("m") or 1.0) - 1.0) * 10.0, 4), "peigu": None, "peigujia": None} for ca in md.get_corp_actions([ts0], "19900101", w_daily, session_id=sid)] if ts0 else []
        if method == "free_float":
            return _query_free_float(md, ts0, w_daily) if ts0 else None
        return None

    def sim_panel_json(name: str, sim_ctx: SimContext) -> dict[str, Any] | None:
        d8 = norm_date8(sim_ctx.as_of_date)
        if not d8:
            return None
        hms, sid = _norm_time_hms(sim_ctx.as_of_time, "15:00:00"), str(sim_ctx.session_id or "default")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        asof_s = f"{date8_to_iso(d8)} {hms}"

        if name == "focus_levels":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            raw_c = (list(st.get("watchlist") or []) + [k for k, v in (st.get("positions") or {}).items() if isinstance(v, dict) and int(v.get("qty") or 0) > 0]) if st else []
            codes_seen = list(dict.fromkeys(c for x in raw_c if (c := normalize_ts_code(str(x or "")))))
            return {"meta": {"replay": True, "as_of": asof_s}, "items": [{"code": c, "name": md.get_stock_name(c) or c} for c in codes_seen]}

        if name == "alert_plan_persistent":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            return _load_sim_alerts(store, str(st["uid"]), d8, hms) if st is not None else _empty_sim_alerts_doc(d8, hms)
        if name in ("selection_pool", "selection_filter"):
            if (st := _resolve_replay_state(store, session_id=sim_ctx.session_id)) is not None and isinstance(sb := _read_json_ro(_sandbox_path(store, str(st["uid"]), name)), dict):
                return sb
            return {} if name == "selection_filter" else {"meta": {"schema_version": "2.0.0", "document_type": "selection_pool", "updated_at": asof_s, "source": "sim:replay"}, "current": "", "pools": {}}
        if name == "amv_live":
            return _build_amv_live_replay(store, md, sim_ctx)
        if name == "intraday":
            return _build_intraday_panel_replay(md, sim_ctx)
        if name == "selection_latest":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            return md.build_replay_selection_stocks(d8, hms, session_id=sid, watch_codes=list(st.get("watchlist") or []) if st else [])
        if name == "etf_snapshot_latest":
            return md.build_replay_selection_etfs(d8, hms, session_id=sid)
        if name == "watchlist":
            if (st := _resolve_replay_state(store, session_id=sim_ctx.session_id)) is None:
                return _build_watchlist_doc_from_codes([], md)
            sb = _read_json_ro(_sandbox_path(store, st["uid"], "watchlist"))
            return sb if isinstance(sb, dict) else _build_watchlist_doc_from_codes(list(st.get("watchlist") or []), md)
        if name == "watchlist_quotes":
            wl_doc = sim_panel_json("watchlist", sim_ctx) or {}
            codes = [str(it["code"]) for it in (wl_doc.get("items") or []) if isinstance(it, dict) and it.get("kind", "stock") == "stock" and it.get("code")]
            return {"meta": {"schema_version": "1.0.0", "source": "sim:replay"}, "asof": asof_s, "quotes": (sim_quotes("live_snapshot", sim_ctx, codes) or {}).get("quotes") or {}}

        for arch_d in (w_daily, d8 if (parse_hhmm(hms) >= 1500 or sim_ctx.reveal) else ""):
            if arch_d and isinstance(doc := _read_json_ro(_paths.PANEL_HISTORY_DIR / arch_d / f"{name}.json"), dict):
                return doc

        if name in ("amv_regime_latest", "position_cap_latest"):
            reg_doc, cap_doc = _rebuilt_regime_and_cap(md, sim_ctx)
            return reg_doc if name == "amv_regime_latest" else cap_doc
        if name in ("panic_breadth", "index_flow_series_880008"):
            if not isinstance(raw := _read_json_ro(_paths.panel_path(name)), dict):
                return None
            ser = _filter_series_le(raw, w_daily)
            if name == "panic_breadth":
                return {"meta": dict(raw.get("meta") or {}, replay_watermark=w_daily), "series": ser}
            return {"meta": dict(raw.get("meta") or {}, last=(ser[-1]["date"] if ser else ""), n=len(ser), replay=True), "latest": dict(ser[-1]) if ser else {}, "series": ser}
        if name == "amv_live_sector_track":
            raw = _read_json_ro(_paths.panel_path("amv_live_sector_track"))
            with contextlib.suppress(Exception):
                from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
                if callable(track_fn := getattr(_replay_amv, "build_sector_track_doc", None)) and isinstance(built := track_fn(md, sim_ctx, raw_panel_doc=raw if isinstance(raw, dict) else None), dict):
                    return built
            if not isinstance(raw, dict) or not isinstance(src_dates := raw.get("dates"), dict):
                return None
            sliced = {dk: (frames if dk8 < d8 else [fr for fr in frames if isinstance(fr, dict) and str(fr.get("ts") or "") <= asof_s]) for dk, frames in src_dates.items() if (dk8 := norm_date8(dk)) and dk8 <= d8 and (dk8 < d8 or isinstance(frames, list))}
            return {"meta": dict(raw.get("meta") or {}, replay=True, as_of=asof_s), "dates": sliced}
        return None

    def sim_state_json(name: str, sim_ctx: SimContext) -> dict[str, Any] | None:
        if name != "ui_notes":
            return None
        if (st := _resolve_replay_state(store, session_id=sim_ctx.session_id)) is None:
            return {"notes": []}
        return doc if isinstance(doc := _read_json_ro(_sandbox_path(store, st["uid"], "ui_notes")), dict) else {"notes": []}

    def sim_write_sandbox(kind: str, name: str, payload: Any, sim_ctx: SimContext) -> Any:
        if (st := _resolve_replay_state(store, session_id=sim_ctx.session_id)) is None:
            return None
        uid, d8 = str(st["uid"]), norm_date8(sim_ctx.as_of_date) or norm_date8(st.get("trade_date"))
        hms = _norm_time_hms(sim_ctx.as_of_time, _norm_time_hms(st.get("sim_time"), "09:30:00"))
        if name in ("watchlist", "alert_plan", "selection_pool", "selection_filter") and kind in ("panel_write", "panel_lock"):
            target = _sandbox_path(store, uid, name)
            if kind == "panel_lock":
                return target
            if not isinstance(payload, dict):
                return None
            atomic_write_json_file(target, _normalize_sim_alerts_doc(payload, d8, hms) if name == "alert_plan" else payload, indent=2)
            if name == "watchlist":
                st["watchlist"] = [c for it in (payload.get("items") or []) if isinstance(it, dict) and it.get("kind", "stock") == "stock" and it.get("code") and (c := normalize_ts_code(str(it["code"])))]
                store.save_universe(st)
                _invalidate_fast_state(uid)
            return target
        if name == "alert_flow" and kind == "jsonl_append" and isinstance(payload, dict):
            append_jsonl_line(target := _sandbox_path(store, uid, "alert_flow"), json.dumps(payload, ensure_ascii=False))
            return target
        if name == "ui_notes" and kind == "state_write" and isinstance(payload, dict):
            atomic_write_json_file(target := _sandbox_path(store, uid, "ui_notes"), payload, indent=2)
            return target
        return None

    def sim_alert_flow_read(sim_ctx_or_n: Any = None, n: int = 200, trade_date: str | None = None) -> list[dict[str, Any]]:
        is_int = isinstance(sim_ctx_or_n, int) and not isinstance(sim_ctx_or_n, bool)
        sid = None if is_int else getattr(sim_ctx_or_n, "session_id", None)
        st = _resolve_replay_state(store, session_id=sid)
        return _read_sim_alert_flow(store, str(st["uid"]), n=int((sim_ctx_or_n if is_int else n) or 200), trade_date=trade_date) if st is not None else []

    def sim_kline_intraday_bar(ts_code: str, sim_ctx: SimContext) -> dict[str, Any]:
        d8, hms, sid = norm_date8(sim_ctx.as_of_date), _norm_time_hms(sim_ctx.as_of_time, "15:00:00"), str(sim_ctx.session_id or "default")
        pack = md.get_bars_with_intraday_synthesis(ts_code, d8, hms, limit=120, adjust="qfq_at_asof", session_id=sid)
        pack["auction"] = md.get_auction_series(ts_code, d8, hms, session_id=sid)
        return pack

    def sim_amv_live(sim_ctx: SimContext) -> dict[str, Any] | None:
        with contextlib.suppress(Exception):
            from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
            if callable(snap_fn := getattr(_replay_amv, "build_amv_stocks_snapshot", None)) and isinstance(snap := snap_fn(md, sim_ctx), dict) and snap.get("stocks") is not None:
                return snap
        return _build_amv_live_replay(store, md, sim_ctx)

    hooks = {
        "sim.clock_resolve": clock_resolve, "sim.quotes": sim_quotes, "sim.panel_json": sim_panel_json,
        "sim.state_json": sim_state_json, "sim.write_sandbox": sim_write_sandbox, "sim.alert_flow_read": sim_alert_flow_read,
        "sim.kline_intraday_bar": sim_kline_intraday_bar, "sim.amv_live": sim_amv_live,
        "sim.panic_live": lambda store_doc, stage_info, legacy, sim_ctx: _build_panic_live_replay(md, store_doc, stage_info, legacy, sim_ctx),
    }
    if callable(reg := getattr(ctx, "register_hook", None)):
        for hname, hfn in hooks.items():
            reg(hname, hfn)
    return hooks
