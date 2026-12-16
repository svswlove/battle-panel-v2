# -*- coding: utf-8 -*-
"""双层零等待全域外盘搜索引擎（Tier 0 种子 + Tier 1 17k 目录，quotes_tdx）。"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

from app.core import paths as _paths_mod
from app.plugins.quotes_tdx import client as _cli
from app.plugins.quotes_tdx.ex_parse import _attr
from app.plugins.quotes_tdx.ex_specs import (
    CATALOG_MARKETS, DEFAULT_INTL_MARKET, GLOBAL_INDEX_SPECS, HK_GEM_MARKET,
    HK_INDEX_MARKET, HK_MAIN_MARKET, HK_STOCK_MARKETS, US_STOCK_MARKET,
    _EMPTY_FROZENSET, _EX_PAIR_TO_CANONICAL, _SEED_ALIAS_SETS, _SEED_ALIASES,
    _SEED_BY_CODE, _SEED_LIST, _SEED_ORDER, _US_TICKER_RE,
    _clean_name, _clean_text, _kind_for_market, _make_search_blob, resolve_global_index_base,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.ex_catalog")

DEFAULT_EX_CATALOG_TIMEOUT_S, EX_CATALOG_TTL_S, _CATALOG_FETCH_PAGE = 10.0, 24 * 3600.0, 20000
_CATALOG_LOCK, _CATALOG_WARM_LOCK = threading.Lock(), threading.Lock()
_DEFAULT_OUT_DIR: Path = _paths_mod.OUT_DIR
_CATALOG_CACHE_PATH: Optional[Path] = None

_CATALOG_LIST: List[List[Any]] = []
_CATALOG_BY_CODE: Dict[str, List[Any]] = {}
_CATALOG_INDEX_SPECS: Dict[str, Dict[str, Any]] = {}
_CATALOG_EXTRA_ALIASES: Dict[str, Tuple[str, ...]] = {}
_CATALOG_LOADED_AT: float = 0.0
_CATALOG_SOURCE: Any = None
_CATALOG_BG_INFLIGHT: bool = False

_DERIV_KEYWORDS = (
    "做多", "做空", "2倍", "3倍", "1.5倍", "两倍", "三倍", "反向",
    "杠杆", "短仓", "2x", "3x", "ultra", "direxion", "graniteshares", "proshares",
)
_DERIV_QUERY_HINTS = ("etf", "做多", "做空", "倍", "2x", "3x", "杠杆", "反向", "短仓")


def _cache_ns(client_factory: Optional[Callable[[float], Any]]) -> Any:
    if client_factory is None:
        return "live"
    try:
        hash(client_factory)
        return ("factory", client_factory)
    except TypeError:
        return ("factory_id", id(client_factory))


def _lookup_catalog_name(canonical: str) -> Optional[str]:
    with _CATALOG_LOCK:
        hit = _CATALOG_BY_CODE.get(canonical)
        return str(hit[1]) if (hit is not None and hit[1]) else None


def _lookup_catalog_index_spec(decoded: str) -> Optional[Dict[str, Any]]:
    with _CATALOG_LOCK:
        return _CATALOG_INDEX_SPECS.get(decoded)


def resolve_global_index(code: str) -> Optional[Dict[str, Any]]:
    return resolve_global_index_base(code, name_lookup=_lookup_catalog_name, catalog_index_lookup=_lookup_catalog_index_spec)


def reset_catalog_cache() -> None:
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    with _CATALOG_LOCK:
        _CATALOG_LIST.clear()
        _CATALOG_BY_CODE.clear()
        _CATALOG_INDEX_SPECS.clear()
        _CATALOG_EXTRA_ALIASES.clear()
        _CATALOG_LOADED_AT, _CATALOG_SOURCE = 0.0, None


def _catalog_cache_path() -> Path:
    return Path(_CATALOG_CACHE_PATH) if _CATALOG_CACHE_PATH is not None else _paths_mod.plugin_cache_path("quotes_tdx", "global_ex_catalog_v1")


def _canonicalize_catalog_item(market: int, raw_code: Any, raw_name: Any) -> Optional[Tuple[List[Any], Tuple[str, ...]]]:
    mkt, ex_code, cat_name = int(market), _clean_text(raw_code).upper(), _clean_name(raw_name)
    if not ex_code:
        return None
    if mkt == US_STOCK_MARKET:
        if ex_code[-1] in "._-" or ".." in ex_code or not _US_TICKER_RE.match(ex_code) or not any("A" <= ch <= "Z" for ch in ex_code):
            return None
        canonical = f"{ex_code}.US"
    elif mkt in HK_STOCK_MARKETS:
        if not (len(ex_code) == 5 and ex_code.isdigit() and int(ex_code) > 0):
            return None
        mkt, canonical = (HK_GEM_MARKET if ex_code.startswith("08") else HK_MAIN_MARKET), f"{ex_code}.HK"
    elif mkt in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET):
        canonical = _EX_PAIR_TO_CANONICAL.get((mkt, ex_code), ex_code)
    else:
        return None

    extra_als: List[str] = []
    if canonical in GLOBAL_INDEX_SPECS:
        sp = GLOBAL_INDEX_SPECS[canonical]
        display_name, ex_out, mkt = str(sp["name"]), str(sp["ex_code"]), int(sp["market"])
        if cat_name and cat_name.lower() != display_name.lower():
            extra_als.append(cat_name.lower())
        if ex_code.lower() != ex_out.lower():
            extra_als.append(ex_code.lower())
    else:
        seed_row = _SEED_BY_CODE.get(canonical)
        display_name, ex_out = (cat_name or (str(seed_row[1]) if seed_row else ex_code)), ex_code
        if seed_row is not None and seed_row[1] and str(seed_row[1]).lower() != display_name.lower():
            extra_als.append(str(seed_row[1]).lower())
    merged_als = tuple(dict.fromkeys([*_SEED_ALIASES.get(canonical, ()), *extra_als]))
    return ([canonical, display_name, mkt, ex_out, _make_search_blob(canonical, display_name, mkt, ex_out, merged_als)], merged_als)


def _install_catalog(
    rows: Sequence[List[Any]], extra_aliases: Dict[str, Tuple[str, ...]], source_tag: Any, *, already_merged: bool = False,
) -> int:
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    if already_merged:
        ordered, by_code = list(rows), {r[0]: r for r in rows}
    else:
        by_code: Dict[str, List[Any]] = {}
        ordered: List[List[Any]] = []
        for row in (*rows, *_SEED_LIST):
            if (cd := str(row[0])) not in by_code:
                by_code[cd] = row
                ordered.append(row)
    idx_specs = {
        str(r[0]).upper(): {"code": str(r[0]), "market": int(r[2]), "ex_code": str(r[3]), "name": str(r[1])}
        for r in ordered if r[2] in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET) and str(r[0]).upper() not in GLOBAL_INDEX_SPECS
    }
    with _CATALOG_LOCK:
        _CATALOG_LIST[:] = ordered
        for store, data in (
            (_CATALOG_BY_CODE, by_code),
            (_CATALOG_INDEX_SPECS, idx_specs),
            (_CATALOG_EXTRA_ALIASES, extra_aliases),
        ):
            store.clear()
            store.update(data)
        _CATALOG_LOADED_AT, _CATALOG_SOURCE = time.monotonic(), source_tag
    return len(ordered)


def _load_catalog_from_disk(cache_path: Path, source_tag: Any) -> Optional[int]:
    try:
        doc = json.loads(cache_path.read_bytes().replace(b"\x00", b"")) if cache_path.is_file() else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Read global ex catalog cache failed (%s): %s", cache_path, exc)
        return None
    if not isinstance(doc, dict):
        return None
    try:
        updated_at = float(doc.get("updated_at") or 0.0)
    except (TypeError, ValueError):
        return None
    raw_items = doc.get("items")
    if updated_at <= 0.0 or (time.time() - updated_at) >= EX_CATALOG_TTL_S or not isinstance(raw_items, list) or not raw_items:
        return None

    extra_aliases: Dict[str, Tuple[str, ...]] = {}
    if isinstance(raw_items[0], list) and len(raw_items[0]) == 5:
        by_seed = {r[0]: r[1] for r in raw_items if r[0] in _SEED_BY_CODE}
        for scd, seed_row in _SEED_BY_CODE.items():
            base_als = _SEED_ALIASES.get(scd, ())
            cur_nm, seed_nm = str(by_seed.get(scd, "")).lower(), str(seed_row[1]).lower()
            extra_aliases[scd] = tuple(dict.fromkeys([*base_als, seed_nm])) if (cur_nm and seed_nm and seed_nm != cur_nm) else base_als
        return _install_catalog(raw_items, extra_aliases, source_tag, already_merged=(len(by_seed) == len(_SEED_BY_CODE)))

    parsed_rows: List[List[Any]] = []
    for it in raw_items:
        if isinstance(it, (list, tuple)) and len(it) >= 4:
            mkt, ex_cd, nm = int(it[2]), it[3], it[1]
        elif isinstance(it, dict):
            mkt, ex_cd = int(it.get("market") or US_STOCK_MARKET), it.get("ex_code") or str(it.get("code") or "").split(".")[0]
            nm = it.get("name") or ex_cd
        else:
            continue
        if (res := _canonicalize_catalog_item(mkt, ex_cd, nm)) is not None:
            row, als = res
            parsed_rows.append(row)
            if als and als != _SEED_ALIASES.get(row[0], ()):
                extra_aliases[row[0]] = als
    return _install_catalog(parsed_rows, extra_aliases, source_tag) if parsed_rows else None


def _save_catalog_to_disk(rows: Sequence[List[Any]]) -> None:
    if (ctx := _cli.get_context()) is None:
        return
    try:
        ctx.cache_write("global_ex_catalog_v1", {"version": 1, "updated_at": round(time.time(), 3), "count": len(rows), "items": list(rows)})
    except Exception as exc:  # noqa: BLE001
        logger.debug("Write global ex catalog cache failed: %s", exc)


def _fetch_catalog_from_client(factory: Callable[[float], Any], timeout: float) -> Optional[Tuple[List[List[Any]], Dict[str, Tuple[str, ...]]]]:
    by_code: Dict[str, List[Any]] = {}
    ordered: List[List[Any]] = []
    extra_aliases: Dict[str, Tuple[str, ...]] = {}
    page_sz = max(1, int(_CATALOG_FETCH_PAGE))
    try:
        with factory(float(timeout)) as client:
            for mkt in CATALOG_MARKETS:
                offset = 0
                while True:
                    try:
                        batch = list(client.instruments(int(mkt), start=offset, count=page_sz) or ())
                    except TypeError:
                        try:
                            batch = list(client.instruments(int(mkt)) or ())
                        except Exception:  # noqa: BLE001
                            batch = []
                        offset = -1
                    except Exception:  # noqa: BLE001
                        break
                    if not batch:
                        break
                    for item in batch:
                        im = _attr(item, "market")
                        if (res := _canonicalize_catalog_item(int(im) if im is not None else int(mkt), _attr(item, "code"), _attr(item, "name"))) is None:
                            continue
                        row, als = res
                        cd = row[0]
                        if cd not in by_code:
                            by_code[cd] = row
                            ordered.append(row)
                            if als and als != _SEED_ALIASES.get(cd, ()):
                                extra_aliases[cd] = als
                        elif als:
                            prev_als = extra_aliases.get(cd) or _SEED_ALIASES.get(cd, ())
                            if (merged := tuple(dict.fromkeys([*prev_als, *als]))) != prev_als:
                                extra_aliases[cd] = merged
                                by_code[cd][4] = _make_search_blob(by_code[cd][0], by_code[cd][1], int(by_code[cd][2]), by_code[cd][3], merged)
                    if offset < 0 or len(batch) < page_sz:
                        break
                    offset += len(batch)
    except Exception as exc:  # noqa: BLE001
        logger.debug("MacExClient catalog session failed: %s", exc)
        return None
    return (ordered, extra_aliases) if ordered else None


def default_mac_ex_client(timeout: float) -> Any:
    return _cli.import_eltdx().MacExClient(timeout=float(timeout))


def _cached_catalog_len(source_tag: Any, use_disk: bool, cache_path: Path) -> Optional[int]:
    with _CATALOG_LOCK:
        if _CATALOG_LIST and _CATALOG_SOURCE == source_tag and (time.monotonic() - _CATALOG_LOADED_AT) < EX_CATALOG_TTL_S:
            return len(_CATALOG_LIST)
    return _load_catalog_from_disk(cache_path, source_tag) if use_disk else None


def warm_global_catalog(*, blocking: bool = False, client_factory: Optional[Callable[[float], Any]] = None) -> int:
    global _CATALOG_BG_INFLIGHT
    ns = _cache_ns(client_factory)
    use_disk = (client_factory is None) or _CATALOG_CACHE_PATH is not None or _paths_mod.OUT_DIR != _DEFAULT_OUT_DIR
    cache_path = _catalog_cache_path()
    source_tag = (ns, str(cache_path) if use_disk else "mem")
    if (cnt := _cached_catalog_len(source_tag, use_disk, cache_path)):
        return cnt
    factory = client_factory or default_mac_ex_client

    def _sync_warm() -> int:
        with _CATALOG_WARM_LOCK:
            if (cnt2 := _cached_catalog_len(source_tag, use_disk, cache_path)):
                return cnt2
            if not (fetched := _fetch_catalog_from_client(factory, DEFAULT_EX_CATALOG_TIMEOUT_S)):
                with _CATALOG_LOCK:
                    return len(_CATALOG_LIST)
            merged_cnt = _install_catalog(fetched[0], fetched[1], source_tag)
            if use_disk:
                with _CATALOG_LOCK:
                    snap = list(_CATALOG_LIST)
                if snap:
                    _save_catalog_to_disk(snap)
            return merged_cnt

    if blocking:
        return _sync_warm()
    if client_factory is None and os.environ.get("PYTEST_CURRENT_TEST"):
        with _CATALOG_LOCK:
            return len(_CATALOG_LIST)
    with _CATALOG_LOCK:
        cur_len = len(_CATALOG_LIST)
        if _CATALOG_BG_INFLIGHT:
            return cur_len
        _CATALOG_BG_INFLIGHT = True

    def _bg_runner() -> None:
        global _CATALOG_BG_INFLIGHT
        try:
            _sync_warm()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Global ex catalog background warmup failed: %s", exc)
        finally:
            with _CATALOG_LOCK:
                _CATALOG_BG_INFLIGHT = False

    threading.Thread(target=_bg_runner, name="panel-v2-global-ex-catalog-warm", daemon=True).start()
    return cur_len


def _score_search_row(
    row: List[Any], full_q: str, tokens: Sequence[str],
    extra_aliases_map: Dict[str, Tuple[str, ...]], query_wants_deriv: bool,
) -> Tuple[Tuple[Any, ...], bool]:
    code, name, market, ex_code = str(row[0]), str(row[1]), int(row[2]), str(row[3])
    code_low, ex_low, name_low = code.lower(), ex_code.lower(), name.lower()
    ex_comp = ex_low.replace(".", "").replace("-", "")
    aliases = extra_aliases_map.get(code) or _SEED_ALIASES.get(code, ())
    alias_set = frozenset(aliases) if code in extra_aliases_map else _SEED_ALIAS_SETS.get(code, _EMPTY_FROZENSET)
    hk4 = ex_low[1:] if (market in HK_STOCK_MARKETS and len(ex_low) == 5 and ex_low.startswith("0")) else ""
    hk_strip = (ex_low.lstrip("0") or "0") if market in HK_STOCK_MARKETS else ""

    exact = False
    if full_q in (code_low, ex_low) or (market == US_STOCK_MARKET and full_q == f"us:{ex_low}") or (hk4 and full_q in (hk4, f"{hk4}.hk", f"hk:{ex_low}", f"hk:{hk4}")):
        rank_tier, exact = 0, True
    elif full_q == name_low or (ex_comp != ex_low and full_q in (ex_comp, f"{ex_comp}.us")) or (hk_strip and full_q in (hk_strip, f"{hk_strip}.hk")):
        rank_tier, exact = 1, True
    elif full_q in alias_set or (len(tokens) > 1 and all(t in (code_low, ex_low, name_low, hk4, hk_strip) or t in alias_set for t in tokens)):
        rank_tier, exact = 2, True
    elif ex_low.startswith(full_q) or code_low.startswith(full_q) or (hk4 and hk4.startswith(full_q)):
        rank_tier = 3
    elif name_low.startswith(full_q):
        rank_tier = 4
    elif any(a.startswith(full_q) for a in aliases):
        rank_tier = 5
    elif full_q in ex_low or full_q in code_low:
        rank_tier = 6
    else:
        rank_tier = 7 if full_q in name_low else 8
    deriv_penalty = 0 if (rank_tier <= 2 or query_wants_deriv or not any(kw in name_low for kw in _DERIV_KEYWORDS)) else 1
    seed_idx = _SEED_ORDER.get(code)
    return (rank_tier, deriv_penalty, 0 if seed_idx is not None else 1, len(ex_code), len(name), seed_idx if seed_idx is not None else 999999, code), exact


def search_global_symbols(
    q: str, *, limit: int = 12, client_factory: Optional[Callable[[float], Any]] = None,
) -> List[Dict[str, Any]]:
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        return []
    tokens = [tok for tok in _clean_name(unquote(str(q or ""))).lower().split() if tok]
    if lim <= 0 or not tokens:
        return []
    full_q = " ".join(tokens)
    warm_global_catalog(blocking=(client_factory is not None), client_factory=client_factory)
    with _CATALOG_LOCK:
        active_items: Sequence[List[Any]] = list(_CATALOG_LIST) if _CATALOG_LIST else _SEED_LIST
        extra_aliases_map = dict(_CATALOG_EXTRA_ALIASES)
    anchor = max(tokens, key=len)
    rest = [t for t in tokens if t != anchor]
    candidates = [r for r in active_items if anchor in r[4] and all(t in r[4] for t in rest)]
    if not candidates:
        return []
    wants_deriv = any(h in full_q for h in _DERIV_QUERY_HINTS)
    scored = sorted((*_score_search_row(r, full_q, tokens, extra_aliases_map, wants_deriv), r) for r in candidates)
    return [
        {"code": str(r[0]), "name": str(r[1]), "kind": _kind_for_market(int(r[2])), "market": int(r[2]), "ex_code": str(r[3]), "exact": bool(ex)}
        for _, ex, r in scored[:lim]
    ]
