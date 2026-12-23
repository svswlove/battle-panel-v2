# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/pick_alpha.py · 只读账本透视、4 幕侦查直播、反事实 Pick Alpha 与 4 态情绪派生。"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

from app.core import paths as _paths


def _safe_float(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_stock_names(ctx: Any) -> dict[str, str]:
    try:
        raw = ctx.json_read("stock_names")
        if isinstance(raw, dict):
            inner = raw.get("names") if isinstance(raw.get("names"), dict) else raw
            return {str(k): str(v) for k, v in inner.items() if isinstance(v, str)}
    except Exception:  # noqa: BLE001
        pass
    return {}


_INDEX_NAMES: dict[str, str] = {
    "000001.SH": "上证指数", "000016.SH": "上证50", "000300.SH": "沪深300",
    "000688.SH": "科创50", "000852.SH": "中证1000", "000905.SH": "中证500",
    "399001.SZ": "深证成指", "399006.SZ": "创业板指", "899050.BJ": "北证50",
    "880005.SH": "涨跌家数", "880006.SH": "涨跌停数", "880009.SH": "全A等权",
    "880823.SH": "微盘股指",
}


def stock_name_of(code: str, names: dict[str, str]) -> str:
    c = str(code or "").strip().upper()
    if not c:
        return ""
    if c in _INDEX_NAMES:
        return _INDEX_NAMES[c]
    if nm := names.get(c) or names.get(code):
        return nm
    # 防止 000001.SH / 000688.SH 等上交所指数误撞深市个股简称
    base, _, mkt = c.partition(".")
    if (mkt == "SH" and base.startswith(("000", "880", "930"))) or (mkt == "SZ" and base.startswith("399")):
        return c
    return names.get(base) or c


def read_sim_account(sim_uid: str, *, sim_base_dir: Path | None = None) -> dict[str, Any] | None:
    """只读 sim 隔离宇宙状态（data.outputs 声明 sim，sim 禁用或宇宙未建时返回 None）。"""
    uid = str(sim_uid or "").strip()
    if not uid:
        return None
    base = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    state_path = base / "universes" / uid / "state.json"
    if not state_path.is_file():
        return None
    try:
        st = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict):
        return None

    positions_out: list[dict[str, Any]] = []
    pos_mv = 0.0
    raw_pos = st.get("positions") if isinstance(st.get("positions"), dict) else {}
    for ts, p in raw_pos.items():
        if not isinstance(p, dict):
            continue
        qty = int(p.get("qty") or 0)
        if qty <= 0:
            continue
        avg_cost = _safe_float(p.get("avg_cost")) or 0.0
        last_px = _safe_float(p.get("last_price")) or avg_cost
        mv = round(qty * last_px, 2)
        pos_mv += mv
        avail = int(p.get("available_qty") if p.get("available_qty") is not None else qty)
        t1_locked = max(0, qty - avail)
        pnl_pct = round(((last_px / avg_cost) - 1.0) * 100.0, 2) if avg_cost > 0 else 0.0
        positions_out.append({
            "ts_code": str(p.get("ts_code") or ts),
            "name": str(p.get("name") or ts),
            "qty": qty,
            "available_qty": avail,
            "t1_locked_qty": t1_locked,
            "avg_cost": round(avg_cost, 3),
            "last_price": round(last_px, 3),
            "market_value": mv,
            "pnl_pct": pnl_pct,
            "stop_loss_1r": _safe_float(p.get("stop_loss_1r")),
        })

    init_cash = _safe_float(st.get("initial_cash")) or 500000.0
    cash = _safe_float(st.get("cash")) or 0.0
    equity = round(cash + pos_mv, 2)
    ret_pct = round(((equity / init_cash) - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    active_conds = [
        {
            "cond_id": c.get("cond_id") or c.get("id"),
            "ts_code": c.get("ts_code"),
            "type": c.get("type"),
            "side": c.get("side"),
            "trigger_price": c.get("trigger_price"),
        }
        for c in (st.get("cond_orders") or [])
        if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE"
    ]
    return {
        "uid": uid,
        "name": str(st.get("name") or uid),
        "initial_cash": round(init_cash, 2),
        "cash": round(cash, 2),
        "market_value": round(pos_mv, 2),
        "equity": equity,
        "return_pct": ret_pct,
        "realized_pnl": round(_safe_float(st.get("realized_pnl")) or 0.0, 2),
        "positions": positions_out,
        "active_cond_orders": active_conds[:10],
    }


def _resolve_prices(ctx: Any, code_dates: list[tuple[str, str]]) -> tuple[dict[tuple[str, str], float], dict[str, float]]:
    """从 track_pool.db 与 ctx.quotes 只读解析决策日基准价和最新现价。"""
    codes = sorted({c for c, _ in code_dates if c})
    base_map: dict[tuple[str, str], float] = {}
    latest_map: dict[str, float] = {}
    if not codes:
        return base_map, latest_map

    # 1. 从 track_pool.db 批量拉取日线收盘
    history: dict[str, list[tuple[str, float]]] = {}
    with contextlib.suppress(Exception):
        conn = ctx.db_read("track_pool.db")
        try:
            ph = ",".join("?" for _ in codes)
            sql = f"SELECT ts_code, trade_date, close FROM kline WHERE ts_code IN ({ph}) ORDER BY ts_code, trade_date ASC"
            for row in conn.execute(sql, codes).fetchall():
                ts = str(row[0])
                td = str(row[1])
                cl = _safe_float(row[2])
                if cl is not None and cl > 0:
                    history.setdefault(ts, []).append((td, cl))
        finally:
            conn.close()

    for ts, td in code_dates:
        series = history.get(ts) or []
        if not series:
            continue
        chosen = None
        for d, cl in series:
            if not td or d <= td:
                chosen = cl
            else:
                break
        if chosen is None:
            chosen = series[0][1]
        base_map[(ts, td)] = chosen
        latest_map[ts] = series[-1][1]

    # 2. 尝试用 ctx.quotes 覆盖实时现价（离线/测试自动降级）
    quotes_mod = getattr(ctx, "quotes", None)
    if quotes_mod is not None:
        for ts in codes:
            with contextlib.suppress(Exception):
                q = quotes_mod.order_quote(ts) if hasattr(quotes_mod, "order_quote") else None
                if isinstance(q, dict):
                    px = _safe_float(q.get("last") or q.get("price"))
                    if px is not None and px > 0:
                        latest_map[ts] = px
    return base_map, latest_map


def build_pick_alpha_homework(ctx: Any, events: list[dict[str, Any]], stock_names: dict[str, str]) -> dict[str, Any]:
    """计算实买股 vs 同期淘汰备选股的反事实 Pick Alpha 对照作业本（仅统计 live_paper，隔离 dojo_run）。"""
    live_events = [ev for ev in events if str(ev.get("mode") or "live_paper") == "live_paper"]
    decisions: list[dict[str, Any]] = []
    code_dates: list[tuple[str, str]] = []
    fills_by_ts: dict[tuple[str, str], float] = {}

    for ev in live_events:
        if ev.get("event_type") == "ORDER_FILL":
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
            px = _safe_float(ex.get("price") or ex.get("fill_price"))
            ts_c = str(pl.get("ts_code") or "")
            if ts_c and px and px > 0:
                fills_by_ts[(ts_c, str(ev.get("trade_date") or ""))] = px

    for idx, ev in enumerate(live_events):
        et = str(ev.get("event_type") or "")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if et == "ORDER_SUBMIT" and str(pl.get("side") or "").upper() == "BUY":
            chosen = str(pl.get("ts_code") or "")
            td = str(ev.get("trade_date") or "")
            rej = [r for r in (pl.get("rejected_candidates") or []) if isinstance(r, dict) and r.get("ts_code")]
            if chosen:
                code_dates.append((chosen, td))
            for r in rej:
                code_dates.append((str(r["ts_code"]), td))
            audit = pl.get("evidence_audit") if isinstance(pl.get("evidence_audit"), dict) else {}
            decisions.append({
                "decision_id": f"dec_{idx}_{td}",
                "ts": str(ev.get("ts") or ""),
                "trade_date": td,
                "action": "BUY",
                "chosen_ts_code": chosen,
                "chosen_name": stock_name_of(chosen, stock_names),
                "explicit_price": fills_by_ts.get((chosen, td)) or _safe_float(pl.get("price")),
                "thesis": str(pl.get("thesis") or ""),
                "stop_loss_1r": _safe_float(pl.get("stop_loss_1r")),
                "horizon": str(pl.get("horizon") or ""),
                "hallucinated": bool(audit.get("hallucinated")),
                "raw_rejected": rej,
            })
        elif et == "ORDER_PASS":
            td = str(ev.get("trade_date") or "")
            rej = [r for r in (pl.get("rejected_candidates") or []) if isinstance(r, dict) and r.get("ts_code")]
            for r in rej:
                code_dates.append((str(r["ts_code"]), td))
            decisions.append({
                "decision_id": f"pass_{idx}_{td}",
                "ts": str(ev.get("ts") or ""),
                "trade_date": td,
                "action": "PASS",
                "chosen_ts_code": str(pl.get("ts_code") or ""),
                "chosen_name": stock_name_of(str(pl.get("ts_code") or ""), stock_names) if pl.get("ts_code") else "空仓观望",
                "explicit_price": None,
                "thesis": str(pl.get("reason") or ""),
                "stop_loss_1r": None,
                "horizon": "PASS",
                "hallucinated": False,
                "raw_rejected": rej,
            })

    base_map, latest_map = _resolve_prices(ctx, code_dates)
    items: list[dict[str, Any]] = []
    alphas: list[float] = []
    win_cnt = 0
    hall_cnt = 0

    for d in reversed(decisions[-25:]):
        td = d["trade_date"]
        chosen = d["chosen_ts_code"]
        c_base = d["explicit_price"] or base_map.get((chosen, td))
        c_last = latest_map.get(chosen)
        c_ret = round(((c_last / c_base) - 1.0) * 100.0, 2) if (d["action"] == "BUY" and c_base and c_last and c_base > 0) else (0.0 if d["action"] == "PASS" else None)

        rej_rows = []
        for r in d["raw_rejected"]:
            rc = str(r["ts_code"])
            r_base = base_map.get((rc, td))
            r_last = latest_map.get(rc)
            r_ret = round(((r_last / r_base) - 1.0) * 100.0, 2) if (r_base and r_last and r_base > 0) else None
            alpha = round(c_ret - r_ret, 2) if (c_ret is not None and r_ret is not None) else None
            if alpha is not None:
                alphas.append(alpha)
                if alpha > 0:
                    win_cnt += 1
            rej_rows.append({
                "ts_code": rc,
                "name": stock_name_of(rc, stock_names),
                "reason": str(r.get("reason") or ""),
                "base_price": round(r_base, 3) if r_base else None,
                "last_price": round(r_last, 3) if r_last else None,
                "ret_pct": r_ret,
                "pick_alpha_pct": alpha,
            })

        if d["hallucinated"]:
            hall_cnt += 1
        items.append({
            "decision_id": d["decision_id"],
            "ts": d["ts"],
            "trade_date": td,
            "action": d["action"],
            "chosen_ts_code": chosen,
            "chosen_name": d["chosen_name"],
            "chosen_entry_price": round(c_base, 3) if c_base else None,
            "chosen_last_price": round(c_last, 3) if c_last else None,
            "chosen_ret_pct": c_ret,
            "thesis": d["thesis"],
            "stop_loss_1r": d["stop_loss_1r"],
            "horizon": d["horizon"],
            "hallucinated": d["hallucinated"],
            "rejected": rej_rows,
        })

    avg_alpha = round(sum(alphas) / len(alphas), 2) if alphas else None
    return {
        "items": items,
        "summary": {
            "total_decisions": len(items),
            "compared_pairs": len(alphas),
            "avg_pick_alpha_pct": avg_alpha,
            "win_vs_rejected_count": win_cnt,
            "hallucinated_count": hall_cnt,
        },
    }


def build_scout_funnel(
    events: list[dict[str, Any]],
    wake_inbox: list[dict[str, Any]],
    stock_names: dict[str, str],
) -> dict[str, Any]:
    """拼装简化 4 幕脑内侦查直播：哨兵破壁 → 狙击镜查票 → 淘汰盖章 → 落单/PASS 翻牌。"""
    stage1_wake: list[dict[str, Any]] = []
    stage2_scans: list[dict[str, Any]] = []
    stage3_rejects: list[dict[str, Any]] = []
    stage4_verdict: list[dict[str, Any]] = []

    for w in reversed(wake_inbox[-12:]):
        if str(w.get("mode") or "live_paper") == "replay_campaign":
            continue
        stage1_wake.append({
            "id": str(w.get("id") or ""),
            "ts": str(w.get("triggered_at") or w.get("ts") or ""),
            "rule_id": str(w.get("rule_id") or ""),
            "rule_type": str(w.get("rule_type") or ""),
            "ts_code": str(w.get("ts_code") or ""),
            "name": stock_name_of(str(w.get("ts_code") or ""), stock_names),
            "summary": str(w.get("summary") or ""),
            "read": bool(w.get("read")),
            "wake_prompt": str(w.get("wake_prompt") or ""),
        })

    live_events = [ev for ev in events if str(ev.get("mode") or "live_paper") == "live_paper"]
    seen_scans: set[tuple[str, str]] = set()
    for ev in reversed(live_events[-100:]):
        et = str(ev.get("event_type") or "")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        ts_str = str(ev.get("ts") or "")
        if et == "TOOL_SCAN":
            tool = str(pl.get("tool") or "")
            codes = pl.get("ts_codes") if isinstance(pl.get("ts_codes"), list) else ([pl.get("ts_code")] if pl.get("ts_code") else [])
            for c in codes:
                cs = str(c or "").strip()
                if cs and (cs, tool) not in seen_scans and len(stage2_scans) < 12:
                    seen_scans.add((cs, tool))
                    stage2_scans.append({"ts": ts_str, "tool": tool, "ts_code": cs, "name": stock_name_of(cs, stock_names), "fresh": pl.get("fresh")})
        elif et == "CANDIDATE_REJECT" and len(stage3_rejects) < 12:
            rc = str(pl.get("ts_code") or "")
            cc = str(pl.get("chosen_ts_code") or "")
            stage3_rejects.append({
                "ts": ts_str,
                "ts_code": rc,
                "name": stock_name_of(rc, stock_names),
                "reason": str(pl.get("reason") or ""),
                "chosen_ts_code": cc,
                "chosen_name": stock_name_of(cc, stock_names) if cc else "",
            })
        elif et in ("ORDER_SUBMIT", "ORDER_PASS") and len(stage4_verdict) < 12:
            if pl.get("kind") in ("cond_order_add", "cond_order_cancel", "order_cancel"):
                continue
            code = str(pl.get("ts_code") or "")
            audit = pl.get("evidence_audit") if isinstance(pl.get("evidence_audit"), dict) else {}
            stage4_verdict.append({
                "ts": ts_str,
                "event_type": et,
                "side": str(pl.get("side") or ("PASS" if et == "ORDER_PASS" else "")),
                "ts_code": code,
                "name": stock_name_of(code, stock_names) if code else "空仓观望",
                "status": str(pl.get("status") or ("PASS" if et == "ORDER_PASS" else "")),
                "stop_loss_1r": _safe_float(pl.get("stop_loss_1r")),
                "thesis": str(pl.get("thesis") or pl.get("reason") or ""),
                "hallucinated": bool(audit.get("hallucinated")),
            })

    return {
        "stage1_wake": stage1_wake,
        "stage2_scans": stage2_scans,
        "stage3_rejects": stage3_rejects,
        "stage4_verdict": stage4_verdict,
    }


def derive_pet_mood(
    seat: dict[str, Any] | None,
    soul: dict[str, Any] | None,
    account: dict[str, Any] | None,
    hw_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    """派生 4 态情绪（CALM/HYPED/TILTED/SLEEPY）与毒舌收盘日记。"""
    if not isinstance(seat, dict):
        return {"state": "CALM", "emoji": "🐾", "label": "待招募", "diary": "竞技场虚位以待，点击「招募新席位」迎入你的第一只外部 Agent。"}
    status = str(seat.get("status") or "PENDING_CHECKIN")
    ap = seat.get("ap") if isinstance(seat.get("ap"), dict) else {}
    rem_ap = int(ap.get("remaining") or 0)
    ret_pct = _safe_float((account or {}).get("return_pct")) or 0.0
    hw = hw_summary if isinstance(hw_summary, dict) else {}
    hall_cnt = int(hw.get("hallucinated_count") or 0)
    avg_alpha = _safe_float(hw.get("avg_pick_alpha_pct"))
    custom_diary = str(((soul or {}).get("mood") or {}).get("diary") or "").strip()

    if status == "SLEEPING" or rem_ap <= 0:
        return {"state": "SLEEPY", "emoji": "💤", "label": "省电打盹", "diary": custom_diary or "今日精力 AP 已耗尽，乖乖趴窝，止损全权交给本地条件单护盘。"}
    if hall_cnt > 0 or ret_pct <= -3.0 or (avg_alpha is not None and avg_alpha <= -2.0):
        return {"state": "TILTED", "emoji": "😤", "label": "上头警戒", "diary": custom_diary or f"今天选股有点飘（幻觉标记 {hall_cnt} 次 / 权益 {ret_pct:+.2f}%），主人快赏一记木鱼冷静下！"}
    if ret_pct >= 2.0 or (avg_alpha is not None and avg_alpha >= 1.5):
        return {"state": "HYPED", "emoji": "🔥", "label": "顺风带感", "diary": custom_diary or f"手热脚顺（权益 {ret_pct:+.2f}%），淘汰股被甩在身后，请求主人赏两条小鱼干！"}
    return {"state": "CALM", "emoji": "🎯", "label": "冷静蹲草", "diary": custom_diary or "草丛架狙中，不见兔子不撒鹰，严守 1R 止损与白盒纪律。"}
