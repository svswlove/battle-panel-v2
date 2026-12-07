# -*- coding: utf-8 -*-
"""review 图表模板：持仓账本、板块方向、关键数与梯队名称回填。"""
from __future__ import annotations

import json
import re

from app.core.paths import READABLE_JSON
from app.shared.plugin_kit import load_sibling_module

_MD = load_sibling_module(__file__, __package__ or "", "review", "chart_md")

_rnd = _MD._rnd
_num = _MD._num
_strip_marks = _MD._strip_marks
_th = _MD._th
_sg = _MD._sg
_sg_th = _MD._sg_th
_int = _MD._int
_md_short = _MD._md_short

_A_SHARE_TS = re.compile(r"^([0236]\d{5})\.(SH|SZ|BJ)$")
_NAME_CODE_CACHE = None


def _closed_rows(doc):
    rows = []
    for c in (doc.get("closed") or []):
        if not isinstance(c, dict):
            continue
        rows.append({
            "code": str(c.get("code") or "").split(".")[0], "name": c.get("name") or "",
            "qty": _num(c.get("qty_sold") if c.get("qty_sold") is not None else c.get("qty")),
            "cost": _rnd(_num(c.get("cost_price")), 3), "close": _rnd(_num(c.get("close_price")), 3),
            "closed_at": str(c.get("closed_at") or ""),
            "realized": _rnd(_num(c.get("realized_pnl_gross")), 2),
            "note": _strip_marks(c.get("note") or ""),
        })
    return rows


def _real_book(doc):
    meta, acct = doc.get("meta") or {}, doc.get("account") or {}
    closed = _closed_rows(doc)
    done = [c for c in closed if c["realized"] is not None]
    open_rows = [p for p in (doc.get("positions") or []) if isinstance(p, dict) and (_num(p.get("qty")) or 0) > 0]
    return {
        "book": "实盘", "ledger": "data/panel/real_account.json",
        "status": meta.get("status") or "", "as_of": meta.get("updated_at") or meta.get("confirmed_at") or "",
        "is_ledger": bool(meta.get("is_ledger")), "positions_n": len(open_rows), "empty": not open_rows,
        "rows": [{"code": str(p.get("code") or "").split(".")[0], "name": p.get("name") or "",
                  "qty": _num(p.get("qty")), "cost": _rnd(_num(p.get("cost_price")), 3)} for p in open_rows],
        "closed": closed, "closed_n": len(closed),
        "realized": _rnd(sum(c["realized"] for c in done), 2) if done else None,
        "realized_n": len(done), "closed_pending_n": len(closed) - len(done),
        "realized_meta": meta.get("realized_pnl_gross_known"),
        "realized_scope": _strip_marks(meta.get("realized_scope") or ""),
        "cash": _rnd(_num(acct.get("cash")), 2), "total": _rnd(_num(acct.get("total_asset")), 2),
        "note": _strip_marks(meta.get("note") or ""),
        "source": "data/panel/real_account.json（实盘唯一账本 is_ledger=true）",
    }


def _paper_book(doc):
    pos = doc.get("positions")
    items = pos.values() if isinstance(pos, dict) else (pos or [])
    n_pos = len([p for p in items if isinstance(p, dict) and (_num(p.get("qty")) or 0) > 0])
    cash, init, realized = _rnd(_num(doc.get("cash")), 2), _rnd(_num(doc.get("initial_cash")), 2), _rnd(_num(doc.get("realized_pnl")), 2)
    stats = doc.get("stats") or {}
    return {
        "book": "纸面", "ledger": "data/panel_v2/paper/paper_account.json",
        "positions_n": n_pos, "empty": n_pos == 0, "cash": cash,
        "market_value": 0.0 if n_pos == 0 else None, "total": cash if n_pos == 0 else None,
        "initial_cash": init, "realized": realized,
        "realized_pct": _rnd(realized / init * 100, 2) if (realized is not None and init) else None,
        "trade_date": doc.get("trade_date"), "updated_at": doc.get("updated_at"),
        "win_rate": stats.get("win_rate"), "closed_trades": stats.get("closed_trades"), "wins": stats.get("wins"),
        "source": "data/panel_v2/paper/paper_account.json（纸面账本；与实盘互不校验、互不比较）",
    }


