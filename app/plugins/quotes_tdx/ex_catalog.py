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
from app.plugins.quotes_tdx.ex_specs import (
    CATALOG_MARKETS,
    DEFAULT_INTL_MARKET,
    GLOBAL_INDEX_SPECS,
    HK_GEM_MARKET,
    HK_INDEX_MARKET,
    HK_MAIN_MARKET,
    HK_STOCK_MARKETS,
    US_STOCK_MARKET,
    _EMPTY_FROZENSET,
    _EX_PAIR_TO_CANONICAL,
    _SEED_ALIAS_SETS,
    _SEED_ALIASES,
    _SEED_BY_CODE,
    _SEED_LIST,
    _SEED_ORDER,
    _US_TICKER_RE,
    _clean_name,
    _clean_text,
    _kind_for_market,
    _make_search_blob,
    resolve_global_index_base,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.ex_catalog")

DEFAULT_EX_CATALOG_TIMEOUT_S = 10.0
EX_CATALOG_TTL_S = 24 * 3600.0
_CATALOG_FETCH_PAGE = 20000

_CATALOG_LOCK = threading.Lock()
_CATALOG_WARM_LOCK = threading.Lock()
_DEFAULT_OUT_DIR: Path = _paths_mod.OUT_DIR
_CATALOG_CACHE_PATH: Optional[Path] = None

_CATALOG_LIST: List[List[Any]] = []
_CATALOG_BY_CODE: Dict[str, List[Any]] = {}
_CATALOG_INDEX_SPECS: Dict[str, Dict[str, Any]] = {}
_CATALOG_EXTRA_ALIASES: Dict[str, Tuple[str, ...]] = {}
_CATALOG_LOADED_AT: float = 0.0
_CATALOG_SOURCE: Any = None
_CATALOG_BG_INFLIGHT: bool = False

_DERIV_KEYWORDS: Tuple[str, ...] = (
    "做多", "做空", "2倍", "3倍", "1.5倍", "两倍", "三倍", "反向",
    "杠杆", "短仓", "2x", "3x", "ultra", "direxion", "graniteshares", "proshares",
)
_DERIV_QUERY_HINTS: Tuple[str, ...] = (
    "etf", "做多", "做空", "倍", "2x", "3x", "杠杆", "反向", "短仓",
)


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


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
        if hit is not None and hit[1]:
            return str(hit[1])
    return None


def _lookup_catalog_index_spec(decoded: str) -> Optional[Dict[str, Any]]:
    with _CATALOG_LOCK:
        return _CATALOG_INDEX_SPECS.get(decoded)


def resolve_global_index(code: str) -> Optional[Dict[str, Any]]:
    """外盘指数/期货/美股/港股代码归一（融合 Tier 0 种子与 Tier 1 目录）。"""
    return resolve_global_index_base(
        code,
        name_lookup=_lookup_catalog_name,
        catalog_index_lookup=_lookup_catalog_index_spec,
    )


def reset_catalog_cache() -> None:
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    with _CATALOG_LOCK:
        _CATALOG_LIST.clear()
        _CATALOG_BY_CODE.clear()
        _CATALOG_INDEX_SPECS.clear()
        _CATALOG_EXTRA_ALIASES.clear()
        _CATALOG_LOADED_AT = 0.0
        _CATALOG_SOURCE = None


def _catalog_cache_path() -> Path:
    if _CATALOG_CACHE_PATH is not None:
        return Path(_CATALOG_CACHE_PATH)
    return _paths_mod.plugin_cache_path("quotes_tdx", "global_ex_catalog_v1")


def _is_custom_cache_path() -> bool:
    return (
        _CATALOG_CACHE_PATH is not None
        or _paths_mod.OUT_DIR != _DEFAULT_OUT_DIR
    )


def _canonicalize_catalog_item(
    market: int,
    raw_code: Any,
    raw_name: Any,
) -> Optional[Tuple[List[Any], Tuple[str, ...]]]:
    mkt = int(market)
    ex_code = _clean_text(raw_code).upper()
    cat_name = _clean_name(raw_name)
    if not ex_code:
        return None

    if mkt == US_STOCK_MARKET:
        if (
            ex_code[-1] in "._-"
            or ".." in ex_code
            or not _US_TICKER_RE.match(ex_code)
            or not any("A" <= ch <= "Z" for ch in ex_code)
        ):
            return None
        canonical = f"{ex_code}.US"
    elif mkt in HK_STOCK_MARKETS:
        if not (len(ex_code) == 5 and ex_code.isdigit() and int(ex_code) > 0):
            return None
        mkt = HK_GEM_MARKET if ex_code.startswith("08") else HK_MAIN_MARKET
        canonical = f"{ex_code}.HK"
    elif mkt in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET):
        canonical = _EX_PAIR_TO_CANONICAL.get((mkt, ex_code), ex_code)
    else:
        return None

    extra_als: List[str] = []
    if canonical in GLOBAL_INDEX_SPECS:
        sp = GLOBAL_INDEX_SPECS[canonical]
        display_name = str(sp["name"])
        ex_out = str(sp["ex_code"])
        mkt = int(sp["market"])
        if cat_name and cat_name.lower() != display_name.lower():
            extra_als.append(cat_name.lower())
        if ex_code.lower() != ex_out.lower():
            extra_als.append(ex_code.lower())
    else:
        seed_row = _SEED_BY_CODE.get(canonical)
        display_name = cat_name or (str(seed_row[1]) if seed_row else ex_code)
        ex_out = ex_code
        if seed_row is not None and seed_row[1]:
            seed_nm = str(seed_row[1])
            if seed_nm.lower() != display_name.lower():
                extra_als.append(seed_nm.lower())

    merged_als = tuple(dict.fromkeys([*_SEED_ALIASES.get(canonical, ()), *extra_als]))
    blob = _make_search_blob(canonical, display_name, mkt, ex_out, merged_als)
    return ([canonical, display_name, mkt, ex_out, blob], merged_als)


