# -*- coding: utf-8 -*-
"""app/plugins/sim/replay.py · 模式三：全盘时光机战役引擎 + Core 0.4.0 可插拔钩子提供者。

严守 docs/CONTRACT.md §4.13 契约与双门禁红线：
  - 仅从 app.core.contract / app.core.paths 导入允许符号；
  - 零 sqlite3 直连、零外网请求、零写生产目录；
  - 所有沙箱落盘经 atomic_write_json_file / append_jsonl_line / SimStore 落入 data/panel_v2/sim/universes/<uid>/。
"""
from __future__ import annotations

import contextlib
import copy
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
    BREADTH_CODES,
    INDEX_CODES_10,
    INDEX_NAMES,
    SimMarketData,
    build_instant_exec_bar,
    date8_to_iso,
    norm_date8,
    parse_hhmm,
)
from app.plugins.sim.matching import (
    apply_fill_to_state,
    calc_fees,
    calc_limit_prices,
    calc_pending_buy_fees,
    compute_available_qty,
    compute_equity,
    evaluate_cond_orders,
    execute_order,
    normalize_ts_code,
    price_decimals,
    roll_to_date,
    round_price,
    sync_frozen_fields,
    sync_position_fields,
    tick_size,
    universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str
from app.shared.ashare_matching import (
    is_bar_in_trading_session,
    match_open_auction,
)

__all__ = [
    "ACTIVE_REPLAY_PLUGINS",
    "DEFAULT_LOCKED_PLUGINS",
    "build_replay_session_payload",
    "flush_campaign",
    "get_active_replay",
    "get_windows_and_presets",
    "invalidate_fast_state",
    "jump_anomaly_campaign",
    "next_day_campaign",
    "register_sim_hooks",
    "reveal_campaign",
    "save_premarket_note",
    "start_campaign",
    "step_campaign",
    "stop_campaign",
    "sync_fast_state_to_disk",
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
    "alert",
    "selection",
    "sim",
    "paper",
)
DEFAULT_LOCKED_PLUGINS: list[str] = [
    "concept",
    "valuation",
    "ops",
    "daxiao",
]
_TIER_LABELS: dict[str, str] = {
    "full_fidelity": "满血20日",
    "campaign_65d": "65日战役",
    "dojo_2y": "2年道场",
    "online_eltdx": "在线全历史",
}
_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))

# Turbo 节流内存态缓存：uid -> (disk_mtime_ns, state_dict)，每 5 步或事件/退出时 flush 落盘
_FAST_LOCK = threading.RLock()
_FAST_STATE_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}
_FAST_DIRTY_STEPS: dict[str, int] = {}
_FAST_FLUSH_INTERVAL = 5

_SESSION_JUMP_TARGETS: frozenset[str] = frozenset({
    "09:25",
    "09:30",
    "10:00",
    "10:30",
    "11:30",
    "13:00",
    "14:30",
    "15:00",
})


def _state_disk_mtime_ns(store: SimStore, uid: str) -> int:
    try:
        return int((store.universe_dir(uid) / "state.json").stat().st_mtime_ns)
    except OSError:
        return -1


def _invalidate_fast_state(uid: str | None = None) -> None:
    with _FAST_LOCK:
        if uid is None:
            _FAST_STATE_CACHE.clear()
            _FAST_DIRTY_STEPS.clear()
        else:
            _FAST_STATE_CACHE.pop(str(uid), None)
            _FAST_DIRTY_STEPS.pop(str(uid), None)


def invalidate_fast_state(uid: str | None = None) -> None:
    """清理指定宇宙的 Turbo 内存态脏缓存。"""
    _invalidate_fast_state(uid)


def sync_fast_state_to_disk(store: SimStore, uid: str) -> bool:
    """将指定宇宙可能尚未落盘的 Turbo 脏态安全刷入磁盘（需在 universe_lock 保护下防丢步/丢更新）。"""
    uid_s = str(uid or "").strip()
    if not uid_s:
        return False
    with universe_lock(uid_s):
        with _FAST_LOCK:
            hit = _FAST_STATE_CACHE.pop(uid_s, None)
            _FAST_DIRTY_STEPS.pop(uid_s, None)
            if hit is None:
                return False
            cached_mtime, cached_st = hit
            cur_mtime = _state_disk_mtime_ns(store, uid_s)
            if cur_mtime == cached_mtime and cached_st.get("mode") == "tm_campaign" and not cached_st.get("archived"):
                store.save_universe(cached_st)
                return True
    return False


def _resolve_replay_uid(store: SimStore, session_id: str | None = None) -> str | None:
    if session_id and session_id != "active":
        return str(session_id)
    idx = store.get_index()
    uid = idx.get("active_replay_id")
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


