# -*- coding: utf-8 -*-
"""watchlist 日更库富化：多空四态 / 板块归属 / 背离 / 主力资金 / 买点徽标与批量预热。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")

_WATCH_SIG_META: Dict[str, Tuple[str, str, str]] = {
    "B1_W": ("B1", "b1", "B1·低位整理（ENV_OK + J<16，尚未出现阳线转强确认）"),
    "B1_Y": ("B1", "y", "B1·阳线转强（J<16 + RSI6 上行 + 收阳）"),
    "TOP_RES": ("B1", "r", "B1·砖首转强（砖型图首根走强 + J 低位）"),
    "B2": ("B2", "b2", "B2 放量突破"),
    "B3": ("B3", "b3", "B3 回踩缩量（B2 次日缩量下探企稳）"),
    "A_GOLD": ("针", "y", "黄金针（仅日线）"),
    "B_WHITE": ("针", "w", "白金针"),
    "MOM": ("动", "mo", "动能选股"),
    "ZHU_P": ("砖", "zhu-p", "砖形图·终极起爆（个股｜均线多头 + 3~12 天动态横盘 + 反转确立）"),
    "周": ("周", "wk", "周线B1（每周五更新）"),
    "WEEK_B1": ("周", "wk", "周线B1（每周五更新）"),
    "SD_ENTRY": ("首进", "sd-e", "五日线·首进（站上MA5+连续3日放量+7日内巨量1-2次，且真业绩）"),
    "SD_REENTRY": ("回马", "sd-r", "五日线·回马枪（巨量+距MA5 -4~-5%+MA5向上+近30日破位后5-10日）"),
}

def _db_ttl(owner: Any) -> float:
    return float(_store._opt(owner, "DB_TTL_S", _store.DB_TTL_S))

def _amv_lib(ctx: Any, owner: Any = None):
    if owner is not None and callable(fn := getattr(owner, "_amv_lib", None)):
        return fn(ctx)
    if callable(getter := getattr(ctx, "lib", None)):
        with contextlib.suppress(Exception):
            return getter("amv_regime")
    return None

def _q(ctx: Any, db: str, sql: str, params: Sequence[Any] = ()) -> Optional[List[Tuple[Any, ...]]]:
    with _store._db(ctx, db) as conn:
        if conn is not None:
            with contextlib.suppress(Exception):
                return _store._rows(conn, sql, params)
    return None

def _chunk_rows(conn: Any, sql_tpl: str, keys: List[str],
                prefix: Sequence[Any] = (), suffix: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    out: List[Tuple[Any, ...]] = []
    for ch in _store._chunks(keys):
        out.extend(_store._rows(conn, sql_tpl.format(ph=",".join("?" for _ in ch)), (*prefix, *ch, *suffix)))
    return out

def _eval_regime(lib: Any, vals: List[Optional[float]], dates: Optional[List[Any]] = None) -> Optional[str]:
    if lib and vals:
        with contextlib.suppress(Exception):
            series = lib.compute_regime(dates, vals)["state"] if dates is not None else lib.stock_state_series(vals)
            return series[-1] if series else None
    return None

def _calc_div(amv: Dict[Any, float], alive: Dict[Any, float], win: int = 5) -> Optional[float]:
    ds = sorted(set(amv) & set(alive))
    if len(ds) < win + 1:
        return None
    m0, m1, a0, a1 = amv[ds[0]], amv[ds[-1]], alive[ds[0]], alive[ds[-1]]
    if m0 and m1 and a0 and a1:
        with contextlib.suppress(ZeroDivisionError):
            return round((m1 / m0 - 1) * 100 - ((m1 / a1) / (m0 / a0) - 1) * 100, 2)
    return None

def _calc_flow(val: Any) -> Optional[float]:
    if val is not None:
        with contextlib.suppress(TypeError, ValueError):
            return round(float(val) / 1e4, 2)
    return None

def _assign_lv(entry: Dict[str, Any], code: Any, name: Any, lv: Any) -> None:
    with contextlib.suppress(TypeError, ValueError):
        lvi = int(lv)
        if lvi == 2 and entry["l2"] is None:
            entry["l2"] = {"code": code, "name": name}
        elif lvi == 3 and entry["l3"] is None:
            entry["l3"] = {"code": code, "name": name}

def _stock_regime(ctx: Any, code6: str, owner: Any = None) -> Optional[str]:
    def build() -> Optional[str]:
        lib = _amv_lib(ctx, owner)
        rows = _q(ctx, "amv_board.db", "SELECT amv FROM stock_amv WHERE stock=? ORDER BY date", (code6,)) if lib else None
        return _eval_regime(lib, [float(r[0]) if r[0] is not None else None for r in (rows or [])])
    return _store._cached("regime:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)

def _sector_of(ctx: Any, code6: str, owner: Any = None) -> Dict[str, Any]:
    def build() -> Dict[str, Any]:
        out: Dict[str, Any] = {"l2": None, "l3": None}
        for code, name, lv in _q(ctx, "ths_board.db", "SELECT b.code,b.name,b.sw_level FROM board_member mb JOIN board b ON b.code=mb.board_code WHERE mb.stock=?", (code6,)) or []:
            _assign_lv(out, code, name, lv)
        return out
    return _store._cached("sec_of:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)

def _sector_regime(ctx: Any, level: Any, code: Any, owner: Any = None) -> Optional[str]:
    def build() -> Optional[str]:
        lib = _amv_lib(ctx, owner)
        rows = _q(ctx, "amv_board.db", "SELECT date,amv FROM sector_daily WHERE level=? AND code=? ORDER BY date", (level, code)) if lib else None
        return _eval_regime(lib, [float(r[1]) if r[1] is not None else None for r in rows], [r[0] for r in rows]) if rows else None
    return _store._cached(f"sec_regime:{level}:{code}", build, _db_ttl(owner), persist=True, ctx=ctx)

def _sector_meta(ctx: Any, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    def build() -> Optional[Dict[str, Any]]:
        rows = _q(ctx, "amv_board.db", "SELECT level,name FROM sector_meta WHERE code=?", (code,))
        return {"level": rows[0][0], "name": rows[0][1]} if rows else None
    return _store._cached("sec_meta:" + code, build, _db_ttl(owner), persist=True, ctx=ctx)

def _sector_quote(ctx: Any, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    def build() -> Optional[Dict[str, Any]]:
        rows = _q(ctx, "amv_board.db", "SELECT date,pct FROM board_flow WHERE board_code=? AND pct IS NOT NULL ORDER BY date DESC LIMIT 1", (code,))
        return {"date": rows[0][0], "pct": rows[0][1]} if rows else None
    return _store._cached("sec_quote:" + code, build, _db_ttl(owner), persist=True, ctx=ctx)

def _sector_members_map(ctx: Any, board_codes: List[str], owner: Any = None) -> Dict[str, List[str]]:
    uniq = sorted({str(c).strip() for c in (board_codes or []) if str(c or "").strip()})
    if not uniq:
        return {}
    ttl, out, missing = _db_ttl(owner), {}, []
    for bc in uniq:
        ok, val = _store._cache_get("sec_members:" + bc, ttl, ctx=ctx)
        if ok:
            out[bc] = list(val)
        else:
            missing.append(bc)
    if not missing:
        return out
    fetched: Dict[str, List[str]] = {bc: [] for bc in missing}
    with _store._db(ctx, "ths_board.db") as conn:
        if conn is not None:
            for tbl, col in (("board_member", "board_code"), ("concept_member", "concept_code"), ("broad_index_member", "index_code")):
                unresolved = [bc for bc in missing if not fetched[bc]]
                if not unresolved:
                    break
                with contextlib.suppress(Exception):
                    for bcode, stock in _chunk_rows(conn, f"SELECT {col},stock FROM {tbl} WHERE {col} IN ({{ph}})", unresolved):
                        bc, st = str(bcode or "").strip(), str(stock or "").strip()
                        if bc in fetched and st:
                            fetched[bc].append(st)
    for bc, mems in fetched.items():
        _store._cache_put("sec_members:" + bc, mems, ctx=ctx)
        out[bc] = mems
    return out

def _amv_latest_date(ctx: Any) -> Optional[str]:
    def build() -> Optional[str]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is not None:
                for sql in ("SELECT MAX(date) FROM daily_total", "SELECT MAX(date) FROM board_flow"):
                    with contextlib.suppress(Exception):
                        rows = _store._rows(conn, sql)
                        if rows and rows[0][0]:
                            return str(rows[0][0])
        return None
    return _store._cached("amv_latest_date", build, _store.CACHE_TTL_S, persist=False, ctx=ctx)

def _stock_div(ctx: Any, code6: str, win: int = 5, owner: Any = None) -> Optional[float]:
    def build() -> Optional[float]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is not None:
                with contextlib.suppress(Exception):
                    amv = {d: v for d, v in _store._rows(conn, "SELECT date,amv FROM stock_amv WHERE stock=? ORDER BY date DESC LIMIT ?", (code6, win + 1)) if v}
                    alive = {d: v for d, v in _store._rows(conn, "SELECT date,alive FROM stock_state WHERE stock=? ORDER BY date DESC LIMIT ?", (code6, win + 1)) if v}
                    return _calc_div(amv, alive, win)
        return None
    return _store._cached(f"div:{code6}:{win}", build, _db_ttl(owner), persist=True, ctx=ctx)

def _stock_flow(ctx: Any, code6: str, owner: Any = None) -> Optional[float]:
    def build() -> Optional[float]:
        rows = _q(ctx, "amv_board.db", "SELECT main_flow FROM stock_flow WHERE stock_code=? ORDER BY date DESC LIMIT 1", (code6,))
        return _calc_flow(rows[0][0]) if rows else None
    return _store._cached("flow:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)

def _parse_badges(row: Any) -> List[Dict[str, Any]]:
    if not row:
        return []
    out, seen = [], set()
    for cell in (row[0], row[1]):
        for s in (str(cell).split(",") if cell else ()):
            if s and s not in seen and (meta := _WATCH_SIG_META.get(s)):
                seen.add(s)
                out.append({"label": meta[0], "cls": meta[1], "desc": meta[2]})
    return out

def _stock_badges(ctx: Any, ts_code: str, code6: str, owner: Any = None) -> List[Dict[str, Any]]:
    def build() -> List[Dict[str, Any]]:
        with _store._db(ctx, "buy_signal.db") as conn:
            if conn is not None:
                keys = [ts_code] + ([code6] if code6 != ts_code else [])
                for sql in ("SELECT daily_sigs,weekly_sigs FROM stock_signal WHERE stock=?", "SELECT daily_sigs,NULL FROM etf_signal WHERE etf=?"):
                    with contextlib.suppress(Exception):
                        for k in keys:
                            if rows := _store._rows(conn, sql, (k,)):
                                return _parse_badges(rows[0])
        return []
    return _store._cached("badges:" + ts_code, build, _db_ttl(owner), persist=True, ctx=ctx)

def _warm_ths_and_signals(ctx: Any, stock_pairs: List[Tuple[str, str]], stock_c6: List[str], ttl: float) -> None:
    if need_sec := [c6 for c6 in stock_c6 if not _store._is_cached("sec_of:" + c6, ttl=ttl, ctx=ctx)]:
        with _store._db(ctx, "ths_board.db") as conn, contextlib.suppress(Exception):
            if conn is not None:
                sec_map = {c6: {"l2": None, "l3": None} for c6 in need_sec}
                sql = "SELECT mb.stock,b.code,b.name,b.sw_level FROM board_member mb JOIN board b ON b.code=mb.board_code WHERE mb.stock IN ({ph})"
                for st, bcode, bname, lv in _chunk_rows(conn, sql, need_sec):
                    if st in sec_map:
                        _assign_lv(sec_map[st], bcode, bname, lv)
                for c6, val in sec_map.items():
                    _store._store_cached("sec_of:" + c6, val, persist=True, ctx=ctx)
    if need_b := [(ts, c6) for ts, c6 in dict(stock_pairs).items() if not _store._is_cached("badges:" + ts, ttl=ttl, ctx=ctx)]:
        with _store._db(ctx, "buy_signal.db") as conn, contextlib.suppress(Exception):
            if conn is not None:
                stk, etf = {}, {}
                for k, ds, ws in _chunk_rows(conn, "SELECT stock,daily_sigs,weekly_sigs FROM stock_signal WHERE stock IN ({ph})", sorted({k for p in need_b for k in p})):
                    stk.setdefault(str(k), (ds, ws))
                if miss := sorted({k for ts, c6 in need_b if ts not in stk and c6 not in stk for k in (ts, c6)}):
                    with contextlib.suppress(Exception):
                        for k, ds in _chunk_rows(conn, "SELECT etf,daily_sigs FROM etf_signal WHERE etf IN ({ph})", miss):
                            etf.setdefault(str(k), (ds, None))
                for ts, c6 in need_b:
                    _store._store_cached("badges:" + ts, _parse_badges(stk.get(ts) or stk.get(c6) or etf.get(ts) or etf.get(c6)), persist=True, ctx=ctx)

def _warm_amv_batch(conn: Any, lib: Any, need_meta: List[str], need_sq: List[str], need_sreg: List[Tuple[str, str]],
                    need_reg: List[str], need_flow: List[str], need_div: List[str],
                    c30: Optional[str], c60: Optional[str], c500: Optional[str], ctx: Any) -> None:
    if need_meta:
        with contextlib.suppress(Exception):
            meta = {c: {"level": lv, "name": nm} for c, lv, nm in _chunk_rows(conn, "SELECT code,level,name FROM sector_meta WHERE code IN ({ph})", need_meta)}
            for c in need_meta:
                _store._store_cached("sec_meta:" + c, meta.get(c), persist=True, ctx=ctx)
    if need_sq:
        with contextlib.suppress(Exception):
            sq: Dict[str, Dict[str, Any]] = {}
            sql = "SELECT board_code,date,pct FROM board_flow WHERE board_code IN ({ph}) " + ("AND date>=? " if c60 else "") + "AND pct IS NOT NULL ORDER BY date DESC"
            for bc, dt, pct in _chunk_rows(conn, sql, need_sq, suffix=(c60,) if c60 else ()):
                sq.setdefault(bc, {"date": dt, "pct": pct})
            for c in need_sq:
                _store._store_cached("sec_quote:" + c, sq.get(c), persist=True, ctx=ctx)
    suf500, dt500 = ((c500,) if c500 else ()), ("AND date>=? " if c500 else "")
    if lib and need_sreg:
        with contextlib.suppress(Exception):
            by_lvl: Dict[str, List[str]] = {}
            for lv, c in need_sreg:
                by_lvl.setdefault(str(lv), []).append(str(c))
            sd_grp: Dict[Tuple[str, str], Tuple[List[str], List[Optional[float]]]] = {}
            for lv, codes in by_lvl.items():
                for code, dt, amv in _chunk_rows(conn, f"SELECT code,date,amv FROM sector_daily WHERE level=? AND code IN ({{ph}}) {dt500}ORDER BY date", sorted(set(codes)), prefix=(lv,), suffix=suf500):
                    p = sd_grp.setdefault((lv, str(code)), ([], []))
                    p[0].append(dt)
                    p[1].append(float(amv) if amv is not None else None)
            for lv, code in need_sreg:
                dates, vals = sd_grp.get((lv, code), ([], []))
                _store._store_cached(f"sec_regime:{lv}:{code}", _eval_regime(lib, vals, dates), persist=True, ctx=ctx)
    if lib and need_reg:
        with contextlib.suppress(Exception):
            rg: Dict[str, List[Optional[float]]] = {}
            for sc, amv in _chunk_rows(conn, f"SELECT stock,amv FROM stock_amv WHERE stock IN ({{ph}}) {dt500}ORDER BY date", need_reg, suffix=suf500):
                rg.setdefault(sc, []).append(float(amv) if amv is not None else None)
            for c6 in need_reg:
                _store._store_cached("regime:" + c6, _eval_regime(lib, rg.get(c6) or []), persist=True, ctx=ctx)
    suf30, dt30 = ((c30,) if c30 else ()), (" AND date>=?" if c30 else "")
    if need_flow:
        with contextlib.suppress(Exception):
            fmap: Dict[str, Optional[float]] = {}
            for sc, mf in _chunk_rows(conn, f"SELECT stock_code,main_flow FROM stock_flow WHERE stock_code IN ({{ph}}){dt30} ORDER BY date DESC", need_flow, suffix=suf30):
                fmap.setdefault(sc, _calc_flow(mf))
            for sc, val in fmap.items():
                _store._store_cached("flow:" + sc, val, persist=True, ctx=ctx)
            if not c30:
                for c6 in need_flow:
                    if c6 not in fmap:
                        _store._store_cached("flow:" + c6, None, persist=True, ctx=ctx)
    if need_div:
        with contextlib.suppress(Exception):
            amv_d: Dict[str, Dict[str, float]] = {}
            alive_d: Dict[str, Dict[str, float]] = {}
            for tbl, col, dest in (("stock_amv", "amv", amv_d), ("stock_state", "alive", alive_d)):
                for sc, dt, val in _chunk_rows(conn, f"SELECT stock,date,{col} FROM {tbl} WHERE stock IN ({{ph}}){dt30} ORDER BY date DESC", need_div, suffix=suf30):
                    if val and len(dest.setdefault(sc, {})) < 6:
                        dest[sc][dt] = float(val)
            for c6 in need_div:
                am, al = amv_d.get(c6, {}), alive_d.get(c6, {})
                if not (c30 and (len(am) < 6 or len(al) < 6)):
                    _store._store_cached(f"div:{c6}:5", _calc_div(am, al, 5), persist=True, ctx=ctx)

def _warm_enrich_batch(ctx: Any, stocks: List[Dict[str, Any]], sectors: List[Dict[str, Any]], owner: Any = None) -> None:
    ttl = _db_ttl(owner)
    stock_pairs = [(it["code"], it["code"].split(".")[0]) for it in stocks if it.get("code")]
    stock_c6 = sorted({c6 for _, c6 in stock_pairs})
    _warm_ths_and_signals(ctx, stock_pairs, stock_c6, ttl)
    sec_codes = sorted({it["code"] for it in sectors if it.get("code")})
    sec_levels: set[Tuple[str, str]] = set()
    for c6 in stock_c6:
        info = _sector_of(ctx, c6, owner=owner)
        for key, lv in (("l2", "L2"), ("l3", "L3")):
            if info.get(key):
                sec_levels.add((lv, info[key]["code"]))
    need_meta = [c for c in sec_codes if not _store._is_cached("sec_meta:" + c, ttl=ttl, ctx=ctx)]
    for c in sec_codes:
        if c not in need_meta and (m := _sector_meta(ctx, c, owner=owner)) and m.get("level"):
            sec_levels.add((str(m["level"]), c))
    need_sq = [c for c in sec_codes if not _store._is_cached("sec_quote:" + c, ttl=ttl, ctx=ctx)]
    need_reg = [c6 for c6 in stock_c6 if not _store._is_cached("regime:" + c6, ttl=ttl, ctx=ctx)]
    need_flow = [c6 for c6 in stock_c6 if not _store._is_cached("flow:" + c6, ttl=ttl, ctx=ctx)]
    need_div = [c6 for c6 in stock_c6 if not _store._is_cached(f"div:{c6}:5", ttl=ttl, ctx=ctx)]
    has_sreg = bool(need_meta) or any(not _store._is_cached(f"sec_regime:{lv}:{c}", ttl=ttl, ctx=ctx) for lv, c in sec_levels)
    if not (need_meta or need_sq or has_sreg or need_reg or need_flow or need_div):
        return
    with _store._db(ctx, "amv_board.db") as conn:
        if conn is None:
            return
        c30 = c60 = c500 = None
        with contextlib.suppress(Exception):
            if dts := _store._rows(conn, "SELECT date FROM daily_total ORDER BY date DESC LIMIT 500"):
                c500, c60, c30 = str(dts[-1][0]), str(dts[min(59, len(dts) - 1)][0]), str(dts[min(29, len(dts) - 1)][0])
        _warm_amv_batch(conn, None, need_meta, need_sq, [], [], [], [], None, c60, None, ctx)
        for c in need_meta:
            if (m := _sector_meta(ctx, c, owner=owner)) and m.get("level"):
                sec_levels.add((str(m["level"]), c))
        need_sreg = [(lv, c) for lv, c in sorted(sec_levels) if not _store._is_cached(f"sec_regime:{lv}:{c}", ttl=ttl, ctx=ctx)]
        lib = _amv_lib(ctx, owner) if (need_sreg or need_reg) else None
        _warm_amv_batch(conn, lib, [], [], need_sreg, need_reg, need_flow, need_div, c30, None, c500, ctx)
