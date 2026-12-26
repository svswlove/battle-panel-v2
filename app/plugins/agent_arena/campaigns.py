# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/campaigns.py · 单宠全景模拟战役实时战况、历史战报与开考提示词（零 import tools.*）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.shared.plugin_kit import load_sibling_module

_SEAT_PATHS = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_paths")

PHASE_LABELS: dict[str, str] = {
    "premarket": "盘前晨读",
    "open_auction": "集合竞价",
    "intraday": "盘中推演",
    "closed": "已收盘",
    "revealed": "已破壁揭晓",
}

BP_KIND_LABELS: dict[str, str] = {
    "impulse": "盘中脉冲",
    "limit_up": "触及涨停",
    "seal_break": "涨停炸板",
    "limit_down": "触及跌停",
    "cond_trigger": "条件单触发",
    "cond_executed": "条件单成交",
    "cond_pending": "条件单挂单",
    "pending_filled": "挂单成交",
    "alert_hit": "预警命中",
    "news": "快讯断点",
}

TOOL_LABELS: dict[str, str] = {
    "replay_start": "开启全景战役",
    "replay_step": "推演时间步进",
    "replay_jump_anomaly": "跳转盘中异动",
    "replay_reveal": "收盘破壁揭晓",
    "replay_next_day": "推进下一交易日",
    "replay_stop": "结束归档战役",
    "get_market_overview": "大盘环境体检",
    "get_sector_leaders": "板块主线扫描",
    "get_stock_brief": "个股全景侦查",
    "compare_stocks": "候选股横向对比",
    "get_news_brief": "关联快讯排查",
    "get_account_state": "账户持仓核查",
}

DOJO_SCENARIO_LABELS: dict[str, str] = {
    "mainline_seat": "主线卡位赛",
    "high_fade": "高位退潮逃生",
    "mistake_retest": "错题重考",
    "random_blind": "随机双盲快测",
    "ice_rebound": "冰点情绪修复",
    "mainline_divergence": "主线分歧博弈",
    "trend_hold": "趋势持仓考验",
}


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _fmt_d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else str(raw or "")


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append(obj)
            except ValueError:
                continue
    except OSError:
        return []
    return rows


def _calc_max_drawdown(curve: list[dict[str, Any]]) -> float | None:
    vals = [_sf(pt.get("equity")) for pt in (curve or []) if isinstance(pt, dict)]
    nums = [v for v in vals if v is not None and v > 0]
    if len(nums) < 2:
        return None
    peak, mdd = nums[0], 0.0
    for v in nums[1:]:
        if v > peak:
            peak = v
        elif peak > 0:
            dd = (peak - v) / peak * 100.0
            if dd > mdd:
                mdd = dd
    return round(mdd, 2)


def _name_of(code: str, stock_names: dict[str, str]) -> str:
    if not code:
        return ""
    return stock_names.get(code) or stock_names.get(code.split(".")[0]) or code


