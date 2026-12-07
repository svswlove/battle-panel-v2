"""sector 插件根路径兼容路由（批 4 由 compat_sector 并入，mount via backend.root_entry）。

数据只经 `ctx.db_read` / `ctx.panel_json` / `ctx.lib` / `ctx.quotes` 取得；
本文件不直连数据库、不发 HTTP、不写任何文件。
"""

from __future__ import annotations

import datetime as _dt
import contextlib
import copy
import math
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, HTTPException, Query

AMV_DB = "amv_board.db"
SMA_LIB = "amv_regime"       # MA10 口径唯一源（旧 server.py `_amv_sma_fn` 同源）
INDICATOR_LIB = "indicators"  # 黄白线口径唯一源（旧 server.py `common.indicators` 同源）
TRACK_PANEL = "amv_live_sector_track"  # 板块轨迹生产文件（paths.READABLE_PANEL 已登记）
ETF_PANEL = "etf_sector_map"           # ETF→板块映射（paths.READABLE_PANEL 已登记）
TEMPERATURE_JSON = "temperature_latest"  # 市场温度 J0（paths.READABLE_JSON；文件不在 data/panel）

LEVELS = ("L1", "L2", "L3", "CONCEPT", "INDEX")

# 旧 server.py 的两组 SVG 画布常量（逐个照抄，别改成"差不多"的尺寸）
CARD_TOP_W, CARD_TOP_H = 100.0, 40.0     # 上图：收盘 + 黄白线
CARD_BOT_W, CARD_BOT_H = 100.0, 20.0     # 下图：活跃市值 + MA10
SPARK_W, SPARK_H = 100.0, 24.0           # 背景迷你线

AUCTION = ((_dt.time(9, 30), _dt.time(11, 30)), (_dt.time(13, 0), _dt.time(15, 0)))
STALE_SECONDS = 180


# ---------------------------------------------------------------- 基础工具

def _norm_level(value: Any, default: str = "L2") -> str:
    lv = str(value or "").upper()
    return lv if lv in LEVELS else default


def _clamp_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(n, hi))


def _split_codes(codes: Any) -> List[str]:
    return [c.strip() for c in str(codes or "").split(",") if c.strip()]


def _finite(value: Any) -> bool:
    """旧 server.py `_finite` 同口径：None / nan / inf 一律 False。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)


@contextlib.contextmanager
def _conn_opt(ctx: Any) -> Iterator[Optional[Any]]:
    """取只读连接；库不可用 → 交出 None（调用方按旧端「文件缺失返回 {}」降级）。"""
    conn = None
    try:
        conn = ctx.db_read(AMV_DB)
    except FileNotFoundError:
        conn = None
    except Exception as exc:  # noqa: BLE001 - 权限/白名单问题要暴露，不静默
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (AMV_DB, exc))
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def _rows(conn: Any, sql: str, params: tuple = ()) -> List[tuple]:
    return list(conn.execute(sql, params))


def _panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读白名单 panel JSON；未声明 / 不在白名单 / 文件缺失 → None（降级，不抛）。

    `amv_live_sector_track` 与 `etf_sector_map` 已在 `paths.READABLE_PANEL` 登记
    （2026-10-23 compat 第 3 批），故 `sector_intraday` / `sector_track` / `etf_sector_map`
    三条现在拿的是**真实生产文件**；只有文件真缺失时才落到「数据缺失」分支。
    """
    try:
        data = ctx.panel_json(name)
    except Exception:  # noqa: BLE001 - PermissionError / FileNotFoundError 统一降级
        return None
    return data if isinstance(data, dict) else None


def _sma(ctx: Any):
    """MA10 口径唯一源：`amv_regime.sma`（旧 server.py `_amv_sma_fn` 同一模块）。"""
    return ctx.lib(SMA_LIB).sma


def _yellow_white(ctx: Any):
    """黄白线口径唯一源：`indicators.yellow_white_lines`（旧 server.py `common.indicators`）。"""
    try:
        return ctx.lib(INDICATOR_LIB).yellow_white_lines
    except Exception:  # noqa: BLE001 - 口径库不可用 → 旧端也是"黄白线留空"
        return None