def _read_json_ro(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        if path.is_file():
            if path.suffix == ".gz":
                import gzip  # noqa: PLC0415
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    raw = fh.read()
            else:
                raw = path.read_text(encoding="utf-8")
            return json.loads(raw) if raw.strip() else None
        gz_path = Path(str(path) + ".gz")
        if gz_path.is_file():
            import gzip  # noqa: PLC0415
            with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                raw = fh.read()
            return json.loads(raw) if raw.strip() else None
        return None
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


def _live_quote_phase(hms: str) -> str:
    hm = parse_hhmm(hms)
    if hm >= 1500:
        return "post_close"
    if hm < 925:
        return "pre_open"
    return "intraday"


def _elapsed_trading_minutes(hms_or_hm: Any) -> int:
    hm = parse_hhmm(hms_or_hm)
    if hm < 930:
        return 0
    if hm <= 1130:
        return max(1, (hm // 100 - 9) * 60 + (hm % 100 - 30))
    if hm < 1300:
        return 120
    if hm >= 1500:
        return 240
    return min(240, 120 + (hm // 100 - 13) * 60 + (hm % 100))


def _classify_date_tier(date8: str, windows: dict[str, Any]) -> tuple[str, str, bool, bool]:
    d8 = norm_date8(date8)
    ff = windows.get("full_fidelity") or {}
    c65 = windows.get("campaign_65d") or {}
    d2y = windows.get("dojo_2y") or {}
    src = windows.get("sources") or {}
    news = src.get("news") or {}
    rev = src.get("daily_review") or {}
    has_news = bool(news.get("available") and news.get("start") and news.get("end") and news["start"] <= d8 <= news["end"])
    has_rev = bool(rev.get("available") and rev.get("start") and rev.get("end") and rev["start"] <= d8 <= rev["end"])
    if ff.get("available") and ff.get("start") <= d8 <= ff.get("end"):
        return "full_fidelity", _TIER_LABELS["full_fidelity"], True, True
    if c65.get("available") and c65.get("start") <= d8 <= c65.get("end"):
        return "campaign_65d", _TIER_LABELS["campaign_65d"], has_news, True
    if d2y.get("available") and d2y.get("start") <= d8 <= d2y.get("end"):
        return "dojo_2y", _TIER_LABELS["dojo_2y"], has_news, has_rev
    if (windows.get("online_eltdx") or {}).get("available"):
        return "online_eltdx", _TIER_LABELS["online_eltdx"], has_news, has_rev
    return "dojo_2y", _TIER_LABELS["dojo_2y"], has_news, has_rev


def _next_trading_date(md: SimMarketData, cur_date8: str) -> str:
    d8 = norm_date8(cur_date8)
    nxt = md.next_trading_date(d8)
    if nxt:
        return nxt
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


def _sandbox_alerts_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "sim_alerts.json"


def _sandbox_alert_flow_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "sim_alert_flow.jsonl"


def _sandbox_selection_pool_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "selection_pool.json"


def _sandbox_selection_filter_path(store: SimStore, uid: str) -> Path:
    return store.universe_dir(uid) / "selection_filter.json"


def _empty_sim_alerts_doc(d8: str, hms: str) -> dict[str, Any]:
    ts_str = f"{date8_to_iso(d8)} {hms}" if d8 else now_str()
    return {
        "meta": {
            "schema_version": 2,
            "persistent": True,
            "trade_date": d8,
            "channels": {"page": True, "sound": True, "qq": False, "auto_pause": True},
            "created_at": ts_str,
            "updated_at": ts_str,
            "generated_at": ts_str,
            "source": "sim:replay",
        },
        "plans": [],
    }


def _normalize_sim_alerts_doc(raw: Any, d8: str, hms: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("plans"), list):
        return _empty_sim_alerts_doc(d8, hms)
    doc = copy.deepcopy(raw)
    meta = doc.setdefault("meta", {})
    meta.setdefault("schema_version", 2)
    meta["persistent"] = True
    meta.setdefault("trade_date", d8)
    ch_raw = meta.get("channels") if isinstance(meta.get("channels"), dict) else {}
    meta["channels"] = {
        "page": bool(ch_raw.get("page", True)),
        "sound": bool(ch_raw.get("sound", True)),
        "qq": False,  # 回放态强制屏蔽 QQ 外推
        "auto_pause": bool(ch_raw.get("auto_pause", True)),
    }
    return doc


def _load_sim_alerts(store: SimStore, uid: str, d8: str, hms: str) -> dict[str, Any]:
    raw = _read_json_ro(_sandbox_alerts_path(store, uid))
    return _normalize_sim_alerts_doc(raw, d8, hms)


def _read_sim_alert_flow(
    store: SimStore,
    uid: str,
    *,
    n: int = 200,
    trade_date: str | None = None,
) -> list[dict[str, Any]]:
    path = _sandbox_alert_flow_path(store, uid)
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    limit = max(1, int(n or 200))
    want_td = norm_date8(trade_date) if trade_date else ""
    for ln in reversed(lines):
        s = ln.strip()
        if not s:
            continue
        try:
            rec = json.loads(s)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if want_td and norm_date8(rec.get("trade_date")) != want_td:
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------ 窗口与预设战役生成


def get_windows_and_presets(md: SimMarketData) -> dict[str, Any]:
    """探测本地三大历史窗口 + 纯在线 eltdx，并自动生成经典预设战役。"""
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

    if not presets and all_dates:
        tail = all_dates[-10:] if len(all_dates) > 10 else all_dates
        for i, d8 in enumerate(tail[:4]):
            _add_preset(
                f"auto_day_{i + 1}",
                f"历史战役 {date8_to_iso(d8)}",
                "基于历史 1m/日线行情的多日连续推演。",
                d8,
                min(5, max(1, len(all_dates) - all_dates.index(d8))),
                ["历史回放"],
            )

    return {
        "windows": windows,
        "presets": presets[:6],
        "active_plugins": list(ACTIVE_REPLAY_PLUGINS),
        "locked_plugins": list(DEFAULT_LOCKED_PLUGINS),
    }


# ------------------------------------------------------------ 会话视图装配（100% 对齐 shell_sim.js）


def _mark_prices_for_state(state: dict[str, Any], md: SimMarketData) -> dict[str, float]:
    uid = str(state.get("uid") or "default")
    d8 = str(state.get("trade_date") or "")
    hms = str(state.get("sim_time") or "08:30:00")
    out: dict[str, float] = {}
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        pack = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=5, adjust="raw", session_id=uid)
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
    # 若旧会话持久化了 alert/selection/event 锁定，自动解封保持与最新 DEFAULT_LOCKED_PLUGINS 一致
    raw_locked = list(rm.get("locked_plugins") or DEFAULT_LOCKED_PLUGINS)
    locked = [p for p in raw_locked if p not in ("alert", "selection", "event")]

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

    wl_codes = list(state.get("watchlist") or [])
    wl_rows: list[dict[str, Any]] = []
    for code in wl_codes:
        ts = normalize_ts_code(str(code))
        if not ts:
            continue
        pack = (
            md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=3, adjust="raw", session_id=uid)
            if refresh_marks
            else {}
        )
        last_p = pack.get("last_price")
        prev_c = pack.get("prev_close")
        pct = (
            round((float(last_p) / float(prev_c) - 1.0) * 100.0, 2)
            if (last_p and prev_c and float(prev_c) > 0)
            else None
        )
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
        "preload": _preload.get_preload_status(uid),
    }


def _resolve_replay_state(store: SimStore, session_id: str | None = None) -> dict[str, Any] | None:
    uid_hint: str | None = None
    if session_id and session_id != "active":
        uid_hint = str(session_id)
    else:
        idx = store.get_index()
        uid_hint = idx.get("active_replay_id")
    if not uid_hint:
        return None

    with _FAST_LOCK:
        hit = _FAST_STATE_CACHE.get(uid_hint)
        if hit is not None:
            cached_mtime, cached_st = hit
            cur_mtime = _state_disk_mtime_ns(store, uid_hint)
            if cur_mtime == cached_mtime and cached_st.get("mode") == "tm_campaign" and not cached_st.get("archived"):
                return copy.deepcopy(cached_st)
            _FAST_STATE_CACHE.pop(uid_hint, None)
            _FAST_DIRTY_STEPS.pop(uid_hint, None)

    st = store.get_universe(uid_hint)
    if st and st.get("mode") == "tm_campaign" and not st.get("archived"):
        return st
    return None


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
    preload_half: str = "full",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """第一幕：启动多日全盘时光机战役（默认停在 08:30:00 盘前晨读，并预热当日全景缓存）。"""
    d8 = norm_date8(start_date)
    if not d8:
        raise ValueError(f"非法起始日期: {start_date!r}（需 YYYYMMDD）")

    # 切换战役前释放前一个会话的纯内存缓存
    prev_active = store.get_active_universe("replay")
    if prev_active is not None:
        prev_uid = str(prev_active.get("uid") or "")
        with universe_lock(prev_uid):
            _invalidate_fast_state(prev_uid)
            md.clear_mem_cache(prev_uid)
            _preload.clear_session_preload(prev_uid)

    windows = md.detect_data_windows()
    tier, tier_label, has_news, has_rev = _classify_date_tier(d8, windows)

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
    uid = str(state["uid"])
    _invalidate_fast_state(uid)

    wl_doc = _build_watchlist_doc_from_codes(wl_codes, md)
    atomic_write_json_file(_sandbox_watchlist_path(store, uid), wl_doc, indent=2)

    # 并行预热当日/半日全景数据（1m 行情 + 恐慌度表 + T-1 情绪/温度计 + 0AMV + 外盘，容错降级）
    try:
        _preload.preload_replay_day(store, md, uid, d8, half=preload_half, watch_codes=wl_codes, wait_budget_s=5.0)
    except Exception:  # noqa: BLE001
        try:
            md.prewarm_day(uid, d8, watch_codes=wl_codes)
        except Exception:  # noqa: BLE001
            pass

    session = build_replay_session_payload(state, store, md)
    return session, state


@_locked_replay_uid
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
    _invalidate_fast_state(st["uid"])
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
    if 1130 < cur_hm < 1300:
        cur_hm = 1300
    if target_time:
        raw_tgt = max(830, min(1500, parse_hhmm(target_time)))
        tgt = max(cur_hm, raw_tgt)
        if 1130 < tgt < 1300:
            tgt = 1300 if cur_hm >= 1130 else 1130
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00"
    s = str(step or "").strip().lower()
    if s in ("close", "15:00", "15:00:00"):
        return "15:00:00"
    s_hhmm = s[:5] if len(s) >= 5 and s[2:3] == ":" else s
    if s_hhmm in _SESSION_JUMP_TARGETS:
        tgt = max(cur_hm, parse_hhmm(s_hhmm))
        if 1130 < tgt < 1300:
            tgt = 1300 if cur_hm >= 1130 else 1130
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


# ------------------------------------------------------------ 回放实时模拟预警评估器


def _cmp_op(val: float, op: str, thr: float) -> bool:
    if op == "<":
        return val < thr
    if op == "<=":
        return val <= thr
    if op == ">":
        return val > thr
    if op == ">=":
        return val >= thr
    if op == "==":
        return abs(val - thr) <= 1e-6
    if op == "!=":
        return abs(val - thr) > 1e-6
    return False


def _in_alert_window(hhmm_str: str, window: Any) -> bool:
    w = str(window or "").strip()
    if not w or "-" not in w:
        return True
    parts = w.split("-", 1)
    lo, hi = parts[0].strip()[:5], parts[1].strip()[:5]
    if len(lo) == 5 and len(hi) == 5:
        return lo <= hhmm_str <= hi
    return True


def _extract_alert_terms(plan: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    cond = plan.get("condition")
    if isinstance(cond, dict) and isinstance(cond.get("terms"), list) and cond["terms"]:
        logic = str(cond.get("logic") or "AND").upper()
        terms = [t for t in cond["terms"] if isinstance(t, dict)]
        return logic, terms
    # 兼容扁平测试/快捷格式 {kind, code, value/target, op}
    kind = str(plan.get("kind") or "").upper()
    code = str(plan.get("code") or plan.get("ts_code") or "").strip()
    val = plan.get("value") if plan.get("value") is not None else plan.get("target")
    if not kind or val is None:
        return "AND", []
    op = str(plan.get("op") or "").strip()
    if kind == "PRICE_ABOVE":
        return "AND", [{"metric": "stock_price", "code": code, "op": op or ">=", "value": float(val)}]
    if kind == "PRICE_BELOW":
        return "AND", [{"metric": "stock_price", "code": code, "op": op or "<=", "value": float(val)}]
    if kind == "CHANGE_PCT":
        return "AND", [{"metric": "change_pct", "code": code, "op": op or (">=" if float(val) >= 0 else "<="), "value": float(val)}]
    if kind == "MA_BELOW":
        line = str(plan.get("line") or plan.get("ma") or "ma5")
        return "AND", [{"metric": "price_vs_line", "code": code, "line": line, "op": op or "<", "value": 0.0}]
    if kind == "MA_ABOVE":
        line = str(plan.get("line") or plan.get("ma") or "ma5")
        return "AND", [{"metric": "price_vs_line", "code": code, "line": line, "op": op or ">", "value": 0.0}]
    if kind == "INDEX_PCT_BELOW":
        return "AND", [{"metric": "index_pct", "code": code or "880008.SH", "op": op or "<", "value": float(val)}]
    if kind == "INDEX_PRICE_BELOW":
        return "AND", [{"metric": "index_price", "code": code or "880008.SH", "op": op or "<", "value": float(val)}]
    return "AND", []


def _compute_line_ref(
    md: SimMarketData,
    code: str,
    d8: str,
    line_kind: str,
    cur_close: float,
    *,
    session_id: str,
    hist_cache: dict[str, list[float]],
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
        if len(closes) >= n and n > 0:
            return sum(closes[-n:]) / float(n)
        return None
    if lk in ("yellow", "white"):
        y_ser, w_ser = md._yellow_white(closes)  # noqa: SLF001
        ser = y_ser if lk == "yellow" else w_ser
        return float(ser[-1]) if (ser and ser[-1] is not None) else None
    return None


def _scan_sim_alerts(
    store: SimStore,
    md: SimMarketData,
    uid: str,
    d8: str,
    prev_hms: str,
    target_hms: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """扫描 (prev_hms, target_hms] 内所有候选命中的模拟预警，按最早触发时刻升序返回。"""
    doc = _load_sim_alerts(store, uid, d8, target_hms)
    plans = [
        p for p in (doc.get("plans") or [])
        if isinstance(p, dict)
        and p.get("enabled") is not False
        and str(p.get("state") or "PENDING").upper() in ("PENDING", "MONITORING")
    ]
    prev_hm = parse_hhmm(prev_hms)
    tgt_hm = parse_hhmm(target_hms)
    if not plans or tgt_hm <= prev_hm:
        return doc, []

    # 收集涉及标的并预载 1m
    needed_codes: set[str] = set()
    for p in plans:
        _, terms = _extract_alert_terms(p)
        for t in terms:
            c = normalize_ts_code(str(t.get("code") or ""))
            if c:
                needed_codes.add(c)
    if needed_codes:
        md.mem_cache.batch_load_1m_days(uid, sorted(needed_codes), [d8])

    bars_by_code: dict[str, list[dict[str, Any]]] = {}
    prev_close_by_code: dict[str, float | None] = {}
    hist_closes_cache: dict[str, list[float]] = {}
    for c in needed_codes:
        pack = md.get_intraday_bars(c, d8, as_of_time=tgt_hm, freq="auto", session_id=uid)
        bars_by_code[c] = list(pack.get("bars") or [])
        hist = md.get_daily_bars(c, d8, limit=1, adjust="raw", strict_before=True, session_id=uid)
        pc = float(hist[-1]["raw_close"]) if hist else (float(pack["prev_close"]) if pack.get("prev_close") else None)
        prev_close_by_code[c] = pc

    # 建立每个标的 (hhmm -> bar) 与 running day_low
    bar_idx: dict[str, dict[int, dict[str, Any]]] = {}
    day_low_idx: dict[str, dict[int, float]] = {}
    all_hms: set[int] = set()
    for c, blist in bars_by_code.items():
        cmap: dict[int, dict[str, Any]] = {}
        dlmap: dict[int, float] = {}
        run_low = float("inf")
        for b in blist:
            hm = int(b["hhmm"])
            lo = float(b["low"])
            if lo > 0:
                run_low = min(run_low, lo)
            cmap[hm] = b
            dlmap[hm] = run_low if run_low < float("inf") else lo
            if prev_hm < hm <= tgt_hm:
                all_hms.add(hm)
        bar_idx[c] = cmap
        day_low_idx[c] = dlmap

    if not all_hms:
        return doc, []

    sorted_hms = sorted(all_hms)
    hits: list[dict[str, Any]] = []
    hit_dp_ids: set[str] = set()

    for hm in sorted_hms:
        hhmm_str = f"{hm // 100:02d}:{hm % 100:02d}"
        for p in plans:
            dp_id = str(p.get("dp_id") or "")
            if not dp_id or dp_id in hit_dp_ids:
                continue
            if not _in_alert_window(hhmm_str, p.get("window")):
                continue
            logic, terms = _extract_alert_terms(p)
            if not terms:
                continue

            results: list[bool] = []
            trig_vals: list[dict[str, Any]] = []
            first_code = ""
            first_price: float | None = None

            for t in terms:
                metric = str(t.get("metric") or "").lower()
                op = str(t.get("op") or "<")
                thr = float(t.get("value") or 0.0)
                c = normalize_ts_code(str(t.get("code") or "880008.SH"))
                if not first_code:
                    first_code = c
                b = (bar_idx.get(c) or {}).get(hm)
                if b is None:
                    # 若当前分钟无 bar，用该分钟之前最新一根
                    prev_b = None
                    for cand_b in bars_by_code.get(c) or []:
                        if int(cand_b["hhmm"]) <= hm:
                            prev_b = cand_b
                        else:
                            break
                    b = prev_b
                if b is None:
                    results.append(False)
                    continue

                o, h, l, cl = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
                pc = prev_close_by_code.get(c)
                if first_price is None:
                    first_price = cl

                actual: float | None = None
                if metric in ("stock_price", "index_price"):
                    probe = h if op in (">", ">=") else (l if op in ("<", "<=") else cl)
                    actual = probe
                elif metric == "day_low":
                    dl = (day_low_idx.get(c) or {}).get(hm, l)
                    line_k = t.get("line")
                    if line_k:
                        ref_line = _compute_line_ref(
                            md, c, d8, str(line_k), cl, session_id=uid, hist_cache=hist_closes_cache
                        )
                        actual = (dl - ref_line) if ref_line is not None else None
                    else:
                        actual = dl
                elif metric in ("change_pct", "index_pct"):
                    if pc and pc > 0:
                        probe = h if op in (">", ">=") else (l if op in ("<", "<=") else cl)
                        actual = round((probe / pc - 1.0) * 100.0, 4)
                elif metric == "price_vs_line":
                    line_k = str(t.get("line") or "ma5")
                    ref_line = _compute_line_ref(
                        md, c, d8, line_k, cl, session_id=uid, hist_cache=hist_closes_cache
                    )
                    if ref_line is not None:
                        probe = h if op in (">", ">=") else (l if op in ("<", "<=") else cl)
                        actual = round(probe - ref_line, 4)
                elif metric == "breadth_up":
                    br = md.get_breadth_880_replay(d8, hhmm_str, session_id=uid)
                    td_br = br.get("today") or {}
                    if td_br.get("up") is not None and td_br.get("total"):
                        actual = round(float(td_br["up"]) / float(td_br["total"]) * 100.0, 2)

                ok = actual is not None and _cmp_op(actual, op, thr)
                results.append(ok)
                if ok:
                    trig_vals.append({
                        "metric": metric,
                        "code": c,
                        "op": op,
                        "threshold": thr,
                        "actual": round(float(actual), 4),
                    })

            matched = all(results) if logic == "AND" else any(results)
            if matched and results:
                hit_dp_ids.add(dp_id)
                theme = str(p.get("theme") or dp_id)
                hits.append({
                    "hhmm": hm,
                    "time": hhmm_str,
                    "time_hms": f"{hhmm_str}:00",
                    "dp_id": dp_id,
                    "kind": str(p.get("kind") or ""),
                    "code": first_code,
                    "ts_code": first_code,
                    "theme": theme,
                    "severity": str(p.get("severity") or "notify"),
                    "price": first_price,
                    "trigger_values": trig_vals,
                    "detail": f"🔔 预警命中 [{hhmm_str}] {theme}",
                })

    return doc, hits


def _commit_sim_alert_hits(
    store: SimStore,
    uid: str,
    d8: str,
    doc: dict[str, Any],
    hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """将已确认在 <= final_hms 触发的模拟预警回写 sim_alerts.json 并追加 sim_alert_flow.jsonl。"""
    if not hits:
        return []
    iso = date8_to_iso(d8)
    by_dp = {h["dp_id"]: h for h in hits}
    changed = False
    for p in doc.get("plans") or []:
        if not isinstance(p, dict):
            continue
        dp_id = str(p.get("dp_id") or "")
        hit = by_dp.get(dp_id)
        if hit is None:
            continue
        prev_state = str(p.get("state") or "PENDING")
        hit_ts = f"{iso} {hit['time_hms']}"
        p["state"] = "HIT"
        p["state_since"] = hit_ts
        p["updated_at"] = hit_ts
        p["last_hit"] = {
            "ts": hit_ts,
            "trade_date": d8,
            "time": hit["time"],
            "price": hit.get("price"),
            "trigger_values": hit.get("trigger_values") or [],
        }
        changed = True
        append_jsonl_line(
            _sandbox_alert_flow_path(store, uid),
            json.dumps(
                {
                    "ts": hit_ts,
                    "trade_date": d8,
                    "dp_id": dp_id,
                    "theme": p.get("theme") or "",
                    "from": prev_state,
                    "to": "HIT",
                    "reason": hit["detail"],
                    "exit": p.get("exit") or "L2",
                    "by": "sim_replay",
                    "trigger_values": hit.get("trigger_values") or [],
                    "delivery": {"silent": False, "status": "confirmed", "status_cn": "已确认", "sim": True},
                },
                ensure_ascii=False,
            ),
        )
    if changed:
        last_ts = f"{iso} {hits[-1]['time_hms']}"
        meta = doc.setdefault("meta", {})
        meta["updated_at"] = last_ts
        meta["generated_at"] = last_ts
        meta.setdefault("channels", {})["qq"] = False
        atomic_write_json_file(_sandbox_alerts_path(store, uid), doc, indent=2)
    return hits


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

    uid = str(state.get("uid") or "default")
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
        hist = md.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=uid)
        prev_c = float(hist[-1]["raw_close"]) if hist else None
        lim_up, lim_dn = calc_limit_prices(prev_c, code, name) if (prev_c and prev_c > 0) else (None, None)
        eps = tick_size(code) * 0.5

        intra = md.get_intraday_bars(code, d8, as_of_time=tgt_hm, freq="auto", session_id=uid)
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
    *,
    prev_hms: str | None = None,
) -> list[dict[str, Any]]:
    """推进时钟后严格按 (prev_hms, hms] 区间分钟 Bar 补撮合未成交限价挂单与评估条件单（防倒流撮合）。"""
    uid = str(state["uid"])
    filled_events: list[dict[str, Any]] = []
    prev_hm = parse_hhmm(prev_hms) if prev_hms is not None else None
    final_hm = parse_hhmm(hms)

    pack_cache: dict[str, dict[str, Any]] = {}
    step_bars_cache: dict[str, list[dict[str, Any]]] = {}

    def _get_step_bars(code: str) -> tuple[list[dict[str, Any]], float | None, list[float]]:
        if code not in pack_cache:
            pack = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=10, adjust="raw", session_id=uid)
            pack_cache[code] = pack
            intra_all = pack.get("intraday_bars") or []
            if prev_hm is not None:
                s_bars = [
                    b for b in intra_all
                    if prev_hm < int(b.get("hhmm") or 0) <= final_hm
                    and is_bar_in_trading_session(int(b.get("hhmm") or 0))
                ]
                if not s_bars and not intra_all and final_hm >= 1500 and prev_hm < 1500 and final_hm > prev_hm:
                    tbar = pack.get("today_bar")
                    if isinstance(tbar, dict):
                        s_bars = [tbar]
            else:
                if is_bar_in_trading_session(final_hm):
                    ib = build_instant_exec_bar(pack, hms)
                    s_bars = [ib] if isinstance(ib, dict) else []
                else:
                    s_bars = []
            step_bars_cache[code] = s_bars
        pack = pack_cache[code]
        hist_closes = [
            float(x["close"])
            for x in (pack.get("bars") or [])
            if x.get("close") and norm_date8(x.get("trade_date")) < d8
        ]
        return step_bars_cache[code], pack.get("prev_close"), hist_closes

    def _resolve_open_auction_info(code: str, pc_val: float | None) -> tuple[float, bool, bool]:
        """解析当日 09:25 开盘集合竞价价格及是否开盘一字封板（仅使用开盘价，绝不泄露盘中未来高低点）。"""
        pack = pack_cache.get(code) or {}
        tbar = pack.get("today_bar")
        intra_all = pack.get("intraday_bars") or []
        first_bar: dict[str, Any] | None = None
        for b in intra_all:
            if isinstance(b, dict) and 930 <= int(b.get("hhmm") or 0) <= 1130:
                first_bar = b
                break
        open_px = 0.0
        if isinstance(tbar, dict):
            open_px = float(tbar.get("raw_open") if tbar.get("raw_open") is not None else (tbar.get("open") or 0.0))
        if open_px <= 0 and isinstance(first_bar, dict):
            open_px = float(first_bar.get("raw_open") if first_bar.get("raw_open") is not None else (first_bar.get("open") or 0.0))
        if open_px <= 0:
            # 步进到 09:25–09:30 时 intraday_bars 尚无 09:31 Bar，取首根早盘 Bar 或当日日线 open（即 09:25 已揭晓开盘价）
            try:
                early_pack = md.get_intraday_1m(code, d8, as_of_time=935, session_id=uid, allow_5m_fallback=True)
                early_bars = early_pack.get("bars") or []
                if early_bars and isinstance(early_bars[0], dict):
                    first_bar = early_bars[0]
                    open_px = float(first_bar.get("raw_open") if first_bar.get("raw_open") is not None else (first_bar.get("open") or 0.0))
            except Exception:  # noqa: BLE001
                pass
        if open_px <= 0:
            try:
                dbars = md.get_daily_bars(code, d8, limit=2, adjust="raw", session_id=uid)
                for db in reversed(dbars or []):
                    if norm_date8(db.get("trade_date")) == d8:
                        open_px = float(db.get("raw_open") if db.get("raw_open") is not None else (db.get("open") or 0.0))
                        if first_bar is None:
                            first_bar = db
                        break
            except Exception:  # noqa: BLE001
                pass
        if open_px <= 0:
            return 0.0, False, False

        sealed_up = False
        sealed_down = False
        if pc_val is not None and float(pc_val) > 0:
            nm = str(pack.get("name") or md.get_stock_name(code) or "")
            lu, ld = calc_limit_prices(float(pc_val), code, nm)
            eps = tick_size(code) * 0.5
            ref_b = first_bar if isinstance(first_bar, dict) else (tbar if isinstance(tbar, dict) else None)
            if isinstance(ref_b, dict):
                rl = float(ref_b.get("raw_low") if ref_b.get("raw_low") is not None else (ref_b.get("low") or open_px))
                rh = float(ref_b.get("raw_high") if ref_b.get("raw_high") is not None else (ref_b.get("high") or open_px))
                if open_px >= lu - eps and rl >= lu - eps:
                    sealed_up = True
                if open_px <= ld + eps and rh <= ld + eps:
                    sealed_down = True
        return open_px, sealed_up, sealed_down

    crossed_open_auction = prev_hm is not None and prev_hm < 925 and final_hm >= 925

    pending_queue = [o for o in list(state.get("pending_orders") or []) if isinstance(o, dict)]
    remaining_pending: list[dict[str, Any]] = []
    for idx_ord, ord_item in enumerate(pending_queue):
        code = normalize_ts_code(str(ord_item.get("ts_code") or ""))
        s_bars, pc, _ = _get_step_bars(code)

        cur_ord = dict(ord_item)
        rem_qty = max(0, int(cur_ord.get("qty") or 0) - int(cur_ord.get("filled_qty") or 0))
        if rem_qty <= 0:
            continue

        # 仅排除本笔挂单自身冻结，严格保留其余所有挂单冻结，杜绝资金/股数冲突或未成交时漏恢复冻结
        state["pending_orders"] = remaining_pending + pending_queue[idx_ord + 1:]
        sync_frozen_fields(state)

        fully_filled = False

        # 09:25 开盘集合竞价撮合：当步进跨越 09:25 时，对 09:25 前提交的盘前挂单先按开盘价撮合
        if crossed_open_auction:
            created_str = str(cur_ord.get("created_at") or "")
            created_d8 = norm_date8(created_str[:10]) or norm_date8(cur_ord.get("trade_date")) or d8
            created_hm = parse_hhmm(created_str[11:19]) if len(created_str) >= 16 else 0
            if created_d8 < d8 or created_hm < 925:
                open_px, sealed_up, sealed_down = _resolve_open_auction_info(code, pc)
                if open_px > 0:
                    lu_auc, ld_auc = (None, None)
                    if pc is not None and float(pc) > 0:
                        lu_auc, ld_auc = calc_limit_prices(float(pc), code, str(cur_ord.get("name") or ""))
                    auc_res = match_open_auction(
                        str(cur_ord.get("side") or ""),
                        rem_qty,
                        order_type=str(cur_ord.get("order_type") or "limit"),
                        limit_price=cur_ord.get("price") or cur_ord.get("limit_price"),
                        open_price=open_px,
                        ts_code=code,
                        limit_up=lu_auc,
                        limit_down=ld_auc,
                        sealed_up=sealed_up,
                        sealed_down=sealed_down,
                    )
                    if auc_res.get("status") in ("FILLED", "PARTIAL") and int(auc_res.get("filled_qty") or 0) > 0:
                        auc_fq = int(auc_res["filled_qty"])
                        auc_px = float(auc_res["filled_price"])
                        auc_amt = round(auc_fq * auc_px, 2)
                        side_u = str(cur_ord.get("side") or "").upper()
                        auc_fees = calc_fees(side_u, auc_amt, code, state.get("config"))
                        can_settle = True
                        if side_u == "BUY":
                            pend_f = calc_pending_buy_fees(state, exclude_order_id=cur_ord.get("order_id"), config=state.get("config"))
                            avail_c = float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0) - pend_f
                            if auc_amt + auc_fees["total"] > avail_c + 1e-6:
                                can_settle = False
                        elif side_u == "SELL":
                            pos = (state.get("positions") or {}).get(code)
                            if compute_available_qty(pos, d8, code, state=state) < auc_fq:
                                can_settle = False
                        if can_settle:
                            auc_req = {
                                **cur_ord,
                                "ts": f"{date8_to_iso(d8)} 09:25:00",
                                "qty": rem_qty,
                                "trade_date": d8,
                            }
                            auc_match = {
                                "status": auc_res["status"],
                                "filled_qty": auc_fq,
                                "filled_price": auc_px,
                                "amount": auc_amt,
                                "fees": auc_fees,
                                "slippage_bps": 0.0,
                                "reason": str(auc_res.get("reason") or "open_auction"),
                            }
                            ex_auc = apply_fill_to_state(state, auc_req, auc_match)
                            store.append_execution(uid, ex_auc)
                            filled_events.append({
                                "kind": "pending_filled",
                                "ts_code": code,
                                "order_id": cur_ord.get("order_id"),
                                "price": ex_auc["price"],
                                "qty": ex_auc["qty"],
                                "detail": f"开盘集合竞价成交 {code} {ex_auc['side']} {ex_auc['qty']}股 @ {ex_auc['price']}",
                            })
                            prev_fq = int(cur_ord.get("filled_qty") or 0)
                            prev_fp = float(cur_ord.get("filled_price") or 0.0)
                            new_fq = prev_fq + int(ex_auc["qty"])
                            cur_ord["filled_qty"] = new_fq
                            cur_ord["filled_price"] = round_price(
                                (prev_fq * prev_fp + int(ex_auc["qty"]) * float(ex_auc["price"])) / new_fq, code
                            ) if new_fq > 0 else float(ex_auc["price"])
                            rem_qty = max(0, int(cur_ord.get("qty") or 0) - new_fq)
                            if rem_qty <= 0:
                                fully_filled = True
                            else:
                                cur_ord["status"] = "PARTIAL"

        if not fully_filled and not s_bars:
            remaining_pending.append(cur_ord)
            continue

        for sb in (s_bars if not fully_filled else []):
            if rem_qty <= 0:
                fully_filled = True
                break
            sb_hms = f"{str(sb.get('time') or hms[:5])[:5]}:00"
            req = {
                **cur_ord,
                "ts": f"{date8_to_iso(d8)} {sb_hms}",
                "qty": rem_qty,
                "trade_date": d8,
                "_pending_recheck": True,
            }
            ex, res = execute_order(state, req, bar=sb, prev_close=pc)
            if ex is not None:
                store.append_execution(uid, ex)
                filled_events.append({
                    "kind": "pending_filled",
                    "ts_code": code,
                    "order_id": cur_ord.get("order_id"),
                    "price": ex["price"],
                    "qty": ex["qty"],
                    "detail": f"挂单成交 {code} {ex['side']} {ex['qty']}股 @ {ex['price']}",
                })
                prev_fq = int(cur_ord.get("filled_qty") or 0)
                prev_fp = float(cur_ord.get("filled_price") or 0.0)
                new_fq = prev_fq + int(ex["qty"])
                cur_ord["filled_qty"] = new_fq
                cur_ord["filled_price"] = round_price(
                    (prev_fq * prev_fp + int(ex["qty"]) * float(ex["price"])) / new_fq, code
                ) if new_fq > 0 else float(ex["price"])
                rem_qty = max(0, int(cur_ord.get("qty") or 0) - new_fq)
                if rem_qty <= 0:
                    fully_filled = True
                    break
                cur_ord["status"] = "PARTIAL"
        if not fully_filled and rem_qty > 0:
            remaining_pending.append(cur_ord)
    state["pending_orders"] = remaining_pending
    sync_frozen_fields(state)

    active_conds = [
        co for co in (state.get("cond_orders") or [])
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
    ]
    if active_conds:
        conds_by_code: dict[str, list[dict[str, Any]]] = {}
        for co in active_conds:
            code = normalize_ts_code(str(co.get("ts_code") or ""))
            if code:
                conds_by_code.setdefault(code, []).append(co)

        for code, code_conds in conds_by_code.items():
            s_bars, pc, hist_closes = _get_step_bars(code)
            if not s_bars:
                continue
            for sb in s_bars:
                still_active = [
                    co for co in code_conds
                    if str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
                ]
                if not still_active:
                    break
                snap = dict(sb)
                c_val = float(sb.get("close") or 0.0)
                if c_val > 0 and len(hist_closes) >= 4:
                    snap["ma5"] = round((sum(hist_closes[-4:]) + c_val) / 5.0, 3)
                sb_hms = f"{str(sb.get('time') or hms[:5])[:5]}:00"
                triggered = evaluate_cond_orders(still_active, {code: snap}, state=state)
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
                    qty = int(trig.get("qty") or 0)
                    if qty <= 0 and trig["side"] == "SELL":
                        pos = (state.get("positions") or {}).get(code)
                        qty = compute_available_qty(pos, d8, code, state=state)
                    if qty > 0:
                        c_otype = str(trig.get("order_type") or "market").strip().lower()
                        if c_otype not in ("limit", "market"):
                            c_otype = "market"
                        c_lp = trig.get("limit_price")
                        if c_otype == "limit" and (c_lp is None or float(c_lp) <= 0):
                            c_lp = trig.get("trigger_price")
                        cond_req: dict[str, Any] = {
                            "ts": f"{date8_to_iso(d8)} {sb_hms}",
                            "ts_code": code,
                            "name": md.get_stock_name(code) or code,
                            "side": trig["side"],
                            "qty": qty,
                            "order_type": c_otype,
                            "trade_date": d8,
                            "logic_tag": f"条件单:{trig['type']}",
                        }
                        if c_otype == "limit" and c_lp is not None:
                            cond_req["price"] = float(c_lp)
                        ex, res_c = execute_order(
                            state,
                            cond_req,
                            bar=snap,
                            prev_close=pc,
                        )
                        if ex is not None:
                            store.append_execution(uid, ex)
                            for co in state.get("cond_orders") or []:
                                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                                    co["status"] = "TRIGGERED"
                                    co["triggered_at"] = f"{date8_to_iso(d8)} {sb_hms}"
                            filled_events.append({
                                "kind": "cond_executed",
                                "ts_code": code,
                                "cond_id": cid,
                                "detail": f"条件单成交 {code} {ex['side']} {ex['qty']}股 @ {ex['price']}",
                            })
                        elif str(res_c.get("status") or "") == "PENDING" and c_otype == "limit" and c_lp is not None:
                            po_cond = {
                                "order_id": f"cond_{d8}_{cid[-6:]}",
                                "ts_code": code,
                                "name": cond_req["name"],
                                "side": trig["side"],
                                "qty": qty,
                                "filled_qty": 0,
                                "price": round_price(float(c_lp), code),
                                "order_type": "limit",
                                "trade_date": d8,
                                "created_at": f"{date8_to_iso(d8)} {sb_hms}",
                                "status": "REPORTED",
                                "tif": "DAY",
                                "source": "conditional",
                                "note": trig.get("detail") or "",
                            }
                            state.setdefault("pending_orders", []).append(po_cond)
                            sync_frozen_fields(state)
                            for co in state.get("cond_orders") or []:
                                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                                    co["status"] = "TRIGGERED"
                                    co["triggered_at"] = f"{date8_to_iso(d8)} {sb_hms}"
                            filled_events.append({
                                "kind": "cond_pending",
                                "ts_code": code,
                                "cond_id": cid,
                                "detail": f"条件单触发挂限价单 {code} {trig['side']} {qty}股 @ {po_cond['price']}",
                            })

    sync_frozen_fields(state)
    return filled_events


@_locked_replay_uid
def step_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    minutes: int | None = None,
    delta_min: int | None = None,
    target_time: str | None = None,
    step: str | None = None,
    ignore_breakpoints: bool = False,
    fast: bool = False,
    auto_pause: bool | None = None,
) -> dict[str, Any]:
    """第二/三幕：盘中时间推演（1m 丝滑步进 + 实时模拟预警评估 + 异动急停 + Turbo 写盘节流）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    uid = str(st["uid"])
    rm = st.setdefault("meta", {}).setdefault("replay", {})
    d8 = norm_date8(st.get("trade_date"))
    prev_hms = _norm_time_hms(st.get("sim_time"), "08:30:00")
    eff_min = minutes if minutes is not None else delta_min
    planned_hms = _compute_next_replay_time(prev_hms, minutes=eff_min, target_time=target_time, step=step)

    bp_hit = False
    bp_msg = ""
    bp_events: list[dict[str, Any]] = []
    final_hms = planned_hms
    planned_hm = parse_hhmm(planned_hms)
    prev_hm = parse_hhmm(prev_hms)

    # 1. 扫描异动断点
    bp_hm: int | None = None
    bp_found: list[dict[str, Any]] = []
    if not ignore_breakpoints and planned_hm > prev_hm and planned_hm >= 930:
        bp_hm, bp_found = _scan_breakpoints(st, md, d8, prev_hms, planned_hms)

    # 2. 扫描模拟预警（始终评估；auto_pause 开启时精确急停在该分钟）
    alert_doc, alert_candidates = _scan_sim_alerts(store, md, uid, d8, prev_hms, planned_hms)
    ch_auto_pause = bool(((alert_doc.get("meta") or {}).get("channels") or {}).get("auto_pause", True))
    eff_auto_pause = ch_auto_pause if auto_pause is None else bool(auto_pause)
    alert_earliest_hm = int(alert_candidates[0]["hhmm"]) if alert_candidates else None

    # 决定最早急停时刻（bp_hm <= planned_hm，修复 +1m 步进异动断点永不触发）
    stop_candidates: list[tuple[int, str]] = []
    if bp_hm is not None and bp_hm <= planned_hm:
        stop_candidates.append((bp_hm, "bp"))
    if eff_auto_pause and alert_earliest_hm is not None and alert_earliest_hm <= planned_hm:
        stop_candidates.append((alert_earliest_hm, "alert"))
    if stop_candidates:
        stop_candidates.sort(key=lambda x: x[0])
        stop_hm, stop_src = stop_candidates[0]
        final_hms = f"{stop_hm // 100:02d}:{stop_hm % 100:02d}:00"
        bp_hit = True
        if stop_src == "alert":
            first_al = next(a for a in alert_candidates if int(a["hhmm"]) == stop_hm)
            bp_msg = f"🔔 预警急停 @ {final_hms[:5]}：{first_al['theme']}"
        else:
            bp_events = bp_found
            bp_msg = f"⚡ 异动急停 @ {final_hms[:5]}：{bp_found[0]['detail']}"
    elif bp_hm is not None:
        bp_events = bp_found

    final_hm = parse_hhmm(final_hms)
    # 仅提交 <= final_hm 命中的模拟预警（防止被更早急停截断后提前触发未来预警）
    confirmed_alerts = [a for a in alert_candidates if int(a["hhmm"]) <= final_hm]
    triggered_alerts = _commit_sim_alert_hits(store, uid, d8, alert_doc, confirmed_alerts)

    st["sim_time"] = final_hms
    if prev_hm <= 1130 and final_hm >= 1300:
        try:
            watch_step = list(dict.fromkeys(list((st.get("positions") or {}).keys()) + list(st.get("watchlist") or [])))
            _preload.ensure_half_preloaded(store, md, uid, d8, final_hm, watch_codes=watch_step)
        except Exception:  # noqa: BLE001
            pass
    fill_events = _process_pending_and_conds(st, store, md, d8, final_hms, prev_hms=prev_hms)
    alert_events = [
        {
            "hhmm": a["hhmm"],
            "time": a["time"],
            "kind": "alert_hit",
            "dp_id": a["dp_id"],
            "ts_code": a["ts_code"],
            "detail": a["detail"],
        }
        for a in triggered_alerts
    ]
    all_events = bp_events + alert_events + fill_events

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
    if len(st["equity_curve"]) > 600:
        st["equity_curve"] = st["equity_curve"][-600:]

    if all_events:
        hist_bp = rm.setdefault("breakpoints", [])
        for ev in all_events:
            hist_bp.append({"at": final_hms, **ev})
        rm["breakpoints"] = hist_bp[-50:]

    # Turbo 节流写盘：fast=True 且无急停/预警/成交事件时每 5 步刷盘一次
    must_flush = (
        (not fast)
        or bp_hit
        or bool(triggered_alerts)
        or bool(fill_events)
        or final_hm >= 1500
    )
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
            disk_mt = _state_disk_mtime_ns(store, uid)
            _FAST_STATE_CACHE[uid] = (disk_mt, copy.deepcopy(st))
            _FAST_DIRTY_STEPS[uid] = dirty_n

    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    notice = bp_msg or (triggered_alerts[0]["detail"] if triggered_alerts else (fill_events[0]["detail"] if fill_events else ""))
    return {
        "session": session,
        "breakpoint_hit": bp_hit,
        "breakpoint_msg": bp_msg,
        "notice": notice,
        "events": all_events,
        "triggered_alerts": triggered_alerts,
        "persisted": persisted,
    }


@_locked_replay_uid
def flush_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    """立即把 Turbo 内存态脏缓存刷盘（退出 Turbo 或暂停时调用）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    uid = str(st["uid"])
    flushed = False
    with _FAST_LOCK:
        if uid in _FAST_STATE_CACHE or _FAST_DIRTY_STEPS.get(uid, 0) > 0:
            st = store.save_universe(st)
            _FAST_STATE_CACHE.pop(uid, None)
            _FAST_DIRTY_STEPS.pop(uid, None)
            flushed = True
    return {
        "flushed": flushed,
        "uid": uid,
        "session": build_replay_session_payload(st, store, md, refresh_marks=True),
    }


@_locked_replay_uid
def jump_anomaly_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    amp_pct: float = 1.5,
    vol_mult: float = 3.0,
) -> dict[str, Any]:
    """⚡ 跳下一次异动：扫描当前关注标的 1m 内存数组，直跳下一根显著异动时刻。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    uid = str(st["uid"])
    d8 = norm_date8(st.get("trade_date"))
    cur_hms = _norm_time_hms(st.get("sim_time"), "08:30:00")

    codes: list[str] = []
    for c in list((st.get("positions") or {}).keys()) + list(st.get("watchlist") or []):
        ts = normalize_ts_code(str(c))
        if ts and ts not in codes:
            codes.append(ts)
    for co in (st.get("cond_orders") or []):
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE":
            ts = normalize_ts_code(str(co.get("ts_code") or ""))
            if ts and ts not in codes:
                codes.append(ts)
    al_doc = _load_sim_alerts(store, uid, d8, cur_hms)
    for p in (al_doc.get("plans") or []):
        if isinstance(p, dict) and p.get("enabled") is not False:
            _, terms = _extract_alert_terms(p)
            for t in terms:
                ts = normalize_ts_code(str(t.get("code") or ""))
                if ts and ts not in codes:
                    codes.append(ts)
    if not codes:
        codes = ["880008.SH", "000001.SH"]

    hit = md.find_next_anomaly_time(
        codes,
        d8,
        cur_hms,
        session_id=uid,
        amp_pct_threshold=amp_pct,
        vol_mult_threshold=vol_mult,
    )
    if hit is None:
        return {
            "found": False,
            "anomaly": None,
            "session": build_replay_session_payload(st, store, md, refresh_marks=True),
            "breakpoint_hit": False,
            "breakpoint_msg": "",
            "triggered_alerts": [],
            "events": [],
            "notice": "今日后续无显著异动",
        }

    step_res = step_campaign(
        store,
        md,
        session_id=uid,
        target_time=hit["time_hms"],
        ignore_breakpoints=True,
        fast=False,
    )
    if not step_res.get("notice"):
        step_res["notice"] = f"⚡ 跳转异动 @ {hit['time']}：{hit['detail']}"
    return {
        "found": True,
        "anomaly": hit,
        **step_res,
    }


@_locked_replay_uid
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

    prev_sim_t = _norm_time_hms(st.get("sim_time"), "08:30:00")
    if parse_hhmm(prev_sim_t) < 1500:
        st["sim_time"] = "15:00:00"
        _process_pending_and_conds(st, store, md, d8, "15:00:00", prev_hms=prev_sim_t)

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
    _invalidate_fast_state(uid)
    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    return {
        "session": session,
        "reveal": reveal_data,
        "notice": f"🔓 已破壁揭晓 {date8_to_iso(d8)} 真实复盘与当日纪律审计",
    }


@_locked_replay_uid
def next_day_campaign(
    store: SimStore,
    md: SimMarketData,
    *,
    session_id: str | None = None,
    preload_half: str = "full",
) -> dict[str, Any]:
    """推进至下一个交易日 08:30:00（T+1 解锁 + 除权结算 + 清理旧日挂单 + 预热次日全景缓存）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    if st is None:
        raise KeyError("当前无活跃时光机战役会话")
    uid = str(st["uid"])
    cur_d8 = norm_date8(st.get("trade_date"))
    nxt_d8 = _next_trading_date(md, cur_d8)
    if not nxt_d8:
        raise ValueError(f"{cur_d8} 之后暂无更多历史交易日可推进")

    rm = st.setdefault("meta", {}).setdefault("replay", {})
    held_codes = list((st.get("positions") or {}).keys())
    cas = md.get_corp_actions(held_codes, cur_d8, nxt_d8, session_id=uid) if held_codes else []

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
    rm["locked_plugins"] = list(DEFAULT_LOCKED_PLUGINS)

    windows = md.detect_data_windows()
    tier, tier_label, has_news, has_rev = _classify_date_tier(nxt_d8, windows)
    rm["data_tier"] = tier
    rm["tier_label"] = tier_label
    rm["news_available"] = has_news
    rm["review_available"] = has_rev

    st = store.save_universe(st)
    _invalidate_fast_state(uid)

    try:
        watch = list(dict.fromkeys(held_codes + list(st.get("watchlist") or [])))
        _preload.preload_replay_day(store, md, uid, nxt_d8, half=preload_half, watch_codes=watch, wait_budget_s=5.0)
    except Exception:  # noqa: BLE001
        try:
            md.prewarm_day(uid, nxt_d8, watch_codes=watch)
        except Exception:  # noqa: BLE001
            pass

    session = build_replay_session_payload(st, store, md, refresh_marks=True)
    return {
        "session": session,
        "roll_result": roll_res,
        "notice": f"⏭ 已推进至第 {rm['day_index']} 日 {date8_to_iso(nxt_d8)} 08:30 盘前晨读",
    }


