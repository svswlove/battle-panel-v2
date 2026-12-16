# -*- coding: utf-8 -*-
"""tools/data_sources/_util.py · Shared stdlib helpers for data_sources builders."""
from __future__ import annotations

import collections, datetime as dt, json, os, re, sqlite3, sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
TZ_SH = dt.timezone(dt.timedelta(hours=8))
STOCK_RE = re.compile(r"^\d{6}$")

THS_BOARD_DDL: Tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS board (code TEXT PRIMARY KEY, name TEXT NOT NULL, sw_level INTEGER, l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock))",
    "CREATE TABLE IF NOT EXISTS concept (code TEXT PRIMARY KEY, name TEXT NOT NULL, n_members INTEGER, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS concept_member (concept_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (concept_code, stock))",
    "CREATE TABLE IF NOT EXISTS broad_index (code TEXT PRIMARY KEY, name TEXT NOT NULL, n_members INTEGER, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS broad_index_member (index_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (index_code, stock))",
)
AMV_BOARD_DDL: Tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS sector_daily (date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL, PRIMARY KEY (date, level, code))",
    "CREATE TABLE IF NOT EXISTS store_meta (key TEXT PRIMARY KEY, value TEXT)",
)

def default_ws() -> Path:
    env = os.environ.get("PANEL_V2_WS")
    return Path(env).expanduser().resolve() if env else (ROOT.parents[1] if ROOT.parent.name == "projects" else ROOT)
def default_data_dir() -> Path:
    env = os.environ.get("PANEL_V2_DATA_DIR")
    return Path(env).expanduser().resolve() if env else (default_ws() / "data")
def resolve_path(raw: Optional[str], fallback: Path) -> Path:
    return Path(raw).expanduser().resolve() if raw else fallback
def now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)
def now_iso() -> str:
    return now_sh().isoformat(timespec="seconds")
def now_str() -> str:
    return now_sh().strftime("%Y-%m-%d %H:%M:%S")
def norm_d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if len(s) == 8 and s.isdigit() else ""
def utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
def log(msg: str) -> None:
    print(msg, flush=True)
def fail(title: str, *lines: str) -> None:
    print("[错误] " + title, file=sys.stderr)
    for ln in lines:
        print("       " + ln, file=sys.stderr)
    raise SystemExit(2)

def report_errors(errors: Sequence[Dict[str, str]], elapsed: float, hard_fail: bool, *, extra: Sequence[str] = (), limit: int = 0) -> int:
    log("")
    if errors:
        log(f"== _errors（{len(errors)} 条）==")
        for it in (errors[:limit] if limit else errors):
            log(f"  - [{it['stage']}] {it['msg']}")
        if limit and len(errors) > limit:
            log(f"  … 其余 {len(errors) - limit} 条同上")
    else:
        log("  _errors: 0 条")
    for line in extra:
        log(line)
    log(f"  耗时           : {elapsed:.1f}s")
    return 1 if hard_fail else 0

def write_json_atomic(path: Path, doc: Any, *, indent: Optional[int] = 1, compact: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) if compact else (json.dumps(doc, ensure_ascii=False, indent=indent) + "\n"), encoding="utf-8")
    os.replace(tmp, path)
    return path
def read_json_safe(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default
def ro_connect(path: Path, *, row_factory: bool = False) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    if row_factory:
        con.row_factory = sqlite3.Row
    return con
def open_db(path: Path, *, wal: bool = True, ddl: Sequence[str] = ()) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=15.0)
    if wal:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
    for stmt in ddl:
        con.execute(stmt)
    return con
def table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
def delete_in(con: sqlite3.Connection, table: str, key_col: str, codes: Sequence[str]) -> None:
    items = list(codes)
    for i in range(0, len(items), 500):
        ch = items[i:i + 500]
        con.execute(f"DELETE FROM {table} WHERE {key_col} IN ({','.join('?' * len(ch))})", ch)
def close_client(client: Any) -> None:
    if callable(fn := getattr(client, "close", None)):
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

def code6_to_full(code: str, *, allow_index: bool = False) -> str:
    c = str(code).strip().lower()
    if len(c) == 8 and c[:2] in ("sh", "sz", "bj"):
        return c
    c = c.zfill(6) if c.isdigit() else c
    if c.startswith("92") or (not allow_index and c.startswith(("4", "8"))):
        return "bj" + c
    if (allow_index and c.startswith("88")) or c.startswith(("6", "9", "5")):
        return "sh" + c
    if c.startswith(("399", "0", "3", "1", "2")):
        return "sz" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    if allow_index:
        raise ValueError(f"无法判定市场：{code!r}")
    return "sh" + c

