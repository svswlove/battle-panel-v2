# -*- coding: utf-8 -*-
"""AMV v9 死筹源有界递推核心引擎（纯标准库，H=8.75 / P=1.0 / INIT_RATIO=0.5）。"""
from __future__ import annotations

import math
from typing import Any, Sequence

H, P, K, INIT_RATIO = 8.75, 1.0, 1.0122611396835115, 0.5
ENGINE_TAG = "v9 死筹源有界递推（开源版，h=8.75/p=1.0）"
CALIBER_TAG = "AMV v9 活跃市值（开源引擎）"
BJ_PREFIXES = ("43", "83", "87", "92")
HS_A_PREFIXES = ("00", "30", "60", "68")


def is_bj(code6: str) -> bool:
    c = str(code6 or "").strip()
    return len(c) == 6 and c.startswith(BJ_PREFIXES)


def is_hs_a(code6: str) -> bool:
    c = str(code6 or "").strip()
    return len(c) == 6 and c.isdigit() and c.startswith(HS_A_PREFIXES)


def _is_finite_num(v: float | None) -> bool:
    return v is not None and math.isfinite(float(v))


def step_one_day_scalar(
    alive_prev: float | None, prev_sh: float | None,
    close: float | None, vol_shares: float | None, sh: float | None,
    *, day_frac: float = 1.0, h: float = H, p: float = P, init_ratio: float = INIT_RATIO,
) -> tuple[float | None, float | None, float | None]:
    """单只股票单日 AMV v9 标量递推，返回 `(alive_next, sh_next, contrib_yuan)`。"""
    if not (_is_finite_num(close) and _is_finite_num(vol_shares) and _is_finite_num(sh)):
        return alive_prev, prev_sh, None
    c_val, v_val, s_val = float(close), float(vol_shares), float(sh)  # type: ignore[arg-type]
    if c_val <= 0.0 or v_val < 0.0 or s_val <= 0.0:
        return alive_prev, prev_sh, None

    decay = 0.5 ** (float(day_frac) / float(h))
    alive0 = float(alive_prev) if _is_finite_num(alive_prev) else float(init_ratio) * s_val
    to_c = min(max(v_val / s_val, 0.0), 1.0)
    to = to_c if p == 1.0 else (to_c ** float(p))
    prev_eff = float(prev_sh) if (_is_finite_num(prev_sh) and float(prev_sh) > 0.0) else s_val  # type: ignore[arg-type]
    alive = min(max(alive0 * decay + to * max(prev_eff - alive0, 0.0), 0.0), s_val)
    return alive, s_val, c_val * alive


