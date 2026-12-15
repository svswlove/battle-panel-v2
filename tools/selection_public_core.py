# -*- coding: utf-8 -*-
"""tools/selection_public_core.py · 公用版经典规则选股核心公式（纯 Python 标准库）。

职责
----
提供独立部署与「公用版公式」插槽使用的经典规则选股公式（100% 纯标准库、零第三方依赖、严格因果）：
  - B1      : B1_Y(阳线转强) > B1_W(低位整理) > TOP_RES(砖首转强) > B1_Q(吸筹回踩) —— 同日互斥 0 重叠
  - B2/B3/B4: 放量突破、次日缩量回踩、温和承接
  - 单针    : A_GOLD(黄金针) > B_WHITE(白金针) —— 同日互斥 0 重叠
  - 砖形图  : ZHU_P(终极起爆) > ZHU_O(单日反包) > ZHU_W(反转确立) —— 标准 VAR1A..VAR6A，与 K 线副图 100% 同口径（0 绿砖）
  - 动能    : MOM —— 动量爆发与上影/套牢盘过滤
  - 周B1    : WEEK_B1 —— 周线多头与周 KDJ 低位
"""
from __future__ import annotations

from collections import deque
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

NAN = float("nan")
SAFE_ON_NEVER_DUMP = True


def _is_num(x: Any) -> bool:
    return x == x


def _clamp(x: float) -> float:
    if not _is_num(x):
        return NAN
    return min(max(x, 0.0), 1.0)


def _gt(a: float, b: float) -> bool:
    return _is_num(a) and _is_num(b) and a > b


def _gte(a: float, b: float) -> bool:
    return _is_num(a) and _is_num(b) and a >= b


def _lt(a: float, b: float) -> bool:
    return _is_num(a) and _is_num(b) and a < b


def _lte(a: float, b: float) -> bool:
    return _is_num(a) and _is_num(b) and a <= b


def _eq(a: float, b: float) -> bool:
    return _is_num(a) and a == b


def _mul(a: float, b: float) -> float:
    return a * b if _is_num(a) else NAN


def _div_nan(a: float, b: float, scale: float) -> float:
    if _is_num(a) and _is_num(b) and b != 0.0:
        return a / b * scale
    return NAN


def DIV(a: float, b: float, zero: float = NAN) -> float:
    return (a / b) if (b not in (0, None)) and _is_num(a) and _is_num(b) else zero


# ============================================================ 基础序列原语
def REF(x: Sequence[Any], k: int) -> List[Any]:
    n = len(x)
    out: List[Any] = [NAN] * n
    for i in range(k, n):
        out[i] = x[i - k]
    return out


def MA(x: Sequence[float], n: int) -> List[float]:
    m = len(x)
    out = [NAN] * m
    s = 0.0
    cnt = 0
    for i in range(m):
        v = x[i]
        if v == v:
            s += v
            cnt += 1
        if i >= n:
            w = x[i - n]
            if w == w:
                s -= w
                cnt -= 1
        if i >= n - 1 and cnt > 0:
            out[i] = s / cnt
    return out


def EMA(x: Sequence[float], n: int) -> List[float]:
    out = [NAN] * len(x)
    a = 2.0 / (n + 1.0)
    b = 1.0 - a
    y = NAN
    for i, v in enumerate(x):
        if v != v:
            continue
        y = v if y != y else a * v + b * y
        out[i] = y
    return out


def SMA(x: Sequence[float], n: int, m: int) -> List[float]:
    """加权移动平均：Y = (M*X + (N-M)*Y') / N。"""
    out = [NAN] * len(x)
    y = NAN
    nm = n - m
    inv_n = 1.0 / float(n)
    for i, v in enumerate(x):
        if v != v:
            continue
        y = v if y != y else (m * v + nm * y) * inv_n
        out[i] = y
    return out


def HHV(x: Sequence[float], n: int) -> List[float]:
    """O(N) 单调队列滚动最大值（与窗口扫描完全等价）。"""
    m = len(x)
    out = [NAN] * m
    if n <= 0:
        cur = NAN
        for i, v in enumerate(x):
            if v == v and (cur != cur or v > cur):
                cur = v
            out[i] = cur
        return out
    dq: deque[Tuple[int, float]] = deque()
    for i, v in enumerate(x):
        lo = i - n + 1
        while dq and dq[0][0] < lo:
            dq.popleft()
        if v == v:
            while dq and dq[-1][1] <= v:
                dq.pop()
            dq.append((i, v))
        if dq:
            out[i] = dq[0][1]
    return out


def LLV(x: Sequence[float], n: int) -> List[float]:
    """O(N) 单调队列滚动最小值（与窗口扫描完全等价）。"""
    m = len(x)
    out = [NAN] * m
    if n <= 0:
        cur = NAN
        for i, v in enumerate(x):
            if v == v and (cur != cur or v < cur):
                cur = v
            out[i] = cur
        return out
    dq: deque[Tuple[int, float]] = deque()
    for i, v in enumerate(x):
        lo = i - n + 1
        while dq and dq[0][0] < lo:
            dq.popleft()
        if v == v:
            while dq and dq[-1][1] >= v:
                dq.pop()
            dq.append((i, v))
        if dq:
            out[i] = dq[0][1]
    return out


def SUM(x: Sequence[float], n: int) -> List[float]:
    m = len(x)
    out = [NAN] * m
    s = 0.0
    for i in range(m):
        v = x[i]
        s += v if v == v else 0.0
        if i >= n:
            w = x[i - n]
            s -= w if w == w else 0.0
        if i >= n - 1:
            out[i] = s
    return out


def STD(x: Sequence[float], n: int) -> List[float]:
    """样本标准差（ddof=1）。"""
    m = len(x)
    out = [NAN] * m
    for i in range(n - 1, m):
        seg = [v for v in x[i - n + 1:i + 1] if v == v]
        k = len(seg)
        if k < 2:
            continue
        mean = sum(seg) / k
        var = sum((v - mean) ** 2 for v in seg) / (k - 1)
        out[i] = math.sqrt(var)
    return out