def _format_timeline_row(ev: dict[str, Any], stock_names: dict[str, str]) -> dict[str, Any]:
    et = str(ev.get("event_type") or "")
    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    td = _fmt_d8(ev.get("trade_date"))
    tm = str(ev.get("sim_time") or "")[:5]
    ts_code = str(pl.get("ts_code") or "")
    sname = _name_of(ts_code, stock_names) if ts_code else ""

    if et == "ORDER_SUBMIT":
        if pl.get("kind") == "cond_order_add":
            co = pl.get("cond_order") if isinstance(pl.get("cond_order"), dict) else {}
            c_code = str(co.get("ts_code") or "")
            return {"at": f"{td} {tm}".strip(), "kind": "条件单", "tone": "warn", "ts_code": c_code, "name": _name_of(c_code, stock_names), "detail": f"挂出保护条件单（触发价 {co.get('trigger_price') or '自动'}）"}
        if pl.get("kind") == "cond_order_cancel":
            return {"at": f"{td} {tm}".strip(), "kind": "撤条件单", "tone": "dim", "ts_code": "", "name": "", "detail": "撤销原条件单"}
        if pl.get("kind") == "order_cancel":
            return {"at": f"{td} {tm}".strip(), "kind": "撤回挂单", "tone": "dim", "ts_code": ts_code, "name": sname, "detail": str(pl.get("reason") or f"撤回挂单 {pl.get('order_id') or ''}").strip()[:90]}
        side = str(pl.get("side") or "").upper()
        act_cn = "买入下单" if side == "BUY" else ("卖出下单" if side == "SELL" else "下单")
        return {"at": f"{td} {tm}".strip(), "kind": act_cn, "tone": "up" if side == "BUY" else "down", "ts_code": ts_code, "name": sname, "detail": str(pl.get("thesis") or "")[:90]}
    if et == "ORDER_FILL":
        ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
        side = str(pl.get("side") or ex.get("side") or "").upper()
        px = ex.get("price") or ex.get("fill_price")
        qty = ex.get("qty")
        return {"at": f"{td} {tm}".strip(), "kind": "成交回报", "tone": "up" if side == "BUY" else "down", "ts_code": ts_code, "name": sname, "detail": f"{'买入' if side == 'BUY' else '卖出'}成交 {qty or ''}股 @ {px or ''}".strip()}
    if et == "ORDER_PASS":
        return {"at": f"{td} {tm}".strip(), "kind": "空仓观望", "tone": "dim", "ts_code": ts_code, "name": sname, "detail": str(pl.get("reason") or "守纪观望")[:90]}
    if et == "CANDIDATE_REJECT":
        return {"at": f"{td} {tm}".strip(), "kind": "淘汰备选", "tone": "warn", "ts_code": ts_code, "name": sname, "detail": str(pl.get("reason") or "")[:90]}
    if et == "COND_TRIGGER":
        return {"at": f"{td} {tm}".strip(), "kind": "条件单触发", "tone": "warn", "ts_code": ts_code, "name": sname, "detail": str(pl.get("detail") or "条件单已触发")[:90]}

    tool = str(pl.get("tool") or "")
    lbl = TOOL_LABELS.get(tool, "战役侦查")
    if tool == "compare_stocks":
        codes = [str(c) for c in (pl.get("ts_codes") or []) if c]
        detail = "横向对比：" + "、".join(_name_of(c, stock_names) for c in codes[:4])
    elif tool == "replay_step":
        detail = str(pl.get("notice") or f"推进至 {tm or '下一时段'}")
    elif tool == "replay_jump_anomaly":
        detail = str(pl.get("notice") or ("命中盘中异动断点" if pl.get("found") else "当日后续无显著异动"))
    elif tool == "replay_reveal":
        dp = pl.get("day_pnl_pct")
        detail = f"第 {pl.get('day_index') or 1} 日收盘揭晓（当日 {float(dp):+.2f}%）" if dp is not None else "当日收盘揭晓完成"
    elif tool == "replay_next_day":
        detail = f"进入第 {pl.get('day_index') or ''} 交易日 {_fmt_d8(pl.get('trade_date'))}"
    elif tool == "replay_start":
        detail = f"启动「{pl.get('name') or '全景战役'}」（{'盲测' if pl.get('blind_mode') else '明牌'}，共 {pl.get('campaign_days') or 5} 日）"
    elif tool == "replay_stop":
        detail = "战役结束并归档成绩单"
    else:
        detail = f"{lbl} {sname}".strip()
    thought = str(pl.get("thought") or "").strip()
    if thought:
        detail = f"{detail} · “{thought}”" if detail else f"“{thought}”"
    return {"at": f"{td} {tm}".strip(), "kind": lbl, "tone": "accent" if tool.startswith("replay_") else "dim", "ts_code": ts_code, "name": sname, "detail": detail[:140]}


