# -*- coding: utf-8 -*-
"""app/shared/arena_qfq.py · Agent Arena 统一前复权（QFQ）价格加载与跨日坐标对齐纯函数库。"""
from __future__ import annotations

import bisect
import contextlib
from typing import Any

_INDEX_PREFIXES: dict[str, tuple[str, ...]] = {
    "SH": ("000", "880", "930", "999"),
    "SZ": ("399",),
    "BJ": ("899",),
}


def norm_d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]
    return s if len(s) == 8 else ""


def _sf(v: Any) -> float | None:
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def is_index_or_breadth_code(ts_code: str) -> bool:
    code = str(ts_code or "").strip().upper()
    body, _, sfx = code.partition(".")
    return bool(body and sfx and body.startswith(_INDEX_PREFIXES.get(sfx, ())))


def reanchor_qfq(
    raw_px: float,
    s_d: float | None,
    b_d: float | None,
    s_anc: float | None = 1.0,
    b_anc: float | None = 0.0,
    *,
    decimals: int = 3,
) -> float:
    """按锚定日 (s_anc, b_anc) 计算前复权价格：raw * (s_d / s_anc) + (b_d - b_anc) / s_anc。"""
    sd = 1.0 if (s_d is None or float(s_d) <= 0) else float(s_d)
    bd = 0.0 if b_d is None else float(b_d)
    sa = 1.0 if (s_anc is None or float(s_anc) <= 0) else float(s_anc)
    ba = 0.0 if b_anc is None else float(b_anc)
    val = float(raw_px) * (sd / sa) + (bd - ba) / sa
    return round(val if val > 0 else float(raw_px) * (sd / sa), decimals)


def qfq_transform_for_date(bars: list[dict[str, Any]] | None, d8: str) -> tuple[float, float]:
    """从标的前复权日线序列提取指定交易日 d8 相对序列锚定日的仿射变换 (eff_scale, eff_offset)。"""
    if not bars:
        return 1.0, 0.0
    td = norm_d8(d8)
    if not td:
        last = bars[-1]
        return float(_sf(last.get("qfq_scale")) or 1.0), float(_sf(last.get("qfq_offset")) or 0.0)
    dates = [norm_d8(b.get("trade_date") or b.get("date")) for b in bars]
    idx = bisect.bisect_right(dates, td) - 1
    chosen = bars[idx] if idx >= 0 else bars[0]
    s = _sf(chosen.get("qfq_scale"))
    b = _sf(chosen.get("qfq_offset"))
    return (1.0 if (s is None or s <= 0) else float(s)), (0.0 if b is None else float(b))


def qfq_price_on_date(
    bars: list[dict[str, Any]] | None,
    d8: str,
    raw_px: float | None,
    *,
    decimals: int = 4,
) -> float | None:
    """将历史某日 d8 的实盘成交价/止损价/阈值映射到当前前复权坐标系（无除权时恒等返回原值）。"""
    if raw_px is None:
        return None
    px = _sf(raw_px)
    if px is None or px <= 0:
        return px
    eff_s, eff_b = qfq_transform_for_date(bars, d8)
    if abs(eff_s - 1.0) <= 1e-9 and abs(eff_b) <= 1e-9:
        return round(px, decimals)
    adj = px * eff_s + eff_b
    if adj <= 0:
        adj = px * eff_s
    return round(adj, decimals)


