# -*- coding: utf-8 -*-
"""LiveQuoteHub 磁盘缓存读/写与被动种子加载（经 ctx.cache_write，零裸写，quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt
import logging
import time
from pathlib import Path
from typing import Any, Iterable

from app.core import paths
from app.plugins.quotes_tdx import client as _cli
from app.plugins.quotes_tdx.live_helpers import (
    CORE_INDICES_TS,
    DISK_SAVE_INTERVAL_S,
    DISK_SCHEMA_VERSION,
    RING_DISK_FRAMES,
    RING_SAVE_INTERVAL_S,
    _cache_dir,
    _is_etf_ts,
    _legacy_cache_dir,
    _pack_quote_row,
    _read_json_optional,
    _to_float,
    _unpack_quote_row,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.live_storage")


def quotes_file(date8: str) -> Path:
    p = _cache_dir() / f"live_quotes_{date8}.json"
    if p.is_file():
        return p
    leg = _legacy_cache_dir() / f"live_quotes_{date8}.json"
    return leg if leg.is_file() else p


def ring_file(date8: str) -> Path:
    p = _cache_dir() / f"live_ring_{date8}.json"
    if p.is_file():
        return p
    leg = _legacy_cache_dir() / f"live_ring_{date8}.json"
    return leg if leg.is_file() else p


def load_disk_locked(hub: Any, date8: str) -> bool:
    doc = _read_json_optional(quotes_file(date8))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
        return False
    raw_quotes = doc.get("quotes")
    if not isinstance(raw_quotes, dict) or not raw_quotes:
        return False
    loaded = 0
    for raw_code, row in raw_quotes.items():
        ts_code = _cli.to_ts_code(str(raw_code or ""))
        if not ts_code:
            continue
        unpacked = _unpack_quote_row(ts_code, row)
        if unpacked is None:
            continue
        rec, grp = unpacked
        hub._quotes[ts_code] = rec
        hub._code_group[ts_code] = grp
        loaded += 1
    if loaded == 0:
        return False
    hub._asof = str(doc.get("asof") or "") or None
    hub._source_tag = "live_quotes:disk"
    fc = doc.get("frozen_close")
    if isinstance(fc, dict):
        for name, flag in fc.items():
            if name in hub._groups:
                hub._groups[name].frozen_close = bool(flag)
    elif isinstance(fc, bool) and fc:
        for name in ("ashares", "etfs", "indices"):
            hub._groups[name].frozen_close = True
    return True


def load_ring_disk_locked(hub: Any, date8: str) -> None:
    doc = _read_json_optional(ring_file(date8))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
        return
    groups_doc = doc.get("groups")
    if not isinstance(groups_doc, dict):
        return
    for grp_name, frames in groups_doc.items():
        if grp_name not in hub._rings or not isinstance(frames, list):
            continue
        ring = hub._rings[grp_name]
        ring.clear()
        for item in frames[-ring.maxlen:]:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            t_val, raw_map = _to_float(item[0]), item[1]
            if t_val is None or not isinstance(raw_map, dict):
                continue
            clean_map = {str(k): fv for k, v in raw_map.items() if (fv := _to_float(v)) is not None and fv > 0}
            if clean_map:
                ring.append((t_val, clean_map))


def seed_from_panel_disk_locked(hub: Any, today8: str, tc: Any) -> None:
    seeded = 0
    latest_asof: str | None = None
    intraday_doc = _read_json_optional(paths.PANEL_DIR / "intraday.json")
    if isinstance(intraday_doc, dict):
        meta = intraday_doc.get("meta") if isinstance(intraday_doc.get("meta"), dict) else {}
        if tc.normalize_date8(meta.get("trade_date")) == today8:
            gen_at = str(meta.get("generated_at") or "") or None
            for row in (intraday_doc.get("market_quotes") or []):
                if not isinstance(row, dict):
                    continue
                ts_code = _cli.to_ts_code(str(row.get("code") or ""))
                price = _to_float(row.get("price"))
                if not ts_code or price is None or price <= 0:
                    continue
                chg = _to_float(row.get("change_pct"))
                pre = round(price / (1.0 + chg / 100.0), 4) if chg is not None and (1.0 + chg / 100.0) != 0 else None
                qt_raw = str(row.get("quote_time") or "")
                qt = qt_raw[11:19] if len(qt_raw) >= 19 else (qt_raw if len(qt_raw) == 8 else (gen_at[11:19] if gen_at and len(gen_at) >= 19 else None))
                hub._quotes[ts_code] = {
                    "code": ts_code, "price": round(price, 4), "pre_close": pre,
                    "pct": round(chg, 2) if chg is not None else None,
                    "change_pct": round(chg, 4) if chg is not None else None,
                    "pct_5m": None, "pct_5m_source": None, "open": None, "high": None, "low": None,
                    "volume": _to_float(row.get("volume")), "amount": _to_float(row.get("amount")),
                    "quote_time": qt, "asof": gen_at or qt_raw or None, "source": "seed:intraday",
                }
                hub._code_group[ts_code] = "indices" if ts_code in CORE_INDICES_TS else "adhoc"
                seeded += 1
                if gen_at and (latest_asof is None or gen_at > latest_asof):
                    latest_asof = gen_at

    wq_doc = _read_json_optional(paths.PANEL_DIR / "watchlist_quotes.json")
    if isinstance(wq_doc, dict) and tc.normalize_date8(wq_doc.get("asof")) == today8:
        wq_asof = str(wq_doc.get("asof") or "") or None
        for raw_code, row in (wq_doc.get("quotes") or {}).items():
            if not isinstance(row, dict):
                continue
            ts_code = _cli.to_ts_code(str(raw_code or ""))
            price = _to_float(row.get("price"))
            if not ts_code or price is None or price <= 0:
                continue
            pre, chg = _to_float(row.get("pre_close")), _to_float(row.get("change_pct"))
            if pre is None and chg is not None and (1.0 + chg / 100.0) != 0:
                pre = round(price / (1.0 + chg / 100.0), 4)
            if chg is None and pre is not None and pre > 0:
                chg = (price - pre) / pre * 100.0
            qt = row.get("quote_time")
            if not isinstance(qt, str) or len(qt) < 5:
                qt = wq_asof[11:19] if wq_asof and len(wq_asof) >= 19 else None
            hub._quotes[ts_code] = {
                "code": ts_code, "price": round(price, 4),
                "pre_close": round(pre, 4) if pre is not None else None,
                "pct": round(chg, 2) if chg is not None else None,
                "change_pct": round(chg, 4) if chg is not None else None,
                "pct_5m": None, "pct_5m_source": None,
                "open": _to_float(row.get("open")), "high": _to_float(row.get("high")),
                "low": _to_float(row.get("low")), "volume": _to_float(row.get("volume")),
                "amount": _to_float(row.get("amount")), "quote_time": qt,
                "asof": wq_asof, "source": "seed:watchlist_quotes",
            }
            if ts_code not in hub._code_group:
                hub._code_group[ts_code] = "etfs" if _is_etf_ts(ts_code) else "ashares"
            seeded += 1
            if wq_asof and (latest_asof is None or wq_asof > latest_asof):
                latest_asof = wq_asof

    if seeded > 0:
        hub._asof = latest_asof
        hub._source_tag = "live_quotes:seed"


def persist_disk_if_due(hub: Any, cur: _dt.datetime, tc: Any, *, force_quotes: bool = False) -> None:
    ctx = _cli.get_context()
    if ctx is None:
        return
    today8, stamp, phase = cur.strftime("%Y%m%d"), cur.strftime("%Y-%m-%d %H:%M:%S"), tc.market_phase(cur)
    with hub._disk_lock:
        now_mono = time.monotonic()
        quotes_payload = ring_payload = None
        with hub._lock:
            if hub._trade_date != today8 or not hub._quotes:
                return
            if force_quotes or (now_mono - hub._last_disk_save_mono) >= DISK_SAVE_INTERVAL_S:
                hub._last_disk_save_mono = now_mono
                packed = {code: _pack_quote_row(rec, hub._code_group.get(code, "ashares")) for code, rec in hub._quotes.items()}
                counts: dict[str, int] = {}
                for grp in hub._code_group.values():
                    counts[grp] = counts.get(grp, 0) + 1
                quotes_payload = {
                    "version": DISK_SCHEMA_VERSION, "trade_date": today8,
                    "asof": hub._asof or stamp, "phase": phase,
                    "frozen_close": {k: hub._groups[k].frozen_close for k in ("ashares", "etfs", "indices")},
                    "groups": counts, "quotes": packed,
                }
            if force_quotes or (now_mono - hub._last_ring_save_mono) >= RING_SAVE_INTERVAL_S:
                if any(bool(r) for r in hub._rings.values()):
                    hub._last_ring_save_mono = now_mono
                    ring_payload = {
                        "version": DISK_SCHEMA_VERSION, "trade_date": today8, "saved_at": stamp,
                        "groups": {
                            name: [[t, dict(fmap)] for t, fmap in list(ring)[-RING_DISK_FRAMES:]]
                            for name, ring in hub._rings.items() if ring
                        },
                    }
        if quotes_payload is not None:
            try:
                ctx.cache_write(f"live_quotes_{today8}", quotes_payload)
                with hub._lock:
                    hub._last_disk_save_at = stamp
            except Exception as exc:  # noqa: BLE001
                logger.warning("live_quotes 落盘失败: %s", exc)
        if ring_payload is not None:
            try:
                ctx.cache_write(f"live_ring_{today8}", ring_payload)
                with hub._lock:
                    hub._last_ring_save_at = stamp
            except Exception as exc:  # noqa: BLE001
                logger.warning("live_ring 落盘失败: %s", exc)


def read_disk_for_date(date8: str, phase: str, codes: Iterable[str] | None, include_etf: bool) -> dict[str, Any]:
    doc = _read_json_optional(quotes_file(date8))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
        return {"trade_date": None, "asof": None, "phase": phase, "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {}}
    raw_quotes = doc.get("quotes") if isinstance(doc.get("quotes"), dict) else {}
    want = {ts for ts in (_cli.to_ts_code(str(c or "")) for c in codes) if ts} if codes is not None else None
    out_q: dict[str, dict[str, Any]] = {}
    for raw_code, row in raw_quotes.items():
        ts_code = _cli.to_ts_code(str(raw_code or ""))
        if not ts_code or (want is not None and ts_code not in want):
            continue
        unpacked = _unpack_quote_row(ts_code, row)
        if unpacked is None:
            continue
        rec, grp = unpacked
        if want is None and not include_etf and grp == "etfs":
            continue
        out_q[ts_code] = rec
    fc_raw = doc.get("frozen_close")
    frozen = bool(all(fc_raw.values())) if isinstance(fc_raw, dict) and fc_raw else bool(fc_raw)
    return {"trade_date": date8, "asof": doc.get("asof"), "phase": phase, "frozen_close": frozen, "source": "live_quotes:disk", "count": len(out_q), "quotes": out_q}


def build_hub_status(hub: Any, cur: _dt.datetime, tc: Any, now_mono: float) -> dict[str, Any]:
    with hub._lock:
        counts = {"total": len(hub._quotes), "ashares": 0, "etfs": 0, "indices": 0, "adhoc": 0}
        for grp in hub._code_group.values():
            counts[grp] = counts.get(grp, 0) + 1
        groups_info = {
            name: {
                "sweeps": st.sweep_count, "errors": st.error_count, "last_ok_at": st.last_ok_at,
                "last_ok_age_s": round(max(0.0, now_mono - st.last_ok_mono), 1) if st.last_ok_mono > 0 else None,
                "last_error": st.last_error, "inflight": st.inflight,
                "frozen_close": st.frozen_close, "min_interval_s": st.min_interval_s,
            }
            for name, st in hub._groups.items()
        }
        frozen_map = {k: hub._groups[k].frozen_close for k in ("ashares", "etfs", "indices")}
        td = hub._trade_date
        qpath = quotes_file(td) if td else None
        return {
            "running": bool(hub._started and hub._thread is not None and hub._thread.is_alive()),
            "trade_date": td, "asof": hub._asof, "source": hub._source_tag,
            "phase": tc.market_phase(cur), "in_continuous_session": tc.in_continuous_session(cur),
            "frozen_close": frozen_map, "all_frozen": all(frozen_map.values()),
            "counts": counts, "ring_depth": {k: len(v) for k, v in hub._rings.items()},
            "groups": groups_info,
            "disk": {
                "dir": str(_cache_dir()), "quotes_file": str(qpath) if qpath else None,
                "quotes_exists": bool(qpath and qpath.is_file()),
                "last_save_at": hub._last_disk_save_at, "last_ring_save_at": hub._last_ring_save_at,
            },
        }