def _mk(vals: List[Optional[float]], w: float, h: float, lo: float, hi: float) -> str:
    """归一化 SVG path（旧 server.py `mk` 逐字照抄）。

    x 用**下标**而非有效点序号（None 处留空档），所以不能改成 enumerate(valid)。
    """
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


# ---------------------------------------------------------------- /sector_card.json

def build_sector_card(ctx: Any, codes: Any, level: Any, days: Any, win: Any) -> Dict[str, Any]:
    """自选板块卡片（旧 8800 `api_sector_card`）。

    每板块 → 上图「收盘 + 黄白线」/ 下图「活跃市值 + MA10」SVG path
    + 主力净流入（亿）/ 权重变化（pp）/ AMV 涨幅% / 真实涨幅%。
    源 = amv_board.db（sector_daily amv/share + board_flow close/flow_main + daily_total 权重分母）。
    """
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
                conn,
                "SELECT date FROM daily_total ORDER BY date DESC LIMIT ?",
                (days + 160,)))
            if not dates:
                dates = sorted(r[0] for r in _rows(
                    conn,
                    "SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date DESC LIMIT ?",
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
                    conn,
                    f"SELECT date,code,amv FROM sector_daily WHERE level=? AND code IN ({ph}) AND date>=?",
                    (lvl, *ch, d0),
                ):
                    amv[c][d] = v
                for d, board, cl, fl in _rows(
                    conn,
                    f"SELECT date,board_code,close,flow_main FROM board_flow WHERE board_code IN ({ph}) AND date>=?",
                    (*ch, d0),
                ):
                    bf[board][d] = (cl, fl)
            tot = {d: v for d, v in _rows(
                conn, "SELECT date,total FROM daily_total WHERE date>=?", (d0,))}
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - 旧端同样是 500 + 明确 detail
            raise HTTPException(status_code=500, detail=f"板块卡片数据失败：{type(exc).__name__}: {exc}")

    sma = _sma(ctx)
    ywl = _yellow_white(ctx)
    # 显示窗口：所有板块统一「先按满窗算 MA10/黄白线，再切到 days」。
    # ⚠ 与旧端有意不同：旧端在 for 循环**内部**就地 `dates = dates[-days:]`，
    #    于是第 2 个及以后的板块只用 days 日算 MA10（前 9 点为 None）。
    #    这里统一成「先算后切」（= 旧端第 1 个板块、也是其注释所写本意），
    #    多板块请求时第 2+ 板块的 amv.ma 点数会与旧端不同（值差异，非结构差异）。
    #    详见 docs/compat_sector.md §5 第 6 条。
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
            except Exception:  # noqa: BLE001 - 旧端同：黄白线算不出就留空，不阻断
                yl = wh = None
        avf, ma10, clv = avf[-days:], ma10[-days:], clv[-days:]
        if yl:
            yl = yl[-days:]
        if wh:
            wh = wh[-days:]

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
            # flow_main 单位=万元 → 亿元（旧端 /1e4）
            "main_net": round(fl / 1e4, 2) if fl is not None else None,
            "w_delta": round((w_now - w_old) * 100, 2) if (w_now is not None and w_old is not None) else None,
            "amv_pct": round(amv_pct, 2) if amv_pct is not None else None,
            "real_pct": round(rp, 2) if rp is not None else None,
            "win": win,
        }
    return out


# ---------------------------------------------------------------- /sector_spark.json

def build_sector_spark(ctx: Any, codes: Any, days: Any, level: Any) -> Dict[str, Any]:
    """背景迷你线：近 N 日活跃市值 + MA10 → {code: {amv, ma10}}（SVG path d，100x24）。"""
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
                conn,
                "SELECT date FROM daily_total ORDER BY date DESC LIMIT ?",
                (days,)))
            if not dates:
                dates = sorted(r[0] for r in _rows(
                    conn,
                    "SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date DESC LIMIT ?",
                    (lvl, days)))
            data: Dict[str, Dict[str, Any]] = {c: {} for c in want}
            if dates:
                for i in range(0, len(want), 400):
                    ch = want[i:i + 400]
                    ph = ",".join("?" for _ in ch)
                    for d, c, amv in _rows(
                        conn,
                        f"SELECT date,code,amv FROM sector_daily WHERE level=? AND code IN ({ph}) AND date>=?",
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
            "amv": "M " + " L ".join(f"{px(i)},{_py(v, lo, hi, SPARK_H)}"
                                     for i, v in enumerate(nums)),
            "ma10": "M " + " L ".join(f"{px(i)},{_py(v, lo, hi, SPARK_H)}"
                                      for i, v in enumerate(ma) if v is not None),
        }
    return out


