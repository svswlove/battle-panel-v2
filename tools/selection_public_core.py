# -*- coding: utf-8 -*-
"""tools/selection_public_core.py · 公用版经典规则选股核心公式（纯 Python 标准库）。"""
from __future__ import annotations

from collections import deque
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

NAN, SAFE_ON_NEVER_DUMP = float("nan"), True
_is_num = lambda x: x == x
_clamp = lambda x: min(max(x, 0.0), 1.0) if x == x else NAN
_gt = lambda a, b: a == a and b == b and a > b
_gte = lambda a, b: a == a and b == b and a >= b
_lt = lambda a, b: a == a and b == b and a < b
_lte = lambda a, b: a == a and b == b and a <= b
_eq = lambda a, b: a == a and a == b
_mul = lambda a, b: a * b if a == a else NAN
_div_nan = lambda a, b, scale: (a / b * scale) if (a == a and b == b and b != 0.0) else NAN
DIV = lambda a, b, zero=NAN: (a / b) if (b not in (0, None)) and a == a and b == b else zero
REF = lambda x, k: [NAN] * min(k, len(x)) + list(x[:-k]) if k > 0 else list(x)
BARSCOUNT = lambda x: list(range(1, len(x) + 1))

def _roll_sum_cnt(x: Sequence[float], n: int, as_mean: bool) -> List[float]:
    out, s, cnt = [NAN] * len(x), 0.0, 0
    for i, v in enumerate(x):
        if v == v:
            s, cnt = s + v, cnt + 1
        if i >= n and x[i - n] == x[i - n]:
            s, cnt = s - x[i - n], cnt - 1
        if i >= n - 1 and (not as_mean or cnt > 0):
            out[i] = (s / cnt) if as_mean else s
    return out

MA = lambda x, n: _roll_sum_cnt(x, n, True)
SUM = lambda x, n: _roll_sum_cnt(x, n, False)

def _ewm(x: Sequence[float], alpha: float) -> List[float]:
    out, y, beta = [NAN] * len(x), NAN, 1.0 - alpha
    for i, v in enumerate(x):
        if v == v:
            y = out[i] = v if y != y else alpha * v + beta * y
    return out

EMA = lambda x, n: _ewm(x, 2.0 / (n + 1.0))
SMA = lambda x, n, m: _ewm(x, float(m) / float(n))

def _extrema_dq(x: Sequence[float], n: int, is_max: bool) -> List[float]:
    out = [NAN] * len(x)
    if n <= 0:
        cur = NAN
        for i, v in enumerate(x):
            if v == v and (cur != cur or (v > cur if is_max else v < cur)):
                cur = v
            out[i] = cur
        return out
    dq: deque[Tuple[int, float]] = deque()
    for i, v in enumerate(x):
        while dq and dq[0][0] < i - n + 1:
            dq.popleft()
        if v == v:
            while dq and (dq[-1][1] <= v if is_max else dq[-1][1] >= v):
                dq.pop()
            dq.append((i, v))
        if dq:
            out[i] = dq[0][1]
    return out

HHV = lambda x, n: _extrema_dq(x, n, True)
LLV = lambda x, n: _extrema_dq(x, n, False)

def STD(x: Sequence[float], n: int) -> List[float]:
    out = [NAN] * len(x)
    for i in range(n - 1, len(x)):
        if (k := len(seg := [v for v in x[i - n + 1 : i + 1] if v == v])) >= 2:
            mean = sum(seg) / k
            out[i] = math.sqrt(sum((v - mean) ** 2 for v in seg) / (k - 1))
    return out

def CROSS(a: Sequence[float], b: Sequence[float]) -> List[bool]:
    return [False] + [(ai == ai and bi == bi and ap == ap and bp == bp and ai > bi and ap <= bp) for ai, bi, ap, bp in zip(a[1:], b[1:], a[:-1], b[:-1])] if a else []

def COUNT(cond: Sequence[bool], n: int) -> List[int]:
    out, s = [0] * len(cond), 0
    for i, c in enumerate(cond):
        s = out[i] = s + int(bool(c)) - (int(bool(cond[i - n])) if i >= n else 0)
    return out

EVERY = lambda cond, n: [c == n for c in COUNT(cond, n)]

