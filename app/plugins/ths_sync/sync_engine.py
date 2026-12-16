# -*- coding: utf-8 -*-
"""三方对比同步引擎（纯函数、零 IO、零网络，带防误删熔断护栏）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any, Sequence

_MMDD_RE = re.compile(r"^(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")


def is_mmdd_name(name: Any) -> bool:
    return bool(_MMDD_RE.fullmatch(str(name or "").strip()))


def mmdd_sort_key(name: str, today: date | None = None) -> tuple[int, str]:
    """跨年安全排序键（值越大越新）：把 MMDD 映射到相对 today 最近的过去日期（允许未来 3 天容差）。"""
    s = str(name or "").strip()
    if not is_mmdd_name(s):
        return (-1, s)
    ref = today or date.today()
    mo, da = int(s[:2]), int(s[2:])
    best_ord = -1
    for yr in (ref.year + 1, ref.year, ref.year - 1):
        try:
            cand = date(yr, mo, da)
        except ValueError:
            continue
        if (cand - ref).days <= 3:
            best_ord = max(best_ord, cand.toordinal())
    return (best_ord, s)


def select_latest_mmdd(panel_groups: Sequence[dict[str, Any]], today: date | None = None) -> dict[str, Any] | None:
    """从面板分组列表中选出最新一期 MMDD 每日选股分组。"""
    cands = [g for g in panel_groups if isinstance(g, dict) and str(g.get("kind") or "stock") != "sector" and is_mmdd_name(g.get("name"))]
    if not cands:
        return None
    cands.sort(key=lambda g: mmdd_sort_key(str(g.get("name") or ""), today=today), reverse=True)
    return cands[0]


def find_expired_mmdd(remote_names: Sequence[str], latest_mmdd: str, keep_count: int, today: date | None = None) -> list[str]:
    """根据云端保留期数 keep_count，计算应自动清理的过期 MMDD 分组名（永不删除 latest_mmdd，永不碰非 MMDD 组）。"""
    if keep_count <= 0:
        return []
    valid = {str(n).strip() for n in remote_names if is_mmdd_name(n)}
    if is_mmdd_name(latest_mmdd):
        valid.add(str(latest_mmdd).strip())
    ordered = sorted(valid, key=lambda n: mmdd_sort_key(n, today=today), reverse=True)
    keep_set = set(ordered[:keep_count])
    if is_mmdd_name(latest_mmdd):
        keep_set.add(str(latest_mmdd).strip())
    return [n for n in ordered if n not in keep_set and n in remote_names]


def _dedup(codes: Sequence[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in codes:
        c = str(raw or "").strip().upper()
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _should_trip_breaker(panel_len: int, remove_count: int) -> bool:
    """防误删熔断：单次从面板清空整组，或拟删 >=5 只且占半数以上时要求人工确认。"""
    if remove_count <= 0 or panel_len <= 0:
        return False
    if remove_count >= panel_len:
        return True
    return remove_count >= 5 and (remove_count * 2 >= panel_len)


@dataclass(frozen=True)
class ReconcileResult:
    final_codes: list[str]
    panel_add: list[str] = field(default_factory=list)
    panel_remove: list[str] = field(default_factory=list)
    remote_add: list[str] = field(default_factory=list)
    remote_remove: list[str] = field(default_factory=list)
    panel_changed: bool = False
    remote_changed: bool = False
    needs_confirm: bool = False
    pending_removals: list[str] = field(default_factory=list)
    reason: str = ""


def reconcile_group(
    base_codes: Sequence[str] | None,
    panel_codes: Sequence[str],
    remote_codes: Sequence[str] | None,
    mode: str = "two_way",
    *,
    force_delete: bool = False,
) -> ReconcileResult:
    """对单个分组做安全三方对比。

    mode:
      - "two_way": 双向增删互通（首次无 base 时默认安全并集合并，一只不丢）
      - "push_only": 单向以面板为准推到同花顺（绝不改面板）
      - "pull_only": 只读以同花顺为准拉回面板（绝不写同花顺，用于只读同步/持仓镜像）
    """
    panel = _dedup(panel_codes)
    panel_set = set(panel)
    remote_exists = remote_codes is not None
    remote = _dedup(remote_codes or ())
    remote_set = set(remote)

    if mode == "push_only":
        r_add = [c for c in panel if c not in remote_set]
        r_del = [c for c in remote if c not in panel_set]
        return ReconcileResult(
            final_codes=panel,
            remote_add=r_add,
            remote_remove=r_del,
            panel_changed=False,
            remote_changed=(not remote_exists) or bool(r_add or r_del),
        )

    if mode == "pull_only":
        if not remote_exists:
            return ReconcileResult(final_codes=panel, reason="同花顺未找到对应分组，跳过拉取")
        p_add = [c for c in remote if c not in panel_set]
        p_del = [c for c in panel if c not in remote_set]
        if not force_delete and _should_trip_breaker(len(panel), len(p_del)):
            return ReconcileResult(
                final_codes=panel,
                needs_confirm=True,
                pending_removals=p_del,
                reason=f"同花顺侧拟从面板移出 {len(p_del)}/{len(panel)} 只，触发防误删保护，请确认",
            )
        final = [c for c in panel if c in remote_set] + p_add
        return ReconcileResult(
            final_codes=final,
            panel_add=p_add,
            panel_remove=p_del,
            panel_changed=bool(p_add or p_del),
            remote_changed=False,
        )

    # two_way
    if not remote_exists:
        # 远端尚未建立该分组：把面板现有标的推上去建立
        return ReconcileResult(
            final_codes=panel,
            remote_add=list(panel),
            panel_changed=False,
            remote_changed=bool(panel),
            reason="同花顺尚未建立同名分组，已自动创建并推送",
        )

    if base_codes is None:
        # 首次同步无基准快照：默认安全并集合并（两边都保留，一只不丢）
        p_add = [c for c in remote if c not in panel_set]
        r_add = [c for c in panel if c not in remote_set]
        final = panel + p_add
        return ReconcileResult(
            final_codes=final,
            panel_add=p_add,
            remote_add=r_add,
            panel_changed=bool(p_add),
            remote_changed=bool(r_add),
            reason="首次同步自动合并两边标的（零丢失）",
        )

    base = _dedup(base_codes)
    base_set = set(base)
    panel_added = [c for c in panel if c not in base_set]
    panel_removed = {c for c in base if c not in panel_set}
    remote_added = [c for c in remote if c not in base_set]
    remote_removed = {c for c in base if c not in remote_set}

    # 仅同花顺新增（面板未主动删掉）
    p_add = [c for c in remote_added if c not in panel_set]
    # 仅同花顺删除（面板侧仍在，且不在面板刚新增里）
    p_del = [c for c in panel if c in remote_removed and c not in panel_added]

    if not force_delete and _should_trip_breaker(len(panel), len(p_del)):
        return ReconcileResult(
            final_codes=panel,
            needs_confirm=True,
            pending_removals=p_del,
            reason=f"同花顺侧拟从面板移出 {len(p_del)}/{len(panel)} 只，触发防误删保护，请确认",
        )

    p_del_set = set(p_del)
    final = [c for c in panel if c not in p_del_set] + p_add
    final_set = set(final)
    r_add = [c for c in final if c not in remote_set]
    r_del = [c for c in remote if c not in final_set]

    return ReconcileResult(
        final_codes=final,
        panel_add=p_add,
        panel_remove=p_del,
        remote_add=r_add,
        remote_remove=r_del,
        panel_changed=bool(p_add or p_del),
        remote_changed=bool(r_add or r_del),
    )
