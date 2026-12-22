# -*- coding: utf-8 -*-
"""tools/data_sources/build_etf_minute.py · 开源独立版 ETF 5 分钟共振检测（eltdx 直连）。"""
from __future__ import annotations

import argparse
import datetime as dt
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

DATA_DIR_DEFAULT = _u.default_data_dir()
BUCKETS, AM_OPEN, AM_CLOSE, PM_OPEN, PM_CLOSE = 48, 9 * 60 + 31, 11 * 60 + 30, 13 * 60 + 1, 15 * 60
SEGMENTS: Tuple[Tuple[str, int, int], ...] = (("开盘", 0, 5), ("午前", 6, 23), ("午后", 24, 41), ("尾盘", 42, 47))
MAJOR_FAMILIES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("上证50", ("上证50", "50ETF")), ("沪深300", ("沪深300", "300ETF")), ("中证500", ("中证500", "500ETF")),
    ("中证1000", ("中证1000", "1000ETF")), ("创业板", ("创业板",)), ("科创50", ("科创50",)),
)
DEFAULT_THRESHOLDS: Dict[str, Any] = {
    "baseline_days": 8, "baseline_min_days": 5,
    "l2_ratio": 2.0, "l2_min_count": 3, "l3_min_buckets": 3, "l3_gap_tolerance": 1,
    "strong_min_hit_buckets": 6, "strong_min_peak": 5,
    "medium_min_hit_buckets": 3, "medium_min_peak": 3, "medium_solo_l2_peak": 5,
    "event_type_fall_pct_max": 0.0, "event_type_rally_pct_min": 1.0,
}


def bucket_index(label: str) -> int:
    hh, mm = int(label[:2]), int(label[3:5])
    t = hh * 60 + mm
    if AM_OPEN <= t <= AM_CLOSE:
        return (t - AM_OPEN) // 5
    if PM_OPEN <= t <= PM_CLOSE:
        return 24 + (t - PM_OPEN) // 5
    raise ValueError(f"非交易分钟：{label}")


def bucket_label(b: int) -> str:
    t = (AM_OPEN + b * 5) if 0 <= b <= 23 else (PM_OPEN + (b - 24) * 5)
    return f"{t // 60:02d}:{t % 60:02d}"


def bucket_amounts(points: Sequence[Any]) -> List[float]:
    out = [0.0] * BUCKETS
    for p in points:
        lbl = str(getattr(p, "time_label", "") or (p.get("time_label") if isinstance(p, dict) else ""))
        price = float(getattr(p, "price", 0.0) if not isinstance(p, dict) else (p.get("price") or 0.0))
        vol = float(getattr(p, "volume", 0.0) if not isinstance(p, dict) else (p.get("volume") or 0.0))
        if lbl and price > 0 and vol > 0:
            try:
                out[bucket_index(lbl)] += price * vol * 100.0
            except ValueError:
                continue
    return out


def median_baseline(series: Sequence[Sequence[float]], min_days: int = 5) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for b in range(BUCKETS):
        vals = [float(s[b]) for s in series if len(s) > b and float(s[b]) > 0]
        out.append(statistics.median(vals) if len(vals) >= min_days else None)
    return out


def multiples(cur: Sequence[float], base: Sequence[Optional[float]]) -> List[Optional[float]]:
    return [round(cur[b] / base[b], 3) if (base[b] and cur[b]) else None for b in range(BUCKETS)]


def segment_of(bucket: int) -> str:
    for name, lo, hi in SEGMENTS:
        if lo <= bucket <= hi:
            return name
    return "?"


def _spans_lunch(a: int, b: int) -> bool:
    return a <= 23 < b


