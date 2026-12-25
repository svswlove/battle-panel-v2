# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/kline_marks.py · 多宠同图 K 线买卖点旗帜与 1R 止损虚线聚合（支持日常 live_paper 与回放因果截断，零 import tools.*）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.shared.arena_qfq import load_qfq_bars_from_track_pool, qfq_price_on_date
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_SPEC = load_sibling_module(__file__, __package__ or "", "agent_arena", "spectate")


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _hm(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return "15:00"
    if " " in s:
        s = s.split(" ")[-1]
    elif "T" in s:
        s = s.split("T")[-1]
    parts = s.split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1][:2].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1][:2]):02d}"
    return "15:00"


def _norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("6", "9", "5")):
            return f"{s}.SH"
        if s.startswith(("4", "8")):
            return f"{s}.BJ"
        return f"{s}.SZ"
    return s


def _code_matches(candidate: Any, target: str) -> bool:
    c = _norm_code(candidate)
    return bool(c and target and (c == target or c.split(".")[0] == target.split(".")[0]))


def _causal_ok(d8: str, hm: str, cut_d8: str, cut_hm: str) -> bool:
    if not cut_d8:
        return True
    if not d8:
        return False
    if d8 < cut_d8:
        return True
    if d8 > cut_d8:
        return False
    return (hm <= cut_hm) if cut_hm else True


