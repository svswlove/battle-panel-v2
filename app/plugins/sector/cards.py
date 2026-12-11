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

CARD_TOP_W, CARD_TOP_H = 100.0, 40.0
CARD_BOT_W, CARD_BOT_H = 100.0, 20.0
SPARK_W, SPARK_H = 100.0, 24.0
SMA_LIB = _store.REGIME_LIB
INDICATOR_LIB = "indicators"
MA_N = _store.MA_N


def _norm_level(value: Any, default: str = "L2") -> str:
    lv = str(value or "").upper()
    return lv if lv in _store.LEVELS else default


def _clamp_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(n, hi))


def _split_codes(codes: Any) -> List[str]:
    return [c.strip() for c in str(codes or "").split(",") if c.strip()]


@contextlib.contextmanager
def _conn_opt(ctx: Any) -> Iterator[Optional[Any]]:
    conn = None
    try:
        conn = ctx.db_read(_store.AMV_DB)
    except FileNotFoundError:
        conn = None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (_store.AMV_DB, exc))
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


@contextlib.contextmanager
def _conn(ctx: Any, name: str) -> Iterator[Any]:
    conn = None
    try:
        conn = ctx.db_read(name)
    except Exception:  # noqa: BLE001
        conn = None
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def _rows(conn: Any, sql: str, params: tuple = ()) -> List[tuple]:
    return list(conn.execute(sql, params))


def _safe_rows(conn: Any, sql: str, params: tuple = ()) -> List[Any]:
    try:
        return list(conn.execute(sql, params))
    except Exception:  # noqa: BLE001
        return []


def _sma(ctx: Any):
    return ctx.lib(SMA_LIB).sma


def _yellow_white(ctx: Any):
    try:
        return ctx.lib(INDICATOR_LIB).yellow_white_lines
    except Exception:  # noqa: BLE001
        return None


def _sector_yw(ctx: Any, closes: List[float]):
    fn = _yellow_white(ctx)
    if fn is None:
        return [], []
    try:
        y, w = fn(closes)
        return list(y), list(w)
    except Exception:  # noqa: BLE001
        return [], []


def _mk(vals: List[Optional[float]], w: float, h: float, lo: float, hi: float) -> str:
    pts: List[str] = []
    n = len(vals)
    rng = (hi - lo) or 1.0
    for i, v in enumerate(vals):
        if v is None:
            continue
        x = round(i / (n - 1) * w, 2) if n > 1 else 0.0
        y = round(h - (v - lo) / rng * h, 2)
        pts.append(f"{x},{y}")
    return "M " + " L ".join(pts) if pts else ""


def _py(v: float, lo: float, hi: float, h: float) -> float:
    return round(h - (v - lo) / ((hi - lo) or 1.0) * h, 2)


def _rolling_ma(vals: List[float], n: int = MA_N) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for i in range(len(vals)):
        lo = max(0, i - n + 1)
        out.append(sum(vals[lo:i + 1]) / (i + 1 - lo))
    return out


def _quotes_daily(ctx: Any, glb: str, count: int) -> List[Any]:
    try:
        facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        return []
    if facade is None:
        return []
    try:
        return list(facade.daily_bars(glb, count=count) or [])
    except Exception:  # noqa: BLE001
        return []


