# -*- coding: utf-8 -*-
"""打分引擎 · 六个因子的取数层（只读 sqlite mode=ro）。"""
from __future__ import annotations

import bisect
import json
import sqlite3
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .caliber import MODE_MISSING, MODE_PRIMARY, MODE_SUBSTITUTE, FactorStatus, make_status
from .stats import MIN_XS, is_num, pct_rank, weighted_mean
from .tdx import Bar, TdxSource, ts_code_of

Value = Optional[float]
Col = Dict[str, Value]
Log = Any


@dataclass
class FactorResult:
    key: str
    subs: Dict[str, Col] = field(default_factory=dict)
    sub_weights: List[float] = field(default_factory=list)
    transforms: List[str] = field(default_factory=list)
    status: Optional[FactorStatus] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def coverage(self) -> int:
        return max((sum(1 for v in col.values() if is_num(v)) for col in self.subs.values()), default=0)

    def usable(self) -> bool:
        return bool(self.subs) and self.coverage() >= MIN_XS


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)


def _ro_query(path: Path, sql: str, params: Tuple[Any, ...] = ()) -> List[Tuple[Any, ...]]:
    con = ro(path)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _d8(asof: str) -> str:
    return asof.replace("-", "")


def _norm_date(raw: Any) -> str:
    s = str(raw)
    return s if "-" in s else ("%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else s)


def load_universe(data_dir: Path, tdx: Optional[TdxSource], limit: int = 0, log: Log = print) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
    rows: List[Tuple[Any, ...]] = []
    db, source = data_dir / "ths_board.db", ""
    if db.is_file():
        try:
            rows = _ro_query(db, "SELECT m.stock, b.code, b.name FROM board_member m JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 ORDER BY m.stock")
            source = "ths_board.db::board+board_member（sw_level=2）"
        except sqlite3.Error as exc:
            log("ths_board.db 读取失败（%s），改问 eltdx 要股票池" % exc)
    universe: List[Dict[str, str]] = []
    if rows:
        seen = set()
        for code6, scode, sname in rows:
            c = str(code6).zfill(6)
            if c not in seen:
                seen.add(c)
                universe.append({"code6": c, "ts_code": ts_code_of(c), "sector_code": str(scode or ""), "sector_name": str(sname or ""), "name": ""})
    elif tdx is not None and tdx.available:
        universe = [{"code6": it["code6"], "ts_code": it["ts_code"], "sector_code": "", "sector_name": "", "name": it["name"]} for it in tdx.universe()]
        source = "eltdx:latest_stock_list（无行业归属 → 板块因子缺）"
    else:
        log("没有股票池源：ths_board.db 缺失且 eltdx 不可用")
    names = _name_map(data_dir)
    for row in universe:
        if not row["name"]:
            row["name"] = names.get(row["code6"], "")
    if limit:
        universe = universe[:limit]
    return universe, {"source": source, "n": len(universe), "n_sectors": len({r["sector_code"] for r in universe if r["sector_code"]})}


def _name_map(data_dir: Path) -> Dict[str, str]:
    path = data_dir / "stock_names.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        names = raw.get("names") if isinstance(raw, dict) else None
        return {str(k): str(v) for k, v in names.items() if v} if isinstance(names, dict) else {}
    except (OSError, ValueError):
        return {}


def _share_deltas(dates: Sequence[str], totals: Dict[str, float], by_date_stock: Dict[str, Dict[str, float]], windows: Sequence[int], codes: Sequence[str]) -> Dict[str, Col]:
    out: Dict[str, Col] = {}
    for w in windows:
        vals: Col = {c: None for c in codes}
        if w < len(dates):
            d0, dw = dates[0], dates[w]
            t0, tw = totals.get(d0), totals.get(dw)
            cur, base = by_date_stock.get(d0, {}), by_date_stock.get(dw, {})
            if t0 and tw:
                for c in codes:
                    a1, a0 = cur.get(c), base.get(c)
                    if a1 is not None and a0 is not None:
                        vals[c] = a1 / t0 - a0 / tw
        out["fund_w%d" % w] = vals
    return out


def fund_factor(data_dir: Path, asof: str, codes: Sequence[str], windows: Sequence[int], window_weights: Sequence[float],
                tdx: Optional[TdxSource], reuse: Optional[Dict[str, List[Bar]]] = None, log: Log = print) -> FactorResult:
    ww = [float(x) for x in window_weights]
    db = data_dir / "amv_board.db"
    if db.is_file():
        try:
            subs, meta = _amv_windows(db, asof, codes, windows)
            res = FactorResult("fund", subs, ww, ["pct"] * len(windows), make_status("fund", MODE_PRIMARY, "amv_share", "amv_board.db::stock_amv+daily_total（%s）" % meta.get("date")), meta)
            if res.usable():
                return res
            log("AMV 库样本不足（%d 只 < %d），改走成交额份额替代" % (res.coverage(), MIN_XS))
        except sqlite3.Error as exc:
            log("AMV 库读取失败（%s），改走成交额份额替代" % exc)

    bars = reuse if reuse and any(b.amount > 0 for rows in reuse.values() for b in rows[:1]) else None
    if bars is None:
        if tdx is None or not tdx.available:
            return FactorResult("fund", {}, ww, ["pct"] * len(windows), make_status("fund", MODE_MISSING, "无", reason="amv_board.db 缺且 eltdx 不可用"), {})
        t0 = time.time()
        bars = tdx.panel(list(codes))
        log("eltdx 成交额份额：取回 %d 只，%.1fs" % (len(bars), time.time() - t0))

    subs, meta = _turnover_windows(bars, windows, codes, asof)
    return FactorResult("fund", subs, ww, ["pct"] * len(windows), make_status("fund", MODE_SUBSTITUTE, "turnover_share", "eltdx 个股日线成交额（%s，%d 只）" % (meta.get("date"), len(bars)), reason="amv_board.db 缺失或样本不足"), meta)


def _amv_windows(db: Path, asof: str, codes: Sequence[str], windows: Sequence[int]) -> Tuple[Dict[str, Col], Dict[str, Any]]:
    need = max(windows) + 1
    con = ro(db)
    try:
        picked = [d for (d,) in con.execute("SELECT DISTINCT date FROM stock_amv ORDER BY date DESC") if _norm_date(d) <= asof][:need]
        total = {_norm_date(d): float(v) for d, v in con.execute("SELECT date, total FROM daily_total") if v is not None}
        amv: Dict[str, Dict[str, float]] = {}
        if picked:
            for d, s, v in con.execute("SELECT date, stock, amv FROM stock_amv WHERE date >= ?", (picked[-1],)):
                if v is not None:
                    amv.setdefault(_norm_date(d), {})[str(s).zfill(6)] = float(v)
    finally:
        con.close()
    dates = [_norm_date(d) for d in picked]
    return _share_deltas(dates, total, amv, windows, codes), {"date": dates[0] if dates else None, "dates": dates[:need]}


def _turnover_windows(bars: Dict[str, List[Bar]], windows: Sequence[int], codes: Sequence[str], asof: str) -> Tuple[Dict[str, Col], Dict[str, Any]]:
    asof8 = _d8(asof)
    by_date: Dict[str, Dict[str, float]] = {}
    n_amt = 0
    for code in codes:
        m = {b.date8: b.amount for b in (bars.get(code) or []) if b.date8 <= asof8 and is_num(b.amount) and b.amount > 0}
        if m:
            n_amt += 1
            for d, a in m.items():
                by_date.setdefault(d, {})[code] = a
    keep = sorted(by_date, reverse=True)[: max(windows) + 1]
    if not keep:
        return {}, {"date": None, "dates": []}
    totals = {d: sum(by_date[d].values()) for d in keep}
    return _share_deltas(keep, totals, by_date, windows, codes), {"date": keep[0], "dates": keep, "n_with_amount": n_amt}


def sector_factor(data_dir: Path, asof: str, codes: Sequence[str], sector_of: Dict[str, str], price_bars: Optional[Dict[str, List[Bar]]], log: Log = print) -> FactorResult:
    temp = _sector_temp(data_dir)
    if temp:
        temps, meta = temp
        res = FactorResult("sector", {"sector_temp": {c: temps.get(sector_of.get(c, "")) for c in codes}}, [1.0], ["raw"], make_status("sector", MODE_PRIMARY, "sector_temp", "panel/sector_temp_latest.json（%s）" % meta.get("date")), meta)
        if res.usable():
            return res
        log("板块温度覆盖不足（%d 只 < %d），改走板块涨幅替代" % (res.coverage(), MIN_XS))

    pct, meta = _sector_pct(data_dir, asof, sector_of, price_bars)
    if pct:
        res = FactorResult("sector", {"sector_pct": {c: pct.get(sector_of.get(c, "")) for c in codes}}, [1.0], ["pct"], make_status("sector", MODE_SUBSTITUTE, meta["use"], meta["detail"], reason=meta["reason"]), meta)
        if res.usable():
            return res
        log("板块涨幅覆盖不足（%d 只）" % res.coverage())
    return FactorResult("sector", {}, [1.0], ["pct"], make_status("sector", MODE_MISSING, "无", reason="无板块温度文件、无板块指数、且无行业成分"), {})


def _sector_temp(data_dir: Path) -> Optional[Tuple[Dict[str, float], Dict[str, Any]]]:
    path = data_dir / "panel" / "sector_temp_latest.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    boards = [b for b in (payload.get("boards") or []) if b.get("level") == "L2"]
    if len(boards) < MIN_XS:
        return None
    ranks = {key: pct_rank([b.get(key) for b in boards]) for key in ("amv_pct", "pct", "weight_delta")}
    temps = {str(b["code"]): float(v) for i, b in enumerate(boards) if b.get("code") and (v := weighted_mean([ranks["amv_pct"][i], ranks["pct"][i], ranks["weight_delta"][i]], [1.0, 1.0, 1.0])) is not None}
    return temps, {"date": payload.get("date"), "generated_at": payload.get("generated_at"), "n_boards": len(payload.get("boards") or []), "n_l2": len(boards), "n_temp": len(temps)}


def _sector_pct(data_dir: Path, asof: str, sector_of: Dict[str, str], price_bars: Optional[Dict[str, List[Bar]]]) -> Tuple[Dict[str, float], Dict[str, Any]]:
    wanted, db = {s for s in sector_of.values() if s}, data_dir / "ths_index.db"
    if db.is_file() and wanted:
        try:
            con = ro(db)
            try:
                upto = [str(r[0]) for r in con.execute("SELECT DISTINCT date FROM index_daily ORDER BY date") if _norm_date(r[0]) <= asof]
                d0, prev = (upto[-1], upto[-2]) if len(upto) >= 2 else (None, None)
                rows = con.execute("SELECT code, date, c FROM index_daily WHERE date IN (?, ?)", (d0, prev)).fetchall() if d0 and prev else []
            finally:
                con.close()
            closes: Dict[str, Dict[str, float]] = {}
            for code, date, c in rows:
                if c:
                    closes.setdefault(str(code), {})[str(date)] = float(c)
            hit = {s: (closes[s][d0] / closes[s][prev] - 1.0) * 100.0 for s in wanted if s in closes and d0 in closes[s] and prev in closes[s] and closes[s][prev] > 0}
            if len(hit) >= MIN_XS:
                return hit, {"use": "board_pct", "date": _norm_date(d0), "detail": "ths_index.db::index_daily 板块指数涨跌幅（%s）" % _norm_date(d0), "reason": "板块温度文件缺失", "n_boards": len(hit)}
        except sqlite3.Error:
            pass

    if price_bars and sector_of:
        agg: Dict[str, List[float]] = {}
        for code, bars in price_bars.items():
            sec = sector_of.get(code)
            if sec and len(bars) >= 2 and bars[-2].close > 0:
                agg.setdefault(sec, []).append((bars[-1].close / bars[-2].close - 1.0) * 100.0)
        pct = {k: sum(v) / len(v) for k, v in agg.items() if v}
        if pct:
            return pct, {"use": "member_pct", "date": None, "detail": "成分股等权涨幅（%d 个板块 / %d 只成分）" % (len(pct), sum(len(v) for v in agg.values())), "reason": "板块温度与板块指数均不可用", "n_boards": len(pct)}
    return {}, {"use": "none", "detail": "", "reason": ""}


def price_factor(data_dir: Path, asof: str, universe: Sequence[Dict[str, str]], tdx: Optional[TdxSource], index_src: str = "auto", log: Log = print) -> Tuple[FactorResult, FactorResult, Dict[str, Any], Optional[Dict[str, List[Bar]]]]:
    codes = [u["code6"] for u in universe]
    use_primary, reason, meta, panel, floats = False, "", {}, None, {}
    db = data_dir / "track_pool.db"
    if db.is_file():
        try:
            panel, floats, meta = _track_pool_panel(db, codes, asof, log)
            use_primary, reason = bool(panel), "" if panel else "track_pool.db 面板为空（无 K 线或复权因子）"
        except sqlite3.Error as exc:
            reason = "track_pool.db 读取失败（%s）" % exc
            log(reason)

    if not panel and tdx is not None and tdx.available:
        log("趋势/量价改走 eltdx 个股日线 …")
        t0 = time.time()
        panel, floats, meta = _tdx_panel(tdx, codes, asof, log)
        meta["elapsed_s"], reason, use_primary = round(time.time() - t0, 1), reason or "track_pool.db 缺失", False

    if not panel:
        status = make_status("trend", MODE_MISSING, "无", reason=reason or "track_pool.db 与 eltdx 均不可用")
        return FactorResult("trend", {}, [], [], status, {}), FactorResult("volprice", {}, [], [], status, {}), meta, None

    idx_close, idx_used = _index_close(data_dir, asof, tdx, index_src, log)
    trend, volp, stats = _compute_price_subs(panel, floats, idx_close, meta.get("calendar") or [])
    mode, usage = (MODE_PRIMARY, "track_pool_kline") if use_primary else (MODE_SUBSTITUTE, "eltdx_daily")
    detail = "%s（K 线至 %s；沪深300 源 %s）" % ("track_pool.db::kline+factor+float_shares_events" if use_primary else "eltdx 个股日线（前复权）", meta.get("last_date"), idx_used or "缺")
    meta = {**meta, "index_src": idx_used, "subs": stats, "float_note": meta.get("float_note", "")}
    return (
        FactorResult("trend", trend, [1.0, 1.0], ["pct", "pct"], make_status("trend", mode, usage, detail, reason=reason), dict(meta)),
        FactorResult("volprice", volp, [1.0, 1.0], ["neg", "pct"], make_status("volprice", mode, usage, detail, reason=reason), dict(meta)),
        meta, panel,
    )


def _price_decimals(code6: str) -> int:
    return 3 if (code6[:1] == "5" or code6[:2] in ("15", "16", "18")) else 2


def _calendar(con: sqlite3.Connection) -> List[str]:
    cal = sorted(str(r[0]) for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE ts_code='000001.SZ' ORDER BY trade_date DESC LIMIT 90"))
    if cal:
        return cal
    ref = con.execute("SELECT ts_code FROM kline GROUP BY ts_code ORDER BY MAX(trade_date) DESC LIMIT 1").fetchone()
    return sorted(str(r[0]) for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE ts_code=? ORDER BY trade_date DESC LIMIT 90", (ref[0],))) if ref else []


def _track_pool_panel(db: Path, codes: Sequence[str], asof: str, log: Log) -> Tuple[Dict[str, List[Bar]], Dict[str, float], Dict[str, Any]]:
    ts_to_code, end8 = {ts_code_of(c): c for c in codes}, _d8(asof)
    con = ro(db)
    try:
        cal = _calendar(con)
        if not cal:
            raise sqlite3.Error("kline 无交易日历")
        end = asof if "-" in cal[0] else end8
        rows = con.execute("SELECT k.ts_code, k.trade_date, k.close, k.vol, f.qfq_scale, f.qfq_offset FROM kline k JOIN factor f ON k.ts_code=f.ts_code AND k.trade_date=f.trade_date WHERE k.trade_date >= ? AND k.trade_date <= ? ORDER BY k.ts_code, k.trade_date", (cal[0], min(end, cal[-1]))).fetchall()
        events: Dict[str, Tuple[List[int], List[float]]] = {}
        for ts, eff, fs in con.execute("SELECT ts_code, eff_date, float_shares FROM float_shares_events WHERE float_shares IS NOT NULL AND float_shares > 0 ORDER BY ts_code, eff_date"):
            ek, ev = events.setdefault(str(ts), ([], []))
            ek.append(int(eff))
            ev.append(float(fs))
        anchor = {str(t): float(v) for t, v in con.execute("SELECT ts_code, float_shares FROM float_anchor WHERE float_shares > 0")}
    finally:
        con.close()

    panel: Dict[str, List[Bar]] = {}
    last_fs: Dict[str, float] = {}
    for ts, d, close_raw, vol, sc, of in rows:
        code = ts_to_code.get(str(ts))
        if code is None or close_raw is None or sc is None or of is None:
            continue
        close = round(float(close_raw) * float(sc) + float(of), _price_decimals(code))
        if close > 0:
            fs = _pit_float(events.get(str(ts)), anchor.get(str(ts)), str(d))
            panel.setdefault(code, []).append(Bar(str(d), close, float(vol or 0.0), 0.0, fs))
            last_fs[code] = fs
    for bars in panel.values():
        bars.sort(key=lambda b: b.date8)
    last_date = max((b[-1].date8 for b in panel.values() if b), default=None)
    log("track_pool 面板 %d 只 / K 线至 %s" % (len(panel), last_date))
    return panel, last_fs, {"source": "track_pool.db::kline+factor+float_shares_events", "calendar": cal, "last_date": last_date, "n_codes": len(panel), "float_note": "PIT 流通股本（as-of 对齐）"}


def _pit_float(events: Optional[Tuple[List[int], List[float]]], anchor: Optional[float], date8: str) -> float:
    if events:
        pos = bisect.bisect_right(events[0], int(date8)) - 1
        return float(events[1][pos]) if pos >= 0 else 0.0
    return float(anchor) if anchor else 0.0


def _tdx_panel(tdx: TdxSource, codes: Sequence[str], asof: str, log: Log) -> Tuple[Dict[str, List[Bar]], Dict[str, float], Dict[str, Any]]:
    bars, profiles, asof8 = tdx.panel(list(codes)), tdx.profiles(list(codes)), _d8(asof)
    panel: Dict[str, List[Bar]] = {}
    floats: Dict[str, float] = {}
    for code, rows in bars.items():
        keep = [b for b in rows if b.date8 <= asof8]
        if len(keep) >= 2:
            fs = float(profiles.get(code) or 0.0)
            floats[code] = fs
            panel[code] = [Bar(b.date8, b.close, b.vol_lots, b.amount, fs) for b in keep]
    calendar = sorted({b.date8 for rows in panel.values() for b in rows})
    last_date = calendar[-1] if calendar else None
    log("eltdx 面板 %d 只 / K 线至 %s" % (len(panel), last_date))
    return panel, floats, {"source": "eltdx:bars.get(adjust=qfq)", "calendar": calendar, "last_date": last_date, "n_codes": len(panel), "float_note": "流通股本用当前快照（eltdx 无历史股本序列），换手率历史值有偏"}


def _index_close(data_dir: Path, asof: str, tdx: Optional[TdxSource], index_src: str, log: Log) -> Tuple[Dict[str, float], str]:
    order = {"auto": ("ths", "kline", "eltdx"), "ths": ("ths",), "kline": ("kline",), "eltdx": ("eltdx",)}.get(index_src, ("ths", "kline", "eltdx"))
    sql_map = {
        "ths": ("ths_index.db", "SELECT date, c FROM index_daily WHERE code='000300.SH' ORDER BY date DESC LIMIT 60", "ths_index.db::index_daily(000300.SH)"),
        "kline": ("track_pool.db", "SELECT trade_date, close FROM kline WHERE ts_code='000300.SH' ORDER BY trade_date DESC LIMIT 60", "track_pool.db::kline(000300.SH)"),
    }
    for src in order:
        if src in sql_map and (db := data_dir / sql_map[src][0]).is_file():
            try:
                out = {_d8(_norm_date(d)): float(c) for d, c in _ro_query(db, sql_map[src][1]) if c}
                if out:
                    return out, sql_map[src][2]
            except sqlite3.Error:
                continue
        elif src == "eltdx" and tdx is not None and tdx.available:
            out, label = tdx.index_close()
            if out:
                return out, label
    log("沪深300 序列全部不可用 → 趋势维只剩均线排列（相对超额缺项）")
    return {}, ""


def _compute_price_subs(panel: Dict[str, List[Bar]], floats: Dict[str, float], idx_close: Dict[str, float], calendar: Sequence[str]) -> Tuple[Dict[str, Col], Dict[str, Col], Dict[str, Any]]:
    codes = list(panel)
    ma, excess, turnover, volratio = ({c: None for c in codes} for _ in range(4))
    cal = list(calendar)
    stale_cut, n_short = (cal[-5] if len(cal) >= 5 else (cal[0] if cal else "")), 0
    for code, bars in panel.items():
        if len(bars) < 60 or (stale_cut and bars[-1].date8 < stale_cut):
            n_short += 1
            continue
        closes = [b.close for b in bars]
        ma5, ma20, ma60 = sum(closes[-5:]) / 5.0, sum(closes[-20:]) / 20.0, sum(closes[-60:]) / 60.0
        ma[code] = 50.0 * (ma5 > ma20) + 50.0 * (ma20 > ma60)
        i1, i0 = idx_close.get(bars[-1].date8), idx_close.get(bars[-21].date8)
        if closes[-21] > 0 and i1 and i0 and i0 > 0:
            excess[code] = (closes[-1] / closes[-21] - 1.0 - (i1 / i0 - 1.0)) * 100.0
        turns = [b.vol_lots / fs * 100.0 for b in bars[-20:] if (fs := (b.float_shares or floats.get(code, 0.0))) > 0]
        if len(turns) >= 10:
            turnover[code] = sum(turns) / len(turns)
        v60 = sum(b.vol_lots for b in bars[-60:]) / 60.0
        if v60 > 0:
            volratio[code] = (sum(b.vol_lots for b in bars[-5:]) / 5.0) / v60
    stats = {"n_codes": len(codes), "n_scored": len(codes) - n_short, "n_insufficient": n_short, "stale_cut": stale_cut, "n_excess": sum(1 for v in excess.values() if is_num(v)), "n_turnover": sum(1 for v in turnover.values() if is_num(v))}
    return {"trend_ma": ma, "trend_excess": excess}, {"vp_turnover": turnover, "vp_volratio": volratio}, stats


def valuation_factor(out_dir: Path, asof: str, codes: Sequence[str], offline: bool, log: Log = print) -> FactorResult:
    d8, raw = _d8(asof), {}
    cache = out_dir / "cache" / ("valuation_%s.json" % d8)
    if cache.is_file():
        try:
            loaded = json.loads(cache.read_text(encoding="utf-8")) or {}
            raw = {str(k): v for k, v in loaded.items()} if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            raw = {}
    used_cache = bool(raw)
    if len(raw) < len(codes) * 0.8 and not offline:
        log("估值快照拉取腾讯批量行情（%d 只）…" % len(codes))
        t0 = time.time()
        fetched = _tencent_batch(codes)
        log("腾讯批量 %d 只 / %.1fs" % (len(fetched), time.time() - t0))
        if fetched:
            raw, used_cache = fetched, False
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    pe, pb, names = {c: None for c in codes}, {c: None for c in codes}, {}
    for c in codes:
        v = raw.get(c)
        if v and len(v) >= 3:
            if v[0]:
                names[c] = str(v[0])
            if is_num(v[1]) and float(v[1]) > 0:
                pe[c] = float(v[1])
            if is_num(v[2]) and float(v[2]) > 0:
                pb[c] = float(v[2])
    if not raw:
        return FactorResult("value", {}, [1.0, 1.0], ["neg", "neg"], make_status("value", MODE_MISSING, "无", reason="估值快照缓存与腾讯行情均不可用"), {"n_raw": 0})
    detail = ("估值快照缓存（%s）" % d8) if used_cache else "腾讯批量行情 qt.gtimg.cn（当日快照）"
    return FactorResult("value", {"val_pe": pe, "val_pb": pb}, [1.0, 1.0], ["neg", "neg"], make_status("value", MODE_PRIMARY, "valuation_cache" if used_cache else "valuation_snapshot", detail), {"n_raw": len(raw), "names": names})


def _tencent_batch(codes: Sequence[str], timeout: float = 8.0) -> Dict[str, List[Any]]:
    def _pf(s: str) -> Optional[float]:
        try:
            return float(s) if s not in ("", "-") else None
        except ValueError:
            return None
    out: Dict[str, List[Any]] = {}
    for i in range(0, len(codes), 60):
        q, text = ",".join(("sh" if c[0] == "6" else "sz" if c[0] in "03" else "bj") + c for c in codes[i : i + 60]), ""
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(urllib.request.Request("http://qt.gtimg.cn/q=" + q, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as resp:
                    text = resp.read().decode("gbk", "ignore")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.4)
        for line in text.split("\n"):
            if "=" in line and len(f := line.split("=", 1)[1].strip().strip(";").strip('"').split("~")) >= 47:
                out[str(f[2])] = [f[1], _pf(f[39]), _pf(f[46])]
        time.sleep(0.05)
    return out


def quality_factor(data_dir: Path, asof: str, codes: Sequence[str]) -> FactorResult:
    db = data_dir / "track_pool.db"
    if not db.is_file():
        return FactorResult("quality", {}, [1.0, 1.0], ["pct", "pct"], make_status("quality", MODE_MISSING, "无", reason="track_pool.db 缺失（无 fundamental 表）"), {})
    d8 = _d8(asof)
    try:
        rows = _ro_query(db, "SELECT f.ts_code, f.report_date, f.roe, f.net_growth FROM fundamental f WHERE REPLACE(f.announce_time,'-','') <= ? AND f.report_date = (SELECT MAX(g.report_date) FROM fundamental g WHERE g.ts_code = f.ts_code AND REPLACE(g.announce_time,'-','') <= ?)", (d8, d8))
    except sqlite3.Error as exc:
        return FactorResult("quality", {}, [1.0, 1.0], ["pct", "pct"], make_status("quality", MODE_MISSING, "无", reason="fundamental 表不可读（%s）" % exc), {})
    roe, growth, reports, known = {c: None for c in codes}, {c: None for c in codes}, {}, set(codes)
    for ts, report_date, roe_v, growth_v in rows:
        code = str(ts).split(".")[0].zfill(6)
        if code in known:
            if is_num(roe_v):
                roe[code] = float(roe_v)
            if is_num(growth_v):
                growth[code] = float(growth_v)
            if report_date:
                reports[str(report_date)] = reports.get(str(report_date), 0) + 1
    latest, n = (max(reports.items(), key=lambda kv: kv[1])[0] if reports else None), sum(1 for v in roe.values() if is_num(v))
    return FactorResult("quality", {"q_roe": roe, "q_growth": growth}, [1.0, 1.0], ["pct", "pct"], make_status("quality", MODE_PRIMARY, "fundamental", "track_pool.db::fundamental（PIT，最新报告期 %s，%d 只）" % (latest, n)), {"latest_report": latest, "n": n})
