# -*- coding: utf-8 -*-
"""thermometer · 位置/主力资金/龙虎榜序列装载与分位基础工具（从 dims.py 拆出）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core.contract import get_sim_context, is_replay

TARGET_WINDOW = 250
#: 位置子项窗口（kline 有 1269 天，够 250）
POSITION_WINDOW = 250
#: 分位最小样本
MIN_SAMPLE = 5
#: 单维方向标签（照参考图）
DIM_BANDS = ((70.0, "过热"), (55.0, "偏热"), (40.0, "中性"), (25.0, "偏冷"), (0.0, "极冷"))
#: 位置维度的指数代码（主人 2026-10-30 定：880008 = 全A，与 880005 同日 amount 一致）
POSITION_CODE = "880008"
#: 位置序列最少根数（MA60 + 250 日窗口 + 分位样本）
POSITION_MIN_ROWS = 300
#: 两融已于 2026-10-30 整项移出资金维度（保留常量仅作历史说明）：
#: 两融是**逐票数据、无市场级接口**（880008 的 F10 rzrq：table0 空表、table1 全 None，已实测）；
#: 用 300 只沪深300 成分股聚合需 2.6 分钟，换来的边际信息量不抵成本 ⇒ 移出。


def _f(value: Any) -> Optional[float]:
    """数值化：None/空串/NaN → None（sentiment 大量字段是 NULL，不当 0 用）。"""
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def pct_rank(values: Sequence[Optional[float]], value: Optional[float],
             window: int = TARGET_WINDOW, min_sample: int = MIN_SAMPLE) -> Optional[float]:
    """value 在窗口内的分位（0–1，并列按半分）。窗口含当日，样本 <min_sample → None。"""
    v = _f(value)
    if v is None:
        return None
    sample = [x for x in (_f(y) for y in list(values)[-window:]) if x is not None]
    if len(sample) < min_sample:
        return None
    below = sum(1 for x in sample if x < v)
    equal = sum(1 for x in sample if x == v)
    return (below + 0.5 * equal) / len(sample)


def _sample_n(values: Sequence[Optional[float]], window: int = TARGET_WINDOW) -> int:
    return len([x for x in (_f(y) for y in list(values)[-window:]) if x is not None])


def band_of(score: Optional[float]) -> Optional[str]:
    """维度分 → 方向标签：极冷 <25 / 偏冷 25–40 / 中性 40–55 / 偏热 55–70 / 过热 ≥70。"""
    if score is None:
        return None
    for edge, label in DIM_BANDS:
        if score >= edge:
            return label
    return DIM_BANDS[-1][1]


# ---------------------------------------------------------------- 取数（只读）

#: 四维需要的 sentiment 列（表有 41 列，只 SELECT 这些）
SENTIMENT_COLUMNS = ("trade_date", "up_cnt", "down_cnt", "zt_total", "dt_total",
                     "zt_ever", "height", "lb2plus", "promotion_2b")


def load_sentiment(conn) -> List[Dict[str, Any]]:
    """收盘口径的 sentiment 行（升序）。只取 `ts='close'`：同一天还有 close_sc 与盘中时点行。"""
    sql = "SELECT %s FROM sentiment WHERE ts='close' ORDER BY trade_date" % ", ".join(SENTIMENT_COLUMNS)
    return [dict(r) for r in conn.execute(sql)]


# ---------------------------------------------------------------- 子项装配

def _item(key: str, label: str, raw: Any, *, direction: str, pct: Optional[float],
          base: Optional[int], source: str, unit: str = "", text: Optional[str] = None,
          used: Optional[bool] = None, why: str = "") -> Dict[str, Any]:
    """一个子项。`direction`：high_hot = 值越高越热；low_hot = 值越低越热。

    `used=None` 时按「有分位就参与」自动判；显式 False 用于样本不足/数据缺失。
    """
    p = None if pct is None else max(0.0, min(1.0, float(pct)))
    oriented = None
    if p is not None:
        oriented = p if direction == "high_hot" else 1.0 - p
    if used is None:
        used = oriented is not None
    if not used and not why:
        why = "缺原始值" if p is None else "不参与"
    return {
        "key": key,
        "label": label,
        "raw": _f(raw),
        "unit": unit,
        "text": text,
        "direction": direction,
        "percentile": None if p is None else round(p, 4),
        "oriented": None if oriented is None else round(oriented, 4),
        "base": base,
        "source": source,
        "used": bool(used),
        "why": "" if used else why,
    }


def _dim(key: str, label: str, items: List[Dict[str, Any]], note: str = "") -> Dict[str, Any]:
    """一维：有效子项等权平均（缺失跳过、按有效项归一，不用 0 顶替）。"""
    used = [it for it in items if it["used"] and it["oriented"] is not None]
    score = round(sum(it["oriented"] for it in used) / len(used) * 100.0, 1) if used else None
    missing = [it for it in items if not it["used"]]
    return {
        "key": key,
        "label": label,
        "score": score,
        "band": band_of(score),
        "n_used": len(used),
        "n_total": len(items),
        "items": items,
        "missing": [{"key": it["key"], "label": it["label"], "why": it["why"]} for it in missing],
        "note": note,
    }



def _closes(conn, code: str) -> List[Tuple[str, float]]:
    rows = conn.execute(
        "SELECT trade_date, close FROM kline WHERE ts_code=? ORDER BY trade_date", (code,)).fetchall()
    out = []
    for r in rows:
        c = _f(r[1])
        if c is not None:
            out.append((str(r[0]), c))
    return out


def _daily_returns(series: List[Tuple[str, float]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for i in range(1, len(series)):
        prev = series[i - 1][1]
        if prev:
            out[series[i][0]] = series[i][1] / prev - 1.0
    return out


def _corr(a: Dict[str, float], b: Dict[str, float]) -> Tuple[Optional[float], int]:
    keys = sorted(set(a) & set(b))
    n = len(keys)
    if n < 30:
        return None, n
    xs = [a[k] for k in keys]
    ys = [b[k] for k in keys]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / n
    sx = (sum((x - mx) ** 2 for x in xs) / n) ** 0.5
    sy = (sum((y - my) ** 2 for y in ys) / n) ** 0.5
    if not sx or not sy:
        return None, n
    return cov / (sx * sy), n


def _moving_avg(closes: List[float], n: int) -> Optional[float]:
    if len(closes) < n:
        return None
    return sum(closes[-n:]) / n


def position_series(closes: List[float],
                     highs: Optional[List[Optional[float]]] = None) -> Dict[str, List[Optional[float]]]:
    """逐日的三个位置指标（与当日最右对齐）：MA20 偏离%、MA60 偏离%、距 250 日高。

    **250 日高点取最高价 `high`（2026-10-30 主人定）**：`high_250 = max(high[i-249..i])`，
    回撤 = (close_t - high_250) / high_250。用收盘价算会系统性低估回撤（2026-10-29 实测差 0.26pp）。
    `highs` 缺失/该位为空时退回收盘价，并在返回值里不另做标记（由调用方决定是否带 high）。
    """
    dev20: List[Optional[float]] = []
    dev60: List[Optional[float]] = []
    gap250: List[Optional[float]] = []
    hs = list(highs) if highs is not None else []
    for i in range(len(closes)):
        window = closes[: i + 1]
        ma20 = _moving_avg(window, 20)
        ma60 = _moving_avg(window, 60)
        c = closes[i]
        dev20.append(None if not ma20 else c / ma20 - 1.0)
        dev60.append(None if not ma60 else c / ma60 - 1.0)
        lo = max(0, i - POSITION_WINDOW + 1)
        tail = closes[lo: i + 1]
        top = max(tail) if tail else None
        if len(hs) > i and hs[i] is not None:
            hi_tail = [h for h in hs[lo: i + 1] if h is not None]
            if hi_tail:
                top_high = max(hi_tail)
                top = max(top, top_high) if top is not None else top_high
        gap250.append(None if not top else c / top - 1.0)
    return {"dev20": dev20, "dev60": dev60, "gap250": gap250}


def _resolve_cutoff8(max_date8: Optional[str]) -> Optional[str]:
    """解析回放截断水线 `YYYYMMDD`；实盘态且未显式传入时返回 None。"""
    if max_date8 is not None:
        d8 = str(max_date8).replace("-", "")[:8]
        return d8 if len(d8) == 8 and d8.isdigit() else ""
    if not is_replay():
        return None
    sc = get_sim_context()
    wm = str(getattr(sc, "daily_watermark", "") or "").replace("-", "")[:8]
    return wm if len(wm) == 8 and wm.isdigit() else ""


def load_index_series(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """读 880008 全A指数日线（生产脚本 `tools/index_880008_daily.py` 的产物）。

    vipdoc 历史 + eltdx 尾部合并；`meta` 里同时保存 vipdoc_last / eltdx_last / merged_last，
    插件据此判「尾部补齐到底补没补到今日」，不把 vipdoc 停更日当今天。
    回放态自动按 `<= W_daily` 切片，零未来行泄露。
    """
    if path is None or not getattr(path, "is_file", lambda: False)():
        return {"rows": [], "meta": {}, "reason": "位置序列文件不存在（先跑 tools/index_880008_daily.py）"}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "reason": "位置序列读取失败：%s" % exc}
    rows = [r for r in (doc.get("series") or []) if _f(r.get("close"))]
    cutoff = _resolve_cutoff8(max_date8)
    if cutoff is not None:
        rows = [
            r for r in rows
            if cutoff and str(r.get("date") or "").replace("-", "")[:8] <= cutoff
        ]
    rows.sort(key=lambda r: str(r.get("date")))
    return {"rows": rows, "meta": doc.get("meta") or {}, "reason": ""}


def position_block(index: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any], Optional[str]]:
    """位置维度（880008 全A）：距 MA20 / MA60 偏离 + 距 250 日高回撤，各取 250 日分位。

    `index` = `load_index_series()` 的结果；`asof` 由 build_dims 传入后比对（见下方 fresh 判断）。
    """
    rows = list((index or {}).get("rows") or [])
    meta = (index or {}).get("meta") or {}
    source = "880008（vipdoc+eltdx）→ data/panel_v2/thermometer/index_880008_series.json"
    probe = {
        "code": POSITION_CODE,
        "rows": len(rows),
        "first": rows[0]["date"] if rows else None,
        "last": rows[-1]["date"] if rows else None,
        "vipdoc_last": meta.get("vipdoc_last"),
        "eltdx_last": meta.get("eltdx_last"),
        "merged_last": meta.get("merged_last"),
        "overlap_max_diff": meta.get("overlap_max_diff"),
        "fresh": None,
        "min_rows": POSITION_MIN_ROWS,
        "reason": "",
    }

    def blank(reason: str, short: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any], Optional[str]]:
        probe["reason"] = reason
        items = [
            _item("dev20", "距 MA20 偏离", None, direction="high_hot", pct=None, base=None,
                  source=source, unit="%", used=False, why=reason),
            _item("dev60", "距 MA60 偏离", None, direction="high_hot", pct=None, base=None,
                  source=source, unit="%", used=False, why=reason),
            _item("gap250", "距 250 日高回撤", None, direction="high_hot", pct=None, base=None,
                  source=source, unit="%", used=False, why=reason),
        ]
        return _dim("position", "位置", items, note=short), items, probe, probe["last"]

    if len(rows) < POSITION_MIN_ROWS:
        return blank("880008 序列仅 %d 根（< %d），不够算 MA60 与 250 日分位" % (len(rows), POSITION_MIN_ROWS),
                     "缺：位置序列仅 %d 根" % len(rows))

    closes = [float(r["close"]) for r in rows]
    highs = [None if r.get("high") is None else float(r["high"]) for r in rows]
    hist = position_series(closes, highs)
    base = min(POSITION_WINDOW, len(closes))
    today = rows[-1]["date"]
    items = [
        _item("dev20", "距 MA20 偏离", None if hist["dev20"][-1] is None else hist["dev20"][-1] * 100,
              direction="high_hot", pct=pct_rank(hist["dev20"], hist["dev20"][-1], POSITION_WINDOW),
              base=_sample_n(hist["dev20"], POSITION_WINDOW), source=source, unit="%"),
        _item("dev60", "距 MA60 偏离", None if hist["dev60"][-1] is None else hist["dev60"][-1] * 100,
              direction="high_hot", pct=pct_rank(hist["dev60"], hist["dev60"][-1], POSITION_WINDOW),
              base=_sample_n(hist["dev60"], POSITION_WINDOW), source=source, unit="%"),
        _item("gap250", "距 250 日高回撤", None if hist["gap250"][-1] is None else hist["gap250"][-1] * 100,
              direction="high_hot", pct=pct_rank(hist["gap250"], hist["gap250"][-1], POSITION_WINDOW),
              base=_sample_n(hist["gap250"], POSITION_WINDOW), source=source, unit="%"),
    ]
    for it in items:
        it["asof"] = today
    return _dim("position", "位置", items, note="%s · %d 日分位" % (POSITION_CODE, base)), items, probe, today


# ---------------------------------------------------------------- 资金维度两个新数据源（只读）

#: 龙虎榜缓存文件名（hithink 抓取产物，只读）
DRAGON_RE = "hithink_%s_dragon.json"
#: 主力资金历史序列文件名（`build_index_flow_series.py` 的产物，落在 data/panel/）
FLOW_SERIES_FILE = "index_flow_series_880008.json"
#: 全市场两融历史序列文件名（`tools/market_temp/margin_market_daily.py` 的产物，落在 data/panel_v2/thermometer/）
MARGIN_SERIES_FILE = "margin_market_series.json"
#: 东财免费龙虎榜日汇总序列文件名（`tools/market_temp/dragon_market_daily.py` 的产物，落在 data/panel_v2/thermometer/）
DRAGON_SERIES_FILE = "dragon_market_series.json"


def parse_panic_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """把 `panic_breadth.json` 解析后的 dict 规整为 `{rows, reason}`（纯函数，不碰 IO）。

    专供资金维度「量能比」独立计算全交易日 250 日分位（不受恐慌广度「上涨日置空 q_amount」限制）。
    回放态自动按 `<= W_daily` 切片，零未来行泄露。
    """
    if not isinstance(doc, dict):
        return {"rows": [], "reason": "panic_breadth 顶层不是对象"}
    cutoff = _resolve_cutoff8(max_date8)
    rows: List[Dict[str, Any]] = []
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d8 = str(r["date"]).replace("-", "")[:8]
        if len(d8) != 8 or not d8.isdigit():
            continue
        if cutoff is not None and (not cutoff or d8 > cutoff):
            continue
        ar = _f(r.get("amount_ratio"))
        amt = _f(r.get("amount"))
        med = _f(r.get("median_pct"))
        if ar is None and amt is None and med is None:
            continue
        rows.append({
            "date": d8,
            "amount": amt,
            "amount_ratio": ar,
            "median_pct": med,
        })
    rows.sort(key=lambda x: x["date"])
    return {"rows": rows, "reason": "" if rows else "panic_breadth 序列为空"}


def parse_margin_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """把全市场两融序列 JSON 规整为 `{rows, meta, reason}`（纯函数，不碰 IO）。

    数据源：`eltdx F10 market_margin_summary`（沪+深+北全市场汇总），交易所 T+1 晨间披露。
    回放态自动按 `<= W_daily` 切片，零未来行泄露。
    """
    if not isinstance(doc, dict):
        return {"rows": [], "meta": {}, "reason": "两融序列顶层不是对象"}
    cutoff = _resolve_cutoff8(max_date8)
    rows: List[Dict[str, Any]] = []
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d8 = str(r["date"]).replace("-", "")[:8]
        if len(d8) != 8 or not d8.isdigit():
            continue
        if cutoff is not None and (not cutoff or d8 > cutoff):
            continue
        rz_net = _f(r.get("rz_net_yi"))
        rz_chg = _f(r.get("rz_chg_pct"))
        net_pct = _f(r.get("rz_net_pct_amt"))
        if rz_net is None and rz_chg is None and net_pct is None:
            continue
        rows.append({
            "date": d8,
            "rz_bal_yi": _f(r.get("rz_bal_yi")),
            "rq_bal_yi": _f(r.get("rq_bal_yi")),
            "rzrq_bal_yi": _f(r.get("rzrq_bal_yi")),
            "rz_buy_yi": _f(r.get("rz_buy_yi")),
            "rz_net_yi": rz_net,
            "rz_chg_pct": rz_chg,
            "amount_yi": _f(r.get("amount_yi")),
            "rz_net_pct_amt": net_pct,
            "rz_buy_pct_amt": _f(r.get("rz_buy_pct_amt")),
        })
    rows.sort(key=lambda x: x["date"])
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    return {"rows": rows, "meta": meta, "reason": "" if rows else "两融序列为空"}


def load_margin_series(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """读全市场两融日序列（`tools/market_temp/margin_market_daily.py` 的产物，只读）。"""
    if path is None or not getattr(path, "is_file", lambda: False)():
        return {
            "rows": [],
            "meta": {},
            "reason": "两融序列文件不存在（先跑 tools/market_temp/margin_market_daily.py）",
        }
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "reason": "两融序列读取失败：%s" % exc}
    return parse_margin_series(doc, max_date8=max_date8)


def parse_index_flow_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """把已解析的序列文档规整成 `{rows, meta, latest, reason}`（纯函数，不碰 IO）。

    生产路径走 core 的 panel 白名单（`ctx.panel_json("index_flow_series_880008")` →
    本函数），`load_index_flow_series()` 只是按路径读的薄封装（测试 / 离线校验用）。
    """
    if not isinstance(doc, dict):
        return {"rows": [], "meta": {}, "latest": {}, "reason": "主力资金序列顶层不是对象"}
    cutoff = _resolve_cutoff8(max_date8)
    rows = []
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d_str = str(r["date"])
        if cutoff is not None:
            d8 = d_str.replace("-", "")[:8]
            if not cutoff or d8 > cutoff:
                continue
        zc = _f(r.get("zc_pct"))
        net = _f(r.get("main_net_yi"))
        if zc is None and net is None:
            continue
        rows.append({
            "date": d_str,
            "zc_pct": zc,
            "main_net_yi": net,
            "amount_yi": _f(r.get("amount_yi")),
        })
    rows.sort(key=lambda x: x["date"])
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    if cutoff is not None:
        latest = dict(rows[-1]) if rows else {}
    else:
        latest = doc.get("latest") if isinstance(doc.get("latest"), dict) else {}
    return {"rows": rows, "meta": meta, "latest": latest,
            "reason": "" if rows else "序列为空"}


def load_index_flow_series(path) -> Dict[str, Any]:
    """按路径读 880008 的 L2 主力资金历史序列（`build_index_flow_series.py` 的产物）。

    口径唯一源 = 生成脚本文件头：`0.3×主力买入 + 0.7×主动买入`（L2_AMO 复刻），
    **不是** eltdx `money_flow` 的原始分档，两套数字不可比、不得互相校验（见模块文档）。

    生产不走这里（走 `ctx.panel_json("index_flow_series_880008")` + `parse_index_flow_series`）；
    本函数留给测试与离线校验。文件不存在/不是 JSON/顶层不是对象 → 空 rows + reason
    （调用方据此降级回实时请求并标「缺分位」，**不编**）。
    """
    if path is None:
        return {"rows": [], "meta": {}, "latest": {}, "reason": "未提供主力资金序列路径"}
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"rows": [], "meta": {}, "latest": {},
                "reason": "主力资金序列不存在：%s" % Path(path).name}
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "latest": {},
                "reason": "%s: %s" % (type(exc).__name__, exc)}
    return parse_index_flow_series(doc)


def load_dragon_series(cache_dir, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """读龙虎榜缓存（hithink `dragon`），逐日汇总净买额。

    口径：`net_value` = 该股当日龙虎榜净买额（元，hithink 原值）；日值 = 全部股票求和。
    缺失字段不补 0（无 net_value 的股不计入，并用 n_net/n 落证）。
    """
    rows: List[Dict[str, Any]] = []
    if cache_dir is None:
        return {"rows": rows, "reason": "未提供缓存目录"}
    cutoff = _resolve_cutoff8(max_date8)
    try:
        files = sorted(Path(cache_dir).glob("hithink_*_dragon.json"))
    except OSError as exc:
        return {"rows": rows, "reason": "%s: %s" % (type(exc).__name__, exc)}
    for f in files:
        m = re.search(r"hithink_(\d{8})_dragon\.json$", f.name)
        if not m:
            continue
        if cutoff is not None and (not cutoff or m.group(1) > cutoff):
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
            items = doc["data"]["data"].get("stock_items") or []
        except (OSError, ValueError, KeyError, TypeError):
            continue
        nets = [x.get("net_value") for x in items if isinstance(x, dict)]
        nets = [float(v) for v in nets if isinstance(v, (int, float))]
        rows.append({
            "date": m.group(1),
            "net_sum": sum(nets) if nets else None,
            "n": len(items),
            "n_net": len(nets),
        })
    rows.sort(key=lambda x: x["date"])
    return {"rows": rows, "reason": "" if rows else "%s 下无 hithink_*_dragon.json" % cache_dir}


def parse_dragon_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """把东财龙虎榜日汇总序列 JSON 规整为 `{rows, meta, reason}`（纯函数，不碰 IO）。

    回放态自动按 `<= W_daily` 切片，零未来行泄露；与 hithink 龙虎榜严格分源，绝不混窗。
    """
    if not isinstance(doc, dict):
        return {"rows": [], "meta": {}, "reason": "龙虎榜序列顶层不是对象"}
    cutoff = _resolve_cutoff8(max_date8)
    rows: List[Dict[str, Any]] = []
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d8 = str(r["date"]).replace("-", "")[:8]
        if len(d8) != 8 or not d8.isdigit():
            continue
        if cutoff is not None and (not cutoff or d8 > cutoff):
            continue
        net_sum = _f(r.get("net_sum"))
        if net_sum is None:
            net_yi = _f(r.get("net_yi"))
            net_sum = None if net_yi is None else net_yi * 1e8
        if net_sum is None:
            continue
        rows.append({
            "date": d8,
            "net_sum": float(net_sum),
            "n": int(r["n"]) if r.get("n") is not None else None,
            "n_net": int(r["n_net"]) if r.get("n_net") is not None else None,
        })
    rows.sort(key=lambda x: x["date"])
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    return {"rows": rows, "meta": meta, "reason": "" if rows else "龙虎榜日汇总序列为空"}


def load_dragon_series_file(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    """读东财免费龙虎榜日汇总序列（`tools/market_temp/dragon_market_daily.py` 的产物，只读）。"""
    if path is None or not getattr(path, "is_file", lambda: False)():
        return {
            "rows": [],
            "meta": {},
            "reason": "龙虎榜日汇总序列不存在（先跑 tools/market_temp/dragon_market_daily.py）",
        }
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "reason": "龙虎榜日汇总读取失败：%s" % exc}
    return parse_dragon_series(doc, max_date8=max_date8)