def _install_catalog(
    rows: Sequence[List[Any]],
    extra_aliases: Dict[str, Tuple[str, ...]],
    source_tag: Any,
    *,
    already_merged: bool = False,
) -> int:
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    if already_merged:
        ordered = list(rows)
        by_code = {r[0]: r for r in ordered}
    else:
        by_code = {}
        ordered = []
        for row in rows:
            cd = str(row[0])
            if cd not in by_code:
                by_code[cd] = row
                ordered.append(row)
        for seed_row in _SEED_LIST:
            cd = str(seed_row[0])
            if cd not in by_code:
                by_code[cd] = seed_row
                ordered.append(seed_row)

    idx_specs: Dict[str, Dict[str, Any]] = {}
    for row in ordered:
        mkt = row[2]
        if mkt in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET):
            cd_up = str(row[0]).upper()
            if cd_up not in GLOBAL_INDEX_SPECS:
                idx_specs[cd_up] = {
                    "code": str(row[0]),
                    "market": int(mkt),
                    "ex_code": str(row[3]),
                    "name": str(row[1]),
                }

    with _CATALOG_LOCK:
        _CATALOG_LIST[:] = ordered
        _CATALOG_BY_CODE.clear()
        _CATALOG_BY_CODE.update(by_code)
        _CATALOG_INDEX_SPECS.clear()
        _CATALOG_INDEX_SPECS.update(idx_specs)
        _CATALOG_EXTRA_ALIASES.clear()
        _CATALOG_EXTRA_ALIASES.update(extra_aliases)
        _CATALOG_LOADED_AT = time.monotonic()
        _CATALOG_SOURCE = source_tag
    return len(ordered)


def _load_catalog_from_disk(cache_path: Path, source_tag: Any) -> Optional[int]:
    try:
        if not cache_path.is_file():
            return None
        raw_bytes = cache_path.read_bytes()
        if b"\x00" in raw_bytes:
            raw_bytes = raw_bytes.replace(b"\x00", b"")
        doc = json.loads(raw_bytes)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Read global ex catalog cache failed (%s): %s", cache_path, exc)
        return None

    if not isinstance(doc, dict):
        return None
    try:
        updated_at = float(doc.get("updated_at") or 0.0)
    except (TypeError, ValueError):
        return None
    if updated_at <= 0.0 or (time.time() - updated_at) >= EX_CATALOG_TTL_S:
        return None

    raw_items = doc.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return None

    first = raw_items[0]
    extra_aliases: Dict[str, Tuple[str, ...]] = {}
    if isinstance(first, list) and len(first) == 5:
        by_seed_check = {r[0]: r[1] for r in raw_items if r[0] in _SEED_BY_CODE}
        for scd, seed_row in _SEED_BY_CODE.items():
            base_als = _SEED_ALIASES.get(scd, ())
            cur_nm = str(by_seed_check.get(scd, "")).lower()
            seed_nm = str(seed_row[1]).lower()
            if cur_nm and seed_nm and seed_nm != cur_nm:
                extra_aliases[scd] = tuple(dict.fromkeys([*base_als, seed_nm]))
            else:
                extra_aliases[scd] = base_als
        has_all_seeds = len(by_seed_check) == len(_SEED_BY_CODE)
        return _install_catalog(raw_items, extra_aliases, source_tag, already_merged=has_all_seeds)

    parsed_rows: List[List[Any]] = []
    for it in raw_items:
        if isinstance(it, (list, tuple)) and len(it) >= 4:
            mkt, ex_cd, nm = int(it[2]), it[3], it[1]
        elif isinstance(it, dict):
            mkt = int(it.get("market") or US_STOCK_MARKET)
            ex_cd = it.get("ex_code") or str(it.get("code") or "").split(".")[0]
            nm = it.get("name") or ex_cd
        else:
            continue
        res = _canonicalize_catalog_item(mkt, ex_cd, nm)
        if res is not None:
            row, als = res
            parsed_rows.append(row)
            if als and als != _SEED_ALIASES.get(row[0], ()):
                extra_aliases[row[0]] = als
    if not parsed_rows:
        return None
    return _install_catalog(parsed_rows, extra_aliases, source_tag)


