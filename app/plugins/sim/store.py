# -*- coding: utf-8 -*-
"""app/plugins/sim/store.py · 多宇宙隔离账本与个人错题本存储。

存储布局（默认在 ctx.data_dir，即 data/panel_v2/sim/）：
  index.json                   宇宙清单 + active_live_id / active_replay_id
  mistake_book.json            个人错题本
  universes/<uid>/state.json   单宇宙当前账户、持仓分批 lots、挂单、条件单、净值曲线
  universes/<uid>/executions.jsonl  不可变原子成交流水
  universes/<uid>/decisions.jsonl   不可变决策上下文快照

所有写盘与互斥锁严格走 app.core.contract 转口原语（零直写、零删除、零第三方库）。
"""
from __future__ import annotations

import copy
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import (
    append_jsonl_line,
    atomic_write_json_file,
    backup_file_to_dir,
    exclusive_lock,
)

__all__ = [
    "DEFAULT_CONFIG",
    "DEFAULT_INITIAL_CASH",
    "VALID_ACTIONS",
    "VALID_MODES",
    "SimStore",
    "default_universe_state",
    "now_str",
    "today8",
]

DEFAULT_INITIAL_CASH: float = 500000.0
VALID_MODES: tuple[str, ...] = ("live_paper", "dojo_run", "tm_campaign")
VALID_ACTIONS: tuple[str, ...] = ("BUY", "SELL", "PASS", "CANCEL")
_UID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_CONFIG: dict[str, Any] = {
    "slippage_bps": 5.0,
    "max_vol_ratio": 0.25,
    "commission_rate": 0.0001,
    "min_commission": 0.0,
    "stamp_duty_rate": 0.0005,
    "transfer_fee_rate": 0.00001,
    "max_single_pos_pct": 0.35,
    "chasing_pct_threshold": 7.0,
    "cooldown_sec": 3,
}


def now_str(ts: float | None = None) -> str:
    """本地时间字符串 YYYY-MM-DD HH:MM:SS。"""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() if ts is None else ts))


def today8(ts: float | None = None) -> str:
    """本地日期 YYYYMMDD。"""
    return time.strftime("%Y%m%d", time.localtime(time.time() if ts is None else ts))


def _norm_date8(value: Any) -> str:
    raw = re.sub(r"[^0-9]", "", str(value or ""))
    return raw[:8] if len(raw) >= 8 else ""


def _validate_uid(uid: str) -> str:
    clean = str(uid or "").strip()
    if not _UID_RE.fullmatch(clean):
        raise ValueError(f"非法宇宙 ID: {uid!r}（仅允许字母/数字/_/-，长度 1~64）")
    return clean


def _read_json_safe(path: Path, default: Any = None) -> Any:
    try:
        if not path.is_file():
            return copy.deepcopy(default)
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            return copy.deepcopy(default)
        return json.loads(text)
    except (OSError, ValueError):
        return copy.deepcopy(default)


def _read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    try:
        if not path.is_file():
            return []
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            item = json.loads(s)
            if isinstance(item, dict):
                out.append(item)
        except ValueError:
            continue
    return out


