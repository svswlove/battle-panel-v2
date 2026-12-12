# -*- coding: utf-8 -*-
"""AMV v9 SQLite 存储层（`amv_board.db`）与 `sector_temp_latest.json` 导出。

职责
    1. 只读装载上游输入：
       - `{data_dir}/ths_board.db`：L2/L3 行业、概念、宽基成分表
       - `{data_dir}/track_pool.db`：`kline`（不复权日线，vol 单位=股）与 `float_anchor`（流通股本，单位=股）
       - 可选 `{data_dir}/stock_names.json`：股票代码→名称映射
    2. 执行冷启全量构建或从 `stock_state` 增量续算，写入 `{data_dir}/amv_board.db`：
       `daily_total`, `sector_daily`, `stock_amv`, `stock_state`, `stock_top`, `board_flow`, `store_meta`。
    3. 导出 `{panel_dir}/sector_temp_latest.json`（基于 `app/lib/amv_regime.py::compute_regime`）。

安全护栏
    - 若目标 `amv_board.db` 已存在且 `store_meta.init_date < '20100101'`（多年历史生产库），
      在 `--full` 模式下若未显式传 `force_full=True`，将拒绝覆盖并抛出 `RuntimeError`。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .core import CALIBER_TAG, ENGINE_TAG, H, INIT_RATIO, K, P, run_v9_recursion

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.amv_regime import compute_regime  # noqa: E402

AMV_DDL: Tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS daily_total (
  date TEXT PRIMARY KEY,
  total REAL NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS sector_daily (
  date TEXT NOT NULL,
  level TEXT NOT NULL,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  amv REAL NOT NULL,
  share REAL NOT NULL,
  rank INTEGER,
  d1 REAL,
  d5 REAL,
  d20 REAL,
  PRIMARY KEY (date, level, code)
)""",
    "CREATE INDEX IF NOT EXISTS idx_sector_daily_level_date ON sector_daily(level, date)",
    """CREATE TABLE IF NOT EXISTS sector_meta (
  level TEXT NOT NULL,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  l1 TEXT,
  exclude INTEGER NOT NULL DEFAULT 0,
  is_unmap INTEGER NOT NULL DEFAULT 0,
  level_num INTEGER,
  ord INTEGER,
  PRIMARY KEY (level, code)
)""",
    """CREATE TABLE IF NOT EXISTS stock_amv (
  date TEXT NOT NULL,
  stock TEXT NOT NULL,
  amv REAL,
  PRIMARY KEY (date, stock)
)""",
    "CREATE INDEX IF NOT EXISTS idx_stock_amv_stock ON stock_amv(stock, date)",
    """CREATE TABLE IF NOT EXISTS stock_state (
  stock TEXT NOT NULL,
  date TEXT NOT NULL,
  alive REAL,
  sh REAL,
  PRIMARY KEY (stock, date)
)""",
    """CREATE TABLE IF NOT EXISTS stock_top (
  date TEXT NOT NULL,
  sector_code TEXT NOT NULL,
  stock_code TEXT NOT NULL,
  stock_name TEXT,
  amt REAL,
  contrib REAL,
  rank INTEGER,
  PRIMARY KEY (date, sector_code, stock_code)
)""",
    """CREATE TABLE IF NOT EXISTS board_flow (
  date TEXT NOT NULL,
  board_code TEXT NOT NULL,
  main_net REAL,
  main_pct REAL,
  close REAL,
  pct REAL,
  flow_em REAL,
  flow_em_pct REAL,
  flow_calc REAL,
  flow_main REAL,
  o REAL,
  h REAL,
  l REAL,
  amt REAL,
  PRIMARY KEY (date, board_code)
)""",
    """CREATE TABLE IF NOT EXISTS stock_flow (
  date TEXT NOT NULL,
  stock_code TEXT NOT NULL,
  main_flow REAL,
  PRIMARY KEY (date, stock_code)
)""",
    """CREATE TABLE IF NOT EXISTS store_meta (
  key TEXT PRIMARY KEY,
  value TEXT
)""",
)

LEVEL_NUM_MAP: Dict[str, int] = {"L1": 1, "L2": 2, "L3": 3, "CONCEPT": 4, "INDEX": 5}


def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _d8_to_iso(d8: str) -> str:
    s = str(d8).strip().replace("-", "")
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(d8).strip()


