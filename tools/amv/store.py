# -*- coding: utf-8 -*-
"""AMV v9 SQLite 存储层（`amv_board.db`）与 `sector_temp_latest.json` 导出。"""
from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .core import CALIBER_TAG, ENGINE_TAG, H, INIT_RATIO, K, P, run_v9_recursion

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.amv_regime import compute_regime  # noqa: E402

AMV_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS daily_total (date TEXT PRIMARY KEY, total REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS sector_daily (date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL, PRIMARY KEY (date, level, code))",
    "CREATE INDEX IF NOT EXISTS idx_sector_daily_level_date ON sector_daily(level, date)",
    "CREATE TABLE IF NOT EXISTS sector_meta (level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, l1 TEXT, exclude INTEGER NOT NULL DEFAULT 0, is_unmap INTEGER NOT NULL DEFAULT 0, level_num INTEGER, ord INTEGER, PRIMARY KEY (level, code))",
    "CREATE TABLE IF NOT EXISTS stock_amv (date TEXT NOT NULL, stock TEXT NOT NULL, amv REAL, PRIMARY KEY (date, stock))",
    "CREATE INDEX IF NOT EXISTS idx_stock_amv_stock ON stock_amv(stock, date)",
    "CREATE TABLE IF NOT EXISTS stock_state (stock TEXT NOT NULL, date TEXT NOT NULL, alive REAL, sh REAL, PRIMARY KEY (stock, date))",
    "CREATE TABLE IF NOT EXISTS stock_top (date TEXT NOT NULL, sector_code TEXT NOT NULL, stock_code TEXT NOT NULL, stock_name TEXT, amt REAL, contrib REAL, rank INTEGER, PRIMARY KEY (date, sector_code, stock_code))",
    "CREATE TABLE IF NOT EXISTS board_flow (date TEXT NOT NULL, board_code TEXT NOT NULL, main_net REAL, main_pct REAL, close REAL, pct REAL, flow_em REAL, flow_em_pct REAL, flow_calc REAL, flow_main REAL, o REAL, h REAL, l REAL, amt REAL, PRIMARY KEY (date, board_code))",
    "CREATE TABLE IF NOT EXISTS stock_flow (date TEXT NOT NULL, stock_code TEXT NOT NULL, main_flow REAL, PRIMARY KEY (date, stock_code))",
    "CREATE TABLE IF NOT EXISTS store_meta (key TEXT PRIMARY KEY, value TEXT)",
)
LEVEL_NUM_MAP = {"L1": 1, "L2": 2, "L3": 3, "CONCEPT": 4, "INDEX": 5}
_CLEAR_TABLES = ("daily_total", "sector_daily", "sector_meta", "stock_amv", "stock_state", "stock_top", "board_flow", "stock_flow")


