# -*- coding: utf-8 -*-
"""LiveQuoteHub 底层 RPC 拉取辅助（全A / ETF 池 / 指数 / 分批快照，quotes_tdx）。"""
from __future__ import annotations

from typing import Any, Sequence

from app.core import paths
from app.plugins.quotes_tdx import client as _cli
from app.plugins.quotes_tdx.live_helpers import (
    CATEGORY_MAX_PAGES, CATEGORY_PAGE_SIZE, CORE_INDICES, SNAP_BATCH_SIZE,
    _extract_records, _is_etf_ts, _parse_eltdx_record, _read_json_optional,
)


def _collect(recs: Sequence[Any], out: list[Any], seen: set[str], asof_str: str, phase: str, source: str) -> None:
    for rec in recs:
        if (parsed := _parse_eltdx_record(rec, asof_str=asof_str, phase=phase, source=source)) and parsed[0] not in seen:
            seen.add(parsed[0])
            out.append(parsed)


def fetch_ashares(asof_str: str, phase: str) -> list[tuple[str, dict[str, Any], float | None]]:
    out, seen, start = [], set(), 0
    for _ in range(CATEGORY_MAX_PAGES):
        recs = _extract_records(_cli.call("quotes.list_by_category", "沪深A股", sort_by="代码", start=start, count=CATEGORY_PAGE_SIZE, ascending=True))
        if not recs:
            break
        _collect(recs, out, seen, asof_str, phase, "eltdx:live_hub")
        start += len(recs)
        if len(recs) < CATEGORY_PAGE_SIZE:
            break
    return out


def build_etf_universe(hub: Any, today8: str) -> list[str]:
    with hub._lock:
        if hub._etf_universe_date == today8 and hub._etf_universe:
            return list(hub._etf_universe)
    glbs, seen = [], set()

    def _add(raw_code: Any, req_prefix: bool) -> None:
        if (g := _cli.normalize(str(raw_code or ""))) and g not in seen:
            if (ts := _cli.to_ts_code(g)) and (not req_prefix or _is_etf_ts(ts)):
                seen.add(g)
                glbs.append(g)

    for fname, key, req in (("etf_snapshot_latest.json", "rows", False), ("watchlist.json", "items", True), ("real_positions.json", "positions", True)):
        if isinstance(doc := _read_json_optional(paths.PANEL_DIR / fname), dict):
            for row in (doc.get(key) or ()):
                if isinstance(row, dict) and row.get("code"):
                    _add(row["code"], req)
    if not glbs:
        for mkt in ("sh", "sz"):
            for row in (_cli.call("codes.etfs", mkt) or ()):
                _add(getattr(row, "full_code", None) or (f"{mkt}{getattr(row, 'code', '')}" if getattr(row, "code", None) else row), True)
    with hub._lock:
        hub._etf_universe_date, hub._etf_universe = today8, list(glbs)
    return glbs


def fetch_snapshots_batched(glbs: Sequence[str], *, asof_str: str, phase: str, source: str) -> list[tuple[str, dict[str, Any], float | None]]:
    out, seen = [], set()
    for i in range(0, len(glbs), SNAP_BATCH_SIZE):
        if batch := list(glbs[i:i + SNAP_BATCH_SIZE]):
            _collect(_extract_records(_cli.call("quotes.get_snapshots", batch, on_missing="skip")), out, seen, asof_str, phase, source)
    return out


def fetch_etfs(hub: Any, today8: str, asof_str: str, phase: str) -> list[tuple[str, dict[str, Any], float | None]]:
    return fetch_snapshots_batched(glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub") if (glbs := build_etf_universe(hub, today8)) else []


def fetch_indices(asof_str: str, phase: str) -> list[tuple[str, dict[str, Any], float | None]]:
    return fetch_snapshots_batched(CORE_INDICES, asof_str=asof_str, phase=phase, source="eltdx:live_hub")