def BARSLAST(cond: Sequence[bool]) -> List[float]:
    out, last = [NAN] * len(cond), -1
    for i, c in enumerate(cond):
        if c:
            last = i
        if last >= 0:
            out[i] = float(i - last)
    return out

def VALUEWHEN(cond: Sequence[bool], x: Sequence[float]) -> List[float]:
    out, val = [NAN] * len(cond), NAN
    for i, c in enumerate(cond):
        if c and x[i] == x[i]:
            val = x[i]
        out[i] = val
    return out

def _lt_line(c: Sequence[float]) -> List[float]:
    return [(a + b + d + e) / 4.0 if (a == a and b == b and d == d and e == e) else NAN for a, b, d, e in zip(MA(c, 14), MA(c, 28), MA(c, 57), MA(c, 114))]

def _lt_flip_count(lt: Sequence[float], tol: float = 1.0) -> List[int]:
    lt1 = REF(lt, 1)
    d = [1 if not (i + 1 > 114 and _is_num(lt1[i])) else (1 if (lt[i] >= lt1[i] * tol if tol < 1.0 else lt[i] > lt1[i]) else -1) for i in range(len(lt))]
    d1 = REF(d, 1)
    return COUNT([(d[i] != d1[i]) if _is_num(d1[i]) else False for i in range(len(lt))], 30)

def base_vars(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float]) -> Dict[str, List[float]]:
    n, REF_C = len(c), REF(c, 1)
    C_DIFF = [c[i] - REF_C[i] if _is_num(REF_C[i]) else NAN for i in range(n)]
    HHV_H9, LLV_L9 = HHV(h, 9), LLV(l, 9)
    RSV = [_div_nan(c[i] - LLV_L9[i], (HHV_H9[i] - LLV_L9[i] + 0.001) if _is_num(HHV_H9[i]) else NAN, 100.0) for i in range(n)]
    K = SMA(RSV, 3, 1)
    D = SMA(K, 3, 1)
    return dict(REF_C=REF_C, C_DIFF=C_DIFF, CHG_D=[_div_nan(C_DIFF[i], REF_C[i], 100.0) for i in range(n)], AMP_D=[_div_nan(h[i] - l[i], REF_C[i], 100.0) for i in range(n)], BODY_D=[_div_nan(o[i] - c[i], REF_C[i], 100.0) for i in range(n)], VM3=MA(v, 3), VM5=MA(v, 5), VM10=MA(v, 10), ST_T1=EMA(EMA(c, 10), 10), LT_T1=_lt_line(c), RSV=RSV, K=K, D=D, J=[3.0 * K[i] - 2.0 * D[i] if _is_num(K[i]) else NAN for i in range(n)])

def compute_brick_series(h: Sequence[float], l: Sequence[float], c: Sequence[float]) -> List[float]:
    if not (n := len(c)):
        return []
    HHV_H4, LLV_L4 = HHV(h, 4), LLV(l, 4)
    HL4 = [(HHV_H4[i] - LLV_L4[i] + 0.001) if (_is_num(HHV_H4[i]) and _is_num(LLV_L4[i])) else NAN for i in range(n)]
    VAR2A = SMA([_div_nan(HHV_H4[i] - c[i], HL4[i], 100.0) - 90.0 for i in range(n)], 4, 1)
    VAR5A = SMA(SMA([_div_nan(c[i] - LLV_L4[i], HL4[i], 100.0) for i in range(n)], 6, 1), 6, 1)
    return [((v5 - v2) - 4.0) if (v5 == v5 and v2 == v2 and (v5 - v2) > 4.0) else 0.0 for v5, v2 in zip(VAR5A, VAR2A)]

pick_brick_sig = lambda p, o, w: "ZHU_P" if p else ("ZHU_O" if o else ("ZHU_W" if w else None))

def _win_extreme(x: Sequence[float], i: int, n: float, fn: Any) -> float:
    if not _is_num(n) or n <= 0:
        return NAN
    return fn(seg) if (seg := [v for v in x[max(0, i - int(n) + 1) : i + 1] if v == v]) else NAN

