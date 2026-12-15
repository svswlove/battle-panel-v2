# -*- coding: utf-8 -*-
"""多指数龙队穿透率只读视图装配（严格零 arch_guard R1–R6 违规）。

硬约束：
- 严禁 import sqlite3 / eltdx / requests / urllib / httpx 等库；
- 严禁修改 sys.path；
- 严禁任何写盘操作；
- 仅只读 Path(ctx.data_dir) / "dragon_penetration_latest.json"（按 (mtime_ns, size) 进程内缓存）。
"""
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
    """清空进程内文件缓存与盘中成交滑窗（供单测隔离使用）。"""
    _CACHE["key"] = None
    _CACHE["doc"] = None
    _INTRADAY_VOL_RING["date"] = ""
    _INTRADAY_VOL_RING["samples"] = {}


def _norm_date_iso(raw: Any) -> str:
    """将 YYYYMMDD / YYYY-MM-DD 归一成 YYYY-MM-DD；非法返回空串。"""
    s = str(raw or "").strip().replace("-", "")
    if len(s) >= 8 and s[:8].isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return ""


def _artifact_path(ctx: Any) -> Optional[Path]:
    data_dir = getattr(ctx, "data_dir", None)
    if data_dir is None:
        return None
    return Path(data_dir) / ARTIFACT


def load_artifact(ctx: Any) -> Optional[Dict[str, Any]]:
    """按 (path, mtime_ns, size) 缓存只读加载 dragon_penetration_latest.json；不存在返回 None。"""
    path = _artifact_path(ctx)
    if path is None or not path.is_file():
        return None
    st = path.stat()
    key: Tuple[str, int, int] = (str(path), st.st_mtime_ns, st.st_size)
    if _CACHE["key"] != key:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            raise ValueError("dragon_penetration_latest.json 结构不符（schema != 1）")
        _CACHE["key"] = key
        _CACHE["doc"] = doc
    return _CACHE["doc"]


def _recompute_latest(series: List[Dict[str, Any]], grade: str) -> Dict[str, Any]:
    """根据裁切后的 series 重算 latest 摘要（用于 sim 回放与历史复盘日）。"""
    if not series:
        return {}
    last = series[-1]
    p_vals = [x["p"] for x in series if x.get("p") is not None]
    p_cur = last.get("p")
    aum = float(last.get("aum") or 0.0)
    p_sh = last.get("p_sh")
    p_alt = last.get("p_alt")

    denom_yi = round(aum / (p_cur / 100.0), 2) if (p_cur and p_cur > 0) else 0.0
    if grade == "C" or p_sh is None:
        sh_aum = 0.0
        sz_aum = round(aum, 2)
    else:
        sh_aum = round(denom_yi * (float(p_sh) / 100.0), 2) if denom_yi > 0 else 0.0
        sz_aum = round(max(0.0, aum - sh_aum), 2)

    def _chg(k: int) -> Optional[float]:
        if len(series) > k and series[-1 - k].get("p") is not None and p_cur is not None:
            return round(float(p_cur) - float(series[-1 - k]["p"]), 4)
        return None

    is_sparse = (grade == "C") or len(series) < 60
    if is_sparse:
        chg_1d = None
        if len(series) >= 2 and not series[-1].get("anchor") and not series[-2].get("anchor"):
            chg_1d = round(float(series[-1]["p"]) - float(series[-2]["p"]), 4)
        chg_5d = None
        chg_20d = None
    else:
        chg_1d = _chg(1)
        chg_5d = _chg(5)
        chg_20d = _chg(20)

    max_pt = max(series, key=lambda x: float(x.get("p") or -1e9))
    min_pt = min(series, key=lambda x: float(x.get("p") or 1e9))
    pctile = round(sum(1 for v in p_vals if v <= p_cur) / len(p_vals) * 100.0, 1) if p_vals else 0.0

    return {
        "date": last["d"],
        "pen_pct": round(float(p_cur), 4) if p_cur is not None else None,
        "chg_1d_pp": chg_1d,
        "chg_5d_pp": chg_5d,
        "chg_20d_pp": chg_20d,
        "pen_sh_pct": round(float(p_sh), 4) if p_sh is not None else None,
        "pen_alt_pct": round(float(p_alt), 4) if p_alt is not None else None,
        "aum_yi": round(aum, 2),
        "sh_aum_yi": sh_aum,
        "sz_aum_yi": sz_aum,
        "denom_yi": denom_yi,
        "index_close": last.get("idx"),
        "max_3y": {"val": round(float(max_pt["p"]), 4), "date": max_pt["d"]},
        "min_3y": {"val": round(float(min_pt["p"]), 4), "date": min_pt["d"]},
        "pctile_3y": pctile,
    }


