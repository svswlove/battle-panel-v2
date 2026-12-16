# -*- coding: utf-8 -*-
"""tools/_common.py · Shared stdlib helpers for tools/ scripts (SQLite, JSON, dates, HTTP, paths, CLI)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
TZ_SH = dt.timezone(dt.timedelta(hours=8))
STOCK_RE = re.compile(r"^\d{6}$")


def ensure_root_on_path() -> Path:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return ROOT


def default_ws() -> Path:
    if env := os.environ.get("PANEL_V2_WS"):
        return Path(env).expanduser().resolve()
    return ROOT.parents[1] if ROOT.parent.name == "projects" else ROOT


def default_data_dir() -> Path:
    if env := os.environ.get("PANEL_V2_DATA_DIR"):
        return Path(env).expanduser().resolve()
    return default_ws() / "data"


def resolve_path(raw: Optional[str], fallback: Path) -> Path:
    return Path(raw).expanduser().resolve() if raw else fallback


def now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def now_iso() -> str:
    return now_sh().isoformat(timespec="seconds")


def now_str() -> str:
    return now_sh().strftime("%Y-%m-%d %H:%M:%S")


def today_d8() -> str:
    return now_sh().strftime("%Y%m%d")


def norm_d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "").replace("/", "")[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def fmt_d10(raw: Any) -> str:
    d8 = norm_d8(raw)
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if d8 else ""


def utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def log(msg: str) -> None:
    print(msg, flush=True)


def fail(title: str, *lines: str, code: int = 2) -> None:
    print("[错误] " + title, file=sys.stderr)
    for ln in lines:
        print("       " + ln, file=sys.stderr)
    raise SystemExit(code)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def write_json_atomic(path: Path, doc: Any, *, indent: Optional[int] = 1, compact: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) if compact else (json.dumps(doc, ensure_ascii=False, indent=indent) + "\n")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def ro_connect(path: Path, *, row_factory: bool = False, timeout: float = 15.0) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=timeout)
    if row_factory:
        con.row_factory = sqlite3.Row
    return con


def open_db(path: Path, *, wal: bool = True, ddl: Sequence[str] = (), timeout: float = 15.0) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=timeout)
    if wal:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
    for stmt in ddl:
        con.execute(stmt)
    return con


def table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def table_cols(con: sqlite3.Connection, name: str) -> List[str]:
    return [str(r[1]) for r in con.execute(f"PRAGMA table_info({name})").fetchall()]


def delete_in(con: sqlite3.Connection, table: str, key_col: str, codes: Sequence[str]) -> None:
    items = list(codes)
    for i in range(0, len(items), 500):
        ch = items[i:i + 500]
        con.execute(f"DELETE FROM {table} WHERE {key_col} IN ({','.join('?' * len(ch))})", ch)


def http_fetch(url: str, *, timeout: float = 15.0, headers: Optional[Dict[str, str]] = None, data: Optional[bytes] = None) -> Tuple[int, bytes]:
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}), timeout=timeout) as resp:
        return int(getattr(resp, "status", 200)), resp.read()


def http_get_json(url: str, *, timeout: float = 15.0, headers: Optional[Dict[str, str]] = None) -> Any:
    return json.loads(http_fetch(url, timeout=timeout, headers=headers)[1].decode("utf-8", errors="replace"))


def safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    try:
        x = float(val)
        return default if (x != x) else x
    except (TypeError, ValueError):
        return default


def safe_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def code6(raw: Any) -> str:
    s = re.sub(r"\D", "", str(raw or ""))
    return s[-6:].zfill(6) if s else ""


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