def _iso_to_d8(d: str) -> str:
    return str(d or "").strip().replace("-", "")[:8]


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def ensure_amv_schema(con: sqlite3.Connection) -> None:
    for ddl in AMV_DDL:
        con.execute(ddl)


def load_boards(ths_db: Path) -> Dict[str, Dict[str, Tuple[str, List[str]]]]:
    """从 `ths_board.db` 只读加载各层级板块与成分：`{level: {code: (name, [stock6, ...])}}`。"""
    if not ths_db.is_file():
        raise FileNotFoundError(f"ths_board.db 不存在：{ths_db}")
    boards: Dict[str, Dict[str, Tuple[str, List[str]]]] = {}
    con = _ro_connect(ths_db)
    try:
        # 1. 行业板块（L2 / L3）
        if _table_exists(con, "board") and _table_exists(con, "board_member"):
            cols = {r[1] for r in con.execute("PRAGMA table_info(board)")}
            has_sw = "sw_level" in cols
            if has_sw:
                b_rows = con.execute("SELECT code, name, sw_level FROM board").fetchall()
            else:
                b_rows = [(r[0], r[1], 2) for r in con.execute("SELECT code, name FROM board")]
            members_by_code: Dict[str, List[str]] = {}
            for bcode, stk in con.execute("SELECT board_code, stock FROM board_member"):
                c6 = str(stk).strip().split(".")[0].zfill(6)
                members_by_code.setdefault(str(bcode), []).append(c6)
            for code, name, sw_lvl in b_rows:
                lvl = f"L{int(sw_lvl)}" if sw_lvl in (1, 2, 3) else "L2"
                mems = sorted(set(members_by_code.get(str(code), [])))
                if mems:
                    boards.setdefault(lvl, {})[str(code)] = (str(name or code), mems)

        # 2. 概念板块（CONCEPT）
        if _table_exists(con, "concept") and _table_exists(con, "concept_member"):
            c_rows = con.execute("SELECT code, name FROM concept").fetchall()
            c_mems: Dict[str, List[str]] = {}
            for ccode, stk in con.execute("SELECT concept_code, stock FROM concept_member"):
                c6 = str(stk).strip().split(".")[0].zfill(6)
                c_mems.setdefault(str(ccode), []).append(c6)
            for code, name in c_rows:
                mems = sorted(set(c_mems.get(str(code), [])))
                if mems:
                    boards.setdefault("CONCEPT", {})[str(code)] = (str(name or code), mems)

        # 3. 宽基指数（INDEX）
        if _table_exists(con, "broad_index") and _table_exists(con, "broad_index_member"):
            i_rows = con.execute("SELECT code, name FROM broad_index").fetchall()
            i_mems: Dict[str, List[str]] = {}
            for icode, stk in con.execute("SELECT index_code, stock FROM broad_index_member"):
                c6 = str(stk).strip().split(".")[0].zfill(6)
                i_mems.setdefault(str(icode), []).append(c6)
            for code, name in i_rows:
                mems = sorted(set(i_mems.get(str(code), [])))
                if mems:
                    boards.setdefault("INDEX", {})[str(code)] = (str(name or code), mems)
    finally:
        con.close()
    return boards


def load_board_l1(ths_db: Path) -> Dict[str, Optional[str]]:
    """可选加载 `ths_board.db::board.l1` 映射（不存在列则返回空字典）。"""
    if not ths_db.is_file():
        return {}
    con = _ro_connect(ths_db)
    try:
        if not _table_exists(con, "board"):
            return {}
        cols = {r[1] for r in con.execute("PRAGMA table_info(board)")}
        if "l1" not in cols:
            return {}
        return {str(c): (None if l1 is None else str(l1)) for c, l1 in con.execute("SELECT code, l1 FROM board")}
    finally:
        con.close()