def _slice_doc(doc: Dict[str, Any], cutoff_iso: str, sim_replay: bool, watermark8: str) -> Dict[str, Any]:
    """按 cutoff_iso（YYYY-MM-DD）裁切全部指数序列与元数据，不修改缓存原对象。"""
    orig_indices = doc.get("indices") or {}
    new_indices: Dict[str, Any] = {}
    all_a_last = ""
    all_a_len = 0

    for idx_id, item in orig_indices.items():
        if not isinstance(item, dict):
            continue
        ser = [pt for pt in (item.get("series") or []) if str(pt.get("d") or "") <= cutoff_iso]
        grade = str(item.get("precision_grade") or "B")
        l2 = item.get("l2_proxy")
        if isinstance(l2, dict) and isinstance(l2.get("series"), list):
            l2 = {
                **l2,
                "series": [pt for pt in l2["series"] if str(pt.get("d") or "") <= cutoff_iso],
            }
        # 若裁切日 >= 原始末日，直接保留原 latest（含精确沪深拆分）
        orig_latest = item.get("latest") or {}
        if ser and orig_latest.get("date") == ser[-1].get("d"):
            latest = dict(orig_latest)
        else:
            latest = _recompute_latest(ser, grade)
        if idx_id == "all_a":
            all_a_last = ser[-1]["d"] if ser else ""
            all_a_len = len(ser)
        new_indices[idx_id] = {
            **item,
            "latest": latest,
            "series": ser,
            "l2_proxy": l2,
        }

    meta = dict(doc.get("meta") or {})
    if all_a_last:
        meta["as_of"] = all_a_last
        meta["range_end"] = all_a_last
        meta["trading_days"] = all_a_len
    meta["sim_replay"] = bool(sim_replay)
    meta["watermark8"] = watermark8 if sim_replay else ""

    sentinel = {
        **(doc.get("sentinel") or {}),
        "volume_surges": {
            "mode": "historical",
            "asof": "",
            "progress_pct": None,
            "items": [],
        },
    }

    return {
        **doc,
        "meta": meta,
        "indices": new_indices,
        "sentinel": sentinel,
        "live": {
            "available": False,
            "asof": "",
            "note": "回放/历史复盘日定格态（不叠加实时行情）",
            "etfs": [],
        },
    }


def _a_share_volume_progress(now_dt: Optional[dt.datetime] = None) -> float:
    """A 股日内 U 型累计成交进度曲线（09:30→10:00: 22%，11:30: 54%，14:30: 84%，15:00: 100%）。
    09:33 前返回 0.0（避开集合竞价后首 3 分钟噪音），生效后下限 0.08。
    """
    now = now_dt or dt.datetime.now()
    mins = now.hour * 60 + now.minute + now.second / 60.0
    if mins < 9 * 60 + 33:
        return 0.0
    if mins < 10 * 60:
        frac = ((mins - 570.0) / 30.0) * 0.22
        return max(0.08, frac)
    if mins <= 11 * 60 + 30:
        return 0.22 + ((mins - 600.0) / 90.0) * 0.32
    if mins < 13 * 60:
        return 0.54
    if mins <= 14 * 60 + 30:
        return 0.54 + ((mins - 780.0) / 90.0) * 0.30
    if mins < 15 * 60:
        return 0.84 + ((mins - 870.0) / 30.0) * 0.16
    return 1.0


def _update_intraday_ring(
    trade_date: str,
    ts_epoch: float,
    idx_id: str,
    amt_yi: float,
) -> Tuple[Optional[float], Optional[int]]:
    """纯内存记录盘中各指数累计成交额，返回近 5–25 分钟窗口内的短时突击成交增量（亿元, 分钟）。"""
    if _INTRADAY_VOL_RING.get("date") != trade_date:
        _INTRADAY_VOL_RING["date"] = trade_date
        _INTRADAY_VOL_RING["samples"] = {}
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
                best_delta = delta
                best_mins = max(1, int(round(dt_s / 60.0)))
    return best_delta, best_mins


