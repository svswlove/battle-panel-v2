# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/companion_mood.py · 战绩驱动桌宠心情微饰品 & 多宠真实分歧互呛聚合（零 import tools.*、零伪造数据）。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")

MOOD_META: dict[str, tuple[str, str]] = {
    "sparkle": ("✨", "大赚雀跃"),
    "crown": ("👑", "连胜领跑"),
    "bandage": ("🩹", "回撤疗伤"),
    "yawn": ("🥱", "空仓打盹"),
    "neutral": ("", "平静陪伴"),
}

_ACTIVE_ACTION_TYPES: frozenset[str] = frozenset(
    {"ORDER_SUBMIT", "ORDER_FILL", "ORDER_PASS", "COND_TRIGGER"}
)


def _parse_dt(ts_str: Any) -> _dt.datetime | None:
    raw = str(ts_str or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return _dt.datetime.strptime(raw[:19], fmt).replace(tzinfo=_STORE.TZ_SH)
        except ValueError:
            continue
    return None


def _norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s[:16]
    if len(s) == 6 and s.isdigit():
        if s.startswith("92") or s[0] in ("4", "8"):
            return f"{s}.BJ"
        return f"{s}.SH" if s[0] in ("6", "5", "9") else f"{s}.SZ"
    return s[:16]


def _extract_fill_pnl(ev: dict[str, Any]) -> float | None:
    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    for k in ("realized_pnl", "pnl", "net_pnl", "profit"):
        v = pl.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
    for k in ("realized_pnl", "pnl", "net_pnl"):
        v = ex.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def _extract_fill_pnl_pct(ev: dict[str, Any]) -> float | None:
    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    for k in ("pnl_pct", "return_pct", "ret_pct"):
        v = pl.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
    v = ex.get("pnl_pct")
    return float(v) if isinstance(v, (int, float)) else None


def derive_pet_mood(
    seat: dict[str, Any] | None,
    acct: dict[str, Any] | None,
    live_events: list[tuple[int, dict[str, Any]]] | list[dict[str, Any]] | None,
    *,
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    """基于真实模拟账本与近期成交事件推导轻量外观状态（sparkle/crown/bandage/yawn/neutral）。"""
    cur_dt = now_dt or _STORE.now_sh()
    ret_pct = float((acct or {}).get("return_pct") or 0.0)
    positions = list((acct or {}).get("positions") or []) if isinstance(acct, dict) else []

    ev_list: list[dict[str, Any]] = []
    for item in (live_events or []):
        ev = item[1] if isinstance(item, tuple) and len(item) == 2 else item
        if isinstance(ev, dict):
            ev_list.append(ev)

    closed_sells: list[tuple[dict[str, Any], float | None, float | None, float]] = []
    latest_action_age_s: float | None = None
    for ev in reversed(ev_list[-80:]):
        et = str(ev.get("event_type") or "").upper()
        ev_dt = _parse_dt(ev.get("ts"))
        age_s = abs((cur_dt - ev_dt).total_seconds()) if ev_dt is not None else 999999.0
        if et in _ACTIVE_ACTION_TYPES and latest_action_age_s is None:
            latest_action_age_s = age_s
        if et == "ORDER_FILL":
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if str(pl.get("side") or "").upper() == "SELL":
                closed_sells.append((ev, _extract_fill_pnl(ev), _extract_fill_pnl_pct(ev), age_s))

    # 1. Recent big winning trade -> sparkle
    for _, pnl, pnl_pct, age_s in closed_sells[:3]:
        is_big_win = (pnl_pct is not None and pnl_pct >= 2.0) or (pnl is not None and pnl >= 500.0)
        if is_big_win and age_s <= 12 * 3600:
            emoji, label = MOOD_META["sparkle"]
            return {"mood": "sparkle", "emoji": emoji, "label": label, "reason": "近期大赚落袋", "win_streak": 1, "return_pct": round(ret_pct, 2)}

    # 2. Winning streak >= 2 OR return_pct >= 3% -> crown
    win_streak = 0
    for _, pnl, pnl_pct, _ in closed_sells:
        if (pnl is not None and pnl > 0) or (pnl_pct is not None and pnl_pct > 0):
            win_streak += 1
        elif (pnl is not None and pnl < 0) or (pnl_pct is not None and pnl_pct < 0):
            break
    if ret_pct >= 3.0 or win_streak >= 2:
        emoji, label = MOOD_META["crown"]
        reason = f"连胜 {win_streak} 笔" if win_streak >= 2 else f"总收益 +{ret_pct:.1f}%"
        return {"mood": "crown", "emoji": emoji, "label": label, "reason": reason, "win_streak": win_streak, "return_pct": round(ret_pct, 2)}

    # 3. Drawdown <= -3% OR recent losing closed trade -> bandage
    recent_loss = any(
        (((pnl is not None and pnl < 0) or (pnl_pct is not None and pnl_pct < 0)) and age_s <= 24 * 3600)
        for _, pnl, pnl_pct, age_s in closed_sells[:1]
    )
    if ret_pct <= -3.0 or recent_loss:
        emoji, label = MOOD_META["bandage"]
        reason = f"回撤 {ret_pct:.1f}%" if ret_pct <= -3.0 else "近期止损回撤"
        return {"mood": "bandage", "emoji": emoji, "label": label, "reason": reason, "win_streak": 0, "return_pct": round(ret_pct, 2)}

    # 4. Idle flat cash -> yawn
    if not positions and (latest_action_age_s is None or latest_action_age_s >= 2 * 3600):
        emoji, label = MOOD_META["yawn"]
        return {"mood": "yawn", "emoji": emoji, "label": label, "reason": "空仓观望无动作", "win_streak": 0, "return_pct": round(ret_pct, 2)}

    return {"mood": "neutral", "emoji": "", "label": "平静陪伴", "reason": "", "win_streak": win_streak, "return_pct": round(ret_pct, 2)}


def _seat_stance_for_clash(
    store: Any,
    seat: dict[str, Any],
    norm_cur: str,
    cur_name: str,
    *,
    sim_base_dir: Path | None = None,
) -> dict[str, Any]:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    acct = _ALPHA.read_sim_account(seat.get("sim_uid") or "", sim_base_dir=sim_base_dir)
    positions = list(acct.get("positions") or []) if isinstance(acct, dict) else []
    held_codes = {_norm_code(p.get("ts_code")) for p in positions if _norm_code(p.get("ts_code"))}
    rules = [r for r in store.load_wake_rules(aid) if isinstance(r, dict) and r.get("enabled", True)]
    raw_evs = store.read_events(aid, limit=25)
    live_evs = [e for e in raw_evs if str(e.get("mode") or "live_paper") == "live_paper"]
    lbl = cur_name or norm_cur or "当前盘面"

    stance = ""
    bubble = ""
    if norm_cur:
        if norm_cur in held_codes:
            stance, bubble = "bullish", f"持仓 {lbl} 看承接"
        else:
            for ev in reversed(live_evs):
                et = str(ev.get("event_type") or "").upper()
                pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                if _norm_code(pl.get("ts_code")) != norm_cur:
                    continue
                side = str(pl.get("side") or "").upper()
                if et in ("ORDER_SUBMIT", "ORDER_FILL") and side == "BUY":
                    stance, bubble = "bullish", f"刚买入 {lbl}"
                    break
                if et == "ORDER_PASS":
                    stance, bubble = "cautious", f"先观望 {lbl}"
                    break
                if et in ("ORDER_SUBMIT", "ORDER_FILL") and side == "SELL":
                    stance, bubble = "cautious", f"已落袋/减仓 {lbl}"
                    break
            if not stance:
                for r in rules:
                    if _norm_code(r.get("ts_code")) != norm_cur:
                        continue
                    rt = str(r.get("type") or "").lower()
                    if rt in ("price_above", "volume_spike") or (rt == "pct_change" and float(r.get("threshold") or 0) > 0):
                        stance, bubble = "bullish", f"蹲突破 {lbl}"
                        break
                    if rt == "price_below" or (rt == "pct_change" and float(r.get("threshold") or 0) < 0):
                        stance, bubble = "cautious", f"防破位 {lbl}"
                        break
    else:
        if positions:
            stance, bubble = "bullish", f"持 {len(positions)} 仓进攻中"
        else:
            recent_pass = any(str(e.get("event_type") or "").upper() == "ORDER_PASS" for e in live_evs[-10:])
            recent_buy = any(
                str(e.get("event_type") or "").upper() in ("ORDER_SUBMIT", "ORDER_FILL")
                and str((e.get("payload") or {}).get("side") or "").upper() == "BUY"
                for e in live_evs[-10:]
            )
            if recent_buy:
                stance, bubble = "bullish", "近期积极出手"
            elif recent_pass or not positions:
                stance, bubble = "cautious", "空仓等确认"

    return {
        "agent_id": aid,
        "name": name,
        "theme_color": seat.get("theme_color") or "amber",
        "chibi_skin": seat.get("chibi_skin") or "",
        "stance": stance,
        "stance_label": "看多" if stance == "bullish" else ("观望" if stance == "cautious" else "中性"),
        "bubble": bubble[:20],
    }


def derive_multi_pet_clash(
    store: Any,
    seats: list[dict[str, Any]],
    *,
    current_code: str = "",
    stock_name: str = "",
    sim_base_dir: Path | None = None,
) -> dict[str, Any]:
    """多宠真实信号分歧检测：至少 2 个活跃席位存在看多 vs 观望/谨慎对立信号时返回双侧短句。"""
    active = [
        s for s in (seats or [])
        if isinstance(s, dict) and str(s.get("status") or "") not in ("PAUSED", "PENDING_CHECKIN") and s.get("arena_enabled") is not False
    ]
    if len(active) < 2:
        return {"has_clash": False, "scope": "none", "ts_code": "", "stock_name": "", "headline": "", "sides": []}

    norm_cur = _norm_code(current_code)
    views = [_seat_stance_for_clash(store, s, norm_cur, stock_name, sim_base_dir=sim_base_dir) for s in active]
    bulls = [v for v in views if v["stance"] == "bullish"]
    bears = [v for v in views if v["stance"] == "cautious"]
    if not bulls or not bears:
        return {"has_clash": False, "scope": "stock" if norm_cur else "market", "ts_code": norm_cur, "stock_name": stock_name, "headline": "", "sides": []}

    a, b = bulls[0], bears[0]
    target = stock_name or norm_cur or "后市"
    return {
        "has_clash": True,
        "scope": "stock" if norm_cur else "market",
        "ts_code": norm_cur,
        "stock_name": stock_name,
        "headline": f"对 {target} 有分歧",
        "sides": [a, b],
        "all_sides": views,
    }


def inspect_session_rollover(seat: dict[str, Any] | None, *, threshold_bytes: int = 384 * 1024) -> dict[str, Any]:
    """监测绑定会话 JSONL 体积（超过 384 KB 提醒日切轻装接续，纯只读零 tools.* 依赖）。"""
    bs = (seat or {}).get("bound_session") if isinstance((seat or {}).get("bound_session"), dict) else {}
    sp = str(bs.get("session_path") or "").strip()
    thr_kb = max(1, int(threshold_bytes // 1024))
    if not sp:
        return {"needs_rollover": False, "size_bytes": 0, "size_kb": 0.0, "threshold_kb": thr_kb, "hint": ""}
    p = Path(sp)
    try:
        sz = p.stat().st_size if p.is_file() else 0
    except OSError:
        sz = 0
    kb = round(sz / 1024.0, 1)
    needs = sz > threshold_bytes
    return {
        "needs_rollover": needs, "size_bytes": sz, "size_kb": kb, "threshold_kb": thr_kb,
        "hint": f"会话体积 {kb:.1f} KB（>{thr_kb} KB），建议新开会话跑 arena_resume 轻装日切。" if needs else "",
    }
