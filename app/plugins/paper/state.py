# -*- coding: utf-8 -*-
"""纸面账本状态层：路径隔离、排他锁、原子写、节流备份与审计。"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from app.core import paths as _paths
from app.core.contract import (
    FileLockTimeout, append_jsonl_line, atomic_write_json_file,
    backup_file_to_dir, copy_file_to_dir, exclusive_lock,
)

__all__ = [
    "FileLockTimeout", "PaperPaths", "atomic_write_json", "audit",
    "backup_file", "get_paths", "locked", "now_str", "read_json", "reset_to_initial",
]

ACCOUNT_NAME, TRADES_NAME, CONDITIONS_NAME = "paper_account.json", "paper_trades.json", "conditional_orders.json"
FREEZE_NAME, MANUAL_LOCK_NAME, ENGINE_STATE_NAME = "manual_orders_state.json", "manual_lock.json", "engine_state.json"
KILL_SWITCH_NAME, AUDIT_NAME, BACKUPS_NAME = "kill_switch.json", "audit.log", "backups"
INITIAL_CASH, BACKUP_THROTTLE_S, BACKUP_KEEP = 500000.0, 60.0, 200
_AUDIT_LOCK, _BACKUP_LOCK, _BACKUP_TS = threading.Lock(), threading.Lock(), {}
_JSON_CACHE_LOCK, _JSON_CACHE, _JSON_CACHE_MAX = threading.Lock(), {}, 512


@dataclass(frozen=True)
class PaperPaths:
    root: Path; account: Path; trades: Path; conditions: Path; freeze: Path
    manual_lock: Path; engine_state: Path; kill_switch: Path; audit: Path; backups: Path

def get_paths(root: Optional[Any] = None) -> PaperPaths:
    env = os.environ.get("PANEL_V2_PAPER_DIR")
    r = Path(root).expanduser() if root is not None else (Path(env).expanduser() if env else Path(_paths.PAPER_STATE_DIR))
    return PaperPaths(r, r / ACCOUNT_NAME, r / TRADES_NAME, r / CONDITIONS_NAME, r / FREEZE_NAME,
                      r / MANUAL_LOCK_NAME, r / ENGINE_STATE_NAME, r / KILL_SWITCH_NAME, r / AUDIT_NAME, r / BACKUPS_NAME)

def now_str(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() if ts is None else ts))

def _stamp(now: Optional[float] = None) -> str:
    t = time.time() if now is None else now
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(t)) + (".%06d" % (int(t * 1e6) % 1000000))


def _cache_put(key: str, mtime_ns: int, size: int, text: str) -> None:
    with _JSON_CACHE_LOCK:
        if len(_JSON_CACHE) >= _JSON_CACHE_MAX: _JSON_CACHE.clear()
        _JSON_CACHE[key] = (mtime_ns, size, text)

def read_json(path: Any, default: Any = None) -> Any:
    key = os.path.abspath(str(path))
    try:
        st = os.stat(key)
        with _JSON_CACHE_LOCK:
            hit = _JSON_CACHE.get(key)
        if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return json.loads(hit[2])
        with open(key, encoding="utf-8") as f:
            text = f.read()
        val = json.loads(text)
        _cache_put(key, st.st_mtime_ns, st.st_size, text)
        return val
    except (OSError, ValueError):
        return default

def audit(event: str, detail: str = "", root: Optional[Any] = None) -> None:
    try:
        folder = Path(root) if root is not None else get_paths().root
        line = json.dumps({"ts": now_str(), "event": str(event or ""), "detail": str(detail or "")}, ensure_ascii=False)
        with _AUDIT_LOCK: append_jsonl_line(folder / AUDIT_NAME, line)
    except Exception:
        pass

def backup_file(path: Any, tag: str = "write", *, throttle: bool = True) -> Optional[Path]:
    key, now = os.path.abspath(str(path)), time.time()
    if throttle:
        with _BACKUP_LOCK:
            if (last := _BACKUP_TS.get(key)) is not None and (now - last) < BACKUP_THROTTLE_S: return None
    src = Path(key)
    try:
        if not src.is_file(): return None
    except OSError: return None
    with _BACKUP_LOCK:
        if throttle and (last := _BACKUP_TS.get(key)) is not None and (now - last) < BACKUP_THROTTLE_S: return None
        _BACKUP_TS[key] = now
    return backup_file_to_dir(src, src.parent / BACKUPS_NAME, tag, _stamp(now), keep=BACKUP_KEEP)

def atomic_write_json(path: Any, doc: Any, *, audit_event: str = "", detail: str = "") -> None:
    p, key = Path(path), os.path.abspath(str(path))
    backup_file(p)
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    atomic_write_json_file(p, payload)
    try:
        st = os.stat(key)
        _cache_put(key, st.st_mtime_ns, st.st_size, payload)
    except OSError: pass
    audit(audit_event or "write", detail or f"{p.name} {len(payload.encode('utf-8'))}B", root=p.parent)


def locked(path: Any, timeout_s: float = 10.0):
    return exclusive_lock(path, timeout_s=timeout_s)


def reset_to_initial(root: Optional[Any] = None, initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
    pp = get_paths(root)
    dest = pp.backups / f"reset_{_stamp()}"
    archived = [src.name for src in (pp.account, pp.trades, pp.conditions, pp.freeze, pp.manual_lock, pp.kill_switch)
                if copy_file_to_dir(src, dest)]
    day, cash = now_str()[:10], float(initial_cash)
    acct = {
        "initial_cash": cash, "cash": cash, "positions": {}, "realized_pnl": 0.0,
        "equity_curve": [{"date": day, "total": round(cash, 2), "mtm": True, "mtm_source": "close", "missing": [], "marks": {}}],
        "stats": {"win_rate": 0.0, "closed_trades": 0, "wins": 0},
        "updated_at": now_str(), "trade_date": day, "source": "paper_reset_to_initial",
    }
    atomic_write_json(pp.account, acct, audit_event="reset.account",
                      detail=f"reset_to_initial 初始资金 {cash:.2f}（旧账本归档 {len(archived)} 个文件）")
    atomic_write_json(pp.trades, {"schema_version": "1.0.0", "updated_at": now_str(), "trades": []},
                      audit_event="reset.trades", detail="reset_to_initial 清空成交流水")
    return {"root": str(pp.root), "backup_dir": str(dest) if archived else "",
            "archived": archived, "initial_cash": cash, "cash": cash, "trade_date": day}
