# -*- coding: utf-8 -*-
"""打分引擎 · 数值底座（纯标准库，无 numpy/pandas）

职责
    六维打分里所有「数值怎么算」的唯一实现：横截面百分位、加权平均（缺项在行内重分）、
    分位数、名次。上层 compose 只管拼装，不许自己再写一份百分位。

设计初心
    1. 与生产版 `夏天-activity/工具/stock_score_engine.py` 的口径逐式对齐：
       `pct_rank` = 平均名次百分位；`neg_pct` = 100 − 百分位；总分 = 行内非缺失项加权平均。
       对齐是硬要求——生产面板直接把这份产物当榜单读，差一个舍入就会造出假并列。
    2. 只用标准库：拿到仓库的人 `git clone` 后不必装 pandas/numpy 就能算（面板本体只依赖
       fastapi/uvicorn）。5000 只 × 十几个子项的排序在 CPython 里是毫秒级，没必要引重依赖。
    3. 缺项一律 `None`，绝不用 0 / 50 顶替——这是「不编造」红线的数值化。

上下游
    上游：sources.py 给出的子项原始值（dict[code6] -> float | None）。
    下游：compose.py（维度分、总分）、score_engine.py（分布打印）、compare.py（对表）。
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence

Number = Optional[float]

#: 横截面样本少于这个数，该子项整列判为不可用（不编造百分位）。
#: 与生产版同值；含义是「这天的样本不足以支撑一个百分位」，不是「样本少就凑合算」。
MIN_XS = 30


def is_num(v: object) -> bool:
    """是否为可用于计算的有限数。None / NaN / inf / 非数一律 False。"""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def pct_rank(values: Sequence[Number]) -> List[Number]:
    """横截面百分位 0-100（并列取平均名次；有效样本 < MIN_XS → 全 None）。

    公式与生产版逐式一致：rank 用 average 法（名次 1..n），再映射 (r-1)/(n-1)*100。
    """
    n_valid = sum(1 for v in values if is_num(v))
    out: List[Number] = [None] * len(values)
    if n_valid < MIN_XS:
        return out
    pairs = [(i, float(v)) for i, v in enumerate(values) if is_num(v)]
    pairs.sort(key=lambda t: t[1])
    denom = float(n_valid - 1)
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][1] == pairs[i][1]:
            j += 1
        # 并列组名次 = (i+1 .. j+1) 的平均 = (i + j) / 2 + 1
        rank = (i + j) / 2.0 + 1.0
        val = (rank - 1.0) / denom * 100.0
        for k in range(i, j + 1):
            out[pairs[k][0]] = val
        i = j + 1
    return out


def neg_pct(values: Sequence[Number]) -> List[Number]:
    """取负分位：低值高得分（换手率、PE、PB 用这条）。缺失仍缺失。"""
    return [None if p is None else 100.0 - p for p in pct_rank(values)]


def weighted_mean(values: Sequence[Number], weights: Sequence[float]) -> Number:
    """行内加权平均，**只对非缺失项归一化**（缺项重分，不顶 0）。

    这是「缺项不扣分」规则的最小单元：一只票五个子项缺两个，剩下三个按各自权重
    等比放大回 1.0 再平均。全部缺失 → None（不返回 0）。
    """
    num = 0.0
    wsum = 0.0
    for v, w in zip(values, weights):
        if is_num(v) and w > 0:
            num += float(v) * w
            wsum += w
    if wsum <= 0:
        return None
    return num / wsum


def quantile(sorted_values: Sequence[float], q: float) -> Optional[float]:
    """线性插值分位数（与 numpy.percentile 默认 linear 一致），输入须升序且非空。"""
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


def rank_desc(values: Sequence[Number]) -> List[Optional[int]]:
    """降序名次（O(N log N)，method='min'：并列取最小名次；缺失 → None）。"""
    valid = [(i, float(v)) for i, v in enumerate(values) if is_num(v)]
    out: List[Optional[int]] = [None] * len(values)
    if not valid:
        return out
    valid.sort(key=lambda x: -x[1])
    last_val: Optional[float] = None
    last_rank = 1
    for pos, (i, v) in enumerate(valid, 1):
        if last_val is None or v != last_val:
            last_rank = pos
            last_val = v
        out[i] = last_rank
    return out


def rank_desc_by_group(keys: Sequence[str], values: Sequence[Number]) -> List[Optional[int]]:
    """组内降序名次（O(N log N)，板块内分用）。组键相同才互相比较；缺失 → None。"""
    out: List[Optional[int]] = [None] * len(values)
    groups: Dict[str, List[tuple[int, float]]] = {}
    for i, (k, v) in enumerate(zip(keys, values)):
        if is_num(v):
            groups.setdefault(k, []).append((i, float(v)))  # type: ignore[arg-type]
    for pairs in groups.values():
        pairs.sort(key=lambda x: -x[1])
        last_val: Optional[float] = None
        last_rank = 1
        for pos, (i, v) in enumerate(pairs, 1):
            if last_val is None or v != last_val:
                last_rank = pos
                last_val = v
            out[i] = last_rank
    return out


def mean(values: Iterable[Number]) -> Optional[float]:
    vals = [float(v) for v in values if is_num(v)]
    return sum(vals) / len(vals) if vals else None