@_locked_replay_uid
def stop_campaign(
    store: SimStore,
    *,
    session_id: str | None = None,
    md: SimMarketData | None = None,
) -> dict[str, Any]:
    """停止当前活跃时光机回放（刷盘残留脏态、清空 active_replay_id 与纯内存 LRU 缓存）。"""
    st = _resolve_replay_state(store, session_id=session_id)
    stopped_uid = str(st["uid"]) if st else None
    if stopped_uid:
        with _FAST_LOCK:
            if stopped_uid in _FAST_STATE_CACHE:
                try:
                    store.save_universe(st)  # type: ignore[arg-type]
                except Exception:  # noqa: BLE001
                    pass
                _FAST_STATE_CACHE.pop(stopped_uid, None)
                _FAST_DIRTY_STEPS.pop(stopped_uid, None)
        if md is not None:
            md.clear_mem_cache(stopped_uid)
        _preload.clear_session_preload(stopped_uid)
    store.set_active_universe("replay", None)
    return {"stopped_uid": stopped_uid, "active": False}


@_locked_replay_uid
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
    _invalidate_fast_state(st["uid"])
    wl_doc = _build_watchlist_doc_from_codes(wl, md)
    atomic_write_json_file(_sandbox_watchlist_path(store, st["uid"]), wl_doc, indent=2)
    return {
        "watchlist_codes": wl,
        "session": build_replay_session_payload(st, store, md, refresh_marks=True),
    }