# ---------------------------------------------------------------- /sector_intraday.json

def build_sector_intraday(ctx: Any, codes: Any) -> Dict[str, Any]:
    """板块当日轨迹（旧 8800 `api_sector_intraday`）：只返回请求的码。

    返回 {asof, date, source, codes:{<code>:{name, points:[{t,amv_pct,change_pct}], count, ok}}}；
    无轨迹 → ok:false + count:0（前端显示 —，不编造）。
    """
    want = _split_codes(codes)
    if not want:
        return {"asof": "", "date": None, "source": "none", "codes": {}}
    empty = {"asof": "", "date": None, "source": "none",
             "codes": {c: {"name": c, "points": [], "count": 0, "ok": False} for c in want}}
    data = _panel_opt(ctx, TRACK_PANEL)
    if data is None or not isinstance(data.get("dates"), dict):
        return empty
    keys = list(data["dates"].keys())
    if not keys:
        return empty
    d = max(keys, key=_dkey)
    snaps = data["dates"].get(d) or []
    asof = str((snaps[-1] or {}).get("ts") or "") if snaps else ""
    out: Dict[str, Any] = {}
    for c in want:
        pts: List[Dict[str, Any]] = []
        name = c
        for s in snaps:
            b = (s.get("boards") or {}).get(c)
            if not isinstance(b, dict):
                continue
            name = b.get("name") or name
            ap, cp = b.get("amv_pct"), b.get("change_pct")
            if ap is None and cp is None:
                continue
            pts.append({"t": str(s.get("ts") or "")[11:16], "amv_pct": ap, "change_pct": cp})
        out[c] = {"name": name, "points": pts, "count": len(pts), "ok": bool(pts)}
    return {"asof": asof, "date": d, "source": "amv_live_sector_track", "codes": out}


# ---------------------------------------------------------------- /sector_track.json

def _dkey(x: Any) -> str:
    """日期键归一（旧端同日修：写入端混用 20260930 / 2026-10-08，'-'(0x2D)<'0'(0x30)）。"""
    return str(x).replace("-", "")


def _in_continuous_auction(now: Optional[_dt.datetime] = None) -> bool:
    now = now or _dt.datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.time()
    return any(a <= t <= b for a, b in AUCTION)


def _track_stale(last_ts: Any, now: Optional[_dt.datetime] = None) -> tuple:
    """轨迹新鲜度闸门（旧 8800 `_track_stale`）：仅连续竞价时段判，午休/盘后冻结属正常。"""
    now = now or _dt.datetime.now()
    if not _in_continuous_auction(now):
        return False, ""
    if not last_ts:
        return True, "轨迹无数据"
    try:
        t = _dt.datetime.strptime(str(last_ts)[:19], "%Y-%m-%d %H:%M:%S")
        age = (now - t).total_seconds()
        if age > STALE_SECONDS:
            return True, f"末点 {last_ts} 距今 {int(age / 60)}min（盘中 >3min 无新点）"
        return False, ""
    except Exception:  # noqa: BLE001 - 判定失败不阻断展示（旧端同）
        return False, ""


def _track_weights(conn: Any, dash: Any) -> tuple:
    """权重基线：track 日**之前最近一交易日**的 L2 share（%）；BK9999 不下发。"""
    weights: Dict[str, float] = {}
    try:
        rows = _rows(conn, "SELECT MAX(date) FROM sector_daily WHERE level='L2' AND date<?", (dash,))
        wdate = rows[0][0] if rows else None
        if wdate:
            for code, share in _rows(
                    conn,
                    "SELECT code,share FROM sector_daily WHERE level='L2' AND date=? AND code<>'BK9999'",
                    (wdate,)):
                if share is not None:
                    weights[code] = round(float(share) * 100, 4)
    except Exception:  # noqa: BLE001 - 权重缺失不阻断（前端降级不画四象）
        return {}, None
    return weights, wdate