def compute_brick(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]], brick_series: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    _ = o
    n, ST_RAW, LT = len(c), B["ST_T1"], B["LT_T1"]
    BRICK = list(brick_series) if brick_series is not None else compute_brick_series(h, l, c)
    BR_1, BR_2, BR_3 = REF(BRICK, 1), REF(BRICK, 2), REF(BRICK, 3)
    today_red = [(BRICK[i] - BR_1[i]) if _is_num(BR_1[i]) else NAN for i in range(n)]
    yest_green = [(BR_2[i] - BR_1[i]) if (_is_num(BR_2[i]) and _is_num(BR_1[i])) else NAN for i in range(n)]
    yest_is_green = [_is_num(BR_1[i]) and _is_num(BR_2[i]) and ((BR_1[i] < BR_2[i]) or (BR_1[i] == 0.0 and BR_2[i] > 0.0)) for i in range(n)]
    today_is_red = [_is_num(BR_1[i]) and BRICK[i] > BR_1[i] for i in range(n)]
    reversal = [today_is_red[i] and yest_is_green[i] and _is_num(today_red[i]) and _is_num(yest_green[i]) and today_red[i] >= yest_green[i] * 0.66 and today_red[i] > 0.0 for i in range(n)]
    trend_up = [_gt(ST_RAW[i], LT[i]) and _gte(c[i], ST_RAW[i]) for i in range(n)]
    hhv15 = HHV(h, 15)
    bl = BARSLAST([_is_num(hhv15[i]) and h[i] >= hhv15[i] - 1e-12 for i in range(n)])
    adj = [(bl[i - 1] + 1.0) if (i >= 1 and _is_num(bl[i - 1])) else NAN for i in range(n)]
    rng_hi, rng_lo = REF([_win_extreme(h, i, adj[i], max) for i in range(n)], 1), REF([_win_extreme(l, i, adj[i], min) for i in range(n)], 1)
    amp = [_div_nan(rng_hi[i] - rng_lo[i], rng_lo[i] + 0.001, 100.0) for i in range(n)]
    st_sup = [(ST_RAW[i - 1] * 0.97) if (i >= 1 and _is_num(ST_RAW[i - 1])) else NAN for i in range(n)]
    zhu_p = [trend_up[i] and reversal[i] and _is_num(adj[i]) and 3.0 <= adj[i] <= 12.0 and _lt(amp[i], 20.0) and _gte(rng_lo[i], st_sup[i]) for i in range(n)]
    v1, v2, c1, c2, h1 = REF(v, 1), REF(v, 2), REF(c, 1), REF(c, 2), REF(h, 1)
    zhu_o = [trend_up[i] and _is_num(BR_2[i]) and _is_num(BR_3[i]) and BR_2[i] >= BR_3[i] and BR_2[i] > 0.0 and _lt(BR_1[i], BR_2[i]) and _lt(v1[i], v2[i]) and _is_num(c1[i]) and _gt(c2[i], 0.0) and c1[i] / c2[i] >= 0.92 and today_is_red[i] and (_gt(c[i], h1[i]) or (_gt(c1[i], 0.0) and c[i] / c1[i] > 1.04)) for i in range(n)]
    return dict(ZHU_P=zhu_p, ZHU_O=zhu_o, ZHU_W=list(reversal), BRICK=BRICK)

def compute_brick_last(h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]], brick_series: Sequence[float]) -> Optional[str]:
    if len(c) < 4 or not (brick_series[-1] > brick_series[-2]):
        return None
    r = compute_brick(c, h, l, c, v, B, brick_series=brick_series)
    return pick_brick_sig(r["ZHU_P"][-1], r["ZHU_O"][-1], r["ZHU_W"][-1])