# ------------------------------------------------------------ Core 0.4.0 可插拔钩子实现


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
    amv = md._rebuild_historical_amv(w_daily)  # noqa: SLF001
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


def _build_amv_live_replay(
    store: SimStore,
    md: SimMarketData,
    sim_ctx: SimContext,
) -> dict[str, Any]:
    """内存实时合成回放态 amv_live.json（彻底消灭 dashboard/amv 503 红框）。"""
    d8 = norm_date8(sim_ctx.as_of_date)
    hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
    sid = str(sim_ctx.session_id or "default")
    w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
    iso = date8_to_iso(d8)
    w_iso = date8_to_iso(w_daily)

    # 全市场 AMV 涨跌幅用 880008.SH 分钟涨跌幅近似；基线 AMV 取昨日 amv_board.db
    pack_880 = md.get_bars_with_intraday_synthesis("880008.SH", d8, hms, limit=3, adjust="raw", session_id=sid)
    last_880 = pack_880.get("last_price")
    pre_880 = pack_880.get("prev_close")
    amv_pct: float | None = None
    if last_880 and pre_880 and float(pre_880) > 0:
        amv_pct = round((float(last_880) / float(pre_880) - 1.0) * 100.0, 2)

    base_amv: float | None = None
    reg_info = md._rebuild_historical_amv(w_daily).get("regime") or {}  # noqa: SLF001
    if reg_info.get("amv") is not None:
        base_amv = float(reg_info["amv"])
    cur_amv = round(base_amv * (1.0 + (amv_pct or 0.0) / 100.0), 2) if base_amv is not None else None

    # 当前战役持仓浮盈与距止损位距离
    holdings: list[dict[str, Any]] = []
    st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
    if st is not None:
        for code, pos in (st.get("positions") or {}).items():
            if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
                continue
            qty = int(pos["qty"])
            cost = float(pos.get("avg_cost") or 0.0)
            pk = md.get_bars_with_intraday_synthesis(code, d8, hms, limit=3, adjust="raw", session_id=sid)
            px = float(pk["last_price"]) if pk.get("last_price") else float(pos.get("last_price") or cost)
            pnl_pct = round((px / cost - 1.0) * 100.0, 2) if cost > 0 and px > 0 else 0.0
            sl = pos.get("stop_loss_1r")
            dist_sl = (
                round((px / float(sl) - 1.0) * 100.0, 2)
                if (sl is not None and float(sl) > 0 and px > 0)
                else None
            )
            holdings.append({
                "code": code,
                "name": pos.get("name") or md.get_stock_name(code) or code,
                "qty": qty,
                "price": round(px, 3),
                "cost": round(cost, 3),
                "pnl_pct": pnl_pct,
                "stop_price": round(float(sl), 3) if sl is not None else None,
                "dist_stop_pct": dist_sl,
            })

    # 核心指数摘要
    indices_out: list[dict[str, Any]] = []
    for idx_code in INDEX_CODES_10[:6]:
        pk = md.get_bars_with_intraday_synthesis(idx_code, d8, hms, limit=2, adjust="raw", session_id=sid)
        lp = pk.get("last_price")
        pc = pk.get("prev_close")
        pct_i = round((float(lp) / float(pc) - 1.0) * 100.0, 2) if (lp and pc and float(pc) > 0) else None
        indices_out.append({
            "code": idx_code,
            "name": INDEX_NAMES.get(idx_code, idx_code),
            "price": round(float(lp), 2) if lp else None,
            "pct": pct_i,
        })

    br = md.get_breadth_880_replay(d8, hms, session_id=sid)
    sectors_out: dict[str, Any] = {}
    try:
        from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
        sec_fn = getattr(_replay_amv, "build_amv_live_sectors", None)
        if callable(sec_fn):
            sec_info = sec_fn(md, sim_ctx)
            if isinstance(sec_info, dict):
                if isinstance(sec_info.get("sectors"), dict):
                    sectors_out = sec_info["sectors"]
                if sec_info.get("all_amv") is not None:
                    cur_amv = sec_info["all_amv"]
                if sec_info.get("amv_pct") is not None:
                    amv_pct = sec_info["amv_pct"]
                if sec_info.get("base_amv") is not None:
                    base_amv = sec_info["base_amv"]
    except Exception:  # noqa: BLE001
        pass

    return {
        "asof": f"{iso} {hms}",
        "trade_date": iso,
        "state_date": w_iso or iso,
        "phase": _live_quote_phase(hms),
        "stale": False,
        "all": {
            "amv": cur_amv,
            "amv_pct": amv_pct,
            "base_amv": base_amv,
        },
        "holdings": holdings,
        "indices": indices_out,
        "sectors": sectors_out,
        "breadth": br.get("today") or {},
        "coverage": {"ratio": 1.0, "covered": len(holdings), "total": len(holdings)},
        "forecast": {},
        "source": "sim:replay",
    }