# ---------------------------------------------------------------- idx_chg 读路径补值（2026-10-27）

# 六指数（顺序与前端 EVO_IDX 一致；只读展示用，不做任何指标计算）
# 2026-11-02 主人：末位原「中证2000 932000.SH」换成「国证2000 399303.SZ」——
#   932000 在通达信属「中证指数」扩展市场（市场号 62，走 7727），7709 标准行情无此码；
#   国证2000 在深市指数段（399xxx），走 7709 正常可取。
IDX_CODES = ("000001.SH", "399006.SZ", "000688.SH", "000300.SH", "000852.SH", "399303.SZ")
IDX_CACHE_TTL = 20.0     # 秒：一张卡 20s 刷一次，同一交易分钟内不重复打行情
_IDX_LOCK = threading.Lock()
_IDX_CACHE: Dict[str, Any] = {}      # {date8: (ts, {code: [(hhmm, pct)]})}


def _idx_series_one(ctx: Any, code: str, date8: str) -> List[tuple]:
    """单指数 → [(HH:MM, 涨跌%)]（升序）；不可用/日期不符 → []。

    口径：涨跌% = (分钟收盘 / 该交易日之前的最后一根日线收盘 − 1) × 100。
    取数一律走 core 行情门面（`ctx.quotes.minute_bars` / `daily_bars`），不自连行情源。
    **只认目标交易日**：`minute_bars` 返回「最近一个交易日」，日期不符就不拿它硬填。
    """
    try:
        q = ctx.quotes
    except Exception:  # noqa: BLE001 - 未注入行情门面 → 无数据（前端降级）
        return []
    try:
        glb = q.normalize(code)
        if not glb:
            return []
        bars = list(q.minute_bars(glb, 241) or [])
    except Exception:  # noqa: BLE001 - 取数不可用一律空，不编造
        return []
    if not bars:
        return []
    want = "%s-%s-%s" % (date8[:4], date8[4:6], date8[6:])
    pts: List[tuple] = []
    first_open: Optional[float] = None
    for b in bars:
        t = getattr(b, "time", None)
        if not hasattr(t, "strftime"):
            continue
        if t.strftime("%Y-%m-%d") != want:
            return []          # 跨日：宁可不补，也不把今天曲线贴到历史快照上
        c = getattr(b, "close", None)
        try:
            c = float(c) if c is not None else None
        except (TypeError, ValueError):
            c = None
        if first_open is None:
            try:
                first_open = float(getattr(b, "open", None))
            except (TypeError, ValueError):
                first_open = None
        if c is not None:
            pts.append((t.strftime("%H:%M"), c))
    if not pts:
        return []
    pre = None
    try:
        for d in reversed(list(q.daily_bars(glb, 8) or [])):
            dt = getattr(d, "time", None)
            if hasattr(dt, "strftime") and dt.strftime("%Y-%m-%d") < want:
                pre = float(getattr(d, "close", None))
                break
    except Exception:  # noqa: BLE001
        pre = None
    if pre is None or pre <= 0:
        # 没有独立昨收就缺数据；当日开盘不是昨收，拿它代替会伪造涨跌口径。
        return []
    out: List[tuple] = []
    if first_open:                       # 09:30 那个快照点用当日开盘价
        out.append(("09:30", round((first_open / pre - 1) * 100, 3)))
    for hhmm, c in pts:
        out.append((hhmm, round((c / pre - 1) * 100, 3)))
    return out


def idx_series_map(ctx: Any, date8: str) -> Dict[str, List[tuple]]:
    """六指数当日分钟涨跌（带 20s 缓存）。每指数**只取一次**，不按快照重复取。"""
    now = time.time()
    with _IDX_LOCK:
        hit = _IDX_CACHE.get(date8)
        if hit and now - hit[0] < IDX_CACHE_TTL:
            return hit[1]
    out: Dict[str, List[tuple]] = {}
    for code in IDX_CODES:
        s = _idx_series_one(ctx, code, date8)
        if s:
            out[code] = s
    with _IDX_LOCK:
        _IDX_CACHE.clear()
        _IDX_CACHE[date8] = (now, out)
    return out


