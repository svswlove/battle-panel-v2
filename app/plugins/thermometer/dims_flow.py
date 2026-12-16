# -*- coding: utf-8 -*-
"""thermometer · 位置/主力资金/龙虎榜/两融序列装载与分位基础工具。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.core.contract import get_sim_context, is_replay

TARGET_WINDOW = POSITION_WINDOW = 250
MIN_SAMPLE = 5
DIM_BANDS = ((70.0, "过热"), (55.0, "偏热"), (40.0, "中性"), (25.0, "偏冷"), (0.0, "极冷"))
POSITION_CODE = "880008"
POSITION_MIN_ROWS = 300
SENTIMENT_COLUMNS = ("trade_date", "up_cnt", "down_cnt", "zt_total", "dt_total", "zt_ever", "height", "lb2plus", "promotion_2b")
DRAGON_RE = "hithink_%s_dragon.json"
FLOW_SERIES_FILE = "index_flow_series_880008.json"
MARGIN_SERIES_FILE = "margin_market_series.json"
DRAGON_SERIES_FILE = "dragon_market_series.json"
_POS_METRICS = (("dev20", "距 MA20 偏离"), ("dev60", "距 MA60 偏离"), ("gap250", "距 250 日高回撤"))


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if (out != out or out in (float("inf"), float("-inf"))) else out


def pct_rank(values: Sequence[Optional[float]], value: Optional[float], window: int = TARGET_WINDOW, min_sample: int = MIN_SAMPLE) -> Optional[float]:
    v = _f(value)
    if v is None:
        return None
    sample = [x for x in (_f(y) for y in list(values)[-window:]) if x is not None]
    if len(sample) < min_sample:
        return None
    return (sum(1 for x in sample if x < v) + 0.5 * sum(1 for x in sample if x == v)) / len(sample)


def _sample_n(values: Sequence[Optional[float]], window: int = TARGET_WINDOW) -> int:
    return sum(1 for y in list(values)[-window:] if _f(y) is not None)


def band_of(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    return next((lbl for edge, lbl in DIM_BANDS if score >= edge), DIM_BANDS[-1][1])


def load_sentiment(conn) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT %s FROM sentiment WHERE ts='close' ORDER BY trade_date" % ", ".join(SENTIMENT_COLUMNS))]


def _item(
    key: str, label: str, raw: Any, *, direction: str, pct: Optional[float],
    base: Optional[int], source: str, unit: str = "", text: Optional[str] = None,
    used: Optional[bool] = None, why: str = "",
) -> Dict[str, Any]:
    p = None if pct is None else max(0.0, min(1.0, float(pct)))
    oriented = None if p is None else (p if direction == "high_hot" else 1.0 - p)
    if used is None:
        used = oriented is not None
    if not used and not why:
        why = "缺原始值" if p is None else "不参与"
    return {
        "key": key, "label": label, "raw": _f(raw), "unit": unit, "text": text, "direction": direction,
        "percentile": None if p is None else round(p, 4), "oriented": None if oriented is None else round(oriented, 4),
        "base": base, "source": source, "used": bool(used), "why": "" if used else why,
    }


def _dim(key: str, label: str, items: List[Dict[str, Any]], note: str = "") -> Dict[str, Any]:
    used = [it for it in items if it["used"] and it["oriented"] is not None]
    score = round(sum(it["oriented"] for it in used) / len(used) * 100.0, 1) if used else None
    missing = [{"key": it["key"], "label": it["label"], "why": it["why"]} for it in items if not it["used"]]
    return {"key": key, "label": label, "score": score, "band": band_of(score), "n_used": len(used), "n_total": len(items), "items": items, "missing": missing, "note": note}


def _closes(conn, code: str) -> List[Tuple[str, float]]:
    rows = conn.execute("SELECT trade_date, close FROM kline WHERE ts_code=? ORDER BY trade_date", (code,)).fetchall()
    return [(str(r[0]), c) for r in rows if (c := _f(r[1])) is not None]


def _daily_returns(series: List[Tuple[str, float]]) -> Dict[str, float]:
    return {series[i][0]: series[i][1] / series[i - 1][1] - 1.0 for i in range(1, len(series)) if series[i - 1][1]}


def _corr(a: Dict[str, float], b: Dict[str, float]) -> Tuple[Optional[float], int]:
    keys = sorted(set(a) & set(b))
    n = len(keys)
    if n < 30:
        return None, n
    xs, ys = [a[k] for k in keys], [b[k] for k in keys]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / n
    sx = (sum((x - mx) ** 2 for x in xs) / n) ** 0.5
    sy = (sum((y - my) ** 2 for y in ys) / n) ** 0.5
    return (cov / (sx * sy), n) if (sx and sy) else (None, n)


def _moving_avg(closes: List[float], n: int) -> Optional[float]:
    return None if len(closes) < n else sum(closes[-n:]) / n


def position_series(closes: List[float], highs: Optional[List[Optional[float]]] = None) -> Dict[str, List[Optional[float]]]:
    dev20: List[Optional[float]] = []
    dev60: List[Optional[float]] = []
    gap250: List[Optional[float]] = []
    hs = list(highs) if highs is not None else []
    for i, c in enumerate(closes):
        window = closes[: i + 1]
        ma20, ma60 = _moving_avg(window, 20), _moving_avg(window, 60)
        dev20.append(None if not ma20 else c / ma20 - 1.0)
        dev60.append(None if not ma60 else c / ma60 - 1.0)
        lo = max(0, i - POSITION_WINDOW + 1)
        top = max(closes[lo: i + 1]) if closes[lo: i + 1] else None
        if len(hs) > i and hs[i] is not None:
            hi_tail = [h for h in hs[lo: i + 1] if h is not None]
            if hi_tail:
                top = max(top, max(hi_tail)) if top is not None else max(hi_tail)
        gap250.append(None if not top else c / top - 1.0)
    return {"dev20": dev20, "dev60": dev60, "gap250": gap250}


def _resolve_cutoff8(max_date8: Optional[str]) -> Optional[str]:
    raw = max_date8 if max_date8 is not None else (getattr(get_sim_context(), "daily_watermark", "") if is_replay() else None)
    if raw is None:
        return None
    d8 = str(raw).replace("-", "")[:8]
    return d8 if len(d8) == 8 and d8.isdigit() else ""


def _read_json_doc(path, missing_msg: str, fail_prefix: str) -> Tuple[Optional[Any], str]:
    if path is None or not getattr(path, "is_file", lambda: False)():
        return None, missing_msg
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), ""
    except (OSError, ValueError) as exc:
        return None, "%s%s" % (fail_prefix, exc)


def _iter_series(doc: Dict[str, Any], max_date8: Optional[str], *, strict_d8: bool = True):
    cutoff = _resolve_cutoff8(max_date8)
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d_raw = str(r["date"])
        d8 = d_raw.replace("-", "")[:8]
        if strict_d8 and (len(d8) != 8 or not d8.isdigit()):
            continue
        if cutoff is not None and (not cutoff or d8 > cutoff):
            continue
        yield (d8 if strict_d8 else d_raw), r


def _parse_series(
    doc: Any, max_date8: Optional[str], row_fn: Callable[[str, Dict[str, Any]], Optional[Dict[str, Any]]],
    *, not_dict: str, empty_msg: str, strict_d8: bool = True, with_meta: bool = True, with_latest: bool = False,
) -> Dict[str, Any]:
    if not isinstance(doc, dict):
        out: Dict[str, Any] = {"rows": [], "reason": not_dict}
        if with_meta:
            out["meta"] = {}
        if with_latest:
            out["latest"] = {}
        return out
    rows = [item for d, r in _iter_series(doc, max_date8, strict_d8=strict_d8) if (item := row_fn(d, r)) is not None]
    rows.sort(key=lambda x: x["date"])
    out = {"rows": rows, "reason": "" if rows else empty_msg}
    if with_meta:
        out["meta"] = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    if with_latest:
        cutoff = _resolve_cutoff8(max_date8)
        out["latest"] = (dict(rows[-1]) if rows else {}) if cutoff is not None else (doc.get("latest") if isinstance(doc.get("latest"), dict) else {})
    return out


def _load_series_file(path, missing_msg: str, fail_prefix: str, parser, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    doc, err = _read_json_doc(path, missing_msg, fail_prefix)
    return {"rows": [], "meta": {}, "reason": err} if err else parser(doc, max_date8=max_date8)


def load_index_series(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    doc, err = _read_json_doc(path, "位置序列文件不存在（先跑 tools/index_880008_daily.py）", "位置序列读取失败：")
    if err:
        return {"rows": [], "meta": {}, "reason": err}
    rows = [r for _, r in _iter_series(doc, max_date8, strict_d8=False) if _f(r.get("close"))]
    rows.sort(key=lambda r: str(r.get("date")))
    return {"rows": rows, "meta": doc.get("meta") or {}, "reason": ""}


def position_block(index: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any], Optional[str]]:
    rows = list((index or {}).get("rows") or [])
    meta = (index or {}).get("meta") or {}
    source = "880008（vipdoc+eltdx）→ data/panel_v2/thermometer/index_880008_series.json"
    probe = {
        "code": POSITION_CODE, "rows": len(rows),
        "first": rows[0]["date"] if rows else None, "last": rows[-1]["date"] if rows else None,
        "vipdoc_last": meta.get("vipdoc_last"), "eltdx_last": meta.get("eltdx_last"),
        "merged_last": meta.get("merged_last"), "overlap_max_diff": meta.get("overlap_max_diff"),
        "fresh": None, "min_rows": POSITION_MIN_ROWS, "reason": "",
    }
    if len(rows) < POSITION_MIN_ROWS:
        reason = "880008 序列仅 %d 根（< %d），不够算 MA60 与 250 日分位" % (len(rows), POSITION_MIN_ROWS)
        probe["reason"] = reason
        items = [_item(k, lbl, None, direction="high_hot", pct=None, base=None, source=source, unit="%", used=False, why=reason) for k, lbl in _POS_METRICS]
        return _dim("position", "位置", items, note="缺：位置序列仅 %d 根" % len(rows)), items, probe, probe["last"]

    closes = [float(r["close"]) for r in rows]
    highs = [None if r.get("high") is None else float(r["high"]) for r in rows]
    hist = position_series(closes, highs)
    today = rows[-1]["date"]
    items = []
    for k, lbl in _POS_METRICS:
        vals = hist[k]
        it = _item(k, lbl, None if vals[-1] is None else vals[-1] * 100, direction="high_hot", pct=pct_rank(vals, vals[-1], POSITION_WINDOW), base=_sample_n(vals, POSITION_WINDOW), source=source, unit="%")
        it["asof"] = today
        items.append(it)
    return _dim("position", "位置", items, note="%s · %d 日分位" % (POSITION_CODE, min(POSITION_WINDOW, len(closes)))), items, probe, today


def parse_panic_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    def _row(d8, r):
        ar, amt, med = _f(r.get("amount_ratio")), _f(r.get("amount")), _f(r.get("median_pct"))
        return {"date": d8, "amount": amt, "amount_ratio": ar, "median_pct": med} if (ar is not None or amt is not None or med is not None) else None
    return _parse_series(doc, max_date8, _row, not_dict="panic_breadth 顶层不是对象", empty_msg="panic_breadth 序列为空", with_meta=False)


def parse_margin_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    def _row(d8, r):
        rz_net, rz_chg, net_pct = _f(r.get("rz_net_yi")), _f(r.get("rz_chg_pct")), _f(r.get("rz_net_pct_amt"))
        if rz_net is None and rz_chg is None and net_pct is None:
            return None
        return {
            "date": d8, "rz_bal_yi": _f(r.get("rz_bal_yi")), "rq_bal_yi": _f(r.get("rq_bal_yi")),
            "rzrq_bal_yi": _f(r.get("rzrq_bal_yi")), "rz_buy_yi": _f(r.get("rz_buy_yi")),
            "rz_net_yi": rz_net, "rz_chg_pct": rz_chg, "amount_yi": _f(r.get("amount_yi")),
            "rz_net_pct_amt": net_pct, "rz_buy_pct_amt": _f(r.get("rz_buy_pct_amt")),
        }
    return _parse_series(doc, max_date8, _row, not_dict="两融序列顶层不是对象", empty_msg="两融序列为空")


def load_margin_series(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    return _load_series_file(path, "两融序列文件不存在（先跑 tools/market_temp/margin_market_daily.py）", "两融序列读取失败：", parse_margin_series, max_date8=max_date8)


def parse_index_flow_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    def _row(d_str, r):
        zc, net = _f(r.get("zc_pct")), _f(r.get("main_net_yi"))
        return {"date": d_str, "zc_pct": zc, "main_net_yi": net, "amount_yi": _f(r.get("amount_yi"))} if (zc is not None or net is not None) else None
    return _parse_series(doc, max_date8, _row, not_dict="主力资金序列顶层不是对象", empty_msg="序列为空", strict_d8=False, with_latest=True)


def load_index_flow_series(path) -> Dict[str, Any]:
    if path is None:
        return {"rows": [], "meta": {}, "latest": {}, "reason": "未提供主力资金序列路径"}
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"rows": [], "meta": {}, "latest": {}, "reason": "主力资金序列不存在：%s" % Path(path).name}
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "latest": {}, "reason": "%s: %s" % (type(exc).__name__, exc)}
    return parse_index_flow_series(doc)


def load_dragon_series(cache_dir, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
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
        if not m or (cutoff is not None and (not cutoff or m.group(1) > cutoff)):
            continue
        try:
            items = json.loads(f.read_text(encoding="utf-8"))["data"]["data"].get("stock_items") or []
        except (OSError, ValueError, KeyError, TypeError):
            continue
        nets = [float(v) for x in items if isinstance(x, dict) and isinstance((v := x.get("net_value")), (int, float))]
        rows.append({"date": m.group(1), "net_sum": sum(nets) if nets else None, "n": len(items), "n_net": len(nets)})
    rows.sort(key=lambda x: x["date"])
    return {"rows": rows, "reason": "" if rows else "%s 下无 hithink_*_dragon.json" % cache_dir}


def parse_dragon_series(doc, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    def _row(d8, r):
        net_sum = _f(r.get("net_sum"))
        if net_sum is None and (net_yi := _f(r.get("net_yi"))) is not None:
            net_sum = net_yi * 1e8
        if net_sum is None:
            return None
        return {"date": d8, "net_sum": float(net_sum), "n": int(r["n"]) if r.get("n") is not None else None, "n_net": int(r["n_net"]) if r.get("n_net") is not None else None}
    return _parse_series(doc, max_date8, _row, not_dict="龙虎榜序列顶层不是对象", empty_msg="龙虎榜日汇总序列为空")


def load_dragon_series_file(path, *, max_date8: Optional[str] = None) -> Dict[str, Any]:
    return _load_series_file(path, "龙虎榜日汇总序列不存在（先跑 tools/market_temp/dragon_market_daily.py）", "龙虎榜日汇总读取失败：", parse_dragon_series, max_date8=max_date8)
