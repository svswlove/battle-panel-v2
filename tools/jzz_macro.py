# -*- coding: utf-8 -*-
"""大霄观测 · 宏观经济 20 项国家统计局指标拉取与本地缓存（独立模块，不在插件侧跑 IO）。

数据源：国家统计局（NBS data.stats.gov.cn）20 项核心指标月度/季度序列；
缓存至 `data/panel_v2/daxiao/cache/http/macro_<date>.json`（12h TTL），
异常时回退最近一次成功缓存并标 `stale_cache=True`，绝不编造数据。
"""
from __future__ import annotations

import json
import os
import ssl
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

UA_MACRO = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://jzzglod.site/",
    "Accept": "application/json, text/plain, */*",
}

MACRO_URL = "https://jzzglod.site/api/market/macro"

MACRO_CATS: Tuple[Dict[str, str], ...] = (
    {"key": "景气前瞻", "title": "景气前瞻类 · 领先指标", "icon": "🧭"},
    {"key": "宏观基本面", "title": "宏观基本面类 · 总量验证", "icon": "🏛️"},
    {"key": "价格与通胀", "title": "价格与通胀类 · 周期与政策", "icon": "🌡️"},
    {"key": "行业细分", "title": "行业细分景气类 · 板块轮动", "icon": "🏭"},
)

MACRO_CAT_KEYS: Tuple[str, ...] = tuple(c["key"] for c in MACRO_CATS)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _period_sort_key(period: str) -> Tuple[int, int]:
    """把 '2026-10' 或 '2026Q3' 转成可排序的 (year, month_idx)。"""
    p = str(period or "").strip()
    if "Q" in p and len(p) >= 6:
        y = int(p[:4]) if p[:4].isdigit() else 0
        q = int(p.split("Q", 1)[1]) if p.split("Q", 1)[1].isdigit() else 0
        return (y, q * 3)
    parts = p.split("-")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return (int(parts[0]), int(parts[1]))
    return (0, 0)


def _normalize_macro(doc: Dict[str, Any], stale_cache: bool = False) -> Dict[str, Any]:
    raw_inds = doc.get("indicators") or []
    indicators: List[Dict[str, Any]] = []
    max_month = ""
    for item in raw_inds:
        raw_series = item.get("series") or {}
        ordered_keys = sorted(raw_series.keys(), key=_period_sort_key)
        series: Dict[str, float] = {}
        vals: List[float] = []
        for k in ordered_keys:
            v = raw_series.get(k)
            if v is None:
                continue
            try:
                fv = round(float(v), 2)
            except (TypeError, ValueError):
                continue
            series[k] = fv
            vals.append(fv)
        if not series:
            continue
        first_p = ordered_keys[0]
        last_p = ordered_keys[-1]
        if "Q" not in last_p and last_p > max_month:
            max_month = last_p
        latest_v = vals[-1]
        prev_v = vals[-2] if len(vals) >= 2 else None
        mom = round(latest_v - prev_v, 2) if prev_v is not None else None
        indicators.append({
            "key": item.get("key") or "",
            "name": item.get("name") or "",
            "cat": item.get("cat") or "宏观基本面",
            "unit": item.get("unit") or "%",
            "threshold": item.get("threshold"),
            "desc": item.get("desc") or "",
            "impact": item.get("impact") or "",
            "note": item.get("note") or "",
            "first": first_p,
            "last": last_p,
            "n": len(vals),
            "latest": latest_v,
            "prev": prev_v,
            "mom": mom,
            "series": series,
        })
    return {
        "as_of": max_month or (indicators[0]["last"] if indicators else None),
        "updated": doc.get("updated") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": doc.get("source") or "国家统计局 (data.stats.gov.cn)",
        "stale_cache": stale_cache,
        "cats": [dict(c) for c in MACRO_CATS],
        "count": len(indicators),
        "indicators": indicators,
    }


def _fetch_remote(timeout: float = 15.0, retries: int = 2) -> Dict[str, Any]:
    ctx = ssl._create_unverified_context()
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(MACRO_URL, headers=UA_MACRO)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                doc = json.loads(resp.read().decode("utf-8", "ignore"))
            if isinstance(doc, dict) and doc.get("indicators"):
                return doc
            raise RuntimeError("macro payload empty")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError("宏观数据拉取失败：%s" % last_err)


def fetch_macro(cache_dir: Path, force: bool = False, max_age_s: float = 12 * 3600) -> Dict[str, Any]:
    """获取宏观经济 20 项指标（带当日缓存 + 历史缓存降级）。"""
    http_dir = Path(cache_dir) / "http"
    today8 = datetime.now().strftime("%Y%m%d")
    today_path = http_dir / ("macro_%s.json" % today8)

    if not force and today_path.is_file():
        try:
            if time.time() - today_path.stat().st_mtime < max_age_s:
                doc = json.loads(today_path.read_text(encoding="utf-8"))
                return _normalize_macro(doc, stale_cache=False)
        except (OSError, ValueError):
            pass

    try:
        doc = _fetch_remote()
        _atomic_write_json(today_path, doc)
        return _normalize_macro(doc, stale_cache=False)
    except Exception:  # noqa: BLE001
        # 回退最近一份成功缓存（不伪造新数据）
        old_files = sorted(http_dir.glob("macro_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in old_files:
            try:
                doc = json.loads(old.read_text(encoding="utf-8"))
                if doc.get("indicators"):
                    return _normalize_macro(doc, stale_cache=True)
            except (OSError, ValueError):
                continue
        return {
            "as_of": None,
            "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": "国家统计局 (data.stats.gov.cn)",
            "stale_cache": True,
            "cats": [dict(c) for c in MACRO_CATS],
            "count": 0,
            "indicators": [],
        }