def run_v9_recursion(
    dates: Sequence[str], stocks: Sequence[str],
    kline_by_date: dict[str, dict[str, tuple[float, float]]],
    float_shares: dict[str, float],
    boards: dict[str, dict[str, tuple[str, list[str]]]],
    *,
    init_state: dict[str, tuple[float | None, float | None]] | None = None,
    history_shares: dict[tuple[str, str], list[float | None]] | None = None,
    prev_closes: dict[str, float] | None = None,
    prev_board_close: dict[str, float] | None = None,
    amount_by_date: dict[str, dict[str, float]] | None = None,
    names: dict[str, str] | None = None,
    top_k: int = 10, h: float = H, p: float = P, init_ratio: float = INIT_RATIO,
) -> dict[str, Any]:
    """按交易日升序运行 AMV v9 全量或增量递推。"""
    stock_list = list(dict.fromkeys(str(s).strip() for s in stocks if s))
    stock_names, amt_dates = names or {}, amount_by_date or {}
    board_members = {
        lvl: [(bc, bmap[bc][0], [m for m in bmap[bc][1] if not is_bj(m)]) for bc in sorted(bmap)]
        for lvl, bmap in boards.items()
    }
    alive_map: dict[str, float | None] = {s: al for s, (al, _) in (init_state or {}).items()}
    sh_map: dict[str, float | None] = {s: ps for s, (_, ps) in (init_state or {}).items()}
    last_close, board_close = dict(prev_closes or {}), dict(prev_board_close or {})
    share_hist = {k: list(v) for k, v in (history_shares or {}).items()}

    daily_total_rows, sector_daily_rows, stock_amv_rows, stock_top_rows, board_flow_rows = [], [], [], [], []
    last_date: str | None = None

    for d in dates:
        last_date = d
        day_kline, day_contrib, day_pct = kline_by_date.get(d) or {}, {}, {}
        for s in stock_list:
            bar = day_kline.get(s)
            close_v, vol_v = bar if bar is not None else (None, None)
            al_next, ps_next, contrib = step_one_day_scalar(
                alive_map.get(s), sh_map.get(s), close_v, vol_v, float_shares.get(s),
                h=h, p=p, init_ratio=init_ratio,
            )
            if bar is not None and _is_finite_num(close_v) and float(close_v) > 0.0:  # type: ignore[arg-type]
                cv = float(close_v)  # type: ignore[arg-type]
                if (prev_c := last_close.get(s)) and prev_c > 0.0:
                    day_pct[s] = (cv / prev_c - 1.0) * 100.0
                last_close[s] = cv
            alive_map[s], sh_map[s] = al_next, ps_next
            stock_amv_rows.append((d, s, contrib))
            if contrib is not None and not is_bj(s):
                day_contrib[s] = contrib

        level_amvs = {
            lvl: [(bc, bn, sum(day_contrib.get(m, 0.0) for m in mems), mems) for bc, bn, mems in items]
            for lvl, items in board_members.items()
        }
        total_day = sum(x[2] for x in level_amvs["L2"]) if level_amvs.get("L2") else sum(day_contrib.values())
        daily_total_rows.append((d, total_day))

        day_amts = amt_dates.get(d) or {}
        seen_top, seen_flow = set(), set()
        for lvl, lvl_list in level_amvs.items():
            for rank_idx, (bc, bn, bamv, mems) in enumerate(sorted(lvl_list, key=lambda x: (-x[2], x[0])), 1):
                share = bamv / total_day if total_day > 0.0 else 0.0
                hist = share_hist.setdefault((lvl, bc), [])
                lag = lambda k: (share - hist[-k]) if len(hist) >= k and hist[-k] is not None else None
                d1, d5, d20 = lag(1), lag(5), lag(20)
                hist.append(share)
                sector_daily_rows.append((d, lvl, bc, bn, bamv, share, rank_idx, d1, d5, d20))

                if top_k > 0 and bamv > 0.0 and bc not in seen_top:
                    seen_top.add(bc)
                    contribs = sorted(((day_contrib[m], m) for m in mems if day_contrib.get(m, 0.0) > 0.0), key=lambda x: (-x[0], x[1]))
                    for r_i, (c_val, mc) in enumerate(contribs[:top_k], 1):
                        stock_top_rows.append((d, bc, mc, stock_names.get(mc, mc), float(day_amts.get(mc, c_val)), c_val, r_i))

                if bc not in seen_flow:
                    seen_flow.add(bc)
                    pcts = [day_pct[m] for m in mems if m in day_pct]
                    prev_bc = board_close.get(bc, 1000.0)
                    avg_pct = sum(pcts) / len(pcts) if pcts else None
                    cur_bc = prev_bc * (1.0 + avg_pct / 100.0) if avg_pct is not None else prev_bc
                    board_close[bc] = cur_bc
                    b_amts = [day_amts[m] for m in mems if m in day_amts]
                    board_flow_rows.append((
                        d, bc, None, None, round(cur_bc, 6), round(avg_pct, 4) if avg_pct is not None else None,
                        None, None, None, None, None, None, None, sum(b_amts) if b_amts else None,
                    ))

    stock_state_rows = [
        (s, last_date, alive_map.get(s), sh_map.get(s))
        for s in stock_list
        if last_date is not None and (alive_map.get(s) is not None or sh_map.get(s) is not None)
    ]
    return {
        "daily_total": daily_total_rows, "sector_daily": sector_daily_rows,
        "stock_amv": stock_amv_rows, "stock_state": stock_state_rows,
        "stock_top": stock_top_rows, "board_flow": board_flow_rows,
        "state_map": {s: (alive_map.get(s), sh_map.get(s)) for s in stock_list},
    }