def _build_intraday_panel_replay(
    md: SimMarketData,
    sim_ctx: SimContext,
) -> dict[str, Any]:
    """内存实时合成回放态 intraday.json（10 大指数 + 两市今昨成交额分时对比，彻底消灭 404）。"""
    d8 = norm_date8(sim_ctx.as_of_date)
    hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
    sid = str(sim_ctx.session_id or "default")
    iso = date8_to_iso(d8)
    cutoff = parse_hhmm(hms)

    # 批量确保 10 大指数 1m 已入内存
    md.mem_cache.batch_load_1m_days(sid, list(INDEX_CODES_10), [d8])

    market_quotes: list[dict[str, Any]] = []
    for idx_code in INDEX_CODES_10:
        pk = md.get_bars_with_intraday_synthesis(idx_code, d8, hms, limit=2, adjust="raw", session_id=sid)
        lp = pk.get("last_price")
        pc = pk.get("prev_close")
        tbar = pk.get("today_bar") or {}
        pct = round((float(lp) / float(pc) - 1.0) * 100.0, 2) if (lp and pc and float(pc) > 0) else None
        market_quotes.append({
            "code": idx_code,
            "name": INDEX_NAMES.get(idx_code, idx_code),
            "price": round(float(lp), 2) if lp else None,
            "last": round(float(lp), 2) if lp else None,
            "pre_close": round(float(pc), 2) if pc else None,
            "pct": pct,
            "change_pct": pct,
            "open": tbar.get("open"),
            "high": tbar.get("high"),
            "low": tbar.get("low"),
            "volume": tbar.get("vol_lots"),
            "amount": tbar.get("amount"),
            "quote_time": hms,
            "source": "sim:replay",
        })

    # 两市成交额分时（优先 880005.SH 今昨 2 日 1m；若无 amount 则兜底 880008.SH）
    two_day = md.get_index_2day_1m("880005.SH", d8, hms, session_id=sid)
    today_bars = two_day.get("today_bars") or []
    prev_bars = two_day.get("prev_bars") or []
    has_today_amt = any(float(b.get("amount") or 0.0) > 0 for b in today_bars)
    if not has_today_amt:
        two_day_fb = md.get_index_2day_1m("880008.SH", d8, hms, session_id=sid)
        if any(float(b.get("amount") or 0.0) > 0 for b in (two_day_fb.get("today_bars") or [])):
            two_day = two_day_fb
            today_bars = two_day.get("today_bars") or []
            prev_bars = two_day.get("prev_bars") or []

    series_today: list[dict[str, Any]] = []
    cum_t = 0.0
    for b in today_bars:
        cum_t += float(b.get("amount") or 0.0)
        series_today.append({"t": b["time"], "a": round(cum_t, 2)})

    series_prev: list[dict[str, Any]] = []
    cum_p = 0.0
    prev_same_time: float | None = None
    for b in prev_bars:
        cum_p += float(b.get("amount") or 0.0)
        hm_b = int(b["hhmm"])
        series_prev.append({"t": b["time"], "a": round(cum_p, 2)})
        if hm_b <= cutoff:
            prev_same_time = round(cum_p, 2)

    em = _elapsed_trading_minutes(cutoff)
    progress = round(min(1.0, em / 240.0), 4)
    total_amt = round(cum_t, 2) if cum_t > 0 else None
    if total_amt is None:
        # 兜底尝试 880005 当日日线成交额（盘后场景）
        br = md.get_breadth_880_replay(d8, hms, session_id=sid)
        if (br.get("today") or {}).get("amount"):
            total_amt = round(float(br["today"]["amount"]), 2)
        if prev_same_time is None and cutoff >= 1500 and (br.get("prev") or {}).get("amount"):
            prev_same_time = round(float(br["prev"]["amount"]), 2)

    forecast_amt: float | None = None
    if total_amt is not None and total_amt > 0:
        if 0.0 < progress < 1.0:
            forecast_amt = round(total_amt / progress, 2)
        else:
            forecast_amt = total_amt

    diff_amt: float | None = None
    diff_pct: float | None = None
    if total_amt is not None and prev_same_time is not None and prev_same_time > 0:
        diff_amt = round(total_amt - prev_same_time, 2)
        diff_pct = round((total_amt / prev_same_time - 1.0) * 100.0, 2)

    market_turnover = {
        "total_amount": total_amt,
        "progress": progress,
        "estimated": bool(progress < 1.0),
        "estimate_method": "linear",
        "source": "sim:eltdx-1m",
        "asof": f"{iso} {hms}",
        "series_today": series_today,
        "series_prev": series_prev,
        "forecast_full_day_amount": forecast_amt,
        "prev_same_time_amount": prev_same_time,
        "prev_same_time_diff": diff_amt,
        "prev_same_time_diff_pct": diff_pct,
        "prev_time_source": "qmt-1m" if prev_same_time is not None else None,
        "prev_date": two_day.get("prev_date") or "",
    }
    return {
        "trade_date": iso,
        "asof": f"{iso} {hms}",
        "phase": _live_quote_phase(hms),
        "market_quotes": market_quotes,
        "market_turnover": market_turnover,
        "source": "sim:replay",
    }


# ------------------------------------------------------------ 回放态实时恐慌度与当日分时冰点曲线

_PANIC_HIST_KEYS: tuple[str, ...] = (
    "q_limit_down_count",
    "up",
    "down",
    "up_pct",
    "limit_down",
    "limit_down_pct",
    "median_pct",
    "amount_ratio",
    "amount_kind",
    "limit_up",
    "q_limit_up",
)
_PANIC_NOTE = (
    "恐慌广度=价三维（跌停占比/上涨占比/全A中位）+ 量一维（当日全天额÷昨日全天额，"
    "盘中用预估、只在下跌日计入）250 日滚动分位（越高越恐慌）反向均值；低值=恐慌；"
    "涨停家数为展示项，不进分数"
)
_PANIC_STATE_EDGES: tuple[tuple[int, str], ...] = (
    (10, "极冰"),
    (25, "冰点"),
    (75, "正常"),
    (90, "乐观"),
)


def _r2_opt(val: float | None) -> float | None:
    return None if val is None else round(float(val), 2)


def _panic_percentile_rank(legacy: Any, window: list[float], value: float) -> float | None:
    """分位排名（优先调 legacy.percentile_rank；ctx.lib 白名单未导出时回退同口径纯函数）。"""
    fn = getattr(legacy, "percentile_rank", None)
    if callable(fn):
        return fn(window, value)
    if not window:
        return None
    less = sum(1 for x in window if x < value)
    equal = sum(1 for x in window if x == value)
    return (less + 0.5 * equal) / len(window) * 100.0


