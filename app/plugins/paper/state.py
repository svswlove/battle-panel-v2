# -*- coding: utf-8 -*-
"""app/plugins/paper/state.py · 纸面账本的状态层（路径 / 锁 / 原子写 / 备份 / 审计）

【职责】纸面交易状态通道：broker.py / orders.py / service.py 一律通过本模块读写账本，
底层互斥锁、备份与原子替换原语经 `app.core.contract` 统一转口提供。

【路径隔离】
账本目录默认 `<WS>/data/panel_v2/paper/`（见 paths.PAPER_STATE_DIR），
**绝不碰** `engine/state/*` 与 `data/panel/*`。`PANEL_V2_PAPER_DIR` 环境变量可覆盖，
且**每次 get_paths() 都重读**——测试在 import 之后再设 env 也生效，绝不写真实账本目录。
"""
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
    FileLockTimeout,
    append_jsonl_line,
    atomic_write_json_file,
    backup_file_to_dir,
    copy_file_to_dir,
    exclusive_lock,
)

__all__ = [
    "FileLockTimeout",
    "PaperPaths",
    "atomic_write_json",
    "audit",
    "backup_file",
    "get_paths",
    "locked",
    "now_str",
    "read_json",
    "reset_to_initial",
]

# 账本文件名（唯一源：broker / orders / service 都从这里取，不各自拼字符串）
ACCOUNT_NAME = "paper_account.json"
TRADES_NAME = "paper_trades.json"
CONDITIONS_NAME = "conditional_orders.json"
FREEZE_NAME = "manual_orders_state.json"
MANUAL_LOCK_NAME = "manual_lock.json"
ENGINE_STATE_NAME = "engine_state.json"
KILL_SWITCH_NAME = "kill_switch.json"
AUDIT_NAME = "audit.log"
BACKUPS_NAME = "backups"

# 纸面初始资金（元；2026-08-24 主人定 50 万）
INITIAL_CASH = 500000.0

# 备份节流窗口：同一进程同一路径 60s 内只备份一次（防高频下单把磁盘打爆）
BACKUP_THROTTLE_S = 60.0
# 每个「文件+标签」保留的备份份数上限（超出的从旧到新删）
BACKUP_KEEP = 200


@dataclass(frozen=True)
class PaperPaths:
    """一份账本目录的全部落地路径（frozen：装配后不再改，避免半路换目录写错账）。"""

    root: Path
    account: Path        # paper_account.json（独立账本，每笔成交原子更新）
    trades: Path         # paper_trades.json（委托/成交流水）
    conditions: Path     # conditional_orders.json（条件单）
    freeze: Path         # manual_orders_state.json（挂单冻结的资金/持仓）
    manual_lock: Path    # manual_lock.json（手工优先锁：{code: {date, ts, order_id}}）
    engine_state: Path   # engine_state.json（只读；trade_mode 固定 paper）
    kill_switch: Path    # kill_switch.json（纸面急停；缺省不存在 = 未急停）
    audit: Path          # audit.log（每行一条 JSON：ts/event/detail）
    backups: Path        # backups/（写前快照 + reset 归档）


def _paper_root(root: Optional[Any] = None) -> Path:
    """解析账本根目录：显式 root 优先 → 环境变量 PANEL_V2_PAPER_DIR → paths.PAPER_STATE_DIR。

    环境变量在这里**每次重读**（不走 import 期常量），测试用 tmp 目录隔离时不写真实账本。
    """
    if root is not None:
        return Path(root).expanduser()
    env = os.environ.get("PANEL_V2_PAPER_DIR")
    if env:
        return Path(env).expanduser()
    return Path(_paths.PAPER_STATE_DIR)


def get_paths(root: Optional[Any] = None) -> PaperPaths:
    """账本目录 → PaperPaths（纯计算，不建目录、不写盘）。"""
    r = _paper_root(root)
    return PaperPaths(
        root=r,
        account=r / ACCOUNT_NAME,
        trades=r / TRADES_NAME,
        conditions=r / CONDITIONS_NAME,
        freeze=r / FREEZE_NAME,
        manual_lock=r / MANUAL_LOCK_NAME,
        engine_state=r / ENGINE_STATE_NAME,
        kill_switch=r / KILL_SWITCH_NAME,
        audit=r / AUDIT_NAME,
        backups=r / BACKUPS_NAME,
    )


def now_str(ts: Optional[float] = None) -> str:
    """统一时间口径（YYYY-MM-DD HH:MM:SS，本地时区）。"""
    return time.strftime("%Y-%m-%d %H:%M:%S",
                         time.localtime(time.time() if ts is None else ts))