def load_kline_and_float(
    track_db: Path,
    *,
    after_date_iso: Optional[str] = None,
    up_to_date_iso: Optional[str] = None,
) -> Tuple[List[str], List[str], Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, float], Dict[str, Dict[str, float]]]:
    """从 `track_pool.db` 只读加载日线与流通股本。

    返回 `(dates_iso, stocks, kline_by_date, float_shares, prev_closes, amount_by_date)`：
      - `after_date_iso` 给出时，只装载 `trade_date > after_date8` 的日线，并额外取 `trade_date == after_date8`
        的收盘价写入 `prev_closes`，保证增量续算的 `board_flow` 涨跌幅连续。
    """
    if not track_db.is_file():
        raise FileNotFoundError(f"track_pool.db 不存在：{track_db}")
    con = _ro_connect(track_db)
    try:
        if not _table_exists(con, "kline"):
            raise RuntimeError(f"track_pool.db 缺少 kline 表：{track_db}")

        k_cols = {r[1] for r in con.execute("PRAGMA table_info(kline)")}
        has_amt = "amount" in k_cols

        float_shares: Dict[str, float] = {}
        if _table_exists(con, "float_anchor"):
            for code, sh in con.execute("SELECT code, float_shares FROM float_anchor"):
                c6 = str(code).strip().split(".")[0].zfill(6)
                if sh is not None and float(sh) > 0.0:
                    float_shares[c6] = float(sh)

        prev_closes: Dict[str, float] = {}
        where_clauses: List[str] = []
        params: List[Any] = []
        if after_date_iso:
            after_d8 = _iso_to_d8(after_date_iso)
            where_clauses.append("trade_date > ?")
            params.append(after_d8)
            for ts_code, close_v in con.execute(
                "SELECT ts_code, close FROM kline WHERE trade_date = ?", (after_d8,)
            ):
                c6 = str(ts_code).strip().split(".")[0].zfill(6)
                if close_v is not None and float(close_v) > 0.0:
                    prev_closes[c6] = float(close_v)
        if up_to_date_iso:
            where_clauses.append("trade_date <= ?")
            params.append(_iso_to_d8(up_to_date_iso))

        sql = (
            "SELECT ts_code, trade_date, close, vol, amount FROM kline"
            if has_amt
            else "SELECT ts_code, trade_date, close, vol, NULL FROM kline"
        )
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += " ORDER BY trade_date"

        kline_by_date: Dict[str, Dict[str, Tuple[float, float]]] = {}
        amount_by_date: Dict[str, Dict[str, float]] = {}
        stock_set = set(float_shares.keys())
        for ts_code, td, close_v, vol_v, amt_v in con.execute(sql, params):
            c6 = str(ts_code).strip().split(".")[0].zfill(6)
            d_iso = _d8_to_iso(str(td))
            if close_v is None or vol_v is None:
                continue
            kline_by_date.setdefault(d_iso, {})[c6] = (float(close_v), float(vol_v))
            if amt_v is not None:
                amount_by_date.setdefault(d_iso, {})[c6] = float(amt_v)
            stock_set.add(c6)
    finally:
        con.close()

    dates_iso = sorted(kline_by_date.keys())
    return dates_iso, sorted(stock_set), kline_by_date, float_shares, prev_closes, amount_by_date