def _direction_tag(pct_val: Optional[float]) -> str:
    if pct_val is None:
        return "放量换手"
    if pct_val <= -0.3:
        return "护盘特征"
    if pct_val >= 0.5:
        return "放量拉升"
    return "放量换手"


def _try_snapshot_doc(ctx: Any) -> Optional[Dict[str, Any]]:
    """通过核心白名单 ctx.panel_json 只读加载当日 etf_snapshot_latest；缺失或未授权静默返回 None。"""
    fn = getattr(ctx, "panel_json", None)
    if not callable(fn):
        return None
    try:
        doc = fn("etf_snapshot_latest")
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _collect_baseline_ts_codes(doc: Dict[str, Any]) -> List[str]:
    vb = doc.get("volume_baselines") or {}
    out: List[str] = []
    seen: set[str] = set()
    for idx_b in vb.get("indices") or []:
        for e in idx_b.get("etfs") or []:
            ts = str(e.get("ts_code") or "")
            if ts and ts not in seen:
                seen.add(ts)
                out.append(ts)
    return out


def detect_index_volume_surges(
    doc: Dict[str, Any],
    live_quotes: Optional[Dict[str, Dict[str, Any]]],
    snapshot_doc: Optional[Dict[str, Any]],
    *,
    is_postclose: bool,
    now_dt: Optional[dt.datetime] = None,
) -> Dict[str, Any]:
    """检测核心指数与中证A500 的盘中/收盘集中放量异动（纯只读函数，无任何网络或写盘）。"""
    vb = doc.get("volume_baselines") or {}
    idx_baselines = vb.get("indices") or []
    if not idx_baselines:
        return {"mode": "idle", "asof": "", "progress_pct": None, "items": []}

    now = now_dt or dt.datetime.now()
    items: List[Dict[str, Any]] = []

    # 1) 盘中实时路径
    if not is_postclose and isinstance(live_quotes, dict) and live_quotes:
        progress = _a_share_volume_progress(now)
        if progress < 0.08:
            return {"mode": "idle", "asof": now.strftime("%H:%M"), "progress_pct": 0.0, "items": []}

        asof = ""
        trade_date = now.strftime("%Y-%m-%d")
        ts_epoch = now.timestamp() if now_dt is not None else time.time()

        for idx_b in idx_baselines:
            etf_defs = idx_b.get("etfs") or []
            sum_amt = 0.0
            sum_avg20 = 0.0
            w_pct_num = 0.0
            w_pct_den = 0.0
            resonant = 0
            lead: Optional[Dict[str, Any]] = None

            for ed in etf_defs:
                ts_code = str(ed.get("ts_code") or "")
                code6 = str(ed.get("code") or "")
                avg20 = float(ed.get("avg20_yi") or 0.0)
                if avg20 <= 0:
                    continue
                rec = live_quotes.get(ts_code) or live_quotes.get(code6)
                if not isinstance(rec, dict) or rec.get("amount") is None:
                    continue
                amt_yi = float(rec["amount"]) / 1e8
                if amt_yi < 0:
                    continue
                if not asof and rec.get("asof"):
                    asof = str(rec["asof"])
                pct_v = rec.get("pct") if rec.get("pct") is not None else rec.get("change_pct")
                pct_f = float(pct_v) if pct_v is not None else None
                ratio = amt_yi / (avg20 * progress)
                sum_amt += amt_yi
                sum_avg20 += avg20
                if pct_f is not None and amt_yi > 0:
                    w_pct_num += pct_f * amt_yi
                    w_pct_den += amt_yi
                if ratio >= 1.8 and amt_yi >= 2.0:
                    resonant += 1
                cand = {
                    "code": code6,
                    "ts_code": ts_code,
                    "name": ed.get("name") or rec.get("name") or code6,
                    "amt_yi": round(amt_yi, 2),
                    "avg20_yi": round(avg20, 2),
                    "ratio": round(ratio, 2),
                    "pct": round(pct_f, 2) if pct_f is not None else None,
                    "tail30_ratio": None,
                    "huijin_core": bool(ed.get("huijin_core")),
                }
                if lead is None or (cand["ratio"] * (1.15 if cand["huijin_core"] else 1.0), cand["amt_yi"]) > (
                    lead["ratio"] * (1.15 if lead["huijin_core"] else 1.0),
                    lead["amt_yi"],
                ):
                    lead = cand

            if sum_avg20 <= 0 or sum_amt <= 0 or lead is None:
                continue
            idx_ratio = sum_amt / (sum_avg20 * progress)
            idx_pct = round(w_pct_num / w_pct_den, 2) if w_pct_den > 0 else lead["pct"]
            burst_yi, burst_mins = _update_intraday_ring(trade_date, ts_epoch, idx_b["id"], sum_amt)
            burst_hit = bool(
                burst_yi is not None and burst_yi >= 8.0 and (burst_yi / sum_avg20) >= 0.15
            )

            lead_hit = (lead["ratio"] >= 2.0 and lead["amt_yi"] >= 5.0) or (
                lead["huijin_core"] and lead["ratio"] >= 1.8 and lead["amt_yi"] >= 3.0
            )
            high_hit = (idx_ratio >= 2.0 and sum_amt >= 10.0) or resonant >= 2 or burst_hit
            warn_hit = (idx_ratio >= 1.5 and sum_amt >= 8.0) or lead_hit
            if not (high_hit or warn_hit):
                continue

            tags: List[str] = []
            if idx_ratio >= 1.5:
                tags.append(f"折算量比{idx_ratio:.1f}x")
            if resonant >= 2:
                tags.append(f"{resonant}只共振")
            if burst_hit and burst_yi is not None and burst_mins is not None:
                tags.append(f"{burst_mins}m突击+{burst_yi:.1f}亿")
            if not tags:
                tags.append(f"{lead['code']} 放量{lead['ratio']:.1f}x")

            items.append({
                "index_id": idx_b["id"],
                "short_name": idx_b.get("short_name") or idx_b["id"],
                "level": "high" if high_hit else "warn",
                "badge": "强放量" if high_hit else "集中放量",
                "idx_amt_yi": round(sum_amt, 1),
                "idx_avg20_yi": round(sum_avg20, 1),
                "idx_ratio": round(idx_ratio, 2),
                "idx_pct": idx_pct,
                "direction_tag": _direction_tag(idx_pct),
                "resonant_count": resonant,
                "tags": tags,
                "lead_etf": lead,
            })

        items.sort(
            key=lambda x: (
                1 if x["level"] == "high" else 0,
                max(x["idx_ratio"], (x["lead_etf"] or {}).get("ratio") or 0.0),
                x["idx_amt_yi"],
            ),
            reverse=True,
        )
        asof_short = asof[-8:-3] if len(asof) >= 8 and ":" in asof else now.strftime("%H:%M")
        return {
            "mode": "live",
            "asof": asof_short,
            "progress_pct": round(progress * 100.0, 1),
            "items": items[:8],
        }

    # 2) 盘后定格路径（读取 etf_snapshot_latest，含全天量比 + 尾盘30m集中度）
    if isinstance(snapshot_doc, dict) and isinstance(snapshot_doc.get("rows"), list):
        snap_date_raw = str(snapshot_doc.get("date") or "")
        snap_date = _norm_date_iso(snap_date_raw) or snap_date_raw
        by6: Dict[str, Dict[str, Any]] = {}
        for r in snapshot_doc["rows"]:
            if not isinstance(r, dict):
                continue
            code = str(r.get("code") or "")
            if len(code) >= 6:
                by6[code[-6:]] = r

        for idx_b in idx_baselines:
            etf_defs = idx_b.get("etfs") or []
            sum_amt = 0.0
            sum_avg20 = 0.0
            w_pct_num = 0.0
            w_pct_den = 0.0
            resonant = 0
            lead_vol: Optional[Dict[str, Any]] = None
            lead_tail: Optional[Dict[str, Any]] = None

            for ed in etf_defs:
                code6 = str(ed.get("code") or "")
                ts_code = str(ed.get("ts_code") or "")
                r = by6.get(code6)
                if not r:
                    continue
                amt_yi = float(r.get("amount") or 0.0) / 1e8
                avg20_raw = r.get("avg20_amount")
                avg20_yi = (float(avg20_raw) / 1e8) if (avg20_raw is not None and float(avg20_raw) > 0) else float(ed.get("avg20_yi") or 0.0)
                if avg20_yi <= 0:
                    continue
                ratio = float(r["ratio"]) if r.get("ratio") is not None else (amt_yi / avg20_yi)
                tail30 = float(r["tail30_ratio"]) if r.get("tail30_ratio") is not None else None
                pct_f = float(r["pct"]) if r.get("pct") is not None else None
                sum_amt += amt_yi
                sum_avg20 += avg20_yi
                if pct_f is not None and amt_yi > 0:
                    w_pct_num += pct_f * amt_yi
                    w_pct_den += amt_yi
                if ratio >= 1.8 and amt_yi >= 2.0:
                    resonant += 1
                cand = {
                    "code": code6,
                    "ts_code": ts_code,
                    "name": ed.get("name") or r.get("name") or code6,
                    "amt_yi": round(amt_yi, 2),
                    "avg20_yi": round(avg20_yi, 2),
                    "ratio": round(ratio, 2),
                    "pct": round(pct_f, 2) if pct_f is not None else None,
                    "tail30_ratio": round(tail30, 4) if tail30 is not None else None,
                    "huijin_core": bool(ed.get("huijin_core")),
                }
                if lead_vol is None or (cand["ratio"], cand["amt_yi"]) > (lead_vol["ratio"], lead_vol["amt_yi"]):
                    lead_vol = cand
                tail_ok = tail30 is not None and (
                    (tail30 >= 0.22 and amt_yi >= 8.0) or (cand["huijin_core"] and tail30 >= 0.20 and amt_yi >= 5.0)
                )
                if tail_ok and (lead_tail is None or (tail30, amt_yi) > (lead_tail["tail30_ratio"] or 0.0, lead_tail["amt_yi"])):
                    lead_tail = cand

            if sum_avg20 <= 0 or sum_amt <= 0 or lead_vol is None:
                continue
            idx_ratio = sum_amt / sum_avg20
            idx_pct = round(w_pct_num / w_pct_den, 2) if w_pct_den > 0 else lead_vol["pct"]
            vol_lead_hit = (lead_vol["ratio"] >= 2.0 and lead_vol["amt_yi"] >= 5.0) or (
                lead_vol["huijin_core"] and lead_vol["ratio"] >= 1.8 and lead_vol["amt_yi"] >= 3.0
            )
            high_hit = (idx_ratio >= 2.0 and sum_amt >= 10.0) or resonant >= 2
            warn_hit = (idx_ratio >= 1.5 and sum_amt >= 8.0) or vol_lead_hit or (lead_tail is not None)
            if not (high_hit or warn_hit):
                continue

            use_tail_only = (not high_hit) and (not vol_lead_hit) and (idx_ratio < 1.5) and (lead_tail is not None)
            chosen_lead = lead_tail if use_tail_only else lead_vol
            tags = []
            if idx_ratio >= 1.5:
                tags.append(f"整体放量{idx_ratio:.1f}x")
            if resonant >= 2:
                tags.append(f"{resonant}只共振")
            if vol_lead_hit:
                tags.append(f"{lead_vol['code']} 放量{lead_vol['ratio']:.1f}x")
            if lead_tail is not None and lead_tail["tail30_ratio"] is not None:
                tags.append(f"{lead_tail['code']} 尾盘30m占{lead_tail['tail30_ratio'] * 100:.1f}%")

            badge = "强放量" if high_hit else ("尾盘集中" if use_tail_only else "集中放量")
            items.append({
                "index_id": idx_b["id"],
                "short_name": idx_b.get("short_name") or idx_b["id"],
                "level": "high" if high_hit else "warn",
                "badge": badge,
                "idx_amt_yi": round(sum_amt, 1),
                "idx_avg20_yi": round(sum_avg20, 1),
                "idx_ratio": round(idx_ratio, 2),
                "idx_pct": idx_pct,
                "direction_tag": _direction_tag(idx_pct),
                "resonant_count": resonant,
                "tags": tags,
                "lead_etf": chosen_lead,
            })

        items.sort(
            key=lambda x: (
                1 if x["level"] == "high" else 0,
                0 if x["badge"] == "尾盘集中" else 1,
                max(x["idx_ratio"], (x["lead_etf"] or {}).get("ratio") or 0.0),
                x["idx_amt_yi"],
            ),
            reverse=True,
        )
        return {
            "mode": "postclose",
            "asof": snap_date,
            "progress_pct": 100.0,
            "items": items[:8],
        }

    return {"mode": "idle", "asof": "", "progress_pct": None, "items": []}