def load_qfq_bars_from_track_pool(
    ctx: Any,
    codes: list[str],
    *,
    min_date: str = "",
    max_date: str = "",
    anchor_date: str = "",
    decimals: int = 3,
) -> dict[str, list[dict[str, Any]]]:
    """从 track_pool.db 只读批量加载统一前复权（QFQ，锚定 anchor_date 或最新交易日）OHLCV 序列。"""
    clean = sorted({str(c or "").strip().upper() for c in codes if str(c or "").strip()})
    if not clean or ctx is None or not hasattr(ctx, "db_read"):
        return {}
    lo_d8, hi_d8, anc_d8 = norm_d8(min_date), norm_d8(max_date), norm_d8(anchor_date)
    out: dict[str, list[dict[str, Any]]] = {}
    with contextlib.suppress(Exception):
        conn = ctx.db_read("track_pool.db")
        try:
            k_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(kline)").fetchall()}
            if not {"ts_code", "trade_date", "close"}.issubset(k_cols):
                return {}
            f_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(factor)").fetchall()}
            has_factor = {"ts_code", "trade_date", "qfq_scale", "qfq_offset"}.issubset(f_cols)
            c_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(corp_action)").fetchall()}
            has_corp = {"ts_code", "event_date", "m", "c"}.issubset(c_cols)

            sel_o = "k.open" if "open" in k_cols else "k.close"
            sel_h = "k.high" if "high" in k_cols else "k.close"
            sel_l = "k.low" if "low" in k_cols else "k.close"
            sel_v = "k.vol" if "vol" in k_cols else ("k.volume" if "volume" in k_cols else "0")
            sel_amt = "k.amount" if "amount" in k_cols else "0"
            ph = ",".join("?" for _ in clean)
            params: list[Any] = list(clean)
            if has_factor:
                sql = (
                    f"SELECT k.ts_code, k.trade_date, {sel_o}, {sel_h}, {sel_l}, k.close, "
                    f"{sel_v}, {sel_amt}, f.qfq_scale, f.qfq_offset "
                    f"FROM kline k LEFT JOIN factor f ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date "
                    f"WHERE k.ts_code IN ({ph})"
                )
            else:
                sql = (
                    f"SELECT k.ts_code, k.trade_date, {sel_o}, {sel_h}, {sel_l}, k.close, "
                    f"{sel_v}, {sel_amt}, NULL, NULL FROM kline k WHERE k.ts_code IN ({ph})"
                )
            if lo_d8:
                sql += " AND k.trade_date >= ?"
                params.append(lo_d8)
            if hi_d8:
                sql += " AND k.trade_date <= ?"
                params.append(hi_d8)
            sql += " ORDER BY k.ts_code, k.trade_date ASC"
            raw_rows = conn.execute(sql, params).fetchall()
            if not raw_rows:
                return {}

            anchors: dict[str, tuple[float, float, str]] = {}
            if has_factor:
                for code in clean:
                    if is_index_or_breadth_code(code):
                        anchors[code] = (1.0, 0.0, "99991231")
                        continue
                    if anc_d8:
                        ar = conn.execute(
                            "SELECT trade_date, qfq_scale, qfq_offset FROM factor WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
                            (code, anc_d8),
                        ).fetchone()
                    else:
                        ar = conn.execute(
                            "SELECT trade_date, qfq_scale, qfq_offset FROM factor WHERE ts_code = ? ORDER BY trade_date DESC LIMIT 1",
                            (code,),
                        ).fetchone()
                    if ar is not None and ar[1] is not None and (_sf(ar[1]) or 0) > 0:
                        anchors[code] = (float(ar[1]), float(_sf(ar[2]) or 0.0), norm_d8(ar[0]))
                    else:
                        anchors[code] = (1.0, 0.0, "")

            pending_cas: dict[str, list[tuple[str, float, float]]] = {}
            if has_corp:
                ca_cap = int(anc_d8 or hi_d8 or "20991231")
                for r_ca in conn.execute(
                    f"SELECT ts_code, event_date, m, c FROM corp_action WHERE ts_code IN ({ph}) AND event_date <= ? ORDER BY event_date ASC",
                    [*clean, ca_cap],
                ).fetchall():
                    c_code = str(r_ca[0] or "").upper()
                    ed8 = norm_d8(r_ca[1])
                    f_last = (anchors.get(c_code) or (1.0, 0.0, ""))[2]
                    if c_code and ed8 and not is_index_or_breadth_code(c_code) and ed8 > f_last:
                        m_v = float(_sf(r_ca[2]) or 1.0)
                        c_v = float(_sf(r_ca[3]) or 0.0)
                        if m_v > 0 and (abs(m_v - 1.0) > 1e-9 or abs(c_v) > 1e-9):
                            pending_cas.setdefault(c_code, []).append((ed8, m_v, c_v))

            for r in raw_rows:
                code = str(r[0] or "").upper()
                td = norm_d8(r[1])
                rc = _sf(r[5])
                if not code or not td or rc is None or rc <= 0:
                    continue
                ro = _sf(r[2])
                ro = rc if (ro is None or ro <= 0) else ro
                rh = _sf(r[3])
                rh = max(ro, rc) if (rh is None or rh <= 0) else rh
                rl = _sf(r[4])
                rl = min(ro, rc) if (rl is None or rl <= 0) else rl
                vol, amt = float(_sf(r[6]) or 0.0), float(_sf(r[7]) or 0.0)

                if is_index_or_breadth_code(code):
                    eff_s, eff_b = 1.0, 0.0
                else:
                    s_anc, b_anc, _ = anchors.get(code, (1.0, 0.0, ""))
                    sd = float(_sf(r[8]) or 1.0) if (r[8] is not None and (_sf(r[8]) or 0) > 0) else 1.0
                    bd = float(_sf(r[9]) or 0.0) if r[8] is not None else 0.0
                    eff_s = sd / s_anc
                    eff_b = (bd - b_anc) / s_anc
                    for ed8, m_v, c_v in pending_cas.get(code, ()):
                        if td < ed8:
                            eff_s = eff_s / m_v
                            eff_b = (eff_b - c_v) / m_v

                if abs(eff_s - 1.0) <= 1e-9 and abs(eff_b) <= 1e-9:
                    qo, qh, ql, qc = round(ro, decimals), round(rh, decimals), round(rl, decimals), round(rc, decimals)
                else:
                    qo = reanchor_qfq(ro, eff_s, eff_b, 1.0, 0.0, decimals=decimals)
                    qh = reanchor_qfq(rh, eff_s, eff_b, 1.0, 0.0, decimals=decimals)
                    ql = reanchor_qfq(rl, eff_s, eff_b, 1.0, 0.0, decimals=decimals)
                    qc = reanchor_qfq(rc, eff_s, eff_b, 1.0, 0.0, decimals=decimals)

                out.setdefault(code, []).append({
                    "ts_code": code,
                    "trade_date": td,
                    "open": qo,
                    "high": qh,
                    "low": ql,
                    "close": qc,
                    "raw_open": round(ro, decimals),
                    "raw_high": round(rh, decimals),
                    "raw_low": round(rl, decimals),
                    "raw_close": round(rc, decimals),
                    "vol": vol,
                    "amount": amt,
                    "qfq_scale": round(eff_s, 8),
                    "qfq_offset": round(eff_b, 8),
                })
        finally:
            conn.close()
    return out
