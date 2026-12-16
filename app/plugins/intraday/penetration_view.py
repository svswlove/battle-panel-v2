# -*- coding: utf-8 -*-
"""多指数龙队穿透率只读视图装配（严格零 arch_guard R1–R6 违规）。"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ARTIFACT = "dragon_penetration_latest.json"
REFRESH_HINT = "龙队穿透率离线产物尚未生成，请运行 python -X utf8 projects/panel-v2/tools/dragon_penetration_build.py --backfill"

_CACHE: Dict[str, Any] = {"key": None, "doc": None}
_INTRADAY_VOL_RING: Dict[str, Any] = {"date": "", "samples": {}}

_LIVE_LEADERS: Tuple[Tuple[str, str, str], ...] = (
    ("510300.SH", "510300", "沪深300ETF"),
    ("510050.SH", "510050", "上证50ETF"),
    ("510500.SH", "510500", "中证500ETF"),
    ("512100.SH", "512100", "中证1000ETF"),
    ("588000.SH", "588000", "科创50ETF"),
    ("159915.SZ", "159915", "创业板ETF"),
)


def clear_cache() -> None:
    _CACHE.update(key=None, doc=None)
    _INTRADAY_VOL_RING.update(date="", samples={})


def _norm_date_iso(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if (len(s) >= 8 and s[:8].isdigit()) else ""


def load_artifact(ctx: Any) -> Optional[Dict[str, Any]]:
    """按 (path, mtime_ns, size) 缓存只读加载 dragon_penetration_latest.json；不存在返回 None。"""
    data_dir = getattr(ctx, "data_dir", None)
    path = Path(data_dir) / ARTIFACT if data_dir is not None else None
    if path is None or not path.is_file():
        return None
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _CACHE["key"] != key:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            raise ValueError("dragon_penetration_latest.json 结构不符（schema != 1）")
        _CACHE.update(key=key, doc=doc)
    return _CACHE["doc"]


def _recompute_latest(series: List[Dict[str, Any]], grade: str) -> Dict[str, Any]:
    if not series:
        return {}
    last = series[-1]
    p_vals = [x["p"] for x in series if x.get("p") is not None]
    p_cur, aum, p_sh, p_alt = last.get("p"), float(last.get("aum") or 0.0), last.get("p_sh"), last.get("p_alt")
    denom_yi = round(aum / (p_cur / 100.0), 2) if (p_cur and p_cur > 0) else 0.0
    if grade == "C" or p_sh is None:
        sh_aum, sz_aum = 0.0, round(aum, 2)
    else:
        sh_aum = round(denom_yi * (float(p_sh) / 100.0), 2) if denom_yi > 0 else 0.0
        sz_aum = round(max(0.0, aum - sh_aum), 2)

    def _chg(k: int) -> Optional[float]:
        return (
            round(float(p_cur) - float(series[-1 - k]["p"]), 4)
            if (len(series) > k and series[-1 - k].get("p") is not None and p_cur is not None)
            else None
        )

    if grade == "C" or len(series) < 60:
        chg_1d = (
            round(float(series[-1]["p"]) - float(series[-2]["p"]), 4)
            if (len(series) >= 2 and not series[-1].get("anchor") and not series[-2].get("anchor"))
            else None
        )
        chg_5d = chg_20d = None
    else:
        chg_1d, chg_5d, chg_20d = _chg(1), _chg(5), _chg(20)

    max_pt = max(series, key=lambda x: float(x.get("p") or -1e9))
    min_pt = min(series, key=lambda x: float(x.get("p") or 1e9))
    pctile = round(sum(1 for v in p_vals if v <= p_cur) / len(p_vals) * 100.0, 1) if p_vals else 0.0
    return {
        "date": last["d"], "pen_pct": round(float(p_cur), 4) if p_cur is not None else None,
        "chg_1d_pp": chg_1d, "chg_5d_pp": chg_5d, "chg_20d_pp": chg_20d,
        "pen_sh_pct": round(float(p_sh), 4) if p_sh is not None else None,
        "pen_alt_pct": round(float(p_alt), 4) if p_alt is not None else None,
        "aum_yi": round(aum, 2), "sh_aum_yi": sh_aum, "sz_aum_yi": sz_aum, "denom_yi": denom_yi,
        "index_close": last.get("idx"),
        "max_3y": {"val": round(float(max_pt["p"]), 4), "date": max_pt["d"]},
        "min_3y": {"val": round(float(min_pt["p"]), 4), "date": min_pt["d"]},
        "pctile_3y": pctile,
    }


def _slice_doc(doc: Dict[str, Any], cutoff_iso: str, sim_replay: bool, watermark8: str) -> Dict[str, Any]:
    new_indices: Dict[str, Any] = {}
    all_a_last, all_a_len = "", 0
    for idx_id, item in (doc.get("indices") or {}).items():
        if not isinstance(item, dict):
            continue
        ser = [pt for pt in (item.get("series") or []) if str(pt.get("d") or "") <= cutoff_iso]
        l2 = item.get("l2_proxy")
        if isinstance(l2, dict) and isinstance(l2.get("series"), list):
            l2 = {**l2, "series": [pt for pt in l2["series"] if str(pt.get("d") or "") <= cutoff_iso]}
        orig_latest = item.get("latest") or {}
        latest = (
            dict(orig_latest)
            if (ser and orig_latest.get("date") == ser[-1].get("d"))
            else _recompute_latest(ser, str(item.get("precision_grade") or "B"))
        )
        if idx_id == "all_a":
            all_a_last, all_a_len = (ser[-1]["d"] if ser else ""), len(ser)
        new_indices[idx_id] = {**item, "latest": latest, "series": ser, "l2_proxy": l2}

    meta = {**(doc.get("meta") or {}), "sim_replay": bool(sim_replay), "watermark8": watermark8 if sim_replay else ""}
    if all_a_last:
        meta.update(as_of=all_a_last, range_end=all_a_last, trading_days=all_a_len)
    sentinel = {**(doc.get("sentinel") or {}), "volume_surges": {"mode": "historical", "asof": "", "progress_pct": None, "items": []}}
    return {
        **doc, "meta": meta, "indices": new_indices, "sentinel": sentinel,
        "live": {"available": False, "asof": "", "note": "回放/历史复盘日定格态（不叠加实时行情）", "etfs": []},
    }


def _a_share_volume_progress(now_dt: Optional[dt.datetime] = None) -> float:
    """A 股日内 U 型累计成交进度曲线（09:33 前 0.0，10:00 22%，11:30 54%，14:30 84%，15:00 100%）。"""
    now = now_dt or dt.datetime.now()
    mins = now.hour * 60 + now.minute + now.second / 60.0
    if mins < 573.0:
        return 0.0
    if mins < 600.0:
        return max(0.08, ((mins - 570.0) / 30.0) * 0.22)
    if mins <= 690.0:
        return 0.22 + ((mins - 600.0) / 90.0) * 0.32
    if mins < 780.0:
        return 0.54
    if mins <= 870.0:
        return 0.54 + ((mins - 780.0) / 90.0) * 0.30
    return 0.84 + ((mins - 870.0) / 30.0) * 0.16 if mins < 900.0 else 1.0


def _update_intraday_ring(
    trade_date: str, ts_epoch: float, idx_id: str, amt_yi: float,
) -> Tuple[Optional[float], Optional[int]]:
    if _INTRADAY_VOL_RING.get("date") != trade_date:
        _INTRADAY_VOL_RING.update(date=trade_date, samples={})
    samples: List[Tuple[float, float]] = _INTRADAY_VOL_RING["samples"].setdefault(idx_id, [])
    if not samples or (ts_epoch - samples[-1][0]) >= 45.0:
        samples.append((ts_epoch, amt_yi))
        if len(samples) > 60:
            del samples[:-60]
    best_delta: Optional[float] = None
    best_mins: Optional[int] = None
    for prev_ts, prev_amt in samples[:-1]:
        dt_s = ts_epoch - prev_ts
        if 240.0 <= dt_s <= 1560.0:
            delta = amt_yi - prev_amt
            if delta > 0 and (best_delta is None or delta > best_delta):
                best_delta, best_mins = delta, max(1, int(round(dt_s / 60.0)))
    return best_delta, best_mins


def _direction_tag(pct_val: Optional[float]) -> str:
    if pct_val is not None and pct_val <= -0.3:
        return "护盘特征"
    return "放量拉升" if (pct_val is not None and pct_val >= 0.5) else "放量换手"


def _is_lead_hit(lead: Dict[str, Any]) -> bool:
    return (lead["ratio"] >= 2.0 and lead["amt_yi"] >= 5.0) or (
        lead["huijin_core"] and lead["ratio"] >= 1.8 and lead["amt_yi"] >= 3.0
    )


def _eval_index_etfs(
    idx_b: Dict[str, Any],
    lookup: Dict[str, Dict[str, Any]],
    *,
    live: bool,
    progress: float,
) -> Tuple[float, float, Optional[float], int, Optional[Dict[str, Any]], Optional[Dict[str, Any]], str]:
    sum_amt = sum_avg20 = w_num = w_den = 0.0
    resonant, asof = 0, ""
    lead_vol: Optional[Dict[str, Any]] = None
    lead_tail: Optional[Dict[str, Any]] = None

    for ed in idx_b.get("etfs") or []:
        code6, ts_code = str(ed.get("code") or ""), str(ed.get("ts_code") or "")
        rec = (lookup.get(ts_code) or lookup.get(code6)) if live else lookup.get(code6)
        if not isinstance(rec, dict):
            continue
        if live:
            avg20_yi = float(ed.get("avg20_yi") or 0.0)
            if avg20_yi <= 0 or rec.get("amount") is None:
                continue
            amt_yi = float(rec["amount"]) / 1e8
            if amt_yi < 0:
                continue
            if not asof and rec.get("asof"):
                asof = str(rec["asof"])
            pct_v = rec.get("pct") if rec.get("pct") is not None else rec.get("change_pct")
            pct_f = float(pct_v) if pct_v is not None else None
            ratio, tail30 = amt_yi / (avg20_yi * progress), None
        else:
            amt_yi = float(rec.get("amount") or 0.0) / 1e8
            avg20_raw = rec.get("avg20_amount")
            avg20_yi = (float(avg20_raw) / 1e8) if (avg20_raw is not None and float(avg20_raw) > 0) else float(ed.get("avg20_yi") or 0.0)
            if avg20_yi <= 0:
                continue
            ratio = float(rec["ratio"]) if rec.get("ratio") is not None else (amt_yi / avg20_yi)
            tail30 = float(rec["tail30_ratio"]) if rec.get("tail30_ratio") is not None else None
            pct_f = float(rec["pct"]) if rec.get("pct") is not None else None

        sum_amt += amt_yi
        sum_avg20 += avg20_yi
        if pct_f is not None and amt_yi > 0:
            w_num, w_den = w_num + pct_f * amt_yi, w_den + amt_yi
        if ratio >= 1.8 and amt_yi >= 2.0:
            resonant += 1
        cand = {
            "code": code6, "ts_code": ts_code, "name": ed.get("name") or rec.get("name") or code6,
            "amt_yi": round(amt_yi, 2), "avg20_yi": round(avg20_yi, 2), "ratio": round(ratio, 2),
            "pct": round(pct_f, 2) if pct_f is not None else None,
            "tail30_ratio": round(tail30, 4) if tail30 is not None else None,
            "huijin_core": bool(ed.get("huijin_core")),
        }
        key_fn = (lambda c: (c["ratio"] * (1.15 if c["huijin_core"] else 1.0), c["amt_yi"])) if live else (lambda c: (c["ratio"], c["amt_yi"]))
        if lead_vol is None or key_fn(cand) > key_fn(lead_vol):
            lead_vol = cand
        if not live and tail30 is not None and (
            (tail30 >= 0.22 and amt_yi >= 8.0) or (cand["huijin_core"] and tail30 >= 0.20 and amt_yi >= 5.0)
        ):
            if lead_tail is None or (tail30, amt_yi) > (lead_tail["tail30_ratio"] or 0.0, lead_tail["amt_yi"]):
                lead_tail = cand

    idx_pct = round(w_num / w_den, 2) if w_den > 0 else (lead_vol["pct"] if lead_vol else None)
    return sum_amt, sum_avg20, idx_pct, resonant, lead_vol, lead_tail, asof


def detect_index_volume_surges(
    doc: Dict[str, Any],
    live_quotes: Optional[Dict[str, Dict[str, Any]]],
    snapshot_doc: Optional[Dict[str, Any]],
    *,
    is_postclose: bool,
    now_dt: Optional[dt.datetime] = None,
) -> Dict[str, Any]:
    """检测核心指数与中证A500 的盘中/收盘集中放量异动（纯只读函数）。"""
    idx_baselines = (doc.get("volume_baselines") or {}).get("indices") or []
    idle = {"mode": "idle", "asof": "", "progress_pct": None, "items": []}
    if not idx_baselines:
        return idle

    now = now_dt or dt.datetime.now()
    is_live = (not is_postclose) and isinstance(live_quotes, dict) and bool(live_quotes)
    if not is_live and not (isinstance(snapshot_doc, dict) and isinstance(snapshot_doc.get("rows"), list)):
        return idle

    progress = _a_share_volume_progress(now) if is_live else 1.0
    if is_live and progress < 0.08:
        return {"mode": "idle", "asof": now.strftime("%H:%M"), "progress_pct": 0.0, "items": []}

    lookup = (
        live_quotes if is_live
        else {str(r.get("code") or "")[-6:]: r for r in snapshot_doc["rows"] if isinstance(r, dict) and len(str(r.get("code") or "")) >= 6}
    )
    trade_date = now.strftime("%Y-%m-%d")
    ts_epoch = now.timestamp() if now_dt is not None else time.time()
    asof, items = "", []

    for idx_b in idx_baselines:
        sum_amt, sum_avg20, idx_pct, resonant, lead_vol, lead_tail, rec_asof = _eval_index_etfs(
            idx_b, lookup, live=is_live, progress=progress,
        )
        if not asof and rec_asof:
            asof = rec_asof
        if sum_avg20 <= 0 or sum_amt <= 0 or lead_vol is None:
            continue

        idx_ratio = sum_amt / (sum_avg20 * progress)
        lead_hit = _is_lead_hit(lead_vol)
        if is_live:
            burst_yi, burst_mins = _update_intraday_ring(trade_date, ts_epoch, idx_b["id"], sum_amt)
            burst_hit = bool(burst_yi is not None and burst_yi >= 8.0 and (burst_yi / sum_avg20) >= 0.15)
            high_hit = (idx_ratio >= 2.0 and sum_amt >= 10.0) or resonant >= 2 or burst_hit
            warn_hit = (idx_ratio >= 1.5 and sum_amt >= 8.0) or lead_hit
            if not (high_hit or warn_hit):
                continue
            tags = []
            if idx_ratio >= 1.5:
                tags.append(f"折算量比{idx_ratio:.1f}x")
            if resonant >= 2:
                tags.append(f"{resonant}只共振")
            if burst_hit and burst_yi is not None and burst_mins is not None:
                tags.append(f"{burst_mins}m突击+{burst_yi:.1f}亿")
            if not tags:
                tags.append(f"{lead_vol['code']} 放量{lead_vol['ratio']:.1f}x")
            badge, chosen_lead = ("强放量" if high_hit else "集中放量"), lead_vol
        else:
            high_hit = (idx_ratio >= 2.0 and sum_amt >= 10.0) or resonant >= 2
            warn_hit = (idx_ratio >= 1.5 and sum_amt >= 8.0) or lead_hit or (lead_tail is not None)
            if not (high_hit or warn_hit):
                continue
            use_tail_only = (not high_hit) and (not lead_hit) and (idx_ratio < 1.5) and (lead_tail is not None)
            tags = []
            if idx_ratio >= 1.5:
                tags.append(f"整体放量{idx_ratio:.1f}x")
            if resonant >= 2:
                tags.append(f"{resonant}只共振")
            if lead_hit:
                tags.append(f"{lead_vol['code']} 放量{lead_vol['ratio']:.1f}x")
            if lead_tail is not None and lead_tail["tail30_ratio"] is not None:
                tags.append(f"{lead_tail['code']} 尾盘30m占{lead_tail['tail30_ratio'] * 100:.1f}%")
            badge = "强放量" if high_hit else ("尾盘集中" if use_tail_only else "集中放量")
            chosen_lead = lead_tail if use_tail_only else lead_vol

        items.append({
            "index_id": idx_b["id"], "short_name": idx_b.get("short_name") or idx_b["id"],
            "level": "high" if high_hit else "warn", "badge": badge,
            "idx_amt_yi": round(sum_amt, 1), "idx_avg20_yi": round(sum_avg20, 1),
            "idx_ratio": round(idx_ratio, 2), "idx_pct": idx_pct,
            "direction_tag": _direction_tag(idx_pct), "resonant_count": resonant,
            "tags": tags, "lead_etf": chosen_lead,
        })

    items.sort(
        key=lambda x: (
            1 if x["level"] == "high" else 0,
            1 if (is_live or x["badge"] != "尾盘集中") else 0,
            max(x["idx_ratio"], (x["lead_etf"] or {}).get("ratio") or 0.0),
            x["idx_amt_yi"],
        ),
        reverse=True,
    )
    if is_live:
        asof_out = asof[-8:-3] if len(asof) >= 8 and ":" in asof else now.strftime("%H:%M")
        return {"mode": "live", "asof": asof_out, "progress_pct": round(progress * 100.0, 1), "items": items[:8]}
    snap_date_raw = str(snapshot_doc.get("date") or "")
    return {"mode": "postclose", "asof": _norm_date_iso(snap_date_raw) or snap_date_raw, "progress_pct": 100.0, "items": items[:8]}


def _try_live_overlay(
    ctx: Any, extra_ts_codes: Optional[Iterable[str]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], bool]:
    default_off = {
        "available": False, "asof": "",
        "note": "收盘定格态（官方份额于交易日盘后 21:45–22:50 放数）", "etfs": [],
    }
    pc_fn = getattr(getattr(ctx, "trade_clock", None), "postclose", None)
    if callable(pc_fn):
        try:
            if pc_fn():
                return default_off, {}, True
        except Exception:  # noqa: BLE001
            pass

    qmap_fn = getattr(getattr(ctx, "quotes", None), "live_quotes_map", None)
    if not callable(qmap_fn):
        return default_off, {}, False
    ts_codes = list(dict.fromkeys([c for c, _, _ in _LIVE_LEADERS] + [c for c in (extra_ts_codes or ()) if c]))
    try:
        qmap = qmap_fn(ts_codes, include_etf=True, allow_fetch=False, wait_s=0.3) or {}
    except TypeError:
        try:
            qmap = qmap_fn(ts_codes) or {}
        except Exception:  # noqa: BLE001
            return default_off, {}, False
    except Exception:  # noqa: BLE001
        return default_off, {}, False
    if not isinstance(qmap, dict) or not qmap:
        return default_off, {}, False

    etfs, asof = [], ""
    for ts_code, code6, label in _LIVE_LEADERS:
        rec = qmap.get(ts_code) or qmap.get(code6)
        if not isinstance(rec, dict):
            continue
        price = rec.get("price") if rec.get("price") is not None else rec.get("last")
        if price is None:
            continue
        pct = rec.get("pct") if rec.get("pct") is not None else rec.get("change_pct")
        amt = rec.get("amount")
        if not asof and rec.get("asof"):
            asof = str(rec["asof"])
        etfs.append({
            "code": code6, "name": rec.get("name") or label, "price": round(float(price), 3),
            "pct": round(float(pct), 2) if pct is not None else None,
            "amount_yi": round(float(amt) / 1e8, 2) if amt is not None else None,
        })
    if not etfs:
        return default_off, qmap, False
    return (
        {"available": True, "asof": asof, "note": "盘中龙头ETF实时报价（官方份额将于盘后 21:45–22:50 放数更新）", "etfs": etfs},
        qmap, False,
    )


def build_penetration_response(
    ctx: Any, *, date: str = "", sim_replay: bool = False, watermark8: str = "",
) -> Dict[str, Any]:
    """装配 GET /api/p/intraday/penetration 响应（缺文件返回 ok:true, available:false 不 500）。"""
    try:
        doc = load_artifact(ctx)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "available": False, "schema": 1, "reason": f"龙队穿透率产物不可读：{type(exc).__name__}: {exc}"}
    if doc is None:
        return {"ok": True, "available": False, "schema": 1, "reason": REFRESH_HINT}

    wm_iso = _norm_date_iso(watermark8) if sim_replay else ""
    req_iso = _norm_date_iso(date) if date else ""
    cutoff_iso = min(wm_iso, req_iso) if (wm_iso and req_iso) else (wm_iso or req_iso)
    if cutoff_iso:
        return _slice_doc(doc, cutoff_iso, sim_replay=sim_replay, watermark8=watermark8)

    extra_ts = list(dict.fromkeys(
        str(e.get("ts_code") or "")
        for idx_b in (doc.get("volume_baselines") or {}).get("indices") or []
        for e in idx_b.get("etfs") or []
        if e.get("ts_code")
    ))
    live, qmap, is_postclose = _try_live_overlay(ctx, extra_ts_codes=extra_ts)
    snap_doc = None
    if is_postclose or not qmap:
        fn = getattr(ctx, "panel_json", None)
        if callable(fn):
            try:
                raw = fn("etf_snapshot_latest")
                snap_doc = raw if isinstance(raw, dict) else None
            except Exception:  # noqa: BLE001
                pass
    surges = detect_index_volume_surges(doc, qmap, snap_doc, is_postclose=is_postclose)
    return {
        **doc,
        "meta": {**(doc.get("meta") or {}), "sim_replay": False, "watermark8": ""},
        "sentinel": {**(doc.get("sentinel") or {}), "volume_surges": surges},
        "live": live,
    }
