# -*- coding: utf-8 -*-
"""大霄观测 · 宏观经济 20 项国家统计局指标拉取与本地缓存（12h TTL，失败回退历史缓存）。"""
from __future__ import annotations

import json, ssl, time, urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple
from tools._common import now_str, read_json, safe_float, today_d8, write_json_atomic

UA_MACRO = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": "https://jzzglod.site/", "Accept": "application/json, text/plain, */*"}
MACRO_URL = "https://jzzglod.site/api/market/macro"
MACRO_CATS: Tuple[Dict[str, str], ...] = (
    {"key": "景气前瞻", "title": "景气前瞻类 · 领先指标", "icon": "🧭"}, {"key": "宏观基本面", "title": "宏观基本面类 · 总量验证", "icon": "🏛️"},
    {"key": "价格与通胀", "title": "价格与通胀类 · 周期与政策", "icon": "🌡️"}, {"key": "行业细分", "title": "行业细分景气类 · 板块轮动", "icon": "🏭"},
)
_ITEM_DEFAULTS = (("key", ""), ("name", ""), ("cat", "宏观基本面"), ("unit", "%"), ("desc", ""), ("impact", ""), ("note", ""))

def _period_sort_key(period: str) -> Tuple[int, int]:
    p = str(period or "").strip()
    if "Q" in p and len(p) >= 6:
        q = p.split("Q", 1)[1]
        return (int(p[:4]) if p[:4].isdigit() else 0, int(q) * 3 if q.isdigit() else 0)
    parts = p.split("-")
    return (int(parts[0]), int(parts[1])) if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit() else (0, 0)

def _normalize_macro(doc: Dict[str, Any], stale_cache: bool = False) -> Dict[str, Any]:
    indicators: List[Dict[str, Any]] = []
    max_month = ""
    for item in doc.get("indicators") or []:
        raw_s = item.get("series") or {}
        series = {k: round(v, 2) for k in sorted(raw_s, key=_period_sort_key) if (v := safe_float(raw_s.get(k))) is not None}
        if not series:
            continue
        keys, vals = list(series), list(series.values())
        if "Q" not in keys[-1] and keys[-1] > max_month:
            max_month = keys[-1]
        prev_v = vals[-2] if len(vals) >= 2 else None
        indicators.append({
            **{k: item.get(k) or d for k, d in _ITEM_DEFAULTS},
            "threshold": item.get("threshold"), "first": keys[0], "last": keys[-1], "n": len(vals),
            "latest": vals[-1], "prev": prev_v, "mom": round(vals[-1] - prev_v, 2) if prev_v is not None else None, "series": series,
        })
    return {
        "as_of": max_month or (indicators[0]["last"] if indicators else None),
        "updated": doc.get("updated") or now_str(),
        "source": doc.get("source") or "国家统计局 (data.stats.gov.cn)",
        "stale_cache": stale_cache, "cats": [dict(c) for c in MACRO_CATS],
        "count": len(indicators), "indicators": indicators,
    }

def _fetch_remote(timeout: float = 15.0, retries: int = 2) -> Dict[str, Any]:
    ctx, last_err = ssl._create_unverified_context(), None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(MACRO_URL, headers=UA_MACRO), timeout=timeout, context=ctx) as resp:
                doc = json.loads(resp.read().decode("utf-8", "ignore"))
            if isinstance(doc, dict) and doc.get("indicators"):
                return doc
            raise RuntimeError("macro payload empty")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"宏观数据拉取失败：{last_err}")

def fetch_macro(cache_dir: Path, force: bool = False, max_age_s: float = 12 * 3600) -> Dict[str, Any]:
    http_dir = Path(cache_dir) / "http"
    today_path = http_dir / f"macro_{today_d8()}.json"
    if not force and today_path.is_file() and time.time() - today_path.stat().st_mtime < max_age_s and (doc := read_json(today_path)) is not None:
        return _normalize_macro(doc, stale_cache=False)
    try:
        doc = _fetch_remote()
        write_json_atomic(today_path, doc, compact=True)
        return _normalize_macro(doc, stale_cache=False)
    except Exception:  # noqa: BLE001
        for old in sorted(http_dir.glob("macro_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if (doc := read_json(old)) and doc.get("indicators"):
                return _normalize_macro(doc, stale_cache=True)
        return _normalize_macro({}, stale_cache=True)