def _collect_universe_marks_and_stop(
    *,
    sim_dir: Path,
    uid: str,
    seat: dict[str, Any],
    vis: dict[str, Any],
    events: list[dict[str, Any]],
    soul: dict[str, Any] | None,
    target_code: str,
    mode: str,
    cut_d8: str,
    cut_hm: str,
    blind_spec: dict[str, Any] | None,
    stock_names: dict[str, str],
    include_stop: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    aid = str(seat["agent_id"])
    aname = str(seat.get("name") or aid)
    c_id = vis["theme_color"]
    c_lbl = vis["theme_color_label"]
    c_var = vis["theme_color_var"]
    av_rows = list((vis.get("avatar") or {}).get("rows") or [])

    # 1. 从白盒事件提取 ORDER_SUBMIT 的 thesis / stop_loss_1r / horizon 索引
    submit_meta: list[dict[str, Any]] = []
    for ev in events:
        if str(ev.get("mode") or "live_paper") != mode:
            continue
        if mode == "replay_campaign" and str(ev.get("sim_uid") or "") != uid:
            continue
        et = str(ev.get("event_type") or "").upper()
        if et not in ("ORDER_SUBMIT", "ORDER_FILL"):
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if not _code_matches(pl.get("ts_code"), target_code):
            continue
        ed8 = _d8(ev.get("trade_date") or ev.get("ts"))
        ehm = _hm(ev.get("sim_time") or ev.get("ts"))
        if not _causal_ok(ed8, ehm, cut_d8, cut_hm):
            continue
        side = str(pl.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            ex_obj = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
            side = str(ex_obj.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            continue
        raw_th = str(pl.get("thesis") or "")
        th_clean, _ = _SPEC.translate_blind_text(raw_th, blind_spec, stock_names) if raw_th else ("", False)
        ex_obj = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
        submit_meta.append({
            "event_type": et,
            "trade_date": ed8,
            "time_hm": ehm,
            "side": side,
            "price": _sf(ex_obj.get("price") or ex_obj.get("fill_price") or pl.get("price")),
            "qty": int(ex_obj.get("qty") or pl.get("qty") or 0),
            "thesis": th_clean,
            "stop_loss_1r": _sf(pl.get("stop_loss_1r")),
            "horizon": str(pl.get("horizon") or ""),
        })

    # 2. 优先读取 sim 宇宙真实成交 executions.jsonl，关联最近一条同方向白盒论据
    exec_rows = _STORE.read_jsonl_safe(sim_dir / "universes" / uid / "executions.jsonl")
    marks: list[dict[str, Any]] = []
    matched_exec = False
    for idx, ex in enumerate(exec_rows):
        if not isinstance(ex, dict) or not _code_matches(ex.get("ts_code") or ex.get("code"), target_code):
            continue
        side = str(ex.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            continue
        ed8 = _d8(ex.get("trade_date") or ex.get("date") or ex.get("filled_at") or ex.get("ts"))
        ehm = _hm(ex.get("sim_time") or ex.get("time") or ex.get("filled_at") or ex.get("ts"))
        if not _causal_ok(ed8, ehm, cut_d8, cut_hm):
            continue
        px = _sf(ex.get("price") or ex.get("fill_price"))
        if not px or px <= 0:
            continue
        matched_exec = True
        qty = int(ex.get("qty") or ex.get("filled_qty") or 0)
        best_sub = next(
            (m for m in reversed(submit_meta) if m["event_type"] == "ORDER_SUBMIT" and m["side"] == side and (not m["trade_date"] or m["trade_date"] == ed8)),
            None,
        ) or next((m for m in reversed(submit_meta) if m["event_type"] == "ORDER_SUBMIT" and m["side"] == side), None)
        raw_note = str(ex.get("thesis") or ex.get("note") or "")
        note_clean, _ = _SPEC.translate_blind_text(raw_note, blind_spec, stock_names) if raw_note else ("", False)
        marks.append({
            "id": f"{aid}:{uid}:{idx}:{ed8}:{side}",
            "agent_id": aid,
            "name": aname,
            "theme_color": c_id,
            "theme_color_label": c_lbl,
            "css_var": c_var,
            "avatar_rows": av_rows,
            "mode": mode,
            "side": side,
            "trade_date": ed8,
            "time_hm": ehm,
            "price": round(px, 3),
            "qty": qty,
            "thesis": (best_sub["thesis"] if best_sub and best_sub["thesis"] else note_clean)[:220],
            "stop_loss_1r": best_sub["stop_loss_1r"] if best_sub else _sf(ex.get("stop_loss_1r")),
            "horizon": best_sub["horizon"] if best_sub else "",
        })

    # 若仅存在白盒事件而无独立 executions.jsonl（如轻量模拟或刚提交成交事件），优雅回退至事件标记
    if not matched_exec and submit_meta:
        sub_only = [m for m in submit_meta if m["event_type"] == "ORDER_SUBMIT" and m["price"] and m["price"] > 0]
        if not sub_only:
            sub_only = [m for m in submit_meta if m["price"] and m["price"] > 0]
        for idx, m in enumerate(sub_only):
            marks.append({
                "id": f"{aid}:{uid}:ev{idx}:{m['trade_date']}:{m['side']}",
                "agent_id": aid,
                "name": aname,
                "theme_color": c_id,
                "theme_color_label": c_lbl,
                "css_var": c_var,
                "avatar_rows": av_rows,
                "mode": mode,
                "side": m["side"],
                "trade_date": m["trade_date"],
                "time_hm": m["time_hm"],
                "price": round(float(m["price"]), 3),
                "qty": m["qty"],
                "thesis": m["thesis"][:220],
                "stop_loss_1r": m["stop_loss_1r"],
                "horizon": m["horizon"],
            })

    # 3. 当前在持仓位的 1R 止损虚线
    stop_line: dict[str, Any] | None = None
    if include_stop:
        st_doc = _STORE.read_json_safe(sim_dir / "universes" / uid / "state.json", None)
        positions = (st_doc.get("positions") or {}) if isinstance(st_doc, dict) else {}
        matched_pos = next((pos for c, pos in positions.items() if _code_matches(c, target_code) and isinstance(pos, dict) and int(pos.get("qty") or 0) > 0), None)
        if matched_pos is not None:
            initial_stop_px = _sf(matched_pos.get("stop_loss_1r"))
            stop_px = initial_stop_px
            stop_src = "position_1r" if stop_px else ""
            if not stop_px and mode == "live_paper" and isinstance(soul, dict):
                plan = next((p for p in reversed(soul.get("open_plans") or []) if isinstance(p, dict) and _code_matches(p.get("ts_code"), target_code) and _sf(p.get("stop_loss_1r"))), None)
                if plan:
                    stop_px = _sf(plan.get("stop_loss_1r"))
                    stop_src = "plan"
            if not stop_px:
                last_buy = next((m for m in reversed(marks) if m["side"] == "BUY" and _sf(m.get("stop_loss_1r"))), None)
                if last_buy:
                    stop_px = _sf(last_buy.get("stop_loss_1r"))
                    stop_src = "last_buy"
            cond_orders = (st_doc.get("cond_orders") or []) if isinstance(st_doc, dict) else []
            active_stop_co = next(
                (co for co in reversed(cond_orders) if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" and str(co.get("side") or "SELL").upper() == "SELL" and str(co.get("type") or "").lower() in ("stop_loss", "trailing_sell") and _code_matches(co.get("ts_code") or co.get("code"), target_code) and (_sf(co.get("trigger_price")) or 0) > 0),
                None,
            )
            if active_stop_co:
                stop_px = _sf(active_stop_co.get("trigger_price"))
                stop_src = "cond_order"
            if stop_px and stop_px > 0:
                cost = _sf(matched_pos.get("avg_cost") or matched_pos.get("cost_price")) or 0.0
                lp = _sf(matched_pos.get("last_price")) or cost
                stop_line = {
                    "id": f"1r:{aid}:{uid}:{target_code}",
                    "agent_id": aid,
                    "name": aname,
                    "theme_color": c_id,
                    "theme_color_label": c_lbl,
                    "css_var": c_var,
                    "avatar_rows": av_rows,
                    "stop_loss_1r": round(stop_px, 3),
                    "initial_stop_loss_1r": round(initial_stop_px, 3) if initial_stop_px else None,
                    "stop_source": stop_src,
                    "avg_cost": round(cost, 3) if cost > 0 else None,
                    "qty": int(matched_pos.get("qty") or 0),
                    "pnl_pct": round((lp / cost - 1.0) * 100.0, 2) if cost > 0 else None,
                }
    return marks, stop_line


def build_kline_marks(
    ctx: Any,
    store: Any,
    *,
    code: str,
    replay_uid: str = "",
    as_of_date: str = "",
    as_of_time: str = "",
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """返回指定股票在全部 AI 席位下的同图买卖点标记与活跃 1R 止损线（日常 live_paper 或回放战役因果截断）。"""
    target_code = _norm_code(code)
    if not target_code:
        return {"ok": True, "code": "", "mode": "live_paper", "seats": [], "marks": [], "stop_lines": []}

    seats = store.list_seats()
    if not seats:
        return {"ok": True, "code": target_code, "mode": "live_paper", "seats": [], "marks": [], "stop_lines": []}

    names = stock_names if isinstance(stock_names, dict) else _ALPHA.load_stock_names(ctx)
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    ruid = str(replay_uid or "").strip()
    cut_d8 = _d8(as_of_date)
    cut_hm = _hm(as_of_time) if str(as_of_time or "").strip() else ""

    all_marks: list[dict[str, Any]] = []
    stop_lines: list[dict[str, Any]] = []
    seat_summaries: list[dict[str, Any]] = []

    if not ruid:
        # 日常实盘模拟看盘：汇总所有席位各自独立 live_paper 账本在该标的上的买卖点与 1R 止损线
        for idx, s in enumerate(seats):
            aid = str(s["agent_id"])
            vis = _AV.resolve_seat_visuals(s, slot_idx=idx)
            evs = store.read_events(aid, limit=400)
            soul = store.load_soul_capsule(aid)
            mks, sl = _collect_universe_marks_and_stop(
                sim_dir=sim_dir, uid=str(s["sim_uid"]), seat=s, vis=vis, events=evs, soul=soul,
                target_code=target_code, mode="live_paper", cut_d8=cut_d8, cut_hm=cut_hm or "23:59",
                blind_spec=None, stock_names=names, include_stop=True,
            )
            all_marks.extend(mks)
            if sl:
                stop_lines.append(sl)
            seat_summaries.append({
                "agent_id": aid, "name": s.get("name") or aid,
                "theme_color": vis["theme_color"], "theme_color_label": vis["theme_color_label"],
                "css_var": vis["theme_color_var"], "avatar_rows": vis["avatar"]["rows"],
                "mark_count": len(mks), "has_stop_1r": sl is not None,
            })
        eff_mode = "live_paper"
    else:
        # 全景战役观战/回放：定位当前战役起始日窗口，拉齐同题参赛席位并按当前观战时钟严格因果截断防剧透
        eff_mode = "replay_campaign"
        ref_st = _STORE.read_json_safe(sim_dir / "universes" / ruid / "state.json", None) or {}
        ref_rm = ((ref_st.get("meta") or {}).get("replay") or {}) if isinstance(ref_st.get("meta"), dict) else {}
        if not cut_d8:
            cut_d8 = _d8(ref_st.get("trade_date"))
        if not cut_hm:
            cut_hm = _hm(ref_st.get("sim_time") or "15:00")
        ref_start_d8 = _d8(ref_rm.get("start_date") or ref_st.get("trade_date"))

        for idx, s in enumerate(seats):
            aid = str(s["agent_id"])
            vis = _AV.resolve_seat_visuals(s, slot_idx=idx)
            cdoc = (store.load_replay_campaigns(aid).get("campaigns") or {})
            chosen_uid = ""
            chosen_rec: dict[str, Any] = {}
            if ruid in cdoc or str(s.get("active_replay_uid") or "") == ruid or ruid in (s.get("replay_uids") or []):
                chosen_uid = ruid
                chosen_rec = cdoc.get(ruid) or {}
            elif ref_start_d8:
                # 查找同起始交易日的对手战役，实现多宠同题战役 K 线同图交火展示
                for cand_uid, rec in reversed(list(cdoc.items())):
                    if not isinstance(rec, dict):
                        continue
                    cst = _STORE.read_json_safe(sim_dir / "universes" / cand_uid / "state.json", None) or {}
                    crm = ((cst.get("meta") or {}).get("replay") or {}) if isinstance(cst.get("meta"), dict) else {}
                    c_start = _d8(rec.get("start_date") or crm.get("start_date"))
                    if c_start == ref_start_d8:
                        chosen_uid = cand_uid
                        chosen_rec = rec
                        break
            if not chosen_uid:
                continue
            evs = store.read_events(aid, limit=500)
            blind_spec = chosen_rec.get("blind_spec") if isinstance(chosen_rec.get("blind_spec"), dict) else None
            # 止损线仅在当前主观看宇宙或对手宇宙时钟未超前时展示，防止泄露对手未来建仓止损位
            peer_st = _STORE.read_json_safe(sim_dir / "universes" / chosen_uid / "state.json", None) or {}
            peer_d8 = _d8(peer_st.get("trade_date"))
            peer_hm = _hm(peer_st.get("sim_time") or "15:00")
            allow_stop = (chosen_uid == ruid) or _causal_ok(peer_d8, peer_hm, cut_d8, cut_hm)
            mks, sl = _collect_universe_marks_and_stop(
                sim_dir=sim_dir, uid=chosen_uid, seat=s, vis=vis, events=evs, soul=None,
                target_code=target_code, mode="replay_campaign", cut_d8=cut_d8, cut_hm=cut_hm,
                blind_spec=blind_spec, stock_names=names, include_stop=allow_stop,
            )
            all_marks.extend(mks)
            if sl:
                stop_lines.append(sl)
            seat_summaries.append({
                "agent_id": aid, "name": s.get("name") or aid,
                "theme_color": vis["theme_color"], "theme_color_label": vis["theme_color_label"],
                "css_var": vis["theme_color_var"], "avatar_rows": vis["avatar"]["rows"],
                "mark_count": len(mks), "has_stop_1r": sl is not None,
            })

    qfq_bars = load_qfq_bars_from_track_pool(ctx, [target_code], anchor_date=cut_d8).get(target_code) or []
    for m in all_marks:
        md8 = _d8(m.get("trade_date"))
        if (raw_p := _sf(m.get("price"))) and raw_p > 0 and qfq_bars:
            qp = qfq_price_on_date(qfq_bars, md8, raw_p, decimals=3)
            if qp is not None and abs(qp - raw_p) > 1e-6:
                m["raw_price"] = raw_p
                m["price"] = qp
        if (raw_sl := _sf(m.get("stop_loss_1r"))) and raw_sl > 0 and qfq_bars:
            qsl = qfq_price_on_date(qfq_bars, md8, raw_sl, decimals=3)
            if qsl is not None:
                m["stop_loss_1r"] = qsl

    all_marks.sort(key=lambda m: (m.get("trade_date") or "", m.get("time_hm") or "", m.get("agent_id") or ""))
    return {
        "ok": True,
        "code": target_code,
        "stock_name": _ALPHA.stock_name_of(target_code, names),
        "mode": eff_mode,
        "replay_uid": ruid,
        "as_of_date": cut_d8,
        "as_of_time": cut_hm,
        "seats": seat_summaries,
        "marks": all_marks,
        "stop_lines": stop_lines,
    }
