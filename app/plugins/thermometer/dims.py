# -*- coding: utf-8 -*-
"""thermometer · 四维拆解（广度 / 接力 / 资金 / 位置），纯计算 + 只读取数。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.shared.plugin_kit import load_sibling_module as _load_sibling_module

_df = _load_sibling_module(__file__, __package__ or "", "thermometer", "dims_flow")
for _k in (
    "TARGET_WINDOW", "POSITION_WINDOW", "MIN_SAMPLE", "DIM_BANDS", "POSITION_CODE", "POSITION_MIN_ROWS",
    "_f", "pct_rank", "_sample_n", "band_of", "SENTIMENT_COLUMNS", "load_sentiment", "_item", "_dim",
    "_closes", "_daily_returns", "_corr", "_moving_avg", "position_series", "load_index_series",
    "position_block", "DRAGON_RE", "FLOW_SERIES_FILE", "MARGIN_SERIES_FILE", "DRAGON_SERIES_FILE",
    "parse_index_flow_series", "load_index_flow_series", "load_dragon_series", "parse_dragon_series",
    "load_dragon_series_file", "parse_panic_series", "parse_margin_series", "load_margin_series",
):
    globals()[_k] = getattr(_df, _k)


def _norm_d8(val: Any) -> str:
    s = str(val or "").replace("-", "").strip()[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def _sorted_rows(src: Optional[Dict[str, Any]], req_key: str) -> List[Dict[str, Any]]:
    return sorted([r for r in ((src or {}).get("rows") or []) if r.get(req_key) is not None], key=lambda r: str(r.get("date")))


def _sentiment_items(rows: List[Dict[str, Any]]) -> Dict[str, List[Optional[float]]]:
    col = lambda name: [_df._f(r.get(name)) for r in rows]
    up, down, zt, ever = col("up_cnt"), col("down_cnt"), col("zt_total"), col("zt_ever")
    return {
        "up_ratio": [None if (u is None or d is None or (u + d) == 0) else u / (u + d) for u, d in zip(up, down)],
        "zt_total": zt, "dt_total": col("dt_total"), "height": col("height"), "lb2plus": col("lb2plus"),
        "burst": [None if (a is None or not b) else (b - a) / b for a, b in zip(zt, ever)],
        "promotion": col("promotion_2b"),
        "trade_date": [str(r.get("trade_date") or "") for r in rows],
    }


def _attach_prev(item: Dict[str, Any], vals: List[Optional[float]], window: int, *, raw_val: Optional[float] = None, scale: float = 1.0) -> None:
    if len(vals) < 2 or vals[-2] is None:
        return
    prev_pct = _df.pct_rank(vals[:-1], vals[-2], window)
    raw = vals[-2] if raw_val is None else raw_val
    if raw is not None and prev_pct is not None:
        item["prev_raw"], item["prev_percentile"] = round(float(raw) * scale, 2), round(float(prev_pct), 4)


def build_dims(
    rows: List[Dict[str, Any]], index: Optional[Dict[str, Any]] = None, *,
    promo_rate: Optional[float] = None, promo_base: Optional[int] = None, promo_label: Optional[str] = None,
    panic_median_q: Optional[float] = None, panic_amount_q: Optional[float] = None,
    panic_median: Optional[float] = None, panic_amount: Optional[float] = None,
    flow_series: Optional[Dict[str, Any]] = None, index_flow: Optional[Dict[str, Any]] = None,
    dragon: Optional[Dict[str, Any]] = None, row_source: str = "sentiment",
    panic_series: Optional[Dict[str, Any]] = None, margin_series: Optional[Dict[str, Any]] = None,
    dragon_series: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """四维装配（广度 / 接力 / 资金 / 位置）。"""
    _f, pct_rank, _sample_n, _item, _dim, TW = _df._f, _df.pct_rank, _df._sample_n, _df._item, _df._dim, _df.TARGET_WINDOW
    ser, n = _sentiment_items(rows), len(rows)
    window = min(TW, n)
    asof = ser["trade_date"][-1] if ser["trade_date"] else None
    prev_asof = ser["trade_date"][-2] if len(ser["trade_date"]) >= 2 else None
    is_v2 = row_source == "emotion_v2"
    src_prefix = "emotion_v2" if is_v2 else "sentiment"
    last = lambda name: ser[name][-1] if ser[name] else None

    def ser_item(key: str, label: str, col_key: str, unit: str, *, direction: str = "high_hot", scale: float = 1.0, src_col: Optional[str] = None) -> Dict[str, Any]:
        val = last(col_key)
        return _item(key, label, None if val is None else val * scale, direction=direction, pct=pct_rank(ser[col_key], val, window), base=_sample_n(ser[col_key], window), source="%s:%s" % (src_prefix, src_col or col_key), unit=unit)

    # ① 广度
    breadth_items = [
        ser_item("up_ratio", "上涨家数占比", "up_ratio", "%", scale=100.0, src_col="up_cnt/down_cnt"),
        ser_item("zt_total", "涨停家数", "zt_total", "家"),
        ser_item("dt_total", "跌停家数", "dt_total", "家", direction="low_hot"),
        _item("median_pct", "全A中位涨跌", panic_median, direction="high_hot", pct=None if panic_median_q is None else float(panic_median_q) / 100.0, base=None if panic_median_q is None else 250, source="panic:items.median", unit="%", used=panic_median_q is not None, why="上游 /api/panic 未提供（250 日分位）" if panic_median_q is None else ""),
    ]
    breadth_note = ("%d 日基（emotion v2.0 沪深非 ST kline 现算，现 %d 行；全A中位为 panic 250 日基）" if is_v2 else "%d 日基（sentiment 收盘行现 %d 行；全A中位为 panic 250 日基）") % (window, n)
    dims = [_dim("breadth", "广度", breadth_items, note=breadth_note)]

    # ② 接力
    raw_lbl = (promo_label or "").strip()
    promo_title = "涨停连板率（基准 20%）" if not raw_lbl else (raw_lbl if "基准" in raw_lbl else "%s（基准 20%%）" % raw_lbl)
    eff_promo_rate, eff_promo_base = promo_rate, promo_base
    if eff_promo_rate is None and is_v2 and last("promotion") is not None:
        eff_promo_rate = float(last("promotion")) / 100.0
        if eff_promo_base is None and rows and isinstance(rows[-1].get("promotion_base"), (int, float)):
            eff_promo_base = int(rows[-1]["promotion_base"])
    promo_item = _item(
        "promotion", promo_title, None if eff_promo_rate is None else float(eff_promo_rate) * 100.0,
        direction="high_hot", pct=None if eff_promo_rate is None else pct_rank(ser["promotion"], float(eff_promo_rate) * 100.0, window),
        base=_sample_n(ser["promotion"], window), source="%s:all_zt" % src_prefix if is_v2 else "sentiment:promotion_2b", unit="%",
    )
    _attach_prev(promo_item, ser["promotion"], window)
    promo_item["denominator"] = eff_promo_base
    if eff_promo_base is not None and eff_promo_base < 10:
        promo_item["used"], promo_item["why"] = False, "样本不足：分母仅 %d 只（<10），不给分" % eff_promo_base
    elif eff_promo_rate is None:
        promo_item["used"], promo_item["why"] = False, "上游 emotion 未提供涨停连板率（无样本）"
    burst_item = _item(
        "burst", "炸板率" if is_v2 else "炸板率（只看分位）",
        (None if last("burst") is None else round(float(last("burst")) * 100.0, 2)) if is_v2 else None,
        direction="low_hot", pct=pct_rank(ser["burst"], last("burst"), window),
        base=_sample_n(ser["burst"], window), source="%s:zt_ever/zt_total" % src_prefix,
        unit="%" if is_v2 else "", text=None if is_v2 else "%d 日分位（绝对值不可比，自算偏高）" % window,
    )
    dims.append(_dim("relay", "接力", [ser_item("height", "最高板", "height", "板"), ser_item("lb2plus", "连板数（2 板+）", "lb2plus", "家"), promo_item, burst_item], note="涨停连板率分母 <10 只时不参与"))

    # ③ 资金：量能 + 主力资金 + 龙虎榜 + 两融净买
    amt_rows = _sorted_rows(panic_series, "amount_ratio")
    amt_val = _f(panic_amount)
    if amt_val is None and amt_rows and asof and str(amt_rows[-1]["date"]) == str(asof):
        amt_val = _f(amt_rows[-1].get("amount_ratio"))
    amt_pct, amt_base, amt_src = None, None, "panic:items.amount"
    if amt_val is not None and amt_rows:
        last_d, last_v = str(amt_rows[-1]["date"]), _f(amt_rows[-1].get("amount_ratio"))
        same_today = asof and last_d == str(asof) and (panic_amount is None or (last_v is not None and abs(last_v - amt_val) < 1e-4))
        amt_pool = [r["amount_ratio"] for r in amt_rows] if same_today else ([r["amount_ratio"] for r in amt_rows if not asof or str(r["date"]) < str(asof)] + [amt_val])
        amt_pct, amt_base, amt_src = pct_rank(amt_pool, amt_val, TW), _sample_n(amt_pool, TW), "panic_breadth:amount_ratio（全交易日 250 日分位）"
    elif panic_amount_q is not None:
        amt_pct, amt_base = float(panic_amount_q) / 100.0, 250
    amount_item = _item("amount", "量能（成交额/昨日）", amt_val, direction="high_hot", pct=amt_pct, base=amt_base, source=amt_src, unit="×", used=amt_pct is not None, why="上游 /api/panic 与 panic_breadth 均未提供量能比（250 日分位）" if amt_pct is None else "")

    fs_rows = _sorted_rows(flow_series, "zc_pct")
    flow_pct = flow_base = None
    if fs_rows:
        fs_vals, fs_last = [r["zc_pct"] for r in fs_rows], fs_rows[-1]
        flow_ratio, net_yi, flow_date = _f(fs_last.get("zc_pct")), _f(fs_last.get("main_net_yi")), str(fs_last.get("date"))
        flow_net = None if net_yi is None else net_yi * 1e8
        flow_pct, flow_base = pct_rank(fs_vals, flow_ratio, TW), _sample_n(fs_vals, TW)
        flow_hist = [{"date": str(r["date"]), "main_ratio": _f(r.get("zc_pct")), "main_net": None if r.get("main_net_yi") is None else r["main_net_yi"] * 1e8} for r in reversed(fs_rows[-5:])]
        flow_src = "L2 序列 %d 条（%s~%s，data/panel/%s，L2_AMO 复刻口径）" % (len(fs_rows), fs_rows[0]["date"], flow_date, _df.FLOW_SERIES_FILE)
    else:
        elt_rows = _sorted_rows(index_flow, "main_ratio")
        elt_last = elt_rows[-1] if elt_rows else None
        flow_ratio, flow_net, flow_date = (_f(elt_last.get("main_ratio")), _f(elt_last.get("main_net")), str(elt_last.get("date"))) if elt_last else (None, None, None)
        flow_hist = [{"date": str(r.get("date")), "main_ratio": _f(r.get("main_ratio")), "main_net": _f(r.get("main_net"))} for r in reversed(elt_rows)]
        flow_src = "eltdx money_flow.daily('sh880008')（降级：一次请求，5 日原值）"
    flow_text = " · ".join([b for b in (
        "主力净额 %+.2f 亿" % (flow_net / 1e8) if flow_net is not None else "",
        ("5 日占成交（新→旧）%s%%" % " / ".join("%+.2f" % h["main_ratio"] for h in flow_hist if h["main_ratio"] is not None)) if len(flow_hist) > 1 else "",
        flow_src,
    ) if b]) if flow_ratio is not None else None

    asof8, flow_d8 = _norm_d8(asof), _norm_d8(flow_date)
    flow_stale = bool(flow_ratio is not None and flow_pct is not None and not (flow_d8 and asof8 and flow_d8 >= asof8))
    if flow_ratio is None:
        flow_used, flow_why = False, "缺分位：%s" % (((flow_series or {}).get("reason") or (index_flow or {}).get("reason") or "主力资金序列与实时请求都没数"))
    elif flow_pct is None:
        flow_used, flow_why = False, "缺分位：序列不足 5 日，不拿单点值当分位"
    elif flow_stale:
        flow_used, flow_why = False, "序列陈旧（最新 %s，情绪侧 %s）：分位仅供参考，不参与打分" % (flow_date or "缺", asof or "缺")
    else:
        flow_used, flow_why = True, ""
    flow_item = _item("main_ratio", "主力资金（880008 占成交）", flow_ratio, direction="high_hot", pct=flow_pct, base=flow_base, source="%s · 占成交%% = 主力净额/成交额 · 250 日分位" % flow_src if flow_pct is not None else flow_src, unit="%", text=flow_text, used=flow_used, why=flow_why)
    flow_item.update(asof=flow_date, main_net_yi=None if flow_net is None else round(flow_net / 1e8, 2), history=flow_hist, source_kind="series" if fs_rows else "live", stale=flow_stale)

    ht_rows = [r for r in ((dragon or {}).get("rows") or []) if r.get("net_sum") is not None]
    fb_rows = [r for r in ((dragon_series or {}).get("rows") or []) if r.get("net_sum") is not None]
    ht_last_d, fb_last_d = (str(ht_rows[-1]["date"]) if ht_rows else None), (str(fb_rows[-1]["date"]) if fb_rows else None)
    use_ht = (len(ht_rows) >= _df.MIN_SAMPLE and ((asof and ht_last_d == str(asof)) or not fb_rows or (ht_last_d and fb_last_d and ht_last_d >= fb_last_d))) or (bool(ht_rows) and not fb_rows)
    dg_rows, dg_src, dg_why = (
        (ht_rows, "xiaoshi_cache hithink_*_dragon.json（net_value 汇总）", (dragon or {}).get("reason") or "缓存无当日文件")
        if use_ht else (fb_rows, "东财龙虎榜日汇总 → data/panel_v2/thermometer/dragon_market_series.json", (dragon_series or {}).get("reason") or (dragon or {}).get("reason") or "缺龙虎榜日汇总序列")
    )
    dg_vals = [r["net_sum"] for r in dg_rows if r.get("net_sum") is not None]
    dg_today = dg_vals[-1] if dg_vals else None
    dg_item = _item("dragon", "龙虎榜净买额（全市场合计）", None if dg_today is None else dg_today / 1e8, direction="high_hot", pct=None if dg_today is None else pct_rank(dg_vals, dg_today, TW), base=_sample_n(dg_vals, TW) or None, source=dg_src, unit="亿", used=None if dg_today is not None else False, why=dg_why)
    dg_item.update(asof=dg_rows[-1]["date"] if dg_rows else None, sample_n=dg_rows[-1].get("n") if dg_rows else None)
    _attach_prev(dg_item, dg_vals, TW, scale=1e-8)

    mg_rows = _sorted_rows(margin_series, "rz_net_yi")
    mg_last = mg_rows[-1] if mg_rows else None
    mg_date = str(mg_last["date"]) if mg_last else None
    mg_net_yi, mg_net_pct, mg_bal_yi, mg_buy_pct = (_f(mg_last.get(k)) if mg_last else None for k in ("rz_net_yi", "rz_net_pct_amt", "rz_bal_yi", "rz_buy_pct_amt"))
    mg_key = "rz_net_pct_amt" if (mg_last and mg_net_pct is not None) else "rz_chg_pct"
    mg_vals = [_f(r.get(mg_key)) for r in mg_rows]
    mg_cur = _f(mg_last.get(mg_key)) if mg_last else None
    mg_pct = pct_rank(mg_vals, mg_cur, TW) if mg_cur is not None else None
    mg_base = _sample_n(mg_vals, TW) if mg_rows else None
    mg_is_t1 = bool(mg_date and prev_asof and mg_date == str(prev_asof))
    mg_fresh = bool(mg_date and asof and mg_date == str(asof)) or mg_is_t1
    mg_stale, mg_used = bool(mg_rows and mg_pct is not None and not mg_fresh), bool(mg_rows and mg_pct is not None and mg_fresh)
    mg_why = (
        ((margin_series or {}).get("reason") or "缺两融序列（先跑 tools/market_temp/margin_market_daily.py）") if not mg_rows
        else ("缺分位：两融序列不足 5 日" if mg_pct is None else ("两融序列陈旧（最新 %s，允许到 T-1=%s）：分位仅供参考，不参与打分" % (mg_date or "缺", prev_asof or "缺") if mg_stale else ""))
    )
    mg_bits = [b for b in ("占成交 %+.2f%%" % mg_net_pct if mg_net_pct is not None else "", "融资余额 %.1f 亿" % mg_bal_yi if mg_bal_yi is not None else "", "T-1 披露（%s）" % mg_date if mg_is_t1 else ("数据日 %s" % mg_date if mg_date else "")) if b]
    mg_item = _item("margin_net", "两融净买（全市场融资净买入）", mg_net_yi, direction="high_hot", pct=mg_pct, base=mg_base, source="eltdx market_margin_summary · %s 250 日分位" % ("融资净买入占成交%" if mg_key == "rz_net_pct_amt" else "融资余额日环比%"), unit="亿", text=" · ".join(mg_bits) or None, used=mg_used, why=mg_why)
    mg_item.update(asof=mg_date, t_minus_1=mg_is_t1, stale=mg_stale, rz_net_pct_amt=mg_net_pct, rz_bal_yi=mg_bal_yi, rz_buy_pct_amt=mg_buy_pct)
    if len(mg_rows) >= 2:
        _attach_prev(mg_item, mg_vals, TW, raw_val=_f(mg_rows[-2].get("rz_net_yi")))

    capital_items = [amount_item, flow_item, dg_item, mg_item]
    cap_bits = [
        "%d/%d 项参与" % (sum(1 for it in capital_items if it["used"]), len(capital_items)),
        ("主力资金缺" if flow_ratio is None else ("主力资金序列陈旧（分位仅供参考）" if flow_stale else ("主力资金缺分位" if not flow_used else ("主力资金 %d 日分位" % flow_base if flow_base else "主力资金有分位")))),
        ("两融净买 %d 日分位（%s）" % (mg_base or 0, "T-1" if mg_is_t1 else "当日") if mg_used else ("两融序列陈旧（分位仅供参考）" if mg_stale else "两融净买缺")),
    ]
    cap_dim = _dim("capital", "资金", capital_items, note=" · ".join(cap_bits))
    if flow_ratio is not None and len(flow_hist) > 1:
        cap_dim["flow_compare"] = "5日占成交 " + "/".join("%+.2f" % h["main_ratio"] for h in flow_hist if h["main_ratio"] is not None) + "%（新→旧）" + (" · 净额 %+.2f 亿" % (flow_net / 1e8) if flow_net is not None else "")
    cap_dim.update(flow_asof=flow_date, flow_source="series" if fs_rows else "live", flow_stale=flow_stale, margin_asof=mg_date)
    dims.append(cap_dim)

    # ④ 位置（880008 全A）
    pos_dim, pos_items, probe, pos_asof = _df.position_block(index)
    pos8 = _norm_d8(pos_asof)
    probe.update(asof=asof, tail_patched=bool(((index or {}).get("meta") or {}).get("tail_patched")), fresh=bool(pos8 and asof8 and pos8 >= asof8))
    if pos_items and pos_items[0]["used"]:
        if not probe["fresh"]:
            why = "位置序列最新 %s，缺至 %s（不拿旧点位冒充今日）" % (pos_asof or "缺", asof or "缺")
            probe["reason"] = why
            for it in pos_items:
                it.update(used=False, stale=True, why=why)
            pos_dim = _dim("position", "位置", pos_items, note=why)
        else:
            note_bits = [b for b in (pos_dim["note"], "数据日 %s（情绪库 %s）" % (pos_asof, asof) if pos8 > asof8 else "", "行情补尾" if probe["tail_patched"] else "") if b]
            pos_dim["note"] = " · ".join(note_bits)
    dims.append(pos_dim)

    return {
        "ok": True, "asof": asof, "emotion_source": row_source, "margin_asof": mg_date,
        "sentiment_rows": n, "sentiment_window": window, "target_window": TW, "position_asof": pos_asof,
        "flow_series": [{"date": str(r.get("date")), "net_yi": _f(r.get("main_net_yi")), "zc_pct": _f(r.get("zc_pct"))} for r in fs_rows[-60:]],
        "dims": dims,
        "missing": [{"dim": d["key"], "dim_label": d["label"], "key": m["key"], "label": m["label"], "why": m["why"]} for d in dims for m in d["missing"]],
        "position_probe": probe,
        "caliber": {
            "score": "子项 0–100 分位，方向统一为越高越热；维内等权平均，缺失跳过并按有效项归一",
            "window": "目标 250 日；情绪侧来源 %s（%d 行 → %d 日基）；全A中位/量能用 panic_breadth 全交易日 250 日分位；位置用 880008 的 250 日分位；主力资金用 L2 历史序列的 250 日分位；两融净买用 eltdx 全市场汇总 250 日分位" % (row_source, n, window),
            "capital": "资金四项：量能（panic_breadth 全交易日 250 日基）/ 主力资金（880008 占成交，L2 历史序列 250 日分位；序列读不到才退回 eltdx 一次请求并标缺分位）/ 龙虎榜净买额（hithink 缓存 %d 日基）/ 两融净买（eltdx 全市场汇总，占成交%%取 250 日分位，T-1 披露，替代停披露北向）" % (len(dg_vals),),
            "main_flow": "来源优先级 ① data/panel/%s（生产脚本 夏天-activity/工具/build_index_flow_series.py；L2 .cah × l2_mf 公式，%d 条）→ 主值 zc_pct（占成交 %%）取 250 日分位（严格小于 + 0.5×等于，样本 <5 → 缺）；② 序列不可读 → eltdx money_flow.daily('sh880008')（一次请求 5 条，只展示读数、标缺分位）。两套口径不可比、不互相校验、不混算分位；序列最新日早于情绪侧 asof → 分位只标「仅供参考」、不参与打分" % (_df.FLOW_SERIES_FILE, len(fs_rows)),
            "relay_burst": "炸板率与 emotion v2.0 沪深非 ST 同源现算（绝对值与 250 日分位口径一致）" if is_v2 else "炸板率只用分位、不展示绝对值（旧 sentiment 自算偏高约 7.5pp）",
            "no_composite": "四维之间不加权合成，各自独立展示；情绪总分仍由 emotion 提供",
            "position_gate": "位置用 880008 全A（vipdoc 历史 + eltdx 尾部补齐）；序列最新日须覆盖至（≥）情绪侧 asof 才参与，否则整维标缺（不拿旧点位冒充今日）",
        },
    }