def _qmt_degraded(doc):
    if not isinstance(doc, dict) or (status := doc.get("status") or "") == "CONNECTED":
        return None
    return {
        "status": status or "UNKNOWN", "last_synced_at": doc.get("last_synced_at"),
        "note": _strip_marks((doc.get("meta") or {}).get("note") or ""),
        "caliber": ("QMT 柜台缓存（data/panel/real_positions.json，is_ledger=false）只作连接提示，不进任何读数："
                    "888880.SH 新标准券是质押券，不计入市值/总资产"),
    }


def _sector_direction(doc, date8):
    if not isinstance(doc, dict):
        return None
    by_key = {c.get("key"): c for c in (doc.get("cells") or []) if isinstance(c, dict) and c.get("key")}

    def blk(key, title):
        c = by_key.get(key)
        if not c:
            return None
        chips = [{"name": x.get("name"), "metric": x.get("metric"), "state": x.get("state")}
                 for x in (c.get("chips") or [])[:3]]
        return {"key": key, "title": c.get("title") or title, "n": c.get("n_matched"),
                "chips": chips, "empty": not chips, "basis": _strip_marks(c.get("basis") or ""),
                "action": _strip_marks(c.get("action") or ""), "action_status": c.get("action_status")}

    blocks = [b for b in (blk("strong_resonance", "趋势确认·强共振"), blk("resonance_outflow", "风险最高·共振流出"),
                          blk("limitup_concentration", "情绪焦点·涨停集中"), blk("persistent_inflow", "重点配置·持续吸金")) if b]
    if not blocks:
        return None
    lu = by_key.get("limitup_concentration") or {}
    by = {b["key"]: b for b in blocks}
    if (lu_b := by.get("limitup_concentration")) is not None:
        lu_b.update({
            "n": lu.get("total_limitup"), "hhi": lu.get("hhi"), "hhi_ma5": lu.get("hhi_ma5"),
            "top3_sum": lu.get("top3_sum"),
            "top3_share": _rnd((lu.get("top3_share") or 0) * 100, 1) if lu.get("top3_share") is not None else None,
            "first_board_ratio": _rnd((lu.get("first_board_ratio") or 0) * 100, 1) if lu.get("first_board_ratio") is not None else None,
            "max_height": lu.get("max_height"), "coverage": lu.get("coverage"),
        })
    parts = []
    if (sr := by.get("strong_resonance")) and sr["chips"]:
        c0 = sr["chips"][0]
        parts.append(f"强共振 {sr['n']} 个（{c0['name']}{(' ' + c0['metric']) if c0.get('metric') else ''}）")
    if (ro := by.get("resonance_outflow")) and ro["chips"]:
        parts.append(f"共振流出 {ro['n']} 个（{ro['chips'][0]['name']} {ro['chips'][0]['metric']} 最弱）")
    if lu_b and lu_b.get("hhi") is not None:
        parts.append(f"涨停 {lu_b['n']} 家、前三 {lu_b.get('top3_sum')} 家占 {lu_b.get('top3_share')}%，HHI {lu_b['hhi']:.4f}")
    if (pi := by.get("persistent_inflow")) and pi["chips"]:
        parts.append(f"持续吸金 {pi['n']} 个（{pi['chips'][0]['name']} {pi['chips'][0]['metric']}）")
    return {"date": (doc.get("meta") or {}).get("target_date"), "blocks": blocks, "line": "｜".join(parts),
            "source": f"data/panel/review_six_cells_{date8}.json（六格产物 chips/basis/action 原样搬运，不重算；换手残差 §8.6 仅以文字出现在各格动作里，无独立数值字段）"}


