# -*- coding: utf-8 -*-
"""复盘六格 · 数据产物生成器（只读源数据，严格校验目标日，落 review_six_cells_{YYYYMMDD}.json + _latest.json）。"""
from __future__ import annotations

import argparse, json, os, re, sqlite3, sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
WS = ROOT.parent.parent
PANEL_DIR, DB_DIR = WS / "data" / "panel", WS / "data"
POOL_DIR = WS / "夏天-activity" / "工具" / "xiaoshi_cache"
THS_DB, AMV_DB, TRACK_DB, INDEX_DB = (DB_DIR / n for n in ("ths_board.db", "amv_board.db", "track_pool.db", "ths_index.db"))
SCHEMA_VERSION = "1.0.0"
TOP_N, PCT_COLD_MAX, PCT_LEV_MIN, D1_LEV_MIN, HHI_MA_N = 5, 1.0, 1.0, 0.02, 5
VERDICT_SLOTS = ("temperature", "cell_1", "cell_2", "cell_3", "cell_4", "cell_5", "cell_6")
CRITERIA = {
    "persistent_inflow": "d1>0 且 d5>0 且 state=多；按 d5 降序前 5",
    "cold_divergence": "d5>0 且 d1>0 且 pct<1% 且 当日涨停家数=0，排除已进持续吸金；按 d5 降序前 5",
    "strong_resonance": "d1>0 且 pct>0 且 涨停家数>0；state=多 优先，再按 d1 降序前 5",
    "resonance_outflow": "d1<0 且 pct<0；按 d1 升序（最负在前）前 5",
    "leverage_divergence": "pct≥1% 且 d1<0 且 |d1|≥0.02pp；按 pct 降序前 5；无合格标的显示「今日无」",
}
CARD_META = {
    "persistent_inflow": {"no": "01", "title": "重点配置 · 持续吸金", "short": "持续吸金", "chip": "d5"},
    "cold_divergence": {"no": "02", "title": "潜伏观察 · 冷门流入", "short": "冷门流入", "chip": "d5"},
    "strong_resonance": {"no": "03", "title": "趋势确认 · 强共振", "short": "强共振", "chip": "limitup"},
    "resonance_outflow": {"no": "04", "title": "风险最高 · 共振流出", "short": "共振流出", "chip": "d1"},
    "leverage_divergence": {"no": "05", "title": "分歧提示 · 杠杆背离", "short": "杠杆背离", "chip": "pct"},
    "limitup_concentration": {"no": "06", "title": "情绪焦点 · 涨停集中", "short": "涨停集中", "chip": "n"},
}