def compute_b1(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]], brick_series: Optional[Sequence[float]] = None) -> Dict[str, List[bool]]:
    n = len(c)
    REF_C, CHG_D, AMP_D, BODY_D, VM5, VM10, ST_T1, LT_T1, J = (B[k] for k in ("REF_C", "CHG_D", "AMP_D", "BODY_D", "VM5", "VM10", "ST_T1", "LT_T1", "J"))
    BRICK = list(brick_series) if brick_series is not None else compute_brick_series(h, l, c)
    BRICK_1, BRICK_2 = REF(BRICK, 1), REF(BRICK, 2)
    RED_1ST = [((BRICK_1[i] <= 0.0 or BRICK_2[i] >= BRICK_1[i]) and BRICK[i] > BRICK_1[i]) if (_is_num(BRICK_1[i]) and _is_num(BRICK_2[i])) else False for i in range(n)]
    CROSS_ST_LT, CROSS_LT_ST = CROSS(ST_T1, LT_T1), CROSS(LT_T1, ST_T1)
    C_DAYS = BARSLAST(CROSS_ST_LT)
    WAIVER = [(_is_num(C_DAYS[i]) and 0.0 <= C_DAYS[i] <= 30.0 and _gt(ST_T1[i], LT_T1[i])) or _gt(ST_T1[i], LT_T1[i] * 1.03) for i in range(n)]
    LT_FILTER = [(c30 <= 2) or WAIVER[i] for i, c30 in enumerate(_lt_flip_count(LT_T1, 1.0))]
    HHV_H20, LLV_L20 = HHV(h, 20), LLV(l, 20)
    BAD_DUMP = [(_gt(BODY_D[i], 6.0) or _gt(-CHG_D[i], 5.5)) and (_gt(v[i], VM5[i] * 1.3) or _gt(v[i], VM10[i] * 1.5)) and _gt(_div_nan(HHV_H20[i] - LLV_L20[i], LLV_L20[i], 100.0), 15.0) for i in range(n)]
    DUMP_DAY, CNT_BD10 = BARSLAST(BAD_DUMP), COUNT(BAD_DUMP, 10)
    COOL_OFF, DUMP_NEVER = [10.0 if c10 >= 2 else 5.0 for c10 in CNT_BD10], (1e6 if SAFE_ON_NEVER_DUMP else NAN)
    DDAY, M5 = [DUMP_DAY[i] if _is_num(DUMP_DAY[i]) else DUMP_NEVER for i in range(n)], MA(c, 5)
    M5_1 = REF(M5, 1)
    SAFE_MODE = [(DDAY[i] >= COOL_OFF[i]) and ((_lte(AMP_D[i], 10.0) and -4.0 <= CHG_D[i] <= 4.0 and (_gt(c[i], M5[i]) or _gte(M5[i], M5_1[i]) or (_is_num(M5[i]) and M5[i] != 0.0 and abs(c[i] - M5[i]) / M5[i] * 100.0 < 1.5))) if (COOL_OFF[i] <= DDAY[i] <= 15.0) else True) for i in range(n)]
    SW_H, SW_L = HHV(h, 30), LLV(l, 30)
    SW_UP, CUR_DD = [_div_nan(SW_H[i] - SW_L[i], SW_L[i], 100.0) for i in range(n)], [_div_nan(SW_H[i] - l[i], SW_H[i], 100.0) for i in range(n)]
    FLAT_Z, V_SHRINK = [_gt(SW_UP[i], 40.0) and _lt(_div_nan(CUR_DD[i], SW_UP[i] + 0.001, 1.0), 0.35) for i in range(n)], [_lt(B["VM3"][i], VM10[i]) for i in range(n)]
    ENV_OK = [_gt(ST_T1[i], LT_T1[i]) and _gte(c[i], LT_T1[i] * 0.95) and _gt(CHG_D[i], -3.0) and SAFE_MODE[i] and V_SHRINK[i] and (FLAT_Z[i] or (_lte(SW_UP[i], 40.0) and _lt(CUR_DD[i], 20.0))) and LT_FILTER[i] for i in range(n)]
    LLV_V10 = LLV(v, 10)
    PHYS_OK = [(_lte(v[i], LLV_V10[i] * 1.1) and _lt(abs(BODY_D[i]), 3.7)) or V_SHRINK[i] for i in range(n)]
    SMA_POS, SMA_ABS = SMA([cd if cd > 0.0 else 0.0 for cd in B["C_DIFF"]], 6, 1), SMA([abs(cd) if _is_num(cd) else NAN for cd in B["C_DIFF"]], 6, 1)
    RSI6 = [_div_nan(SMA_POS[i], SMA_ABS[i], 100.0) for i in range(n)]
    RSI6_1, LLV_J8 = REF(RSI6, 1), LLV(J, 8)
    J_HIS, J_CUR = [_lt(LLV_J8[i], 30.0 if FLAT_Z[i] else 22.0) for i in range(n)], [_lt(J[i], 35.0 if FLAT_Z[i] else 30.0) for i in range(n)]
    B1_Y = [ENV_OK[i] and _lt(J[i], 16.0) and _gt(RSI6[i], RSI6_1[i]) and c[i] > o[i] and _lte(CHG_D[i], 4.0) for i in range(n)]
    B1_W = [ENV_OK[i] and _lt(J[i], 16.0) and PHYS_OK[i] and (not B1_Y[i]) and _lte(CHG_D[i], 4.0) for i in range(n)]
    JC_P2, MAX_P2, run = VALUEWHEN(CROSS_ST_LT, c), [NAN] * n, None
    for i in range(n):
        run = h[i] if CROSS_ST_LT[i] else (max(run, h[i]) if (run is not None and _is_num(h[i])) else run)
        if run is not None:
            MAX_P2[i] = run
    V_1 = REF(v, 1)
    DOUBLE_V = [(_gte(v[i], _mul(V_1[i], 1.9)) or _gte(v[i], _mul(VM5[i], 2.0))) and c[i] > o[i] for i in range(n)]
    BL_V2, YIN_L2 = VALUEWHEN(DOUBLE_V, v), [(c[i] < o[i]) or (c[i] < REF_C[i]) for i in range(n)]
    CNT_CROSS60, CNT_DV30 = COUNT([CROSS_ST_LT[i] or CROSS_LT_ST[i] for i in range(n)], 60), COUNT(DOUBLE_V, 30)
    CNT_YIN_BL10, CNT_YIN_VOL10 = COUNT([YIN_L2[i] and _is_num(BL_V2[i]) and _gte(v[i], BL_V2[i]) for i in range(n)], 10), COUNT([YIN_L2[i] and _gt(v[i], _mul(VM10[i], 1.2)) for i in range(n)], 10)
    ACCUM_BASE = [_gt(ST_T1[i], LT_T1[i]) and _lte(CNT_CROSS60[i], 3) and _lt(_div_nan(c[i] - JC_P2[i], JC_P2[i], 100.0), 40.0) and _lt(_div_nan(MAX_P2[i] - c[i], MAX_P2[i], 100.0), 22.0) and _gt(c[i], LT_T1[i] * 0.95) and _lt(c[i], LT_T1[i] * 1.15) and _gte(CNT_DV30[i], 2) and _eq(CNT_YIN_BL10[i], 0) and _lt(CNT_YIN_VOL10[i], 2) and V_SHRINK[i] and _lt(J[i], 16.0) and SAFE_MODE[i] and _lte(CHG_D[i], 4.0) for i in range(n)]
    CNT_ACC15, J_1 = COUNT([x is True for x in REF(ACCUM_BASE, 1)], 15), REF(J, 1)
    B1_Q = [ACCUM_BASE[i] and (not B1_Y[i]) and (not B1_W[i]) and not (_gt(CNT_ACC15[i], 0) and _gt(J[i], J_1[i])) for i in range(n)]
    TOP_RES = [ENV_OK[i] and RED_1ST[i] and J_CUR[i] and J_HIS[i] and ((_gt(RSI6[i], RSI6_1[i]) and c[i] > o[i]) or PHYS_OK[i]) and _lte(CHG_D[i], 4.0) for i in range(n)]
    return dict(B1_Y=B1_Y, B1_W=B1_W, B1_Q=B1_Q, TOP_RES=TOP_RES)

