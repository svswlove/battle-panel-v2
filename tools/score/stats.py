# -*- coding: utf-8 -*-
"""打分引擎 · 数值底座（纯标准库）。"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence

Number = Optional[float]
MIN_XS = 30


def is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def pct_rank(values: Sequence[Number]) -> List[Number]:
    pairs = [(i, float(v)) for i, v in enumerate(values) if is_num(v)]
    out: List[Number] = [None] * len(values)
    if len(pairs) < MIN_XS:
        return out
    pairs.sort(key=lambda t: t[1])
    denom, i = float(len(pairs) - 1), 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][1] == pairs[i][1]:
            j += 1
        val = ((i + j) / 2.0) / denom * 100.0
        for k in range(i, j + 1):
            out[pairs[k][0]] = val
        i = j + 1
    return out


def neg_pct(values: Sequence[Number]) -> List[Number]:
    return [None if p is None else 100.0 - p for p in pct_rank(values)]


def weighted_mean(values: Sequence[Number], weights: Sequence[float]) -> Number:
    num = wsum = 0.0
    for v, w in zip(values, weights):
        if is_num(v) and w > 0:
            num += float(v) * w
            wsum += w
    return (num / wsum) if wsum > 0 else None


def quantile(sorted_values: Sequence[float], q: float) -> Optional[float]:
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_values[0])
    pos = (n - 1) * (q / 100.0)
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return float(sorted_values[lo]) * (1.0 - frac) + float(sorted_values[hi]) * frac


def _assign_desc_ranks(pairs: List[tuple[int, float]], out: List[Optional[int]]) -> None:
    pairs.sort(key=lambda x: -x[1])
    last_val: Optional[float] = None
    last_rank = 1
    for pos, (i, v) in enumerate(pairs, 1):
        if last_val is None or v != last_val:
            last_rank, last_val = pos, v
        out[i] = last_rank


def rank_desc(values: Sequence[Number]) -> List[Optional[int]]:
    out: List[Optional[int]] = [None] * len(values)
    valid = [(i, float(v)) for i, v in enumerate(values) if is_num(v)]
    if valid:
        _assign_desc_ranks(valid, out)
    return out


def rank_desc_by_group(keys: Sequence[str], values: Sequence[Number]) -> List[Optional[int]]:
    out: List[Optional[int]] = [None] * len(values)
    groups: Dict[str, List[tuple[int, float]]] = {}
    for i, (k, v) in enumerate(zip(keys, values)):
        if is_num(v):
            groups.setdefault(k, []).append((i, float(v)))  # type: ignore[arg-type]
    for pairs in groups.values():
        _assign_desc_ranks(pairs, out)
    return out


def mean(values: Iterable[Number]) -> Optional[float]:
    vals = [float(v) for v in values if is_num(v)]
    return sum(vals) / len(vals) if vals else None
