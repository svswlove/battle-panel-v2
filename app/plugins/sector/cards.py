# -*- coding: utf-8 -*-
"""sector 根路径卡片与指数行情/AMV 图表构建器：sector_card / spark / amv / kline。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterator, List, Optional

from fastapi import HTTPException

from app.shared.codes import digits6
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_live_pct = load_sibling_module(__file__, __package__ or "", "sector", "live_pct")
CARD_TOP_W, CARD_TOP_H, CARD_BOT_W, CARD_BOT_H, SPARK_W, SPARK_H = 100.0, 40.0, 100.0, 20.0, 100.0, 24.0
SMA_LIB, INDICATOR_LIB, MA_N, _rolling_ma = _store.REGIME_LIB, "indicators", _store.MA_N, _store._rolling_ma


def _split_codes(codes: Any) -> List[str]:
    return [c.strip() for c in str(codes or "").split(",") if c.strip()]


@contextlib.contextmanager
def _conn_opt(ctx: Any, name: str = _store.AMV_DB, raise_503: bool = True) -> Iterator[Optional[Any]]:
    conn = None
    try:
        conn = ctx.db_read(name)
    except FileNotFoundError:
        conn = None
    except Exception as exc:  # noqa: BLE001
        if raise_503:
            raise HTTPException(status_code=503, detail=f"{name} 不可读: {exc}")
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def _rows(conn: Any, sql: str, params: tuple = (), safe: bool = False) -> List[Any]:
    try:
        return list(conn.execute(sql, params))
    except Exception:  # noqa: BLE001
        if safe:
            return []
        raise


def _mk(vals: List[Optional[float]], w: float, h: float, lo: float, hi: float) -> str:
    n, rng = len(vals), (hi - lo) or 1.0
    pts = [f"{round(i / (n - 1) * w, 2) if n > 1 else 0.0},{round(h - (v - lo) / rng * h, 2)}"
           for i, v in enumerate(vals) if v is not None]
    return "M " + " L ".join(pts) if pts else ""


def _load_amv_panel(conn: Any, lvl: str, want: List[str], limit: int, with_bf: bool = False) -> tuple:
    dates = sorted(r[0] for r in _rows(conn, "SELECT date FROM daily_total ORDER BY date DESC LIMIT ?", (limit,)))
    if not dates:
        dates = sorted(r[0] for r in _rows(conn, "SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date DESC LIMIT ?", (lvl, limit)))
    amv, bf, tot = {c: {} for c in want}, {c: {} for c in want}, {}
    if dates:
        d0 = dates[0]
        for i in range(0, len(want), 400):
            ch, ph = want[i:i + 400], ",".join("?" for _ in want[i:i + 400])
            for d, c, v in _rows(conn, f"SELECT date,code,amv FROM sector_daily WHERE level=? AND code IN ({ph}) AND date>=?", (lvl, *ch, d0)):
                amv[c][d] = v
            if with_bf:
                for d, b, cl, fl in _rows(conn, f"SELECT date,board_code,close,flow_main FROM board_flow WHERE board_code IN ({ph}) AND date>=?", (*ch, d0)):
                    bf[b][d] = (cl, fl)
        if with_bf:
            tot = dict(_rows(conn, "SELECT date,total FROM daily_total WHERE date>=?", (d0,)))
    return dates, amv, bf, tot


def build_sector_card(ctx: Any, codes: Any, level: Any, days: Any, win: Any) -> Dict[str, Any]:
    want = _split_codes(codes)
    if not want:
        return {}
    days, win, lvl = _store._clamp(days, 60, 20, 120), _store._clamp(win, 5, 1, 20), _store._norm_level(level, "L2", strict=False)
    with _conn_opt(ctx) as conn:
        if conn is None:
            return {}
        try:
            dates, amv, bf, tot = _load_amv_panel(conn, lvl, want, days + 160, with_bf=True)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"板块卡片数据失败：{type(exc).__name__}: {exc}")
    if not dates:
        return {}
    sma, shown, out = ctx.lib(SMA_LIB).sma, dates[-days:], {}
    ywl = None
    with contextlib.suppress(Exception):
        ywl = ctx.lib(INDICATOR_LIB).yellow_white_lines
    for c in want:
        avf = [float(v) if v is not None else None for v in (amv[c].get(d) for d in dates)]
        if sum(v is not None for v in avf) < 5:
            continue
        ma10 = sma([v or 0.0 for v in avf], 10)[-days:]
        clv = [float(v) if v is not None else None for v in ((bf[c].get(d) or (None, None))[0] for d in dates)]
        yl = wh = None
        if ywl is not None and sum(v is not None for v in clv) >= 20:
            with contextlib.suppress(Exception):
                _y, _w = ywl([v if v is not None else float("nan") for v in clv])
                yl, wh = list(_y)[-days:], list(_w)[-days:]
        avf, clv = avf[-days:], clv[-days:]
        if not (aval := [v for v in avf if v is not None]):
            continue
        alo, ahi = min(aval), max(aval)
        ahi = ahi if ahi > alo else alo + 1
        top: Dict[str, Any] = {}
        if (cval := [v for v in clv if v is not None]):
            pool = cval + [v for v in (yl or []) + (wh or []) if v is not None]
            clo, chi = min(pool), max(pool)
            chi = chi if chi > clo else clo + 1
            top = {"c": _mk(clv, CARD_TOP_W, CARD_TOP_H, clo, chi),
                   "yl": _mk(yl, CARD_TOP_W, CARD_TOP_H, clo, chi) if yl else "",
                   "wh": _mk(wh, CARD_TOP_W, CARD_TOP_H, clo, chi) if wh else ""}
        last, i0 = len(shown) - 1, max(0, len(shown) - 1 - win)
        fl = (bf[c].get(shown[last]) or (None, None))[1] if shown else None
        t_now, t_old = (tot.get(shown[last], 0), tot.get(shown[i0], 0)) if shown else (0, 0)
        w_now = (avf[last] / t_now) if (avf[last] and t_now) else None
        w_old = (avf[i0] / t_old) if (avf[i0] and t_old) else None
        out[c] = {
            "close": top, "amv": {"a": _mk(avf, CARD_BOT_W, CARD_BOT_H, alo, ahi), "ma": _mk(ma10, CARD_BOT_W, CARD_BOT_H, alo, ahi)},
            "main_net": round(fl / 1e4, 2) if fl is not None else None,
            "w_delta": round((w_now - w_old) * 100, 2) if (w_now is not None and w_old is not None) else None,
            "amv_pct": _store._pct(avf[last], avf[i0]), "real_pct": _store._pct(clv[last], clv[i0]), "win": win,
        }
    if out and shown and win == 1:
        board_pct, _, _ = _live_pct.get_board_live_pct(ctx, shown[-1], extra_codes=list(out))
        for c, item in out.items():
            if c in board_pct:
                item["real_pct"] = board_pct[c]
    return out


def build_sector_spark(ctx: Any, codes: Any, days: Any, level: Any) -> Dict[str, Any]:
    want = _split_codes(codes)
    if not want:
        return {}
    days, lvl = _store._clamp(days, 60, 10, 120), _store._norm_level(level, "L2", strict=False)
    with _conn_opt(ctx) as conn:
        if conn is None:
            return {}
        try:
            dates, data, _, _ = _load_amv_panel(conn, lvl, want, days)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"板块背景线失败：{type(exc).__name__}: {exc}")
    if len(dates) < 2:
        return {}
    sma, out = ctx.lib(SMA_LIB).sma, {}
    for c in want:
        vals = [data[c].get(d) for d in dates]
        if len(vals) < 5 or any(v is None for v in vals):
            continue
        nums = [float(v) for v in vals]
        ma = sma(nums, 10)
        allv = nums + [v for v in ma if v is not None]
        lo, hi = min(allv), max(allv)
        if hi > lo:
            out[c] = {"amv": _mk(nums, SPARK_W, SPARK_H, lo, hi), "ma10": _mk(ma, SPARK_W, SPARK_H, lo, hi)}
    return out


def build_sector_amv(ctx: Any, code: Any, days: Any) -> Dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="无该板块")
    n = _store._clamp(days, 120, 1, 500)
    with _conn_opt(ctx, raise_503=False) as conn:
        if conn is None:
            raise HTTPException(status_code=503, detail=f"{_store.AMV_DB} 不可读（未在白名单/文件缺失）")
        meta = _rows(conn, "SELECT level,name FROM sector_meta WHERE code=? LIMIT 1", (raw,), safe=True)
        level, name = (meta[0][0], meta[0][1]) if meta else ("L2", None)
        rows = list(reversed(_rows(
            conn, "SELECT date,amv,share,rank FROM sector_daily WHERE level=? AND code=? ORDER BY date DESC LIMIT ?",
            (level, raw, n), safe=True)))
    if not rows:
        raise HTTPException(status_code=404, detail="无该板块数据" if meta else "无该行业数据")
    amv = [r[1] for r in rows]
    res: Dict[str, Any] = {"code": raw, "name": name, "index_code": raw if meta else None, "ma_n": MA_N,
                           "dates": [r[0] for r in rows], "amv": amv, "ma": _rolling_ma(amv),
                           "share": [r[2] for r in rows], "rank": [r[3] for r in rows]}
    return {**res, "level": level} if meta else res


def build_sector_kline(ctx: Any, code: Any, limit: Any) -> Dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="index_code 需 6 位数字（如 881319）或板块码（881121.TI / BKxxxx）")
    lim = _store._clamp(limit, 240, 1, 800)
    idx_code = digits6(raw, 6) if raw.split(".")[0].isdigit() else raw.split(".")[0].upper()
    out: Dict[str, Any] = {"code": idx_code, "index_code": idx_code, "bars": [], "n": 0, "last": None,
                           "source": "eltdx:daily_bars", "indicators": ["yellow", "white"]}
    bars: List[Any] = []
    if idx_code.isdigit():
        with contextlib.suppress(Exception):
            if (facade := getattr(ctx, "quotes", None)) is not None:
                bars = list(facade.daily_bars("sh" + idx_code, count=lim + 114) or [])
    if not bars:
        return out
    yellow, white = [], []
    with contextlib.suppress(Exception):
        y, w = ctx.lib(INDICATOR_LIB).yellow_white_lines([float(getattr(b, "close", 0) or 0) for b in bars])
        yellow, white = list(y), list(w)
    rows = [{"t": b.time.strftime("%Y%m%d"), "o": getattr(b, "open", None), "h": getattr(b, "high", None),
             "l": getattr(b, "low", None), "c": getattr(b, "close", None),
             "v": (float(lots) * 100.0) if is_finite(lots := getattr(b, "volume_lots", None)) else None,
             "amt": getattr(b, "amount", None),
             "yellow": yellow[i] if i < len(yellow) else None, "white": white[i] if i < len(white) else None}
            for i, b in enumerate(bars) if hasattr(getattr(b, "time", None), "strftime")][-lim:]
    return {**out, "bars": rows, "n": len(rows), "last": rows[-1]["t"] if rows else None}