def _save_catalog_to_disk(rows: Sequence[List[Any]]) -> None:
    """经 ctx.cache_write 原子落盘（零裸写）。"""
    ctx = _cli.get_context()
    if ctx is None:
        return
    try:
        doc = {
            "version": 1,
            "updated_at": round(time.time(), 3),
            "count": len(rows),
            "items": list(rows),
        }
        ctx.cache_write("global_ex_catalog_v1", doc)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Write global ex catalog cache failed: %s", exc)


def _fetch_catalog_from_client(
    factory: Callable[[float], Any],
    timeout: float,
) -> Optional[Tuple[List[List[Any]], Dict[str, Tuple[str, ...]]]]:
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
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("MacExClient instruments(%s) failed: %s", mkt, exc)
                            batch = []
                        offset = -1
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient instruments(%s, start=%s) failed: %s", mkt, offset, exc)
                        break

                    if not batch:
                        break
                    for item in batch:
                        raw_cd = _attr(item, "code")
                        raw_nm = _attr(item, "name")
                        item_mkt = _attr(item, "market")
                        eff_mkt = int(item_mkt) if item_mkt is not None else int(mkt)
                        res = _canonicalize_catalog_item(eff_mkt, raw_cd, raw_nm)
                        if res is None:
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
                            merged = tuple(dict.fromkeys([*prev_als, *als]))
                            if merged != prev_als:
                                extra_aliases[cd] = merged
                                by_code[cd][4] = _make_search_blob(
                                    by_code[cd][0], by_code[cd][1], int(by_code[cd][2]), by_code[cd][3], merged,
                                )

                    if offset < 0 or len(batch) < page_sz:
                        break
                    offset += len(batch)
    except Exception as exc:  # noqa: BLE001
        logger.debug("MacExClient catalog session failed: %s", exc)
        return None

    if not ordered:
        return None
    return ordered, extra_aliases


def default_mac_ex_client(timeout: float) -> Any:
    mod = _cli.import_eltdx()
    return mod.MacExClient(timeout=float(timeout))


