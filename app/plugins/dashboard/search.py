# -*- coding: utf-8 -*-
"""dashboard 全局股票/ETF/板块搜索构建器。"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List

from app.shared.codes import suffix_of as _suffix_of
from app.shared.panel_io import name_index as _name_index

SEARCH_LIMIT_DEFAULT = 20
SEARCH_LIMIT_MAX = 50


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
            p = py.get(str(name)) or {}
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

    stocks: List[Dict[str, Any]] = []
    names = dict(_etf_index(ctx))
    names.update(_name_index(ctx))
    py = _pinyin_map(ctx)
    for code6, nm in names.items():
        suffix = _suffix_of(str(code6))
        if suffix is None:
            continue
        label = str(nm or "")
        full = f"{code6}.{suffix}".lower()
        low = _norm_text(label)
        p = py.get(label) or {}
        pf, pi = str(p.get("f") or ""), str(p.get("i") or "")
        if not all(_code_hit(t, str(code6), full) or _text_hit(t, low, pf, pi) for t in tokens):
            continue
        if _is_board(str(code6), suffix):
            kind = "板块"
        elif _is_etf(str(code6), suffix):
            kind = "ETF"
        else:
            kind = "股票"
        stocks.append({"code": f"{code6}.{suffix}", "name": label, "kind": kind})

    def _rank(x: Dict[str, Any]):
        c6 = x["code"][:6]
        nm2 = x["name"]
        nm2_low = _norm_text(nm2)
        head = tokens[0] if tokens else keyword_lower
        p2 = py.get(nm2) or {}
        exact = 0 if (c6 == keyword_lower or nm2_low == _norm_text(keyword_lower)) else 1
        code_pref = 0 if (head.isdigit() and len(head) >= 3 and c6.endswith(head)) else 1
        pref = 0 if (c6.endswith(head) or nm2_low.startswith(head)
                     or str(p2.get("i") or "").startswith(head)
                     or str(p2.get("f") or "").startswith(head)) else 1
        kind_rank = 0 if x.get("kind") == "股票" else (1 if x.get("kind") == "ETF" else 2)
        return (exact, kind_rank, code_pref, pref,
                0 if x.get("kind") == "ETF" else len(nm2), x["code"])

    stocks.sort(key=_rank)
    stocks = stocks[:limit_n]

    return {"q": keyword, "stocks": stocks,
            "sectors": _search_sectors(ctx, keyword, keyword_lower, limit_n)}
