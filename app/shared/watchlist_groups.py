# -*- coding: utf-8 -*-
"""自选池三类非互斥分组纯逻辑（持仓 / 自选+自建唯一互斥 / 每日选股，零 IO）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

HOLDINGS_GROUP_ID = "stock_holdings"
DEFAULT_STOCK_GROUP_ID = "stock_default"
DEFAULT_SECTOR_GROUP_ID = "sector_default"


def is_mmdd_group(grp: Optional[Dict[str, Any]], gid: str = "") -> bool:
    if isinstance(grp, dict):
        if str(grp.get("kind") or "stock") != "stock":
            return False
        nm = str(grp.get("name") or "").strip()
        if len(nm) == 4 and nm.isdigit():
            return True
    g = str(gid or (grp.get("id") if isinstance(grp, dict) else "") or "").strip()
    return g.startswith("sel_") and len(g) == 8 and g[4:].isdigit()


def group_category(gid: str, gmap: Dict[str, Dict[str, Any]], kind: str = "stock") -> str:
    g = str(gid or "").strip()
    grp = gmap.get(g) if isinstance(gmap, dict) else None
    if str((grp or {}).get("kind") or kind or "stock") == "sector":
        return "sector"
    if g == HOLDINGS_GROUP_ID:
        return "holdings"
    if g == DEFAULT_STOCK_GROUP_ID:
        return "default"
    return "mmdd" if is_mmdd_group(grp, g) else "custom"


def _dedupe(seq: Sequence[Any]) -> List[str]:
    return list(dict.fromkeys(s for x in seq if (s := str(x or "").strip())))


def _drop_watchlist(cur: Sequence[str], gmap: Dict[str, Dict[str, Any]]) -> List[str]:
    return [g for g in cur if g != DEFAULT_STOCK_GROUP_ID and group_category(g, gmap, "stock") != "custom"]


def item_groups(
    item: Dict[str, Any], valid_gids: Optional[Sequence[str]] = None,
    legacy_holdings_ids: Optional[Set[str]] = None,
) -> List[str]:
    kind = str(item.get("kind") or "stock")
    if kind not in ("stock", "sector"):
        kind = "stock"
    raw_groups = item.get("groups")
    raw_list = [s for x in raw_groups if (s := str(x or "").strip())] if isinstance(raw_groups, list) and raw_groups else []
    single = str(item.get("group") or "").strip()
    if single and single not in raw_list:
        raw_list = [single] + raw_list if not raw_list else raw_list + [single]
    if legacy_holdings_ids:
        raw_list = [HOLDINGS_GROUP_ID if g in legacy_holdings_ids else g for g in raw_list]
    deduped = _dedupe(raw_list)
    if valid_gids is not None:
        valid_set = {str(v) for v in valid_gids}
        deduped = [g for g in deduped if g in valid_set]
    return deduped or [DEFAULT_SECTOR_GROUP_ID if kind == "sector" else DEFAULT_STOCK_GROUP_ID]


def sync_item_groups(item: Dict[str, Any], groups_list: Sequence[str], primary: Optional[str] = None) -> List[str]:
    deduped = _dedupe(groups_list) or [
        DEFAULT_SECTOR_GROUP_ID if str(item.get("kind") or "stock") == "sector" else DEFAULT_STOCK_GROUP_ID
    ]
    item["groups"] = deduped
    cur_g = str(item.get("group") or "").strip()
    item["group"] = primary if (primary and primary in deduped) else (cur_g if cur_g in deduped else deduped[0])
    return deduped


def item_in_group(item: Dict[str, Any], gid: str, gmap: Dict[str, Dict[str, Any]]) -> bool:
    target = str(gid or "").strip()
    if not target:
        return False
    gs = item_groups(item)
    if target == DEFAULT_STOCK_GROUP_ID:
        if str(item.get("kind") or "stock") != "stock":
            return False
        return DEFAULT_STOCK_GROUP_ID in gs or any(group_category(g, gmap, "stock") == "custom" for g in gs)
    return target in gs


def has_holdings(item: Dict[str, Any], hold_gids: Optional[Set[str]] = None) -> bool:
    targets = hold_gids if hold_gids is not None else {HOLDINGS_GROUP_ID}
    return bool(set(item_groups(item)) & targets)


def add_group_membership(
    cur_groups: Sequence[str], target_gid: str, gmap: Dict[str, Dict[str, Any]], kind: str = "stock",
) -> Tuple[List[str], bool, bool]:
    cur, tgt = _dedupe(cur_groups), str(target_gid or "").strip()
    if not tgt:
        return cur, False, False
    if kind == "sector" or group_category(tgt, gmap, kind) == "sector":
        return [tgt], (cur != [tgt]), False
    cat = group_category(tgt, gmap, "stock")
    if cat in ("holdings", "mmdd"):
        return (cur, False, False) if tgt in cur else (cur + [tgt], True, False)
    if cat == "custom":
        prev_customs = [g for g in cur if group_category(g, gmap, "stock") == "custom"]
        if tgt in cur and len(prev_customs) == 1 and DEFAULT_STOCK_GROUP_ID not in cur:
            return cur, False, False
        nxt = _dedupe(_drop_watchlist(cur, gmap) + [tgt])
        return nxt, (nxt != cur), bool(prev_customs and any(g != tgt for g in prev_customs))
    if DEFAULT_STOCK_GROUP_ID in cur or any(group_category(g, gmap, "stock") == "custom" for g in cur):
        return cur, False, False
    return cur + [DEFAULT_STOCK_GROUP_ID], True, False


def move_group_membership(
    cur_groups: Sequence[str], target_gid: str, gmap: Dict[str, Dict[str, Any]],
    kind: str = "stock", from_gid: str = "",
) -> List[str]:
    _ = from_gid
    cur, tgt = _dedupe(cur_groups), str(target_gid or "").strip()
    if not tgt:
        return cur
    if kind == "sector" or group_category(tgt, gmap, kind) == "sector":
        return [tgt]
    cat = group_category(tgt, gmap, "stock")
    if cat == "custom":
        return add_group_membership(cur, tgt, gmap, kind="stock")[0]
    if cat == "default":
        return _dedupe(_drop_watchlist(cur, gmap) + [DEFAULT_STOCK_GROUP_ID])
    return _dedupe(cur + [tgt])


def remove_group_membership(
    cur_groups: Sequence[str], target_gid: str, gmap: Dict[str, Dict[str, Any]], kind: str = "stock",
) -> List[str]:
    tgt = str(target_gid or "").strip()
    if not tgt:
        return []
    cur = _dedupe(cur_groups)
    if kind == "stock" and tgt == DEFAULT_STOCK_GROUP_ID:
        return _drop_watchlist(cur, gmap)
    return [g for g in cur if g != tgt]