def compute_b234(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]]) -> Dict[str, List[bool]]:
    _ = l
    n, PCT, J_V, REF_C, ST_L, LT_R = len(c), B["CHG_D"], B["J"], B["REF_C"], B["ST_T1"], B["LT_T1"]
    J_V_1, J_V_2, PT_1, V_1 = REF(J_V, 1), REF(J_V, 2), REF(PCT, 1), REF(v, 1)
    J_UP = [_gt(J_V[i], J_V_1[i]) for i in range(n)]
    UP_DAYS = BARSLAST([J_UP[i] and _lte(J_V_1[i], J_V_2[i]) for i in range(n)])
    SHAKE, PRE_OK = [_lt(abs(PCT[i]), 5.05) for i in range(n)], [_lt(PT_1[i], 3.7) and _lt(J_V_1[i], 39.0) for i in range(n)]
    K_SHAPE = [_lte(h[i] - max(c[i], o[i]), c[i] - min(o[i], REF_C[i]) if _is_num(REF_C[i]) else NAN) and c[i] > REF_C[i] for i in range(n)]
    IS_NEW, C_DAYS, FLIP_C = [i < 114 for i in range(n)], BARSLAST(CROSS(ST_L, LT_R)), _lt_flip_count(LT_R, 0.9999)
    TR_OK = [IS_NEW[i] or (_is_num(C_DAYS[i]) and 0.0 <= C_DAYS[i] <= 30.0 and _gt(ST_L[i], LT_R[i])) or _gt(ST_L[i], LT_R[i] * 1.03) or (_gt(ST_L[i], LT_R[i]) and _gt(c[i], LT_R[i]) and _lte(FLIP_C[i], 2) and _gte(c[i], LT_R[i] * 0.95)) for i in range(n)]
    ABOVE_LT = [True if IS_NEW[i] else _gt(c[i], LT_R[i]) for i in range(n)]
    RAW_B2 = [_gte(PCT[i], 3.7) and _gt(v[i], V_1[i]) and K_SHAPE[i] and PRE_OK[i] and J_UP[i] and TR_OK[i] and ABOVE_LT[i] for i in range(n)]
    B2 = [bool(RAW_B2[i] and _is_num(UP_DAYS[i]) and sum(1 for k in range(max(0, i - int(UP_DAYS[i])), i + 1) if RAW_B2[k]) == 1) for i in range(n)]
    B2_1 = REF(B2, 1)
    B3 = [B2_1[i] is True and SHAKE[i] and _lte(v[i], V_1[i] * 0.9) and J_UP[i] and TR_OK[i] and ABOVE_LT[i] for i in range(n)]
    B4 = [B2_1[i] is True and SHAKE[i] and _gt(v[i], V_1[i] * 0.9) and _lte(v[i], V_1[i] * 1.3) and J_UP[i] and TR_OK[i] and ABOVE_LT[i] for i in range(n)]
    return dict(B2=B2, B3=B3, B4=B4)

