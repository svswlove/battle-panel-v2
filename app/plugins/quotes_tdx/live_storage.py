# -*- coding: utf-8 -*-
"""LiveQuoteHub 磁盘缓存读/写与被动种子加载（经 ctx.cache_write，零裸写，quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt, logging, time
from pathlib import Path
from typing import Any, Iterable

from app.core import paths
from app.plugins.quotes_tdx import client as _cli, live_helpers as LH

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.live_storage")


def _cache_file(prefix: str, date8: str) -> Path:
    p = LH._cache_dir() / f"{prefix}_{date8}.json"
    return p if p.is_file() else (leg if (leg := LH._legacy_cache_dir() / f"{prefix}_{date8}.json").is_file() else p)

quotes_file = lambda date8: _cache_file("live_quotes", date8)  # noqa: E731
ring_file = lambda date8: _cache_file("live_ring", date8)  # noqa: E731

def _iter_unpacked(raw_quotes: dict[str, Any]):
    for raw_code, row in raw_quotes.items():
        if (ts_code := _cli.to_ts_code(str(raw_code or ""))) and (unpacked := LH._unpack_quote_row(ts_code, row)) is not None:
            yield ts_code, unpacked[0], unpacked[1]

def load_disk_locked(hub: Any, date8: str) -> bool:
    doc = LH._read_json_optional(quotes_file(date8))
    raw_quotes = doc.get("quotes") if isinstance(doc, dict) and str(doc.get("trade_date") or "") == date8 else None
    if not isinstance(raw_quotes, dict) or not raw_quotes:
        return False
    loaded = 0
    for ts_code, rec, grp in _iter_unpacked(raw_quotes):
        hub._quotes[ts_code], hub._code_group[ts_code] = rec, grp
        loaded += 1
    if not loaded:
        return False
    hub._asof, hub._source_tag = str(doc.get("asof") or "") or None, "live_quotes:disk"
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
    doc = LH._read_json_optional(ring_file(date8))
    groups_doc = doc.get("groups") if isinstance(doc, dict) and str(doc.get("trade_date") or "") == date8 else None
    if not isinstance(groups_doc, dict):
        return
    for grp_name, frames in groups_doc.items():
        if grp_name not in hub._rings or not isinstance(frames, list):
            continue
        ring = hub._rings[grp_name]
        ring.clear()
        for item in frames[-ring.maxlen:]:
            if isinstance(item, (list, tuple)) and len(item) == 2 and (t_val := LH._to_float(item[0])) is not None and isinstance(item[1], dict):
                if clean := {str(k): fv for k, v in item[1].items() if (fv := LH._to_float(v)) is not None and fv > 0}:
                    ring.append((t_val, clean))

def _seed_rec(ts_code: str, price: float, pre: float | None, chg: float | None, row: dict[str, Any], qt: str | None, asof: str | None, source: str, *, with_ohl: bool) -> dict[str, Any]:
    if pre is None and chg is not None and (1.0 + chg / 100.0) != 0:
        pre = round(price / (1.0 + chg / 100.0), 4)
    if chg is None and pre and pre > 0:
        chg = (price - pre) / pre * 100.0
    return {
        "code": ts_code, "price": round(price, 4), "pre_close": round(pre, 4) if pre is not None else None,
        "pct": round(chg, 2) if chg is not None else None, "change_pct": round(chg, 4) if chg is not None else None,
        "pct_5m": None, "pct_5m_source": None,
        **{k: (LH._to_float(row.get(k)) if with_ohl else None) for k in ("open", "high", "low")},
        "volume": LH._to_float(row.get("volume")), "amount": LH._to_float(row.get("amount")),
        "quote_time": qt, "asof": asof, "source": source,
    }

def seed_from_panel_disk_locked(hub: Any, today8: str, tc: Any) -> None:
    seeded, latest_asof = 0, None
    def _ingest(raw_code: Any, row: Any, pre: float | None, qt: str | None, asof: str | None, src: str, with_ohl: bool, grp_fn: Any, force_grp: bool) -> None:
        nonlocal seeded, latest_asof
        if not isinstance(row, dict) or not (ts := _cli.to_ts_code(str(raw_code or ""))) or not (px := LH._to_float(row.get("price"))) or px <= 0:
            return
        hub._quotes[ts] = _seed_rec(ts, px, pre, LH._to_float(row.get("change_pct")), row, qt, asof, src, with_ohl=with_ohl)
        if force_grp:
            hub._code_group[ts] = grp_fn(ts)
        else:
            hub._code_group.setdefault(ts, grp_fn(ts))
        seeded += 1
        if asof and (latest_asof is None or asof > latest_asof):
            latest_asof = asof
    if isinstance(idoc := LH._read_json_optional(paths.PANEL_DIR / "intraday.json"), dict) and tc.normalize_date8((meta := idoc.get("meta") if isinstance(idoc.get("meta"), dict) else {}).get("trade_date")) == today8:
        gen_at = str(meta.get("generated_at") or "") or None
        for row in (idoc.get("market_quotes") or ()):
            qtr = str(row.get("quote_time") or "") if isinstance(row, dict) else ""
            qt = qtr[11:19] if len(qtr) >= 19 else (qtr if len(qtr) == 8 else (gen_at[11:19] if gen_at and len(gen_at) >= 19 else None))
            _ingest(row.get("code") if isinstance(row, dict) else "", row, None, qt, gen_at or qtr or None, "seed:intraday", False, lambda ts: "indices" if ts in LH.CORE_INDICES_TS else "adhoc", True)
    if isinstance(wdoc := LH._read_json_optional(paths.PANEL_DIR / "watchlist_quotes.json"), dict) and tc.normalize_date8(wdoc.get("asof")) == today8:
        wq_asof = str(wdoc.get("asof") or "") or None
        for raw_code, row in (wdoc.get("quotes") or {}).items():
            qtr = row.get("quote_time") if isinstance(row, dict) else None
            qt = qtr if (isinstance(qtr, str) and len(qtr) >= 5) else (wq_asof[11:19] if wq_asof and len(wq_asof) >= 19 else None)
            _ingest(raw_code, row, LH._to_float(row.get("pre_close")) if isinstance(row, dict) else None, qt, wq_asof, "seed:watchlist_quotes", True, lambda ts: "etfs" if LH._is_etf_ts(ts) else "ashares", False)
    if seeded:
        hub._asof, hub._source_tag = latest_asof, "live_quotes:seed"

def persist_disk_if_due(hub: Any, cur: _dt.datetime, tc: Any, *, force_quotes: bool = False) -> None:
    if (ctx := _cli.get_context()) is None:
        return
    today8, stamp, phase = cur.strftime("%Y%m%d"), cur.strftime("%Y-%m-%d %H:%M:%S"), tc.market_phase(cur)
    with hub._disk_lock:
        now_mono, quotes_payload, ring_payload = time.monotonic(), None, None
        with hub._lock:
            if hub._trade_date != today8 or not hub._quotes:
                return
            if force_quotes or (now_mono - hub._last_disk_save_mono) >= LH.DISK_SAVE_INTERVAL_S:
                hub._last_disk_save_mono = now_mono
                counts: dict[str, int] = {}
                for grp in hub._code_group.values():
                    counts[grp] = counts.get(grp, 0) + 1
                quotes_payload = {"version": LH.DISK_SCHEMA_VERSION, "trade_date": today8, "asof": hub._asof or stamp, "phase": phase, "frozen_close": {k: hub._groups[k].frozen_close for k in ("ashares", "etfs", "indices")}, "groups": counts, "quotes": {c: LH._pack_quote_row(r, hub._code_group.get(c, "ashares")) for c, r in hub._quotes.items()}}
            if (force_quotes or (now_mono - hub._last_ring_save_mono) >= LH.RING_SAVE_INTERVAL_S) and any(hub._rings.values()):
                hub._last_ring_save_mono = now_mono
                ring_payload = {"version": LH.DISK_SCHEMA_VERSION, "trade_date": today8, "saved_at": stamp, "groups": {n: [[t, dict(m)] for t, m in list(r)[-LH.RING_DISK_FRAMES:]] for n, r in hub._rings.items() if r}}
        for key, payload, attr in ((f"live_quotes_{today8}", quotes_payload, "_last_disk_save_at"), (f"live_ring_{today8}", ring_payload, "_last_ring_save_at")):
            if payload is not None:
                try:
                    ctx.cache_write(key, payload)
                    with hub._lock:
                        setattr(hub, attr, stamp)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("%s 落盘失败: %s", key, exc)

def read_disk_for_date(date8: str, phase: str, codes: Iterable[str] | None, include_etf: bool) -> dict[str, Any]:
    doc = LH._read_json_optional(quotes_file(date8))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
        return {"trade_date": None, "asof": None, "phase": phase, "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {}}
    raw_quotes = doc.get("quotes") if isinstance(doc.get("quotes"), dict) else {}
    want = {ts for ts in (_cli.to_ts_code(str(c or "")) for c in codes) if ts} if codes is not None else None
    out_q = {ts: rec for ts, rec, grp in _iter_unpacked(raw_quotes) if (want is None and (include_etf or grp != "etfs")) or (want is not None and ts in want)}
    fc_raw = doc.get("frozen_close")
    frozen = bool(all(fc_raw.values())) if isinstance(fc_raw, dict) and fc_raw else bool(fc_raw)
    return {"trade_date": date8, "asof": doc.get("asof"), "phase": phase, "frozen_close": frozen, "source": "live_quotes:disk", "count": len(out_q), "quotes": out_q}

def build_hub_status(hub: Any, cur: _dt.datetime, tc: Any, now_mono: float) -> dict[str, Any]:
    with hub._lock:
        counts = {"total": len(hub._quotes), "ashares": 0, "etfs": 0, "indices": 0, "adhoc": 0}
        for grp in hub._code_group.values():
            counts[grp] = counts.get(grp, 0) + 1
        groups_info = {
            n: {
                "sweeps": st.sweep_count, "errors": st.error_count, "last_ok_at": st.last_ok_at,
                "last_ok_age_s": round(max(0.0, now_mono - st.last_ok_mono), 1) if st.last_ok_mono > 0 else None,
                "last_error": st.last_error, "inflight": st.inflight, "frozen_close": st.frozen_close, "min_interval_s": st.min_interval_s,
            }
            for n, st in hub._groups.items()
        }
        frozen_map = {k: hub._groups[k].frozen_close for k in ("ashares", "etfs", "indices")}
        qpath = quotes_file(hub._trade_date) if hub._trade_date else None
        return {
            "running": bool(hub._started and hub._thread is not None and hub._thread.is_alive()),
            "trade_date": hub._trade_date, "asof": hub._asof, "source": hub._source_tag,
            "phase": tc.market_phase(cur), "in_continuous_session": tc.in_continuous_session(cur),
            "frozen_close": frozen_map, "all_frozen": all(frozen_map.values()),
            "counts": counts, "ring_depth": {k: len(v) for k, v in hub._rings.items()}, "groups": groups_info,
            "disk": {"dir": str(LH._cache_dir()), "quotes_file": str(qpath) if qpath else None, "quotes_exists": bool(qpath and qpath.is_file()), "last_save_at": hub._last_disk_save_at, "last_ring_save_at": hub._last_ring_save_at},
        }