def load_stock_names(data_dir: Path) -> Dict[str, str]:
    p = data_dir / "stock_names.json"
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k).split(".")[0].zfill(6): str(v) for k, v in raw.items()}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _read_existing_meta(amv_db: Path) -> Dict[str, str]:
    if not amv_db.is_file():
        return {}
    try:
        con = _ro_connect(amv_db)
        try:
            if not _table_exists(con, "store_meta"):
                return {}
            return {str(k): str(v) for k, v in con.execute("SELECT key, value FROM store_meta")}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def _load_incremental_context(
    amv_db: Path,
) -> Tuple[Optional[str], Dict[str, Tuple[Optional[float], Optional[float]]], Dict[Tuple[str, str], List[Optional[float]]], Dict[str, float]]:
    """读取现有 `amv_board.db` 的 `latest_date`、`stock_state`、近 20 日 `sector_daily.share` 与 `board_flow.close`。"""
    con = _ro_connect(amv_db)
    try:
        if not (_table_exists(con, "stock_state") and _table_exists(con, "sector_daily")):
            return None, {}, {}, {}
        meta = {str(k): str(v) for k, v in con.execute("SELECT key, value FROM store_meta")} if _table_exists(con, "store_meta") else {}
        latest_date = meta.get("latest_date")
        if not latest_date:
            row = con.execute("SELECT MAX(date) FROM daily_total").fetchone() if _table_exists(con, "daily_total") else None
            latest_date = str(row[0]) if row and row[0] else None
        if not latest_date:
            return None, {}, {}, {}

        st_cols = {r[1] for r in con.execute("PRAGMA table_info(stock_state)")}
        sh_col = "sh" if "sh" in st_cols else "prev_sh"
        init_state: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
        rows_st = con.execute(
            f"SELECT stock, alive, {sh_col} FROM stock_state WHERE date = ?", (latest_date,)
        ).fetchall()
        if not rows_st:
            rows_st = con.execute(f"SELECT stock, alive, {sh_col} FROM stock_state").fetchall()
        for stk, al, ps in rows_st:
            init_state[str(stk)] = (
                None if al is None else float(al),
                None if ps is None else float(ps),
            )
        if not init_state:
            return None, {}, {}, {}

        # 取最近 20 个交易日的 share，确保跨边界 d1/d5/d20 与全量一致
        recent_dates = [
            str(r[0])
            for r in con.execute(
                "SELECT DISTINCT date FROM sector_daily WHERE date <= ? ORDER BY date DESC LIMIT 20",
                (latest_date,),
            )
        ]
        recent_dates.reverse()
        history_shares: Dict[Tuple[str, str], List[Optional[float]]] = {}
        if recent_dates:
            ph = ",".join("?" * len(recent_dates))
            rows = con.execute(
                f"SELECT date, level, code, share FROM sector_daily WHERE date IN ({ph})",
                recent_dates,
            ).fetchall()
            by_key: Dict[Tuple[str, str], Dict[str, float]] = {}
            for d, lvl, code, sh in rows:
                by_key.setdefault((str(lvl), str(code)), {})[str(d)] = float(sh)
            for key, dmap in by_key.items():
                history_shares[key] = [dmap.get(d) for d in recent_dates]

        prev_board_close: Dict[str, float] = {}
        if _table_exists(con, "board_flow"):
            bf_cols = {r[1] for r in con.execute("PRAGMA table_info(board_flow)")}
            if "board_code" in bf_cols and "close" in bf_cols:
                for bcode, bc in con.execute(
                    "SELECT board_code, close FROM board_flow WHERE date = ? AND close IS NOT NULL",
                    (latest_date,),
                ):
                    prev_board_close[str(bcode)] = float(bc)

        return latest_date, init_state, history_shares, prev_board_close
    finally:
        con.close()


def write_sector_temp_from_db(
    amv_db: Path,
    panel_dir: Path,
    *,
    asof: Optional[str] = None,
) -> Optional[Path]:
    """从 `amv_board.db` 生成 `{panel_dir}/sector_temp_latest.json`（L2 板块多空态 + 当日涨跌幅）。"""
    con = _ro_connect(amv_db)
    try:
        if asof:
            row = con.execute(
                "SELECT MAX(date) FROM sector_daily WHERE level='L2' AND date <= ?", (asof,)
            ).fetchone()
        else:
            row = con.execute("SELECT MAX(date) FROM sector_daily WHERE level='L2'").fetchone()
        latest = str(row[0]) if row and row[0] else None
        if not latest:
            return None

        # 装载全部 L2 的 AMV 历史序列用于 compute_regime
        l2_series: Dict[str, Tuple[str, List[str], List[float]]] = {}
        for d, code, name, amv in con.execute(
            "SELECT date, code, name, amv FROM sector_daily WHERE level='L2' AND date <= ? ORDER BY date",
            (latest,),
        ):
            entry = l2_series.get(str(code))
            if entry is None:
                l2_series[str(code)] = (str(name), [str(d)], [float(amv)])
            else:
                entry[1].append(str(d))
                entry[2].append(float(amv))

        # 装载当日 board_flow 等权涨跌幅
        flow_pct: Dict[str, Optional[float]] = {}
        if _table_exists(con, "board_flow"):
            bf_cols = {r[1] for r in con.execute("PRAGMA table_info(board_flow)")}
            code_col = "board_code" if "board_code" in bf_cols else "code"
            for code, pct in con.execute(
                f"SELECT {code_col}, pct FROM board_flow WHERE date=?", (latest,)
            ):
                flow_pct[str(code)] = None if pct is None else float(pct)
    finally:
        con.close()

    boards_out: List[Dict[str, Any]] = []
    for code in sorted(l2_series.keys()):
        name, d_list, a_list = l2_series[code]
        if not d_list or d_list[-1] != latest:
            continue
        reg = compute_regime(d_list, a_list)
        st = reg["state"][-1]
        if st is None:
            # 预热期不足 10 日时，以当前 AMV vs 均线兜底，确保 sector_temp 有明确状态
            ma = sum(a_list[-10:]) / len(a_list[-10:])
            st = "多" if a_list[-1] >= ma else "空"
        pct = flow_pct.get(code)
        if pct is None:
            amv_pct = reg["pct"][-1]
            pct = 0.0 if amv_pct is None else round(float(amv_pct) * 100.0, 4)
        boards_out.append({
            "code": code,
            "name": name,
            "level": "L2",
            "date": latest,
            "state": st,
            "pct": round(float(pct), 4),
            "amv_yi": round(a_list[-1] / 1e8, 2),
        })

    if not boards_out:
        return None

    doc = {
        "date": latest,
        "engine": ENGINE_TAG,
        "caliber": CALIBER_TAG,
        "generated_at": _now_iso(),
        "boards": boards_out,
    }
    panel_dir.mkdir(parents=True, exist_ok=True)
    out_path = panel_dir / "sector_temp_latest.json"
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    return out_path