def _pct_at(series: List[tuple], hhmm: str) -> Optional[float]:
    """取 ≤ hhmm 的最近一个分钟值（快照 ts 带秒，用「不晚于」对齐；不向前外推）。"""
    v = None
    for t, x in series:
        if t > hhmm:
            break
        v = x
    return v


def fill_idx_chg(ctx: Any, snaps: Any, date8: str,
                 today8: Optional[str] = None) -> List[Dict[str, Any]]:
    """给缺 `idx_chg` 的快照按 ts 分钟补值；已有字段、其它字段原样保留（纯函数式拷贝）。

    无法对齐的日期/指数：保留缺字段，**不补 0、不拿别的日期硬填**。
    返回值恒为新列表，不改调用方传入的 dict（生产轨迹文件只读）。

    `today8` 可注入（默认服务端今天）：**只有当日轨迹才去拉分钟线**——翻历史日期时
    不白白打 6 次行情（那 6 次也只会返回今天的曲线，本来就对不上）。
    """
    out: List[Dict[str, Any]] = []
    if not isinstance(snaps, list):
        return out
    today = today8 or _dt.date.today().strftime("%Y%m%d")
    need = [s for s in snaps if isinstance(s, dict) and not isinstance(s.get("idx_chg"), dict)]
    series: Dict[str, List[tuple]] = (
        idx_series_map(ctx, date8) if (need and len(date8) == 8 and date8 == today) else {})
    for s in snaps:
        if not isinstance(s, dict):
            continue
        cur = s.get("idx_chg")
        if isinstance(cur, dict) and cur:
            out.append(s)                     # 旧文件自带 → 原样透传
            continue
        if not series:
            out.append(s)
            continue
        hhmm = str(s.get("ts") or "")[11:16]
        vals: Dict[str, float] = {}
        for code, arr in series.items():
            v = _pct_at(arr, hhmm) if hhmm else None
            if v is not None:
                vals[code] = v
        if not vals:
            out.append(s)
            continue
        s2 = dict(s)
        s2["idx_chg"] = vals
        out.append(s2)
    return out


def _track_skeleton(ctx: Any, date: Any = "") -> Dict[str, Any]:
    """降级骨架：**键集合与旧端正常分支逐键一致**（旧端返回 9 个键，无 `source`）。

    旧端正常分支（engine/server.py:2838-2842）的键：
        date, snapshots, boards, weights, weights_date,
        stale, stale_reason, last_ts, meta
    `weights` 仍从 amv_board.db 取（该库在白名单内），故降级时这部分数据不缺。
    """
    weights: Dict[str, float] = {}
    wdate = None
    d = str(date or "") or None
    dk = _dkey(d) if d else ""
    dash = f"{dk[:4]}-{dk[4:6]}-{dk[6:]}" if (len(dk) == 8 and dk.isdigit()) else d
    if dash:
        with _conn_opt(ctx) as conn:
            if conn is not None:
                weights, wdate = _track_weights(conn, dash)
    return {"date": d, "snapshots": [], "boards": {},
            "weights": weights, "weights_date": wdate,
            "stale": False, "stale_reason": "",
            "last_ts": None, "meta": {}}