def read_json(path: Any, default: Any = None) -> Any:
    """宽容读 JSON：文件缺失/损坏/权限异常 → default（账本读失败不得打断主流程）。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------ 审计
_AUDIT_LOCK = threading.Lock()


def audit(event: str, detail: str = "", root: Optional[Any] = None) -> None:
    """追加一条写审计到 <root>/audit.log（每行 JSON：ts / event / detail）。

    失败**静默**：审计是旁路，绝不允许因为磁盘满 / 目录只读把下单主链打断。
    root 缺省 = 默认账本目录；atomic_write_json 内部传目标文件的父目录，
    这样测试用 tmp 目录时审计也落在 tmp 里，不污染真实账本目录。
    """
    try:
        folder = Path(root) if root is not None else get_paths().root
        line = json.dumps({"ts": now_str(), "event": str(event or ""),
                           "detail": str(detail or "")}, ensure_ascii=False)
        with _AUDIT_LOCK:
            append_jsonl_line(folder / AUDIT_NAME, line)
    except Exception:  # noqa: BLE001 - 审计失败一律吞掉（旁路不得影响账本写入）
        pass


# ------------------------------------------------------------------ 备份
_BACKUP_TS: Dict[str, float] = {}
_BACKUP_LOCK = threading.Lock()


def backup_file(path: Any, tag: str = "write", *, throttle: bool = True) -> Optional[Path]:
    """把 path 复制一份到同目录 backups/，返回备份路径；源不存在 → None。"""
    src = Path(path)
    try:
        if not src.is_file():
            return None
        key = str(src.resolve())
    except OSError:
        return None
    now = time.time()
    with _BACKUP_LOCK:
        if throttle:
            last = _BACKUP_TS.get(key)
            if last is not None and (now - last) < BACKUP_THROTTLE_S:
                return None
        _BACKUP_TS[key] = now
    folder = src.parent / BACKUPS_NAME
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    stamp += ".%06d" % (int(now * 1e6) % 1000000)
    return backup_file_to_dir(src, folder, tag, stamp, keep=BACKUP_KEEP)


# ------------------------------------------------------------------ 原子写
def atomic_write_json(path: Any, doc: Any, *, audit_event: str = "",
                      detail: str = "") -> None:
    """原子写 JSON：经 core 原子写原语落盘并记一条账本审计。"""
    p = Path(path)
    backup_file(p)
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    atomic_write_json_file(p, payload)
    audit(audit_event or "write",
          detail or ("%s %dB" % (p.name, len(payload.encode("utf-8")))),
          root=p.parent)


# ------------------------------------------------------------------ 锁
def locked(path: Any, timeout_s: float = 10.0):
    """跨进程排他锁上下文（锁哨兵 = <path>.lock）。

    直接复用 vendored filelock.exclusive_lock；超时**不在这里吞**——
    broker 的 _ledger_lock 要捕获 FileLockTimeout 做 fail-open + 告警留痕，
    调用方自行决定降级策略（本层不擅自直通，避免掩盖丢更新）。

        with state.locked(paths.trades):
            ...读-改-写...
    """
    return exclusive_lock(path, timeout_s=timeout_s)


@contextmanager
def _noop_lock() -> Iterator[None]:
    """无可锁原语时的直通上下文（仅内部备用；正常路径不走这里）。"""
    yield


# ------------------------------------------------------------------ 重置
def reset_to_initial(root: Optional[Any] = None,
                     initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
    """归档当前账本 → 重建「空账户 + 空流水」；返回摘要（4.1.6 一键回初始的实现）。

    - 归档：把现存 account / trades / conditions / freeze / manual_lock 复制到
      backups/reset_<ts>/（复制不移动：原文件随后被空账本覆盖，但旧副本可整份拿回）；
    - 重建：paper_account.json = 初始现金、空持仓、equity_curve 一条当日初始值；
      paper_trades.json = 空 trades 数组（schema_version 与原口径一致）；
    - **不动** kill_switch.json（急停是人拍板的开关，重置账本不该顺手解除急停）；
    - 不动 engine_state.json（只读，trade_mode 恒 paper）。

    返回 {"root", "backup_dir", "archived", "initial_cash", "cash", "trade_date"}。
    """
    pp = get_paths(root)
    ts = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    ts += ".%06d" % (int(time.time() * 1e6) % 1000000)
    dest = pp.backups / ("reset_%s" % ts)
    archived = []
    for src in (pp.account, pp.trades, pp.conditions, pp.freeze,
                pp.manual_lock, pp.kill_switch):
        if copy_file_to_dir(src, dest):
            archived.append(src.name)

    day = now_str()[:10]
    cash = float(initial_cash)
    acct = {
        "initial_cash": cash,
        "cash": cash,
        "positions": {},
        "realized_pnl": 0.0,
        "equity_curve": [{"date": day, "total": round(cash, 2), "mtm": True,
                          "mtm_source": "close", "missing": [], "marks": {}}],
        "stats": {"win_rate": 0.0, "closed_trades": 0, "wins": 0},
        "updated_at": now_str(),
        "trade_date": day,
        "source": "paper_reset_to_initial",
    }
    atomic_write_json(pp.account, acct, audit_event="reset.account",
                      detail="reset_to_initial 初始资金 %.2f（旧账本归档 %d 个文件）"
                             % (cash, len(archived)))
    atomic_write_json(pp.trades,
                      {"schema_version": "1.0.0", "updated_at": now_str(), "trades": []},
                      audit_event="reset.trades", detail="reset_to_initial 清空成交流水")
    return {"root": str(pp.root),
            "backup_dir": str(dest) if archived else "",
            "archived": archived,
            "initial_cash": cash,
            "cash": cash,
            "trade_date": day}