def CROSS(a: Sequence[float], b: Sequence[float]) -> List[bool]:
    n = len(a)
    out = [False] * n
    for i in range(1, n):
        ai, bi, ap, bp = a[i], b[i], a[i - 1], b[i - 1]
        if ai == ai and bi == bi and ap == ap and bp == bp:
            out[i] = (ai > bi) and (ap <= bp)
    return out


def COUNT(cond: Sequence[bool], n: int) -> List[int]:
    m = len(cond)
    out = [0] * m
    s = 0
    for i in range(m):
        if cond[i]:
            s += 1
        if i >= n and cond[i - n]:
            s -= 1
        out[i] = s
    return out


def EVERY(cond: Sequence[bool], n: int) -> List[bool]:
    return [c == n for c in COUNT(cond, n)]


def BARSLAST(cond: Sequence[bool]) -> List[float]:
    out = [NAN] * len(cond)
    last = -1
    for i, c in enumerate(cond):
        if c:
            last = i
        if last >= 0:
            out[i] = float(i - last)
    return out


def VALUEWHEN(cond: Sequence[bool], x: Sequence[float]) -> List[float]:
    out = [NAN] * len(cond)
    val = NAN
    for i, c in enumerate(cond):
        if c and _is_num(x[i]):
            val = x[i]
        out[i] = val
    return out


def BARSCOUNT(x: Sequence[Any]) -> List[int]:
    return [i + 1 for i in range(len(x))]


# ============================================================ 共用基础变量
def base_vars(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
) -> Dict[str, List[float]]:
    n = len(c)
    REF_C = REF(c, 1)
    C_DIFF = [c[i] - REF_C[i] if _is_num(REF_C[i]) else NAN for i in range(n)]
    CHG_D = [_div_nan(C_DIFF[i], REF_C[i], 100.0) for i in range(n)]
    AMP_D = [_div_nan(h[i] - l[i], REF_C[i], 100.0) for i in range(n)]
    BODY_D = [_div_nan(o[i] - c[i], REF_C[i], 100.0) for i in range(n)]
    VM3, VM5, VM10 = MA(v, 3), MA(v, 5), MA(v, 10)
    ST_T1 = EMA(EMA(c, 10), 10)
    MA14, MA28, MA57, MA114 = MA(c, 14), MA(c, 28), MA(c, 57), MA(c, 114)
    LT_T1 = [
        (MA14[i] + MA28[i] + MA57[i] + MA114[i]) / 4.0
        if (MA14[i] == MA14[i] and MA28[i] == MA28[i] and MA57[i] == MA57[i] and MA114[i] == MA114[i])
        else NAN
        for i in range(n)
    ]
    HHV_H9, LLV_L9 = HHV(h, 9), LLV(l, 9)
    HL9 = [HHV_H9[i] - LLV_L9[i] + 0.001 if _is_num(HHV_H9[i]) else NAN for i in range(n)]
    RSV = [_div_nan(c[i] - LLV_L9[i], HL9[i], 100.0) for i in range(n)]
    K = SMA(RSV, 3, 1)
    D = SMA(K, 3, 1)
    J = [3.0 * K[i] - 2.0 * D[i] if _is_num(K[i]) else NAN for i in range(n)]
    return dict(
        REF_C=REF_C, C_DIFF=C_DIFF, CHG_D=CHG_D, AMP_D=AMP_D, BODY_D=BODY_D,
        VM3=VM3, VM5=VM5, VM10=VM10, ST_T1=ST_T1, LT_T1=LT_T1,
        RSV=RSV, K=K, D=D, J=J,
    )


# ============================================================ 标准砖型图序列与三档信号
def compute_brick_series(
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
) -> List[float]:
    """标准砖型图序列（VAR1A..VAR6A，与 K 线副图 calcBrick 完全同口径）。"""
    n = len(c)
    if n == 0:
        return []
    HHV_H4, LLV_L4 = HHV(h, 4), LLV(l, 4)
    HL4 = [
        (HHV_H4[i] - LLV_L4[i] + 0.001)
        if (_is_num(HHV_H4[i]) and _is_num(LLV_L4[i]))
        else NAN
        for i in range(n)
    ]
    VAR1A = [_div_nan(HHV_H4[i] - c[i], HL4[i], 100.0) - 90.0 for i in range(n)]
    VAR3A = [_div_nan(c[i] - LLV_L4[i], HL4[i], 100.0) for i in range(n)]
    VAR2A = SMA(VAR1A, 4, 1)
    VAR4A = SMA(VAR3A, 6, 1)
    VAR5A = SMA(VAR4A, 6, 1)
    BRICK = [0.0] * n
    for i in range(n):
        v5, v2 = VAR5A[i], VAR2A[i]
        if v5 == v5 and v2 == v2:
            v6 = v5 - v2
            BRICK[i] = (v6 - 4.0) if v6 > 4.0 else 0.0
    return BRICK


def pick_brick_sig(p: bool, o: bool, w: bool) -> Optional[str]:
    """砖形图唯一互斥裁决：ZHU_P(紫) > ZHU_O(橙) > ZHU_W(白)。"""
    if p:
        return "ZHU_P"
    if o:
        return "ZHU_O"
    if w:
        return "ZHU_W"
    return None


def _win_extreme(x: Sequence[float], i: int, n: float, fn: Any) -> float:
    if not _is_num(n) or n <= 0:
        return NAN
    lo = max(0, i - int(n) + 1)
    seg = [v for v in x[lo:i + 1] if v == v]
    return fn(seg) if seg else NAN