def build_sector_track(ctx: Any, date: Any) -> Dict[str, Any]:
    """板块轮动当天轨迹（旧 8800 `api_sector_track`）：快照序列 + 最新全板块 + 权重基线。

    ⚠ 返回键必须与旧端正常分支**逐键一致**（旧端没有 `source` 键，降级分支早期多写了它）。

    2026-10-27（N20261027-100741-29 等 4 条标注）：生产轨迹文件里的快照**只写了 ts/all/boards**，
    没有 `idx_chg`（旧契约里有这个字段），于是前端「行情涨跌」模式六个指数全空。这里在**读路径**
    按 ts 分钟补 `idx_chg`：不写回生产文件，只补缺失字段，原 snap 其余字段原样保留。
    """
    data = _panel_opt(ctx, TRACK_PANEL)
    if data is None or not isinstance(data.get("dates"), dict):
        return _track_skeleton(ctx, date)
    keys = list(data["dates"].keys())
    if not keys:
        return _track_skeleton(ctx, date)
    want = _dkey(date) if date else ""
    d = next((k for k in keys if _dkey(k) == want), None) or max(keys, key=_dkey)
    snaps = data["dates"].get(d) or []
    # 只补缺失的 idx_chg（纯读，不改原文件）；历史日期不拉分钟线
    snaps = fill_idx_chg(ctx, snaps, _dkey(d))
    boards = (snaps[-1].get("boards") if snaps else {}) or {}

    weights: Dict[str, float] = {}
    wdate = None
    dk = _dkey(d)
    dash = f"{dk[:4]}-{dk[4:6]}-{dk[6:]}" if (len(dk) == 8 and dk.isdigit()) else str(d)
    with _conn_opt(ctx) as conn:
        if conn is not None:
            weights, wdate = _track_weights(conn, dash)

    last_ts = (snaps[-1].get("ts") if snaps else "")
    stale, stale_reason = _track_stale(last_ts)
    return {"date": d, "snapshots": snaps, "boards": boards,
            "weights": weights, "weights_date": wdate,
            "stale": stale, "stale_reason": stale_reason,
            "last_ts": last_ts or None,
            "meta": data.get("meta") or {}}


# ---------------------------------------------------------------- /sector_track_backfill_status

def build_backfill_status(ctx: Any) -> Dict[str, Any]:
    """板块轨迹回填状态（旧 8800 `api_sector_track_backfill_status`，只读）。

    旧端读 `engine/state/sector_track_backfill_status.json`——**state 是红线**，
    新后端不读不写；这里恒返回「无任务在跑」的等价形状（前端轮询看到 status 缺失即不动作）。
    """
    return {"ok": True, "running": False, "status_file": {}}


# ---------------------------------------------------------------- /sector/health

def build_health(ctx: Any) -> Dict[str, Any]:
    """板块域健康（旧 8800 `/api/sector/health` 结构：{alive, port}）。

    ⚠ 语义变更（见 docs/compat_sector.md §5）：旧端是 **HTTP 探活 8002**，新后端禁发 HTTP，
    改为「板块域数据源是否可用」——`amv_board.db` 能查出板块日频即为 alive。
    """
    alive = False
    try:
        with _conn_opt(ctx) as conn:
            if conn is not None:
                alive = bool(_rows(conn, "SELECT 1 FROM sector_daily LIMIT 1"))
    except HTTPException:
        raise        # 白名单/权限配置错误要暴露，不能伪装成「服务不可用」
    except Exception:  # noqa: BLE001 - 其余探活失败 = not alive，不抛
        alive = False
    return {"alive": alive, "port": 8002}


# ---------------------------------------------------------------- /etf_sector_map.json

# 旧端 `data/panel/etf_sector_map.json` 的**全量顶层键**（实读样本，2026-10-23）。
# 降级骨架必须逐键同构：`compare_legacy` 按「键路径集合」判结构，少一个键就 FAIL。
# 注意旧端「文件缺失」只回 `{"map": {}}`，但那是旧端自己也没数据时的兜底；
# 新后端的降级发生在**旧端有数据、新版读不到**的场景，故按全量键给骨架，不照抄 `{"map":{}}`。
ETF_SKELETON = {
    "generated_by": None,
    "note": None,
    "targets": None,
    "etfs": None,
    "mapped": None,
    "unmatched": None,
    "aliases": None,
    "aliases_unresolved": [],
    "map": {},
}


def build_etf_sector_map(ctx: Any) -> Dict[str, Any]:
    """ETF→板块映射（旧 8800 `api_etf_sector_map`）：原样透传。

    拿不到（白名单未登记 / 文件缺失）→ 返回**旧端全量顶层键**的空骨架，
    其中 `aliases`=`aliases_unresolved` 也在（01 验收指出原实现缺这两个键）。
    """
    data = _panel_opt(ctx, ETF_PANEL)
    if data is None:
        return copy.deepcopy(ETF_SKELETON)   # 深拷贝：map/aliases_unresolved 是可变对象
    return data



MA_N = 10


def _digits(raw: Any, n: int = 6) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:n] if len(s) >= n else str(raw or "").strip()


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


def _sector_yw(ctx: Any, closes: List[float]):
    fn = _yellow_white(ctx)
    if fn is None:
        return [], []
    try:
        y, w = fn(closes)
        return list(y), list(w)
    except Exception:  # noqa: BLE001
        return [], []