def _panic_score_call(
    legacy: Any,
    q_ld: float | None,
    q_up: float | None,
    q_med: float | None,
) -> float | None:
    fn = getattr(legacy, "panic_score", None)
    if callable(fn):
        return fn(q_ld, q_up, q_med)
    parts: list[float] = []
    if q_ld is not None:
        parts.append(float(q_ld))
    if q_up is not None:
        parts.append(100.0 - float(q_up))
    if q_med is not None:
        parts.append(100.0 - float(q_med))
    if not parts:
        return None
    return round(100.0 - sum(parts) / len(parts), 2)


def _panic_state_of(legacy: Any, value: float | None) -> str | None:
    fn = getattr(legacy, "state_of", None)
    if callable(fn):
        return fn(value)
    if value is None:
        return None
    for edge, label in _PANIC_STATE_EDGES:
        if float(value) < edge:
            return label
    return "过热"


def _panic_vol_confirm(value: Any, ratio: Any) -> str | None:
    if value is None or ratio is None:
        return None
    try:
        v, r = float(value), float(ratio)
    except (TypeError, ValueError):
        return None
    if v >= 25.0:
        return None
    return "放量确认" if r >= 1.0 else "缩量未出清"


def _panic_vol_state(row: dict[str, Any]) -> str:
    if row.get("q_amount") is not None:
        return "in"
    med = row.get("median_pct")
    if row.get("amount_ratio") is not None and med is not None and float(med) >= 0:
        return "up_day"
    if row.get("amount_ratio") is None:
        return "no_amount"
    return "thin_sample"


def _assemble_panic_payload(
    row: dict[str, Any],
    series_rows: list[dict[str, Any]],
    intraday_pts: list[dict[str, Any]],
    *,
    mode: str,
    live: bool,
    source: str,
    asof_str: str,
    stage_info: dict[str, Any] | None,
    legacy: Any,
) -> dict[str, Any]:
    """按 ops/panic_calc.py::build_payload 100% 键对齐装配恐慌广度返回体。"""
    win_size = int(getattr(legacy, "WINDOW", 250) or 250)
    value = row.get("panic")
    items = [
        {
            "key": "limit_down",
            "label": "跌停占比",
            "unit": "%",
            "value": row.get("limit_down_pct"),
            "count": row.get("limit_down"),
            "percentile": row.get("q_limit_down"),
        },
        {
            "key": "up_ratio",
            "label": "上涨占比",
            "unit": "%",
            "value": row.get("up_pct"),
            "count": row.get("up"),
            "percentile": row.get("q_up"),
        },
        {
            "key": "median",
            "label": "全A中位涨跌",
            "unit": "%",
            "value": row.get("median_pct"),
            "count": None,
            "percentile": row.get("q_median"),
        },
        {
            "key": "amount",
            "label": "量能（成交额/昨日）",
            "unit": "×",
            "value": row.get("amount_ratio"),
            "count": None,
            "percentile": row.get("q_amount"),
            "confirm": _panic_vol_confirm(value, row.get("amount_ratio")),
            "kind": row.get("amount_kind"),
            "active": False,
            "state": _panic_vol_state(row),
            "amount": row.get("amount"),
            "prev_amount": row.get("amount_prev"),
            "ratio_same_time": row.get("amount_ratio_same_time"),
        },
    ]

    def _hist_row(item: dict[str, Any]) -> dict[str, Any]:
        out = {"date": item.get("date"), "value": item.get("panic")}
        for key in _PANIC_HIST_KEYS:
            out[key] = item.get(key)
        return out

    hist = [_hist_row(r) for r in series_rows if r.get("panic") is not None]
    if not series_rows or str(series_rows[-1].get("date") or "") != str(row.get("date") or ""):
        hist.append(_hist_row(row))

    return {
        "ok": True,
        "asof": asof_str,
        "trade_date": row.get("date"),
        "mode": mode,
        "live": bool(live),
        "source": source,
        "window": win_size,
        "value": value,
        "state": row.get("state") or _panic_state_of(legacy, value),
        "items": items,
        "series": hist[-120:],
        "stage": stage_info or None,
        "volume": {
            "amount": row.get("amount"),
            "kind": row.get("amount_kind"),
            "prev_day_amount": row.get("amount_prev"),
            "ratio": row.get("amount_ratio"),
            "ratio_same_time": row.get("amount_ratio_same_time"),
            "percentile": row.get("q_amount"),
            "state": _panic_vol_state(row),
            "source": row.get("amount_source"),
        },
        "intraday_series": intraday_pts,
        "note": _PANIC_NOTE,
    }