def pick_panel(rows: Sequence[Dict[str, Any]], families: Sequence[Tuple[str, Tuple[str, ...]]] = MAJOR_FAMILIES) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    panel: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = []
    for fam, kws in families:
        cands = [r for r in rows if r.get("cat") == "宽基" and any(kw in str(r.get("name") or "") for kw in kws)]
        if fam == "上证50":
            cands = [r for r in cands if not any(bad in str(r.get("name") or "") for bad in ("150", "250", "A50", "科创", "深证", "双创", "创业板"))]
        elif fam == "沪深300":
            cands = [r for r in cands if "1300" not in str(r.get("name") or "")]
        elif fam == "中证500":
            cands = [r for r in cands if "1500" not in str(r.get("name") or "") and "A500" not in str(r.get("name") or "")]
        elif fam == "创业板":
            cands = [r for r in cands if "创业板50" not in str(r.get("name") or "")]
        if not cands:
            notes.append(f"家族 {fam} 无候选")
            continue
        panel[fam] = max(cands, key=lambda r: float(r.get("avg20_amount") or 0.0))
    return panel, notes


def find_events(counts: Sequence[int], min_count: int, min_buckets: int, gap_tolerance: int = 1) -> List[Dict[str, Any]]:
    hits = [i for i, c in enumerate(counts) if c >= min_count]
    if not hits:
        return []
    runs: List[List[int]] = []
    cur = [hits[0]]
    for h in hits[1:]:
        if h == cur[-1] + 1 and not _spans_lunch(cur[-1], h):
            cur.append(h)
        else:
            runs.append(cur)
            cur = [h]
    runs.append(cur)
    merged: List[List[int]] = []
    for r in runs:
        if merged:
            prev = merged[-1]
            gap = r[0] - prev[-1] - 1
            if 1 <= gap <= gap_tolerance and not _spans_lunch(prev[-1], r[0]) and len(prev) >= min_buckets and len(r) >= min_buckets:
                merged[-1] = prev + r
                continue
        merged.append(list(r))
    events: List[Dict[str, Any]] = []
    for g in merged:
        if len(g) < min_buckets:
            continue
        peak = max(g, key=lambda b: (counts[b], -b))
        events.append({
            "start": g[0], "end": g[-1], "hit_buckets": len(g), "span_buckets": g[-1] - g[0] + 1,
            "peak_bucket": peak, "peak_count": counts[peak], "buckets": g,
        })
    return events


def judge(events_pub: Sequence[Dict[str, Any]], counts: Sequence[int], l2_independent: Sequence[int],
          index_pct: Optional[float], th: Dict[str, Any] = DEFAULT_THRESHOLDS) -> Tuple[str, str, List[Dict[str, Any]]]:
    strong = [e for e in events_pub if e["hit_buckets"] >= th["strong_min_hit_buckets"] and e["peak"]["count"] >= th["strong_min_peak"]]
    medium = [e for e in events_pub if e["hit_buckets"] >= th["medium_min_hit_buckets"] and e["peak"]["count"] >= th["medium_min_peak"]]
    solo_peak = max((counts[b] for b in l2_independent), default=0)
    grade = "强" if strong else ("中" if (medium or solo_peak >= th["medium_solo_l2_peak"]) else "无")
    ev = events_pub[0] if events_pub else None
    seg = ev["segment"] if ev else None
    if ev and index_pct is not None and index_pct <= th["event_type_fall_pct_max"] and seg in ("午后", "尾盘"):
        event_type = "接跌护盘"
    elif ev and index_pct is not None and index_pct >= th["event_type_rally_pct_min"] and seg == "午后":
        event_type = "拉升"
    else:
        event_type = "中性"
    head: Dict[str, Any] = {
        "grade": grade, "event_type": event_type, "index_pct": index_pct,
        "grade_basis": {
            "max_event_hit_buckets": max((e["hit_buckets"] for e in events_pub), default=0),
            "max_event_peak": max((e["peak"]["count"] for e in events_pub), default=0),
            "solo_l2_peak": solo_peak, "solo_l2_buckets": len(l2_independent),
        },
    }
    if ev:
        head.update({k: ev[k] for k in ("start", "end", "hit_buckets", "segment", "strength", "peak", "avg_count")})
    return grade, event_type, [head]