def _now_iso(sep: str = "T") -> str:
    dt = datetime.now(timezone(timedelta(hours=8)))
    return dt.isoformat(timespec="seconds") if sep == "T" else dt.strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _read_json_optional(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _c6(raw: Any) -> str:
    return str(raw).strip().split(".")[0].zfill(6)


def _d8_to_iso(d8: str) -> str:
    s = str(d8).strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else str(d8).strip()


def _iso_to_d8(d: str) -> str:
    return str(d or "").strip().replace("-", "")[:8]


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _table_cols(con: sqlite3.Connection, name: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({name})")}


def ensure_amv_schema(con: sqlite3.Connection) -> None:
    for ddl in AMV_DDL:
        con.execute(ddl)


def load_boards(ths_db: Path) -> dict[str, dict[str, tuple[str, list[str]]]]:
    """从 `ths_board.db` 只读加载各层级板块与成分。"""
    if not ths_db.is_file():
        raise FileNotFoundError(f"ths_board.db 不存在：{ths_db}")
    boards: dict[str, dict[str, tuple[str, list[str]]]] = {}
    with closing(_ro_connect(ths_db)) as con:
        for tbl, mtbl, mcol, fixed in (
            ("board", "board_member", "board_code", None),
            ("concept", "concept_member", "concept_code", "CONCEPT"),
            ("broad_index", "broad_index_member", "index_code", "INDEX"),
        ):
            if not (_table_exists(con, tbl) and _table_exists(con, mtbl)):
                continue
            has_sw = fixed is None and "sw_level" in _table_cols(con, tbl)
            rows = con.execute(f"SELECT code, name, sw_level FROM {tbl}").fetchall() if has_sw else [
                (r[0], r[1], 2) for r in con.execute(f"SELECT code, name FROM {tbl}")
            ]
            mems_by: dict[str, list[str]] = {}
            for code, stk in con.execute(f"SELECT {mcol}, stock FROM {mtbl}"):
                mems_by.setdefault(str(code), []).append(_c6(stk))
            for code, name, sw_lvl in rows:
                if mems := sorted(set(mems_by.get(str(code), []))):
                    lvl = fixed or (f"L{int(sw_lvl)}" if sw_lvl in (1, 2, 3) else "L2")
                    boards.setdefault(lvl, {})[str(code)] = (str(name or code), mems)
    return boards


def load_board_l1(ths_db: Path) -> dict[str, str | None]:
    if not ths_db.is_file():
        return {}
    with closing(_ro_connect(ths_db)) as con:
        if not (_table_exists(con, "board") and "l1" in _table_cols(con, "board")):
            return {}
        return {str(c): (None if l1 is None else str(l1)) for c, l1 in con.execute("SELECT code, l1 FROM board")}


def load_kline_and_float(
    track_db: Path, *, after_date_iso: str | None = None, up_to_date_iso: str | None = None,
) -> tuple[list[str], list[str], dict[str, dict[str, tuple[float, float]]], dict[str, float], dict[str, float], dict[str, dict[str, float]]]:
    """从 `track_pool.db` 只读加载日线与流通股本。"""
    if not track_db.is_file():
        raise FileNotFoundError(f"track_pool.db 不存在：{track_db}")
    with closing(_ro_connect(track_db)) as con:
        if not _table_exists(con, "kline"):
            raise RuntimeError(f"track_pool.db 缺少 kline 表：{track_db}")
        has_amt = "amount" in _table_cols(con, "kline")
        float_shares = {
            _c6(c): float(sh)
            for c, sh in (con.execute("SELECT code, float_shares FROM float_anchor") if _table_exists(con, "float_anchor") else ())
            if sh is not None and float(sh) > 0.0
        }
        prev_closes: dict[str, float] = {}
        where, params = [], []
        if after_date_iso:
            after_d8 = _iso_to_d8(after_date_iso)
            where.append("trade_date > ?")
            params.append(after_d8)
            prev_closes = {
                _c6(c): float(cv)
                for c, cv in con.execute("SELECT ts_code, close FROM kline WHERE trade_date = ?", (after_d8,))
                if cv is not None and float(cv) > 0.0
            }
        if up_to_date_iso:
            where.append("trade_date <= ?")
            params.append(_iso_to_d8(up_to_date_iso))

        sql = f"SELECT ts_code, trade_date, close, vol, {'amount' if has_amt else 'NULL'} FROM kline"
        if where:
            sql += " WHERE " + " AND ".join(where)
        kline_by_date: dict[str, dict[str, tuple[float, float]]] = {}
        amount_by_date: dict[str, dict[str, float]] = {}
        stock_set = set(float_shares)
        for ts_code, td, cv, vv, av in con.execute(sql + " ORDER BY trade_date", params):
            if cv is None or vv is None:
                continue
            c6, d_iso = _c6(ts_code), _d8_to_iso(str(td))
            kline_by_date.setdefault(d_iso, {})[c6] = (float(cv), float(vv))
            if av is not None:
                amount_by_date.setdefault(d_iso, {})[c6] = float(av)
            stock_set.add(c6)
    return sorted(kline_by_date), sorted(stock_set), kline_by_date, float_shares, prev_closes, amount_by_date


def load_stock_names(data_dir: Path) -> dict[str, str]:
    raw = _read_json_optional(data_dir / "stock_names.json")
    return {_c6(k): str(v) for k, v in raw.items()} if raw else {}


def _read_meta(con: sqlite3.Connection) -> dict[str, str]:
    return {str(k): str(v) for k, v in con.execute("SELECT key, value FROM store_meta")} if _table_exists(con, "store_meta") else {}


def _read_existing_meta(amv_db: Path) -> dict[str, str]:
    if not amv_db.is_file():
        return {}
    try:
        with closing(_ro_connect(amv_db)) as con:
            return _read_meta(con)
    except sqlite3.Error:
        return {}


def _load_incremental_context(
    amv_db: Path,
) -> tuple[str | None, dict[str, tuple[float | None, float | None]], dict[tuple[str, str], list[float | None]], dict[str, float]]:
    with closing(_ro_connect(amv_db)) as con:
        if not (_table_exists(con, "stock_state") and _table_exists(con, "sector_daily")):
            return None, {}, {}, {}
        latest_date = _read_meta(con).get("latest_date")
        if not latest_date and _table_exists(con, "daily_total"):
            row = con.execute("SELECT MAX(date) FROM daily_total").fetchone()
            latest_date = str(row[0]) if row and row[0] else None
        if not latest_date:
            return None, {}, {}, {}

        sh_col = "sh" if "sh" in _table_cols(con, "stock_state") else "prev_sh"
        rows_st = con.execute(f"SELECT stock, alive, {sh_col} FROM stock_state WHERE date = ?", (latest_date,)).fetchall() or con.execute(f"SELECT stock, alive, {sh_col} FROM stock_state").fetchall()
        init_state = {str(s): (None if a is None else float(a), None if p is None else float(p)) for s, a, p in rows_st}
        if not init_state:
            return None, {}, {}, {}

        recent = [str(r[0]) for r in con.execute("SELECT DISTINCT date FROM sector_daily WHERE date <= ? ORDER BY date DESC LIMIT 20", (latest_date,))][::-1]
        history_shares: dict[tuple[str, str], list[float | None]] = {}
        if recent:
            by_key: dict[tuple[str, str], dict[str, float]] = {}
            for d, lvl, code, sh in con.execute(f"SELECT date, level, code, share FROM sector_daily WHERE date IN ({','.join('?' * len(recent))})", recent):
                by_key.setdefault((str(lvl), str(code)), {})[str(d)] = float(sh)
            history_shares = {k: [dmap.get(d) for d in recent] for k, dmap in by_key.items()}

        prev_bc: dict[str, float] = {}
        if _table_exists(con, "board_flow") and {"board_code", "close"}.issubset(_table_cols(con, "board_flow")):
            prev_bc = {str(c): float(bc) for c, bc in con.execute("SELECT board_code, close FROM board_flow WHERE date = ? AND close IS NOT NULL", (latest_date,))}
        return latest_date, init_state, history_shares, prev_bc


def write_sector_temp_from_db(amv_db: Path, panel_dir: Path, *, asof: str | None = None) -> Path | None:
    """从 `amv_board.db` 生成 `{panel_dir}/sector_temp_latest.json`。"""
    with closing(_ro_connect(amv_db)) as con:
        sql = "SELECT MAX(date) FROM sector_daily WHERE level='L2'" + (" AND date <= ?" if asof else "")
        row = con.execute(sql, (asof,) if asof else ()).fetchone()
        latest = str(row[0]) if row and row[0] else None
        if not latest:
            return None

        l2_series: dict[str, tuple[str, list[str], list[float]]] = {}
        for d, code, name, amv in con.execute("SELECT date, code, name, amv FROM sector_daily WHERE level='L2' AND date <= ? ORDER BY date", (latest,)):
            e = l2_series.setdefault(str(code), (str(name), [], []))
            e[1].append(str(d))
            e[2].append(float(amv))

        flow_pct: dict[str, float | None] = {}
        if _table_exists(con, "board_flow"):
            cc = "board_code" if "board_code" in _table_cols(con, "board_flow") else "code"
            flow_pct = {str(c): (None if p is None else float(p)) for c, p in con.execute(f"SELECT {cc}, pct FROM board_flow WHERE date=?", (latest,))}

    boards_out = []
    for code in sorted(l2_series):
        name, d_list, a_list = l2_series[code]
        if not d_list or d_list[-1] != latest:
            continue
        reg = compute_regime(d_list, a_list)
        st = reg["state"][-1] or ("多" if a_list[-1] >= sum(a_list[-10:]) / len(a_list[-10:]) else "空")
        pct = flow_pct.get(code)
        if pct is None:
            pct = 0.0 if reg["pct"][-1] is None else round(float(reg["pct"][-1]) * 100.0, 4)
        boards_out.append({
            "code": code, "name": name, "level": "L2", "date": latest,
            "state": st, "pct": round(float(pct), 4), "amv_yi": round(a_list[-1] / 1e8, 2),
        })
    if not boards_out:
        return None
    doc = {"date": latest, "engine": ENGINE_TAG, "caliber": CALIBER_TAG, "generated_at": _now_iso(), "boards": boards_out}
    return _atomic_write_json(panel_dir / "sector_temp_latest.json", doc)


def build_amv_db(
    data_dir: Path, panel_dir: Path | None = None, *,
    full: bool = False, force_full: bool = False, asof: str | None = None,
    dry_run: bool = False, top_k: int = 10, log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """构建或增量续算 `{data_dir}/amv_board.db` 并同步输出 `sector_temp_latest.json`。"""
    amv_db, ths_db, track_db = data_dir / "amv_board.db", data_dir / "ths_board.db", data_dir / "track_pool.db"
    panel_out = panel_dir or (data_dir / "panel")
    existing_meta = _read_existing_meta(amv_db)
    existing_init = _iso_to_d8(existing_meta.get("init_date", ""))
    if full and not force_full and existing_init and existing_init < "20100101":
        raise RuntimeError(f"检测到多年历史库（init_date={existing_meta.get('init_date')}），拒绝执行 --full 覆盖 {amv_db}；如确需重建请加 --force-full。")

    boards = load_boards(ths_db)
    if not boards.get("L2"):
        raise RuntimeError(f"ths_board.db 中无有效 L2 行业板块：{ths_db}")
    l1_map = load_board_l1(ths_db)

    can_inc = (not full) and amv_db.is_file() and ("v9" in existing_meta.get("engine", "").lower())
    after_date, init_state, history_shares, prev_bc = _load_incremental_context(amv_db) if can_inc else (None, None, None, None)
    if can_inc and not (after_date and init_state):
        can_inc, after_date, init_state, history_shares, prev_bc = False, None, None, None, None

    dates, stocks, kline_by_date, float_shares, prev_closes, amount_by_date = load_kline_and_float(track_db, after_date_iso=after_date, up_to_date_iso=asof)
    if not float_shares:
        raise RuntimeError(f"track_pool.db 缺少有效的 float_anchor 流通股本记录：{track_db}")

    mode = "incremental" if can_inc else "full"
    log(f"[amv_store] mode={mode} dates={len(dates)} stocks={len(stocks)} L2={len(boards.get('L2', {}))} float_anchors={len(float_shares)}")
    if not dates:
        if not dry_run and amv_db.is_file():
            write_sector_temp_from_db(amv_db, panel_out, asof=asof)
        return {"ok": True, "mode": mode, "up_to_date": True, "dates_processed": 0, "latest_date": existing_meta.get("latest_date"), "amv_db": str(amv_db)}

    res = run_v9_recursion(
        dates=dates, stocks=stocks, kline_by_date=kline_by_date, float_shares=float_shares, boards=boards,
        init_state=init_state, history_shares=history_shares, prev_closes=prev_closes,
        prev_board_close=prev_bc, amount_by_date=amount_by_date, names=load_stock_names(data_dir), top_k=top_k,
    )
    base_res = {
        "ok": True, "dry_run": dry_run, "mode": mode, "dates_processed": len(dates),
        "first_date": dates[0], "latest_date": dates[-1],
        "daily_total_rows": len(res["daily_total"]), "sector_daily_rows": len(res["sector_daily"]), "stock_amv_rows": len(res["stock_amv"]),
    }
    if dry_run:
        return base_res

    data_dir.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(amv_db))) as con:
        con.execute("PRAGMA journal_mode=WAL")
        ensure_amv_schema(con)
        if mode == "full":
            for tbl in _CLEAR_TABLES:
                con.execute(f"DELETE FROM {tbl}")
        sector_meta_rows = [
            (lvl, bc, bmap[bc][0], l1_map.get(bc), 0, 0, LEVEL_NUM_MAP.get(lvl, 2), i)
            for lvl, bmap in boards.items() for i, bc in enumerate(sorted(bmap))
        ]
        first_d = existing_meta.get("first_date") if mode == "incremental" else dates[0]
        init_d = existing_meta.get("init_date") if (mode == "incremental" and existing_meta.get("init_date")) else dates[0]
        meta_rows = list({
            "engine": ENGINE_TAG, "caliber": CALIBER_TAG, "h": str(H), "p": str(P), "k": str(K),
            "init_ratio": str(INIT_RATIO), "init_date": init_d, "first_date": first_d or dates[0],
            "latest_date": dates[-1], "l2_boards": str(len(boards.get("L2", {}))),
            "generator": "tools/amv_engine.py", "built_at": _now_iso(),
        }.items())
        for target, ncols, rows in (
            ("sector_meta(level, code, name, l1, exclude, is_unmap, level_num, ord)", 8, sector_meta_rows),
            ("daily_total(date, total)", 2, res["daily_total"]),
            ("sector_daily(date, level, code, name, amv, share, rank, d1, d5, d20)", 10, res["sector_daily"]),
            ("stock_amv(date, stock, amv)", 3, res["stock_amv"]),
            ("stock_state(stock, date, alive, sh)", 4, res["stock_state"]),
            ("stock_top(date, sector_code, stock_code, stock_name, amt, contrib, rank)", 7, res["stock_top"]),
            ("board_flow(date, board_code, main_net, main_pct, close, pct, flow_em, flow_em_pct, flow_calc, flow_main, o, h, l, amt)", 14, res["board_flow"]),
            ("store_meta(key, value)", 2, meta_rows),
        ):
            con.executemany(f"INSERT OR REPLACE INTO {target} VALUES({', '.join('?' * ncols)})", rows)
        con.commit()

    sector_temp_path = write_sector_temp_from_db(amv_db, panel_out, asof=asof)
    return {**base_res, "amv_db": str(amv_db), "sector_temp": str(sector_temp_path) if sector_temp_path else None}