def build_amv_db(
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    full: bool = False,
    force_full: bool = False,
    asof: Optional[str] = None,
    dry_run: bool = False,
    top_k: int = 10,
    log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """构建或增量续算 `{data_dir}/amv_board.db` 并同步输出 `sector_temp_latest.json`。"""
    amv_db = data_dir / "amv_board.db"
    ths_db = data_dir / "ths_board.db"
    track_db = data_dir / "track_pool.db"
    panel_out = panel_dir or (data_dir / "panel")

    existing_meta = _read_existing_meta(amv_db)
    existing_init = _iso_to_d8(existing_meta.get("init_date", ""))
    existing_engine = existing_meta.get("engine", "")

    # 生产库防误覆盖护栏
    if full and not force_full and existing_init and existing_init < "20100101":
        raise RuntimeError(
            f"检测到多年历史库（init_date={existing_meta.get('init_date')}），"
            f"拒绝执行 --full 覆盖 {amv_db}；如确需重建请加 --force-full。"
        )

    boards = load_boards(ths_db)
    if not boards.get("L2"):
        raise RuntimeError(f"ths_board.db 中无有效 L2 行业板块：{ths_db}")
    l1_map = load_board_l1(ths_db)

    # 判断是否走增量续算：必须是非 full、库已存在且 engine 含 v9、且 stock_state 有效
    can_incremental = (not full) and amv_db.is_file() and ("v9" in existing_engine.lower())
    after_date: Optional[str] = None
    init_state: Optional[Dict[str, Tuple[Optional[float], Optional[float]]]] = None
    history_shares: Optional[Dict[Tuple[str, str], List[Optional[float]]]] = None
    prev_board_close: Optional[Dict[str, float]] = None

    if can_incremental:
        latest_date, st_map, hist_map, bc_map = _load_incremental_context(amv_db)
        if latest_date and st_map:
            after_date = latest_date
            init_state = st_map
            history_shares = hist_map
            prev_board_close = bc_map
        else:
            can_incremental = False

    dates, stocks, kline_by_date, float_shares, prev_closes, amount_by_date = load_kline_and_float(
        track_db, after_date_iso=after_date, up_to_date_iso=asof
    )
    if not float_shares:
        raise RuntimeError(f"track_pool.db 缺少有效的 float_anchor 流通股本记录：{track_db}")

    mode = "incremental" if can_incremental else "full"
    log(f"[amv_store] mode={mode} dates={len(dates)} stocks={len(stocks)} "
        f"L2={len(boards.get('L2', {}))} float_anchors={len(float_shares)}")

    if not dates:
        # 增量模式下已是最新：无需重算，仅确保 sector_temp_latest.json 在位
        latest_existing = existing_meta.get("latest_date")
        if not dry_run and amv_db.is_file():
            write_sector_temp_from_db(amv_db, panel_out, asof=asof)
        return {
            "ok": True,
            "mode": mode,
            "up_to_date": True,
            "dates_processed": 0,
            "latest_date": latest_existing,
            "amv_db": str(amv_db),
        }

    stock_names = load_stock_names(data_dir)
    res = run_v9_recursion(
        dates=dates,
        stocks=stocks,
        kline_by_date=kline_by_date,
        float_shares=float_shares,
        boards=boards,
        init_state=init_state,
        history_shares=history_shares,
        prev_closes=prev_closes,
        prev_board_close=prev_board_close,
        amount_by_date=amount_by_date,
        names=stock_names,
        top_k=top_k,
    )

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "mode": mode,
            "dates_processed": len(dates),
            "first_date": dates[0],
            "latest_date": dates[-1],
            "daily_total_rows": len(res["daily_total"]),
            "sector_daily_rows": len(res["sector_daily"]),
            "stock_amv_rows": len(res["stock_amv"]),
        }

    data_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(amv_db))
    try:
        con.execute("PRAGMA journal_mode=WAL")
        ensure_amv_schema(con)
        if mode == "full":
            for tbl in (
                "daily_total", "sector_daily", "sector_meta",
                "stock_amv", "stock_state", "stock_top", "board_flow", "stock_flow",
            ):
                con.execute(f"DELETE FROM {tbl}")

        sector_meta_rows = []
        for level, bmap in boards.items():
            lvl_num = LEVEL_NUM_MAP.get(level, 2)
            for ord_i, bcode in enumerate(sorted(bmap.keys())):
                bname, _mems = bmap[bcode]
                sector_meta_rows.append((
                    level, bcode, bname, l1_map.get(bcode),
                    0, 0, lvl_num, ord_i,
                ))
        con.executemany(
            "INSERT OR REPLACE INTO sector_meta"
            "(level, code, name, l1, exclude, is_unmap, level_num, ord)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            sector_meta_rows,
        )

        con.executemany(
            "INSERT OR REPLACE INTO daily_total(date, total) VALUES(?, ?)",
            res["daily_total"],
        )
        con.executemany(
            "INSERT OR REPLACE INTO sector_daily"
            "(date, level, code, name, amv, share, rank, d1, d5, d20)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            res["sector_daily"],
        )
        con.executemany(
            "INSERT OR REPLACE INTO stock_amv(date, stock, amv) VALUES(?, ?, ?)",
            res["stock_amv"],
        )
        con.executemany(
            "INSERT OR REPLACE INTO stock_state(stock, date, alive, sh) VALUES(?, ?, ?, ?)",
            res["stock_state"],
        )
        con.executemany(
            "INSERT OR REPLACE INTO stock_top"
            "(date, sector_code, stock_code, stock_name, amt, contrib, rank)"
            " VALUES(?, ?, ?, ?, ?, ?, ?)",
            res["stock_top"],
        )
        con.executemany(
            "INSERT OR REPLACE INTO board_flow"
            "(date, board_code, main_net, main_pct, close, pct, flow_em, flow_em_pct,"
            " flow_calc, flow_main, o, h, l, amt)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            res["board_flow"],
        )

        first_d = existing_meta.get("first_date") if mode == "incremental" else dates[0]
        init_d = existing_meta.get("init_date") if (mode == "incremental" and existing_meta.get("init_date")) else dates[0]
        meta_updates = {
            "engine": ENGINE_TAG,
            "caliber": CALIBER_TAG,
            "h": str(H),
            "p": str(P),
            "k": str(K),
            "init_ratio": str(INIT_RATIO),
            "init_date": init_d,
            "first_date": first_d or dates[0],
            "latest_date": dates[-1],
            "l2_boards": str(len(boards.get("L2", {}))),
            "generator": "tools/amv_engine.py",
            "built_at": _now_iso(),
        }
        con.executemany(
            "INSERT OR REPLACE INTO store_meta(key, value) VALUES(?, ?)",
            list(meta_updates.items()),
        )
        con.commit()
    finally:
        con.close()

    sector_temp_path = write_sector_temp_from_db(amv_db, panel_out, asof=asof)
    return {
        "ok": True,
        "dry_run": False,
        "mode": mode,
        "dates_processed": len(dates),
        "first_date": dates[0],
        "latest_date": dates[-1],
        "daily_total_rows": len(res["daily_total"]),
        "sector_daily_rows": len(res["sector_daily"]),
        "stock_amv_rows": len(res["stock_amv"]),
        "amv_db": str(amv_db),
        "sector_temp": str(sector_temp_path) if sector_temp_path else None,
    }