def evaluate_panel_buckets(panel: Dict[str, Dict[str, Any]], buckets_by_code: Dict[str, Dict[str, List[float]]],
                           target8: str, prev_days: Sequence[str], index_pct: Optional[float],
                           th: Dict[str, Any] = DEFAULT_THRESHOLDS) -> Dict[str, Any]:
    counts = [0] * BUCKETS
    members_map: Dict[int, List[Dict[str, Any]]] = {b: [] for b in range(BUCKETS)}
    for fam, row in panel.items():
        code = str(row["code"])
        by_day = buckets_by_code.get(code) or {}
        cur = by_day.get(target8)
        if not cur:
            continue
        hist = [by_day[d] for d in prev_days if d in by_day]
        mults = multiples(cur, median_baseline(hist, min_days=int(th["baseline_min_days"])))
        for b, m in enumerate(mults):
            if m is not None and m >= float(th["l2_ratio"]):
                counts[b] += 1
                members_map[b].append({"code": code, "name": row.get("name", ""), "family": fam, "ratio": m})
    raw_events = find_events(counts, int(th["l2_min_count"]), int(th["l3_min_buckets"]), int(th["l3_gap_tolerance"]))
    in_events = {b for ev in raw_events for b in ev["buckets"]}
    l2_independent = [b for b, c in enumerate(counts) if c >= int(th["l2_min_count"]) and b not in in_events]
    events_pub: List[Dict[str, Any]] = []
    for ev in raw_events:
        avg_c = round(sum(counts[b] for b in ev["buckets"]) / float(len(ev["buckets"])), 2)
        events_pub.append({
            "start_bucket": ev["start"], "end_bucket": ev["end"],
            "start": bucket_label(ev["start"]), "end": bucket_label(ev["end"]),
            "hit_buckets": ev["hit_buckets"], "span_buckets": ev["span_buckets"],
            "segment": segment_of(ev["peak_bucket"]), "avg_count": avg_c,
            "strength": round(ev["peak_count"] * avg_c * len(ev["buckets"]), 2),
            "peak": {"bucket": ev["peak_bucket"], "time": bucket_label(ev["peak_bucket"]), "count": ev["peak_count"], "members": members_map.get(ev["peak_bucket"], [])},
        })
    events_pub.sort(key=lambda e: -e["strength"])
    grade, event_type, evidence = judge(events_pub, counts, l2_independent, index_pct, th)
    return {"grade": grade, "event_type": event_type, "events": events_pub, "evidence": evidence, "l2_independent_buckets": len(l2_independent)}


def _fetch_minutes_eltdx(codes: Sequence[str], target8: str, baseline_days: int, log=print) -> Tuple[List[str], Dict[str, Dict[str, List[float]]], Optional[float]]:
    from eltdx import TdxClient  # noqa: PLC0415

    out: Dict[str, Dict[str, List[float]]] = {c: {} for c in codes}
    index_pct: Optional[float] = None
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        ser = cli.bars.get("sh000001", period="day", count=max(30, baseline_days + 12))
        bars = [b for b in (getattr(ser, "bars", ()) or ()) if b.time.strftime("%Y%m%d") <= target8]
        days = [b.time.strftime("%Y%m%d") for b in bars][-(baseline_days + 1):]
        if len(bars) >= 2 and float(bars[-2].close or 0) > 0:
            index_pct = round((float(bars[-1].close) / float(bars[-2].close) - 1.0) * 100.0, 2)
        for d in days:
            dd = dt.datetime.strptime(d, "%Y%m%d").date()
            try:
                res = cli.minutes.history(list(codes), dd, batch_size=8)
            except Exception as exc:  # noqa: BLE001
                log(f"[etf_minute] [warn] {d} 分钟拉取失败：{type(exc).__name__}: {exc}")
                continue
            for code, payload in (res or {}).items():
                pts = getattr(payload, "points", None) or getattr(payload, "bars", None) or ()
                if pts:
                    out.setdefault(str(code), {})[d] = bucket_amounts(pts)
    return days, out, index_pct