def build_sector_card(ctx: Any, codes: Any, level: Any, days: Any, win: Any) -> Dict[str, Any]:
    want = _split_codes(codes)
    if not want:
        return {}
    days = _clamp_int(days if days not in (None, "") else 60, 60, 20, 120)
    win = _clamp_int(win if win not in (None, "") else 5, 5, 1, 20)
    lvl = _norm_level(level, "L2")

    with _conn_opt(ctx) as conn:
        if conn is None:
            return {}
        try:
            dates = sorted(r[0] for r in _rows(
                conn, "SELECT date FROM daily_total ORDER BY date DESC LIMIT ?", (days + 160,)))
            if not dates:
                dates = sorted(r[0] for r in _rows(
                    conn, "SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date DESC LIMIT ?",
                    (lvl, days + 160)))
            if not dates:
                return {}
            d0 = dates[0]
            amv: Dict[str, Dict[str, Any]] = {c: {} for c in want}
            bf: Dict[str, Dict[str, Any]] = {c: {} for c in want}
            for i in range(0, len(want), 400):
                ch = want[i:i + 400]
                ph = ",".join("?" for _ in ch)
                for d, c, v in _rows(
                    conn, f"SELECT date,code,amv FROM sector_daily WHERE level=? AND code IN ({ph}) AND date>=?",
                    (lvl, *ch, d0),
                ):
                    amv[c][d] = v
                for d, board, cl, fl in _rows(
                    conn, f"SELECT date,board_code,close,flow_main FROM board_flow WHERE board_code IN ({ph}) AND date>=?",
                    (*ch, d0),
                ):
                    bf[board][d] = (cl, fl)
            tot = {d: v for d, v in _rows(conn, "SELECT date,total FROM daily_total WHERE date>=?", (d0,))}
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"板块卡片数据失败：{type(exc).__name__}: {exc}")

    sma = _sma(ctx)
    ywl = _yellow_white(ctx)
    shown = dates[-days:]
    out: Dict[str, Any] = {}
    for c in want:
        av = [amv[c].get(d) for d in dates]
        if len([v for v in av if v is not None]) < 5:
            continue
        avf = [float(v) if v is not None else None for v in av]
        ma10 = sma([v if v is not None else 0.0 for v in avf], 10)
        cl = [(bf[c].get(d) or (None, None))[0] for d in dates]
        clv = [float(v) if v is not None else None for v in cl]
        yl: Optional[List[Optional[float]]] = None
        wh: Optional[List[float]] = None
        if ywl is not None and len([v for v in clv if v is not None]) >= 20:
            try:
                _y, _w = ywl([v if v is not None else float("nan") for v in clv])
                yl, wh = list(_y), list(_w)
            except Exception:  # noqa: BLE001
                yl = wh = None
        avf, ma10, clv = avf[-days:], ma10[-days:], clv[-days:]
        yl = yl[-days:] if yl else yl
        wh = wh[-days:] if wh else wh
        aval = [v for v in avf if v is not None]
        if not aval:
            continue
        alo, ahi = min(aval), max(aval)
        if ahi <= alo:
            ahi = alo + 1
        cval = [v for v in (clv or []) if v is not None]
        top: Dict[str, Any] = {}
        if cval:
            pool = cval + [v for v in (yl or []) if v is not None] + [v for v in (wh or []) if v is not None]
            clo, chi = min(pool), max(pool)
            if chi <= clo:
                chi = clo + 1
            top = {"c": _mk(clv, CARD_TOP_W, CARD_TOP_H, clo, chi),
                   "yl": _mk(yl or [], CARD_TOP_W, CARD_TOP_H, clo, chi) if yl else "",
                   "wh": _mk(wh or [], CARD_TOP_W, CARD_TOP_H, clo, chi) if wh else ""}
        last = len(shown) - 1
        i0 = max(0, last - win)
        fl = (bf[c].get(shown[last]) or (None, None))[1] if shown else None
        t_now = tot.get(shown[last], 0) if shown else 0
        t_old = tot.get(shown[i0], 0) if shown else 0
        w_now = (avf[last] / t_now) if (avf[last] and t_now) else None
        w_old = (avf[i0] / t_old) if (avf[i0] and t_old) else None
        amv_pct = ((avf[last] / avf[i0] - 1) * 100) if (avf[last] and avf[i0]) else None
        rp = ((clv[last] / clv[i0] - 1) * 100) if (clv[last] and clv[i0]) else None
        out[c] = {
            "close": top,
            "amv": {"a": _mk(avf, CARD_BOT_W, CARD_BOT_H, alo, ahi),
                    "ma": _mk(ma10, CARD_BOT_W, CARD_BOT_H, alo, ahi)},
            "main_net": round(fl / 1e4, 2) if fl is not None else None,
            "w_delta": round((w_now - w_old) * 100, 2) if (w_now is not None and w_old is not None) else None,
            "amv_pct": round(amv_pct, 2) if amv_pct is not None else None,
            "real_pct": round(rp, 2) if rp is not None else None,
            "win": win,
        }
    if out and shown and win == 1:
        board_pct, _phase, _meta = _live_pct.get_board_live_pct(
            ctx, shown[-1], extra_codes=list(out.keys()),
        )
        if board_pct:
            for c, item in out.items():
                if c in board_pct:
                    item["real_pct"] = board_pct[c]
    return out