def compute_needle(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]]) -> Dict[str, Any]:
    _ = (o, h, v, B)
    n, LLV_L3, LLV_L21, HHV_C3, HHV_C21 = len(c), LLV(l, 3), LLV(l, 21), HHV(c, 3), HHV(c, 21)
    SHORT = [_div_nan(c[i] - LLV_L3[i], HHV_C3[i] - LLV_L3[i], 100.0) for i in range(n)]
    LONG = [_div_nan(c[i] - LLV_L21[i], HHV_C21[i] - LLV_L21[i], 100.0) for i in range(n)]
    A_GOLD = [(_gte(LONG[i], 79.0) and _lte(SHORT[i], 30.0)) or (_gt(LONG[i] - SHORT[i], 58.0) and _gt(LONG[i], 70.0)) for i in range(n)]
    C3, E6 = COUNT([_lt(s, 70.0) for s in SHORT], 5), EVERY([_gt(x, 80.0) for x in LONG], 6)
    C4, E4 = COUNT([_lt(s, 60.0) for s in SHORT], 3), EVERY([_gt(x, 80.0) for x in LONG], 4)
    C6, E9, A_GOLD_1 = COUNT([_lt(s, 75.0) for s in SHORT], 8), EVERY([_gt(x, 85.0) for x in LONG], 9), REF(A_GOLD, 1)
    B_WHITE = [(_gte(C3[i], 3) and E6[i] and _lt(SHORT[i], 70.0)) or (_gte(C4[i], 2) and E4[i] and _lt(SHORT[i], 60.0)) or (A_GOLD_1[i] is True and _gt(LONG[i], 75.0) and _lt(SHORT[i], 50.0)) or (_gte(C6[i], 4) and E9[i] and _lt(SHORT[i], 60.0)) for i in range(n)]
    return dict(A_GOLD=A_GOLD, B_WHITE=B_WHITE, SHORT=SHORT, LONG=LONG)