def _build_panic_live_replay(
    md: SimMarketData,
    store_doc: dict[str, Any] | None,
    stage_info: dict[str, Any] | None,
    legacy: Any,
    sim_ctx: SimContext,
) -> dict[str, Any] | None:
    """回放态实时恐慌度 + 当日分时冰点曲线引擎（严格防未来、2维分母让位、绝不假填跌停=0）。"""
    d8 = norm_date8(getattr(sim_ctx, "as_of_date", ""))
    if not d8:
        return None
    hms = _norm_time_hms(getattr(sim_ctx, "as_of_time", ""), "15:00:00")
    sid = str(getattr(sim_ctx, "session_id", "") or "default")
    cutoff = parse_hhmm(hms)
    iso = date8_to_iso(d8)
    asof_str = f"{iso} {hms}"

    # 1. 盘前 (< 09:30)：严格返回 < d8 昨日收盘行，intraday_series=[]（零未来泄露）
    if cutoff < 930:
        raw_series = [
            r for r in ((store_doc or {}).get("series") or [])
            if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= d8
        ]
        hist_before = [r for r in raw_series if norm_date8(r.get("date")) < d8]
        if not hist_before:
            return {"ok": False, "error": "no_data", "asof": asof_str}
        return _assemble_panic_payload(
            dict(hist_before[-1]),
            hist_before[-130:],
            [],
            mode="closed",
            live=False,
            source="store",
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )

    # 2. 优先命中预加载的逐分钟恐慌度表（O(log N) 前缀切片，<5ms，100% 数值一致）
    cutoff_eff = min(cutoff, 1500)
    cached_panic = _preload.get_panic_day_cache(
        sid, d8, cutoff_hhmm=cutoff_eff, store_doc=store_doc, legacy=legacy
    )
    if cached_panic is None:
        cached_panic = _preload.build_panic_day_table(
            md, sid, d8, store_doc=store_doc, legacy=legacy, max_hhmm=1500
        )

    if cached_panic is not None:
        raw_series = cached_panic["raw_series_tail"]
        hist_before = cached_panic["hist_before_tail"]
        today_stored = cached_panic["today_stored"]
        min_sample = int(cached_panic["min_sample"])
        win_ld_pct = cached_panic["win_ld_pct"]
        win_ld_cnt = cached_panic["win_ld_cnt"]
        win_up_pct = cached_panic["win_up_pct"]
        win_med_pct = cached_panic["win_med_pct"]
        win_lup_cnt = cached_panic["win_lup_cnt"]
        win_amt_ratio = cached_panic["win_amt_ratio"]
    else:
        raw_series = [
            r for r in ((store_doc or {}).get("series") or [])
            if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= d8
        ]
        hist_before = [r for r in raw_series if norm_date8(r.get("date")) < d8]
        today_stored = next((r for r in reversed(raw_series) if norm_date8(r.get("date")) == d8), None)
        win_size = int(getattr(legacy, "WINDOW", 250) or 250)
        min_sample = int(getattr(legacy, "MIN_SAMPLE", 30) or 30)
        hist_win = hist_before[-win_size:]

        win_ld_pct = [float(r["limit_down_pct"]) for r in hist_win if r.get("limit_down_pct") is not None]
        win_ld_cnt = [float(r["limit_down"]) for r in hist_win if r.get("limit_down") is not None]
        win_up_pct = [float(r["up_pct"]) for r in hist_win if r.get("up_pct") is not None]
        win_med_pct = [float(r["median_pct"]) for r in hist_win if r.get("median_pct") is not None]
        win_lup_cnt = [float(r["limit_up"]) for r in hist_win if r.get("limit_up") is not None]
        win_amt_ratio = [float(r["amount_ratio"]) for r in hist_win if r.get("amount_ratio") is not None]
        if len(win_amt_ratio) < min_sample:
            amt_calc: list[float] = []
            for i in range(1, len(hist_before)):
                try:
                    fc = float(hist_before[i].get("amount") or 0.0)
                    fp = float(hist_before[i - 1].get("amount") or 0.0)
                    if fc > 0 and fp > 0:
                        amt_calc.append(round(fc / fp, 4))
                except (TypeError, ValueError):
                    pass
            if len(amt_calc) > len(win_amt_ratio):
                win_amt_ratio = amt_calc[-win_size:]

    def _score_safe(raw: dict[str, Any]) -> dict[str, Any]:
        # 绝不向 legacy.score_row 传 limit_down_pct=None（会抛 TypeError），分调分位 + panic_score 2维分母让位
        q_ld = (
            _panic_percentile_rank(legacy, win_ld_pct, float(raw["limit_down_pct"]))
            if (raw.get("limit_down_pct") is not None and len(win_ld_pct) >= min_sample)
            else None
        )
        q_ldc = (
            _panic_percentile_rank(legacy, win_ld_cnt, float(raw["limit_down"]))
            if (raw.get("limit_down") is not None and len(win_ld_cnt) >= min_sample)
            else None
        )
        q_up = (
            _panic_percentile_rank(legacy, win_up_pct, float(raw["up_pct"]))
            if (raw.get("up_pct") is not None and len(win_up_pct) >= min_sample)
            else None
        )
        q_med = (
            _panic_percentile_rank(legacy, win_med_pct, float(raw["median_pct"]))
            if (raw.get("median_pct") is not None and len(win_med_pct) >= min_sample)
            else None
        )
        q_lup = (
            _panic_percentile_rank(legacy, win_lup_cnt, float(raw["limit_up"]))
            if (raw.get("limit_up") is not None and len(win_lup_cnt) >= min_sample)
            else None
        )
        q_amt = None
        if (
            raw.get("amount_ratio") is not None
            and raw.get("median_pct") is not None
            and float(raw["median_pct"]) < 0
            and len(win_amt_ratio) >= min_sample
        ):
            q_amt = _panic_percentile_rank(legacy, win_amt_ratio, float(raw["amount_ratio"]))
        val = _panic_score_call(legacy, q_ld, q_up, q_med)
        return {
            "q_limit_down": _r2_opt(q_ld),
            "q_limit_down_count": _r2_opt(q_ldc),
            "q_limit_up": _r2_opt(q_lup),
            "q_up": _r2_opt(q_up),
            "q_median": _r2_opt(q_med),
            "q_amount": _r2_opt(q_amt),
            "panic": val,
            "state": _panic_state_of(legacy, val),
        }

    # 3. 命中预加载表直接 O(log N) 切片；否则回退逐分钟现算
    if cached_panic is not None:
        freq5 = str(cached_panic.get("freq5") or "none")
        pc9 = cached_panic.get("pc9")
        prev_d8 = str(cached_panic.get("prev_d8") or "")
        prev_day_amt = cached_panic.get("prev_day_amt")
        intraday_pts, last_raw, cum_amt, prev_same_amt = _preload.slice_panic_day_cache(cached_panic, cutoff_eff)
    else:
        try:
            md.mem_cache.batch_load_1m_days(sid, list(BREADTH_CODES), [d8])
        except Exception:  # noqa: BLE001
            pass

        m5 = md.get_intraday_1m("880005.SH", d8, as_of_time=cutoff_eff, session_id=sid)
        m6 = md.get_intraday_1m("880006.SH", d8, as_of_time=cutoff_eff, session_id=sid)
        m9 = md.get_intraday_1m("880009.SH", d8, as_of_time=cutoff_eff, session_id=sid)
        b5 = m5.get("bars") or []
        b6 = m6.get("bars") or []
        b9 = m9.get("bars") or []
        freq5 = str(m5.get("freq") or "none")

        prev_d8 = md.prev_trading_date(d8)
        if prev_d8 == d8:
            prev_d8 = ""

        # 全A总家数基准：Tier A 用首根 high；Tier B 用 2*mh5.prev_close；兜底昨日落盘行或日线
        total_est = 0
        if b5:
            if freq5 == "1m":
                total_est = int(round(float(b5[0]["high"])))
            elif freq5 == "1m_hist" and m5.get("prev_close"):
                total_est = int(round(2.0 * float(m5["prev_close"])))
        if total_est < 1000 and hist_before:
            prev_r = hist_before[-1]
            u_p = int(prev_r.get("up") or 0)
            d_p = int(prev_r.get("down") or 0)
            if u_p + d_p >= 1000:
                total_est = u_p + d_p
        if total_est < 1000 and b5:
            total_est = max(total_est, int(round(max(float(x["high"]) for x in b5))))

        # sh880009 精确基准昨收（自动适配 2026-11-30 TDX 改为每日重置 1000.0 的制度跳变）
        pc9 = None
        if b9:
            pc9 = md.mem_cache.get_880009_prev_close(sid, d8)

        map6 = {int(b["hhmm"]): b for b in b6}
        map9 = {int(b["hhmm"]): b for b in b9}

        intraday_pts = []
        last_raw = None
        last_valid_flat = 0
        last_lup: int | None = None
        last_b9_c: float | None = None
        cum_amt = 0.0

        for bx in b5:
            hm = int(bx["hhmm"])
            t_lbl = str(bx["time"])
            up_i = int(round(float(bx["close"])))
            if freq5 == "1m":
                bo, bh, bl, bc = (
                    float(bx["open"]),
                    float(bx["high"]),
                    float(bx["low"]),
                    float(bx["close"]),
                )
                is_frozen = abs(bo - bh) <= 1e-6 and abs(bh - bl) <= 1e-6 and abs(bl - bc) <= 1e-6
                if not is_frozen and (total_est <= 0 or bl < total_est * 0.2):
                    last_valid_flat = int(round(bl))
                flat_i = last_valid_flat
            else:
                flat_i = 0

            tot_i = max(total_est, up_i + flat_i)
            down_i = max(0, tot_i - up_i - flat_i)
            denom = up_i + down_i
            if denom <= 0:
                continue
            up_pct = round(up_i / denom * 100.0, 4)

            b6_cur = map6.get(hm)
            if b6_cur is not None:
                last_lup = int(round(float(b6_cur["close"])))
            b9_cur = map9.get(hm)
            if b9_cur is not None and float(b9_cur["close"]) > 0:
                last_b9_c = float(b9_cur["close"])

            med_pct: float | None = None
            if last_b9_c is not None and pc9 is not None and pc9 > 0:
                med_pct = round((last_b9_c / pc9 - 1.0) * 100.0, 4)

            cum_amt += float(bx.get("amount") or 0.0)
            pt_raw: dict[str, Any] = {
                "up": up_i,
                "down": down_i,
                "up_pct": up_pct,
                "limit_down": None,
                "limit_down_pct": None,
                "median_pct": med_pct,
                "limit_up": last_lup,
            }
            sc_pt = _score_safe(pt_raw)
            intraday_pts.append({
                "t": t_lbl,
                "value": sc_pt["panic"],
                "state": sc_pt["state"],
                "up_pct": up_pct,
                "limit_down_pct": None,
                "limit_down": None,
                "median_pct": med_pct,
            })
            last_raw = pt_raw

        # 4. 计算量能比（预估全天额 / 昨日全天额 + 同时刻量能比 + vol_confirm）
        prev_day_amt = None
        if hist_before:
            try:
                a_p = float(hist_before[-1].get("amount") or 0.0)
                if a_p > 0:
                    prev_day_amt = a_p
            except (TypeError, ValueError):
                prev_day_amt = None
        if prev_day_amt is None:
            d5_prev = md.get_daily_bars("880005.SH", d8, limit=2, adjust="raw", strict_before=True, session_id=sid)
            if d5_prev and float(d5_prev[-1].get("amount") or 0.0) > 0:
                prev_day_amt = float(d5_prev[-1]["amount"])

        prev_same_amt = None
        if prev_d8 and cum_amt > 0:
            prev_m5 = md.get_intraday_1m("880005.SH", prev_d8, as_of_time=cutoff_eff, session_id=sid)
            prev_b5 = prev_m5.get("bars") or []
            if prev_b5:
                ps = sum(float(x.get("amount") or 0.0) for x in prev_b5)
                if ps > 0:
                    prev_same_amt = ps

    em = _elapsed_trading_minutes(cutoff_eff)
    progress = min(1.0, em / 240.0) if em > 0 else 0.0
    ratio_same_time = (
        round(cum_amt / prev_same_amt, 4)
        if (cum_amt > 0 and prev_same_amt and prev_same_amt > 0)
        else None
    )

    # 5. 盘中推演（09:30–14:59）：2 维（或 Tier C 1 维）实时头部 + 逐分钟分时曲线
    if cutoff < 1500:
        if last_raw is None:
            if not hist_before:
                return {"ok": False, "error": "no_data", "asof": asof_str}
            return _assemble_panic_payload(
                dict(hist_before[-1]),
                hist_before,
                [],
                mode="closed",
                live=False,
                source="store",
                asof_str=asof_str,
                stage_info=stage_info,
                legacy=legacy,
            )

        # 优先按昨日同时刻成交额占昨日全天比例 w(t) 推算全天预估额（匹配 A 股 U 型成交节奏，避免早盘线性外推虚高），缺昨日分时时回落线性外推
        prev_w = (
            (prev_same_amt / prev_day_amt)
            if (prev_same_amt and prev_day_amt and prev_day_amt > 0)
            else None
        )
        if cum_amt > 0 and prev_w is not None and 0.02 <= prev_w <= 1.0:
            forecast_amt = round(cum_amt / prev_w, 2)
        elif cum_amt > 0 and progress > 0:
            forecast_amt = round(cum_amt / progress, 2)
        else:
            forecast_amt = None
        amt_ratio = (
            round(forecast_amt / prev_day_amt, 4)
            if (forecast_amt is not None and prev_day_amt and prev_day_amt > 0)
            else None
        )
        head_raw = {
            **last_raw,
            "amount": forecast_amt,
            "amount_kind": "forecast" if forecast_amt is not None else None,
            "amount_prev": round(prev_day_amt, 2) if prev_day_amt is not None else None,
            "amount_ratio": amt_ratio,
            "amount_ratio_same_time": ratio_same_time,
            "amount_source": "sim:880005-1m-forecast|prev=store" if forecast_amt is not None else None,
        }
        head_sc = _score_safe(head_raw)
        row = {**head_raw, **head_sc, "date": d8, "live": True}
        if head_raw.get("median_pct") is not None:
            src_tag = "sim:eltdx-1m(2d)" if freq5 == "1m" else "sim:eltdx-1m-hist(2d)"
        else:
            src_tag = "sim:eltdx-1m(1d-up)"
        return _assemble_panic_payload(
            row,
            hist_before,
            intraday_pts,
            mode="live",
            live=True,
            source=src_tag,
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )

    # 6. 收盘/揭晓（>= 15:00）：头部优先当日精确 3 维落盘行，缺行则用日线 880005/06/09 补算 3 维
    if today_stored is not None:
        row_c = dict(today_stored)
        row_c["live"] = False
        if row_c.get("amount_ratio_same_time") is None and ratio_same_time is not None:
            row_c["amount_ratio_same_time"] = ratio_same_time
        return _assemble_panic_payload(
            row_c,
            raw_series,
            intraday_pts,
            mode="close",
            live=False,
            source="store",
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )

    # 缺落盘行：用日线 880005/06/09 精确补算 3 维收盘（含精确 limit_down）
    d5_cur = [
        r for r in md.get_daily_bars("880005.SH", d8, limit=2, adjust="raw", strict_before=False, session_id=sid)
        if r.get("trade_date") == d8
    ]
    d6_cur = [
        r for r in md.get_daily_bars("880006.SH", d8, limit=2, adjust="raw", strict_before=False, session_id=sid)
        if r.get("trade_date") == d8
    ]
    d9_cur = [
        r for r in md.get_daily_bars("880009.SH", d8, limit=2, adjust="raw", strict_before=False, session_id=sid)
        if r.get("trade_date") == d8
    ]
    if d5_cur:
        up_c = int(round(float(d5_cur[-1]["raw_close"])))
        down_c = int(round(float(d5_cur[-1]["raw_open"])))
        denom_c = up_c + down_c
        up_pct_c = round(up_c / denom_c * 100.0, 4) if denom_c > 0 else None
        lup_c = int(round(float(d6_cur[-1]["raw_close"]))) if d6_cur else (last_raw.get("limit_up") if last_raw else None)
        ld_c = int(round(float(d6_cur[-1]["raw_open"]))) if d6_cur else None
        ld_pct_c = round(ld_c / denom_c * 100.0, 4) if (ld_c is not None and denom_c > 0) else None
        med_c: float | None = None
        if d9_cur:
            pc9_c = pc9 or md.mem_cache.get_880009_prev_close(sid, d8)
            if pc9_c and pc9_c > 0:
                med_c = round((float(d9_cur[-1]["raw_close"]) / pc9_c - 1.0) * 100.0, 4)
        if med_c is None and last_raw is not None:
            med_c = last_raw.get("median_pct")
        day_amt = float(d5_cur[-1].get("amount") or 0.0) or (round(cum_amt, 2) if cum_amt > 0 else None)
        amt_ratio_c = (
            round(day_amt / prev_day_amt, 4)
            if (day_amt and prev_day_amt and prev_day_amt > 0)
            else None
        )
        close_raw = {
            "up": up_c,
            "down": down_c,
            "up_pct": up_pct_c,
            "limit_up": lup_c,
            "limit_down": ld_c,
            "limit_down_pct": ld_pct_c,
            "median_pct": med_c,
            "amount": round(day_amt, 2) if day_amt is not None else None,
            "amount_kind": "actual" if day_amt is not None else None,
            "amount_prev": round(prev_day_amt, 2) if prev_day_amt is not None else None,
            "amount_ratio": amt_ratio_c,
            "amount_ratio_same_time": ratio_same_time,
            "amount_source": "sim:880005-day|prev=store" if day_amt is not None else None,
        }
        sc_c = _score_safe(close_raw)
        row_d = {**close_raw, **sc_c, "date": d8, "live": False}
        return _assemble_panic_payload(
            row_d,
            hist_before,
            intraday_pts,
            mode="close",
            live=False,
            source="sim:eltdx-day(3d)" if ld_c is not None else "sim:eltdx-day(2d)",
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )

    if last_raw is not None:
        day_amt_m = round(cum_amt, 2) if cum_amt > 0 else None
        amt_ratio_m = (
            round(day_amt_m / prev_day_amt, 4)
            if (day_amt_m and prev_day_amt and prev_day_amt > 0)
            else None
        )
        fb_raw = {
            **last_raw,
            "amount": day_amt_m,
            "amount_kind": "actual" if day_amt_m is not None else None,
            "amount_prev": round(prev_day_amt, 2) if prev_day_amt is not None else None,
            "amount_ratio": amt_ratio_m,
            "amount_ratio_same_time": ratio_same_time,
            "amount_source": "sim:880005-1m-actual|prev=store" if day_amt_m is not None else None,
        }
        sc_m = _score_safe(fb_raw)
        return _assemble_panic_payload(
            {**fb_raw, **sc_m, "date": d8, "live": False},
            hist_before,
            intraday_pts,
            mode="close",
            live=False,
            source="sim:eltdx-1m(2d)" if fb_raw.get("median_pct") is not None else "sim:eltdx-1m(1d-up)",
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )

    if hist_before:
        return _assemble_panic_payload(
            dict(hist_before[-1]),
            hist_before,
            intraday_pts,
            mode="close",
            live=False,
            source="store",
            asof_str=asof_str,
            stage_info=stage_info,
            legacy=legacy,
        )
    return {"ok": False, "error": "no_data", "asof": asof_str}


