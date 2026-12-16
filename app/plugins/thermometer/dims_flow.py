# -*- coding: utf-8 -*-
"""thermometer · 位置/主力资金/龙虎榜/两融序列装载与分位基础工具。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Sequence

from app.core.contract import get_sim_context, is_replay
from app.shared.values import as_float as _f, pct_rank_half_tie

TARGET_WINDOW = POSITION_WINDOW = 250
MIN_SAMPLE, POSITION_CODE, POSITION_MIN_ROWS = 5, "880008", 300
DIM_BANDS = ((70.0, "过热"), (55.0, "偏热"), (40.0, "中性"), (25.0, "偏冷"), (0.0, "极冷"))
SENTIMENT_COLUMNS = ("trade_date", "up_cnt", "down_cnt", "zt_total", "dt_total", "zt_ever", "height", "lb2plus", "promotion_2b")
DRAGON_RE = "hithink_%s_dragon.json"
FLOW_SERIES_FILE, MARGIN_SERIES_FILE, DRAGON_SERIES_FILE = "index_flow_series_880008.json", "margin_market_series.json", "dragon_market_series.json"
_POS_METRICS = (("dev20", "距 MA20 偏离"), ("dev60", "距 MA60 偏离"), ("gap250", "距 250 日高回撤"))

pct_rank = lambda values, value, window=TARGET_WINDOW, min_sample=MIN_SAMPLE: pct_rank_half_tie(values, value, window=window, min_sample=min_sample)
_sample_n = lambda values, window=TARGET_WINDOW: sum(1 for y in list(values)[-window:] if _f(y) is not None)
band_of = lambda score: None if score is None else next((lbl for edge, lbl in DIM_BANDS if score >= edge), DIM_BANDS[-1][1])
load_sentiment = lambda conn: [dict(r) for r in conn.execute(f"SELECT {', '.join(SENTIMENT_COLUMNS)} FROM sentiment WHERE ts='close' ORDER BY trade_date")]
_closes = lambda conn, code: [(str(r[0]), c) for r in conn.execute("SELECT trade_date, close FROM kline WHERE ts_code=? ORDER BY trade_date", (code,)).fetchall() if (c := _f(r[1])) is not None]
_daily_returns = lambda series: {series[i][0]: series[i][1] / series[i - 1][1] - 1.0 for i in range(1, len(series)) if series[i - 1][1]}
_moving_avg = lambda closes, n: None if len(closes) < n else sum(closes[-n:]) / n

def _item(key: str, label: str, raw: Any, *, direction: str, pct: float | None, base: int | None, source: str, unit: str = "", text: str | None = None, used: bool | None = None, why: str = "") -> dict[str, Any]:
    p = None if pct is None else max(0.0, min(1.0, float(pct)))
    oriented = None if p is None else (p if direction == "high_hot" else 1.0 - p)
    used = (oriented is not None) if used is None else bool(used)
    if not used and not why:
        why = "缺原始值" if p is None else "不参与"
    return {
        "key": key, "label": label, "raw": _f(raw), "unit": unit, "text": text, "direction": direction,
        "percentile": None if p is None else round(p, 4), "oriented": None if oriented is None else round(oriented, 4),
        "base": base, "source": source, "used": used, "why": "" if used else why,
    }

def _dim(key: str, label: str, items: list[dict[str, Any]], note: str = "") -> dict[str, Any]:
    used = [it for it in items if it["used"] and it["oriented"] is not None]
    score = round(sum(it["oriented"] for it in used) / len(used) * 100.0, 1) if used else None
    missing = [{"key": it["key"], "label": it["label"], "why": it["why"]} for it in items if not it["used"]]
    return {"key": key, "label": label, "score": score, "band": band_of(score), "n_used": len(used), "n_total": len(items), "items": items, "missing": missing, "note": note}

def _corr(a: dict[str, float], b: dict[str, float]) -> tuple[float | None, int]:
    keys = sorted(set(a) & set(b))
    if (n := len(keys)) < 30:
        return None, n
    xs, ys = [a[k] for k in keys], [b[k] for k in keys]
    mx, my = sum(xs) / n, sum(ys) / n
    sx, sy = (sum((x - mx) ** 2 for x in xs) / n) ** 0.5, (sum((y - my) ** 2 for y in ys) / n) ** 0.5
    return (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (n * sx * sy), n) if (sx and sy) else (None, n)

def position_series(closes: list[float], highs: list[float | None] | None = None) -> dict[str, list[float | None]]:
    dev20, dev60, gap250, hs = [], [], [], (list(highs) if highs is not None else [])
    for i, c in enumerate(closes):
        w = closes[: i + 1]
        ma20, ma60 = _moving_avg(w, 20), _moving_avg(w, 60)
        dev20.append(None if not ma20 else c / ma20 - 1.0)
        dev60.append(None if not ma60 else c / ma60 - 1.0)
        lo = max(0, i - POSITION_WINDOW + 1)
        top = max(closes[lo: i + 1]) if closes[lo: i + 1] else None
        if len(hs) > i and hs[i] is not None and (hi_tail := [h for h in hs[lo: i + 1] if h is not None]):
            top = max(top, max(hi_tail)) if top is not None else max(hi_tail)
        gap250.append(None if not top else c / top - 1.0)
    return {"dev20": dev20, "dev60": dev60, "gap250": gap250}

def _resolve_cutoff8(max_date8: str | None) -> str | None:
    raw = max_date8 if max_date8 is not None else (getattr(get_sim_context(), "daily_watermark", "") if is_replay() else None)
    if raw is None:
        return None
    d8 = str(raw).replace("-", "")[:8]
    return d8 if len(d8) == 8 and d8.isdigit() else ""

def _read_json_doc(path, missing_msg: str, fail_prefix: str) -> tuple[Any | None, str]:
    if path is None or not getattr(path, "is_file", lambda: False)():
        return None, missing_msg
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), ""
    except (OSError, ValueError) as exc:
        return None, f"{fail_prefix}{exc}"

def _iter_series(doc: dict[str, Any], max_date8: str | None, *, strict_d8: bool = True):
    cutoff = _resolve_cutoff8(max_date8)
    for r in (doc.get("series") or []):
        if not isinstance(r, dict) or not r.get("date"):
            continue
        d_raw = str(r["date"])
        d8 = d_raw.replace("-", "")[:8]
        if (strict_d8 and (len(d8) != 8 or not d8.isdigit())) or (cutoff is not None and (not cutoff or d8 > cutoff)):
            continue
        yield (d8 if strict_d8 else d_raw), r

def _parse_series(doc: Any, max_date8: str | None, row_fn: Callable[[str, dict], dict | None], *, not_dict: str, empty_msg: str, strict_d8: bool = True, with_meta: bool = True, with_latest: bool = False) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return {"rows": [], "reason": not_dict, **({"meta": {}} if with_meta else {}), **({"latest": {}} if with_latest else {})}
    rows = sorted((item for d, r in _iter_series(doc, max_date8, strict_d8=strict_d8) if (item := row_fn(d, r)) is not None), key=lambda x: x["date"])
    out: dict[str, Any] = {"rows": rows, "reason": "" if rows else empty_msg}
    if with_meta:
        out["meta"] = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    if with_latest:
        out["latest"] = (dict(rows[-1]) if rows else {}) if _resolve_cutoff8(max_date8) is not None else (doc.get("latest") if isinstance(doc.get("latest"), dict) else {})
    return out

def _load_series_file(path, missing_msg: str, fail_prefix: str, parser, *, max_date8: str | None = None) -> dict[str, Any]:
    doc, err = _read_json_doc(path, missing_msg, fail_prefix)
    return {"rows": [], "meta": {}, "reason": err} if err else parser(doc, max_date8=max_date8)

def load_index_series(path, *, max_date8: str | None = None) -> dict[str, Any]:
    doc, err = _read_json_doc(path, "位置序列文件不存在（先跑 tools/index_880008_daily.py）", "位置序列读取失败：")
    if err:
        return {"rows": [], "meta": {}, "reason": err}
    rows = sorted((r for _, r in _iter_series(doc, max_date8, strict_d8=False) if _f(r.get("close"))), key=lambda r: str(r.get("date")))
    return {"rows": rows, "meta": doc.get("meta") or {}, "reason": ""}

def position_block(index: dict[str, Any] | None) -> tuple[dict, list[dict], dict, str | None]:
    rows, meta = list((index or {}).get("rows") or []), (index or {}).get("meta") or {}
    source = "880008（vipdoc+eltdx）→ data/panel_v2/thermometer/index_880008_series.json"
    probe = {
        "code": POSITION_CODE, "rows": len(rows), "first": rows[0]["date"] if rows else None, "last": rows[-1]["date"] if rows else None,
        "vipdoc_last": meta.get("vipdoc_last"), "eltdx_last": meta.get("eltdx_last"), "merged_last": meta.get("merged_last"),
        "overlap_max_diff": meta.get("overlap_max_diff"), "fresh": None, "min_rows": POSITION_MIN_ROWS, "reason": "",
    }
    if len(rows) < POSITION_MIN_ROWS:
        probe["reason"] = reason = f"880008 序列仅 {len(rows)} 根（< {POSITION_MIN_ROWS}），不够算 MA60 与 250 日分位"
        items = [_item(k, lbl, None, direction="high_hot", pct=None, base=None, source=source, unit="%", used=False, why=reason) for k, lbl in _POS_METRICS]
        return _dim("position", "位置", items, note=f"缺：位置序列仅 {len(rows)} 根"), items, probe, probe["last"]
    closes, highs = [float(r["close"]) for r in rows], [None if r.get("high") is None else float(r["high"]) for r in rows]
    hist, today = position_series(closes, highs), rows[-1]["date"]
    items = [
        {**_item(k, lbl, None if hist[k][-1] is None else hist[k][-1] * 100, direction="high_hot", pct=pct_rank(hist[k], hist[k][-1], POSITION_WINDOW), base=_sample_n(hist[k], POSITION_WINDOW), source=source, unit="%"), "asof": today}
        for k, lbl in _POS_METRICS
    ]
    return _dim("position", "位置", items, note=f"{POSITION_CODE} · {min(POSITION_WINDOW, len(closes))} 日分位"), items, probe, today

def parse_panic_series(doc, *, max_date8: str | None = None) -> dict[str, Any]:
    def _row(d8, r):
        vals = {k: _f(r.get(k)) for k in ("amount", "amount_ratio", "median_pct")}
        return {"date": d8, **vals} if any(v is not None for v in vals.values()) else None
    return _parse_series(doc, max_date8, _row, not_dict="panic_breadth 顶层不是对象", empty_msg="panic_breadth 序列为空", with_meta=False)

def parse_margin_series(doc, *, max_date8: str | None = None) -> dict[str, Any]:
    def _row(d8, r):
        if _f(r.get("rz_net_yi")) is None and _f(r.get("rz_chg_pct")) is None and _f(r.get("rz_net_pct_amt")) is None:
            return None
        return {"date": d8, **{k: _f(r.get(k)) for k in ("rz_bal_yi", "rq_bal_yi", "rzrq_bal_yi", "rz_buy_yi", "rz_net_yi", "rz_chg_pct", "amount_yi", "rz_net_pct_amt", "rz_buy_pct_amt")}}
    return _parse_series(doc, max_date8, _row, not_dict="两融序列顶层不是对象", empty_msg="两融序列为空")

def load_margin_series(path, *, max_date8: str | None = None) -> dict[str, Any]:
    return _load_series_file(path, "两融序列文件不存在（先跑 tools/market_temp/margin_market_daily.py）", "两融序列读取失败：", parse_margin_series, max_date8=max_date8)

def parse_index_flow_series(doc, *, max_date8: str | None = None) -> dict[str, Any]:
    def _row(d, r):
        zc, net = _f(r.get("zc_pct")), _f(r.get("main_net_yi"))
        return {"date": d, "zc_pct": zc, "main_net_yi": net, "amount_yi": _f(r.get("amount_yi"))} if (zc is not None or net is not None) else None
    return _parse_series(doc, max_date8, _row, not_dict="主力资金序列顶层不是对象", empty_msg="序列为空", strict_d8=False, with_latest=True)

def load_index_flow_series(path) -> dict[str, Any]:
    if path is None:
        return {"rows": [], "meta": {}, "latest": {}, "reason": "未提供主力资金序列路径"}
    try:
        return parse_index_flow_series(json.loads(Path(path).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {"rows": [], "meta": {}, "latest": {}, "reason": f"主力资金序列不存在：{Path(path).name}"}
    except (OSError, ValueError) as exc:
        return {"rows": [], "meta": {}, "latest": {}, "reason": f"{type(exc).__name__}: {exc}"}

def load_dragon_series(cache_dir, *, max_date8: str | None = None) -> dict[str, Any]:
    if cache_dir is None:
        return {"rows": [], "reason": "未提供缓存目录"}
    cutoff = _resolve_cutoff8(max_date8)
    try:
        files = sorted(Path(cache_dir).glob("hithink_*_dragon.json"))
    except OSError as exc:
        return {"rows": [], "reason": f"{type(exc).__name__}: {exc}"}
    rows = []
    for f in files:
        if not (m := re.search(r"hithink_(\d{8})_dragon\.json$", f.name)) or (cutoff is not None and (not cutoff or m.group(1) > cutoff)):
            continue
        try:
            items = json.loads(f.read_text(encoding="utf-8"))["data"]["data"].get("stock_items") or []
        except (OSError, ValueError, KeyError, TypeError):
            continue
        nets = [float(v) for x in items if isinstance(x, dict) and isinstance((v := x.get("net_value")), (int, float))]
        rows.append({"date": m.group(1), "net_sum": sum(nets) if nets else None, "n": len(items), "n_net": len(nets)})
    rows.sort(key=lambda x: x["date"])
    return {"rows": rows, "reason": "" if rows else f"{cache_dir} 下无 hithink_*_dragon.json"}

def parse_dragon_series(doc, *, max_date8: str | None = None) -> dict[str, Any]:
    def _row(d8, r):
        net_sum = _f(r.get("net_sum"))
        if net_sum is None and (net_yi := _f(r.get("net_yi"))) is not None:
            net_sum = net_yi * 1e8
        return {"date": d8, "net_sum": float(net_sum), "n": int(r["n"]) if r.get("n") is not None else None, "n_net": int(r["n_net"]) if r.get("n_net") is not None else None} if net_sum is not None else None
    return _parse_series(doc, max_date8, _row, not_dict="龙虎榜序列顶层不是对象", empty_msg="龙虎榜日汇总序列为空")

def load_dragon_series_file(path, *, max_date8: str | None = None) -> dict[str, Any]:
    return _load_series_file(path, "龙虎榜日汇总序列不存在（先跑 tools/market_temp/dragon_market_daily.py）", "龙虎榜日汇总读取失败：", parse_dragon_series, max_date8=max_date8)