def compute_momentum(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], B: Dict[str, List[float]], float_mktcap_yi: Sequence[float]) -> Dict[str, List[bool]]:
    n, REF_C, PCT, DIFF, KDJ_J, REFV = len(c), B["REF_C"], B["CHG_D"], B["C_DIFF"], B["J"], REF(v, 1)
    IS_YANG, DAY_RANGE = [c[i] > o[i] and c[i] > REF_C[i] for i in range(n)], [max(h[i] - l[i], 0.001) for i in range(n)]
    UP_SHADOW, DN_SHADOW = [(h[i] - max(o[i], c[i])) / DAY_RANGE[i] for i in range(n)], [(min(o[i], c[i]) - l[i]) / DAY_RANGE[i] for i in range(n)]
    SHADOW_COEF = [((0.70 - _div_nan(h[i] - c[i], max(h[i] - min(o[i], REF_C[i]), 0.001), 1.0)) * 1.3) if IS_YANG[i] else 1.0 for i in range(n)]
    VOL_RATIO = [_div_nan(v[i], max(REFV[i], 1.0), 1.0) for i in range(n)]
    SMA1, SMA2 = SMA([max(d, 0.0) if _is_num(d) else NAN for d in DIFF], 3, 1), SMA([abs(d) if _is_num(d) else NAN for d in DIFF], 3, 1)
    RSI3 = [_div_nan(SMA1[i], max(SMA2[i], 0.001), 100.0) for i in range(n)]
    KDJ_1, RSI3_1 = REF(KDJ_J, 1), REF(RSI3, 1)
    N1, N2 = [KDJ_J[i] - KDJ_1[i] if _is_num(KDJ_1[i]) else NAN for i in range(n)], [RSI3[i] - RSI3_1[i] if _is_num(RSI3_1[i]) else NAN for i in range(n)]
    VOL_BONUS = [1.0 if not (IS_YANG[i] and _gte(VOL_RATIO[i], 2.5)) else (1.2 if VOL_RATIO[i] >= 6.0 else 1.0 + 0.2 / 3.5 * (VOL_RATIO[i] - 2.5)) for i in range(n)]
    BASE_MOM = [((N1[i] + N2[i]) / 2.0) * SHADOW_COEF[i] * VOL_BONUS[i] if _is_num(N1[i]) and _is_num(N2[i]) else NAN for i in range(n)]
    N1_1, N2_1 = REF(N1, 1), REF(N2, 1)
    X_DIFF = [(N1[i] + N2[i]) - (N1_1[i] + N2_1[i]) if _is_num(N1_1[i]) and _is_num(N2_1[i]) else NAN for i in range(n)]
    X_MOM = [(X_DIFF[i] / 2.0) * SHADOW_COEF[i] * VOL_BONUS[i] if (IS_YANG[i] and _gt(X_DIFF[i], 0.0)) else 0.0 for i in range(n)]
    RET_MEAN, RET_STD, VOL_MEAN, LLV_L20, HHV_H20 = MA(PCT, 45), STD(PCT, 45), MA(v, 45), LLV(l, 20), HHV(h, 20)
    RET_Z = [_div_nan(PCT[i] - RET_MEAN[i], RET_STD[i], 1.0) if _gt(RET_STD[i], 0.0) else 0.0 for i in range(n)]
    TOP_PROX, VR = [_div_nan(h[i] - LLV_L20[i], HHV_H20[i] - LLV_L20[i] + 0.001, 1.0) for i in range(n)], [_div_nan(v[i], max(VOL_MEAN[i], 1.0), 1.0) for i in range(n)]
    FS = [(TOP_PROX[i] * VR[i] * max(0.0, -RET_Z[i]) if (o[i] > c[i] and c[i] < REF_C[i]) else 0.0) + (TOP_PROX[i] * VR[i] * ((o[i] - c[i]) / REF_C[i] * 100.0) * 0.5 if (o[i] > c[i] and _gte(c[i], REF_C[i]) and _is_num(REF_C[i]) and REF_C[i] != 0.0) else 0.0) for i in range(n)]
    OVERHEAD_V20 = REF(SUM(FS, 20), 1)
    VISUAL = [BASE_MOM[i] + 15.0 * _clamp((VOL_RATIO[i] - 5.0) / 5.0) - (20.0 * _clamp((KDJ_1[i] - 19.0) / 11.0) + 30.0 * _clamp((RSI3_1[i] - 29.0) / 11.0) + 35.0 * _clamp((OVERHEAD_V20[i] - 2.0) / 8.0) + 10.0 * _clamp((RET_Z[i] - 2.5) / 0.7)) + 10.0 if _is_num(BASE_MOM[i]) else NAN for i in range(n)]
    XG = [IS_YANG[i] and _lt(UP_SHADOW[i], 0.30) and _lt(DN_SHADOW[i], 0.35) and _gte(PCT[i], 3.0) and _gte(RET_Z[i], 0.8) and _gt(float_mktcap_yi[i], 40.0) and ((_gte(VISUAL[i], 35.0) and _gte(BASE_MOM[i], 25.0)) or (_gte(VISUAL[i], 20.0) and _lt(VISUAL[i], 35.0) and _gte(BASE_MOM[i], 45.0)) or (_lt(VISUAL[i], 20.0) and _gte(BASE_MOM[i], 65.0)) or (_gte(X_MOM[i], 45.0) and _lte(BASE_MOM[i], 20.0))) for i in range(n)]
    return dict(MOM=XG)

