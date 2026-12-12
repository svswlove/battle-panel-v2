# -*- coding: utf-8 -*-
"""AMV v9 核心递推引擎（纯 Python 标准库实现）。

口径定义（与私有正本 `v9_base/params_v9.json` & `amv_store.py` 逐字一致）：
  - 半衰期 `H = 8.75`（交易日）
  - 换手幂次 `P = 1.0`
  - 校准系数 `K = 1.0122611396835115`（供与第三方总盘校准参考；核心递推本身为无量纲有界演进）
  - 冷启初值 `INIT_RATIO = 0.5`（首日活跃股本初值 = 0.5 × 当日流通股本）

单股单日递推（`step_one_day_scalar`）：
  - 若停牌或数据缺失（`close <= 0` 或 `vol_shares < 0` 或 `sh <= 0` 或非有限数）：
      冻结：`alive` / `prev_sh` 不变，当日 `stock_amv` 写 `NULL`，对板块/全市场贡献 `0.0`。
  - 否则：
      `decay = 0.5 ** (day_frac / H)`
      `alive0 = INIT_RATIO * sh`（冷启）或 `alive_prev`（续算）
      `to = min(max(vol_shares / sh, 0.0), 1.0) ** P`
      `prev_eff = prev_sh`（若有效且 > 0）否则 `sh`
      `dead = max(prev_eff - alive0, 0.0)`
      `alive = min(max(alive0 * decay + to * dead, 0.0), sh)`
      `contrib = close * alive`（单位：元）

市场范围约定：
  - `stock_amv` 保留全 A（含北交所 43/83/87/92），供个股 K 线与四态判定读取；
  - 板块与全市场汇总（`daily_total` / `sector_daily` / `stock_top` / `board_flow`）剔除北交所（`agg_weight = 0.0`）；
  - `daily_total = sum(L2 板块 AMV)`，保证 `sum(L2 share) == 1.0`。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- v9 口径常量（唯一源）
H: float = 8.75
P: float = 1.0
K: float = 1.0122611396835115
INIT_RATIO: float = 0.5

ENGINE_TAG: str = "v9 死筹源有界递推（开源版，h=8.75/p=1.0）"
CALIBER_TAG: str = "AMV v9 活跃市值（开源引擎）"

BJ_PREFIXES: Tuple[str, ...] = ("43", "83", "87", "92")
HS_A_PREFIXES: Tuple[str, ...] = ("00", "30", "60", "68")


def is_bj(code6: str) -> bool:
    """是否北交所股票（6 位代码以 43/83/87/92 开头）。"""
    c = str(code6 or "").strip()
    return len(c) == 6 and c.startswith(BJ_PREFIXES)


def is_hs_a(code6: str) -> bool:
    """是否沪深 A 股（6 位数字，以 00/30/60/68 开头）。"""
    c = str(code6 or "").strip()
    return len(c) == 6 and c.isdigit() and c.startswith(HS_A_PREFIXES)


def _is_finite_num(v: Optional[float]) -> bool:
    return v is not None and math.isfinite(float(v))


def step_one_day_scalar(
    alive_prev: Optional[float],
    prev_sh: Optional[float],
    close: Optional[float],
    vol_shares: Optional[float],
    sh: Optional[float],
    *,
    day_frac: float = 1.0,
    h: float = H,
    p: float = P,
    init_ratio: float = INIT_RATIO,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """单只股票单日 AMV v9 标量递推。

    返回 `(alive_next, sh_next, contrib_yuan)`：
      - 若停牌/缺数，返回 `(alive_prev, prev_sh, None)`（状态冻结，`stock_amv` 写 NULL）。
      - 否则返回 `(alive, sh, close * alive)`。
    """
    if (
        not _is_finite_num(close)
        or not _is_finite_num(vol_shares)
        or not _is_finite_num(sh)
    ):
        return alive_prev, prev_sh, None

    c_val = float(close)  # type: ignore[arg-type]
    v_val = float(vol_shares)  # type: ignore[arg-type]
    s_val = float(sh)  # type: ignore[arg-type]
    if c_val <= 0.0 or v_val < 0.0 or s_val <= 0.0:
        return alive_prev, prev_sh, None

    decay = 0.5 ** (float(day_frac) / float(h))
    if alive_prev is None or not math.isfinite(float(alive_prev)):
        alive0 = float(init_ratio) * s_val
    else:
        alive0 = float(alive_prev)

    tr = v_val / s_val
    to_clamped = min(max(tr, 0.0), 1.0)
    to = to_clamped if p == 1.0 else (to_clamped ** float(p))

    if prev_sh is not None and math.isfinite(float(prev_sh)) and float(prev_sh) > 0.0:
        prev_eff = float(prev_sh)
    else:
        prev_eff = s_val

    dead = max(prev_eff - alive0, 0.0)
    alive = alive0 * decay + to * dead
    if alive < 0.0:
        alive = 0.0
    elif alive > s_val:
        alive = s_val

    return alive, s_val, c_val * alive


def run_v9_recursion(
    dates: Sequence[str],
    stocks: Sequence[str],
    kline_by_date: Dict[str, Dict[str, Tuple[float, float]]],
    float_shares: Dict[str, float],
    boards: Dict[str, Dict[str, Tuple[str, List[str]]]],
    *,
    init_state: Optional[Dict[str, Tuple[Optional[float], Optional[float]]]] = None,
    history_shares: Optional[Dict[Tuple[str, str], List[Optional[float]]]] = None,
    prev_closes: Optional[Dict[str, float]] = None,
    prev_board_close: Optional[Dict[str, float]] = None,
    amount_by_date: Optional[Dict[str, Dict[str, float]]] = None,
    names: Optional[Dict[str, str]] = None,
    top_k: int = 10,
    h: float = H,
    p: float = P,
    init_ratio: float = INIT_RATIO,
) -> Dict[str, Any]:
    """按交易日升序运行 AMV v9 全量或增量递推。

    参数
        dates            : 交易日升序列表（'YYYY-MM-DD'）
        stocks           : 6 位股票代码列表（可含北交所；北交所写 stock_amv，不参与板块/大盘求和）
        kline_by_date    : `{date: {code6: (close, vol_shares)}}`（不复权收盘价，成交量单位=股）
        float_shares     : `{code6: float_shares}`（流通股本，单位=股）
        boards           : `{level: {board_code: (board_name, [member_code6, ...])}}`
        init_state       : 增量续算起点 `{code6: (alive_prev, prev_sh)}`
        history_shares   : 增量续算前序份额历史 `{(level, board_code): [share_t-k, ..., share_t-1]}`
                           （至少保留前 20 个交易日，确保跨边界 d1/d5/d20 与全量重算完全一致）
        prev_closes      : 增量续算前一日个股收盘价 `{code6: close}`（用于 `board_flow` 等权涨跌幅）
        prev_board_close : 增量续算前一日板块等权收盘基点 `{board_code: close}`
        amount_by_date   : 可选 `{date: {code6: amount_yuan}}`（用于 `stock_top.amt` / `board_flow.amt`）
        names            : 可选 `{code6: stock_name}`（用于 `stock_top`）
        top_k            : 每个板块每日保留前 K 大活跃市值贡献股（默认 10）

    返回 dict:
        daily_total    : [(date, total_yuan), ...]
        sector_daily   : [(date, level, code, name, amv, share, rank, d1, d5, d20), ...]
        stock_amv      : [(date, stock, amv_or_none), ...]
        stock_state    : [(stock, latest_date, alive, sh), ...]
        stock_top      : [(date, sector_code, stock_code, stock_name, amt, contrib, rank), ...]
        board_flow     : [(date, board_code, main_net, main_pct, close, pct,
                           flow_em, flow_em_pct, flow_calc, flow_main, o, h, l, amt), ...]
        state_map      : {code6: (alive, sh)}
    """
    stock_list = list(dict.fromkeys(str(s).strip() for s in stocks if s))
    stock_names = names or {}

    # 预过滤每个板块的非北交所成员（agg_weight = 0.0 for BJ）
    board_members: Dict[str, List[Tuple[str, str, List[str]]]] = {}
    for level, bmap in boards.items():
        items: List[Tuple[str, str, List[str]]] = []
        for bcode in sorted(bmap.keys()):
            bname, raw_members = bmap[bcode]
            clean_members = [m for m in raw_members if not is_bj(m)]
            items.append((bcode, bname, clean_members))
        board_members[level] = items

    # 递推状态初始化
    alive_map: Dict[str, Optional[float]] = {}
    sh_map: Dict[str, Optional[float]] = {}
    if init_state:
        for s, (al, ps) in init_state.items():
            alive_map[s] = al
            sh_map[s] = ps

    last_close: Dict[str, float] = dict(prev_closes or {})
    board_close: Dict[str, float] = dict(prev_board_close or {})
    amt_dates = amount_by_date or {}

    # 份额历史缓冲：key = (level, code) -> list[Optional[float]]
    share_hist: Dict[Tuple[str, str], List[Optional[float]]] = {}
    if history_shares:
        for k, vals in history_shares.items():
            share_hist[k] = list(vals)

    daily_total_rows: List[Tuple[str, float]] = []
    sector_daily_rows: List[Tuple[str, str, str, str, float, float, int, Optional[float], Optional[float], Optional[float]]] = []
    stock_amv_rows: List[Tuple[str, str, Optional[float]]] = []
    stock_top_rows: List[Tuple[str, str, str, str, float, float, int]] = []
    board_flow_rows: List[Tuple[Any, ...]] = []

    last_date: Optional[str] = None

    for d in dates:
        last_date = d
        day_kline = kline_by_date.get(d) or {}
        day_contrib: Dict[str, float] = {}
        day_pct: Dict[str, float] = {}

        for s in stock_list:
            bar = day_kline.get(s)
            sh = float_shares.get(s)
            if bar is None:
                al_next, ps_next, contrib = step_one_day_scalar(
                    alive_map.get(s), sh_map.get(s), None, None, sh,
                    h=h, p=p, init_ratio=init_ratio,
                )
            else:
                close_v, vol_v = bar
                al_next, ps_next, contrib = step_one_day_scalar(
                    alive_map.get(s), sh_map.get(s), close_v, vol_v, sh,
                    h=h, p=p, init_ratio=init_ratio,
                )
                if _is_finite_num(close_v) and float(close_v) > 0.0:
                    prev_c = last_close.get(s)
                    if prev_c is not None and prev_c > 0.0:
                        day_pct[s] = (float(close_v) / prev_c - 1.0) * 100.0
                    last_close[s] = float(close_v)

            alive_map[s] = al_next
            sh_map[s] = ps_next
            stock_amv_rows.append((d, s, contrib))
            if contrib is not None and not is_bj(s):
                day_contrib[s] = contrib

        # 汇总各层级板块 AMV
        level_amvs: Dict[str, List[Tuple[str, str, float, List[str]]]] = {}
        for level, items in board_members.items():
            lvl_list: List[Tuple[str, str, float, List[str]]] = []
            for bcode, bname, members in items:
                bamv = 0.0
                for m in members:
                    c_m = day_contrib.get(m)
                    if c_m is not None:
                        bamv += c_m
                lvl_list.append((bcode, bname, bamv, members))
            level_amvs[level] = lvl_list

        # daily_total = sum(L2 AMV)，保证 sum(L2 share) == 1.0；若无 L2 则退回全市场非 BJ 求和
        if "L2" in level_amvs and level_amvs["L2"]:
            total_day = sum(x[2] for x in level_amvs["L2"])
        else:
            total_day = sum(day_contrib.values())
        daily_total_rows.append((d, total_day))

        # 生成 sector_daily / stock_top / board_flow
        day_amts = amt_dates.get(d) or {}
        seen_top_codes = set()
        seen_flow_codes = set()
        for level, lvl_list in level_amvs.items():
            ordered = sorted(lvl_list, key=lambda x: (-x[2], x[0]))
            for rank_idx, (bcode, bname, bamv, members) in enumerate(ordered, start=1):
                share = (bamv / total_day) if total_day > 0.0 else 0.0
                hist_key = (level, bcode)
                hist = share_hist.setdefault(hist_key, [])
                n_prev = len(hist)
                d1 = (share - hist[n_prev - 1]) if (n_prev >= 1 and hist[n_prev - 1] is not None) else None
                d5 = (share - hist[n_prev - 5]) if (n_prev >= 5 and hist[n_prev - 5] is not None) else None
                d20 = (share - hist[n_prev - 20]) if (n_prev >= 20 and hist[n_prev - 20] is not None) else None
                hist.append(share)

                sector_daily_rows.append((d, level, bcode, bname, bamv, share, rank_idx, d1, d5, d20))

                if top_k > 0 and bamv > 0.0 and bcode not in seen_top_codes:
                    seen_top_codes.add(bcode)
                    contribs = [(day_contrib[m], m) for m in members if m in day_contrib and day_contrib[m] > 0.0]
                    contribs.sort(key=lambda x: (-x[0], x[1]))
                    for r_i, (c_val, m_code) in enumerate(contribs[:top_k], start=1):
                        m_amt = float(day_amts[m_code]) if m_code in day_amts else c_val
                        stock_top_rows.append((
                            d, bcode, m_code,
                            stock_names.get(m_code, m_code),
                            m_amt,
                            c_val,
                            r_i,
                        ))

                # board_flow：生产表同构（date, board_code, ..., close, pct, ..., amt）
                if bcode not in seen_flow_codes:
                    seen_flow_codes.add(bcode)
                    pcts = [day_pct[m] for m in members if m in day_pct]
                    prev_bc = board_close.get(bcode, 1000.0)
                    if pcts:
                        avg_pct = sum(pcts) / len(pcts)
                        cur_bc = prev_bc * (1.0 + avg_pct / 100.0)
                        pct_out: Optional[float] = round(avg_pct, 4)
                    else:
                        cur_bc = prev_bc
                        pct_out = None
                    board_close[bcode] = cur_bc
                    b_amt_vals = [day_amts[m] for m in members if m in day_amts]
                    b_amt = sum(b_amt_vals) if b_amt_vals else None
                    board_flow_rows.append((
                        d, bcode,
                        None, None,          # main_net, main_pct（私盘 L2 不公开）
                        round(cur_bc, 6),    # close（等权合成收盘基点）
                        pct_out,             # pct（等权日涨跌幅 %）
                        None, None, None, None,  # flow_em, flow_em_pct, flow_calc, flow_main
                        None, None, None,    # o, h, l
                        b_amt,               # amt（成分股当日成交额之和，元）
                    ))

    stock_state_rows: List[Tuple[str, str, Optional[float], Optional[float]]] = []
    if last_date is not None:
        for s in stock_list:
            al = alive_map.get(s)
            ps = sh_map.get(s)
            if al is not None or ps is not None:
                stock_state_rows.append((s, last_date, al, ps))

    return {
        "daily_total": daily_total_rows,
        "sector_daily": sector_daily_rows,
        "stock_amv": stock_amv_rows,
        "stock_state": stock_state_rows,
        "stock_top": stock_top_rows,
        "board_flow": board_flow_rows,
        "state_map": {s: (alive_map.get(s), sh_map.get(s)) for s in stock_list},
    }