def _is_postclose(ctx: Any) -> bool:
    tc = getattr(ctx, "trade_clock", None)
    if tc is not None:
        pc_fn = getattr(tc, "postclose", None)
        if callable(pc_fn):
            try:
                return bool(pc_fn())
            except Exception:  # noqa: BLE001
                return False
    return False


def _try_live_overlay(
    ctx: Any,
    extra_ts_codes: Optional[Iterable[str]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], bool]:
    """盘中尝试通过 ctx.quotes 只读获取龙头 + 监控池 ETF 实时报价；取不到静默降级。"""
    default_off = {
        "available": False,
        "asof": "",
        "note": "收盘定格态（官方份额于交易日盘后 21:45–22:50 放数）",
        "etfs": [],
    }
    postclose = _is_postclose(ctx)
    if postclose:
        return default_off, {}, True

    quotes = getattr(ctx, "quotes", None)
    qmap_fn = getattr(quotes, "live_quotes_map", None) if quotes is not None else None
    if not callable(qmap_fn):
        return default_off, {}, False

    ts_codes = [c for c, _, _ in _LIVE_LEADERS]
    seen = set(ts_codes)
    for c in (extra_ts_codes or ()):
        if c and c not in seen:
            seen.add(c)
            ts_codes.append(c)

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

    etfs: List[Dict[str, Any]] = []
    asof = ""
    for ts_code, code6, label in _LIVE_LEADERS:
        rec = qmap.get(ts_code) or qmap.get(code6)
        if not isinstance(rec, dict):
            continue
        price = rec.get("price") if rec.get("price") is not None else rec.get("last")
        pct = rec.get("pct") if rec.get("pct") is not None else rec.get("change_pct")
        amt = rec.get("amount")
        if price is None:
            continue
        if not asof and rec.get("asof"):
            asof = str(rec.get("asof"))
        etfs.append({
            "code": code6,
            "name": rec.get("name") or label,
            "price": round(float(price), 3),
            "pct": round(float(pct), 2) if pct is not None else None,
            "amount_yi": round(float(amt) / 1e8, 2) if amt is not None else None,
        })

    if not etfs:
        return default_off, qmap, False
    return (
        {
            "available": True,
            "asof": asof,
            "note": "盘中龙头ETF实时报价（官方份额将于盘后 21:45–22:50 放数更新）",
            "etfs": etfs,
        },
        qmap,
        False,
    )


