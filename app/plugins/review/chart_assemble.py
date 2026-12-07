# -*- coding: utf-8 -*-
"""review 图表模板数据段装配与账本/指数/六格拼装模块。"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from app.shared.plugin_kit import load_sibling_module

_MD = load_sibling_module(__file__, __package__ or "", "review", "chart_md")
_BK = load_sibling_module(__file__, __package__ or "", "review", "chart_books")
_SIX = load_sibling_module(__file__, __package__ or "", "review", "review_six")

_rnd = _MD._rnd
_num = _MD._num
_th = _MD._th
_section = _MD._section


def _sentiment_rows(R: Any, date8: str):
    ctx = R._active_ctx()
    if ctx is None:
        return []
    con = None
    try:
        con = ctx.db_read("track_pool.db")
        cur = con.cursor()
        cur.execute("""select trade_date, stage, stage_note, zt_total, dt_total, height, lb2plus,
                       up_cnt, down_cnt, reseal_rate, premium, promotion_2b, promotion_3b, promotion_4b
                       from sentiment where ts='close' order by trade_date""")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:  # noqa: BLE001
        return []
    finally:
        if con is not None:
            con.close()


def _index_series(R: Any, code: str, date8: str, n: int = 20):
    rows = [r for r in R._index_series_cached(code, max(int(n), 1)) if r[0] <= str(date8)]
    return (rows[-int(n):], rows[-1][0]) if rows else ([], None)


def _load_all_a(R: Any, date8: str):
    all_a_file = R.ALL_A_FILE
    if not os.path.exists(all_a_file):
        return None, f"all_a_latest.json 不存在（{os.path.basename(all_a_file)}）"
    try:
        with open(all_a_file, "r", encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"all_a_latest.json 读取失败：{e}"
    src_date = str(doc.get("date") or "")
    if src_date != date8:
        return None, f"all_a_latest.json 日期 {src_date or '无'} ≠ 目标 {date8}"
    return (doc, None) if doc.get("close") is not None else (None, "all_a_latest.json 无 close")


def _prev_trade_date(R: Any, date8: str):
    series, _ = _index_series(R, "000001.SH", date8, 2)
    return series[-2][0] if len(series) >= 2 else None


def _dash_date(date8):
    return f"{date8[:4]}-{date8[4:6]}-{date8[6:8]}" if date8 and len(date8) == 8 else None


def _seg_miss(label, src_date, review_date):
    return f"{label}：源日 {src_date or '未知'} ≠ 复盘日 {review_date}"


def _build_index_and_levels(R, M, md_text, date, date8, miss, freshness):
    idx_rows, idx_db_ok = [], False
    for code, name in R.INDEX_CARDS:
        series, last_date = _index_series(R, code, date8)
        if not series:
            if code == "880008.SH":
                aa, aa_why = _load_all_a(R, date8)
                if aa:
                    idx_rows.append({
                        "code": code, "name": name, "close": _rnd(aa.get("close"), 2),
                        "pct": _rnd(aa.get("pct"), 2), "high": _rnd(aa.get("high"), 2), "low": _rnd(aa.get("low"), 2),
                        "ma20": _rnd(aa.get("ma20"), 2), "d20": _rnd(aa.get("dist20_pct"), 2),
                        "spark": ([_rnd(c, 2) for c in aa.get("spark")] if isinstance(aa.get("spark"), list) else []),
                        "ma20_db": _rnd(aa.get("ma20"), 2), "miss": "",
                        "note": (f"MA5 {_rnd(aa.get('ma5'), 2)} / MA10 {_rnd(aa.get('ma10'), 2)} / MA20 {_rnd(aa.get('ma20'), 2)}（eltdx 现算）；"
                                 f"涨跌家数 {aa.get('up_count')}/{aa.get('down_count')}") if aa.get("ma5") is not None else None,
                        "src": "all_a_latest.json (eltdx:sh880008)",
                    })
                    freshness.append(f"全A = {date8} ✓（all_a_latest.json / eltdx:sh880008）")
                    continue
                mm = re.search(r"([\d,.]+) vs MA20 ([\d,.]+)（([−\-][\d.]+)%）", md_text)
                ma20, d20 = (_num(mm.group(2)), _num(mm.group(3))) if mm else (None, None)
                idx_rows.append({
                    "code": code, "name": name, "close": M.get("allA_close"), "pct": M.get("allA_pct"),
                    "high": None, "low": None, "ma20": ma20, "d20": d20, "spark": [], "ma20_db": None,
                    "miss": aa_why + "；已回退 MD 表值（close/pct）；无近 20 收盘序列（走势缺数）",
                    "note": "距 MA20 取 MD 0.2 趋势维；收盘为 MD 0.3 表值，两者不同指数口径，未换算",
                    "src": "MD 0.2 / 0.3（all_a_latest.json 不可用）",
                })
                freshness.append(f"全A = MD 降级 ⚠（{aa_why}）")
                continue
            idx_rows.append({"code": code, "name": name, "close": None, "pct": None, "high": None,
                             "low": None, "ma20": None, "d20": None, "spark": [], "ma20_db": None,
                             "miss": "该指数当日无数据", "note": None, "src": "eltdx:指数日线"})
            continue
        if last_date != date8:
            idx_rows.append({"code": code, "name": name, "close": None, "pct": None, "high": None,
                             "low": None, "ma20": None, "d20": None, "spark": [], "ma20_db": None,
                             "miss": f"eltdx 最新 {last_date} ≠ 复盘日 {date8}", "note": None, "src": "eltdx:指数日线"})
            continue
        idx_db_ok = True
        closes = [r[4] for r in series]
        close, prev = closes[-1], closes[-2] if len(closes) > 1 else None
        ma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else None
        note = None
        if code == "000001.SH":
            ma5 = sum(closes[-5:]) / 5 if len(closes) >= 5 else None
            ma10 = sum(closes[-10:]) / 10 if len(closes) >= 10 else None
            if ma5 and ma10 and ma20:
                note = f"结构位：MA5 {ma5:,.0f} / MA10 {ma10:,.0f} / MA20 {ma20:,.0f}；盘中低 {series[-1][3]:,.2f}（MD 0.4）"
        idx_rows.append({
            "code": code, "name": name, "close": _rnd(close, 2),
            "pct": _rnd((close / prev - 1) * 100, 2) if prev else None,
            "high": _rnd(series[-1][2], 2), "low": _rnd(series[-1][3], 2),
            "ma20": _rnd(ma20, 2), "d20": _rnd((close / ma20 - 1) * 100, 2) if ma20 else None,
            "spark": [_rnd(c, 2) for c in closes[-20:]], "ma20_db": _rnd(ma20, 2),
            "miss": "" if len(closes) >= 20 else "序列不足 20 根", "note": note, "src": "eltdx:指数日线",
        })
    if not idx_db_ok:
        miss.append(f"指数卡片：eltdx 指数日线未覆盖复盘日 {date}（或全部缺数）")

    levels = None
    if (sse := next((r for r in idx_rows if r["code"] == "000001.SH" and r["close"]), None)):
        cl = [r[4] for r in _index_series(R, "000001.SH", date8, 20)[0]]
        lv = {"close": sse["close"], "ma5": _rnd(sum(cl[-5:]) / 5, 2) if len(cl) >= 5 else None,
              "ma10": _rnd(sum(cl[-10:]) / 10, 2) if len(cl) >= 10 else None,
              "ma20": _rnd(sum(cl[-20:]) / 20, 2) if len(cl) >= 20 else None}
        md_lv = M.get("levels_sse")
        lv["res"] = [md_lv[0], md_lv[1]] if md_lv else [round(x) for x in (lv["ma5"], lv["ma10"]) if x]
        lv["sup"] = [md_lv[2], md_lv[3]] if md_lv else []
        if not lv["sup"]:
            lv["sup_miss"] = "支撑位：MD 0.4 未给下方支撑，现算口径只出 MA5/MA10 作压力，支撑不凭空造数"
        levels = {"sse": lv}
    return idx_rows, levels


def _build_amv_and_breadth(R, M, date, date8, srows, today, yday, miss, freshness):
    reg = R._read_json(os.path.join(R.PANEL_DIR, "amv_regime_latest.json"))
    if reg and reg.get("date") == date:
        sw, days = reg.get("last_switch") or {}, M.get("switch_days")
        amv = {"date": reg.get("date"), "state": reg.get("state"), "resonance": reg.get("resonance"),
               "ma10": reg.get("ma10"), "amv": reg.get("amv"), "pct": reg.get("pct"),
               "last_switch": sw, "switch_days": days,
               "gap_pct": _rnd((reg["amv"] / reg["ma10"] - 1) * 100, 2) if reg.get("amv") and reg.get("ma10") else None,
               "caliber": reg.get("caliber"), "source": reg.get("source"), "miss": None,
               "md_note": f"MD 0.1：最近一次切换 {sw.get('date')} 转{sw.get('dir')}·{sw.get('mark')}（trigger {sw.get('trigger')}），至今未变" + (f"（第 {days} 个交易日）" if days else "")}
        freshness.append(f"AMV 大盘 = {reg.get('date')} ✅")
    else:
        amv = {"miss": _seg_miss("AMV 大盘", (reg or {}).get("date"), date)}
        miss.append(amv["miss"])
        freshness.append(f"AMV 大盘 ⚠ 未对齐（{amv['miss']}）")

    bd = R._read_json(os.path.join(R.PANEL_DIR, "amv_breadth_latest.json"))
    if bd and bd.get("date") == date:
        mk, l2 = bd.get("market") or {}, (bd.get("sector_level") or {}).get("L2") or {}
        ser, l2ser = mk.get("series") or [], l2.get("series") or []
        prev_pt, prev_l2 = ser[-2] if len(ser) >= 2 else None, l2ser[-2] if len(l2ser) >= 2 else None
        layers = []
        for k, v in ((bd.get("transmission") or {}).get("layers") or {}).items():
            v = v if isinstance(v, dict) else {}
            layer = {"key": k, "label": R.LAYER_LABEL.get(k, k), "multi": v.get("multi"),
                     "valid": v.get("valid"), "n": v.get("n"), "note": v.get("note"),
                     "ratio_pct": None if k == "L2_holdings" else _rnd((v.get("ratio") or 0) * 100, 2)}
            if k == "L2_holdings":
                layer["sample_state"], layer["sample_txt"] = v.get("sample_state"), v.get("sample_txt") or "无个股层样本"
            layers.append(layer)
        md_b = {"up": None, "down": None, "ratio": None, "prev_up": None, "prev_down": None,
                "prev_ratio": None, "zt": None, "dt": None, "zt_prev": None, "dt_prev": None}
        if today:
            md_b.update({"up": today["up_cnt"], "down": today["down_cnt"],
                         "ratio": _rnd(today["up_cnt"] / today["down_cnt"], 3) if today["down_cnt"] else None,
                         "zt": today["zt_total"], "dt": today["dt_total"]})
        if yday:
            md_b.update({"prev_up": yday["up_cnt"], "prev_down": yday["down_cnt"],
                         "prev_ratio": _rnd(yday["up_cnt"] / yday["down_cnt"], 3) if yday["down_cnt"] else None,
                         "zt_prev": yday["zt_total"], "dt_prev": yday["dt_total"]})
        pts = lambda arr: [{"d": x["date"][5:], "r": _rnd(x["ratio"] * 100, 2)} for x in arr[-30:]]
        breadth = {
            "date": bd.get("date"), "source": bd.get("source"), "caliber": bd.get("caliber"),
            "market": {"multi": mk.get("multi"), "valid": mk.get("valid"),
                       "ratio_pct": _rnd(mk.get("ratio", 0) * 100, 2),
                       "weight_ratio_pct": _rnd(mk.get("weight_ratio", 0) * 100, 2),
                       "prev_ratio_pct": _rnd(prev_pt["ratio"] * 100, 2) if prev_pt else None},
            "market_series": pts(ser), "l2_series": pts(l2ser), "layers": layers,
            "layer_note": (bd.get("transmission") or {}).get("note"),
            "gap_pp": _rnd((mk.get("ratio", 0) - l2.get("ratio", 0)) * 100, 2),
            "prev_gap_pp": _rnd((prev_pt["ratio"] - prev_l2["ratio"]) * 100, 2) if prev_pt and prev_l2 else None,
            "prev_date": _dash_date(prev_pt["date"].replace("-", "")) if prev_pt else None,
            "md": md_b, "intraday": [{"t": "10:00", "up": M["intraday_1000"][0], "down": M["intraday_1000"][1]}] if M.get("intraday_1000") else None,
            "miss": None,
        }
        freshness.append(f"宽度/传导 = {bd.get('date')} ✅")
    else:
        breadth = {"miss": _seg_miss("宽度/三层传导", (bd or {}).get("date"), date)}
        miss.append(breadth["miss"])
        freshness.append(f"宽度/传导 ⚠ 未对齐（{breadth['miss']}）")
    return amv, breadth


def _build_sector_and_events(R, M, date, date8, today, miss, freshness):
    st = R._read_json(os.path.join(R.PANEL_DIR, "sector_temp_latest.json"))
    if st and st.get("date") == date:
        L2 = [b for b in (st.get("boards") or []) if b.get("level") == "L2"]
        brow = lambda b: {"name": b.get("name"), "code": b.get("code"), "state": b.get("state"),
                          "pct": _rnd(b.get("pct"), 2), "amv_pct": _rnd(b.get("amv_pct"), 2),
                          "pct_source": b.get("pct_source"),
                          "wd_pp": _rnd((b.get("weight_delta") or 0) * 100, 3),
                          "weight_pct": _rnd((b.get("weight") or 0) * 100, 2)}
        L2_pct, L2_amv = [b for b in L2 if b.get("pct") is not None], [b for b in L2 if b.get("amv_pct") is not None]
        multi_names = sorted(b["name"] for b in L2 if b.get("state") == "多")
        pct_sem = dict(st.get("pct_semantics") or {})
        pct_sem["amv_pct"] = "AMV 环比 %（价格×换手合成量，非资金）——板块活跃市值当日变化率；源=sector_daily 的 AMV 序列末值；读法见 参考卡片/0AMV活跃市值.md §8.4"
        pct_sem["amv_share"] = "Δw = AMV 份额迁移（活跃度相对变化，非资金）——板块 AMV 占大盘 AMV 的份额变化，N=5；零和相对量，禁止折算成金额（§8.5）；跌幅日的份额上升需剥离价格后再读（§8.6）"
        pct_sem["rule"] = "三者不同义、禁止互替：pct=板块指数当日涨跌（价）；amv_pct=AMV 环比（价格×换手合成量，非资金）；Δw=AMV 份额迁移（活跃度相对变化，非资金）。判断钱是否进场只能看主力资金"
        sector = {
            "date": st.get("date"), "state_caliber": st.get("state_caliber"),
            "pct_semantics": pct_sem, "counts": st.get("counts"), "source": st.get("source"),
            "caliber": ("板块口径 = THS 行业(二级881xxx/三级884xxx) + 自建板块(999xxx)；板块温度 = ①双轨多空"
                        "（MA10+pct±4%/−2.3%）②AMV 份额迁移 Δw（N=5）。"
                        "**三个百分比不同义**：pct=板块指数当日涨跌（价）；amv_pct=AMV 环比（价格×换手合成量，非资金）；"
                        "Δw=AMV 份额迁移（活跃度相对变化，非资金）——与活跃市值涨幅是两个维度（§8.5），禁止互替"),
            "top": [brow(b) for b in sorted(L2_pct, key=lambda x: -x["pct"])[:10]],
            "bottom": [brow(b) for b in sorted(L2_pct, key=lambda x: x["pct"])[:10]],
            "add": [brow(b) for b in sorted(L2, key=lambda x: -(x.get("weight_delta") or 0))[:8]],
            "cut": [brow(b) for b in sorted(L2, key=lambda x: (x.get("weight_delta") or 0))[:8]],
            "n_rank_pct": len(L2_pct), "n_pct_missing": len(L2) - len(L2_pct),
            "amv_top": [brow(b) for b in sorted(L2_amv, key=lambda x: -x["amv_pct"])[:8]],
            "amv_bottom": [brow(b) for b in sorted(L2_amv, key=lambda x: x["amv_pct"])[:8]],
            "multi_l2": multi_names, "multi_n": len(multi_names), "multi_prev_n": M.get("sector_multi_prev_n"),
            "prev_date": _dash_date(_prev_trade_date(R, date8)), "md_multi_note": M.get("sector_multi_note"),
            "verdict": M.get("sector_verdict") or [], "verdict_miss": None, "direction": None, "miss": None,
        }
        freshness.append(f"J2b 板块温度 = {st.get('date')} ✅")
    else:
        sector = {"miss": _seg_miss("板块温度", (st or {}).get("date"), date), "verdict": []}
        miss.append(sector["miss"])
        freshness.append(f"J2b 板块温度 ⚠ 未对齐（{sector['miss']}）")

    ld = R._read_json(os.path.join(R.PANEL_DIR, f"sector_ladder_{date8}.json"))
    if ld and ld.get("trade_date") == date:
        boards = []
        for b in ld.get("boards") or []:
            h, stg, rhy = b.get("height") or {}, b.get("strength") or {}, b.get("rhythm") or {}
            leader = stg.get("leader") or {}
            boards.append({
                "name": b.get("name"), "code": b.get("code"), "level": b.get("level"),
                "count": b.get("limitup_count"), "grade": b.get("grade"), "state": b.get("amv_state"),
                "wd_pp": _rnd((b.get("weight_delta") or 0) * 100, 3), "H": h.get("H"),
                "gap": h.get("gap"), "gap_detail": h.get("gap_detail"), "ladder": h.get("ladder"),
                "seal_ratio": _rnd((stg.get("seal_ratio") or 0) * 100, 1),
                "leader": leader.get("name"), "leader_cnt": leader.get("cnt"),
                "leader_time": rhy.get("leader_time"), "early": rhy.get("early_leader"),
                "tail_pct": _rnd((rhy.get("tail_ratio") or 0) * 100, 0),
                "cross": b.get("cross"), "reason": b.get("select_reason"),
            })
        chain = M.get("ladder_chain")
        ladder = {"date": ld.get("trade_date"), "total": ld.get("limitup_total"), "front": ld.get("front_count"),
                  "caliber": ld.get("caliber"), "source": ld.get("source"), "boards": boards,
                  "chain": ({"name": "电池链", "members": chain["members"], "sum": chain["sum"],
                             "note": M.get("ladder_chain_note") or ""} if chain else None),
                  "md_verdict": M.get("ladder_md_verdict"), "miss": None}
        ok = (ld.get("limitup_total") == (today or {}).get("zt_total")) if today else None
        freshness.append(f"涨停梯度 = {ld.get('trade_date')} {'✅（涨停数与 sentiment 一致）' if ok else ('⚠（涨停数与 sentiment 不一致）' if ok is False else '')}")
    else:
        ladder = {"miss": f"涨停梯度：sector_ladder_{date8}.json 缺失或日期不符（复盘日 {date}）"}
        miss.append(ladder["miss"])
        freshness.append("涨停梯度 ⚠ 缺失/未对齐")

    an = R._read_json(os.path.join(R.PANEL_DIR, f"sector_anomaly_{date8}.json"))
    if an and an.get("trade_date") == date:
        pool = [x for x in (an.get("anomalies") or []) if x.get("ex_pct") is not None]
        highlights = [{
            "name": x.get("name"), "level": x.get("level"), "pct": _rnd(x.get("pct"), 2),
            "ex_pct": _rnd(x.get("ex_pct"), 2), "d1": _rnd((x.get("d1") or 0) * 100, 3),
            "d5": _rnd((x.get("d5") or 0) * 100, 3), "quadrant": x.get("quadrant"),
            "flow_yi": _rnd((x.get("flow_calc") or 0) / 1e8, 1), "tag": x.get("quadrant") or "",
            "tone": "warn" if ((x.get("d1") or 0) < 0) else "up",
        } for x in sorted(pool, key=lambda z: -z["ex_pct"])[:8]]
        anomaly = {"date": an.get("trade_date"), "caliber": an.get("caliber"), "counts": an.get("counts"),
                   "source": f"data/panel/sector_anomaly_{date8}.json::anomalies（共 {len(an.get('anomalies') or [])} 条，按 ex_pct 降序取前 {len(highlights)}）",
                   "highlights": highlights, "md_notes": M.get("anomaly_notes_raw") or [],
                   "flow_summary": M.get("anomaly_flow_summary"),
                   "miss": None if highlights else "异动归因：anomalies 为空（源文件存在但无 ex_pct 有效行）"}
        if not highlights:
            miss.append(anomaly["miss"])
        freshness.append(f"异动归因 = {an.get('trade_date')} ✅（{len(highlights)}/{len(an.get('anomalies') or [])} 条）")
    else:
        anomaly = {"miss": f"异动归因：sector_anomaly_{date8}.json 缺失或日期不符（复盘日 {date}）", "highlights": []}
        miss.append(anomaly["miss"])
        freshness.append("异动归因 ⚠ 缺失/未对齐")
    return sector, ladder, anomaly


def assemble(md_text: str, date: str, md_rel: str, *, R: Any) -> dict:
    date8 = date.replace("-", "")
    M = R.parse_md(md_text, date)
    miss, freshness = [], []

    idx_rows, levels = _build_index_and_levels(R, M, md_text, date, date8, miss, freshness)
    srows = _sentiment_rows(R, date8)
    today = next((r for r in srows if r["trade_date"] == date8), None)
    prior = [r for r in srows if r["trade_date"] < date8] if today else []
    yday = prior[-1] if prior else None

    amv, breadth = _build_amv_and_breadth(R, M, date, date8, srows, today, yday, miss, freshness)

    cap_doc = R._read_json(os.path.join(R.PANEL_DIR, "position_cap_latest.json"))
    cap_final = _num((cap_doc or {}).get("final_pct"))
    cap_block = {
        "total_pct": int(cap_final) if cap_final is not None else None,
        "base_pct": (cap_doc or {}).get("base_pct"), "regime": (cap_doc or {}).get("regime"),
        "amount": (cap_doc or {}).get("cap_amount"), "total_asset": (cap_doc or {}).get("total_asset"),
        "extreme": bool((cap_doc or {}).get("extreme")), "trade_date": (cap_doc or {}).get("trade_date"),
        "factors": [{"detail": f.get("detail") or "", "applied": bool(f.get("applied"))} for f in ((cap_doc or {}).get("factors") or [])],
        "note": (cap_doc or {}).get("note") or "",
        "source": "data/panel/position_cap_latest.json（AMV 档位 × 情绪修正）",
    }
    temp = {
        "retired": True, "retired_at": R.TEMP_RETIRED_AT,
        "note": f"J0 市场温度自 {R.TEMP_RETIRED_AT} 整项退役（温度计方法论废弃、源文件已删）——不再参与新鲜度校验，本卡不显示温度读数；仓位档位改由 AMV 档位给出",
        "cap": cap_block, "source": cap_block["source"],
        "miss": None if cap_final is not None else "仓位上限：position_cap_latest.json 缺失/未生成",
    }
    if cap_final is None:
        miss.append(temp["miss"])
        freshness.append("J0 温度 = 已退役（不适用）｜仓位档位 ⚠ position_cap_latest.json 缺失/未生成")
    else:
        freshness.append(f"J0 温度 = 已退役（不适用，源头 {R.TEMP_RETIRED_AT} 撤除）")
        freshness.append(f"仓位档位 = AMV {(cap_doc or {}).get('regime') or '—'}档 → {int(cap_final)}%（position_cap_latest.json {(cap_doc or {}).get('trade_date') or '—'}）✅")

    sector, ladder, anomaly = _build_sector_and_events(R, M, date, date8, today, miss, freshness)

    if today:
        pack = lambda r: {"d": r["trade_date"][4:6] + "-" + r["trade_date"][6:8], "stage": r.get("stage") or "未判定",
                          "zt": r.get("zt_total"), "dt": r.get("dt_total"), "h": r.get("height"),
                          "lb2": r.get("lb2plus"), "reseal": _rnd(r.get("reseal_rate"), 2),
                          "ratio": _rnd(r["up_cnt"] / r["down_cnt"], 3) if r.get("down_cnt") else None}
        prev = yday or {}
        rt, rp = _rnd(today.get("reseal_rate"), 2), _rnd(prev.get("reseal_rate"), 2)
        sentiment = {
            "stage": today.get("stage"), "stage_note": today.get("stage_note"),
            "prev_stage": prev.get("stage"), "prev_stage_note": prev.get("stage_note"),
            "prev_date": _dash_date(prev.get("trade_date")),
            "day": {"zt": today.get("zt_total"), "dt": today.get("dt_total"), "h": today.get("height"),
                    "lb2": today.get("lb2plus"), "up": today.get("up_cnt"), "down": today.get("down_cnt"), "reseal": rt},
            "prev": {"zt": prev.get("zt_total"), "dt": prev.get("dt_total"), "h": prev.get("height"),
                     "lb2": prev.get("lb2plus"), "up": prev.get("up_cnt"), "down": prev.get("down_cnt"), "reseal": rp},
            "series": [pack(r) for r in srows][-20:], "n_series": len(srows),
            "extra": {"premium_today": today.get("premium"), "premium_prev": prev.get("premium"),
                      "premium_miss": M.get("premium_miss"), "promotion_today": M.get("promotion_today"),
                      "promotion_note": M.get("promotion_note"),
                      "promotion_prev": {"2b": prev.get("promotion_2b"), "3b": prev.get("promotion_3b"), "4b": prev.get("promotion_4b")},
                      "boom": _rnd(100 - rt, 2) if rt is not None else None,
                      "boom_prev": _rnd(100 - rp, 2) if rp is not None else None},
            "unseal": M.get("unseal") or [], "watch": M.get("watch") or [],
            "unseal_miss": None if (M.get("unseal") or []) else "退潮四条核对：MD 无 ❌/✅ 核对条（今日 MD 第三节是消息面，情绪数据走 track_pool.sentiment）",
            "watch_miss": None if (M.get("watch") or []) else "次日观察点：MD 无「次日观察点」块（今日在五节「明日盯盘重点」里给，不另列）",
            "quality_warn": M.get("quality_warn"),
            "source": f"data/track_pool.db::sentiment（trade_date={date8}，全窗 {len(srows)} 个交易日） + {md_rel} 三节",
            "miss": None,
        }
        freshness.append(f"情绪 = {date8} ✅")
    else:
        sentiment = {"miss": f"情绪：sentiment 表无 {date} 收盘行（ts='close'）", "unseal": [], "watch": [],
                     "unseal_miss": "退潮四条核对：sentiment 无当日行，无可核对条目",
                     "watch_miss": "次日观察点：sentiment 无当日行，无输入"}
        miss.append(sentiment["miss"])
        freshness.append("情绪 ⚠ 缺失/未对齐")

    sh_s, sh_last = _index_series(R, "000001.SH", date8, 2)
    sz_s, sz_last = _index_series(R, "399001.SZ", date8, 2)
    if sh_s and sz_s and sh_last == date8 and sz_last == date8:
        total = (sh_s[-1][5] or 0) + (sz_s[-1][5] or 0)
        prev_total = ((sh_s[-2][5] or 0) + (sz_s[-2][5] or 0)) if len(sh_s) > 1 and len(sz_s) > 1 else None
        inote = (f"V 型结构：11:30 全A {M['intraday_1130'][0]}%、科创50 盘中最低 {M['intraday_1130'][1]}%、创业板 {M['intraday_1130'][2]}% → {M['intraday_tail']}"
                 if M.get("intraday_1130") and M.get("intraday_tail") else None)
        turnover = {"total": total, "prev_total": prev_total,
                    "delta_pct": _rnd((total / prev_total - 1) * 100, 1) if prev_total else None,
                    "diff_pct": _rnd((total / prev_total - 1) * 100, 2) if prev_total else None,
                    "sh_yi": _rnd((sh_s[-1][5] or 0) / 1e8, 0), "sz_yi": _rnd((sz_s[-1][5] or 0) / 1e8, 0),
                    "prev_total_wan_yi": _rnd(prev_total / 1e12, 2) if prev_total else None,
                    "prev_date": _dash_date(_prev_trade_date(R, date8)),
                    "source": "eltdx 指数日线（000001.SH + 399001.SZ，不复权收盘定格）+ 日复盘 MD 0.3",
                    "intraday_note": inote, "miss": None}
    else:
        turnover = {"miss": f"成交额：eltdx 指数日线未覆盖复盘日 {date}"}
        miss.append(turnover["miss"])

    ra, pa, qmt = R._read_json(R.REAL_ACCOUNT_FILE), R._read_json(R.PAPER_ACCOUNT_FILE), R._read_json(R.QMT_CACHE_FILE)
    real_book = R._real_book(ra) if isinstance(ra, dict) else None
    paper_book = R._paper_book(pa) if isinstance(pa, dict) else None
    degraded = R._qmt_degraded(qmt)
    pos_miss = None if real_book else "实盘账本：data/panel/real_account.json 缺失或不是对象"
    if not paper_book:
        pos_miss = ((pos_miss + "；") if pos_miss else "") + "纸面账本：data/panel_v2/paper/paper_account.json 缺失或不是对象"
    positions = {"real": real_book, "paper": paper_book, "degraded": degraded, "rows": [],
                 "closed": (real_book or {}).get("closed") or [], "trade_today": M.get("trade_today"),
                 "risk": M.get("risk") or "",
                 "source": f"实盘 data/panel/real_account.json ｜ 纸面 data/panel_v2/paper/paper_account.json ｜ QMT 缓存 data/panel/real_positions.json 仅作连接提示 ｜ {md_rel} 四节（判断/风险原文）",
                 "miss": pos_miss}
    freshness.append(f"实盘账本 = real_account.json（status={real_book.get('status') or '—'}，持仓 {real_book.get('positions_n')} 只，平仓 {real_book.get('closed_n')} 笔）✅"
                     if real_book else "实盘账本 ⚠ 缺失")
    if paper_book:
        freshness.append(f"纸面账本 = paper_account.json（trade_date={paper_book.get('trade_date') or '—'}，持仓 {paper_book.get('positions_n')} 只，现金 {_th(paper_book.get('cash'), 2)}）✅")
    if pos_miss:
        miss.append(pos_miss)
    if degraded:
        freshness.append(f"QMT 柜台缓存 = {degraded.get('status')}（最后同步 {degraded.get('last_synced_at') or '—'}）——仅连接提示，不进读数")

    sc_rows = M.get("scenarios") or []
    scenarios = ({"trade_date": date, "plan_version": "MD 六节·情景-应对表",
                  "source": f"{md_rel} 六节（battle_plan.json 已退役，本卡不读旧文件）",
                  "rows": sc_rows, "open_default": ["情景"], "miss": None} if sc_rows
                 else {"miss": f"情景-应对：{md_rel} 未解析到四列「情景/触发条件/概率/应对」表（battle_plan.json 已退役，不再回退）",
                       "rows": [], "open_default": ["情景"]})
    if not sc_rows:
        miss.append(scenarios["miss"])
    freshness.append(f"情景-应对 = MD 六节 ✅（{len(sc_rows)} 条）" if sc_rows else "情景-应对 ⚠ MD 六节未解析到表")

    tomorrow = {"date": None, "rows": M.get("tomorrow") or [], "src": f"{md_rel} 五节", "miss": None}
    if (mm := re.search(r"（(\d{1,2})/(\d{1,2})\s*(周[一二三四五六日])）", _section(md_text, r"^## 五、", r"^## 六、"))):
        tomorrow["date"] = f"{date[:4]}-{int(mm.group(1)):02d}-{int(mm.group(2)):02d} {mm.group(3)}"
    gaps = M.get("gaps") or []
    gaps_note = None if gaps else "今日无缺口：MD 七节未勾选任何未完成项"
    news = {"asof_pre": M.get("news_asof_pre"), "asof_inc": M.get("news_asof_inc"),
            "pre": M.get("news_pre") or [], "inc": M.get("news_inc") or [],
            "driver": dict(M.get("news_driver") or {}, src=[md_rel] + (M.get("news_driver", {}).get("src") or [])),
            "pre_source": None, "miss": None}
    if not (M.get("news_driver") or {}).get("rows"):
        news["driver"]["rows_miss"] = "驱动归因：MD 无 1.3 编号驱动段（今日驱动走 §三 政策链）"
    snap_name = f"news_snapshot_{date8}.json"
    news["snapshot"] = {"path": f"data/panel/{snap_name}", "exists": os.path.exists(os.path.join(R.PANEL_DIR, snap_name))}
    news["inc_miss"] = None if news["inc"] else f"盘后增量：{snap_name} 不存在且无 news_increment_* 落盘件 → 增量消息无源（不回退其他日快照）"
    if not news["pre"] and not news["inc"]:
        if (pol := M.get("policy_chain") or []):
            news["pre"], news["pre_source"] = pol, f"md:§三 政策链（{snap_name} 不存在，回退 MD 原文）"
            freshness.append(f"消息面 = MD 三节政策链回退 ⚠（{snap_name} 不存在，{len(pol)} 条）")
        else:
            news["miss"] = f"消息面：{snap_name} 不存在，且 {md_rel} 三节无「受益链/资金验证」可解析条目"
            miss.append(news["miss"])
            freshness.append("消息面 ⚠ 无源（快照缺失 + MD 无政策链）")

    quotes_all = M.get("quote_rows") or []
    md_quotes = {"who": f"我的判断（摘自 {md_rel}，仅去除 MD 加粗标记，未改写语句）",
                 "rows": quotes_all, "count": len(quotes_all),
                 **{f"s{i}": next((q["text"] for q in quotes_all if q["key"] == f"s{i}"), "") for i in range(8)},
                 "miss": None if quotes_all else "我的判断：MD 无 `> 💡` 判断行"}
    head = {"date": date, "weekday": M.get("weekday") or "", "title": M.get("title") or "",
            "one": M.get("one") or "", "three": M.get("three") or [], "next": M.get("next") or "",
            "temp": M.get("temp_line") or "", "caliber": M.get("caliber") or "",
            "exec_note": M.get("exec_note") or "", "key_nums": []}
    gate = {"rows": M.get("gate_factors") or [], "final": M.get("gate_final") or {},
            "gates": M.get("gates") or [], "verdict": M.get("gate_verdict") or "",
            "pct": (M.get("gate_final") or {}).get("pct"), "amount": (M.get("gate_final") or {}).get("amount"),
            "source": f"{md_rel} 0.1（仓位闸门三因子）+ 〇节", "miss": None}
    if not gate["gates"]:
        gate["gates_miss"] = "三层闸门（大盘/板块/个股 红黄绿）：本日 MD 无 4.2 节，闸门改由 0.1「仓位闸门三因子」表给出"
    if not gate["rows"] and not gate["gates"]:
        gate["miss"] = f"仓位闸门：{md_rel} 未解析到 0.1 三因子表，也无 4.2 三层闸门"
        miss.append(gate["miss"])

    questions = {"rows": M.get("questions") or [], "source": f"{md_rel} 三问作答（首节表）", "miss": None}
    if not questions["rows"]:
        questions["miss"] = f"今日三问：{md_rel} 首节无「问题/答案/证据/台账」表"
        miss.append(questions["miss"])

    led = R._read_json(os.path.join(R.PANEL_DIR, "hyp_ledger.json"))
    ledger = {"hit": [], "miss": [], "pending": [], "source": "data/panel/hyp_ledger.json", "miss_note": None}
    if isinstance(led, list):
        ledger["hit"] = [x for x in led if x.get("status") == "hit" and str(x.get("verified") or "") == date]
        ledger["miss"] = [x for x in led if x.get("status") == "miss" and str(x.get("verified") or "") == date]
        ledger["pending"] = [x for x in led if x.get("status") == "pending" and str(x.get("raised") or "") == date8]
        ledger["total"] = len(led)
        if not (ledger["hit"] or ledger["miss"] or ledger["pending"]):
            ledger["miss_note"] = f"假设台账：hyp_ledger.json 共 {len(led)} 条，本日无核销/新增行"
    else:
        ledger["miss_note"] = "假设台账：data/panel/hyp_ledger.json 缺失或不是数组"
        miss.append(ledger["miss_note"])

    six = {"cells": [], "miss": None}
    try:
        doc = _SIX.load(date)
        for c in doc.get("cells") or []:
            six["cells"].append({"key": c.get("key"), "title": c.get("title"), "n": c.get("n_matched"),
                                 "chips": c.get("chips") or [], "basis": c.get("basis") or c.get("criteria") or "",
                                 "action": c.get("action") or "", "action_status": c.get("action_status")})
        six["date"] = (doc.get("meta") or {}).get("target_date")
        six["source"] = f"data/panel/review_six_cells_{date8}.json（六格视图同源，不重算）"
        direction = _BK._sector_direction(doc, date8)
        if sector is not None and direction:
            sector["direction"] = direction
        if not six["cells"]:
            six["miss"] = "六格：产物里 cells 为空"
            miss.append(six["miss"])
        else:
            freshness.append(f"六格摘要 = review_six_cells_{date8}.json ✅（{len(six['cells'])} 格）")
            if direction:
                freshness.append(f"板块方向 = 六格产物 ✅（{len(direction['blocks'])} 块：{'、'.join(b['title'] for b in direction['blocks'])}）")
    except Exception as e:  # noqa: BLE001
        six["miss"] = f"六格：{e}"
        miss.append(six["miss"])
        freshness.append("六格摘要 ⚠ 读取失败")
    if M.get("news_asof_pre") or M.get("news_asof_inc"):
        freshness.append(f"消息面 = 盘前快照 asof {M.get('news_asof_pre') or '—'} + 盘后增量覆盖至 {M.get('news_asof_inc') or '—'} ✅")

    head["key_nums"] = R._key_nums(amv, turnover, sentiment, gate, breadth)
    head["sector_line"] = sector["direction"].get("line") or "" if (sector is not None and sector.get("direction")) else ""
    head["lines"] = _BK._chart_lines(amv, turnover, sentiment, idx_rows, sector, positions)

    return {
        "ok": True,
        "meta": {"trade_date": date, "idx_date": date8, "generated_by": "app/plugins/review/review_chart.py（服务端装配）",
                 "md_source": md_rel, "miss": miss, "freshness": freshness,
                 "note": "本数据由服务端从唯一源实时装配（非静态快照）；缺数处标 rv-miss，不补数"},
        "head": head, "levels": levels, "index": {"rows": idx_rows, "source": "eltdx:指数日线 + MD 0.2/0.3/0.4"},
        "amv": amv, "breadth": breadth, "temp": temp, "turnover": turnover,
        "sector": sector, "ladder": ladder, "anomaly": anomaly, "sentiment": sentiment,
        "news": news, "positions": positions, "gate": gate, "tomorrow": tomorrow,
        "scenarios": scenarios, "gaps": gaps, "gaps_note": gaps_note, "md_quotes": md_quotes,
        "questions": questions, "ledger": ledger, "six": six,
    }