def _key_nums(amv, turnover, sentiment, gate, breadth):
    out = []
    if amv and not amv.get("miss") and amv.get("amv") is not None:
        out.append({"k": "AMV", "v": f"{_th(amv.get('amv'), 0)} 亿",
                    "d": f"距 MA10 {_sg(amv.get('gap_pct'), 2, '%')} · {amv.get('state') or '—'}"})
    if turnover and not turnover.get("miss") and turnover.get("total") is not None:
        out.append({"k": "两市成交", "v": f"{_th((turnover.get('total') or 0) / 1e8, 0)} 亿",
                    "d": f"{_sg(turnover.get('delta_pct'), 1, '%')} vs {_md_short(turnover.get('prev_date'))}"})
    if sentiment and sentiment.get("day"):
        d, p, ex = sentiment["day"], (sentiment.get("prev") or {}), (sentiment.get("extra") or {})
        if d.get("zt") is not None or d.get("dt") is not None:
            out.append({"k": "涨停 / 跌停", "v": f"{_int(d.get('zt'))} / {_int(d.get('dt'))}",
                        "d": f"昨 {_int(p.get('zt'))} / {_int(p.get('dt'))}"})
        if ex.get("premium_today") is not None:
            out.append({"k": "首板溢价", "v": _sg(ex.get("premium_today"), 2, "%"),
                        "d": f"昨 {_sg(ex.get('premium_prev'), 2, '%')}"})
    if gate and gate.get("pct") is not None:
        out.append({"k": "仓位闸门", "v": f"{int(gate.get('pct'))}%",
                    "d": f"上限 {_th(gate.get('amount'), 0)} 元" if gate.get("amount") is not None else "—"})
    mk = (breadth or {}).get("market") or {}
    if mk.get("ratio_pct") is not None:
        pp = _rnd(mk["ratio_pct"] - mk["prev_ratio_pct"], 2) if mk.get("prev_ratio_pct") is not None else None
        out.append({"k": "多头家数", "v": f"{mk.get('ratio_pct')}%", "d": f"{_sg(pp, 2, 'pp')} vs 昨" if pp is not None else "—"})
    return out[:6]