def warm_global_catalog(
    *,
    blocking: bool = False,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> int:
    """加载或预热全量 ~17,000 外盘标的目录。"""
    global _CATALOG_BG_INFLIGHT
    ns = _cache_ns(client_factory)
    use_disk = (client_factory is None) or _is_custom_cache_path()
    cache_path = _catalog_cache_path()
    source_tag = (ns, str(cache_path) if use_disk else "mem")

    with _CATALOG_LOCK:
        if (
            _CATALOG_LIST
            and _CATALOG_SOURCE == source_tag
            and (time.monotonic() - _CATALOG_LOADED_AT) < EX_CATALOG_TTL_S
        ):
            return len(_CATALOG_LIST)

    if use_disk:
        disk_cnt = _load_catalog_from_disk(cache_path, source_tag)
        if disk_cnt is not None and disk_cnt > 0:
            return disk_cnt

    factory = client_factory or default_mac_ex_client

    def _sync_warm() -> int:
        with _CATALOG_WARM_LOCK:
            with _CATALOG_LOCK:
                if (
                    _CATALOG_LIST
                    and _CATALOG_SOURCE == source_tag
                    and (time.monotonic() - _CATALOG_LOADED_AT) < EX_CATALOG_TTL_S
                ):
                    return len(_CATALOG_LIST)
            if use_disk:
                disk_cnt2 = _load_catalog_from_disk(cache_path, source_tag)
                if disk_cnt2 is not None and disk_cnt2 > 0:
                    return disk_cnt2
            fetched = _fetch_catalog_from_client(factory, DEFAULT_EX_CATALOG_TIMEOUT_S)
            if not fetched:
                with _CATALOG_LOCK:
                    return len(_CATALOG_LIST)
            rows, extra_als = fetched
            merged_cnt = _install_catalog(rows, extra_als, source_tag)
            if use_disk:
                with _CATALOG_LOCK:
                    snapshot_rows = list(_CATALOG_LIST)
                if snapshot_rows:
                    _save_catalog_to_disk(snapshot_rows)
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

    threading.Thread(
        target=_bg_runner,
        name="panel-v2-global-ex-catalog-warm",
        daemon=True,
    ).start()
    return cur_len


def _score_search_row(
    row: List[Any],
    full_q: str,
    tokens: Sequence[str],
    extra_aliases_map: Dict[str, Tuple[str, ...]],
    query_wants_deriv: bool,
) -> Tuple[Tuple[Any, ...], bool]:
    code, name, market, ex_code = str(row[0]), str(row[1]), int(row[2]), str(row[3])
    code_low, ex_low, name_low = code.lower(), ex_code.lower(), name.lower()
    ex_comp = ex_low.replace(".", "").replace("-", "")

    aliases = extra_aliases_map.get(code) or _SEED_ALIASES.get(code, ())
    alias_set = (
        frozenset(aliases)
        if code in extra_aliases_map
        else _SEED_ALIAS_SETS.get(code, _EMPTY_FROZENSET)
    )

    hk4 = ex_low[1:] if (market in HK_STOCK_MARKETS and len(ex_low) == 5 and ex_low.startswith("0")) else ""
    hk_strip = (ex_low.lstrip("0") or "0") if market in HK_STOCK_MARKETS else ""

    exact = False
    if (
        full_q == code_low
        or full_q == ex_low
        or (market == US_STOCK_MARKET and full_q == f"us:{ex_low}")
        or (hk4 and full_q in (hk4, f"{hk4}.hk", f"hk:{ex_low}", f"hk:{hk4}"))
    ):
        rank_tier, exact = 0, True
    elif (
        full_q == name_low
        or (ex_comp != ex_low and full_q in (ex_comp, f"{ex_comp}.us"))
        or (hk_strip and full_q in (hk_strip, f"{hk_strip}.hk"))
    ):
        rank_tier, exact = 1, True
    elif full_q in alias_set:
        rank_tier, exact = 2, True
    elif len(tokens) > 1 and all(
        t in (code_low, ex_low, name_low, hk4, hk_strip) or t in alias_set
        for t in tokens
    ):
        rank_tier, exact = 2, True
    elif ex_low.startswith(full_q) or code_low.startswith(full_q) or (hk4 and hk4.startswith(full_q)):
        rank_tier = 3
    elif name_low.startswith(full_q):
        rank_tier = 4
    elif any(a.startswith(full_q) for a in aliases):
        rank_tier = 5
    elif full_q in ex_low or full_q in code_low:
        rank_tier = 6
    elif full_q in name_low:
        rank_tier = 7
    else:
        rank_tier = 8

    if rank_tier <= 2 or query_wants_deriv:
        deriv_penalty = 0
    elif any(kw in name_low for kw in _DERIV_KEYWORDS):
        deriv_penalty = 1
    else:
        deriv_penalty = 0

    seed_idx = _SEED_ORDER.get(code)
    is_seed_rank = 0 if seed_idx is not None else 1
    seed_tie = seed_idx if seed_idx is not None else 999999

    return (rank_tier, deriv_penalty, is_seed_rank, len(ex_code), len(name), seed_tie, code), exact


def search_global_symbols(
    q: str,
    *,
    limit: int = 12,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> List[Dict[str, Any]]:
    """双层零等待全域外盘检索（美股 / 美股ETF / 港股 / 外盘与港股指数）。"""
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        return []
    if lim <= 0:
        return []

    q_norm = _clean_name(unquote(str(q or ""))).lower()
    if not q_norm:
        return []
    tokens = [tok for tok in q_norm.split() if tok]
    if not tokens:
        return []
    full_q = " ".join(tokens)

    warm_global_catalog(blocking=(client_factory is not None), client_factory=client_factory)

    with _CATALOG_LOCK:
        active_items: Sequence[List[Any]] = list(_CATALOG_LIST) if _CATALOG_LIST else _SEED_LIST
        extra_aliases_map = dict(_CATALOG_EXTRA_ALIASES)

    anchor = max(tokens, key=len)
    candidates = [row for row in active_items if anchor in row[4]]
    if len(tokens) > 1 and candidates:
        rest = [t for t in tokens if t != anchor]
        if rest:
            candidates = [row for row in candidates if all(t in row[4] for t in rest)]
    if not candidates:
        return []

    query_wants_deriv = any(h in full_q for h in _DERIV_QUERY_HINTS)
    scored: List[Tuple[Tuple[Any, ...], bool, List[Any]]] = []
    for row in candidates:
        skey, is_exact = _score_search_row(row, full_q, tokens, extra_aliases_map, query_wants_deriv)
        scored.append((skey, is_exact, row))

    scored.sort(key=lambda item: item[0])
    out: List[Dict[str, Any]] = []
    for _skey, is_exact, row in scored[:lim]:
        mkt = int(row[2])
        out.append({
            "code": str(row[0]),
            "name": str(row[1]),
            "kind": _kind_for_market(mkt),
            "market": mkt,
            "ex_code": str(row[3]),
            "exact": bool(is_exact),
        })
    return out