# ================================================================ 12. /sector_amv/{code}

def _rolling_ma(vals: List[float], n: int = MA_N) -> List[Optional[float]]:
    """旧端 `tdx_sector_api` 的副图均线（**扩张窗口**：前 9 个点用已有点数平均，不是 None）。

    逐行照抄旧实现，别改成「不足 n 点给 None」——那会让老图前 9 点缺线。
    """
    out: List[Optional[float]] = []
    for i in range(len(vals)):
        lo = max(0, i - n + 1)
        out.append(sum(vals[lo:i + 1]) / (i + 1 - lo))
    return out


def _safe_rows(conn: Any, sql: str, params: tuple = ()) -> List[Any]:
    try:
        return list(conn.execute(sql, params))
    except Exception:  # noqa: BLE001
        return []


def build_sector_amv(ctx: Any, code: Any, days: Any) -> Dict[str, Any]:
    """板块活跃市值序列 + MA10（旧 8800 `api_sector_amv`）。**真实实现**。

    旧端路由（`tdx_sector_api.sector_amv`）：BK 前缀或 `sector_meta` 里能反查到层级
    （L2/L3/CONCEPT/INDEX）→ `_board_amv`（带 `level` 键）；否则回落旧 L2 分支
    （无 `level` 键、另带 `name`/`index_code`）。

    ⚠ 已知差异（不编造，如实降级）：L2 回落分支的 `name`/`index_code` 来自
    `tdx_industry.load_index_table()`（通达信表，不在任何白名单）→ 该分支下这两键为
    **null**（字段在，值缺）。THS 码（`881xxx.TI` 等）走 board 分支，名称/层级都真。
    """
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="无该板块")
    try:
        n = max(1, min(int(days or 120), 500))
    except (TypeError, ValueError):
        n = 120

    with _conn(ctx, AMV_DB) as conn:
        if conn is None:
            raise HTTPException(status_code=503,
                                detail="%s 不可读（未在白名单/文件缺失）" % AMV_DB)
        meta = _safe_rows(conn, "SELECT level,name FROM sector_meta WHERE code=? LIMIT 1", (raw,))
        if meta:
            level, name = meta[0][0], meta[0][1]
            rows = _safe_rows(conn,
                         "SELECT date,amv,share,rank FROM sector_daily "
                         "WHERE level=? AND code=? ORDER BY date DESC LIMIT ?",
                         (level, raw, n))
            rows = list(reversed(rows))
            if not rows:
                raise HTTPException(status_code=404, detail="无该板块数据")
            amv = [r[1] for r in rows]
            return {"code": raw, "name": name, "index_code": raw, "ma_n": MA_N,
                    "level": level,
                    "dates": [r[0] for r in rows], "amv": amv, "ma": _rolling_ma(amv),
                    "share": [r[2] for r in rows], "rank": [r[3] for r in rows]}
        # 旧 L2 回落分支（通达信 6 位行业码等）：无 level 键，name/index_code 不可得
        rows = _safe_rows(conn,
                     "SELECT date,amv,share,rank FROM sector_daily "
                     "WHERE level='L2' AND code=? ORDER BY date DESC LIMIT ?", (raw, n))
        rows = list(reversed(rows))
    if not rows:
        raise HTTPException(status_code=404, detail="无该行业数据")
    amv = [r[1] for r in rows]
    return {"code": raw, "name": None, "index_code": None, "ma_n": MA_N,
            "dates": [r[0] for r in rows], "amv": amv, "ma": _rolling_ma(amv),
            "share": [r[2] for r in rows], "rank": [r[3] for r in rows]}


# ================================================================ 13. /sector_kline/{code}

def _quotes_daily(ctx: Any, glb: str, count: int) -> List[Any]:
    """经行情门面取日线（`ctx.quotes.daily_bars`）；不可用 → 空表（不抛）。"""
    try:
        facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001 - 未声明/未注入行情门面 → 空表降级
        return []
    if facade is None:
        return []
    try:
        return list(facade.daily_bars(glb, count=count) or [])
    except Exception:  # noqa: BLE001 - 行情源不可用 → 空表
        return []


