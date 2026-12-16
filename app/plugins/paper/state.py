# -*- coding: utf-8 -*-
"""纸面账本状态层：路径隔离、排他锁、原子写、节流备份与审计。"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from app.core import paths as _paths
from app.core.contract import (
    FileLockTimeout, append_jsonl_line, atomic_write_json_file,
    backup_file_to_dir, copy_file_to_dir, exclusive_lock,
)

__all__ = [
    "FileLockTimeout", "PaperPaths", "atomic_write_json", "audit",
    "backup_file", "get_paths", "locked", "now_str", "read_json", "reset_to_initial",
]

ACCOUNT_NAME = "paper_account.json"
TRADES_NAME = "paper_trades.json"
CONDITIONS_NAME = "conditional_orders.json"
FREEZE_NAME = "manual_orders_state.json"
MANUAL_LOCK_NAME = "manual_lock.json"
ENGINE_STATE_NAME = "engine_state.json"
KILL_SWITCH_NAME = "kill_switch.json"
AUDIT_NAME = "audit.log"
BACKUPS_NAME = "backups"

INITIAL_CASH = 500000.0
BACKUP_THROTTLE_S = 60.0
BACKUP_KEEP = 200

_AUDIT_LOCK = threading.Lock()
_BACKUP_TS: Dict[str, float] = {}
_BACKUP_LOCK = threading.Lock()


@dataclass(frozen=True)
class PaperPaths:
    root: Path
    account: Path
    trades: Path
    conditions: Path
    freeze: Path
    manual_lock: Path
    engine_state: Path
    kill_switch: Path
    audit: Path
    backups: Path


def _paper_root(root: Optional[Any] = None) -> Path:
    if root is not None:
        return Path(root).expanduser()
    env = os.environ.get("PANEL_V2_PAPER_DIR")
    return Path(env).expanduser() if env else Path(_paths.PAPER_STATE_DIR)


def get_paths(root: Optional[Any] = None) -> PaperPaths:
    r = _paper_root(root)
    return PaperPaths(
        root=r, account=r / ACCOUNT_NAME, trades=r / TRADES_NAME,
        conditions=r / CONDITIONS_NAME, freeze=r / FREEZE_NAME,
        manual_lock=r / MANUAL_LOCK_NAME, engine_state=r / ENGINE_STATE_NAME,
        kill_switch=r / KILL_SWITCH_NAME, audit=r / AUDIT_NAME, backups=r / BACKUPS_NAME,
    )


def now_str(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() if ts is None else ts))


def read_json(path: Any, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def audit(event: str, detail: str = "", root: Optional[Any] = None) -> None:
    try:
        folder = Path(root) if root is not None else get_paths().root
        line = json.dumps({"ts": now_str(), "event": str(event or ""), "detail": str(detail or "")}, ensure_ascii=False)
        with _AUDIT_LOCK:
            append_jsonl_line(folder / AUDIT_NAME, line)
    except Exception:
        pass


def backup_file(path: Any, tag: str = "write", *, throttle: bool = True) -> Optional[Path]:
    src = Path(path)
    try:
        if not src.is_file():
            return None
        key = str(src.resolve())
    except OSError:
        return None
    now = time.time()
    with _BACKUP_LOCK:
        if throttle and (last := _BACKUP_TS.get(key)) is not None and (now - last) < BACKUP_THROTTLE_S:
            return None
        _BACKUP_TS[key] = now
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + (".%06d" % (int(now * 1e6) % 1000000))
    return backup_file_to_dir(src, src.parent / BACKUPS_NAME, tag, stamp, keep=BACKUP_KEEP)


def atomic_write_json(path: Any, doc: Any, *, audit_event: str = "", detail: str = "") -> None:
    p = Path(path)
    backup_file(p)
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    atomic_write_json_file(p, payload)
    audit(audit_event or "write", detail or ("%s %dB" % (p.name, len(payload.encode("utf-8")))), root=p.parent)


def locked(path: Any, timeout_s: float = 10.0):
    return exclusive_lock(path, timeout_s=timeout_s)


@contextmanager
def _noop_lock() -> Iterator[None]:
    yield


def reset_to_initial(root: Optional[Any] = None, initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
    pp = get_paths(root)
    ts = time.strftime("%Y%m%d-%H%M%S", time.localtime()) + (".%06d" % (int(time.time() * 1e6) % 1000000))
    dest = pp.backups / f"reset_{ts}"
    archived = [src.name for src in (pp.account, pp.trades, pp.conditions, pp.freeze, pp.manual_lock, pp.kill_switch)
                if copy_file_to_dir(src, dest)]
    day, cash = now_str()[:10], float(initial_cash)
    acct = {
        "initial_cash": cash, "cash": cash, "positions": {}, "realized_pnl": 0.0,
        "equity_curve": [{"date": day, "total": round(cash, 2), "mtm": True,
                          "mtm_source": "close", "missing": [], "marks": {}}],
        "stats": {"win_rate": 0.0, "closed_trades": 0, "wins": 0},
        "updated_at": now_str(), "trade_date": day, "source": "paper_reset_to_initial",
    }
    atomic_write_json(pp.account, acct, audit_event="reset.account",
                      detail="reset_to_initial 初始资金 %.2f（旧账本归档 %d 个文件）" % (cash, len(archived)))
    atomic_write_json(pp.trades, {"schema_version": "1.0.0", "updated_at": now_str(), "trades": []},
                      audit_event="reset.trades", detail="reset_to_initial 清空成交流水")
    return {"root": str(pp.root), "backup_dir": str(dest) if archived else "",
            "archived": archived, "initial_cash": cash, "cash": cash, "trade_date": day}
