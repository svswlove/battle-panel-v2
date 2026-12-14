# -*- coding: utf-8 -*-
"""自选池三类非互斥分组纯逻辑（供 core 与 watchlist 插件共享，零 IO / 零跨层依赖）。

三类个股分组：
1. 持仓组（stock_holdings）：独立成员关系；
2. 自选组（stock_default + 全部用户自建分组）：
   - 查看 stock_default（「自选」）时包含全部自建分组及未进入自建分组的股票；
   - 唯一互斥规则：同一只股票同时只能属于一个用户自建分组；
3. 每日选股分组（sel_MMDD / 4 位数字名）：独立成员关系，支持多日共存。

同一只股票可同时存在于持仓、自选/自建、每日选股三类分组中，互不覆盖。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

HOLDINGS_GROUP_ID = "stock_holdings"
DEFAULT_STOCK_GROUP_ID = "stock_default"
DEFAULT_SECTOR_GROUP_ID = "sector_default"


def is_mmdd_group(grp: Optional[Dict[str, Any]], gid: str = "") -> bool:
    """判断分组是否为 4 位数字 MMDD 每日选股分组。"""
    if isinstance(grp, dict):
        if str(grp.get("kind") or "stock") != "stock":
            return False
        nm = str(grp.get("name") or "").strip()
        if len(nm) == 4 and nm.isdigit():
            return True
    g = str(gid or (grp.get("id") if isinstance(grp, dict) else "") or "").strip()
    return g.startswith("sel_") and len(g) == 8 and g[4:].isdigit()


def group_category(gid: str, gmap: Dict[str, Dict[str, Any]], kind: str = "stock") -> str:
    """将分组 ID 归类为 sector / holdings / default / mmdd / custom。"""
    g = str(gid or "").strip()
    grp = gmap.get(g) if isinstance(gmap, dict) else None
    eff_kind = str((grp or {}).get("kind") or kind or "stock")
    if eff_kind == "sector":
        return "sector"
    if g == HOLDINGS_GROUP_ID:
        return "holdings"
    if g == DEFAULT_STOCK_GROUP_ID:
        return "default"
    if is_mmdd_group(grp, g):
        return "mmdd"
    return "custom"


def _dedupe(seq: Sequence[Any]) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for x in seq:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def item_groups(
    item: Dict[str, Any],
    valid_gids: Optional[Sequence[str]] = None,
    legacy_holdings_ids: Optional[Set[str]] = None,
) -> List[str]:
    """读取条目归一化后的所属分组列表（兼容仅有 `group` 字段的历史数据）。"""
    kind = str(item.get("kind") or "stock")
    if kind not in ("stock", "sector"):
        kind = "stock"
    raw_groups = item.get("groups")
    raw_list: List[str] = []
    if isinstance(raw_groups, list) and raw_groups:
        raw_list = [str(x or "").strip() for x in raw_groups if str(x or "").strip()]
    single = str(item.get("group") or "").strip()
    if single and single not in raw_list:
        raw_list = [single] + raw_list if not raw_list else raw_list + [single]

    if legacy_holdings_ids:
        raw_list = [
            HOLDINGS_GROUP_ID if g in legacy_holdings_ids else g
            for g in raw_list
        ]

    deduped = _dedupe(raw_list)
    if valid_gids is not None:
        valid_set = {str(v) for v in valid_gids}
        deduped = [g for g in deduped if g in valid_set]

    if not deduped:
        deduped = [DEFAULT_SECTOR_GROUP_ID if kind == "sector" else DEFAULT_STOCK_GROUP_ID]
    return deduped


def sync_item_groups(
    item: Dict[str, Any],
    groups_list: Sequence[str],
    primary: Optional[str] = None,
) -> List[str]:
    """同步写入 `item['groups']` 与向后兼容主字段 `item['group']`。"""
    deduped = _dedupe(groups_list)
    if not deduped:
        kind = str(item.get("kind") or "stock")
        deduped = [DEFAULT_SECTOR_GROUP_ID if kind == "sector" else DEFAULT_STOCK_GROUP_ID]
    item["groups"] = deduped
    if primary and primary in deduped:
        item["group"] = primary
    elif str(item.get("group") or "").strip() in deduped:
        item["group"] = str(item.get("group") or "").strip()
    else:
        item["group"] = deduped[0]
    return deduped


def item_in_group(
    item: Dict[str, Any],
    gid: str,
    gmap: Dict[str, Dict[str, Any]],
) -> bool:
    """判断条目是否应归属于指定分组视图。

    对于 stock_default（「自选」）：包含未进自建组的股票（stock_default）
    以及全部用户自建分组中的股票；不含仅在持仓或仅在每日选股组的股票。
    """
    target = str(gid or "").strip()
    if not target:
        return False
    gs = item_groups(item)
    if target == DEFAULT_STOCK_GROUP_ID:
        if str(item.get("kind") or "stock") != "stock":
            return False
        if DEFAULT_STOCK_GROUP_ID in gs:
            return True
        return any(group_category(g, gmap, "stock") == "custom" for g in gs)
    return target in gs


def has_holdings(item: Dict[str, Any], hold_gids: Optional[Set[str]] = None) -> bool:
    """判断条目是否属于持仓分组。"""
    targets = hold_gids if hold_gids is not None else {HOLDINGS_GROUP_ID}
    return bool(set(item_groups(item)) & targets)


def add_group_membership(
    cur_groups: Sequence[str],
    target_gid: str,
    gmap: Dict[str, Dict[str, Any]],
    kind: str = "stock",
) -> Tuple[List[str], bool, bool]:
    """按三类非互斥 + 自建组唯一互斥规则，将条目加入 target_gid。

    返回 `(next_groups, changed, switched_custom)`。
    """
    cur = _dedupe(cur_groups)
    tgt = str(target_gid or "").strip()
    if not tgt:
        return cur, False, False

    if kind == "sector" or group_category(tgt, gmap, kind) == "sector":
        nxt = [tgt]
        return nxt, (cur != nxt), False

    cat = group_category(tgt, gmap, "stock")
    if cat in ("holdings", "mmdd"):
        if tgt in cur:
            return cur, False, False
        return cur + [tgt], True, False

    if cat == "custom":
        prev_customs = [g for g in cur if group_category(g, gmap, "stock") == "custom"]
        if tgt in cur and len(prev_customs) == 1 and DEFAULT_STOCK_GROUP_ID not in cur:
            return cur, False, False
        kept = [
            g for g in cur
            if g != DEFAULT_STOCK_GROUP_ID and group_category(g, gmap, "stock") != "custom"
        ]
        nxt = _dedupe(kept + [tgt])
        switched = bool(prev_customs and any(g != tgt for g in prev_customs))
        return nxt, (nxt != cur), switched

    # cat == "default" (stock_default / 「自选」)
    # 若已在任一自建分组中，则已属于「自选」大类，保留现有自建分组不覆盖
    has_custom = any(group_category(g, gmap, "stock") == "custom" for g in cur)
    if DEFAULT_STOCK_GROUP_ID in cur or has_custom:
        return cur, False, False
    return cur + [DEFAULT_STOCK_GROUP_ID], True, False


def move_group_membership(
    cur_groups: Sequence[str],
    target_gid: str,
    gmap: Dict[str, Dict[str, Any]],
    kind: str = "stock",
    from_gid: str = "",
) -> List[str]:
    """拖拽换组 / POST /move 的成员更新规则。

    - custom：替换旧 custom / stock_default，保留 holdings & mmdd；
    - stock_default：显式把旧 custom 替换为 stock_default（移回未分组自选），保留 holdings & mmdd；
    - holdings / mmdd：保留原组并加入目标组（三类不互斥）；
    - sector：单组替换。
    """
    cur = _dedupe(cur_groups)
    tgt = str(target_gid or "").strip()
    if not tgt:
        return cur

    if kind == "sector" or group_category(tgt, gmap, kind) == "sector":
        return [tgt]

    cat = group_category(tgt, gmap, "stock")
    if cat == "custom":
        nxt, _, _ = add_group_membership(cur, tgt, gmap, kind="stock")
        return nxt
    if cat == "default":
        kept = [
            g for g in cur
            if g != DEFAULT_STOCK_GROUP_ID and group_category(g, gmap, "stock") != "custom"
        ]
        return _dedupe(kept + [DEFAULT_STOCK_GROUP_ID])
    # holdings / mmdd：三类不互斥，叠加加入
    return _dedupe(cur + [tgt])


def remove_group_membership(
    cur_groups: Sequence[str],
    target_gid: str,
    gmap: Dict[str, Dict[str, Any]],
    kind: str = "stock",
) -> List[str]:
    """从指定分组移出条目；返回空列表表示条目应彻底删除。

    - target_gid 为空：返回 []（整条移出，向后兼容）；
    - target_gid == stock_default：移除 stock_default 及全部 custom 组（移出整个自选大类，保留持仓与每日选股）；
    - 其余组：仅移除该组，保留其他分组。
    """
    tgt = str(target_gid or "").strip()
    if not tgt:
        return []
    cur = _dedupe(cur_groups)
    if kind == "stock" and tgt == DEFAULT_STOCK_GROUP_ID:
        return [
            g for g in cur
            if g != DEFAULT_STOCK_GROUP_ID and group_category(g, gmap, "stock") != "custom"
        ]
    return [g for g in cur if g != tgt]