def build_sector_kline(ctx: Any, code: Any, limit: Any) -> Dict[str, Any]:
    """板块指数日线 + 黄白线（旧 8800 `api_sector_kline` → `tdx_sector_api.sector_kline`）。

    旧端源顺序：`.TI` 后缀 → `ths_index.db::index_daily`；BK/ALL → 自算板块指数
    （`amv_board.db::board_flow`）；6 位数字 → 通达信 vipdoc `.day` 二进制。

    本插件：**`ths_index.db` 与 vipdoc 都不在白名单**，且插件不得直接读取二进制 →
    改走 `ctx.quotes.daily_bars()`（只读行情门面，同一条行情的日线）。因此：

    - 返回键与旧端正常分支逐键一致（`code/index_code/bars/n/last/source/indicators`）；
    - `bars[]` 每根仍是 `{t,o,h,l,c,v,amt,yellow,white}`；
    - `source` 如实写 `eltdx:daily_bars`（**不是** `vipdoc:sh881xxx.day`），不冒充；
    - 行情门面不可用 → `bars=[] / n=0 / last=null` 的骨架，**不 404**（旧端 404 只表示
      「该指数缺失」，这里的语义是「取数通道不可用」，前端应显示占位而非「无此板块」）。
    """
    raw = str(code or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="index_code 需 6 位数字（如 881319）"
                                                    "或板块码（881121.TI / BKxxxx）")
    try:
        lim = max(1, min(int(limit or 240), 800))
    except (TypeError, ValueError):
        lim = 240
    index_code = _digits(raw, 6) if raw.split(".")[0].isdigit() else raw.split(".")[0].upper()

    out: Dict[str, Any] = {"code": index_code, "index_code": index_code, "bars": [],
                           "n": 0, "last": None,
                           "source": "eltdx:daily_bars", "indicators": ["yellow", "white"]}
    # 板块指数统一按上交所板块指数取（881/884/885 段）；BK 段无对应行情码 → 返回骨架。
    body = index_code
    if not body.isdigit():
        return out
    bars = _quotes_daily(ctx, "sh" + body, lim + 114)   # 多取 114 根供黄线预热（旧端同）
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
                     # eltdx 成交量单位=手 → 股（旧端 .day 的 v 是股）
                     "v": (float(lots) * 100.0) if _finite(lots) else None,
                     "amt": getattr(b, "amount", None),
                     "yellow": yellow[i] if i < len(yellow) else None,
                     "white": white[i] if i < len(white) else None})
    rows = rows[-lim:]
    out["bars"] = rows
    out["n"] = len(rows)
    out["last"] = rows[-1]["t"] if rows else None
    return out


# ---------------------------------------------------------------- 根路径路由


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/sector_card.json")
    def sector_card(codes: str = Query(default=""), level: str = Query(default="L2"),
                    days: str = Query(default="60"), win: str = Query(default="5")) -> Dict[str, Any]:
        return build_sector_card(ctx, codes, level, days, win)

    @router.get("/sector_spark.json")
    def sector_spark(codes: str = Query(default=""), days: str = Query(default="60"),
                     level: str = Query(default="L2")) -> Dict[str, Any]:
        return build_sector_spark(ctx, codes, days, level)

    @router.get("/sector_intraday.json")
    def sector_intraday(codes: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_intraday(ctx, codes)

    @router.get("/sector_track.json")
    def sector_track(date: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_track(ctx, date)

    @router.get("/sector_track_backfill_status")
    def sector_track_backfill_status() -> Dict[str, Any]:
        return build_backfill_status(ctx)

    @router.get("/sector/health")
    def sector_health() -> Dict[str, Any]:
        return build_health(ctx)

    @router.get("/etf_sector_map.json")
    def etf_sector_map() -> Dict[str, Any]:
        return build_etf_sector_map(ctx)

    @router.get("/sector_amv/{code}")
    def sector_amv(code: str, days: int = Query(default=120)) -> Dict[str, Any]:
        return build_sector_amv(ctx, code, days)

    @router.get("/sector_kline/{code}")
    def sector_kline(code: str, limit: int = Query(default=240)) -> Dict[str, Any]:
        return build_sector_kline(ctx, code, limit)

    return router