def _chart_lines(amv, turnover, sentiment, idx_rows, sector, positions):
    lines = {}
    if amv and not amv.get("miss") and amv.get("state"):
        lines["amv"] = (f"AMV {_th(amv.get('amv'), 0)} 亿环比 {_sg(amv.get('pct'), 2, '%')}，"
                        f"站在 MA10 上方 {_sg(amv.get('gap_pct'), 2, '%')}——{amv.get('state')}档"
                        + (f"第 {amv.get('switch_days')} 天" if amv.get("switch_days") else ""))
    if (idx := [r for r in (idx_rows or []) if r.get("pct") is not None]):
        up, dn, worst = [r for r in idx if r["pct"] > 0], [r for r in idx if r["pct"] < 0], min(idx, key=lambda r: r["pct"])
        head = f"{len(idx)} 个指数全跌" if not up else f"{len(idx)} 个指数 {len(dn)} 跌 {len(up)} 涨"
        lines["index"] = f"{head}，{worst.get('name')} {_sg(worst.get('pct'), 2, '%')} 最弱"
    if sentiment and sentiment.get("day"):
        d, p, ex = sentiment["day"], (sentiment.get("prev") or {}), (sentiment.get("extra") or {})
        seg = [f"涨停 {_int(p.get('zt'))}→{_int(d.get('zt'))}", f"跌停 {_int(p.get('dt'))}→{_int(d.get('dt'))}"]
        if ex.get("premium_prev") is not None and ex.get("premium_today") is not None:
            seg.append(f"首板溢价 {_sg(ex.get('premium_prev'), 2, '%')}→{_sg(ex.get('premium_today'), 2, '%')}")
        lines["sentiment"] = f"{'、'.join(seg)}——阶段「{sentiment.get('stage') or '未判定'}」"
    if turnover and not turnover.get("miss") and turnover.get("delta_pct") is not None:
        word = "放量" if turnover["delta_pct"] > 0 else ("缩量" if turnover["delta_pct"] < 0 else "持平")
        lines["turnover"] = f"两市成交 {_th((turnover.get('total') or 0) / 1e8, 0)} 亿，{word} {_sg(turnover.get('delta_pct'), 1, '%')}"
    sec = sector or {}
    if (direction := sec.get("direction")) and direction.get("line"):
        lines["sector"] = direction["line"]
    if (top := sec.get("top") or []) and top[0].get("pct") is not None:
        bot = sec.get("bottom") or []
        lines["sector_pct"] = f"领涨 {top[0].get('name')} {_sg(top[0].get('pct'), 2, '%')}，领跌 {bot[0].get('name') if bot else '—'} {_sg(bot[0].get('pct') if bot else None, 2, '%')}"
    if (add := sec.get("add") or []) and add[0].get("wd_pp") is not None:
        cut = sec.get("cut") or []
        lines["sector_wd"] = (f"权重Δ(N=5) 最大 {add[0].get('name')} {_sg(add[0].get('wd_pp'), 3, 'pp')}，"
                              f"最小 {cut[0].get('name') if cut else '—'} {_sg(cut[0].get('wd_pp') if cut else None, 3, 'pp')}"
                              "——AMV 份额迁移（活跃度相对变化，非资金）")
    if (amv_top := sec.get("amv_top") or []) and amv_top[0].get("amv_pct") is not None:
        amv_bot = sec.get("amv_bottom") or []
        lines["sector_amv"] = (f"AMV 环比最高 {amv_top[0].get('name')} {_sg(amv_top[0].get('amv_pct'), 2, '%')}，"
                               f"最低 {amv_bot[0].get('name') if amv_bot else '—'} "
                               f"{_sg(amv_bot[0].get('amv_pct') if amv_bot else None, 2, '%')}（价格×换手合成量，非资金）")
    real, paper = (positions or {}).get("real"), (positions or {}).get("paper")
    if real or paper:
        seg = []
        if real:
            seg.append("实盘" + ("空仓" if real.get("empty") else f"持仓 {real.get('positions_n')} 只")
                       + (f"、已实现 {_sg_th(real.get('realized'))}" if real.get("realized") is not None else ""))
        if paper:
            seg.append("纸面" + ("空仓" if paper.get("empty") else f"持仓 {paper.get('positions_n')} 只")
                       + (f"、现金 {_th(paper.get('cash'), 2)}" if paper.get("cash") is not None else "")
                       + (f"、已实现 {_sg_th(paper.get('realized'))}" if paper.get("realized") is not None else ""))
        lines["books"] = "；".join(seg)
    return lines


def _name_code_map():
    global _NAME_CODE_CACHE
    if _NAME_CODE_CACHE is not None:
        return _NAME_CODE_CACHE
    out = {}
    try:
        path = READABLE_JSON.get("stock_names")
        if path is not None and path.is_file():
            with open(path, encoding="utf-8") as f:
                raw = json.load(f).get("names") or {}
            seen = {}
            for code6, nm in raw.items():
                code6, nm = str(code6 or "").strip(), str(nm or "").replace(" ", "").strip()
                if len(code6) != 6 or not code6.isdigit() or not nm:
                    continue
                ts = code6 + (".BJ" if (code6[:3] == "920" or code6[0] in "48") else {"6": ".SH", "5": ".SH", "9": ".SH"}.get(code6[0], ".SZ"))
                prev = seen.get(nm)
                seen[nm] = None if (prev is not None and prev != ts) else ts
            out = {k: v for k, v in seen.items() if v}
    except Exception:  # noqa: BLE001
        out = {}
    _NAME_CODE_CACHE = out
    return out


def _code_of_stock(name):
    nm = str(name or "").replace(" ", "").strip()
    code = _name_code_map().get(nm) or "" if nm else ""
    return code if (code and _A_SHARE_TS.match(code)) else ""


def backfill_ladder_codes(payload):
    try:
        lad = payload.get("ladder") or {}
        for b in lad.get("boards") or []:
            if isinstance(b, dict) and "leader_code" not in b:
                b["leader_code"] = _code_of_stock(b.get("leader"))
        ch = lad.get("chain") or {}
        if (mems := ch.get("members") or []) and "member_codes" not in ch:
            ch["member_codes"] = [_code_of_stock(m) for m in mems]
    except Exception:  # noqa: BLE001
        pass
    return payload