def build_penetration_response(
    ctx: Any,
    *,
    date: str = "",
    sim_replay: bool = False,
    watermark8: str = "",
) -> Dict[str, Any]:
    """装配 GET /api/p/intraday/penetration 响应（缺文件返回 ok:true, available:false 不 500）。"""
    try:
        doc = load_artifact(ctx)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "available": False,
            "schema": 1,
            "reason": f"龙队穿透率产物不可读：{type(exc).__name__}: {exc}",
        }
    if doc is None:
        return {
            "ok": True,
            "available": False,
            "schema": 1,
            "reason": REFRESH_HINT,
        }

    wm_iso = _norm_date_iso(watermark8) if sim_replay else ""
    req_iso = _norm_date_iso(date) if date else ""

    cutoff_iso = ""
    if wm_iso and req_iso:
        cutoff_iso = min(wm_iso, req_iso)
    elif wm_iso:
        cutoff_iso = wm_iso
    elif req_iso:
        cutoff_iso = req_iso

    if cutoff_iso:
        return _slice_doc(doc, cutoff_iso, sim_replay=sim_replay, watermark8=watermark8)

    extra_ts = _collect_baseline_ts_codes(doc)
    live, qmap, is_postclose = _try_live_overlay(ctx, extra_ts_codes=extra_ts)
    snap_doc = _try_snapshot_doc(ctx) if (is_postclose or not qmap) else None
    surges = detect_index_volume_surges(
        doc, qmap, snap_doc, is_postclose=is_postclose
    )
    meta = dict(doc.get("meta") or {})
    meta["sim_replay"] = False
    meta["watermark8"] = ""
    sentinel = {**(doc.get("sentinel") or {}), "volume_surges": surges}
    return {
        **doc,
        "meta": meta,
        "sentinel": sentinel,
        "live": live,
    }
