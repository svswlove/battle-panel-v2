# -*- coding: utf-8 -*-
"""dashboard 全局股票/ETF/板块搜索构建器。"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Tuple

from app.core.contract import is_replay as _core_is_replay
from app.shared.codes import suffix_of as _suffix_of
from app.shared.panel_io import name_index as _name_index
from app.shared.plugin_kit import load_sibling_module

_PY_FALLBACK = load_sibling_module(__file__, __package__ or "", "dashboard", "pinyin_fallback")

SEARCH_LIMIT_DEFAULT = 20
SEARCH_LIMIT_MAX = 50


def _is_sim_replay(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    fn = getattr(sim, "is_replay", None) if sim is not None else None
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            pass
    return bool(_core_is_replay())


def _search_global(ctx: Any, keyword: str, limit: int) -> List[Dict[str, Any]]:
    if _is_sim_replay(ctx):
        return []
    try:
        quotes = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        quotes = None
    fn = getattr(quotes, "search_global_symbols", None) if quotes is not None else None
    if not callable(fn):
        return []
    try:
        rows = fn(keyword, limit=limit)
    except TypeError:
        try:
            rows = fn(keyword)
        except Exception:  # noqa: BLE001
            return []
    except Exception:  # noqa: BLE001
        return []
    return list(rows) if isinstance(rows, (list, tuple)) else []


def _base_code_low(code: str) -> str:
    low = code.lower()
    if low.endswith((".sh", ".sz", ".bj", ".us", ".hk")):
        return low.rsplit(".", 1)[0]
    return low


def _etf_index(ctx: Any) -> Dict[str, str]:
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001
        return {}
    etfs = data.get("etfs") if isinstance(data, dict) else None
    return etfs if isinstance(etfs, dict) else {}


def _code_hit(token: str, code6: str, full: str) -> bool:
    if not token:
        return False
    if token.isdigit():
        return len(token) >= 3 and code6.endswith(token)
    return token in full


def _text_hit(token: str, low: str, pf: str, pi: str) -> bool:
    if len(token) < 2 or token.isdigit():
        return False
    return (token in low) or (token in pf) or (token in pi)


def _norm_text(s: Any) -> str:
    txt = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", "", txt).lower()


def _pinyin_map(ctx: Any) -> Dict[str, Dict[str, str]]:
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("pinyin_index")
    except Exception:  # noqa: BLE001
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, dict) else {}


def _is_etf(code6: str, suffix: str) -> bool:
    return (suffix == "SH" and code6[:1] == "5") or (suffix == "SZ" and code6[:1] == "1")


def _is_board(code6: str, suffix: str) -> bool:
    return suffix == "SH" and code6[:3] in ("880", "881", "884", "885")


def _search_sectors(ctx: Any, keyword: str, keyword_lower: str, limit: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        conn = ctx.db_read("amv_board.db")
    except Exception:  # noqa: BLE001
        return out
    py = _pinyin_map(ctx)
    kw_norm = _norm_text(keyword)
    try:
        for level, code, name in conn.execute("SELECT level, code, name FROM sector_meta"):
            if not name:
                continue
            p = py.get(str(name)) or _PY_FALLBACK.pinyin_of(str(name))
            if _code_hit(kw_norm, str(code), str(code).lower()) \
                    or _text_hit(kw_norm, _norm_text(name),
                                 str(p.get("f") or ""), str(p.get("i") or "")):
                out.append({"code": code, "name": name, "level": level, "kind": "板块"})
    except Exception:  # noqa: BLE001
        out = []
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    out.sort(key=lambda x: (0 if (str(x["name"]).lower().startswith(keyword_lower)
                                 or str(x["code"]).lower().startswith(keyword_lower)) else 1,
                            len(str(x["name"]))))
    return out[:limit]


def build_search(ctx: Any, q: Any = "", limit: Any = None) -> Dict[str, Any]:
    keyword = str(q or "").strip().replace("　", " ")
    if not keyword:
        return {"q": "", "stocks": [], "sectors": []}
    keyword_lower = keyword.lower()
    tokens = [_norm_text(t) for t in keyword.split() if t.strip()]
    try:
        limit_n = max(1, min(int(limit or SEARCH_LIMIT_DEFAULT), SEARCH_LIMIT_MAX))
    except (TypeError, ValueError):
        limit_n = SEARCH_LIMIT_DEFAULT

    kw_norm = _norm_text(keyword)
    head = tokens[0] if tokens else kw_norm
    stocks: List[Dict[str, Any]] = []
    seen_codes: set[str] = set()
    names = dict(_etf_index(ctx))
    names.update(_name_index(ctx))
    py = _pinyin_map(ctx)
    for code6, nm in names.items():
        suffix = _suffix_of(str(code6))
        if suffix is None:
            continue
        label = str(nm or "")
        full_code = f"{code6}.{suffix}"
        full = full_code.lower()
        low = _norm_text(label)
        p = py.get(label) or _PY_FALLBACK.pinyin_of(label)
        pf, pi = str(p.get("f") or ""), str(p.get("i") or "")
        if not all(_code_hit(t, str(code6), full) or _text_hit(t, low, pf, pi) for t in tokens):
            continue
        if _is_board(str(code6), suffix):
            kind = "板块"
        elif _is_etf(str(code6), suffix):
            kind = "ETF"
        else:
            kind = "股票"
        seen_codes.add(full_code.upper())
        stocks.append({"code": full_code, "name": label, "kind": kind})

    global_meta: Dict[str, Tuple[int, bool, str]] = {}
    for g_idx, raw in enumerate(_search_global(ctx, keyword, limit_n)):
        if not isinstance(raw, dict):
            continue
        g_code = str(raw.get("code") or "").strip()
        if not g_code:
            continue
        g_key = g_code.upper()
        if g_key in seen_codes:
            continue
        seen_codes.add(g_key)
        g_name = str(raw.get("name") or g_code).strip()
        g_kind = str(raw.get("kind") or "外盘").strip() or "外盘"
        global_meta[g_code] = (
            g_idx,
            bool(raw.get("exact")),
            _norm_text(raw.get("ex_code") or ""),
        )
        stocks.append({"code": g_code, "name": g_name, "kind": g_kind})

    def _rank(x: Dict[str, Any]):
        code = x["code"]
        code_low = code.lower()
        base_low = _base_code_low(code)
        nm2 = x["name"]
        nm2_low = _norm_text(nm2)
        kind_val = x.get("kind") or ""
        g_info = global_meta.get(code)
        if g_info is not None:
            g_idx, g_exact, g_ex = g_info
            hk_exact = (
                kind_val == "港股"
                and kw_norm.isdigit()
                and 4 <= len(kw_norm) <= 5
                and base_low.isdigit()
                and base_low.lstrip("0") == kw_norm.lstrip("0")
            )
            is_exact = (
                g_exact
                or base_low == kw_norm
                or code_low == kw_norm
                or (bool(g_ex) and g_ex == kw_norm)
                or nm2_low == kw_norm
                or hk_exact
            )
            hk_pref = (
                kind_val == "港股"
                and head.isdigit()
                and len(head) >= 3
                and (base_low.startswith(head) or base_low.endswith(head))
            )
            is_direct_pref = (
                base_low.startswith(head)
                or code_low.startswith(head)
                or (bool(g_ex) and g_ex.startswith(head))
                or nm2_low.startswith(head)
                or hk_pref
            )
            tier = 0 if is_exact else (1 if is_direct_pref else 3)
            return (tier, 3, 0, g_idx, code)

        p2 = py.get(nm2) or {}
        pi = str(p2.get("i") or "")
        pf = str(p2.get("f") or "")
        is_exact = (base_low == kw_norm or code_low == kw_norm or nm2_low == kw_norm)
        code_pref = 0 if (head.isdigit() and len(head) >= 3 and base_low.endswith(head)) else 1
        is_direct_pref = (code_pref == 0 or base_low.startswith(head) or nm2_low.startswith(head))
        is_py_pref = (pi.startswith(head) or pf.startswith(head))
        tier = 0 if is_exact else (1 if is_direct_pref else (2 if is_py_pref else 3))
        kind_rank = 0 if kind_val == "股票" else (1 if kind_val == "ETF" else 2)
        return (tier, kind_rank, code_pref, 0 if kind_val == "ETF" else len(nm2), code)

    stocks.sort(key=_rank)
    stocks = stocks[:limit_n]

    return {"q": keyword, "stocks": stocks,
            "sectors": _search_sectors(ctx, keyword, keyword_lower, limit_n)}