def default_universe_state(
    uid: str,
    name: str,
    mode: str = "live_paper",
    *,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    trade_date: str = "",
    sim_time: str = "09:30:00",
    config: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造标准初始宇宙状态字典。"""
    if mode not in VALID_MODES:
        raise ValueError(f"不支持的宇宙模式: {mode!r}（允许 {VALID_MODES}）")
    cash_val = round(float(initial_cash), 2)
    if cash_val <= 0:
        raise ValueError("initial_cash 必须大于 0")
    ts = now_str()
    d8 = _norm_date8(trade_date) or today8()
    merged_cfg = dict(DEFAULT_CONFIG)
    if isinstance(config, dict):
        merged_cfg.update(config)
    return {
        "schema_version": 1,
        "uid": _validate_uid(uid),
        "name": str(name or uid).strip() or uid,
        "mode": mode,
        "archived": False,
        "created_at": ts,
        "updated_at": ts,
        "initial_cash": cash_val,
        "cash": cash_val,
        "frozen_cash": 0.0,
        "realized_pnl": 0.0,
        "trade_date": d8,
        "sim_time": str(sim_time or "09:30:00"),
        "positions": {},
        "pending_orders": [],
        "cond_orders": [],
        "equity_curve": [
            {
                "date": d8,
                "time": str(sim_time or "09:30:00"),
                "equity": cash_val,
                "cash": cash_val,
                "market_value": 0.0,
                "return_pct": 0.0,
            }
        ],
        "watchlist": [],
        "premarket_notes": {},
        "config": merged_cfg,
        "meta": copy.deepcopy(meta) if isinstance(meta, dict) else {},
    }


def _summary_from_state(state: dict[str, Any]) -> dict[str, Any]:
    positions = state.get("positions") or {}
    pos_mv = sum(
        float(p.get("market_value") or (float(p.get("qty") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0)))
        for p in positions.values()
        if isinstance(p, dict) and int(p.get("qty") or 0) > 0
    )
    cash = float(state.get("cash") or 0.0)
    init_cash = float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    equity = round(cash + pos_mv, 2)
    ret_pct = round((equity / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    return {
        "uid": str(state.get("uid") or ""),
        "name": str(state.get("name") or ""),
        "mode": str(state.get("mode") or "live_paper"),
        "archived": bool(state.get("archived", False)),
        "created_at": str(state.get("created_at") or ""),
        "updated_at": str(state.get("updated_at") or ""),
        "trade_date": str(state.get("trade_date") or ""),
        "sim_time": str(state.get("sim_time") or "09:30:00"),
        "initial_cash": round(init_cash, 2),
        "equity": equity,
        "return_pct": ret_pct,
        "position_count": sum(1 for p in positions.values() if isinstance(p, dict) and int(p.get("qty") or 0) > 0),
    }


class SimStore:
    """线程安全 + 跨进程文件锁的多宇宙模拟账本存储。"""

    def __init__(self, base_dir: Path | str | None = None, ctx: Any = None) -> None:
        if base_dir is not None:
            self.base_dir = Path(base_dir).expanduser().resolve()
        elif ctx is not None and getattr(ctx, "data_dir", None) is not None:
            self.base_dir = Path(ctx.data_dir).resolve()
        else:
            self.base_dir = _paths.plugin_out_dir("sim").resolve()
        self._tlock = threading.RLock()

    # ------------------------------------------------------------ 路径定位

    @property
    def index_path(self) -> Path:
        return self.base_dir / "index.json"

    @property
    def mistake_book_path(self) -> Path:
        return self.base_dir / "mistake_book.json"

    @property
    def backups_dir(self) -> Path:
        return self.base_dir / "backups"

    def universe_dir(self, uid: str) -> Path:
        return self.base_dir / "universes" / _validate_uid(uid)

    def state_path(self, uid: str) -> Path:
        return self.universe_dir(uid) / "state.json"

    def executions_path(self, uid: str) -> Path:
        return self.universe_dir(uid) / "executions.jsonl"

    def decisions_path(self, uid: str) -> Path:
        return self.universe_dir(uid) / "decisions.jsonl"

    # ------------------------------------------------------------ 索引管理

    def _empty_index(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "updated_at": now_str(),
            "active_live_id": None,
            "active_replay_id": None,
            "universes": {},
        }

    def _load_index_unlocked(self) -> dict[str, Any]:
        doc = _read_json_safe(self.index_path, None)
        if not isinstance(doc, dict):
            return self._empty_index()
        doc.setdefault("schema_version", 1)
        doc.setdefault("active_live_id", None)
        doc.setdefault("active_replay_id", None)
        if not isinstance(doc.get("universes"), dict):
            doc["universes"] = {}
        return doc

    def _save_index_unlocked(self, doc: dict[str, Any]) -> None:
        doc["updated_at"] = now_str()
        atomic_write_json_file(self.index_path, doc, indent=2)

    def get_index(self) -> dict[str, Any]:
        """读取宇宙清单索引。"""
        with self._tlock:
            return self._load_index_unlocked()

    def set_active_universe(self, slot: str, uid: str | None) -> dict[str, Any]:
        """设置活跃宇宙（slot='live' 或 'replay'）。"""
        key = "active_live_id" if slot == "live" else ("active_replay_id" if slot == "replay" else "")
        if not key:
            raise ValueError(f"slot 必须是 'live' 或 'replay'，实际: {slot!r}")
        clean_uid = _validate_uid(uid) if uid is not None else None
        with self._tlock, exclusive_lock(self.index_path):
            idx = self._load_index_unlocked()
            if clean_uid is not None and clean_uid not in idx["universes"]:
                raise KeyError(f"宇宙不存在: {clean_uid}")
            idx[key] = clean_uid
            self._save_index_unlocked(idx)
            return copy.deepcopy(idx)

    def get_active_universe(self, slot: str) -> dict[str, Any] | None:
        """读取当前活跃宇宙完整状态。"""
        key = "active_live_id" if slot == "live" else ("active_replay_id" if slot == "replay" else "")
        if not key:
            raise ValueError(f"slot 必须是 'live' 或 'replay'，实际: {slot!r}")
        idx = self.get_index()
        uid = idx.get(key)
        if not uid:
            return None
        st = self.get_universe(uid)
        if st is None or st.get("archived"):
            return None
        return st

    # ------------------------------------------------------------ 宇宙 CRUD

    def create_universe(
        self,
        name: str,
        mode: str = "live_paper",
        *,
        uid: str | None = None,
        initial_cash: float = DEFAULT_INITIAL_CASH,
        trade_date: str = "",
        sim_time: str = "09:30:00",
        config: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
        set_active: bool = False,
    ) -> dict[str, Any]:
        """新建一个隔离模拟宇宙并登记进 index.json。"""
        if uid is None:
            prefix = {"live_paper": "live", "dojo_run": "dojo", "tm_campaign": "tm"}.get(mode, "sim")
            uid = f"{prefix}_{today8()}_{uuid.uuid4().hex[:8]}"
        clean_uid = _validate_uid(uid)
        state = default_universe_state(
            clean_uid,
            name,
            mode,
            initial_cash=initial_cash,
            trade_date=trade_date,
            sim_time=sim_time,
            config=config,
            meta=meta,
        )
        with self._tlock, exclusive_lock(self.index_path):
            idx = self._load_index_unlocked()
            if clean_uid in idx["universes"] and self.state_path(clean_uid).is_file():
                raise ValueError(f"宇宙 ID 已存在: {clean_uid}")
            atomic_write_json_file(self.state_path(clean_uid), state, indent=2)
            idx["universes"][clean_uid] = _summary_from_state(state)
            if set_active:
                if mode == "live_paper":
                    idx["active_live_id"] = clean_uid
                elif mode == "tm_campaign":
                    idx["active_replay_id"] = clean_uid
            self._save_index_unlocked(idx)
        return copy.deepcopy(state)

    def get_universe(self, uid: str) -> dict[str, Any] | None:
        """按 uid 读取完整宇宙状态；不存在返回 None。"""
        clean_uid = _validate_uid(uid)
        with self._tlock:
            doc = _read_json_safe(self.state_path(clean_uid), None)
            return doc if isinstance(doc, dict) else None

    def list_universes(
        self,
        *,
        mode: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        """列出宇宙摘要（按 updated_at 倒序）。"""
        idx = self.get_index()
        rows: list[dict[str, Any]] = []
        for item in (idx.get("universes") or {}).values():
            if not isinstance(item, dict):
                continue
            if not include_archived and item.get("archived"):
                continue
            if mode is not None and item.get("mode") != mode:
                continue
            rows.append(copy.deepcopy(item))
        rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        return rows

    def save_universe(self, state: dict[str, Any], *, backup: bool = False) -> dict[str, Any]:
        """原子保存宇宙状态并同步刷新 index.json 摘要。"""
        if not isinstance(state, dict) or not state.get("uid"):
            raise ValueError("state 必须是包含 uid 的 dict")
        clean_uid = _validate_uid(str(state["uid"]))
        to_save = copy.deepcopy(state)
        to_save["uid"] = clean_uid
        to_save["updated_at"] = now_str()
        sp = self.state_path(clean_uid)
        with self._tlock, exclusive_lock(self.index_path):
            if backup and sp.is_file():
                stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
                backup_file_to_dir(sp, self.backups_dir / clean_uid, "state", stamp, keep=50)
            atomic_write_json_file(sp, to_save, indent=2)
            idx = self._load_index_unlocked()
            idx["universes"][clean_uid] = _summary_from_state(to_save)
            self._save_index_unlocked(idx)
        return to_save

    def delete_universe(self, uid: str) -> bool:
        """逻辑归档宇宙（标记 archived=True，物理文件完整留存，永不删文件）。"""
        clean_uid = _validate_uid(uid)
        sp = self.state_path(clean_uid)
        with self._tlock, exclusive_lock(self.index_path):
            state = _read_json_safe(sp, None)
            idx = self._load_index_unlocked()
            if not isinstance(state, dict) and clean_uid not in idx["universes"]:
                return False
            if isinstance(state, dict):
                state["archived"] = True
                state["updated_at"] = now_str()
                atomic_write_json_file(sp, state, indent=2)
                idx["universes"][clean_uid] = _summary_from_state(state)
            elif clean_uid in idx["universes"]:
                idx["universes"][clean_uid]["archived"] = True
                idx["universes"][clean_uid]["updated_at"] = now_str()
            if idx.get("active_live_id") == clean_uid:
                idx["active_live_id"] = None
            if idx.get("active_replay_id") == clean_uid:
                idx["active_replay_id"] = None
            self._save_index_unlocked(idx)
            return True

    def save_premarket_note(self, uid: str, trade_date: str, note: Any) -> dict[str, Any]:
        """写入指定交易日的盘前 3 行预判卡。"""
        clean_uid = _validate_uid(uid)
        d8 = _norm_date8(trade_date)
        if not d8:
            raise ValueError(f"非法日期: {trade_date!r}")
        state = self.get_universe(clean_uid)
        if state is None:
            raise KeyError(f"宇宙不存在: {clean_uid}")
        notes = state.setdefault("premarket_notes", {})
        if not isinstance(notes, dict):
            notes = {}
            state["premarket_notes"] = notes
        notes[d8] = {
            "trade_date": d8,
            "updated_at": now_str(),
            "content": note,
        }
        return self.save_universe(state)

    def fork_universe(
        self,
        source_uid: str,
        new_name: str,
        *,
        new_uid: str | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        """时空分叉：完整复制源宇宙状态与流水到新分支宇宙。"""
        src = self.get_universe(source_uid)
        if src is None:
            raise KeyError(f"源宇宙不存在: {source_uid}")
        target_mode = mode or str(src.get("mode") or "tm_campaign")
        if new_uid is None:
            new_uid = f"fork_{today8()}_{uuid.uuid4().hex[:8]}"
        clean_new = _validate_uid(new_uid)
        cloned = copy.deepcopy(src)
        cloned["uid"] = clean_new
        cloned["name"] = str(new_name or f"{src.get('name')}-分支").strip()
        cloned["mode"] = target_mode
        cloned["archived"] = False
        cloned["created_at"] = now_str()
        cloned["updated_at"] = now_str()
        meta = cloned.setdefault("meta", {})
        if isinstance(meta, dict):
            meta["forked_from"] = source_uid
            meta["forked_at"] = cloned["created_at"]
        execs = self.load_executions(source_uid)
        decs = self.load_decisions(source_uid)
        with self._tlock, exclusive_lock(self.index_path):
            idx = self._load_index_unlocked()
            atomic_write_json_file(self.state_path(clean_new), cloned, indent=2)
            for row in execs:
                append_jsonl_line(self.executions_path(clean_new), json.dumps(row, ensure_ascii=False))
            for row in decs:
                append_jsonl_line(self.decisions_path(clean_new), json.dumps(row, ensure_ascii=False))
            idx["universes"][clean_new] = _summary_from_state(cloned)
            self._save_index_unlocked(idx)
        return cloned

    # ------------------------------------------------------------ 不可变流水

    def append_execution(self, uid: str, record: dict[str, Any]) -> dict[str, Any]:
        """追加一条不可变成交记录到 executions.jsonl。"""
        clean_uid = _validate_uid(uid)
        if not isinstance(record, dict):
            raise ValueError("execution record 必须是 dict")
        row = copy.deepcopy(record)
        row.setdefault("exec_id", f"ex_{uuid.uuid4().hex[:12]}")
        row.setdefault("order_id", "")
        row.setdefault("ts", now_str())
        row["trade_date"] = _norm_date8(row.get("trade_date")) or today8()
        row.setdefault("ts_code", "")
        row.setdefault("name", "")
        row["side"] = str(row.get("side") or "").upper()
        row["qty"] = int(row.get("qty") or 0)
        row["price"] = round(float(row.get("price") or 0.0), 4)
        row["amount"] = round(float(row.get("amount") or (row["qty"] * row["price"])), 2)
        row["commission"] = round(float(row.get("commission") or 0.0), 2)
        row["stamp_duty"] = round(float(row.get("stamp_duty") or 0.0), 2)
        row["transfer_fee"] = round(float(row.get("transfer_fee") or 0.0), 2)
        fee_default = round(row["commission"] + row["stamp_duty"] + row["transfer_fee"], 2)
        row["fee"] = round(float(row.get("fee") if row.get("fee") is not None else fee_default), 2)
        row["slippage_bps"] = float(row.get("slippage_bps") or 0.0)
        row.setdefault("tag", "")
        row.setdefault("stop_loss_1r", None)
        row.setdefault("discipline_flags", [])
        row.setdefault("reason", "")

        ep = self.executions_path(clean_uid)
        line = json.dumps(row, ensure_ascii=False)
        with self._tlock, exclusive_lock(ep):
            append_jsonl_line(ep, line)
        return row

    def load_executions(
        self,
        uid: str,
        *,
        ts_code: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """读取宇宙成交流水（按写入顺序；支持按 ts_code 与 limit 截取末尾 N 条）。"""
        clean_uid = _validate_uid(uid)
        with self._tlock:
            rows = _read_jsonl_safe(self.executions_path(clean_uid))
        if ts_code:
            code_u = str(ts_code).strip().upper()
            rows = [r for r in rows if str(r.get("ts_code") or "").upper() == code_u]
        if limit is not None and limit > 0:
            rows = rows[-int(limit):]
        return rows

    def append_decision(self, uid: str, record: dict[str, Any]) -> dict[str, Any]:
        """追加一条不可变决策上下文快照到 decisions.jsonl。"""
        clean_uid = _validate_uid(uid)
        if not isinstance(record, dict):
            raise ValueError("decision record 必须是 dict")
        row = copy.deepcopy(record)
        row.setdefault("decision_id", f"dec_{uuid.uuid4().hex[:12]}")
        row.setdefault("ts", now_str())
        row["trade_date"] = _norm_date8(row.get("trade_date")) or today8()
        action = str(row.get("action") or "PASS").upper()
        if action not in VALID_ACTIONS:
            raise ValueError(f"非法决策 action: {action!r}（允许 {VALID_ACTIONS}）")
        row["action"] = action
        row.setdefault("ts_code", "")
        row.setdefault("logic_tag", "")
        row.setdefault("mood_tag", "")
        row.setdefault("stop_loss_1r", None)
        row.setdefault("note", "")
        row.setdefault("discipline_flags", [])
        row.setdefault("env_snapshot", {})

        dp = self.decisions_path(clean_uid)
        line = json.dumps(row, ensure_ascii=False)
        with self._tlock, exclusive_lock(dp):
            append_jsonl_line(dp, line)
        return row

    def load_decisions(
        self,
        uid: str,
        *,
        ts_code: str | None = None,
        action: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """读取宇宙决策快照流水。"""
        clean_uid = _validate_uid(uid)
        with self._tlock:
            rows = _read_jsonl_safe(self.decisions_path(clean_uid))
        if ts_code:
            code_u = str(ts_code).strip().upper()
            rows = [r for r in rows if str(r.get("ts_code") or "").upper() == code_u]
        if action:
            act_u = str(action).strip().upper()
            rows = [r for r in rows if str(r.get("action") or "").upper() == act_u]
        if limit is not None and limit > 0:
            rows = rows[-int(limit):]
        return rows

    # ------------------------------------------------------------ 个人错题本

    def _load_mistakes_unlocked(self) -> dict[str, Any]:
        doc = _read_json_safe(self.mistake_book_path, None)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            return {"schema_version": 1, "updated_at": now_str(), "items": []}
        return doc

    def add_mistake(self, item: dict[str, Any]) -> dict[str, Any]:
        """向个人错题本新增一条错题。"""
        if not isinstance(item, dict):
            raise ValueError("mistake item 必须是 dict")
        row = {
            "id": str(item.get("id") or f"mst_{uuid.uuid4().hex[:10]}"),
            "source_uid": str(item.get("source_uid") or ""),
            "source_mode": str(item.get("source_mode") or ""),
            "ts_code": str(item.get("ts_code") or "").upper(),
            "name": str(item.get("name") or ""),
            "entry_date": _norm_date8(item.get("entry_date")),
            "exit_date": _norm_date8(item.get("exit_date")),
            "pnl_pct": round(float(item.get("pnl_pct") or 0.0), 2),
            "r_multiple": (
                round(float(item["r_multiple"]), 2)
                if item.get("r_multiple") is not None
                else None
            ),
            "mistake_tags": [str(t) for t in (item.get("mistake_tags") or []) if str(t).strip()],
            "note": str(item.get("note") or ""),
            "created_at": str(item.get("created_at") or now_str()),
            "retest_count": int(item.get("retest_count") or 0),
            "best_retest_pnl_pct": (
                round(float(item["best_retest_pnl_pct"]), 2)
                if item.get("best_retest_pnl_pct") is not None
                else None
            ),
        }
        with self._tlock, exclusive_lock(self.mistake_book_path):
            doc = self._load_mistakes_unlocked()
            doc["items"].append(row)
            doc["updated_at"] = now_str()
            atomic_write_json_file(self.mistake_book_path, doc, indent=2)
        return copy.deepcopy(row)

    def list_mistakes(
        self,
        *,
        ts_code: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        """查询错题本（按 created_at 倒序）。"""
        with self._tlock:
            doc = self._load_mistakes_unlocked()
            items = [copy.deepcopy(x) for x in doc.get("items", []) if isinstance(x, dict)]
        if ts_code:
            cu = str(ts_code).strip().upper()
            items = [x for x in items if str(x.get("ts_code") or "").upper() == cu]
        if tag:
            items = [x for x in items if tag in (x.get("mistake_tags") or [])]
        items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return items

    def update_mistake(self, mistake_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        """更新错题本条目（重考次数、最佳重考收益、备注、标签等）。"""
        if not isinstance(patch, dict):
            raise ValueError("patch 必须是 dict")
        allowed = {
            "note", "mistake_tags", "retest_count", "best_retest_pnl_pct",
            "pnl_pct", "r_multiple", "name",
        }
        with self._tlock, exclusive_lock(self.mistake_book_path):
            doc = self._load_mistakes_unlocked()
            target = None
            for row in doc["items"]:
                if isinstance(row, dict) and row.get("id") == mistake_id:
                    for k, v in patch.items():
                        if k in allowed:
                            row[k] = copy.deepcopy(v)
                    target = copy.deepcopy(row)
                    break
            if target is None:
                return None
            doc["updated_at"] = now_str()
            atomic_write_json_file(self.mistake_book_path, doc, indent=2)
            return target

    def record_retest_result(self, mistake_id: str, pnl_pct: float) -> dict[str, Any] | None:
        """记录一次错题重考成绩，自动递增 retest_count 并刷新 best_retest_pnl_pct。"""
        val = round(float(pnl_pct), 2)
        with self._tlock, exclusive_lock(self.mistake_book_path):
            doc = self._load_mistakes_unlocked()
            target = None
            for row in doc["items"]:
                if isinstance(row, dict) and row.get("id") == mistake_id:
                    row["retest_count"] = int(row.get("retest_count") or 0) + 1
                    prev = row.get("best_retest_pnl_pct")
                    row["best_retest_pnl_pct"] = val if prev is None else max(float(prev), val)
                    target = copy.deepcopy(row)
                    break
            if target is None:
                return None
            doc["updated_at"] = now_str()
            atomic_write_json_file(self.mistake_book_path, doc, indent=2)
            return target