def _build_active_detail(
    uid: str,
    rec: dict[str, Any],
    sim_dir: Path,
    events: list[dict[str, Any]],
    stock_names: dict[str, str],
) -> dict[str, Any]:
    u_dir = sim_dir / "universes" / uid
    st = _read_json(u_dir / "state.json") or {}
    rm = (st.get("meta") or {}).get("replay") if isinstance(st.get("meta"), dict) else {}
    if not isinstance(rm, dict):
        rm = {}
    blind_mode = bool(rec.get("blind_mode") or ((st.get("meta") or {}).get("blind_mode") if isinstance(st.get("meta"), dict) else False))
    c2a = ((rec.get("blind_spec") or {}).get("code_to_alias") or {}) if isinstance(rec.get("blind_spec"), dict) else {}

    init_cash = _sf(st.get("initial_cash")) or _sf(rec.get("initial_cash")) or 500000.0
    cash = _sf(st.get("cash")) if st else (_sf(rec.get("cash")) or init_cash)
    pos_mv = 0.0
    positions: list[dict[str, Any]] = []
    for code, pos in (st.get("positions") or {}).items():
        if not isinstance(pos, dict) or (qty := int(pos.get("qty") or 0)) <= 0:
            continue
        cost = _sf(pos.get("avg_cost")) or 0.0
        lp = _sf(pos.get("last_price")) or cost
        mv = round(qty * lp, 2)
        pos_mv += mv
        avail = int(pos.get("available_qty") if pos.get("available_qty") is not None else qty)
        positions.append({
            "ts_code": str(code), "name": str(pos.get("name") or _name_of(str(code), stock_names)),
            "blind_alias": c2a.get(str(code), "") if blind_mode else "",
            "qty": qty, "available_qty": avail, "t1_locked_qty": max(0, qty - avail),
            "avg_cost": round(cost, 3), "last_price": round(lp, 3), "market_value": mv,
            "pnl_pct": round((lp / cost - 1.0) * 100.0, 2) if cost > 0 else 0.0,
            "stop_loss_1r": _sf(pos.get("stop_loss_1r")),
        })
    equity = round((cash or 0.0) + pos_mv, 2) if st else (_sf(rec.get("equity")) or init_cash)
    ret_pct = round((equity / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    day_start = _sf(rm.get("day_start_equity")) or init_cash
    day_pnl_pct = round((equity / day_start - 1.0) * 100.0, 2) if day_start > 0 else ret_pct

    sim_time = str(st.get("sim_time") or rec.get("sim_time") or "08:30:00")
    revealed = bool(rm.get("revealed", rec.get("revealed", False)))
    phase = "revealed" if revealed else ("premarket" if sim_time < "09:25:00" else ("open_auction" if sim_time < "09:30:00" else ("intraday" if sim_time < "15:00:00" else "closed")))

    bps_raw = list(rm.get("breakpoints") or [])
    breakpoints = [
        {
            "time": str(b.get("time") or str(b.get("at") or "")[:5]),
            "kind_label": BP_KIND_LABELS.get(str(b.get("kind") or ""), "盘中事件"),
            "ts_code": str(b.get("ts_code") or ""),
            "name": str(b.get("name") or _name_of(str(b.get("ts_code") or ""), stock_names)),
            "detail": str(b.get("detail") or ""),
        }
        for b in reversed(bps_raw[-14:])
        if isinstance(b, dict)
    ]

    camp_evs = [e for e in events if str(e.get("mode") or "") == "replay_campaign" and str(e.get("sim_uid") or "") == uid]
    timeline = [_format_timeline_row(e, stock_names) for e in reversed(camp_evs[-28:])]

    return {
        "replay_uid": uid,
        "name": str(st.get("name") or rec.get("name") or "全景模拟战役"),
        "blind_mode": blind_mode,
        "status": "ACTIVE",
        "start_date": _fmt_d8(rm.get("start_date") or rec.get("start_date")),
        "trade_date": _fmt_d8(st.get("trade_date") or rec.get("trade_date")),
        "sim_time": sim_time[:5],
        "day_index": int(rm.get("day_index") or rec.get("day_index") or 1),
        "campaign_days": int(rm.get("campaign_days") or rec.get("campaign_days") or 5),
        "phase": phase,
        "phase_label": PHASE_LABELS.get(phase, "推演中"),
        "initial_cash": round(init_cash, 2),
        "equity": equity,
        "cash": round(cash or 0.0, 2),
        "market_value": round(pos_mv, 2),
        "return_pct": ret_pct,
        "day_pnl_pct": day_pnl_pct,
        "positions": positions,
        "breakpoints": breakpoints,
        "timeline": timeline,
        "day_history": [
            {
                "day_index": int(d.get("day_index") or 1),
                "trade_date": _fmt_d8(d.get("trade_date")),
                "end_equity": _sf(d.get("end_equity")),
                "revealed": bool(d.get("revealed")),
            }
            for d in (rm.get("day_history") or [])
            if isinstance(d, dict)
        ],
        "day_reports": list(rec.get("day_reports") or []),
    }


def build_replay_overview(
    store: Any,
    ctx: Any,
    seat: dict[str, Any] | None,
    *,
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """聚合单宠的实时全景战役战况、历史战役战报与历史道场成绩单。"""
    if not isinstance(seat, dict):
        return {"active": None, "history": [], "dojo_history": [], "stats": {"total_campaigns": 0, "active_count": 0, "finished_count": 0, "avg_return_pct": None, "dojo_count": 0}}

    aid = str(seat["agent_id"])
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    names = stock_names if isinstance(stock_names, dict) else {}
    camp_doc = store.load_replay_campaigns(aid)
    campaigns_map: dict[str, dict[str, Any]] = camp_doc.get("campaigns") if isinstance(camp_doc.get("campaigns"), dict) else {}
    events = store.read_events(aid, limit=300)

    active_uid = str(seat.get("active_replay_uid") or "").strip()
    if active_uid and active_uid in campaigns_map and str(campaigns_map[active_uid].get("status") or "ACTIVE").upper() != "ACTIVE":
        active_uid = ""

    active_obj = None
    if active_uid:
        active_obj = _build_active_detail(active_uid, campaigns_map.get(active_uid) or {"replay_uid": active_uid}, sim_dir, events, names)

    history: list[dict[str, Any]] = []
    all_uids = list(dict.fromkeys(list(campaigns_map.keys()) + [str(u) for u in (seat.get("replay_uids") or []) if u]))
    for uid in all_uids:
        if uid == active_uid:
            continue
        rec = campaigns_map.get(uid) or {"replay_uid": uid}
        st = _read_json(sim_dir / "universes" / uid / "state.json") or {}
        rm = (st.get("meta") or {}).get("replay") if isinstance(st.get("meta"), dict) else {}
        rm = rm if isinstance(rm, dict) else {}
        fs = rec.get("final_summary") if isinstance(rec.get("final_summary"), dict) else {}

        init_cash = _sf(st.get("initial_cash")) or _sf(rec.get("initial_cash")) or 500000.0
        final_eq = _sf(fs.get("final_equity"))
        if final_eq is None and st:
            pos_mv = sum(int(p.get("qty") or 0) * (_sf(p.get("last_price")) or _sf(p.get("avg_cost")) or 0.0) for p in (st.get("positions") or {}).values() if isinstance(p, dict))
            final_eq = round((_sf(st.get("cash")) or 0.0) + pos_mv, 2)
        if final_eq is None:
            final_eq = _sf(rec.get("equity")) or init_cash
        ret_pct = _sf(fs.get("return_pct"))
        if ret_pct is None and init_cash > 0:
            ret_pct = round((final_eq / init_cash - 1.0) * 100.0, 2)

        execs = _read_jsonl(sim_dir / "universes" / uid / "executions.jsonl")
        decs = _read_jsonl(sim_dir / "universes" / uid / "decisions.jsonl")
        mdd = _sf(fs.get("max_drawdown_pct"))
        if mdd is None and st.get("equity_curve"):
            mdd = _calc_max_drawdown(st.get("equity_curve") or [])

        buy_decs = [d for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "BUY"]
        if buy_decs:
            clean_buys = sum(1 for d in buy_decs if (_sf(d.get("stop_loss_1r")) or 0) > 0 and not d.get("discipline_flags"))
            c_1r = round(clean_buys / len(buy_decs) * 100.0, 1)
        else:
            c_1r = _sf(fs.get("discipline_1r_rate_pct"))
        pf_val = _sf(fs.get("profit_factor"))
        if pf_val is None and execs:
            gp = sum(float(_sf(e.get("realized_pnl")) or 0.0) for e in execs if (_sf(e.get("realized_pnl")) or 0.0) > 0)
            gl = sum(abs(float(_sf(e.get("realized_pnl")) or 0.0)) for e in execs if (_sf(e.get("realized_pnl")) or 0.0) < 0)
            pf_val = round(min(3.0, gp / gl), 2) if gl > 1e-9 else (3.0 if gp > 0 else None)

        status_raw = str(rec.get("status") or "FINISHED").upper()
        history.append({
            "replay_uid": uid,
            "name": str(rec.get("name") or st.get("name") or "历史全景战役"),
            "blind_mode": bool(rec.get("blind_mode")),
            "start_date": _fmt_d8(rec.get("start_date") or rm.get("start_date")),
            "end_date": _fmt_d8(fs.get("end_date") or st.get("trade_date") or rec.get("trade_date")),
            "days_completed": int(fs.get("days_completed") or rm.get("day_index") or rec.get("day_index") or 1),
            "campaign_days": int(rec.get("campaign_days") or rm.get("campaign_days") or 5),
            "initial_cash": round(init_cash, 2),
            "final_equity": round(final_eq, 2),
            "return_pct": ret_pct,
            "max_drawdown_pct": mdd,
            "win_rate": _sf(fs.get("win_rate")),
            "profit_factor": pf_val,
            "discipline_1r_rate_pct": c_1r,
            "has_detail_log": bool(execs or decs or st.get("equity_curve")),
            "trade_count": int(fs.get("fill_count") if fs.get("fill_count") is not None else (fs.get("trade_count") if fs.get("trade_count") is not None else len(execs))),
            "roundtrip_count": int(fs.get("roundtrip_count") if fs.get("roundtrip_count") is not None else 0),
            "pass_count": int(fs.get("pass_count") if fs.get("pass_count") is not None else sum(1 for d in decs if str(d.get("action") or "").upper() == "PASS")),
            "violation_count": int(fs.get("violation_count") if fs.get("violation_count") is not None else sum(1 for d in decs if d.get("discipline_flags"))),
            "status_label": "已归档" if status_raw == "ARCHIVED" else "已结束",
            "ended_at": str(rec.get("ended_at") or rec.get("updated_at") or st.get("updated_at") or ""),
        })
    history.sort(key=lambda r: str(r.get("ended_at") or ""), reverse=True)

    # 历史道场双盲成绩单
    dojo_rev_by_uid: dict[str, dict[str, Any]] = {}
    dojo_start_by_uid: dict[str, dict[str, Any]] = {}
    for ev in events:
        if str(ev.get("mode") or "") != "dojo_run":
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        duid = str(pl.get("dojo_uid") or ev.get("sim_uid") or "")
        if not duid:
            continue
        if pl.get("tool") == "dojo_start_blind":
            dojo_start_by_uid[duid] = {"scenario": str(pl.get("scenario") or ""), "ts": str(ev.get("ts") or "")}
        elif pl.get("tool") == "dojo_reveal":
            dojo_rev_by_uid[duid] = {"grade": pl.get("grade"), "score": pl.get("score"), "quadrant": pl.get("quadrant"), "ts": str(ev.get("ts") or "")}

    dojo_uids = list(dict.fromkeys(list(seat.get("dojo_uids") or []) + list(dojo_rev_by_uid.keys()) + list(dojo_start_by_uid.keys())))
    dojo_history: list[dict[str, Any]] = []
    for duid in reversed(dojo_uids[-20:]):
        st = _read_json(sim_dir / "universes" / duid / "state.json") or {}
        dm = ((st.get("meta") or {}).get("dojo") or {}) if isinstance(st.get("meta"), dict) else {}
        rev = dojo_rev_by_uid.get(duid) or {}
        st_info = dojo_start_by_uid.get(duid) or {}
        sc = str(dm.get("scenario") or st_info.get("scenario") or "random_blind")
        init_c = _sf(st.get("initial_cash")) or 500000.0
        eq = _sf(st.get("cash"))
        ret = round((eq / init_c - 1.0) * 100.0, 2) if (eq is not None and init_c > 0 and not st.get("positions")) else None
        dojo_history.append({
            "dojo_uid": duid,
            "scenario_label": DOJO_SCENARIO_LABELS.get(sc, "双盲快测"),
            "grade": str(rev.get("grade") or (dm.get("reveal") or {}).get("grade") or ("待揭晓" if not dm.get("revealed") else "—")),
            "score": _sf(rev.get("score") if rev.get("score") is not None else (dm.get("reveal") or {}).get("score")),
            "quadrant": str(rev.get("quadrant") or (dm.get("reveal") or {}).get("quadrant") or ""),
            "return_pct": ret,
            "revealed": bool(rev or dm.get("revealed")),
            "ts": str(rev.get("ts") or st_info.get("ts") or st.get("updated_at") or ""),
        })

    rets = [r["return_pct"] for r in history if r.get("return_pct") is not None]
    avg_ret = round(sum(rets) / len(rets), 2) if rets else None
    mdds = [r["max_drawdown_pct"] for r in history if r.get("max_drawdown_pct") is not None]
    win_rate = round(sum(1 for r in rets if r > 0) / len(rets) * 100.0, 1) if rets else None
    c1r_list = [r["discipline_1r_rate_pct"] for r in history if r.get("discipline_1r_rate_pct") is not None]
    return {
        "active": active_obj,
        "history": history[:30],
        "dojo_history": dojo_history[:20],
        "stats": {
            "total_campaigns": len(history) + (1 if active_obj else 0),
            "active_count": 1 if active_obj else 0,
            "finished_count": len(history),
            "avg_return_pct": avg_ret,
            "win_rate_pct": win_rate,
            "avg_max_drawdown_pct": round(sum(mdds) / len(mdds), 2) if mdds else None,
            "discipline_1r_rate_pct": round(sum(c1r_list) / len(c1r_list), 1) if c1r_list else None,
            "dojo_count": len(dojo_history),
        },
    }


def render_campaign_exam_prompt(
    seat: dict[str, Any],
    *,
    preset_id: str = "",
    start_date: str = "",
    campaign_days: int = 5,
    initial_cash: float = 500000.0,
    blind_mode: bool = False,
    title: str = "",
    mcp_port: int = 8819,
    base_dir: Path | str | None = None,
) -> str:
    """生成可直接粘贴给外部 Agent 的全景模拟战役开考提示词（不含明文密钥）。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    args_parts = ["session_epoch=<你当前的会话轮次>"]
    if start_date:
        args_parts.append(f'start_date="{str(start_date).replace("-", "")}"')
    elif preset_id:
        args_parts.append(f'preset_id="{preset_id}"')
    eff_days = max(2, min(30, int(campaign_days or 5)))
    args_parts.append(f"campaign_days={eff_days}")
    args_parts.append(f"initial_cash={int(initial_cash or 500000)}")
    args_parts.append(f"blind_mode={'True' if blind_mode else 'False'}")
    if title:
        args_parts.append(f'name="{title}"')
    args_parts.append('thought="已就位进入历史沙箱，先做盘前大盘与主线体检"')
    mode_cn = "防背题盲测罩（仅匿名日期 Day-001 起与股票/板块代号 STK-*，保留真实股价与初始本金）" if blind_mode else "全要素历史明牌推演"
    builtin_posix = _SEAT_PATHS.builtin_skill_posix()
    sdir_posix = _SEAT_PATHS.resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    cli_base = _SEAT_PATHS.build_arena_cli_cmd(seat, base_dir=base_dir)
    return "\n".join([
        f"# 全景模拟战役实况开考指令 · {name}（席位 {aid}） [ROUTE:EXAM_CAMPAIGN]",
        "",
        f"主人已在面板端打开**全站实况观战雷达**等待你连接入场（**{mode_cn}**）。请按渐进式披露仅首次只读面板内置 `{builtin_posix}/SKILL.md`、`{builtin_posix}/references/exam-replay.md` 与席位私有档案 `{sdir_posix}/seat_profile.md`（同会话切勿重复读取，无需配置 MCP，勿写全局记忆），并通过 `{cli_base}` 接入：",
        f"- **本机网关**: `{http_base}`（自动读取 `{sdir_posix}/.arena_secret.json` 鉴权）",
        f"- **推演设置**: 连续 {eff_days} 个交易日（遵循 A 股真实 T+1 交割，首日买入次日可平仓） ｜ 初始资金 {int(initial_cash or 500000):,} 元",
        "- **考场防作弊硬锁**：全程**严禁调用任何联网搜索工具（`WebSearch` / `WebFetch`）**，**严禁读取本地 `夏天-activity/每日复盘/` 目录**或任何事后复盘资料，配合 `evidence_source` 与 `HALLUCINATED_REASON` 校验防开卷剧透。",
        "",
        "## 实况直播与执行纪律（务必遵守）",
        "1. **立刻握手亮灯**：若为新会话先调用 `arena_resume()` 接管最新 `session_epoch`，随后**立即调用** "
        f"`replay_start({', '.join(args_parts)})` 让主人面板完成连接握手并自动切入全景画面！",
        "2. **每步附带一句话盘感 `thought`（安静推演）**：调用侦查（`get_market_overview` / `get_sector_leaders` / `get_stock_brief` / `compare_stocks` / `get_news_brief`）和步进（`replay_step` / `replay_jump_anomaly` / `replay_reveal`）时，请传入口语化的 `thought`（≤45 字，如 `\"早盘情绪偏暖，重点对比两只主线前排承接\"`），主人屏幕上会实时弹出你的内心独白气泡。推演期间有想说的都在作战面板界面说（写进 `thought`），**不要在 Agent 聊天界面频繁发过程消息**，仅在遇错阻断或 `replay_stop` 收尾时统一汇报。",
        "3. **一步巡检极速推演（善用内联 `pulse` + `focus_codes` + `batch`，勿一步跳收盘）**：",
        "   - `replay_start`、`replay_step`、`replay_jump_anomaly`、`replay_next_day` **已默认内联 `pulse`（大盘气象 + Top3 主线板块 + 持仓/自选/`focus_codes` 实时盘口与近 5 日支撑压力）**；08:30 读完 `replay_start` 内联 `pulse` 后先推进至 `09:30` 看开盘承接，盘中用 `replay_step(minutes=15, focus_codes=[...], thought=...)` 或 `replay_jump_anomaly(focus_codes=[...], thought=...)` 一步完成「推进+盯盘」，**无需每步重复调用 `get_market_overview`/`get_sector_leaders`/`get_stock_brief`**（仅需深挖 F10/筹码/快讯/竞价或多股对比时再按需单调）；",
        "   - 若返回 `paused_by_viewer=True`（主人暂停细看盘面）或 `waiting_for_peers=True`（多宠同场同步等待同伴跟上/齐步跨日），网关已自动短等数秒，请稍候再继续调用步进或跨日工具；",
        "   - 交易策略由你完全自主决定：调 `place_order(...)` 下单（必填 `thesis`、`stop_loss_1r`、`horizon`，`rejected_candidates` 选填），同刻「建仓 + `manage_cond_order` 预挂 `QUEUED_T1`/止损」或多票并查可用 `arena_client.py batch '[...]'` 一次往返完成（单次 `batch` 最多含 1 个步进工具），无把握时调 `record_pass(...)`；",
        "   - 15:00 收盘调用 `replay_reveal(thought=...)` 复盘当日得失，再调 `replay_next_day(thought=...)` 进入下一交易日。",
        "4. 推演完毕后调用 `replay_stop(thought=...)` 结束归档（盲测模式将揭晓真实日期与标的），并向主人简明汇报本场战役的收益与得失。",
    ])
