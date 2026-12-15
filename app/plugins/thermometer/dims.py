# -*- coding: utf-8 -*-
"""thermometer · 四维拆解（广度 / 接力 / 资金 / 位置），纯计算 + 只读取数。

## 为什么在本插件算

四维是**新指标**，owner 就在本插件；它不替代也不重算情绪总分与恐慌广度——
总分仍在 emotion（口径 v1.1），恐慌仍在 core panic_calc。本模块只做两件事：
① 从 `track_pool.db::sentiment`（58 个收盘日）与 `kline`（000985.SZ）取原始值；
② 把每个子项转成 0–100 分位、方向统一成「越高越热」，维内等权平均。

三个上游事实由前端透传（它们各有 owner，本模块不重算）：
`promo_rate` / `promo_base` 来自 emotion payload（`today.promotion_2b` / `promotion_base`），
`panic_median_q` / `panic_amount_q` 来自 `/api/panic` 的 250 日分位（`items[].percentile`）。
缺省不传 → 该项标「缺」不参与，**绝不填 0**。

## 分位口径（与 emotion/engine.pct_rank 同式，实现独立）

跨插件不许 import（CONTRACT §8），所以这里重写了一份**同一公式**并加了对照测试
（`tests/test_thermometer_dims.py::test_pct_rank_matches_emotion_engine`，随机样本逐点比对）：
`(窗口内严格小于 + 0.5×等于) / 样本数`，窗口含当日，样本 <5 → None。

## 窗口（重要：这里是"要求 250 日、用现有样本")

主人要求 250 日滚动分位。实际可用样本：
- `sentiment` 只有 **58 个 `ts='close'` 行**（41 列里有 up_cnt/down_cnt/zt_total/dt_total/height/lb2plus/
  promotion_2b/rz_bal，没有全A中位列）→ 情绪侧子项**最多 58 日分位**，返回里带 `base` 标明实际样本数；
- 全A中位与量能只有 `/api/panic` 的 **250 日分位**（唯一源，透传使用）；
- 位置维度用 `kline`（1269 天）→ 真 250 日分位。
每个子项都带 `base`，页面与报告逐项标注，不把 58 日说成 250 日。

## 资金维度：主力资金的历史分位（2026-11-06 加）

`data/panel/index_flow_series_880008.json`（生产脚本 `夏天-activity/工具/build_index_flow_series.py`）
带 507 条 880008 全A 主力资金日序列（2024-09-30~2026-11-05，`zc_pct` = 主力净额/成交额），
所以「今天这个资金热度在历史上算高还是低」可以直接用本模块的 `pct_rank` 取 **250 日分位**，
不再只给一个孤零零的单点读数。口径是 `0.3×主力买入 + 0.7×主动买入`（L2_AMO 复刻），
**不是** eltdx `money_flow` 的原始分档——两者数字不可比、不互相校验、不混算分位：
序列可用时全用它；序列读不到才退回 eltdx 一次请求的 5 日原值，并把该项标「缺分位」。
**这份 json 是缓存，不是权威源**：序列最新日 ≠ 情绪侧当日 → 分位只展示并标「仅供参考」，
**不参与打分**（判断写死在 `build_dims` 里，不靠外部约定）。

## 方向统一（越高越热）

| 子项 | 原始方向 | 处理 |
|---|---|---|
| 上涨家数占比 / 涨停家数 / 最高板 / 连板数 / 晋级率 / 全A中位 / 量能 | 高 = 热 | 分位直接用 |
| 跌停家数 / 炸板率 | 高 = 冷 | `1 − 分位` |
| 距 MA20 / MA60 偏离、距 250 日高 | 高（偏离正、回撤浅）= 热 | 分位直接用 |

## 位置维度：数据闸门（当前不通过）

主人指定 `000985.SZ`。库内该序列实测：1269 天（2021-08-02..2026-10-29）、close 10.58–24.70、
日中位成交额 0.29 亿元、与 `000001.SH` 日收益相关 **0.36**、与 `000300.SH` 相关 0.24 ——
**不是中证全指指数序列**（量级与相关性都不对）。`000985.SH` 有 2778 天但只到 2016-06-13。

因此位置维度带**相关性闸门**：`000985.SZ` 与 `000001.SH` 日收益相关 <0.80 即判「非全指序列」，
整维标「缺」并回传体检证据（`position_probe`）。哪天真正的全指日线进库，闸门自动放行、位置自动有数，
不需要改代码；如果换代码，只改 `POSITION_CODE` 一个常量。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: 情绪侧子项的目标窗口（实际样本不足时降级并标 base）
from app.shared.plugin_kit import load_sibling_module as _load_sibling_module

_df = _load_sibling_module(__file__, __package__ or "", "thermometer", "dims_flow")
TARGET_WINDOW = _df.TARGET_WINDOW
POSITION_WINDOW = _df.POSITION_WINDOW
MIN_SAMPLE = _df.MIN_SAMPLE
DIM_BANDS = _df.DIM_BANDS
POSITION_CODE = _df.POSITION_CODE
POSITION_MIN_ROWS = _df.POSITION_MIN_ROWS
_f = _df._f
pct_rank = _df.pct_rank
_sample_n = _df._sample_n
band_of = _df.band_of
SENTIMENT_COLUMNS = _df.SENTIMENT_COLUMNS
load_sentiment = _df.load_sentiment
_item = _df._item
_dim = _df._dim
_closes = _df._closes
_daily_returns = _df._daily_returns
_corr = _df._corr
_moving_avg = _df._moving_avg
position_series = _df.position_series
load_index_series = _df.load_index_series
position_block = _df.position_block
DRAGON_RE = _df.DRAGON_RE
FLOW_SERIES_FILE = _df.FLOW_SERIES_FILE
MARGIN_SERIES_FILE = _df.MARGIN_SERIES_FILE
DRAGON_SERIES_FILE = _df.DRAGON_SERIES_FILE
parse_index_flow_series = _df.parse_index_flow_series
load_index_flow_series = _df.load_index_flow_series
load_dragon_series = _df.load_dragon_series
parse_dragon_series = _df.parse_dragon_series
load_dragon_series_file = _df.load_dragon_series_file
parse_panic_series = _df.parse_panic_series
parse_margin_series = _df.parse_margin_series
load_margin_series = _df.load_margin_series

def _norm_d8(val: Any) -> str:
    """日期规整为 8 位 YYYYMMDD；非法返回空串。"""
    s = str(val or "").replace("-", "").strip()[:8]
    return s if len(s) == 8 and s.isdigit() else ""


# ---------------------------------------------------------------- 三个横截面维度

def _sentiment_items(rows: List[Dict[str, Any]]) -> Dict[str, List[Optional[float]]]:
    """sentiment 收盘行 → 各子项的原始序列（升序）。"""
    def col(name):
        return [_f(r.get(name)) for r in rows]

    up = col("up_cnt")
    down = col("down_cnt")
    ratio = []
    for u, d in zip(up, down):
        ratio.append(None if (u is None or d is None or (u + d) == 0) else u / (u + d))
    zt = col("zt_total")
    ever = col("zt_ever")
    burst = []
    for a, b in zip(zt, ever):
        burst.append(None if (a is None or not b) else (b - a) / b)
    return {
        "up_ratio": ratio,
        "zt_total": zt,
        "dt_total": col("dt_total"),
        "height": col("height"),
        "lb2plus": col("lb2plus"),
        "burst": burst,
        "promotion": col("promotion_2b"),
        "trade_date": [str(r.get("trade_date") or "") for r in rows],
    }


def build_dims(rows: List[Dict[str, Any]], index: Optional[Dict[str, Any]] = None, *,
               promo_rate: Optional[float] = None,
               promo_base: Optional[int] = None,
               promo_label: Optional[str] = None,
               panic_median_q: Optional[float] = None,
               panic_amount_q: Optional[float] = None, panic_median: Optional[float] = None,
               panic_amount: Optional[float] = None,
               flow_series: Optional[Dict[str, Any]] = None,
               index_flow: Optional[Dict[str, Any]] = None,
               dragon: Optional[Dict[str, Any]] = None,
               row_source: str = "sentiment",
               panic_series: Optional[Dict[str, Any]] = None,
               margin_series: Optional[Dict[str, Any]] = None,
               dragon_series: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """四维装配。`rows` = emotion v2.0 kline 现算收盘行或 sentiment 收盘行（升序）；
    `index` = 880008 日线（`load_index_series`）；`panic_series` = `panic_breadth.json` 全交易日序列；
    `margin_series` = 全市场两融日序列（`load_margin_series`，替代停披露北向，T-1 披露）。
    """
    ser = _sentiment_items(rows)
    n = len(rows)
    window = min(TARGET_WINDOW, n)
    asof = ser["trade_date"][-1] if ser["trade_date"] else None
    prev_asof = ser["trade_date"][-2] if len(ser["trade_date"]) >= 2 else None
    is_v2 = (row_source == "emotion_v2")
    src_prefix = "emotion_v2" if is_v2 else "sentiment"

    def last(name):
        vals = ser[name]
        return vals[-1] if vals else None

    # ---- ① 广度：上涨家数占比 / 涨停 / 跌停 / 全A中位
    breadth_items = [
        _item("up_ratio", "上涨家数占比", None if last("up_ratio") is None else last("up_ratio") * 100,
              direction="high_hot", pct=pct_rank(ser["up_ratio"], last("up_ratio"), window),
              base=_sample_n(ser["up_ratio"], window), source="%s:up_cnt/down_cnt" % src_prefix, unit="%"),
        _item("zt_total", "涨停家数", last("zt_total"), direction="high_hot",
              pct=pct_rank(ser["zt_total"], last("zt_total"), window),
              base=_sample_n(ser["zt_total"], window), source="%s:zt_total" % src_prefix, unit="家"),
        _item("dt_total", "跌停家数", last("dt_total"), direction="low_hot",
              pct=pct_rank(ser["dt_total"], last("dt_total"), window),
              base=_sample_n(ser["dt_total"], window), source="%s:dt_total" % src_prefix, unit="家"),
        _item("median_pct", "全A中位涨跌", panic_median, direction="high_hot",
              pct=None if panic_median_q is None else float(panic_median_q) / 100.0,
              base=None if panic_median_q is None else 250,
              source="panic:items.median", unit="%",
              used=panic_median_q is not None,
              why="上游 /api/panic 未提供（250 日分位）" if panic_median_q is None else ""),
    ]
    breadth_note = (
        "%d 日基（emotion v2.0 沪深非 ST kline 现算，现 %d 行；全A中位为 panic 250 日基）" % (window, n)
        if is_v2
        else "%d 日基（sentiment 收盘行现 %d 行；全A中位为 panic 250 日基）" % (window, n)
    )
    dims = [_dim("breadth", "广度", breadth_items, note=breadth_note)]

    # ---- ② 接力：最高板 / 连板 / 涨停连板率 / 炸板率
    _raw_promo_lbl = (promo_label or "").strip()
    if not _raw_promo_lbl:
        _promo_title = "涨停连板率（基准 20%）"
    elif "基准" in _raw_promo_lbl:
        _promo_title = _raw_promo_lbl
    else:
        _promo_title = "%s（基准 20%%）" % _raw_promo_lbl

    eff_promo_rate = promo_rate
    eff_promo_base = promo_base
    if eff_promo_rate is None and is_v2 and last("promotion") is not None:
        eff_promo_rate = float(last("promotion")) / 100.0
        if eff_promo_base is None and rows:
            raw_base = rows[-1].get("promotion_base")
            eff_promo_base = int(raw_base) if isinstance(raw_base, (int, float)) else None

    promo_item = _item(
        "promotion", _promo_title,
        None if eff_promo_rate is None else float(eff_promo_rate) * 100.0,
        direction="high_hot",
        pct=None if eff_promo_rate is None else pct_rank(ser["promotion"], float(eff_promo_rate) * 100.0, window),
        base=_sample_n(ser["promotion"], window),
        source="%s:all_zt" % src_prefix if is_v2 else "sentiment:promotion_2b",
        unit="%",
    )
    # 附前日晋级率供前端淡色对比条（只在样本足够时提供）
    if len(ser["promotion"]) >= 2 and ser["promotion"][-2] is not None:
        prev_p_raw = ser["promotion"][-2]
        prev_p_pct = pct_rank(ser["promotion"][:-1], prev_p_raw, window)
        if prev_p_pct is not None:
            promo_item["prev_raw"] = round(float(prev_p_raw), 2)
            promo_item["prev_percentile"] = round(float(prev_p_pct), 4)
    # 分母样本（昨日全涨停家数，兼容老昨日 2 板）由 emotion 透传或 v2 现算提供；它是「样本是否足够」的唯一判据
    promo_item["denominator"] = eff_promo_base
    if eff_promo_base is not None and eff_promo_base < 10:
        promo_item["used"] = False
        promo_item["why"] = "样本不足：分母仅 %d 只（<10），不给分" % eff_promo_base
    elif eff_promo_rate is None:
        promo_item["used"] = False
        promo_item["why"] = "上游 emotion 未提供涨停连板率（无样本）"

    if is_v2:
        burst_raw = None if last("burst") is None else round(float(last("burst")) * 100.0, 2)
        burst_item = _item(
            "burst", "炸板率", burst_raw, direction="low_hot",
            pct=pct_rank(ser["burst"], last("burst"), window),
            base=_sample_n(ser["burst"], window), source="emotion_v2:zt_ever/zt_total", unit="%",
        )
    else:
        # 旧 sentiment 表自算偏高 ~7.5pp，回退模式只出分位、不出绝对值
        burst_item = _item(
            "burst", "炸板率（只看分位）", None, direction="low_hot",
            pct=pct_rank(ser["burst"], last("burst"), window),
            base=_sample_n(ser["burst"], window), source="sentiment:zt_ever/zt_total",
            text="%d 日分位（绝对值不可比，自算偏高）" % window,
        )

    relay_items = [
        _item("height", "最高板", last("height"), direction="high_hot",
              pct=pct_rank(ser["height"], last("height"), window),
              base=_sample_n(ser["height"], window), source="%s:height" % src_prefix, unit="板"),
        _item("lb2plus", "连板数（2 板+）", last("lb2plus"), direction="high_hot",
              pct=pct_rank(ser["lb2plus"], last("lb2plus"), window),
              base=_sample_n(ser["lb2plus"], window), source="%s:lb2plus" % src_prefix, unit="家"),
        promo_item,
        burst_item,
    ]
    dims.append(_dim("relay", "接力", relay_items, note="涨停连板率分母 <10 只时不参与"))

    # ---- ③ 资金：量能（全交易日 250 日基）+ 主力资金（880008）+ 龙虎榜 + 两融净买（全市场 T-1，替代停披露北向）
    #
    # 1) 量能比：优先基于 panic_breadth.json 的全交易日 amount_ratio 独立算 250 日分位
    #    （修复恐慌广度「上涨日置空 q_amount」导致的资金维量能比每逢上涨日缺分位问题）。
    amt_rows = [r for r in ((panic_series or {}).get("rows") or []) if r.get("amount_ratio") is not None]
    amt_rows.sort(key=lambda r: str(r.get("date")))
    amt_val: Optional[float] = _f(panic_amount)
    if amt_val is None and amt_rows and asof and str(amt_rows[-1]["date"]) == str(asof):
        amt_val = _f(amt_rows[-1].get("amount_ratio"))
    amt_pct: Optional[float] = None
    amt_base: Optional[int] = None
    amt_src = "panic:items.amount"
    if amt_val is not None and amt_rows:
        last_amt_d = str(amt_rows[-1]["date"])
        last_amt_v = _f(amt_rows[-1].get("amount_ratio"))
        if asof and last_amt_d == str(asof) and (
            panic_amount is None or (last_amt_v is not None and abs(last_amt_v - amt_val) < 1e-4)
        ):
            amt_pool = [r["amount_ratio"] for r in amt_rows]
        else:
            amt_pool = [r["amount_ratio"] for r in amt_rows if not asof or str(r["date"]) < str(asof)] + [amt_val]
        amt_pct = pct_rank(amt_pool, amt_val, TARGET_WINDOW)
        amt_base = _sample_n(amt_pool, TARGET_WINDOW)
        amt_src = "panic_breadth:amount_ratio（全交易日 250 日分位）"
    elif panic_amount_q is not None:
        amt_pct = float(panic_amount_q) / 100.0
        amt_base = 250
    amount_item = _item(
        "amount", "量能（成交额/昨日）", amt_val, direction="high_hot",
        pct=amt_pct, base=amt_base, source=amt_src, unit="×",
        used=amt_pct is not None,
        why="上游 /api/panic 与 panic_breadth 均未提供量能比（250 日分位）" if amt_pct is None else "",
    )

    # 2) 主力资金（① L2 历史序列 / ② eltdx 5日降级）
    fs_rows = [r for r in ((flow_series or {}).get("rows") or []) if r.get("zc_pct") is not None]
    fs_rows.sort(key=lambda r: str(r.get("date")))
    flow_pct = None
    flow_base = None
    if fs_rows:
        fs_vals = [r["zc_pct"] for r in fs_rows]
        fs_last = fs_rows[-1]
        flow_ratio = _f(fs_last.get("zc_pct"))
        net_yi = _f(fs_last.get("main_net_yi"))
        flow_net = None if net_yi is None else net_yi * 1e8
        flow_date = str(fs_last.get("date"))
        flow_pct = pct_rank(fs_vals, flow_ratio, TARGET_WINDOW)
        flow_base = _sample_n(fs_vals, TARGET_WINDOW)
        flow_hist = [{"date": str(r["date"]), "main_ratio": _f(r.get("zc_pct")),
                      "main_net": None if r.get("main_net_yi") is None else r["main_net_yi"] * 1e8}
                     for r in reversed(fs_rows[-5:])]
        flow_src = ("L2 序列 %d 条（%s~%s，data/panel/%s，L2_AMO 复刻口径）"
                    % (len(fs_rows), fs_rows[0]["date"], flow_date, FLOW_SERIES_FILE))
    else:
        elt_rows = [r for r in ((index_flow or {}).get("rows") or []) if r.get("main_ratio") is not None]
        elt_rows.sort(key=lambda r: str(r.get("date")))
        elt_last = elt_rows[-1] if elt_rows else None
        flow_ratio = None if elt_last is None else _f(elt_last.get("main_ratio"))
        flow_net = None if elt_last is None else _f(elt_last.get("main_net"))
        flow_date = None if elt_last is None else str(elt_last.get("date"))
        flow_hist = [{"date": str(r.get("date")), "main_ratio": _f(r.get("main_ratio")),
                      "main_net": _f(r.get("main_net"))} for r in reversed(elt_rows)]
        flow_src = "eltdx money_flow.daily('sh880008')（降级：一次请求，5 日原值）"
    flow_text = None
    if flow_ratio is not None:
        bits = []
        if flow_net is not None:
            bits.append("主力净额 %+.2f 亿" % (flow_net / 1e8))
        if len(flow_hist) > 1:
            bits.append("5 日占成交（新→旧）%s%%" % " / ".join(
                "%+.2f" % h["main_ratio"] for h in flow_hist if h["main_ratio"] is not None))
        bits.append(flow_src)
        flow_text = " · ".join(bits)

    asof8 = _norm_d8(asof)
    flow_d8 = _norm_d8(flow_date)
    flow_used = False
    flow_stale = bool(flow_ratio is not None and flow_pct is not None
                      and not (flow_d8 and asof8 and flow_d8 >= asof8))
    flow_why = ""
    if flow_ratio is None:
        flow_why = "缺分位：%s" % (((flow_series or {}).get("reason") or (index_flow or {}).get("reason")
                                 or "主力资金序列与实时请求都没数"))
    elif flow_pct is None:
        flow_why = "缺分位：序列不足 5 日，不拿单点值当分位"
    elif flow_stale:
        flow_why = ("序列陈旧（最新 %s，情绪侧 %s）：分位仅供参考，不参与打分"
                    % (flow_date or "缺", asof or "缺"))
    else:
        flow_used = True

    flow_item = _item(
        "main_ratio", "主力资金（880008 占成交）",
        flow_ratio,
        direction="high_hot",
        pct=flow_pct,
        base=flow_base,
        source="%s · 占成交%% = 主力净额/成交额 · 250 日分位" % flow_src if flow_pct is not None else flow_src,
        unit="%",
        text=flow_text,
        used=flow_used,
        why=flow_why,
    )
    flow_item["asof"] = flow_date
    flow_item["main_net_yi"] = None if flow_net is None else round(flow_net / 1e8, 2)
    flow_item["history"] = flow_hist
    flow_item["source_kind"] = "series" if fs_rows else "live"
    flow_item["stale"] = flow_stale

    # 3) 龙虎榜净买额（严格分源不混窗：优先新鲜 hithink 缓存；便携版无 hithink 时自动切东财免费 250 日序列）
    ht_rows = [r for r in ((dragon or {}).get("rows") or []) if r.get("net_sum") is not None]
    fb_rows = [r for r in ((dragon_series or {}).get("rows") or []) if r.get("net_sum") is not None]
    ht_last_d = str(ht_rows[-1]["date"]) if ht_rows else None
    fb_last_d = str(fb_rows[-1]["date"]) if fb_rows else None
    use_hithink_dg = bool(
        len(ht_rows) >= MIN_SAMPLE
        and (
            (asof and ht_last_d == str(asof))
            or not fb_rows
            or (ht_last_d and fb_last_d and ht_last_d >= fb_last_d)
        )
    )
    if use_hithink_dg or (ht_rows and not fb_rows):
        dg_rows = ht_rows
        dg_src = "xiaoshi_cache hithink_*_dragon.json（net_value 汇总）"
        dg_why = (dragon or {}).get("reason") or "缓存无当日文件"
    else:
        dg_rows = fb_rows
        dg_src = "东财龙虎榜日汇总 → data/panel_v2/thermometer/dragon_market_series.json"
        dg_why = (dragon_series or {}).get("reason") or (dragon or {}).get("reason") or "缺龙虎榜日汇总序列"
    dg_vals = [r["net_sum"] for r in dg_rows if r.get("net_sum") is not None]
    dg_today = dg_vals[-1] if dg_vals else None
    dg_date = dg_rows[-1]["date"] if dg_rows else None
    dg_item = _item(
        "dragon", "龙虎榜净买额（全市场合计）",
        None if dg_today is None else dg_today / 1e8,
        direction="high_hot",
        pct=None if dg_today is None else pct_rank(dg_vals, dg_today, TARGET_WINDOW),
        base=_sample_n(dg_vals, TARGET_WINDOW) or None,
        source=dg_src,
        unit="亿",
        used=None if dg_today is not None else False,
        why=dg_why,
    )
    dg_item["asof"] = dg_date
    dg_item["sample_n"] = dg_rows[-1].get("n") if dg_rows else None
    if len(dg_vals) >= 2:
        prev_dg = dg_vals[-2]
        prev_dg_pct = pct_rank(dg_vals[:-1], prev_dg, TARGET_WINDOW)
        if prev_dg is not None and prev_dg_pct is not None:
            dg_item["prev_raw"] = round(float(prev_dg) / 1e8, 2)
            dg_item["prev_percentile"] = round(float(prev_dg_pct), 4)

    # 4) 全市场两融净买（替代停披露北向；eltdx market_margin_summary，T-1 披露，按占成交%算 250 日分位）
    mg_rows = [r for r in ((margin_series or {}).get("rows") or []) if r.get("rz_net_yi") is not None]
    mg_rows.sort(key=lambda r: str(r.get("date")))
    mg_last = mg_rows[-1] if mg_rows else None
    mg_date = str(mg_last["date"]) if mg_last else None
    mg_net_yi = _f(mg_last.get("rz_net_yi")) if mg_last else None
    mg_net_pct = _f(mg_last.get("rz_net_pct_amt")) if mg_last else None
    mg_bal_yi = _f(mg_last.get("rz_bal_yi")) if mg_last else None
    mg_buy_pct = _f(mg_last.get("rz_buy_pct_amt")) if mg_last else None
    mg_metric_key = "rz_net_pct_amt" if (mg_last and mg_net_pct is not None) else "rz_chg_pct"
    mg_metric_vals = [_f(r.get(mg_metric_key)) for r in mg_rows]
    mg_cur_metric = _f(mg_last.get(mg_metric_key)) if mg_last else None
    mg_pct = pct_rank(mg_metric_vals, mg_cur_metric, TARGET_WINDOW) if mg_cur_metric is not None else None
    mg_base = _sample_n(mg_metric_vals, TARGET_WINDOW) if mg_rows else None

    mg_exact_t = bool(mg_date and asof and mg_date == str(asof))
    mg_is_t1 = bool(mg_date and prev_asof and mg_date == str(prev_asof))
    mg_fresh = mg_exact_t or mg_is_t1
    mg_stale = bool(mg_rows and mg_pct is not None and not mg_fresh)
    mg_used = bool(mg_rows and mg_pct is not None and mg_fresh)
    mg_why = ""
    if not mg_rows:
        mg_why = (margin_series or {}).get("reason") or "缺两融序列（先跑 tools/market_temp/margin_market_daily.py）"
    elif mg_pct is None:
        mg_why = "缺分位：两融序列不足 5 日"
    elif mg_stale:
        mg_why = ("两融序列陈旧（最新 %s，允许到 T-1=%s）：分位仅供参考，不参与打分"
                  % (mg_date or "缺", prev_asof or "缺"))

    mg_text_bits = []
    if mg_net_pct is not None:
        mg_text_bits.append("占成交 %+.2f%%" % mg_net_pct)
    if mg_bal_yi is not None:
        mg_text_bits.append("融资余额 %.1f 亿" % mg_bal_yi)
    if mg_is_t1:
        mg_text_bits.append("T-1 披露（%s）" % mg_date)
    elif mg_date:
        mg_text_bits.append("数据日 %s" % mg_date)
    mg_item = _item(
        "margin_net", "两融净买（全市场融资净买入）",
        mg_net_yi,
        direction="high_hot",
        pct=mg_pct,
        base=mg_base,
        source="eltdx market_margin_summary · %s 250 日分位" % (
            "融资净买入占成交%" if mg_metric_key == "rz_net_pct_amt" else "融资余额日环比%"
        ),
        unit="亿",
        text=" · ".join(mg_text_bits) if mg_text_bits else None,
        used=mg_used,
        why=mg_why,
    )
    mg_item["asof"] = mg_date
    mg_item["t_minus_1"] = mg_is_t1
    mg_item["stale"] = mg_stale
    mg_item["rz_net_pct_amt"] = mg_net_pct
    mg_item["rz_bal_yi"] = mg_bal_yi
    mg_item["rz_buy_pct_amt"] = mg_buy_pct
    if len(mg_rows) >= 2:
        prev_m_raw = _f(mg_rows[-2].get("rz_net_yi"))
        prev_m_metric = _f(mg_rows[-2].get(mg_metric_key))
        prev_m_pct = pct_rank(mg_metric_vals[:-1], prev_m_metric, TARGET_WINDOW) if prev_m_metric is not None else None
        if prev_m_raw is not None and prev_m_pct is not None:
            mg_item["prev_raw"] = round(prev_m_raw, 2)
            mg_item["prev_percentile"] = round(float(prev_m_pct), 4)

    capital_items = [amount_item, flow_item, dg_item, mg_item]
    used_n = sum(1 for it in capital_items if it["used"])
    cap_bits = ["%d/%d 项参与" % (used_n, len(capital_items))]
    if flow_ratio is None:
        cap_bits.append("主力资金缺")
    elif flow_stale:
        cap_bits.append("主力资金序列陈旧（分位仅供参考）")
    elif not flow_used:
        cap_bits.append("主力资金缺分位")
    else:
        cap_bits.append("主力资金 %d 日分位" % flow_base if flow_base else "主力资金有分位")
    if mg_used:
        cap_bits.append("两融净买 %d 日分位（%s）" % (mg_base or 0, "T-1" if mg_is_t1 else "当日"))
    elif mg_stale:
        cap_bits.append("两融序列陈旧（分位仅供参考）")
    else:
        cap_bits.append("两融净买缺")
    cap_dim = _dim("capital", "资金", capital_items, note=" · ".join(cap_bits))
    if flow_ratio is not None and len(flow_hist) > 1:
        cap_dim["flow_compare"] = "5日占成交 " + "/".join(
            "%+.2f" % h["main_ratio"] for h in flow_hist if h["main_ratio"] is not None) + "%（新→旧）"
        if flow_net is not None:
            cap_dim["flow_compare"] += " · 净额 %+.2f 亿" % (flow_net / 1e8)
    cap_dim["flow_asof"] = flow_date
    cap_dim["flow_source"] = "series" if fs_rows else "live"
    cap_dim["flow_stale"] = flow_stale
    cap_dim["margin_asof"] = mg_date
    dims.append(cap_dim)

    # ---- ④ 位置（880008 全A）：序列最新日 >= 情绪侧 asof 即视为新鲜（盘后轻快照常先于全A kline 入库）
    pos_dim, pos_items, probe, pos_asof = position_block(index)
    pos8 = _norm_d8(pos_asof)
    probe["asof"] = asof
    probe["tail_patched"] = bool(((index or {}).get("meta") or {}).get("tail_patched"))
    probe["fresh"] = bool(pos8 and asof8 and pos8 >= asof8)
    if pos_items and pos_items[0]["used"]:
        if not probe["fresh"]:
            why = "位置序列最新 %s，缺至 %s（不拿旧点位冒充今日）" % (pos_asof or "缺", asof or "缺")
            probe["reason"] = why
            for it in pos_items:
                it["used"] = False
                it["stale"] = True
                it["why"] = why
            pos_dim = _dim("position", "位置", pos_items, note=why)
        else:
            note_bits = [pos_dim["note"]]
            if pos8 > asof8:
                note_bits.append("数据日 %s（情绪库 %s）" % (pos_asof, asof))
            if probe["tail_patched"]:
                note_bits.append("行情补尾")
            if len(note_bits) > 1:
                pos_dim["note"] = " · ".join(note_bits)
    dims.append(pos_dim)

    missing = []
    for d in dims:
        for m in d["missing"]:
            missing.append({"dim": d["key"], "dim_label": d["label"], "key": m["key"],
                            "label": m["label"], "why": m["why"]})

    flow_tail = [
        {"date": str(r.get("date")), "net_yi": _f(r.get("main_net_yi")), "zc_pct": _f(r.get("zc_pct"))}
        for r in fs_rows[-60:]
    ]

    return {
        "ok": True,
        "asof": asof,
        "emotion_source": row_source,
        "margin_asof": mg_date,
        "sentiment_rows": n,
        "flow_series": flow_tail,
        "sentiment_window": window,
        "target_window": TARGET_WINDOW,
        "position_asof": pos_asof,
        "dims": dims,
        "missing": missing,
        "position_probe": probe,
        "caliber": {
            "score": "子项 0–100 分位，方向统一为越高越热；维内等权平均，缺失跳过并按有效项归一",
            "window": ("目标 250 日；情绪侧来源 %s（%d 行 → %d 日基）；"
                       "全A中位/量能用 panic_breadth 全交易日 250 日分位；位置用 880008 的 250 日分位；"
                       "主力资金用 L2 历史序列的 250 日分位；两融净买用 eltdx 全市场汇总 250 日分位"
                       % (row_source, n, window)),
            "capital": ("资金四项：量能（panic_breadth 全交易日 250 日基）/ 主力资金（880008 占成交，L2 历史序列 250 日分位；"
                        "序列读不到才退回 eltdx 一次请求并标缺分位）/ 龙虎榜净买额（hithink 缓存 %d 日基）"
                        "/ 两融净买（eltdx 全市场汇总，占成交%%取 250 日分位，T-1 披露，替代停披露北向）"
                        % (len(dg_vals),)),
            "main_flow": ("来源优先级 ① data/panel/%s（生产脚本 夏天-activity/工具/build_index_flow_series.py；"
                          "L2 .cah × l2_mf 公式，%d 条）→ 主值 zc_pct（占成交 %%）取 250 日分位"
                          "（严格小于 + 0.5×等于，样本 <5 → 缺）；② 序列不可读 → eltdx money_flow.daily('sh880008')"
                          "（一次请求 5 条，只展示读数、标缺分位）。两套口径不可比、不互相校验、不混算分位；"
                          "序列最新日早于情绪侧 asof → 分位只标「仅供参考」、不参与打分"
                          % (FLOW_SERIES_FILE, len(fs_rows))),
            "relay_burst": (
                "炸板率与 emotion v2.0 沪深非 ST 同源现算（绝对值与 250 日分位口径一致）"
                if is_v2
                else "炸板率只用分位、不展示绝对值（旧 sentiment 自算偏高约 7.5pp）"
            ),
            "no_composite": "四维之间不加权合成，各自独立展示；情绪总分仍由 emotion 提供",
            "position_gate": ("位置用 880008 全A（vipdoc 历史 + eltdx 尾部补齐）；序列最新日须覆盖至（≥）情绪侧 "
                              "asof 才参与，否则整维标缺（不拿旧点位冒充今日）"),
        },
    }