def _read_json(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def _norm_date(raw: Optional[str]) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        raise SystemExit(f"日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

def _date8(date: str) -> str:
    return date.replace("-", "")

def _ro_connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con

def _ro_rows(path: Path, sql: str, params: Tuple[Any, ...] = ()) -> List[sqlite3.Row]:
    _require(path.is_file(), f"缺源：{path}")
    con = _ro_connect(path)
    try:
        return list(con.execute(sql, params))
    finally:
        con.close()

def _round(v: Optional[float], n: int) -> Optional[float]:
    return None if v is None else round(float(v), n)

def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(WS.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()

def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit("[review_six] " + msg)

def _must_json(path: Path, hint: str = "") -> Dict[str, Any]:
    _require(path.is_file(), f"缺源：{path}{hint}")
    return _read_json(path)

def _load_panel_json(filename: str, date_key: str, date: str, optional: bool = False) -> Dict[str, Any]:
    path = PANEL_DIR / filename
    if not path.is_file():
        if optional:
            return {"_skip": f"缺源：{path}"}
        _require(False, f"缺源：{path}")
    doc = _read_json(path)
    if _norm_date(doc.get(date_key)) != date:
        msg = f"{filename} {date_key}={doc.get(date_key)} ≠ 目标日 {date}"
        if optional:
            return {"_skip": msg}
        _require(False, msg)
    return doc

def load_sector_temp(date: str) -> Dict[str, Any]:
    doc = _must_json(PANEL_DIR / "sector_temp_latest.json")
    _require(doc.get("date") == date, f"sector_temp_latest.json 日期={doc.get('date')} ≠ 目标日 {date}（拒绝用旧值顶替）")
    l2 = [b for b in doc.get("boards") or [] if b.get("level") == "L2"]
    _require(len(l2) > 0, "sector_temp_latest.json 没有 L2 板块")
    for b in l2:
        _require(b.get("date") == date, f"sector_temp 板块 {b.get('name')} 日期={b.get('date')} ≠ 目标日 {date}")
    return doc

def load_sector_daily(date: str) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    dates = [r[0] for r in _ro_rows(AMV_DB, "select distinct date from sector_daily order by date")]
    _require(date in dates, f"sector_daily 没有 {date} 的行（源日期未到位）")
    rows = _ro_rows(AMV_DB, "select code,name,share,d1,d5,amv from sector_daily where date=? and level='L2'", (date,))
    _require(len(rows) > 0, f"sector_daily 在 {date} 没有 L2 行")
    return {r["code"]: dict(r) for r in rows}, dates

def load_ladder(date: str) -> Dict[str, Any]:
    path = PANEL_DIR / f"sector_ladder_{_date8(date)}.json"
    doc = _must_json(path, "（当日涨停梯度未生成）")
    _require(_norm_date(doc.get("trade_date")) == date, f"{path.name} trade_date={doc.get('trade_date')} ≠ 目标日 {date}")
    return doc

def load_limitup_pool(date: str) -> Dict[str, Any]:
    path = POOL_DIR / f"hithink_{_date8(date)}_limitup.json"
    doc = _must_json(path, "（涨停池，第 6 格的分母与逐股名单）")
    data = (doc.get("data") or {}).get("data") or {}
    items = data.get("item") or []
    total = int((data.get("pagination") or {}).get("total") or len(items))
    _require(len(items) == total, f"{path.name} 池内 {len(items)} 家 ≠ total {total}")
    _require(_date8(date) == str(doc.get("date") or ""), f"{path.name} date={doc.get('date')} ≠ 目标日 {date}")
    return {"path": path, "items": items, "total": total}

def load_regime(date: str, optional: bool = False) -> Dict[str, Any]:
    return _load_panel_json("amv_regime_latest.json", "date", date, optional)

def load_position_cap(date: str, optional: bool = False) -> Dict[str, Any]:
    return _load_panel_json("position_cap_latest.json", "trade_date", date, optional)

def load_breadth(date: str, optional: bool = False) -> Dict[str, Any]:
    return _load_panel_json("amv_breadth_latest.json", "date", date, optional)

def load_sentiment(date: str) -> Dict[str, Any]:
    rows = _ro_rows(TRACK_DB, "select * from sentiment where trade_date=? and ts='close'", (_date8(date),))
    _require(bool(rows), f"track_pool.db::sentiment 没有 {_date8(date)} close 行")
    return dict(rows[0])

def load_turnover(date: str) -> Dict[str, Any]:
    if not INDEX_DB.is_file():
        return {"miss": f"缺源：{INDEX_DB}"}
    d8 = _date8(date)
    per = {c: _ro_rows(INDEX_DB, "select date,turnover from index_daily where code=? and date<=? order by date desc limit 2", (c, d8))
           for c in ("000001.SH", "399001.SZ")}
    for code, lst in per.items():
        if not lst or lst[0]["date"] != d8:
            return {"miss": f"ths_index.db 缺 {code} 的 {d8} 成交额"}
        if lst[0]["turnover"] is None:
            return {"miss": f"ths_index.db {code} {d8} 成交额为空"}
    sh, sz = per["000001.SH"], per["399001.SZ"]
    total = float(sh[0]["turnover"]) + float(sz[0]["turnover"])
    prev = prev_date = None
    if len(sh) > 1 and len(sz) > 1 and sh[1]["date"] == sz[1]["date"] and sh[1]["turnover"] is not None and sz[1]["turnover"] is not None:
        prev, prev_date = float(sh[1]["turnover"]) + float(sz[1]["turnover"]), sh[1]["date"]
    return {"total": total, "prev": prev, "prev_date": prev_date}

def load_l2_map() -> Dict[str, str]:
    l2 = {r["code"] for r in _ro_rows(THS_DB, "select code from board where sw_level=2")}
    out: Dict[str, str] = {}
    for r in _ro_rows(THS_DB, "select board_code,stock from board_member"):
        if (code := r["board_code"]) in l2:
            stock, prev = r["stock"], out.get(r["stock"])
            _require(prev is None or prev == code, f"股票 {stock} 同时属于多个 L2（{prev}/{code}）：互斥归属假设被打破，停止")
            out[stock] = code
    return out

def build_temperature(date: str, dates: List[str], regime: Dict[str, Any], cap: Dict[str, Any],
                      breadth: Dict[str, Any], senti: Dict[str, Any], turnover: Dict[str, Any]) -> Dict[str, Any]:
    amv = None if regime.get("amv") is None else float(regime["amv"])
    ma10 = regime.get("ma10")
    excess = None if (ma10 is None or amv is None) else round(amv - float(ma10), 2)
    excess_pct = None if (not ma10 or amv is None) else round((amv / float(ma10) - 1) * 100, 4)
    unconfirmed = bool(regime.get("state") == "多" and excess is not None and excess < 0)
    sw = regime.get("last_switch") or {}
    sw_date = _norm_date(sw.get("date"))
    if sw_date:
        _require(sw_date in dates, f"amv_regime.last_switch.date={sw.get('date')} 不在交易日序列里")
        day_n = dates.index(date) - dates.index(sw_date) + 1
        _require(day_n >= 1, f"切换日 {sw_date} 晚于目标日 {date}")
    else:
        day_n = None
    prev_dir = next((s.get("dir") for s in reversed((regime.get("recent_switches") or [])[:-1])), None)
    mk = breadth.get("market") or {}
    ratio = mk.get("ratio")
    prev_ratio = next((p.get("ratio") for p in reversed(mk.get("series") or []) if _norm_date(p.get("date")) < date), None)
    return {
        "amv": {"value": _round(amv, 2), "unit": "亿"}, "amv_pct": _round(regime.get("pct"), 2),
        "ma10": {"value": _round(ma10, 2), "unit": "亿"},
        "excess": {"value": excess, "unit": "亿", "pct": excess_pct, "formula": "AMV − MA10（亿）；pct = (AMV/MA10 − 1)×100"},
        "state": regime.get("state"),
        "amv_vs_ma10": {"position": "below" if (excess is not None and excess < 0) else "above",
                        "diff": excess, "pct": excess_pct, "unconfirmed": unconfirmed, "label": "单轨未确认" if unconfirmed else None},
        "resonance": bool(regime.get("resonance")),
        "switch": {"date": sw_date, "mark": sw.get("mark"), "trigger": sw.get("trigger"), "dir": sw.get("dir"),
                   "prev_dir": prev_dir, "delay_any": sw.get("delay_any"), "delay_track": sw.get("delay_track")},
        "day_n": day_n,
        "gate": {"pct": cap.get("final_pct"), "base_pct": cap.get("base_pct"), "amount": _round(cap.get("cap_amount"), 2),
                 "total_asset": _round(cap.get("total_asset"), 2), "factors": cap.get("factors") or [], "note": cap.get("note")},
        "breadth": {"ratio_pct": _round(float(ratio) * 100, 2) if ratio is not None else None,
                    "prev_ratio_pct": _round(float(prev_ratio) * 100, 2) if prev_ratio is not None else None,
                    "delta_pp": round((float(ratio) - float(prev_ratio)) * 100, 2) if (ratio is not None and prev_ratio is not None) else None,
                    "multi": mk.get("multi"), "valid": mk.get("valid")},
        "limitup": {"zt": senti.get("zt_total"), "dt": senti.get("dt_total"), "zt_pure": senti.get("zt_pure"),
                    "dt_pure": senti.get("dt_pure"), "stage": senti.get("stage"), "stage_note": senti.get("stage_note")},
        "turnover": ({"miss": turnover["miss"]} if turnover.get("miss") else {
            "total": turnover.get("total"), "prev": turnover.get("prev"), "prev_date": turnover.get("prev_date"),
            "diff": None if turnover.get("prev") is None else round(turnover["total"] - turnover["prev"], 0), "unit": "元"}),
        "premium": ({"value": None, "note": "track_pool.db::sentiment.premium 为空，无源，留空"}
                    if senti.get("premium") is None else {"value": senti.get("premium"), "unit": "%"}),
    }

def _resid_pct(board: Dict[str, Any], sd: Dict[str, Any], amv_pct: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    pct, d1, share = board.get("pct"), sd.get("d1"), sd.get("share")
    if pct is None or d1 is None or amv_pct is None or not share:
        return None, None
    price = amv_pct - float(pct)
    return round(d1 * 100.0 / share + price, 2), round(price, 2)

def _row(code: str, board: Dict[str, Any], sd: Dict[str, Any], limitup_n: int,
         rank: Optional[int] = None, amv_pct: Optional[float] = None) -> Dict[str, Any]:
    resid, pc = _resid_pct(board, sd, amv_pct)
    return {
        "rank": rank, "code": code, "name": board.get("name"), "level": "L2",
        "pct": _round(board.get("pct"), 2), "d1": _round(sd["d1"] * 100, 3) if sd.get("d1") is not None else None,
        "d5": _round(sd["d5"] * 100, 3) if sd.get("d5") is not None else None,
        "state": board.get("state"), "limitup": limitup_n, "share": _round(sd.get("share"), 6),
        "amv": _round(sd.get("amv"), 0), "resid_pct": resid, "price_contrib_pct": pc,
    }

def _sp(v: Optional[float], n: int) -> str:
    return "—" if v is None else f"{v:+.{n}f}"

def _chip_metric(r: Dict[str, Any], key: str) -> Optional[str]:
    v = r.get(key)
    return None if v is None else {"limitup": f"涨停 {v} 家", "d5": f"d5 {_sp(v, 3)}", "d1": f"d1 {_sp(v, 3)}",
                                   "pct": f"{_sp(v, 2)}%", "n": f"{v} 家"}.get(key)

def _chips(cell: Dict[str, Any], key: str, limit: int = 5) -> List[Dict[str, Any]]:
    return [{"name": r.get("name"), "metric": m, "metric_key": key, "value": r.get(key), "state": r.get("state")}
            for r in (cell.get("rows") or [])[:limit] if (m := _chip_metric(r, key)) is not None]

def _c6_basis(cell: Dict[str, Any], with_window: bool = False) -> str:
    total, s = cell.get("total_limitup") or 0, sum(int(x.get("n") or 0) for x in (cell.get("top3") or []))
    if with_window:
        pct = f"（{s / total * 100:.1f}%）" if total else ""
        return f"涨停 {total} 家，前三 {s} 家{pct}，HHI {cell.get('hhi')}（近 5 日均值 {cell.get('hhi_ma5')}，窗口 {cell.get('hhi_ma5_n')} 天）"
    return (f"涨停 {total} 家，前三 {s} 家（{s / total * 100:.1f}%），HHI {cell.get('hhi')}（近 5 日均值 {cell.get('hhi_ma5')}）"
            if total else f"涨停 {total} 家，HHI {cell.get('hhi')}")

def _basis(cell: Dict[str, Any], key: str, streak: Optional[Dict[str, int]]) -> str:
    rows, n = cell.get("rows") or [], cell.get("n_matched") or 0
    if not rows:
        return "今日无（pct≥1% 且 d1<0 且 |d1|≥0.02pp 无合格标的）" if key == "leverage_divergence" else f"无命中（判据：{cell.get('criteria', '')}）"
    t = rows[0]
    if key == "persistent_inflow":
        s = (streak or {}).get(t.get("code"))
        return f"{t.get('name')} d1 {_sp(t.get('d1'), 3)}、d5 {_sp(t.get('d5'), 3)}{f'、连续 {s} 天 d1/d5 双正' if s else ''}，state=多；命中 {n} 个板块"
    if key == "cold_divergence":
        return f"{t.get('name')} d5 {_sp(t.get('d5'), 3)}、pct {_sp(t.get('pct'), 2)}%（<1%）、当日涨停 {t.get('limitup')} 家；命中 {n} 个"
    if key == "strong_resonance":
        return f"{t.get('name')} pct {_sp(t.get('pct'), 2)}%、d1 {_sp(t.get('d1'), 3)}、涨停 {t.get('limitup')} 家（三项同时成立）{'，结构未转多' if t.get('state') != '多' else ''}；命中 {n} 个"
    if key == "resonance_outflow":
        return f"{t.get('name')} d1 {_sp(t.get('d1'), 3)}、pct {_sp(t.get('pct'), 2)}%（同负，按 d1 最负在前）；命中 {n} 个"
    if key == "leverage_divergence":
        return f"{t.get('name')} pct {_sp(t.get('pct'), 2)}%、d1 {_sp(t.get('d1'), 3)}（价涨钱走）；命中 {n} 个"
    return ""

def build_streak_map(date: str, dates: List[str], sd_map: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    out = {code: 0 for code in sd_map}
    idx = dates.index(date) if sd_map else -1
    window = dates[max(0, idx - 29): idx + 1] if idx >= 0 else []
    if not window:
        return out
    by_code: Dict[str, Dict[str, tuple]] = {}
    for r in _ro_rows(AMV_DB, "select code,date,d1,d5 from sector_daily where level='L2' and date>=? and date<=?", (window[0], window[-1])):
        by_code.setdefault(r["code"], {})[r["date"]] = (r["d1"], r["d5"])
    for code in sd_map:
        cmap, n = by_code.get(code) or {}, 0
        for d in reversed(window):
            pair = cmap.get(d)
            if not pair or pair[0] is None or pair[1] is None or not (pair[0] > 0 and pair[1] > 0):
                break
            n += 1
        out[code] = n
    return out

def build_headline(date: str, temperature: Dict[str, Any], regime: Dict[str, Any]) -> str:
    t = temperature or {}
    gate, br, lu, sw = (t.get(k) or {} for k in ("gate", "breadth", "limitup", "switch"))
    state, flip = t.get("state") or "—", ""
    if sw.get("date") == date:
        prev = sw.get("prev_dir") or next((s.get("dir") for s in reversed((regime.get("recent_switches") or [])[:-1])), None)
        if prev and sw.get("dir") and prev != sw.get("dir"):
            flip = f"（{prev}转{sw.get('dir')}）"
    amv, ex = (t.get("amv") or {}).get("value"), t.get("excess") or {}
    head = (f"今日 AMV {int(amv):,} 亿，{'高于' if ex['value'] >= 0 else '低于'} MA10 {abs(round(ex['value'])):,} 亿（{_sp(ex.get('pct'), 2)}%）"
            if amv is not None and ex.get("value") is not None else f"今日 AMV {amv if amv is not None else '—'} 亿")
    state_txt = f"state={state}" + ("·单轨未确认" if (t.get("amv_vs_ma10") or {}).get("unconfirmed") else "")
    parts = [f"{head}，{state_txt}{flip}"] + ([f"闸门 {gate['pct']}%"] if gate.get("pct") is not None else [])
    inner = ([f"多头家数 {br['ratio_pct']}%"] if br.get("ratio_pct") is not None else []) + ([f"涨停 {int(lu['zt'])} 家"] if lu.get("zt") is not None else [])
    return "、".join(parts) + (f"（{'、'.join(inner)}）" if inner else "")

def build_cells(boards_l2: List[Dict[str, Any]], sd_map: Dict[str, Dict[str, Any]], limitup_by_l2: Counter,
                pool_items: List[Dict[str, Any]], pool_total: int, l2_names: Dict[str, str],
                streak_map: Optional[Dict[str, int]] = None, amv_pct: Optional[float] = None) -> List[Dict[str, Any]]:
    board_by_code = {b.get("code"): b for b in boards_l2}
    rows = []
    for b in boards_l2:
        code = b.get("code")
        _require(code in sd_map, f"sector_daily 缺 L2 板块 {code}（{b.get('name')}）的份额行")
        rows.append(_row(code, b, sd_map[code], int(limitup_by_l2.get(code, 0)), amv_pct=amv_pct))
    ok = lambda v: isinstance(v, (int, float))

    def pick(pred, sort_key, reverse: bool, key: str, title: str) -> Dict[str, Any]:
        matched = sorted([r for r in rows if pred(r)], key=sort_key, reverse=reverse)
        return {"key": key, "title": title, "criteria": CRITERIA[key], "n_matched": len(matched),
                "rows": [dict(r, rank=i) for i, r in enumerate(matched[:TOP_N], 1)], "matched": matched}

    c1 = pick(lambda r: ok(r["d1"]) and ok(r["d5"]) and r["d1"] > 0 and r["d5"] > 0 and r["state"] == "多", lambda r: r["d5"], True, "persistent_inflow", "持续吸金")
    c1_codes = {r["code"] for r in c1["matched"]}
    c2 = pick(lambda r: ok(r["d1"]) and ok(r["d5"]) and ok(r["pct"]) and r["d5"] > 0 and r["d1"] > 0 and r["pct"] < PCT_COLD_MAX and r["limitup"] == 0 and r["code"] not in c1_codes, lambda r: r["d5"], True, "cold_divergence", "冷门背离")
    c3 = pick(lambda r: ok(r["d1"]) and ok(r["pct"]) and r["d1"] > 0 and r["pct"] > 0 and r["limitup"] > 0, lambda r: (0 if r["state"] == "多" else 1, -(r["d1"] or 0)), False, "strong_resonance", "强共振")
    for r in c3["rows"]:
        r["struct_note"] = None if r.get("state") == "多" else "结构未转多"
    c4 = pick(lambda r: ok(r["d1"]) and ok(r["pct"]) and r["d1"] < 0 and r["pct"] < 0, lambda r: r["d1"], False, "resonance_outflow", "共振流出")
    c5 = pick(lambda r: ok(r["d1"]) and ok(r["pct"]) and r["pct"] >= PCT_LEV_MIN and r["d1"] < 0 and abs(r["d1"]) >= D1_LEV_MIN, lambda r: r["pct"], True, "leverage_divergence", "杠杆背离")

    cnt_dist = Counter(int(i.get("continue_day_cnt") or 1) for i in pool_items)
    first_board, attributed = cnt_dist.get(1, 0), sum(limitup_by_l2.values())
    top3 = [{"code": c, "name": l2_names.get(c, c), "n": n} for c, n in limitup_by_l2.most_common(3)]
    top3_sum = sum(x["n"] for x in top3)
    l2_rows = [{"code": c, "name": l2_names.get(c, c), "n": n, "hhi_part": round((n / pool_total) ** 2, 6),
                "resid_pct": rp[0], "price_contrib_pct": rp[1]}
               for c, n in limitup_by_l2.most_common() for rp in (_resid_pct(board_by_code.get(c) or {}, sd_map.get(c) or {}, amv_pct),)]
    c6 = {
        "key": "limitup_concentration", "title": "涨停集中", "criteria": "HHI = Σ(n_i / 当日涨停家数)²；n_i 按 L2 互斥归属；分母写死=当日涨停家数",
        "hhi": _round(sum((n / pool_total) ** 2 for n in limitup_by_l2.values()), 4) if pool_total else None,
        "hhi_formula": "Σ(该 L2 涨停家数 / 当日涨停家数)²", "total_limitup": pool_total, "attributed": attributed,
        "unmapped": pool_total - attributed, "coverage": f"{attributed}/{pool_total}", "top3": top3, "top3_sum": top3_sum,
        "top3_share": _round(top3_sum / pool_total, 4) if pool_total else None, "first_board_ratio": _round(first_board / pool_total, 4) if pool_total else None,
        "first_board_n": first_board, "lb2plus_n": sum(v for k, v in cnt_dist.items() if k >= 2),
        "max_height": max(cnt_dist) if cnt_dist else None, "cnt_dist": {str(k): v for k, v in sorted(cnt_dist.items())}, "rows": l2_rows,
    }
    cells = [c1, c2, c3, c4, c5, c6]
    for cell in cells:
        meta = CARD_META.get(cell["key"], {})
        cell.update(no=meta.get("no"), title=meta.get("title") or cell.get("title"), short=meta.get("short") or cell.get("title"),
                    chips=_chips(cell, meta.get("chip") or "d5"),
                    basis=_c6_basis(cell) if cell["key"] == "limitup_concentration" else _basis(cell, cell["key"], streak_map),
                    action=None, action_status="pending", empty_note="今日无" if cell["key"] == "leverage_divergence" else "无命中")
    return cells

def relayout_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    for cell in doc.get("cells") or []:
        key, meta = cell.get("key"), CARD_META.get(cell.get("key"), {})
        cell["no"], cell["title"], cell["short"] = meta.get("no") or cell.get("no"), meta.get("title") or cell.get("title"), meta.get("short") or cell.get("short") or cell.get("title")
        if not cell.get("chips"):
            cell["chips"] = _chips(cell, meta.get("chip") or "d5")
        if not cell.get("basis"):
            if key == "limitup_concentration":
                total, s = cell.get("total_limitup") or 0, sum(int(x.get("n") or 0) for x in (cell.get("top3") or []))
                cell["top3_sum"], cell["top3_share"], cell["basis"] = s, (round(s / total, 4) if total else None), _c6_basis(cell, with_window=True)
            else:
                cell["basis"] = _basis(cell, key, None)
        cell.setdefault("action", None)
        cell["action_status"] = "written" if cell.get("action") else "pending"
    temp = doc.get("temperature") or {}
    sw = temp.get("switch") or {}
    if sw.get("date"):
        if not sw.get("prev_dir"):
            try:
                sws = _read_json(PANEL_DIR / "amv_regime_latest.json").get("recent_switches") or []
                sw["prev_dir"] = next((sws[i - 1].get("dir") for i, s in enumerate(sws) if i > 0 and _norm_date(s.get("date")) == sw["date"]), None)
            except (OSError, ValueError):
                pass
        doc["headline"] = build_headline((doc.get("meta") or {}).get("target_date") or "", temp, {})
    return doc

def build_hhi_series(date: str, dates: List[str], l2_map: Dict[str, str], l2_names: Dict[str, str]) -> Dict[str, Any]:
    idx, out, missing = dates.index(date), [], []
    for d in dates[max(0, idx - HHI_MA_N + 1): idx + 1]:
        try:
            doc = _read_json(POOL_DIR / f"hithink_{_date8(d)}_limitup.json")
            data = (doc.get("data") or {}).get("data") or {}
            items, total = data.get("item") or [], int((data.get("pagination") or {}).get("total") or len(data.get("item") or []))
        except (OSError, ValueError):
            items, total = [], 0
        if not items or not total:
            missing.append(d)
            continue
        cnt = Counter(c for i in items if (c := l2_map.get(i.get("ticker"))))
        out.append({"date": d, "hhi": round(sum((n / total) ** 2 for n in cnt.values()), 4), "total": total, "attributed": sum(cnt.values())})
    vals = [x["hhi"] for x in out]
    return {"ma5": round(sum(vals) / len(vals), 4) if vals else None, "n": len(vals), "series": out, "missing_dates": missing,
            "note": f"近 {HHI_MA_N} 个交易日（含目标日）HHI 均值；缺池日期跳过，不补值"}

def _empty_verdicts() -> Dict[str, Any]:
    return {k: {"conclusion": None, "do": None, "no": None, "check": None} for k in VERDICT_SLOTS}

def _merge_verdicts(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    for slot in VERDICT_SLOTS:
        if isinstance(src := (extra or {}).get(slot), dict):
            dst = base.setdefault(slot, {})
            for key in ("conclusion", "do", "no", "check"):
                if src.get(key) not in (None, ""):
                    dst[key] = src[key]
    return base

def write_outputs(out: Dict[str, Any], date: str, out_dir: Path, dry_run: bool) -> Tuple[Path, Path]:
    dated, latest = out_dir / f"review_six_cells_{_date8(date)}.json", out_dir / "review_six_cells_latest.json"
    if not dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
        for target in (dated, latest):
            _atomic_write_text(target, payload)
    return dated, latest

def _check_share_deltas(date: str, dates: List[str], sd_map: Dict[str, Dict[str, Any]]) -> Tuple[Optional[str], Optional[str], float, float]:
    idx = dates.index(date)
    prev_d, d5_d = (dates[idx - 1] if idx >= 1 else None), (dates[idx - 5] if idx >= 5 else None)
    q_dates = [d for d in (prev_d, d5_d) if d]
    hist = {(r["date"], r["code"]): r["share"] for r in _ro_rows(
        AMV_DB, f"select date,code,share from sector_daily where level='L2' and date in ({','.join('?' * len(q_dates))})", tuple(q_dates))} if q_dates else {}
    err_d1 = err_d5 = 0.0
    for code, row in sd_map.items():
        if prev_d and (prev_d, code) in hist and row["d1"] is not None:
            err_d1 = max(err_d1, abs((row["share"] - hist[(prev_d, code)]) - row["d1"]))
        if d5_d and (d5_d, code) in hist and row["d5"] is not None:
            err_d5 = max(err_d5, abs((row["share"] - hist[(d5_d, code)]) - row["d5"]))
    _require(err_d1 < 1e-9 and err_d5 < 1e-9, f"sector_daily 的 d1/d5 与 share 差重算不一致（d1 err={err_d1:.3e}, d5 err={err_d5:.3e}）")
    return prev_d, d5_d, err_d1, err_d5

def main(argv=None) -> int:
    global PANEL_DIR, DB_DIR, POOL_DIR, THS_DB, AMV_DB, TRACK_DB, INDEX_DB
    ap = argparse.ArgumentParser(description="复盘六格数据产物生成器")
    for flag, kw in (
        ("--date", {"default": None}), ("--panel-dir", {"default": str(PANEL_DIR)}), ("--out-dir", {"default": None}),
        ("--data-dir", {"default": None}), ("--pool-dir", {"default": None}), ("--allow-degraded", {"action": "store_true"}),
        ("--caliber-note", {"default": None}), ("--verdicts", {"default": None}), ("--actions", {"default": None}),
        ("--relayout", {"default": None}), ("--dry-run", {"action": "store_true"}),
    ):
        ap.add_argument(flag, **kw)
    args = ap.parse_args(argv)
    if args.data_dir:
        DB_DIR = Path(args.data_dir)
        THS_DB, AMV_DB, TRACK_DB, INDEX_DB = (DB_DIR / n for n in ("ths_board.db", "amv_board.db", "track_pool.db", "ths_index.db"))
    if args.pool_dir:
        POOL_DIR = Path(args.pool_dir)
    if args.panel_dir != str(PANEL_DIR):
        PANEL_DIR = Path(args.panel_dir)
    out_dir = Path(args.out_dir) if args.out_dir else PANEL_DIR

    if args.relayout:
        rd = _norm_date(args.relayout)
        path = out_dir / f"review_six_cells_{_date8(rd)}.json"
        _require(path.is_file(), f"缺产物：{path}")
        doc = relayout_doc(_read_json(path))
        if not args.dry_run:
            _atomic_write_text(path, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
        print(f"[review_six] relayout {rd} → {path}")
        return 0

    date = _norm_date(args.date) if args.date else _norm_date(_must_json(PANEL_DIR / "sector_temp_latest.json").get("date"))
    _require(bool(date), "无法确定目标日")
    st = load_sector_temp(date)
    sd_map, dates = load_sector_daily(date)
    ladder, pool = load_ladder(date), load_limitup_pool(date)
    regime, cap, breadth = load_regime(date, args.allow_degraded), load_position_cap(date, args.allow_degraded), load_breadth(date, args.allow_degraded)
    senti, turnover, l2_map = load_sentiment(date), load_turnover(date), load_l2_map()
    boards_l2 = [b for b in st["boards"] if b.get("level") == "L2"]
    l2_names = {b["code"]: b["name"] for b in boards_l2}
    prev_d, d5_d, err_d1, err_d5 = _check_share_deltas(date, dates, sd_map)
    streak_map = build_streak_map(date, dates, sd_map)
    limitup_by_l2 = Counter(c for it in pool["items"] if (c := l2_map.get(it.get("ticker"))))
    unmapped = [it.get("ticker") for it in pool["items"] if not l2_map.get(it.get("ticker"))]
    _require(int(ladder.get("limitup_total") or 0) == pool["total"], f"ladder limitup_total={ladder.get('limitup_total')} ≠ 涨停池 total={pool['total']}")

    cells = build_cells(boards_l2, sd_map, limitup_by_l2, pool["items"], pool["total"], l2_names, streak_map=streak_map, amv_pct=regime.get("pct"))
    hhi_series = build_hhi_series(date, dates, l2_map, l2_names)
    cells[5].update(hhi_ma5=hhi_series["ma5"], hhi_ma5_series=hhi_series["series"], hhi_ma5_n=hhi_series["n"],
                    hhi_ma5_missing=hhi_series["missing_dates"], hhi_ma5_note=hhi_series["note"], unmapped_tickers=unmapped)
    if pool["total"]:
        cells[5]["basis"] = _c6_basis(cells[5], with_window=True)

    degraded = [v["_skip"] for v in (regime, cap, breadth) if v.get("_skip")]
    temperature = build_temperature(date, dates, regime, cap, breadth, senti, turnover)
    warnings = ["降级：" + d for d in degraded] + [msg for cond, msg in (
        (senti.get("lb2plus") is not None and int(senti["lb2plus"]) != cells[5]["lb2plus_n"], f"sentiment.lb2plus={senti.get('lb2plus')} ≠ 涨停池统计 {cells[5]['lb2plus_n']}"),
        (senti.get("height") is not None and int(senti["height"]) != (cells[5]["max_height"] or 0), f"sentiment.height={senti.get('height')} ≠ 涨停池统计 {cells[5]['max_height']}"),
        (bool(unmapped), f"涨停股 {len(unmapped)} 家未归入任何 L2：{unmapped[:10]}（HHI 分子不含）"),
        (bool(turnover.get("miss")), turnover.get("miss") or ""),
        (senti.get("premium") is None, "昨涨停今日溢价：sentiment.premium 为空，无源留空"),
    ) if cond]

    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "kind": "review_six_cells",
        "meta": {
            "target_date": date, "trade_date": date, "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "builder": "tools/review_six_build.py", "caliber_note": args.caliber_note, "degraded": degraded,
            "sources": {
                "sector_temp": {"path": "data/panel/sector_temp_latest.json", "date": st.get("date")},
                "sector_daily": {"path": "data/amv_board.db::sector_daily", "date": date, "prev_date": prev_d, "d5_date": d5_d},
                "sector_ladder": {"path": f"data/panel/sector_ladder_{_date8(date)}.json", "date": _norm_date(ladder.get("trade_date"))},
                "limitup_pool": {"path": _rel(pool["path"]), "date": _norm_date(str(pool["path"].stem.split("_")[1])), "total": pool["total"]},
                "amv_regime": {"path": "data/panel/amv_regime_latest.json", "date": _norm_date(regime.get("date"))},
                "position_cap": {"path": "data/panel/position_cap_latest.json", "date": _norm_date(cap.get("trade_date"))},
                "amv_breadth": {"path": "data/panel/amv_breadth_latest.json", "date": _norm_date(breadth.get("date"))},
                "sentiment": {"path": "data/track_pool.db::sentiment", "date": senti.get("trade_date")},
                "turnover": {"path": "data/ths_index.db::index_daily", "date": _date8(date)},
                "l2_attribution": {"path": "data/ths_board.db::board+board_member", "caliber": "sw_level=2，一股只归一个 L2（实测 0 只多属）"},
            },
            "caliber": {
                "share": "份额 = 板块AMV / 大盘AMV；L2 为互斥完备划分（Σshare=1）",
                "d1": "今日份额 − 上一交易日份额（pp，×100）", "d5": "今日份额 − 5 个交易日前份额（pp，×100）",
                "pct": "THS 板块指数当日涨跌幅（%），价维度，源 board_flow.pct", "price_money": "pct（价）与 d1/d5（钱）是两个维度，禁止互替",
                "resid": "resid_pct = 份额变化率 + 价格贡献（§8.6）：份额变化率=d1/share；价格贡献=Δln(ΣAMV)−pct（Δln(ΣAMV)=amv_regime_latest.pct）；一阶近似、未回测标定，只用于同日横截面排序，仍不是「钱」",
                "limitup_attribution": "涨停股按 ths_board L2 互斥归属，一股只计一次", "hhi": "Σ(n_i / 当日涨停家数)²；分母写死 = 当日涨停家数",
                "hhi_ma5": hhi_series["note"], "turnover": "两市成交额 = 000001.SH + 399001.SZ 指数日线 turnover（元）",
            },
            "checks": {"d1_recalc_max_err": err_d1, "d5_recalc_max_err": err_d5,
                       "limitup_coverage": f"{sum(limitup_by_l2.values())}/{pool['total']}", "ladder_pool_total_match": True},
            "thresholds": {"top_n": TOP_N, "pct_cold_max": PCT_COLD_MAX, "hhi_ma_n": HHI_MA_N, "version": "初值 v1（跑出来再校）"},
            "warnings": warnings,
        },
        "temperature": temperature, "headline": build_headline(date, temperature, regime), "cells": cells, "verdicts": _empty_verdicts(),
    }

    def _apply_actions(acts: Dict[str, Any]) -> None:
        for c in out["cells"]:
            if (v := (acts or {}).get(c.get("key"))) not in (None, ""):
                c["action"], c["action_status"] = v, "written"

    dated_path = out_dir / f"review_six_cells_{_date8(date)}.json"
    if dated_path.is_file():
        try:
            old = _read_json(dated_path)
            if isinstance(old.get("verdicts"), dict):
                _merge_verdicts(out["verdicts"], old["verdicts"])
            _apply_actions({c.get("key"): c.get("action") for c in (old.get("cells") or []) if isinstance(c, dict)})
        except (OSError, ValueError):
            pass
    if args.actions:
        _apply_actions(_read_json(Path(args.actions)))
    if args.verdicts:
        _merge_verdicts(out["verdicts"], _read_json(Path(args.verdicts)))

    dated, latest = write_outputs(out, date, out_dir, args.dry_run)
    print(f"[review_six] {date}  格1={len(cells[0]['matched'])} 格2={len(cells[1]['matched'])} 格3={len(cells[2]['matched'])} "
          f"格4={len(cells[3]['matched'])} 格5={len(cells[4]['matched'])} HHI={cells[5]['hhi']} (ma5={cells[5]['hhi_ma5']})")
    for w in warnings:
        print("  ⚠", w)
    print(("  [dry-run] 未落盘: " if args.dry_run else "  已落盘: ") + f"{dated}\n{' ' * 10}{latest}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