def build_etf_minute(data_dir: Path, panel_dir: Optional[Path] = None, *, date8: Optional[str] = None,
                     out_path: Optional[Path] = None, baseline_days: int = 8, dry_run: bool = False, log=print) -> Dict[str, Any]:
    t0, ddir = time.time(), Path(data_dir).expanduser().resolve()
    pdir = _u.resolve_path(str(panel_dir) if panel_dir else None, ddir / "panel")
    snap = _u.read_json_safe(pdir / "etf_snapshot_latest.json")
    if not isinstance(snap, dict) or not (rows := snap.get("rows") or []):
        raise RuntimeError(f"缺少可用 ETF 日度快照：{pdir / 'etf_snapshot_latest.json'}")
    panel, notes = pick_panel(rows)
    if not panel:
        raise RuntimeError("ETF 日度快照中未找到 6 大宽基代表")
    target8 = (date8 or str(snap.get("date") or _u.now_sh().strftime("%Y%m%d"))).replace("-", "")[:8]
    codes = [str(r["code"]) for r in panel.values()]
    days, buckets_by_code, index_pct = _fetch_minutes_eltdx(codes, target8, baseline_days, log=log)
    if not days or days[-1] != target8:
        log(f"[etf_minute] [warn] 交易日序列末日={days[-1] if days else None} ≠ 目标日={target8}，按最新可用日评估")
        if days:
            target8 = days[-1]
    prev_days = [d for d in days if d < target8][-baseline_days:]
    if not any(target8 in (buckets_by_code.get(str(r["code"])) or {}) for r in panel.values()):
        raise RuntimeError(f"ETF 分钟线拉取为空（target={target8}，面板 {len(panel)} 只均无分钟数据）")
    res = evaluate_panel_buckets(panel, buckets_by_code, target8, prev_days, index_pct)
    doc: Dict[str, Any] = {
        "date": target8, "trade_date": f"{target8[:4]}-{target8[4:6]}-{target8[6:8]}",
        "grade": res["grade"], "event_type": res["event_type"],
        "events": res["events"], "evidence": res["evidence"],
        "panel": {fam: {"code": r["code"], "name": r.get("name", ""), "avg20_amount": r.get("avg20_amount")} for fam, r in panel.items()},
        "thresholds": {**DEFAULT_THRESHOLDS, "baseline_days": baseline_days},
        "meta": {"source": "eltdx.minutes.history", "panel_notes": notes, "baseline_days_used": len(prev_days), "index_pct": index_pct, "generated_at": _u.now_str(), "elapsed_sec": round(time.time() - t0, 2)},
    }
    if dry_run:
        log(f"[etf_minute] dry-run date={target8} panel={len(panel)} grade={doc['grade']} type={doc['event_type']}")
        return doc
    dated = _u.resolve_path(str(out_path) if out_path else None, pdir / f"etf_minute_flow_{target8}.json")
    _u.write_json_atomic(dated, doc)
    latest = pdir / "etf_minute_flow_latest.json"
    old_latest = _u.read_json_safe(latest)
    if not isinstance(old_latest, dict) or str(old_latest.get("date") or "") <= target8:
        _u.write_json_atomic(latest, doc)
    log(f"[etf_minute] 完成 date={target8} panel={len(panel)} events={len(doc['events'])} grade={doc['grade']} type={doc['event_type']} ({doc['meta']['elapsed_sec']}s)")
    return doc


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ETF 5 分钟共振检测（eltdx 直连，开源独立版）")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--panel-dir", {}), ("--date", {}),
                    ("--out", {}), ("--baseline-days", {"type": int, "default": 8}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    try:
        build_etf_minute(Path(args.data_dir), Path(args.panel_dir) if args.panel_dir else None,
                         date8=args.date, out_path=Path(args.out) if args.out else None,
                         baseline_days=max(5, int(args.baseline_days)), dry_run=bool(args.dry_run))
    except Exception as exc:  # noqa: BLE001
        print(f"[etf_minute] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
