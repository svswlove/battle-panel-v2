# -*- coding: utf-8 -*-
"""watchlist 兼容层日更库富化：多空四态 / 板块归属 / 背离 / 主力资金 / 买点徽标与批量预热。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, List, Optional, Tuple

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
    if owner is not None:
        fn = getattr(owner, "_amv_lib", None)
        if callable(fn):
            return fn(ctx)
    getter = getattr(ctx, "lib", None)
    if not callable(getter):
        return None
    try:
        return getter("amv_regime")
    except Exception:  # noqa: BLE001
        return None


def _stock_regime(ctx: Any, code6: str, owner: Any = None) -> Optional[str]:
    def build() -> Optional[str]:
        lib = _amv_lib(ctx, owner)
        if lib is None:
            return None
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                rows = _store._rows(conn, "SELECT amv FROM stock_amv WHERE stock=? ORDER BY date", (code6,))
            except Exception:  # noqa: BLE001
                return None
        vals = [float(r[0]) if r[0] is not None else None for r in rows]
        if not vals:
            return None
        try:
            series = lib.stock_state_series(vals)
        except Exception:  # noqa: BLE001
            return None
        return series[-1] if series else None

    return _store._cached("regime:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)


def _sector_of(ctx: Any, code6: str, owner: Any = None) -> Dict[str, Any]:
    def build() -> Dict[str, Any]:
        out: Dict[str, Any] = {"l2": None, "l3": None}
        with _store._db(ctx, "ths_board.db") as conn:
            if conn is None:
                return out
            try:
                rows = _store._rows(
                    conn,
                    "SELECT b.code,b.name,b.sw_level FROM board_member mb "
                    "JOIN board b ON b.code=mb.board_code WHERE mb.stock=?",
                    (code6,),
                )
            except Exception:  # noqa: BLE001
                return out
        for code, name, lv in rows:
            try:
                level = int(lv)
            except (TypeError, ValueError):
                continue
            if level == 2 and out["l2"] is None:
                out["l2"] = {"code": code, "name": name}
            elif level == 3 and out["l3"] is None:
                out["l3"] = {"code": code, "name": name}
        return out

    return _store._cached("sec_of:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)


def _sector_regime(ctx: Any, level: Any, code: Any, owner: Any = None) -> Optional[str]:
    def build() -> Optional[str]:
        lib = _amv_lib(ctx, owner)
        if lib is None:
            return None
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                rows = _store._rows(
                    conn,
                    "SELECT date,amv FROM sector_daily WHERE level=? AND code=? ORDER BY date",
                    (level, code),
                )
            except Exception:  # noqa: BLE001
                return None
        dates = [r[0] for r in rows]
        vals = [float(r[1]) if r[1] is not None else None for r in rows]
        if not vals:
            return None
        try:
            series = lib.compute_regime(dates, vals)["state"]
        except Exception:  # noqa: BLE001
            return None
        return series[-1] if series else None

    return _store._cached("sec_regime:%s:%s" % (level, code), build, _db_ttl(owner), persist=True, ctx=ctx)


def _sector_meta(ctx: Any, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    def build() -> Optional[Dict[str, Any]]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                rows = _store._rows(conn, "SELECT level,name FROM sector_meta WHERE code=?", (code,))
            except Exception:  # noqa: BLE001
                return None
        return {"level": rows[0][0], "name": rows[0][1]} if rows else None

    return _store._cached("sec_meta:" + code, build, _db_ttl(owner), persist=True, ctx=ctx)


def _sector_quote(ctx: Any, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    def build() -> Optional[Dict[str, Any]]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                rows = _store._rows(
                    conn,
                    "SELECT date,pct FROM board_flow WHERE board_code=? AND pct IS NOT NULL "
                    "ORDER BY date DESC LIMIT 1",
                    (code,),
                )
            except Exception:  # noqa: BLE001
                return None
        return {"date": rows[0][0], "pct": rows[0][1]} if rows else None

    return _store._cached("sec_quote:" + code, build, _db_ttl(owner), persist=True, ctx=ctx)


def _sector_members_map(ctx: Any, board_codes: List[str], owner: Any = None) -> Dict[str, List[str]]:
    """批量查板块成分股列表（ths_board.db：board_member / concept_member / broad_index_member，内存 TTL 缓存）。"""
    uniq = sorted({str(c).strip() for c in (board_codes or []) if str(c or "").strip()})
    if not uniq:
        return {}
    ttl = _db_ttl(owner)
    out: Dict[str, List[str]] = {}
    missing: List[str] = []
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
            for tbl, col in (
                ("board_member", "board_code"),
                ("concept_member", "concept_code"),
                ("broad_index_member", "index_code"),
            ):
                unresolved = [bc for bc in missing if not fetched[bc]]
                if not unresolved:
                    break
                try:
                    for ch in _store._chunks(unresolved):
                        ph = ",".join("?" for _ in ch)
                        for bcode, stock in _store._rows(
                            conn,
                            f"SELECT {col},stock FROM {tbl} WHERE {col} IN ({ph})",
                            tuple(ch),
                        ):
                            bc = str(bcode or "").strip()
                            st = str(stock or "").strip()
                            if bc in fetched and st:
                                fetched[bc].append(st)
                except Exception:  # noqa: BLE001 - 单测极简 ths_board.db 可能缺 concept/index 表
                    continue
    for bc, mems in fetched.items():
        _store._cache_put("sec_members:" + bc, mems, ctx=ctx)
        out[bc] = mems
    return out


def _amv_latest_date(ctx: Any) -> Optional[str]:
    """查询 amv_board.db 最新固化日期（仅用于判定当日 EOD 是否已固化，不落盘）。"""
    def build() -> Optional[str]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            for sql in (
                "SELECT MAX(date) FROM daily_total",
                "SELECT MAX(date) FROM board_flow",
            ):
                try:
                    rows = _store._rows(conn, sql)
                    if rows and rows[0][0]:
                        return str(rows[0][0])
                except Exception:  # noqa: BLE001
                    continue
        return None

    return _store._cached("amv_latest_date", build, _store.CACHE_TTL_S, persist=False, ctx=ctx)


def _stock_div(ctx: Any, code6: str, win: int = 5, owner: Any = None) -> Optional[float]:
    def build() -> Optional[float]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                amv = {d: v for d, v in _store._rows(
                    conn, "SELECT date,amv FROM stock_amv WHERE stock=? ORDER BY date DESC LIMIT ?",
                    (code6, win + 1),
                ) if v}
                alive = {d: v for d, v in _store._rows(
                    conn, "SELECT date,alive FROM stock_state WHERE stock=? ORDER BY date DESC LIMIT ?",
                    (code6, win + 1),
                ) if v}
            except Exception:  # noqa: BLE001
                return None
        ds = sorted(set(amv) & set(alive))
        if len(ds) < win + 1:
            return None
        d0, d1 = ds[0], ds[-1]
        m0, m1, a0, a1 = amv[d0], amv[d1], alive[d0], alive[d1]
        if not (m0 and m1 and a0 and a1):
            return None
        try:
            return round((m1 / m0 - 1) * 100 - ((m1 / a1) / (m0 / a0) - 1) * 100, 2)
        except ZeroDivisionError:
            return None

    return _store._cached("div:%s:%d" % (code6, win), build, _db_ttl(owner), persist=True, ctx=ctx)


def _stock_flow(ctx: Any, code6: str, owner: Any = None) -> Optional[float]:
    def build() -> Optional[float]:
        with _store._db(ctx, "amv_board.db") as conn:
            if conn is None:
                return None
            try:
                rows = _store._rows(
                    conn, "SELECT main_flow FROM stock_flow WHERE stock_code=? ORDER BY date DESC LIMIT 1",
                    (code6,),
                )
            except Exception:  # noqa: BLE001
                return None
        if not rows or rows[0][0] is None:
            return None
        try:
            return round(float(rows[0][0]) / 1e4, 2)
        except (TypeError, ValueError):
            return None

    return _store._cached("flow:" + code6, build, _db_ttl(owner), persist=True, ctx=ctx)


def _parse_badges(row: Any) -> List[Dict[str, Any]]:
    if not row:
        return []
    sigs: List[str] = []
    for cell in (row[0], row[1]):
        if cell:
            sigs += [s for s in str(cell).split(",") if s]
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for s in sigs:
        meta = _WATCH_SIG_META.get(s)
        if meta and s not in seen:
            seen.add(s)
            out.append({"label": meta[0], "cls": meta[1], "desc": meta[2]})
    return out


def _stock_badges(ctx: Any, ts_code: str, code6: str, owner: Any = None) -> List[Dict[str, Any]]:
    def build() -> List[Dict[str, Any]]:
        with _store._db(ctx, "buy_signal.db") as conn:
            if conn is None:
                return []
            try:
                rows = _store._rows(conn, "SELECT daily_sigs,weekly_sigs FROM stock_signal WHERE stock=?", (ts_code,))
                if not rows and code6 != ts_code:
                    rows = _store._rows(conn, "SELECT daily_sigs,weekly_sigs FROM stock_signal WHERE stock=?", (code6,))
                if not rows:
                    try:
                        rows = _store._rows(conn, "SELECT daily_sigs,NULL FROM etf_signal WHERE etf=?", (ts_code,))
                        if not rows and code6 != ts_code:
                            rows = _store._rows(conn, "SELECT daily_sigs,NULL FROM etf_signal WHERE etf=?", (code6,))
                    except Exception:  # noqa: BLE001
                        rows = []
            except Exception:  # noqa: BLE001
                return []
        return _parse_badges(rows[0] if rows else None)

    return _store._cached("badges:" + ts_code, build, _db_ttl(owner), persist=True, ctx=ctx)


def _warm_ths_board(ctx: Any, stock_c6: List[str], ttl: float) -> None:
    need_sec = [c6 for c6 in stock_c6 if not _store._is_cached("sec_of:" + c6, ttl=ttl, ctx=ctx)]
    if not need_sec:
        return
    with _store._db(ctx, "ths_board.db") as conn:
        if conn is None:
            return
        try:
            sec_map: Dict[str, Dict[str, Any]] = {c6: {"l2": None, "l3": None} for c6 in need_sec}
            for ch in _store._chunks(need_sec):
                ph = ",".join("?" for _ in ch)
                rows = _store._rows(
                    conn,
                    "SELECT mb.stock,b.code,b.name,b.sw_level FROM board_member mb "
                    f"JOIN board b ON b.code=mb.board_code WHERE mb.stock IN ({ph})",
                    tuple(ch),
                )
                for st, bcode, bname, lv in rows:
                    entry = sec_map.get(st)
                    if entry is None:
                        continue
                    try:
                        lvi = int(lv)
                    except (TypeError, ValueError):
                        continue
                    if lvi == 2 and entry["l2"] is None:
                        entry["l2"] = {"code": bcode, "name": bname}
                    elif lvi == 3 and entry["l3"] is None:
                        entry["l3"] = {"code": bcode, "name": bname}
            for c6, val in sec_map.items():
                _store._store_cached("sec_of:" + c6, val, persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass


def _warm_buy_signal(ctx: Any, stock_pairs: List[Tuple[str, str]], ttl: float) -> None:
    need_badges = [(ts, c6) for ts, c6 in dict(stock_pairs).items()
                   if not _store._is_cached("badges:" + ts, ttl=ttl, ctx=ctx)]
    if not need_badges:
        return
    with _store._db(ctx, "buy_signal.db") as conn:
        if conn is None:
            return
        try:
            keys = sorted({ts for ts, _ in need_badges} | {c6 for _, c6 in need_badges})
            stk_rows: Dict[str, tuple] = {}
            for ch in _store._chunks(keys):
                ph = ",".join("?" for _ in ch)
                for k, ds_s, ws_s in _store._rows(
                    conn, f"SELECT stock,daily_sigs,weekly_sigs FROM stock_signal WHERE stock IN ({ph})",
                    tuple(ch),
                ):
                    stk_rows.setdefault(str(k), (ds_s, ws_s))
            miss_etf = sorted({k for ts, c6 in need_badges
                               if ts not in stk_rows and c6 not in stk_rows for k in (ts, c6)})
            etf_rows: Dict[str, tuple] = {}
            if miss_etf:
                try:
                    for ch in _store._chunks(miss_etf):
                        ph = ",".join("?" for _ in ch)
                        for k, ds_s in _store._rows(
                            conn, f"SELECT etf,daily_sigs FROM etf_signal WHERE etf IN ({ph})",
                            tuple(ch),
                        ):
                            etf_rows.setdefault(str(k), (ds_s, None))
                except Exception:  # noqa: BLE001
                    etf_rows = {}
            for ts, c6 in need_badges:
                row = stk_rows.get(ts) or stk_rows.get(c6) or etf_rows.get(ts) or etf_rows.get(c6)
                _store._store_cached("badges:" + ts, _parse_badges(row), persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass


def _warm_amv_sectors(conn: Any, need_meta: List[str], need_sq: List[str],
                      cutoff_60: Optional[str], ctx: Any = None) -> Dict[str, Optional[Dict[str, Any]]]:
    meta_by: Dict[str, Optional[Dict[str, Any]]] = {}
    if need_meta:
        try:
            for ch in _store._chunks(need_meta):
                ph = ",".join("?" for _ in ch)
                for code, lv, nm in _store._rows(
                    conn, f"SELECT code,level,name FROM sector_meta WHERE code IN ({ph})", tuple(ch)
                ):
                    meta_by[code] = {"level": lv, "name": nm}
            for code in need_meta:
                _store._store_cached("sec_meta:" + code, meta_by.get(code), persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass
    if need_sq:
        try:
            sq_map: Dict[str, Dict[str, Any]] = {}
            for ch in _store._chunks(need_sq):
                ph = ",".join("?" for _ in ch)
                sql = (f"SELECT board_code,date,pct FROM board_flow WHERE board_code IN ({ph}) "
                       + ("AND date>=? " if cutoff_60 else "")
                       + "AND pct IS NOT NULL ORDER BY date DESC")
                params_sq: tuple = (*ch, cutoff_60) if cutoff_60 else tuple(ch)
                for bcode, dt, pct in _store._rows(conn, sql, params_sq):
                    if bcode not in sq_map:
                        sq_map[bcode] = {"date": dt, "pct": pct}
            for c in need_sq:
                _store._store_cached("sec_quote:" + c, sq_map.get(c), persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass
    return meta_by


def _warm_amv_regimes(conn: Any, lib: Any, need_sreg: List[Tuple[str, str]],
                      need_reg: List[str], cutoff_500: Optional[str], ctx: Any = None) -> None:
    if lib is None:
        return
    if need_sreg:
        try:
            by_lvl: Dict[str, List[str]] = {}
            for lv, c in need_sreg:
                by_lvl.setdefault(str(lv), []).append(str(c))
            sd_grp: Dict[Tuple[str, str], Tuple[List[str], List[Optional[float]]]] = {}
            for lv, codes_lvl in by_lvl.items():
                for ch in _store._chunks(sorted(set(codes_lvl))):
                    ph = ",".join("?" for _ in ch)
                    sql = (f"SELECT code,date,amv FROM sector_daily WHERE level=? AND code IN ({ph}) "
                           + ("AND date>=? " if cutoff_500 else "") + "ORDER BY date")
                    params_sd: tuple = (lv, *ch, cutoff_500) if cutoff_500 else (lv, *ch)
                    for code, dt, amv in _store._rows(conn, sql, params_sd):
                        pair = sd_grp.setdefault((lv, str(code)), ([], []))
                        pair[0].append(dt)
                        pair[1].append(float(amv) if amv is not None else None)
            for lv, code in need_sreg:
                dates, vals = sd_grp.get((lv, code), ([], []))
                st = None
                if vals:
                    try:
                        series = lib.compute_regime(dates, vals)["state"]
                        st = series[-1] if series else None
                    except Exception:  # noqa: BLE001
                        st = None
                _store._store_cached("sec_regime:%s:%s" % (lv, code), st, persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass
    if need_reg:
        try:
            reg_grp: Dict[str, List[Optional[float]]] = {}
            for ch in _store._chunks(need_reg):
                ph = ",".join("?" for _ in ch)
                sql = (f"SELECT stock,amv FROM stock_amv WHERE stock IN ({ph}) "
                       + ("AND date>=? " if cutoff_500 else "") + "ORDER BY date")
                params_reg: tuple = (*ch, cutoff_500) if cutoff_500 else tuple(ch)
                for st_code, amv in _store._rows(conn, sql, params_reg):
                    reg_grp.setdefault(st_code, []).append(float(amv) if amv is not None else None)
            for c6 in need_reg:
                vals = reg_grp.get(c6)
                st = None
                if vals:
                    try:
                        series = lib.stock_state_series(vals)
                        st = series[-1] if series else None
                    except Exception:  # noqa: BLE001
                        st = None
                _store._store_cached("regime:" + c6, st, persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass


def _warm_amv_flow_div(conn: Any, need_flow: List[str], need_div: List[str],
                       cutoff_30: Optional[str], ctx: Any = None) -> None:
    if need_flow:
        try:
            flow_map: Dict[str, Optional[float]] = {}
            for ch in _store._chunks(need_flow):
                ph = ",".join("?" for _ in ch)
                sql = f"SELECT stock_code,main_flow FROM stock_flow WHERE stock_code IN ({ph})"
                params: tuple = (*ch, cutoff_30) if cutoff_30 else tuple(ch)
                if cutoff_30:
                    sql += " AND date>=?"
                for sc, mf in _store._rows(conn, sql + " ORDER BY date DESC", params):
                    if sc not in flow_map:
                        if mf is None:
                            flow_map[sc] = None
                        else:
                            try:
                                flow_map[sc] = round(float(mf) / 1e4, 2)
                            except (TypeError, ValueError):
                                flow_map[sc] = None
            for sc, val in flow_map.items():
                _store._store_cached("flow:" + sc, val, persist=True, ctx=ctx)
            if not cutoff_30:
                for c6 in need_flow:
                    if c6 not in flow_map:
                        _store._store_cached("flow:" + c6, None, persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass
    if need_div:
        try:
            amv_d: Dict[str, Dict[str, float]] = {}
            alive_d: Dict[str, Dict[str, float]] = {}
            for ch in _store._chunks(need_div):
                ph = ",".join("?" for _ in ch)
                sql_a = f"SELECT stock,date,amv FROM stock_amv WHERE stock IN ({ph})"
                sql_s = f"SELECT stock,date,alive FROM stock_state WHERE stock IN ({ph})"
                params = (*ch, cutoff_30) if cutoff_30 else tuple(ch)
                if cutoff_30:
                    sql_a += " AND date>=?"
                    sql_s += " AND date>=?"
                for sc, dt, val in _store._rows(conn, sql_a + " ORDER BY date DESC", params):
                    if val and len(amv_d.setdefault(sc, {})) < 6:
                        amv_d[sc][dt] = float(val)
                for sc, dt, val in _store._rows(conn, sql_s + " ORDER BY date DESC", params):
                    if val and len(alive_d.setdefault(sc, {})) < 6:
                        alive_d[sc][dt] = float(val)
            for c6 in need_div:
                amv_map, alive_map = amv_d.get(c6, {}), alive_d.get(c6, {})
                if cutoff_30 and (len(amv_map) < 6 or len(alive_map) < 6):
                    continue
                ds = sorted(set(amv_map) & set(alive_map))
                val_out: Optional[float] = None
                if len(ds) >= 6:
                    d0, d1 = ds[0], ds[-1]
                    m0, m1, a0, a1 = amv_map[d0], amv_map[d1], alive_map[d0], alive_map[d1]
                    if m0 and m1 and a0 and a1:
                        with contextlib.suppress(ZeroDivisionError):
                            val_out = round((m1 / m0 - 1) * 100 - ((m1 / a1) / (m0 / a0) - 1) * 100, 2)
                _store._store_cached("div:%s:%d" % (c6, 5), val_out, persist=True, ctx=ctx)
        except Exception:  # noqa: BLE001
            pass


def _warm_enrich_batch(ctx: Any, stocks: List[Dict[str, Any]],
                       sectors: List[Dict[str, Any]], owner: Any = None) -> None:
    ttl = _db_ttl(owner)
    stock_pairs = [(it["code"], it["code"].split(".")[0]) for it in stocks if it.get("code")]
    stock_c6 = sorted({c6 for _, c6 in stock_pairs})
    _warm_ths_board(ctx, stock_c6, ttl)
    _warm_buy_signal(ctx, stock_pairs, ttl)

    sec_codes_direct = sorted({it["code"] for it in sectors if it.get("code")})
    sec_levels: set[Tuple[str, str]] = set()
    for c6 in stock_c6:
        sec_info = _sector_of(ctx, c6, owner=owner)
        if sec_info.get("l2"):
            sec_levels.add(("L2", sec_info["l2"]["code"]))
        if sec_info.get("l3"):
            sec_levels.add(("L3", sec_info["l3"]["code"]))

    need_meta = [c for c in sec_codes_direct if not _store._is_cached("sec_meta:" + c, ttl=ttl, ctx=ctx)]
    need_meta_set = set(need_meta)
    for c in sec_codes_direct:
        if c not in need_meta_set:
            m = _sector_meta(ctx, c, owner=owner)
            if m and m.get("level"):
                sec_levels.add((str(m["level"]), c))
    need_sq = [c for c in sec_codes_direct if not _store._is_cached("sec_quote:" + c, ttl=ttl, ctx=ctx)]
    need_reg = [c6 for c6 in stock_c6 if not _store._is_cached("regime:" + c6, ttl=ttl, ctx=ctx)]
    need_flow = [c6 for c6 in stock_c6 if not _store._is_cached("flow:" + c6, ttl=ttl, ctx=ctx)]
    need_div = [c6 for c6 in stock_c6 if not _store._is_cached("div:%s:%d" % (c6, 5), ttl=ttl, ctx=ctx)]
    has_pending_sreg = bool(need_meta) or any(
        not _store._is_cached("sec_regime:%s:%s" % (lv, c), ttl=ttl, ctx=ctx) for lv, c in sec_levels
    )
    if not (need_meta or need_sq or has_pending_sreg or need_reg or need_flow or need_div):
        return

    with _store._db(ctx, "amv_board.db") as conn:
        if conn is None:
            return
        cutoff_30 = cutoff_60 = cutoff_500 = None
        try:
            dt_rows = _store._rows(conn, "SELECT date FROM daily_total ORDER BY date DESC LIMIT 500")
            if dt_rows:
                cutoff_500 = str(dt_rows[-1][0])
                cutoff_60 = str(dt_rows[min(59, len(dt_rows) - 1)][0])
                cutoff_30 = str(dt_rows[min(29, len(dt_rows) - 1)][0])
        except Exception:  # noqa: BLE001
            cutoff_30 = cutoff_60 = cutoff_500 = None

        _warm_amv_sectors(conn, need_meta, need_sq, cutoff_60, ctx=ctx)
        for c in need_meta:
            m = _sector_meta(ctx, c, owner=owner)
            if m and m.get("level"):
                sec_levels.add((str(m["level"]), c))

        need_sreg = [(lv, c) for lv, c in sorted(sec_levels)
                     if not _store._is_cached("sec_regime:%s:%s" % (lv, c), ttl=ttl, ctx=ctx)]
        lib = _amv_lib(ctx, owner) if (need_sreg or need_reg) else None
        _warm_amv_regimes(conn, lib, need_sreg, need_reg, cutoff_500, ctx=ctx)
        _warm_amv_flow_div(conn, need_flow, need_div, cutoff_30, ctx=ctx)