def compute_weekly(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], float_mktcap_yi: Sequence[float]) -> Dict[str, Any]:
    _ = (o, v)
    if (n := len(c)) < 114:
        return dict(WEEK_B1=False, _short=n)
    BAI, HUANG = EMA(EMA(c, 10), 10), _lt_line(c)
    HUANG_1 = REF(HUANG, 1)
    ANGLE = [math.degrees(math.atan((HUANG[i] / HUANG_1[i] - 1.0) * 100.0)) if _is_num(HUANG_1[i]) and HUANG_1[i] != 0.0 and _is_num(HUANG[i]) else NAN for i in range(n)]
    LLV_L9, HHV_H9 = LLV(l, 9), HHV(h, 9)
    K = SMA([_div_nan(c[i] - LLV_L9[i], HHV_H9[i] - LLV_L9[i], 100.0) for i in range(n)], 3, 1)
    D = SMA(K, 3, 1)
    J_last, ang_gt20 = ((3.0 * K[-1] - 2.0 * D[-1]) if _is_num(K[-1]) else NAN), [_gt(a, 20.0) for a in ANGLE]
    return dict(WEEK_B1=bool(_gt(BAI[-1], HUANG[-1]) and _gt(c[-1], HUANG[-1]) and _lt(J_last, 0.0) and (COUNT(ang_gt20, 20)[-1] >= 16 or COUNT(ang_gt20, 10)[-1] >= 8) and _gte(float_mktcap_yi[-1], 200.0)), _short=n)

def eval_stock_last(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], v: Sequence[float], float_mktcap_yi: Sequence[float], *, weekly_bars: Optional[Tuple[Sequence[float], ...]] = None) -> Tuple[List[str], float, float, Dict[str, List[float]]]:
    B, brick_series = base_vars(o, h, l, c, v), compute_brick_series(h, l, c)
    b1, b234, nd = compute_b1(o, h, l, c, v, B, brick_series=brick_series), compute_b234(o, h, l, c, v, B), compute_needle(o, h, l, c, v, B)
    sigs = [k for k in ("B1_Y", "B1_W", "TOP_RES", "B1_Q") if b1[k][-1]][:1] + [k for k in ("B2", "B3", "B4") if b234[k][-1]] + (["A_GOLD"] if nd["A_GOLD"][-1] else (["B_WHITE"] if nd["B_WHITE"][-1] else []))
    if len(c) >= 2 and c[-1] > o[-1] and _gte(B["CHG_D"][-1], 3.0) and _gt(float_mktcap_yi[-1], 40.0) and compute_momentum(o, h, l, c, v, B, float_mktcap_yi)["MOM"][-1]:
        sigs.append("MOM")
    if (zsig := compute_brick_last(h, l, c, v, B, brick_series)):
        sigs.append(zsig)
    if weekly_bars is not None and compute_weekly(*weekly_bars).get("WEEK_B1"):
        sigs.append("WEEK_B1")
    return sigs, (nd["SHORT"][-1] if nd["SHORT"] else NAN), (nd["LONG"][-1] if nd["LONG"] else NAN), B