def register_sim_hooks(ctx: Any, store: SimStore, md: SimMarketData) -> dict[str, Any]:
    """注册 Core 0.4.0 全部时光机钩子（含 sim.alert_flow_read），返回钩子字典便于测试。"""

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
        sid = str(sim_ctx.session_id or "default")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        iso = date8_to_iso(d8)
        if not d8:
            return None

        if method == "live_snapshot":
            raw_codes = args[0] if args else kwargs.get("codes")
            if isinstance(raw_codes, str):
                code_list = [_glb_to_ts(raw_codes)]
            elif raw_codes is not None:
                code_list = list(dict.fromkeys(_glb_to_ts(c) for c in raw_codes if _glb_to_ts(c)))
            else:
                st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
                raw_pool = list((st.get("positions") or {}).keys()) + list((st.get("watchlist") or [])) if st else []
                code_list = list(dict.fromkeys(_glb_to_ts(c) for c in raw_pool if _glb_to_ts(c)))[:40]

            need_br = any(c in ("880005.SH", "880006.SH") for c in code_list)
            br_pack = md.get_breadth_880_replay(d8, hms, session_id=sid) if need_br else None

            normal_codes = [c for c in code_list if c not in ("880005.SH", "880006.SH")]
            if normal_codes:
                md.mem_cache.batch_load_1m_days(sid, normal_codes, [d8])

            out_q: dict[str, dict[str, Any]] = {}
            for ts in code_list:
                if ts in ("880005.SH", "880006.SH") and isinstance(br_pack, dict):
                    td_br = br_pack.get("today") or {}
                    pr_br = br_pack.get("prev") or {}
                    if ts == "880005.SH" and td_br.get("up") is not None:
                        out_q[ts] = {
                            "code": ts,
                            "price": float(td_br["up"]),
                            "last": float(td_br["up"]),
                            "pre_close": float(pr_br["up"]) if pr_br.get("up") is not None else None,
                            "open": float(td_br["down"]) if td_br.get("down") is not None else 0.0,
                            "high": float(td_br["total"]) if td_br.get("total") is not None else None,
                            "low": float(td_br["flat"]) if td_br.get("flat") is not None else None,
                            "volume": 0.0,
                            "amount": float(td_br["amount"]) if td_br.get("amount") is not None else None,
                            "pct": None,
                            "change_pct": None,
                            "pct_5m": None,
                            "pct_5m_source": None,
                            "vol_avg20": None,
                            "quote_time": hms,
                            "asof": f"{iso} {hms}",
                            "source": "sim:replay",
                        }
                    elif ts == "880006.SH" and td_br.get("limit_up") is not None:
                        out_q[ts] = {
                            "code": ts,
                            "price": float(td_br["limit_up"]),
                            "last": float(td_br["limit_up"]),
                            "pre_close": float(pr_br["limit_up"]) if pr_br.get("limit_up") is not None else None,
                            "open": float(td_br["limit_down"]) if td_br.get("limit_down") is not None else 0.0,
                            "high": float(td_br["limit_up"]),
                            "low": float(td_br["limit_down"]) if td_br.get("limit_down") is not None else 0.0,
                            "volume": 0.0,
                            "amount": 0.0,
                            "pct": None,
                            "change_pct": None,
                            "pct_5m": None,
                            "pct_5m_source": None,
                            "vol_avg20": None,
                            "quote_time": hms,
                            "asof": f"{iso} {hms}",
                            "source": "sim:replay",
                        }
                    continue

                pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw", session_id=sid)
                px = pack.get("last_price")
                if px is None or float(px) <= 0:
                    continue
                pre = pack.get("prev_close")
                tbar = pack.get("today_bar") or {}
                pct = round((float(px) - float(pre)) / float(pre) * 100.0, 2) if (pre and float(pre) > 0) else None
                chg = round((float(px) - float(pre)) / float(pre) * 100.0, 4) if (pre and float(pre) > 0) else None
                pct_5m = md.compute_pct_5m_from_1m(ts, d8, hms, session_id=sid)
                vol_lots = tbar.get("vol_lots")
                if vol_lots is None and tbar.get("volume") is not None:
                    vol_lots = round(float(tbar["volume"]) / 100.0, 2)
                vol_avg20 = md.compute_vol_avg20_lots(ts, d8, session_id=sid)
                out_q[ts] = {
                    "code": ts,
                    "price": round(float(px), 4),
                    "last": round(float(px), 4),
                    "pre_close": round(float(pre), 4) if pre else None,
                    "pct": pct,
                    "change_pct": chg,
                    "pct_5m": pct_5m,
                    "pct_5m_source": "sim:1m" if pct_5m is not None else None,
                    "open": tbar.get("open"),
                    "high": tbar.get("high"),
                    "low": tbar.get("low"),
                    "volume": vol_lots,
                    "vol_avg20": vol_avg20,
                    "amount": tbar.get("amount"),
                    "quote_time": hms,
                    "asof": f"{iso} {hms}",
                    "source": "sim:replay",
                }
            return {
                "trade_date": d8,
                "asof": f"{iso} {hms}",
                "phase": _live_quote_phase(hms),
                "frozen_close": parse_hhmm(hms) >= 1500,
                "source": "sim:replay",
                "count": len(out_q),
                "quotes": out_q,
            }

        if method == "depth":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return None
            pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw", session_id=sid)
            return _synth_depth_record(ts, pack)

        if method == "stock_aux":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
            hist = md.get_daily_bars(ts, d8, limit=6, adjust="raw", strict_before=True, session_id=sid)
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
            bars = md.get_daily_bars(ts, w_daily, limit=35, adjust="qfq_at_asof", session_id=sid)
            return _compute_atr14_ma5(bars)

        if method == "order_quote":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return {}
            pack = md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=35, adjust="raw", session_id=sid)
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
                "stats": {
                    "total_vol": rec.total_hand,
                    "now_vol": rec.current_hand,
                    "outer": rec.outer_disc,
                    "inner": rec.inside_dish,
                    "turnover": None,
                    "vol_ratio": None,
                },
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
            pack = md.get_intraday_bars(ts, d8, as_of_time=hms, freq="auto", session_id=sid)
            hist = md.get_daily_bars(ts, d8, limit=1, adjust="raw", strict_before=True, session_id=sid)
            pc = float(hist[-1]["raw_close"]) if hist else pack.get("prev_close")
            return [
                _make_bar_obj(d8, int(b["hhmm"]), b["open"], b["high"], b["low"], b["close"], b["vol_lots"], b["amount"], prev_close=pc)
                for b in (pack.get("bars") or [])
            ]

        if method == "minute_bars_history":
            ts = _glb_to_ts(args[0]) if args else ""
            req_d8 = norm_date8(kwargs.get("date8") or (args[1] if len(args) > 1 else d8))
            if not ts or not req_d8 or req_d8 > d8:
                return []
            cutoff_m = hms if req_d8 == d8 else "15:00:00"
            pack = md.get_intraday_bars(ts, req_d8, as_of_time=cutoff_m, freq="auto", session_id=sid)
            hist = md.get_daily_bars(ts, req_d8, limit=1, adjust="raw", strict_before=True, session_id=sid)
            pc = float(hist[-1]["raw_close"]) if hist else pack.get("prev_close")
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
            md.mem_cache.batch_load_1m_days(sid, [ts], dates)
            out_days: dict[str, list[Any]] = {}
            for td in dates:
                cut = hms if td == d8 else "15:00:00"
                pack = md.get_intraday_bars(ts, td, as_of_time=cut, freq="auto", session_id=sid)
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
            if ts in ("880005.SH", "880006.SH"):
                bars_br = md.get_daily_bars(ts, w_daily, limit=count, adjust="raw", session_id=sid)
                return [
                    _make_bar_obj(
                        str(b["trade_date"]),
                        None,
                        b["raw_open"],
                        b["raw_high"],
                        b["raw_low"],
                        b["raw_close"],
                        float(b.get("volume") or 0.0) / 100.0,
                        float(b.get("amount") or 0.0),
                    )
                    for b in bars_br
                ]
            pack = md.get_bars_with_intraday_synthesis(
                ts, d8, hms, limit=count, adjust=("qfq_at_asof" if adj == "qfq" else "raw"), session_id=sid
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
                ser = md._query_index_880008_at(w_daily, limit=count, session_id=sid)  # noqa: SLF001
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
            bars = md.get_daily_bars(ts, w_daily, limit=count, adjust="raw", session_id=sid)
            return [
                {"date8": b["trade_date"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"], "amount": b.get("amount")}
                for b in bars
            ]

        if method == "today_ticks":
            ts = _glb_to_ts(args[0]) if args else ""
            if not ts:
                return []
            pack = md.get_intraday_bars(ts, d8, as_of_time=hms, freq="auto", session_id=sid)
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
            cas = md.get_corp_actions([ts], "19900101", w_daily, session_id=sid)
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
        sid = str(sim_ctx.session_id or "default")
        w_daily = norm_date8(sim_ctx.daily_watermark) or (md.prev_trading_date(d8) if parse_hhmm(hms) < 1500 else d8)
        if not d8:
            return None

        # 0. 会话独立沙箱文件与实时内存合成（优先级高于 panel_history）
        if name == "focus_levels":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            codes_seen: list[str] = []
            if st is not None:
                for raw_c in (st.get("watchlist") or []):
                    c = normalize_ts_code(str(raw_c or ""))
                    if c and c not in codes_seen:
                        codes_seen.append(c)
                for raw_c, pos in (st.get("positions") or {}).items():
                    if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0:
                        c = normalize_ts_code(str(raw_c or ""))
                        if c and c not in codes_seen:
                            codes_seen.append(c)
            return {
                "meta": {"replay": True, "as_of": f"{date8_to_iso(d8)} {hms}"},
                "items": [{"code": c, "name": md.get_stock_name(c) or c} for c in codes_seen],
            }

        if name == "alert_plan_persistent":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            if st is None:
                return _empty_sim_alerts_doc(d8, hms)
            return _load_sim_alerts(store, str(st["uid"]), d8, hms)

        if name == "selection_pool":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            if st is not None:
                sb = _read_json_ro(_sandbox_selection_pool_path(store, str(st["uid"])))
                if isinstance(sb, dict):
                    return sb
            return {
                "meta": {
                    "schema_version": "2.0.0",
                    "document_type": "selection_pool",
                    "updated_at": f"{date8_to_iso(d8)} {hms}",
                    "source": "sim:replay",
                },
                "current": "",
                "pools": {},
            }

        if name == "selection_filter":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            if st is not None:
                sb = _read_json_ro(_sandbox_selection_filter_path(store, str(st["uid"])))
                if isinstance(sb, dict):
                    return sb
            return {}

        if name == "amv_live":
            return _build_amv_live_replay(store, md, sim_ctx)

        if name == "intraday":
            return _build_intraday_panel_replay(md, sim_ctx)

        if name == "selection_latest":
            st = _resolve_replay_state(store, session_id=sim_ctx.session_id)
            wl_codes = list(st.get("watchlist") or []) if st else []
            return md.build_replay_selection_stocks(d8, hms, session_id=sid, watch_codes=wl_codes)

        if name == "etf_snapshot_latest":
            return md.build_replay_selection_etfs(d8, hms, session_id=sid)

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

        # 1. 命中历史归档 data/panel_v2/panel_history/<date>/<name>.json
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
            try:
                from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
                track_fn = getattr(_replay_amv, "build_sector_track_doc", None)
                if callable(track_fn):
                    built = track_fn(md, sim_ctx, raw_panel_doc=raw if isinstance(raw, dict) else None)
                    if isinstance(built, dict):
                        return built
            except Exception:  # noqa: BLE001
                pass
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
        d8 = norm_date8(sim_ctx.as_of_date) or norm_date8(st.get("trade_date"))
        hms = _norm_time_hms(sim_ctx.as_of_time, _norm_time_hms(st.get("sim_time"), "09:30:00"))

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
                _invalidate_fast_state(uid)
                return target
            return None

        if name == "alert_plan" and kind in ("panel_write", "panel_lock"):
            target = _sandbox_alerts_path(store, uid)
            if kind == "panel_lock":
                return target
            if isinstance(payload, dict):
                clean = _normalize_sim_alerts_doc(payload, d8, hms)
                atomic_write_json_file(target, clean, indent=2)
                return target
            return None

        if name == "alert_flow" and kind == "jsonl_append" and isinstance(payload, dict):
            target = _sandbox_alert_flow_path(store, uid)
            append_jsonl_line(target, json.dumps(payload, ensure_ascii=False))
            return target

        if name == "selection_pool" and kind in ("panel_write", "panel_lock"):
            target = _sandbox_selection_pool_path(store, uid)
            if kind == "panel_lock":
                return target
            if isinstance(payload, dict):
                atomic_write_json_file(target, payload, indent=2)
                return target
            return None

        if name == "selection_filter" and kind in ("panel_write", "panel_lock"):
            target = _sandbox_selection_filter_path(store, uid)
            if kind == "panel_lock":
                return target
            if isinstance(payload, dict):
                atomic_write_json_file(target, payload, indent=2)
                return target
            return None

        if name == "ui_notes" and kind == "state_write" and isinstance(payload, dict):
            target = _sandbox_notes_path(store, uid)
            atomic_write_json_file(target, payload, indent=2)
            return target
        return None

    def sim_alert_flow_read(
        sim_ctx_or_n: Any = None,
        n: int = 200,
        trade_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """供 alert/store.py 回放态只读沙盒预警流水（兼容多种参数签名）。"""
        sid: str | None = None
        limit_n = n
        if isinstance(sim_ctx_or_n, SimContext):
            sid = sim_ctx_or_n.session_id
        elif isinstance(sim_ctx_or_n, int) and not isinstance(sim_ctx_or_n, bool):
            limit_n = sim_ctx_or_n
        elif sim_ctx_or_n is not None and hasattr(sim_ctx_or_n, "session_id"):
            sid = getattr(sim_ctx_or_n, "session_id", None)
        st = _resolve_replay_state(store, session_id=sid)
        if st is None:
            return []
        return _read_sim_alert_flow(store, str(st["uid"]), n=int(limit_n or 200), trade_date=trade_date)

    def sim_kline_intraday_bar(ts_code: str, sim_ctx: SimContext) -> dict[str, Any]:
        d8 = norm_date8(sim_ctx.as_of_date)
        hms = _norm_time_hms(sim_ctx.as_of_time, "15:00:00")
        sid = str(sim_ctx.session_id or "default")
        pack = md.get_bars_with_intraday_synthesis(ts_code, d8, hms, limit=120, adjust="qfq_at_asof", session_id=sid)
        pack["auction"] = md.get_auction_series(ts_code, d8, hms, session_id=sid)
        return pack

    def sim_amv_live(sim_ctx: SimContext) -> dict[str, Any] | None:
        try:
            from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
            snap_fn = getattr(_replay_amv, "build_amv_stocks_snapshot", None)
            if callable(snap_fn):
                snap = snap_fn(md, sim_ctx)
                if isinstance(snap, dict) and snap.get("stocks") is not None:
                    return snap
        except Exception:  # noqa: BLE001
            pass
        return _build_amv_live_replay(store, md, sim_ctx)

    def sim_panic_live(
        store_doc: dict[str, Any] | None,
        stage_info: dict[str, Any] | None,
        legacy: Any,
        sim_ctx: SimContext,
    ) -> dict[str, Any] | None:
        return _build_panic_live_replay(md, store_doc, stage_info, legacy, sim_ctx)

    hooks = {
        "sim.clock_resolve": clock_resolve,
        "sim.quotes": sim_quotes,
        "sim.panel_json": sim_panel_json,
        "sim.state_json": sim_state_json,
        "sim.write_sandbox": sim_write_sandbox,
        "sim.alert_flow_read": sim_alert_flow_read,
        "sim.kline_intraday_bar": sim_kline_intraday_bar,
        "sim.amv_live": sim_amv_live,
        "sim.panic_live": sim_panic_live,
    }
    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        for hname, hfn in hooks.items():
            reg(hname, hfn)
    return hooks