def compute_brick(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
    brick_series: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """砖形图全序列三档计算（ZHU_P / ZHU_O / ZHU_W，零绿砖）。"""
    _ = o
    n = len(c)
    ST_RAW = B["ST_T1"]
    LT = B["LT_T1"]
    BRICK = list(brick_series) if brick_series is not None else compute_brick_series(h, l, c)
    BR_1, BR_2, BR_3 = REF(BRICK, 1), REF(BRICK, 2), REF(BRICK, 3)

    today_red = [(BRICK[i] - BR_1[i]) if _is_num(BR_1[i]) else NAN for i in range(n)]
    yest_green = [
        (BR_2[i] - BR_1[i]) if (_is_num(BR_2[i]) and _is_num(BR_1[i])) else NAN
        for i in range(n)
    ]
    yest_is_green = [
        (_is_num(BR_1[i]) and _is_num(BR_2[i]))
        and ((BR_1[i] < BR_2[i]) or (BR_1[i] == 0.0 and BR_2[i] > 0.0))
        for i in range(n)
    ]
    today_is_red = [(_is_num(BR_1[i]) and BRICK[i] > BR_1[i]) for i in range(n)]
    force_ok = [
        (_is_num(today_red[i]) and _is_num(yest_green[i])
         and today_red[i] >= yest_green[i] * 0.66 and today_red[i] > 0.0)
        for i in range(n)
    ]
    reversal = [today_is_red[i] and yest_is_green[i] and force_ok[i] for i in range(n)]
    trend_up = [(_gt(ST_RAW[i], LT[i]) and _gte(c[i], ST_RAW[i])) for i in range(n)]

    hhv15 = HHV(h, 15)
    make_high = [(_is_num(hhv15[i]) and h[i] >= hhv15[i] - 1e-12) for i in range(n)]
    bl = BARSLAST(make_high)
    adj = [((bl[i - 1] + 1.0) if (i >= 1 and _is_num(bl[i - 1])) else NAN) for i in range(n)]
    hhv_flex = [_win_extreme(h, i, adj[i], max) for i in range(n)]
    llv_flex = [_win_extreme(l, i, adj[i], min) for i in range(n)]
    rng_hi, rng_lo = REF(hhv_flex, 1), REF(llv_flex, 1)
    amp = [_div_nan(rng_hi[i] - rng_lo[i], rng_lo[i] + 0.001, 100.0) for i in range(n)]
    period_ok = [(_is_num(adj[i]) and 3.0 <= adj[i] <= 12.0) for i in range(n)]
    amp_ok = [(_is_num(amp[i]) and amp[i] < 20.0) for i in range(n)]
    st_sup = [((ST_RAW[i - 1] * 0.97) if (i >= 1 and _is_num(ST_RAW[i - 1])) else NAN) for i in range(n)]
    hold_ok = [(_is_num(rng_lo[i]) and _is_num(st_sup[i]) and rng_lo[i] >= st_sup[i]) for i in range(n)]
    sideway = [period_ok[i] and amp_ok[i] and hold_ok[i] for i in range(n)]

    zhu_p = [trend_up[i] and sideway[i] and reversal[i] for i in range(n)]

    v1, v2 = REF(v, 1), REF(v, 2)
    c1, c2 = REF(c, 1), REF(c, 2)
    h1 = REF(h, 1)
    prev_strong = [
        (_is_num(BR_2[i]) and _is_num(BR_3[i]) and BR_2[i] >= BR_3[i] and BR_2[i] > 0.0)
        for i in range(n)
    ]
    yest_fold = [(_is_num(BR_1[i]) and _is_num(BR_2[i]) and BR_1[i] < BR_2[i]) for i in range(n)]
    yest_shrink = [(_is_num(v1[i]) and _is_num(v2[i]) and v1[i] < v2[i]) for i in range(n)]
    drop_ok = [
        (_is_num(c1[i]) and _is_num(c2[i]) and c2[i] > 0.0 and c1[i] / c2[i] >= 0.92)
        for i in range(n)
    ]
    rev_price = [
        ((_is_num(h1[i]) and c[i] > h1[i])
         or (_is_num(c1[i]) and c1[i] > 0.0 and c[i] / c1[i] > 1.04))
        for i in range(n)
    ]
    zhu_o = [
        trend_up[i] and prev_strong[i] and yest_fold[i] and yest_shrink[i]
        and drop_ok[i] and today_is_red[i] and rev_price[i]
        for i in range(n)
    ]
    zhu_w = list(reversal)
    return dict(ZHU_P=zhu_p, ZHU_O=zhu_o, ZHU_W=zhu_w, BRICK=BRICK)


def compute_brick_last(
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
    brick_series: Sequence[float],
) -> Optional[str]:
    """末根砖形图三档快速判定（与 compute_brick + pick_brick_sig 数学 100% 等价）。"""
    n = len(c)
    if n < 4:
        return None
    i = n - 1
    br0, br1, br2, br3 = brick_series[i], brick_series[i - 1], brick_series[i - 2], brick_series[i - 3]
    today_is_red = br0 > br1
    if not today_is_red:
        return None
    yest_is_green = (br1 < br2) or (br1 == 0.0 and br2 > 0.0)
    today_red = br0 - br1
    yest_green = br2 - br1
    reversal = yest_is_green and (today_red >= yest_green * 0.66) and (today_red > 0.0)

    st, lt = B["ST_T1"], B["LT_T1"]
    trend_up = _gt(st[i], lt[i]) and _gte(c[i], st[i])

    zhu_p = False
    if trend_up and reversal:
        hhv15 = HHV(h, 15)
        bl_prev = -1
        for k in range(i - 1, -1, -1):
            if _is_num(hhv15[k]) and h[k] >= hhv15[k] - 1e-12:
                bl_prev = (i - 1) - k
                break
        adj_i = bl_prev + 1 if bl_prev >= 0 else -1
        if 3 <= adj_i <= 12:
            bl_prev2 = -1
            for k in range(i - 2, -1, -1):
                if _is_num(hhv15[k]) and h[k] >= hhv15[k] - 1e-12:
                    bl_prev2 = (i - 2) - k
                    break
            adj_prev = bl_prev2 + 1 if bl_prev2 >= 0 else -1
            if adj_prev > 0:
                lo_idx = max(0, (i - 1) - adj_prev + 1)
                rng_hi = max(h[lo_idx:i])
                rng_lo = min(l[lo_idx:i])
                amp = (rng_hi - rng_lo) / (rng_lo + 0.001) * 100.0
                if amp < 20.0 and _is_num(st[i - 1]) and rng_lo >= st[i - 1] * 0.97:
                    zhu_p = True

    zhu_o = bool(
        trend_up
        and (br2 >= br3 and br2 > 0.0)
        and (br1 < br2)
        and (v[i - 1] < v[i - 2])
        and (c[i - 2] > 0.0 and c[i - 1] / c[i - 2] >= 0.92)
        and (c[i] > h[i - 1] or (c[i - 1] > 0.0 and c[i] / c[i - 1] > 1.04))
    )
    return pick_brick_sig(zhu_p, zhu_o, reversal)


# ============================================================ 信号 1：B1（四形态，同日互斥）
def compute_b1(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
    brick_series: Optional[Sequence[float]] = None,
) -> Dict[str, List[bool]]:
    n = len(c)
    REF_C, CHG_D, AMP_D, BODY_D = B["REF_C"], B["CHG_D"], B["AMP_D"], B["BODY_D"]
    VM5, VM10 = B["VM5"], B["VM10"]
    ST_T1, LT_T1, J = B["ST_T1"], B["LT_T1"], B["J"]

    BRICK = list(brick_series) if brick_series is not None else compute_brick_series(h, l, c)
    BRICK_1, BRICK_2 = REF(BRICK, 1), REF(BRICK, 2)
    RED_1ST = [
        ((BRICK_1[i] <= 0.0) or (BRICK_2[i] >= BRICK_1[i])) and (BRICK[i] > BRICK_1[i])
        if (_is_num(BRICK_1[i]) and _is_num(BRICK_2[i]))
        else False
        for i in range(n)
    ]

    CROSS_ST_LT = CROSS(ST_T1, LT_T1)
    CROSS_LT_ST = CROSS(LT_T1, ST_T1)
    C_DAYS = BARSLAST(CROSS_ST_LT)
    WAIVER = [
        (_is_num(C_DAYS[i]) and 0.0 <= C_DAYS[i] <= 30.0 and _gt(ST_T1[i], LT_T1[i]))
        or _gt(ST_T1[i], LT_T1[i] * 1.03)
        for i in range(n)
    ]
    LT_T1_1 = REF(LT_T1, 1)
    LT_DIR = [1] * n
    for i in range(n):
        if i + 1 > 114 and _is_num(LT_T1_1[i]):
            LT_DIR[i] = 1 if LT_T1[i] > LT_T1_1[i] else -1
    LT_DIR_1 = REF(LT_DIR, 1)
    LT_DIR_CHG = [(LT_DIR[i] != LT_DIR_1[i]) if _is_num(LT_DIR_1[i]) else False for i in range(n)]
    CNT_LTCHG30 = COUNT(LT_DIR_CHG, 30)
    LT_FILTER = [(c30 <= 2) or WAIVER[i] for i, c30 in enumerate(CNT_LTCHG30)]

    HHV_H20, LLV_L20 = HHV(h, 20), LLV(l, 20)
    HIGH_POS = [_gt(_div_nan(HHV_H20[i] - LLV_L20[i], LLV_L20[i], 100.0), 15.0) for i in range(n)]
    VOL_BIG = [_gt(v[i], VM5[i] * 1.3) or _gt(v[i], VM10[i] * 1.5) for i in range(n)]
    BAD_DUMP = [
        (_gt(BODY_D[i], 6.0) or _gt(-1.0 * CHG_D[i], 5.5)) and VOL_BIG[i] and HIGH_POS[i]
        for i in range(n)
    ]
    DUMP_DAY = BARSLAST(BAD_DUMP)
    CNT_BD10 = COUNT(BAD_DUMP, 10)
    COOL_OFF = [10.0 if c10 >= 2 else 5.0 for c10 in CNT_BD10]
    DUMP_NEVER = 1e6 if SAFE_ON_NEVER_DUMP else NAN
    DDAY = [DUMP_DAY[i] if _is_num(DUMP_DAY[i]) else DUMP_NEVER for i in range(n)]
    IN_REV = [COOL_OFF[i] <= DDAY[i] <= 15.0 for i in range(n)]
    SHAPE_OK = [_lte(AMP_D[i], 10.0) and -4.0 <= CHG_D[i] <= 4.0 for i in range(n)]
    M5 = MA(c, 5)
    M5_1 = REF(M5, 1)
    CG_OK = [
        _gt(c[i], M5[i]) or _gte(M5[i], M5_1[i])
        or (_is_num(M5[i]) and M5[i] != 0.0 and abs(c[i] - M5[i]) / M5[i] * 100.0 < 1.5)
        for i in range(n)
    ]
    SAFE_MODE = [
        (DDAY[i] >= COOL_OFF[i]) and ((SHAPE_OK[i] and CG_OK[i]) if IN_REV[i] else True)
        for i in range(n)
    ]
    SW_H, SW_L = HHV(h, 30), LLV(l, 30)
    SW_UP = [_div_nan(SW_H[i] - SW_L[i], SW_L[i], 100.0) for i in range(n)]
    CUR_DD = [_div_nan(SW_H[i] - l[i], SW_H[i], 100.0) for i in range(n)]
    FLAT_Z = [_gt(SW_UP[i], 40.0) and _lt(_div_nan(CUR_DD[i], SW_UP[i] + 0.001, 1.0), 0.35) for i in range(n)]
    HLTH_SPC = [FLAT_Z[i] or (_lte(SW_UP[i], 40.0) and _lt(CUR_DD[i], 20.0)) for i in range(n)]
    V_SHRINK = [_lt(VM3i, VM10[i]) for i, VM3i in enumerate(B["VM3"])]
    ENV_OK = [
        _gt(ST_T1[i], LT_T1[i]) and _gte(c[i], LT_T1[i] * 0.95) and _gt(CHG_D[i], -3.0)
        and SAFE_MODE[i] and V_SHRINK[i] and HLTH_SPC[i] and LT_FILTER[i]
        for i in range(n)
    ]
    LLV_V10 = LLV(v, 10)
    PHYS_OK = [(_lte(v[i], LLV_V10[i] * 1.1) and _lt(abs(BODY_D[i]), 3.7)) or V_SHRINK[i] for i in range(n)]

    POS = [cd if cd > 0.0 else 0.0 for cd in B["C_DIFF"]]
    ABSD = [abs(cd) if _is_num(cd) else NAN for cd in B["C_DIFF"]]
    SMA_POS, SMA_ABS = SMA(POS, 6, 1), SMA(ABSD, 6, 1)
    RSI6 = [_div_nan(SMA_POS[i], SMA_ABS[i], 100.0) for i in range(n)]
    LLV_J8 = LLV(J, 8)
    J_HIS = [(_lt(LLV_J8[i], 30.0)) if FLAT_Z[i] else (_lt(LLV_J8[i], 22.0)) for i in range(n)]
    J_CUR = [(_lt(J[i], 35.0)) if FLAT_Z[i] else (_lt(J[i], 30.0)) for i in range(n)]
    RSI6_1 = REF(RSI6, 1)

    B1_Y = [
        ENV_OK[i] and _lt(J[i], 16.0) and _gt(RSI6[i], RSI6_1[i]) and c[i] > o[i] and _lte(CHG_D[i], 4.0)
        for i in range(n)
    ]
    B1_W = [
        ENV_OK[i] and _lt(J[i], 16.0) and PHYS_OK[i] and (not B1_Y[i]) and _lte(CHG_D[i], 4.0)
        for i in range(n)
    ]

    # 吸筹形态 B1_Q
    JC_P2 = VALUEWHEN(CROSS_ST_LT, c)
    MAX_P2 = [NAN] * n
    run: Optional[float] = None
    for i in range(n):
        if CROSS_ST_LT[i]:
            run = h[i]
        elif run is not None and _is_num(h[i]):
            run = h[i] if h[i] > run else run
        if run is not None:
            MAX_P2[i] = run
    V_1 = REF(v, 1)
    DOUBLE_V = [
        (_gte(v[i], _mul(V_1[i], 1.9)) or _gte(v[i], _mul(VM5[i], 2.0))) and c[i] > o[i]
        for i in range(n)
    ]
    BL_V2 = VALUEWHEN(DOUBLE_V, v)
    YIN_L2 = [(c[i] < o[i]) or (c[i] < REF_C[i]) for i in range(n)]
    CNT_CROSS60 = COUNT([CROSS_ST_LT[i] or CROSS_LT_ST[i] for i in range(n)], 60)
    CNT_DV30 = COUNT(DOUBLE_V, 30)
    YIN_BL = [YIN_L2[i] and _is_num(BL_V2[i]) and _gte(v[i], BL_V2[i]) for i in range(n)]
    CNT_YIN_BL10 = COUNT(YIN_BL, 10)
    YIN_VOL = [YIN_L2[i] and _gt(v[i], _mul(VM10[i], 1.2)) for i in range(n)]
    CNT_YIN_VOL10 = COUNT(YIN_VOL, 10)
    ACCUM_BASE = [
        _gt(ST_T1[i], LT_T1[i]) and _lte(CNT_CROSS60[i], 3)
        and _lt(_div_nan(c[i] - JC_P2[i], JC_P2[i], 100.0), 40.0)
        and _lt(_div_nan(MAX_P2[i] - c[i], MAX_P2[i], 100.0), 22.0)
        and _gt(c[i], LT_T1[i] * 0.95) and _lt(c[i], LT_T1[i] * 1.15)
        and _gte(CNT_DV30[i], 2)
        and _eq(CNT_YIN_BL10[i], 0)
        and _lt(CNT_YIN_VOL10[i], 2)
        and V_SHRINK[i] and _lt(J[i], 16.0) and SAFE_MODE[i] and _lte(CHG_D[i], 4.0)
        for i in range(n)
    ]
    ACCUM_BASE_1 = REF(ACCUM_BASE, 1)
    CNT_ACC15 = COUNT([x is True for x in ACCUM_BASE_1], 15)
    J_1 = REF(J, 1)
    ACCUM_BLOCK = [_gt(CNT_ACC15[i], 0) and _gt(J[i], J_1[i]) for i in range(n)]
    B1_Q = [
        ACCUM_BASE[i] and (not B1_Y[i]) and (not B1_W[i]) and (not ACCUM_BLOCK[i])
        for i in range(n)
    ]
    TOP_RES = [
        ENV_OK[i] and RED_1ST[i]
        and ((J_CUR[i] and J_HIS[i] and _gt(RSI6[i], RSI6_1[i]) and c[i] > o[i])
             or (J_CUR[i] and J_HIS[i] and PHYS_OK[i]))
        and _lte(CHG_D[i], 4.0)
        for i in range(n)
    ]
    return dict(B1_Y=B1_Y, B1_W=B1_W, B1_Q=B1_Q, TOP_RES=TOP_RES)


# ============================================================ 信号 2：B2 / B3 / B4
def compute_b234(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
) -> Dict[str, List[bool]]:
    _ = l
    n = len(c)
    PCT = B["CHG_D"]
    J_V = B["J"]
    J_V_1, J_V_2 = REF(J_V, 1), REF(J_V, 2)
    J_UP = [_gt(J_V[i], J_V_1[i]) for i in range(n)]
    J_TURN_UP = [J_UP[i] and _lte(J_V_1[i], J_V_2[i]) for i in range(n)]
    UP_DAYS = BARSLAST(J_TURN_UP)
    SHAKE = [_lt(abs(PCT[i]), 5.05) for i in range(n)]
    PT_1 = REF(PCT, 1)
    PRE_OK = [_lt(PT_1[i], 3.7) and _lt(J_V_1[i], 39.0) for i in range(n)]
    UP_SHADOW = [h[i] - max(c[i], o[i]) for i in range(n)]
    REF_C = B["REF_C"]
    EF_BODY = [c[i] - min(o[i], REF_C[i]) if _is_num(REF_C[i]) else NAN for i in range(n)]
    K_SHAPE = [_lte(UP_SHADOW[i], EF_BODY[i]) and c[i] > REF_C[i] for i in range(n)]

    DAYS_L = BARSCOUNT(c)
    IS_NEW = [d <= 114 for d in DAYS_L]
    ST_L = B["ST_T1"]
    LT_R = B["LT_T1"]
    C_DAYS = BARSLAST(CROSS(ST_L, LT_R))
    HONEYMOON = [_is_num(C_DAYS[i]) and 0.0 <= C_DAYS[i] <= 30.0 and _gt(ST_L[i], LT_R[i]) for i in range(n)]
    BREAKAWAY = [_gt(ST_L[i], LT_R[i] * 1.03) for i in range(n)]
    LT_R_1 = REF(LT_R, 1)
    LT_DIR = [1] * n
    for i in range(n):
        if DAYS_L[i] > 114 and _is_num(LT_R_1[i]):
            LT_DIR[i] = 1 if LT_R[i] >= LT_R_1[i] * 0.9999 else -1
    LT_DIR_1 = REF(LT_DIR, 1)
    FLIP_C = COUNT([(LT_DIR[i] != LT_DIR_1[i]) if _is_num(LT_DIR_1[i]) else False for i in range(n)], 30)
    LT_STABLE = [_lte(FLIP_C[i], 2) for i in range(n)]
    SUPPORT = [_gte(c[i], LT_R[i] * 0.95) for i in range(n)]
    TR_OK = [
        IS_NEW[i] or HONEYMOON[i] or BREAKAWAY[i]
        or (_gt(ST_L[i], LT_R[i]) and _gt(c[i], LT_R[i]) and LT_STABLE[i] and SUPPORT[i])
        for i in range(n)
    ]
    ABOVE_LT = [True if IS_NEW[i] else _gt(c[i], LT_R[i]) for i in range(n)]
    V_1 = REF(v, 1)
    RAW_B2 = [
        _gte(PCT[i], 3.7) and _gt(v[i], V_1[i]) and K_SHAPE[i] and PRE_OK[i]
        and J_UP[i] and TR_OK[i] and ABOVE_LT[i]
        for i in range(n)
    ]
    B2 = [False] * n
    for i in range(n):
        if RAW_B2[i] and _is_num(UP_DAYS[i]):
            w = int(UP_DAYS[i]) + 1
            lo = max(0, i - w + 1)
            B2[i] = sum(1 for k in range(lo, i + 1) if RAW_B2[k]) == 1
    B2_1 = REF(B2, 1)
    B3 = [
        B2_1[i] is True and SHAKE[i] and _lte(v[i], V_1[i] * 0.9)
        and J_UP[i] and TR_OK[i] and ABOVE_LT[i]
        for i in range(n)
    ]
    B4 = [
        B2_1[i] is True and SHAKE[i] and _gt(v[i], V_1[i] * 0.9) and _lte(v[i], V_1[i] * 1.3)
        and J_UP[i] and TR_OK[i] and ABOVE_LT[i]
        for i in range(n)
    ]
    return dict(B2=B2, B3=B3, B4=B4)


# ============================================================ 信号 3：单针（黄金针 / 白金针）
def compute_needle(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
) -> Dict[str, Any]:
    _ = (o, h, v, B)
    n = len(c)
    LLV_L3, LLV_L21 = LLV(l, 3), LLV(l, 21)
    HHV_C3, HHV_C21 = HHV(c, 3), HHV(c, 21)
    SHORT = [_div_nan(c[i] - LLV_L3[i], HHV_C3[i] - LLV_L3[i], 100.0) for i in range(n)]
    LONG = [_div_nan(c[i] - LLV_L21[i], HHV_C21[i] - LLV_L21[i], 100.0) for i in range(n)]
    COND1 = [_gte(LONG[i], 79.0) and _lte(SHORT[i], 30.0) for i in range(n)]
    COND2 = [_gt(LONG[i] - SHORT[i], 58.0) and _gt(LONG[i], 70.0) for i in range(n)]
    C3 = COUNT([_lt(SHORT[i], 70.0) for i in range(n)], 5)
    E6 = EVERY([_gt(LONG[i], 80.0) for i in range(n)], 6)
    COND3 = [_gte(C3[i], 3) and E6[i] and _lt(SHORT[i], 70.0) for i in range(n)]
    C4 = COUNT([_lt(SHORT[i], 60.0) for i in range(n)], 3)
    E4 = EVERY([_gt(LONG[i], 80.0) for i in range(n)], 4)
    COND4 = [_gte(C4[i], 2) and E4[i] and _lt(SHORT[i], 60.0) for i in range(n)]
    C12 = [COND1[i] or COND2[i] for i in range(n)]
    C12_1 = REF(C12, 1)
    COND5 = [C12_1[i] is True and _gt(LONG[i], 75.0) and _lt(SHORT[i], 50.0) for i in range(n)]
    C6 = COUNT([_lt(SHORT[i], 75.0) for i in range(n)], 8)
    E9 = EVERY([_gt(LONG[i], 85.0) for i in range(n)], 9)
    COND6 = [_gte(C6[i], 4) and E9[i] and _lt(SHORT[i], 60.0) for i in range(n)]
    A_GOLD = [COND1[i] or COND2[i] for i in range(n)]
    B_WHITE = [COND3[i] or COND4[i] or COND5[i] or COND6[i] for i in range(n)]
    return dict(A_GOLD=A_GOLD, B_WHITE=B_WHITE, SHORT=SHORT, LONG=LONG)


# ============================================================ 信号 4：动能（MOM）
def compute_momentum(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    B: Dict[str, List[float]],
    float_mktcap_yi: Sequence[float],
) -> Dict[str, List[bool]]:
    n = len(c)
    REF_C = B["REF_C"]
    REFV = REF(v, 1)
    PCT = B["CHG_D"]
    IS_YANG = [c[i] > o[i] and c[i] > REF_C[i] for i in range(n)]
    MAX_OC = [max(o[i], c[i]) for i in range(n)]
    MIN_OC = [min(o[i], c[i]) for i in range(n)]
    DAY_RANGE = [max(h[i] - l[i], 0.001) for i in range(n)]
    UP_SHADOW = [(h[i] - MAX_OC[i]) / DAY_RANGE[i] for i in range(n)]
    DN_SHADOW = [(MIN_OC[i] - l[i]) / DAY_RANGE[i] for i in range(n)]
    SHADOW_RATIO = [_div_nan(h[i] - c[i], max(h[i] - min(o[i], REF_C[i]), 0.001), 1.0) for i in range(n)]
    SHADOW_COEF = [((0.70 - SHADOW_RATIO[i]) * 1.3) if IS_YANG[i] else 1.0 for i in range(n)]
    VOL_RATIO = [_div_nan(v[i], max(REFV[i], 1.0), 1.0) for i in range(n)]
    DIFF = B["C_DIFF"]
    SMA1 = SMA([max(DIFF[i], 0.0) if _is_num(DIFF[i]) else NAN for i in range(n)], 3, 1)
    SMA2 = SMA([abs(DIFF[i]) if _is_num(DIFF[i]) else NAN for i in range(n)], 3, 1)
    RSI3 = [_div_nan(SMA1[i], max(SMA2[i], 0.001), 100.0) for i in range(n)]
    KDJ_J = B["J"]
    KDJ_1 = REF(KDJ_J, 1)
    RSI3_1 = REF(RSI3, 1)
    N1 = [KDJ_J[i] - KDJ_1[i] if _is_num(KDJ_1[i]) else NAN for i in range(n)]
    N2 = [RSI3[i] - RSI3_1[i] if _is_num(RSI3_1[i]) else NAN for i in range(n)]

    def _vb(i: int) -> float:
        vr = VOL_RATIO[i]
        if not (IS_YANG[i] and _is_num(vr) and vr >= 2.5):
            return 1.0
        if vr >= 6.0:
            return 1.2
        return 1.0 + (1.2 - 1.0) / (6.0 - 2.5) * (vr - 2.5)

    VOL_BONUS = [_vb(i) for i in range(n)]
    BASE_MOM = [
        ((N1[i] + N2[i]) / 2.0) * SHADOW_COEF[i] * VOL_BONUS[i]
        if _is_num(N1[i]) and _is_num(N2[i])
        else NAN
        for i in range(n)
    ]
    N1_1, N2_1 = REF(N1, 1), REF(N2, 1)
    X_DIFF = [
        (N1[i] + N2[i]) - (N1_1[i] + N2_1[i])
        if _is_num(N1_1[i]) and _is_num(N2_1[i])
        else NAN
        for i in range(n)
    ]
    X_MOM = [
        (X_DIFF[i] / 2.0) * SHADOW_COEF[i] * VOL_BONUS[i]
        if (IS_YANG[i] and _is_num(X_DIFF[i]) and X_DIFF[i] > 0.0)
        else 0.0
        for i in range(n)
    ]
    RET_MEAN = MA(PCT, 45)
    RET_STD = STD(PCT, 45)
    RET_Z = [_div_nan(PCT[i] - RET_MEAN[i], RET_STD[i], 1.0) if _gt(RET_STD[i], 0.0) else 0.0 for i in range(n)]
    VOL_MEAN = MA(v, 45)
    LLV_L20, HHV_H20 = LLV(l, 20), HHV(h, 20)
    TOP_PROX = [_div_nan(h[i] - LLV_L20[i], HHV_H20[i] - LLV_L20[i] + 0.001, 1.0) for i in range(n)]
    IS_TRUE_GREEN = [(o[i] > c[i]) and (c[i] < REF_C[i]) for i in range(n)]
    IS_FAKE_GREEN = [(o[i] > c[i]) and _gte(c[i], REF_C[i]) for i in range(n)]
    VR = [_div_nan(v[i], max(VOL_MEAN[i], 1.0), 1.0) for i in range(n)]
    FLOW1 = [TOP_PROX[i] * VR[i] * max(0.0, -RET_Z[i]) if IS_TRUE_GREEN[i] else 0.0 for i in range(n)]
    FLOW2 = [
        (TOP_PROX[i] * VR[i] * ((o[i] - c[i]) / REF_C[i] * 100.0) * 0.5)
        if (IS_FAKE_GREEN[i] and _is_num(REF_C[i]) and REF_C[i] != 0.0)
        else 0.0
        for i in range(n)
    ]
    FS = [FLOW1[i] + FLOW2[i] for i in range(n)]
    OVERHEAD_V20 = REF(SUM(FS, 20), 1)
    NORM_J = [_clamp((KDJ_1[i] - 19.0) / 11.0) for i in range(n)]
    NORM_RSI = [_clamp((RSI3_1[i] - 29.0) / 11.0) for i in range(n)]
    NORM_RETZ = [_clamp((RET_Z[i] - 2.5) / 0.7) for i in range(n)]
    NORM_V20 = [_clamp((OVERHEAD_V20[i] - 2.0) / 8.0) for i in range(n)]
    NORM_BONUS = [_clamp((VOL_RATIO[i] - 5.0) / 5.0) for i in range(n)]
    VISUAL = [
        BASE_MOM[i] + 15.0 * NORM_BONUS[i]
        - (20.0 * NORM_J[i] + 30.0 * NORM_RSI[i] + 35.0 * NORM_V20[i] + 10.0 * NORM_RETZ[i]) + 10.0
        if _is_num(BASE_MOM[i])
        else NAN
        for i in range(n)
    ]
    MASK_A = [_gte(VISUAL[i], 35.0) and _gte(BASE_MOM[i], 25.0) for i in range(n)]
    MASK_B = [_gte(VISUAL[i], 20.0) and _lt(VISUAL[i], 35.0) and _gte(BASE_MOM[i], 45.0) for i in range(n)]
    MASK_C = [_lt(VISUAL[i], 20.0) and _gte(BASE_MOM[i], 65.0) for i in range(n)]
    MASK_D = [_gte(X_MOM[i], 45.0) and _lte(BASE_MOM[i], 20.0) for i in range(n)]
    HARD = [
        _lt(UP_SHADOW[i], 0.30) and _lt(DN_SHADOW[i], 0.35)
        and _gte(PCT[i], 3.0) and _gte(RET_Z[i], 0.8)
        for i in range(n)
    ]
    LIUTONG = [_gt(float_mktcap_yi[i], 40.0) if _is_num(float_mktcap_yi[i]) else False for i in range(n)]
    XG = [
        IS_YANG[i] and HARD[i] and LIUTONG[i]
        and (MASK_A[i] or MASK_B[i] or MASK_C[i] or MASK_D[i])
        for i in range(n)
    ]
    return dict(MOM=XG)


# ============================================================ 信号 5：周线 B1
def compute_weekly(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    float_mktcap_yi: Sequence[float],
) -> Dict[str, Any]:
    _ = (o, v)
    n = len(c)
    if n < 114:
        return dict(WEEK_B1=False, _short=n)
    BAI = EMA(EMA(c, 10), 10)
    MA14, MA28, MA57, MA114 = MA(c, 14), MA(c, 28), MA(c, 57), MA(c, 114)
    HUANG = [
        (MA14[i] + MA28[i] + MA57[i] + MA114[i]) / 4.0
        if (MA14[i] == MA14[i] and MA28[i] == MA28[i] and MA57[i] == MA57[i] and MA114[i] == MA114[i])
        else NAN
        for i in range(n)
    ]
    HUANG_1 = REF(HUANG, 1)
    ANGLE = [
        math.degrees(math.atan((HUANG[i] / HUANG_1[i] - 1.0) * 100.0))
        if _is_num(HUANG_1[i]) and HUANG_1[i] != 0.0 and _is_num(HUANG[i])
        else NAN
        for i in range(n)
    ]
    LLV_L9, HHV_H9 = LLV(l, 9), HHV(h, 9)
    RSV = [_div_nan(c[i] - LLV_L9[i], HHV_H9[i] - LLV_L9[i], 100.0) for i in range(n)]
    K = SMA(RSV, 3, 1)
    D = SMA(K, 3, 1)
    J = [3.0 * K[i] - 2.0 * D[i] if _is_num(K[i]) else NAN for i in range(n)]
    BAI_UP = [_gt(BAI[i], HUANG[i]) for i in range(n)]
    PRICE_UP = [_gt(c[i], HUANG[i]) for i in range(n)]
    J_OS = [_lt(J[i], 0.0) for i in range(n)]
    A20 = COUNT([_gt(ANGLE[i], 20.0) for i in range(n)], 20)
    A10 = COUNT([_gt(ANGLE[i], 20.0) for i in range(n)], 10)
    ANGLE_DENSE = [_gte(A20[i], 16) or _gte(A10[i], 8) for i in range(n)]
    MC = [_gte(float_mktcap_yi[i], 200.0) if _is_num(float_mktcap_yi[i]) else False for i in range(n)]
    sig = BAI_UP[-1] and PRICE_UP[-1] and J_OS[-1] and ANGLE_DENSE[-1] and MC[-1]
    return dict(WEEK_B1=bool(sig), _short=n)


# ============================================================ 单票总入口（同日互斥去重）
def eval_stock_last(
    o: Sequence[float],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    v: Sequence[float],
    float_mktcap_yi: Sequence[float],
    *,
    weekly_bars: Optional[Tuple[Sequence[float], ...]] = None,
) -> Tuple[List[str], float, float, Dict[str, List[float]]]:
    """评估最后一根 K 线命中的全部经典信号，返回 `(sigs, nd_short, nd_long, B)`。

    同日互斥去重规则（消除徽标重叠）：
      - B1 组   : B1_Y > B1_W > TOP_RES > B1_Q（同日最多取 1 个）
      - 单针组  : A_GOLD > B_WHITE（同日最多取 1 个）
      - 砖形图组: ZHU_P > ZHU_O > ZHU_W（同日最多取 1 个，0 绿砖）
    """
    B = base_vars(o, h, l, c, v)
    brick_series = compute_brick_series(h, l, c)
    b1 = compute_b1(o, h, l, c, v, B, brick_series=brick_series)
    b234 = compute_b234(o, h, l, c, v, B)
    nd = compute_needle(o, h, l, c, v, B)

    sigs: List[str] = []
    # 1. B1 严格同日互斥去重
    for k in ("B1_Y", "B1_W", "TOP_RES", "B1_Q"):
        if b1[k][-1]:
            sigs.append(k)
            break

    # 2. B2 / B3 / B4
    for k in ("B2", "B3", "B4"):
        if b234[k][-1]:
            sigs.append(k)

    # 3. 单针严格同日互斥去重
    if nd["A_GOLD"][-1]:
        sigs.append("A_GOLD")
    elif nd["B_WHITE"][-1]:
        sigs.append("B_WHITE")

    # 4. 动能（末日精确短路，未满足阳线/涨幅>=3%/市值>40亿直接跳过 STD 计算）
    if (
        len(c) >= 2
        and c[-1] > o[-1]
        and _gte(B["CHG_D"][-1], 3.0)
        and _gt(float_mktcap_yi[-1], 40.0)
    ):
        if compute_momentum(o, h, l, c, v, B, float_mktcap_yi)["MOM"][-1]:
            sigs.append("MOM")

    # 5. 砖形图三档互斥（0 绿砖）
    zsig = compute_brick_last(h, l, c, v, B, brick_series)
    if zsig:
        sigs.append(zsig)

    # 6. 周线 B1
    if weekly_bars is not None:
        wo, wh, wl, wc, wv, wmc = weekly_bars
        if compute_weekly(wo, wh, wl, wc, wv, wmc).get("WEEK_B1"):
            sigs.append("WEEK_B1")

    nd_short = nd["SHORT"][-1] if nd["SHORT"] else NAN
    nd_long = nd["LONG"][-1] if nd["LONG"] else NAN
    return sigs, nd_short, nd_long, B
