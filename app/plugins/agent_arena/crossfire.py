# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/crossfire.py · 多宠同票交火警报引擎（反手对狙 / 弃子打脸 / 同票抱团 / 草丛撞车，零 import tools.*）。"""
from __future__ import annotations

import datetime as _dt
from typing import Any

from app.shared.plugin_kit import load_sibling_module

_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_SPEC = load_sibling_module(__file__, __package__ or "", "agent_arena", "spectate")
_STYLE = load_sibling_module(__file__, __package__ or "", "agent_arena", "sentinel_style")

CROSSFIRE_CATEGORIES: dict[str, tuple[str, str]] = {
    "head_on": ("⚔️", "反手对狙 · 物理接盘"),
    "reject_slap": ("🎯", "弃子打脸 · 审美分歧"),
    "co_hold": ("🤝", "同票抱团 · 防线错位"),
    "sentinel_clash": ("🌿", "草丛撞车 · 哨兵同频"),
}


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if (len(s) == 8 and s.isdigit()) else ""


def _fmt_d8(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if (len(d8) == 8 and d8.isdigit()) else str(d8 or "")


def _day_gap(d1: str, d2: str) -> int:
    if not d1 or not d2:
        return 999
    try:
        a = _dt.date(int(d1[:4]), int(d1[4:6]), int(d1[6:8]))
        b = _dt.date(int(d2[:4]), int(d2[4:6]), int(d2[6:8]))
        return abs((a - b).days)
    except ValueError:
        return 999


def _clean_reason(text: Any, blind_spec: dict[str, Any] | None, stock_names: dict[str, str]) -> str:
    tr, _ = _SPEC.translate_blind_text(text, blind_spec, stock_names)
    return (tr or "").strip()[:110]


def detect_crossfire_alerts(
    ctx: Any,
    seat_bundles: list[dict[str, Any]],
    *,
    scope: str = "live",
    stock_names: dict[str, str] | None = None,
    ref_end_date: str = "",
) -> dict[str, Any]:
    """扫描多席位交易事件、持仓与哨兵规则，生成四类同票交火警报与行情裁判结果。

    seat_bundles 每项结构：
      {
        "agent_id": str,
        "name": str,
        "events": list[dict],          # 已过滤至目标 scope/战役的 events
        "positions": list[dict],       # 当前持仓（实盘或对应战役）
        "wake_rules": list[dict],      # 当前唤醒哨兵（实盘有效）
        "blind_spec": dict | None,     # 盲测战役同声传译表
      }
    """
    names = stock_names if isinstance(stock_names, dict) else _ALPHA.load_stock_names(ctx)
    empty_sum = {"total": 0, "head_on": 0, "reject_slap": 0, "co_hold": 0, "sentinel_clash": 0}
    if len(seat_bundles) < 2:
        return {"summary": empty_sum, "items": []}

    buys: list[dict[str, Any]] = []
    sells: list[dict[str, Any]] = []
    rejects: list[dict[str, Any]] = []
    fills: dict[tuple[str, str, str, str], float] = {}
    code_dates: list[tuple[str, str]] = []
    end_d8 = _d8(ref_end_date)

    for b in seat_bundles:
        aid, aname = str(b["agent_id"]), str(b["name"])
        bspec = b.get("blind_spec") if isinstance(b.get("blind_spec"), dict) else None
        for ev in (b.get("events") or []):
            et = str(ev.get("event_type") or "")
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            td = _d8(ev.get("trade_date"))
            if et == "ORDER_FILL":
                ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
                px = _sf(ex.get("price") or ex.get("fill_price"))
                code = str(pl.get("ts_code") or ex.get("ts_code") or "").upper()
                side = str(pl.get("side") or ex.get("side") or "").upper()
                if code and px and px > 0 and side in ("BUY", "SELL"):
                    fills[(aid, code, td, side)] = px

        for ev in (b.get("events") or []):
            et = str(ev.get("event_type") or "")
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if pl.get("kind") in ("cond_order_add", "cond_order_cancel"):
                continue
            td = _d8(ev.get("trade_date"))
            tm = str(ev.get("sim_time") or "")[:5]
            ts_str = str(ev.get("ts") or "")
            code = str(pl.get("ts_code") or "").upper()
            if et == "ORDER_SUBMIT" and code:
                side = str(pl.get("side") or "").upper()
                px = fills.get((aid, code, td, side)) or _sf(pl.get("price"))
                rec = {
                    "agent_id": aid, "agent_name": aname, "ts_code": code,
                    "trade_date": td, "sim_time": tm, "ts": ts_str,
                    "price": px, "stop_loss_1r": _sf(pl.get("stop_loss_1r")),
                    "thesis": _clean_reason(pl.get("thesis") or "按计划执行", bspec, names),
                }
                if td:
                    code_dates.append((code, td))
                    if end_d8:
                        code_dates.append((code, end_d8))
                if side == "BUY":
                    buys.append(rec)
                    for r in (pl.get("rejected_candidates") or []):
                        if isinstance(r, dict) and r.get("ts_code"):
                            rc = str(r["ts_code"]).upper()
                            if td:
                                code_dates.append((rc, td))
                                if end_d8:
                                    code_dates.append((rc, end_d8))
                            rejects.append({
                                "agent_id": aid, "agent_name": aname, "ts_code": rc,
                                "trade_date": td, "sim_time": tm, "ts": ts_str,
                                "reason": _clean_reason(r.get("reason") or "性价比不及首选标的", bspec, names),
                            })
                elif side == "SELL":
                    sells.append(rec)
            elif et == "CANDIDATE_REJECT" and code:
                if td:
                    code_dates.append((code, td))
                    if end_d8:
                        code_dates.append((code, end_d8))
                rejects.append({
                    "agent_id": aid, "agent_name": aname, "ts_code": code,
                    "trade_date": td, "sim_time": tm, "ts": ts_str,
                    "reason": _clean_reason(pl.get("reason") or "主动放弃出手", bspec, names),
                })

    base_map, latest_map = _ALPHA._resolve_prices(ctx, code_dates) if code_dates else ({}, {})

    def _post_ret(code: str, td: str, ref_px: float | None = None) -> float | None:
        bpx = ref_px if (ref_px is not None and ref_px > 0) else base_map.get((code, td))
        epx = base_map.get((code, end_d8)) if (end_d8 and (code, end_d8) in base_map) else latest_map.get(code)
        if bpx and bpx > 0 and epx and epx > 0:
            return round((epx / bpx - 1.0) * 100.0, 2)
        return None

    alerts: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    # 1) 反手对狙（物理接盘）：近 2 个自然日内一买一卖同一只票
    for b in buys:
        for s in sells:
            if b["agent_id"] == s["agent_id"] or b["ts_code"] != s["ts_code"]:
                continue
            if _day_gap(b["trade_date"], s["trade_date"]) > 2:
                continue
            anchor_d = max(b["trade_date"], s["trade_date"])
            dedup = f"head_on|{b['ts_code']}|{anchor_d}|{b['agent_id']}|{s['agent_id']}"
            if dedup in seen_keys:
                continue
            seen_keys.add(dedup)
            sname = _ALPHA.stock_name_of(b["ts_code"], names)
            ret = _post_ret(b["ts_code"], anchor_d, b["price"] or s["price"])
            if ret is not None and ret >= 0.35:
                verdict = f"对狙后上涨 {ret:+.2f}%：买方「{b['agent_name']}」接盘吃肉，卖方「{s['agent_name']}」卖飞下车"
                tone, badge = "up", f"买方胜 ({ret:+.2f}%)"
            elif ret is not None and ret <= -0.35:
                verdict = f"对狙后回落 {ret:+.2f}%：卖方「{s['agent_name']}」精准逃顶，买方「{b['agent_name']}」高位接飞刀"
                tone, badge = "down", f"卖方胜 ({ret:+.2f}%)"
            else:
                verdict = "多空当面换手交锋，后续涨跌尚未拉开差距"
                tone, badge = "warn", "胜负未分"
            icon, cat_lbl = CROSSFIRE_CATEGORIES["head_on"]
            alerts.append({
                "id": dedup, "category": "head_on", "icon": icon, "category_label": cat_lbl,
                "trade_date": _fmt_d8(anchor_d), "sort_key": f"{anchor_d}_{b['sim_time'] or '15:00'}_4",
                "ts_code": b["ts_code"], "stock_name": sname,
                "tone": tone, "verdict_badge": badge, "verdict": verdict, "post_ret_pct": ret,
                "sides": [
                    {"role": "买入接棒", "role_tone": "up", "agent_id": b["agent_id"], "agent_name": b["agent_name"], "price": b["price"], "reason": b["thesis"]},
                    {"role": "卖出砸盘", "role_tone": "down", "agent_id": s["agent_id"], "agent_name": s["agent_name"], "price": s["price"], "reason": s["thesis"]},
                ],
            })

    # 2) 弃子打脸：A 淘汰某票，B 在近 3 个自然日内买入该票
    for b in buys:
        for r in rejects:
            if b["agent_id"] == r["agent_id"] or b["ts_code"] != r["ts_code"]:
                continue
            if _day_gap(b["trade_date"], r["trade_date"]) > 3:
                continue
            anchor_d = max(b["trade_date"], r["trade_date"])
            dedup = f"reject_slap|{b['ts_code']}|{anchor_d}|{b['agent_id']}|{r['agent_id']}"
            if dedup in seen_keys:
                continue
            seen_keys.add(dedup)
            sname = _ALPHA.stock_name_of(b["ts_code"], names)
            ret = _post_ret(b["ts_code"], b["trade_date"] or anchor_d, b["price"])
            if ret is not None and ret >= 0.5:
                verdict = f"「{b['agent_name']}」捡起弃子后涨 {ret:+.2f}%，反向打脸「{r['agent_name']}」的淘汰判断"
                tone, badge = "up", f"买方打脸 ({ret:+.2f}%)"
            elif ret is not None and ret <= -0.5:
                verdict = f"「{r['agent_name']}」果断弃选成功避雷，「{b['agent_name']}」强上后跌 {ret:+.2f}%"
                tone, badge = "down", f"淘汰避雷 ({ret:+.2f}%)"
            else:
                verdict = "两宠选股审美正面分歧，静待市场给出终局裁判"
                tone, badge = "warn", "审美博弈"
            icon, cat_lbl = CROSSFIRE_CATEGORIES["reject_slap"]
            alerts.append({
                "id": dedup, "category": "reject_slap", "icon": icon, "category_label": cat_lbl,
                "trade_date": _fmt_d8(anchor_d), "sort_key": f"{anchor_d}_{b['sim_time'] or '15:00'}_3",
                "ts_code": b["ts_code"], "stock_name": sname,
                "tone": tone, "verdict_badge": badge, "verdict": verdict, "post_ret_pct": ret,
                "sides": [
                    {"role": "重拳买入", "role_tone": "up", "agent_id": b["agent_id"], "agent_name": b["agent_name"], "price": b["price"], "reason": b["thesis"]},
                    {"role": "盖章淘汰", "role_tone": "warn", "agent_id": r["agent_id"], "agent_name": r["agent_name"], "price": None, "reason": r["reason"]},
                ],
            })

    # 3) 同票抱团（当前共持同一只票，或同日同买同一只票）
    holders_by_code: dict[str, list[dict[str, Any]]] = {}
    for b in seat_bundles:
        for pos in (b.get("positions") or []):
            code = str(pos.get("ts_code") or "").upper()
            if code and int(pos.get("qty") or 0) > 0:
                holders_by_code.setdefault(code, []).append({
                    "agent_id": str(b["agent_id"]), "agent_name": str(b["name"]),
                    "avg_cost": _sf(pos.get("avg_cost")), "pnl_pct": _sf(pos.get("pnl_pct")),
                    "stop_loss_1r": _sf(pos.get("stop_loss_1r")),
                })
    for code, holders in holders_by_code.items():
        if len(holders) < 2:
            continue
        aids = sorted({h["agent_id"] for h in holders})
        if len(aids) < 2:
            continue
        dedup = f"co_hold|{code}|{'_'.join(aids)}"
        seen_keys.add(dedup)
        sname = _ALPHA.stock_name_of(code, names)
        stops = sorted((h["stop_loss_1r"], h["agent_name"]) for h in holders if h.get("stop_loss_1r"))
        if len(stops) >= 2 and stops[0][0] and stops[0][0] > 0:
            spread_pct = round((stops[-1][0] / stops[0][0] - 1.0) * 100.0, 2)
            verdict = f"{len(holders)} 宠同车共持，1R 止损防线相差 {spread_pct:.2f}%（「{stops[-1][1]}」防线更高先撤退，「{stops[0][1]}」防线更宽扛震荡）"
            badge = f"防线错位 {spread_pct:.1f}%"
        else:
            verdict = f"{len(holders)} 只宠物英雄所见略同同时持仓，注意拥挤踩踏风险"
            badge = f"{len(holders)}宠共持"
        icon, cat_lbl = CROSSFIRE_CATEGORIES["co_hold"]
        alerts.append({
            "id": dedup, "category": "co_hold", "icon": icon, "category_label": cat_lbl,
            "trade_date": "当前持仓", "sort_key": f"99999999_2_{code}",
            "ts_code": code, "stock_name": sname,
            "tone": "accent", "verdict_badge": badge, "verdict": verdict, "post_ret_pct": None,
            "sides": [
                {
                    "role": "同车持仓", "role_tone": "accent",
                    "agent_id": h["agent_id"], "agent_name": h["agent_name"],
                    "price": h["avg_cost"],
                    "reason": f"成本 {h['avg_cost'] or '—'} · 浮盈 {h['pnl_pct']:+.2f}%" + (f" · 1R止损 {h['stop_loss_1r']}" if h.get("stop_loss_1r") else "") if h.get("pnl_pct") is not None else f"1R止损 {h.get('stop_loss_1r') or '未设'}",
                }
                for h in holders
            ],
        })

    # 4) 草丛撞车（实盘哨兵蹲守同一标的或板块）
    if scope == "live":
        stalkers: dict[str, list[dict[str, Any]]] = {}
        for b in seat_bundles:
            for r in (b.get("wake_rules") or []):
                if not isinstance(r, dict) or r.get("enabled") is False:
                    continue
                rt = str(r.get("type") or r.get("rule_type") or "")
                if rt == "schedule_time":
                    continue
                tgt = str(r.get("ts_code") or r.get("sector") or "").strip()
                if not tgt:
                    continue
                key = tgt.upper()
                stalkers.setdefault(key, []).append({
                    "agent_id": str(b["agent_id"]), "agent_name": str(b["name"]),
                    "target": tgt, "is_code": bool(r.get("ts_code")),
                    "rule_label": _STYLE.RULE_TYPE_CN.get(rt, "盘中哨兵"),
                    "note": str(r.get("note") or r.get("reason") or ""),
                })
        for key, group in stalkers.items():
            uniq_agents = {g["agent_id"]: g for g in group}
            if len(uniq_agents) < 2:
                continue
            rows = list(uniq_agents.values())
            is_code = rows[0]["is_code"]
            ts_c = key if is_code else ""
            t_name = _ALPHA.stock_name_of(ts_c, names) if is_code else rows[0]["target"]
            icon, cat_lbl = CROSSFIRE_CATEGORIES["sentinel_clash"]
            alerts.append({
                "id": f"sentinel_clash|{key}", "category": "sentinel_clash", "icon": icon, "category_label": cat_lbl,
                "trade_date": "盘中待命", "sort_key": f"99999998_1_{key}",
                "ts_code": ts_c, "stock_name": t_name,
                "tone": "warn", "verdict_badge": f"{len(rows)}宠同蹲",
                "verdict": f"{len(rows)} 只宠物的哨兵同时锁定「{t_name}」，异动触发瞬间将上演同屏抢跑",
                "post_ret_pct": None,
                "sides": [
                    {
                        "role": g["rule_label"], "role_tone": "warn",
                        "agent_id": g["agent_id"], "agent_name": g["agent_name"],
                        "price": None, "reason": g["note"] or f"蹲守 {t_name} 异动破壁",
                    }
                    for g in rows
                ],
            })

    alerts.sort(key=lambda x: str(x.get("sort_key") or ""), reverse=True)
    summary = {
        "total": len(alerts),
        "head_on": sum(1 for a in alerts if a["category"] == "head_on"),
        "reject_slap": sum(1 for a in alerts if a["category"] == "reject_slap"),
        "co_hold": sum(1 for a in alerts if a["category"] == "co_hold"),
        "sentinel_clash": sum(1 for a in alerts if a["category"] == "sentinel_clash"),
    }
    return {"summary": summary, "items": alerts[:30]}