def compute_share_rows(dates: Sequence[str], share: Dict[Tuple[str, str], float], amount: Dict[str, Dict[str, float]], names: Dict[str, str], level: str = "L2") -> List[Tuple]:
    rows: List[Tuple] = []
    for i, d in enumerate(dates):
        day = [(c, share[(d, c)]) for c in amount if (d, c) in share]
        rank = {c: n + 1 for n, (c, _) in enumerate(sorted(day, key=lambda kv: (-kv[1], kv[0])))}
        for c, sh in day:
            diff = lambda b: (sh - share[(dates[i - b], c)]) if (i - b >= 0 and (dates[i - b], c) in share) else None
            rows.append((d, level, c, names.get(c, c), amount[c][d], sh, rank[c], diff(1), diff(5), diff(20)))
    return rows

def verify_sector_daily(path: Path, level: str = "L2", latest: str = "") -> Dict[str, Any]:
    con = ro_connect(path, row_factory=True)
    try:
        dates = [str(r[0]) for r in con.execute("SELECT DISTINCT date FROM sector_daily WHERE level=? ORDER BY date", (level,))]
        rows = list(con.execute("SELECT date,code,share,d1,d5,d20 FROM sector_daily WHERE level=?", (level,)))
    finally:
        con.close()
    if not dates:
        return {"dates": 0, "rows": 0, "err_d1": 0.0, "err_d5": 0.0, "err_d20": 0.0, "sum_share": None, "sum_dev_max": None, "codes_latest": set()}
    by: Dict[str, Dict[str, Dict[str, Optional[float]]]] = collections.defaultdict(dict)
    for r in rows:
        by[str(r["date"])][str(r["code"])] = {"share": float(r["share"]), "d1": r["d1"], "d5": r["d5"], "d20": r["d20"]}
    worst = {"d1": 0.0, "d5": 0.0, "d20": 0.0}
    for i, d in enumerate(dates):
        for back, col in ((1, "d1"), (5, "d5"), (20, "d20")):
            if i - back >= 0:
                prev = by[dates[i - back]]
                for code, row in by[d].items():
                    if row[col] is not None and code in prev:
                        worst[col] = max(worst[col], abs((row["share"] - prev[code]["share"]) - float(row[col])))
    sums = {d: sum(v["share"] for v in by[d].values()) for d in dates}
    return {"dates": len(dates), "rows": len(rows), "err_d1": worst["d1"], "err_d5": worst["d5"], "err_d20": worst["d20"],
            "sum_share": sums.get(latest), "sum_dev_max": max(abs(s - 1.0) for s in sums.values()), "codes_latest": set(by.get(latest) or {})}

def write_amv_board(path: Path, rows: Sequence[Tuple], meta: Dict[str, str], level: str = "L2") -> None:
    con = open_db(path, wal=False, ddl=AMV_BOARD_DDL)
    try:
        if rows:
            dates, codes = sorted({r[0] for r in rows}), sorted({r[2] for r in rows})
            con.execute(f"DELETE FROM sector_daily WHERE level=? AND date>=? AND date<=? AND code IN ({','.join('?' * len(codes))})", [level, dates[0], dates[-1], *codes])
            con.executemany("INSERT OR REPLACE INTO sector_daily(date,level,code,name,amv,share,rank,d1,d5,d20) VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        con.executemany("INSERT OR REPLACE INTO store_meta(key,value) VALUES(?,?)", [(k, str(v)) for k, v in meta.items()])
        con.commit()
    finally:
        con.close()

def write_sector_temp(panel_dir: Path, doc: Dict[str, Any]) -> Path:
    return write_json_atomic(panel_dir / "sector_temp_latest.json", doc)

def insert_ths_tables(con: sqlite3.Connection, board_rows: Iterable[Tuple], board_members: Dict[str, List[str]], concepts: Sequence[Dict[str, Any]], concept_members: Dict[str, List[str]], broad: Sequence[Dict[str, Any]], broad_members: Dict[str, List[str]], now: str) -> None:
    con.executemany("INSERT OR REPLACE INTO board(code,name,sw_level,l1,l1_src,n_members,updated_at) VALUES(?,?,?,?,?,?,?)", board_rows)
    con.executemany("INSERT OR REPLACE INTO board_member(board_code,stock) VALUES(?,?)", [(c, s) for c, ss in board_members.items() for s in ss])
    con.executemany("INSERT OR REPLACE INTO concept(code,name,n_members,updated_at) VALUES(?,?,?,?)", [(c["code"], c["name"], c["n_members"], now) for c in concepts])
    con.executemany("INSERT OR REPLACE INTO concept_member(concept_code,stock) VALUES(?,?)", [(c, s) for c, ss in concept_members.items() for s in ss])
    con.executemany("INSERT OR REPLACE INTO broad_index(code,name,n_members,updated_at) VALUES(?,?,?,?)", [(b["code"], b["name"], b["n_members"], now) for b in broad])
    con.executemany("INSERT OR REPLACE INTO broad_index_member(index_code,stock) VALUES(?,?)", [(c, s) for c, ss in broad_members.items() for s in ss])