def build_sector_spark(ctx: Any, codes: Any, days: Any, level: Any) -> Dict[str, Any]:
    want = _split_codes(codes)
    if not want:
        return {}
    days = _clamp_int(days if days not in (None, "") else 60, 60, 10, 120)
    lvl = _norm_level(level, "L2")

    with _conn_opt(ctx) as conn:
        if conn is None:
            return {}
        try:
            dates = sorted(r[0] for r in _rows(
                conn, "SELECT date FROM daily_total ORDER BY date DESC LIMIT ?", (days,)))
            if not dates:
                dates = sorted(r[0] for r in _rows(
                    conn, "SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date DESC LIMIT ?",
                    (lvl, days)))
            data: Dict[str, Dict[str, Any]] = {c: {} for c in want}
            if dates:
                for i in range(0, len(want), 400):
                    ch = want[i:i + 400]
                    ph = ",".join("?" for _ in ch)
                    for d, c, amv in _rows(
                        conn, f"SELECT date,code,amv FROM sector_daily WHERE level=? AND code IN ({ph}) AND date>=?",
                        (lvl, *ch, dates[0]),
                    ):
                        data[c][d] = amv
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"板块背景线失败：{type(exc).__name__}: {exc}")

    sma = _sma(ctx)
    out: Dict[str, Any] = {}
    n = len(dates)
    if n < 2:
        return out
    for c in want:
        vals = [data[c].get(d) for d in dates]
        if len(vals) < 5 or any(v is None for v in vals):
            continue
        nums = [float(v) for v in vals]
        ma = sma(nums, 10)
        allv = nums + [v for v in ma if v is not None]
        lo, hi = min(allv), max(allv)
        if hi <= lo:
            continue
        px = lambda i: round(i / (n - 1) * SPARK_W, 2)  # noqa: E731
        out[c] = {
            "amv": "M " + " L ".join(f"{px(i)},{_py(v, lo, hi, SPARK_H)}" for i, v in enumerate(nums)),
            "ma10": "M " + " L ".join(f"{px(i)},{_py(v, lo, hi, SPARK_H)}" for i, v in enumerate(ma) if v is not None),
        }
    return out


def build_sector_amv(ctx: Any, code: Any, days: Any) -> Dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="无该板块")
    try:
        n = max(1, min(int(days or 120), 500))
    except (TypeError, ValueError):
        n = 120

    with _conn(ctx, _store.AMV_DB) as conn:
        if conn is None:
            raise HTTPException(status_code=503, detail="%s 不可读（未在白名单/文件缺失）" % _store.AMV_DB)
        meta = _safe_rows(conn, "SELECT level,name FROM sector_meta WHERE code=? LIMIT 1", (raw,))
        if meta:
            level, name = meta[0][0], meta[0][1]
            rows = list(reversed(_safe_rows(
                conn, "SELECT date,amv,share,rank FROM sector_daily WHERE level=? AND code=? ORDER BY date DESC LIMIT ?",
                (level, raw, n),
            )))
            if not rows:
                raise HTTPException(status_code=404, detail="无该板块数据")
            amv = [r[1] for r in rows]
            return {"code": raw, "name": name, "index_code": raw, "ma_n": MA_N, "level": level,
                    "dates": [r[0] for r in rows], "amv": amv, "ma": _rolling_ma(amv),
                    "share": [r[2] for r in rows], "rank": [r[3] for r in rows]}
        rows = list(reversed(_safe_rows(
            conn, "SELECT date,amv,share,rank FROM sector_daily WHERE level='L2' AND code=? ORDER BY date DESC LIMIT ?",
            (raw, n),
        )))
    if not rows:
        raise HTTPException(status_code=404, detail="无该行业数据")
    amv = [r[1] for r in rows]
    return {"code": raw, "name": None, "index_code": None, "ma_n": MA_N,
            "dates": [r[0] for r in rows], "amv": amv, "ma": _rolling_ma(amv),
            "share": [r[2] for r in rows], "rank": [r[3] for r in rows]}


def build_sector_kline(ctx: Any, code: Any, limit: Any) -> Dict[str, Any]:
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="index_code 需 6 位数字（如 881319）或板块码（881121.TI / BKxxxx）")
    try:
        lim = max(1, min(int(limit or 240), 800))
    except (TypeError, ValueError):
        lim = 240
    index_code = digits6(raw, 6) if raw.split(".")[0].isdigit() else raw.split(".")[0].upper()

    out: Dict[str, Any] = {"code": index_code, "index_code": index_code, "bars": [],
                           "n": 0, "last": None,
                           "source": "eltdx:daily_bars", "indicators": ["yellow", "white"]}
    body = index_code
    if not body.isdigit():
        return out
    bars = _quotes_daily(ctx, "sh" + body, lim + 114)
    if not bars:
        return out
    closes = [float(getattr(b, "close", 0) or 0) for b in bars]
    yellow, white = _sector_yw(ctx, closes)
    rows: List[Dict[str, Any]] = []
    for i, b in enumerate(bars):
        t = getattr(b, "time", None)
        if not hasattr(t, "strftime"):
            continue
        lots = getattr(b, "volume_lots", None)
        rows.append({"t": t.strftime("%Y%m%d"),
                     "o": getattr(b, "open", None), "h": getattr(b, "high", None),
                     "l": getattr(b, "low", None), "c": getattr(b, "close", None),
                     "v": (float(lots) * 100.0) if is_finite(lots) else None,
                     "amt": getattr(b, "amount", None),
                     "yellow": yellow[i] if i < len(yellow) else None,
                     "white": white[i] if i < len(white) else None})
    rows = rows[-lim:]
    out["bars"] = rows
    out["n"] = len(rows)
    out["last"] = rows[-1]["t"] if rows else None
    return out
