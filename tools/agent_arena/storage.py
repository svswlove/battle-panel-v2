# -*- coding: utf-8 -*-
"""tools/agent_arena/storage.py · 多实例原生永生状态库（原子写盘 + 跨进程文件锁）。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

try:
    import msvcrt  # noqa: F401
except ImportError:
    msvcrt = None  # type: ignore[assignment]

try:
    import fcntl  # noqa: F401
except ImportError:
    fcntl = None  # type: ignore[assignment]

TZ_SH = _dt.timezone(_dt.timedelta(hours=8))
_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_TOKEN_RE = re.compile(r"arena_tok_[A-Za-z0-9_-]+")

VALID_STATUSES: tuple[str, ...] = ("PENDING_CHECKIN", "ONLINE", "SLEEPING", "PAUSED")
VALID_WAKE_TRANSPORTS: tuple[str, ...] = ("bound_session", "inbox_only", "webhook", "cli", "hana_exec")
VALID_EVENT_TYPES: tuple[str, ...] = (
    "CHECKIN",
    "RESUME",
    "WAKE_HIT",
    "TOOL_SCAN",
    "CANDIDATE_REJECT",
    "ORDER_SUBMIT",
    "ORDER_FILL",
    "ORDER_PASS",
    "COND_TRIGGER",
    "PLAN_BREACH",
    "COACH_STAMP",
    "COACH_NOTE",
    "LIFELINE_USED",
    "ONBOARD_GRADUATED",
    "SEAT_PAUSED",
    "SEAT_RESUMED",
    "COMPANION_ASK",
    "NIGHTLY_REVIEW",
    "WEEKLY_REVIEW",
)


def now_sh() -> _dt.datetime:
    return _dt.datetime.now(TZ_SH)


def now_str() -> str:
    return now_sh().strftime("%Y-%m-%d %H:%M:%S")


def today8() -> str:
    return now_sh().strftime("%Y%m%d")


def now_hms() -> str:
    return now_sh().strftime("%H:%M:%S")


def validate_agent_id(agent_id: str) -> str:
    clean = str(agent_id or "").strip().lower()
    if not _AGENT_ID_RE.fullmatch(clean):
        raise ValueError(
            f"非法 agent_id: {agent_id!r}（仅允许小写字母/数字/_/-，首位字母或数字，长度 1~32）"
        )
    return clean


def redact_tokens(obj: Any) -> Any:
    """递归脱敏任意结构中的明文 arena_tok_*。"""
    if isinstance(obj, str):
        return _TOKEN_RE.sub("arena_tok_<REDACTED>", obj)
    if isinstance(obj, dict):
        return {k: redact_tokens(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_tokens(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(redact_tokens(v) for v in obj)
    return obj


def estimate_tokens(obj: Any) -> int:
    """保守估算 JSON 载荷 token 数（中文按 ~1.5/字，ASCII 按 ~1/3.5 字符 + 结构余量）。"""
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff" or ord(ch) > 127)
    ascii_n = len(text) - cjk
    return int(cjk * 1.5 + ascii_n / 3.5 + 16)


def resolve_arena_dir(base_dir: Path | str | None = None) -> Path:
    """解析竞技场落盘根目录（默认对齐 app/core/paths.py::OUT_DIR / 'agent_arena'）。"""
    if base_dir is not None:
        return Path(base_dir).expanduser().resolve()
    if env := os.environ.get("ARENA_DATA_DIR", "").strip():
        return Path(env).expanduser().resolve()
    if out_env := os.environ.get("PANEL_V2_OUT_DIR", "").strip():
        return (Path(out_env).expanduser().resolve()) / "agent_arena"
    if data_env := os.environ.get("PANEL_V2_DATA_DIR", "").strip():
        return Path(data_env).expanduser().resolve() / "panel_v2" / "agent_arena"
    panel_v2_dir = Path(__file__).resolve().parents[2]
    ws_env = os.environ.get("PANEL_V2_WS", "").strip()
    ws = Path(ws_env).expanduser().resolve() if ws_env else (
        panel_v2_dir.parents[1] if len(panel_v2_dir.parents) >= 2 else panel_v2_dir.parent
    )
    return ws / "data" / "panel_v2" / "agent_arena"


@contextlib.contextmanager
def exclusive_lock(target: Path, timeout_s: float = 10.0, poll_s: float = 0.05):
    sentinel = str(target) + ".lock"
    os.makedirs(os.path.dirname(sentinel) or ".", exist_ok=True)
    fd = os.open(sentinel, os.O_CREAT | os.O_RDWR)
    acquired, deadline = False, time.monotonic() + max(timeout_s, 0.0)
    try:
        while True:
            try:
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"文件锁超时（>{timeout_s:.1f}s）：{sentinel}") from None
                time.sleep(poll_s)
        yield sentinel
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def atomic_write_json(path: Path, payload: Any, *, indent: int = 2) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        last_err: OSError | None = None
        for _ in range(6):
            try:
                os.replace(tmp, path)
                return
            except OSError as exc:
                last_err = exc
                time.sleep(0.05)
        if last_err is not None:
            raise last_err
    finally:
        if tmp.exists():
            with contextlib.suppress(OSError):
                os.remove(tmp)


def read_json_safe(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return copy.deepcopy(default)


def read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            with contextlib.suppress(ValueError):
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
    except OSError:
        return []
    return rows


def default_soul_capsule(agent_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "agent_id": agent_id,
        "updated_at": now_str(),
        "open_plans": [],
        "top_gems": [],
        "top_mistakes": [],
        "mood": {"state": "CALM", "diary": "刚踏入赛场，静待开盘观察。"},
    }


class ArenaStorage:
    """线程安全 + 跨进程锁定的 Agent Arena 持久化存储。"""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self.base_dir = resolve_arena_dir(base_dir)
        self._tlock = threading.RLock()

    @property
    def registry_path(self) -> Path:
        return self.base_dir / "registry.json"

    def is_arena_enabled(self) -> bool:
        doc = read_json_safe(self.registry_path, None)
        return bool(doc.get("arena_enabled", True)) if isinstance(doc, dict) else True

    def agent_dir(self, agent_id: str) -> Path:
        return self.base_dir / "agents" / validate_agent_id(agent_id)

    def seat_dir(self, agent_id: str) -> Path:
        return self.base_dir / "seats" / validate_agent_id(agent_id)

    def seat_profile_path(self, agent_id: str) -> Path:
        return self.seat_dir(agent_id) / "seat_profile.md"

    def seat_secret_path(self, agent_id: str) -> Path:
        return self.seat_dir(agent_id) / ".arena_secret.json"

    def wake_rules_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "wake_rules.json"

    def wake_inbox_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "wake_inbox.jsonl"

    def events_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "events.jsonl"

    def soul_capsule_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "soul_capsule.json"

    def coaching_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "coaching.jsonl"

    def replay_campaigns_path(self, agent_id: str) -> Path:
        return self.agent_dir(agent_id) / "replay_campaigns.json"

    def ensure_agent_layout(self, agent_id: str) -> Path:
        aid = validate_agent_id(agent_id)
        adir = self.agent_dir(aid)
        adir.mkdir(parents=True, exist_ok=True)
        self.seat_dir(aid).mkdir(parents=True, exist_ok=True)
        if not self.wake_rules_path(aid).is_file():
            atomic_write_json(self.wake_rules_path(aid), {"schema_version": 1, "updated_at": now_str(), "rules": []})
        if not self.soul_capsule_path(aid).is_file():
            atomic_write_json(self.soul_capsule_path(aid), default_soul_capsule(aid))
        for jp in (self.wake_inbox_path(aid), self.events_path(aid), self.coaching_path(aid)):
            if not jp.is_file():
                jp.touch()
        return adir

    def _auto_migrate_seat(self, seat: dict[str, Any]) -> dict[str, Any]:
        from tools.agent_arena.seat_paths import migrate_legacy_seat_files  # noqa: PLC0415

        def _persist(aid: str, updates: dict[str, Any]) -> None:
            with contextlib.suppress(KeyError):
                self.mutate_seat(aid, lambda s, u=updates: s.update(u))

        migrate_legacy_seat_files(self.base_dir, seat, persist_fn=_persist)
        return seat

    # ------------------------------------------------------------ registry.json

    def _load_registry_unlocked(self) -> dict[str, Any]:
        doc = read_json_safe(self.registry_path, None)
        if not isinstance(doc, dict):
            return {"schema_version": 1, "updated_at": now_str(), "agents": {}}
        doc.setdefault("schema_version", 1)
        if not isinstance(doc.get("agents"), dict):
            doc["agents"] = {}
        return doc

    def load_registry(self) -> dict[str, Any]:
        with self._tlock:
            return copy.deepcopy(self._load_registry_unlocked())

    def get_seat(self, agent_id: str) -> dict[str, Any] | None:
        aid = validate_agent_id(agent_id)
        reg = self.load_registry()
        seat = reg["agents"].get(aid)
        if not isinstance(seat, dict):
            return None
        return self._auto_migrate_seat(copy.deepcopy(seat))

    def list_seats(self) -> list[dict[str, Any]]:
        reg = self.load_registry()
        seats = [self._auto_migrate_seat(copy.deepcopy(v)) for v in reg["agents"].values() if isinstance(v, dict)]
        seats.sort(key=lambda s: str(s.get("created_at") or ""))
        return seats

    def save_seat(self, seat: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(str(seat.get("agent_id") or ""))
        clean = copy.deepcopy(seat)
        clean["agent_id"] = aid
        clean.pop("raw_token", None)
        clean.pop("token", None)
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            reg["agents"][aid] = clean
            reg["updated_at"] = now_str()
            atomic_write_json(self.registry_path, reg)
        return copy.deepcopy(clean)

    def mutate_seat(self, agent_id: str, mutator: Any) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            seat = reg["agents"].get(aid)
            if not isinstance(seat, dict):
                raise KeyError(f"席位不存在: {aid}")
            mutator(seat)
            seat.pop("raw_token", None)
            seat.pop("token", None)
            reg["updated_at"] = now_str()
            atomic_write_json(self.registry_path, reg)
            return copy.deepcopy(seat)

    def delete_seat(self, agent_id: str, *, purge_files: bool = True) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            seat = reg["agents"].pop(aid, None)
            if not isinstance(seat, dict):
                raise KeyError(f"席位不存在: {aid}")
            tomb = {
                "agent_id": aid,
                "name": seat.get("name"),
                "sim_uid": seat.get("sim_uid"),
                "deleted_at": now_str(),
            }
            hist = [x for x in (reg.get("deleted_history") or []) if isinstance(x, dict)][-49:]
            hist.append(tomb)
            reg["deleted_history"] = hist
            reg["updated_at"] = now_str()
            atomic_write_json(self.registry_path, reg)
        if purge_files:
            for d in (self.agent_dir(aid), self.seat_dir(aid)):
                if d.is_dir():
                    shutil.rmtree(d, ignore_errors=True)
        out = copy.deepcopy(seat)
        out.pop("token_hash", None)
        out.pop("raw_token", None)
        out.pop("token", None)
        return out

    # ------------------------------------------------------------ JSONL & JSON 状态文件

    def _append_jsonl(self, path: Path, row: dict[str, Any]) -> dict[str, Any]:
        safe_row = redact_tokens(row)
        line = json.dumps(safe_row, ensure_ascii=False)
        with self._tlock, exclusive_lock(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        return safe_row

    def append_event(
        self,
        *,
        agent_id: str,
        sim_uid: str,
        mode: str,
        session_epoch: int,
        event_type: str,
        payload: dict[str, Any] | None = None,
        trade_date: str = "",
        sim_time: str = "",
    ) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        et = str(event_type or "").strip().upper()
        if et not in VALID_EVENT_TYPES:
            raise ValueError(f"非法 event_type: {event_type!r}")
        row = {
            "ts": now_str(),
            "trade_date": trade_date or today8(),
            "sim_time": sim_time or now_hms(),
            "agent_id": aid,
            "sim_uid": str(sim_uid or ""),
            "mode": str(mode or "live_paper"),
            "session_epoch": int(session_epoch),
            "event_type": et,
            "payload": copy.deepcopy(payload or {}),
        }
        return self._append_jsonl(self.events_path(aid), row)

    def read_events(self, agent_id: str, *, limit: int | None = None, event_type: str | None = None) -> list[dict[str, Any]]:
        rows = read_jsonl_safe(self.events_path(agent_id))
        if event_type:
            et = event_type.strip().upper()
            rows = [r for r in rows if str(r.get("event_type") or "").upper() == et]
        return rows[-int(limit):] if (limit is not None and limit > 0) else rows

    def load_wake_rules(self, agent_id: str) -> dict[str, Any]:
        doc = read_json_safe(self.wake_rules_path(agent_id), None)
        if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
            return {"schema_version": 1, "updated_at": now_str(), "rules": []}
        return doc

    def save_wake_rules(self, agent_id: str, rules: list[dict[str, Any]]) -> dict[str, Any]:
        path = self.wake_rules_path(agent_id)
        doc = {"schema_version": 1, "updated_at": now_str(), "rules": redact_tokens(copy.deepcopy(rules))}
        with self._tlock, exclusive_lock(path):
            atomic_write_json(path, doc)
        return copy.deepcopy(doc)

    def append_wake_inbox(self, agent_id: str, item: dict[str, Any]) -> dict[str, Any]:
        row = {"id": str(item.get("id") or f"wk_{int(time.time() * 1000)}"), "ts": now_str(), "read": False, **item}
        return self._append_jsonl(self.wake_inbox_path(agent_id), row)

    def _read_and_optionally_mark_read(
        self, path: Path, *, unread_only: bool = True, mark_read: bool = False, limit: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        with self._tlock, exclusive_lock(path):
            rows = read_jsonl_safe(path)
            unread_cnt = sum(1 for r in rows if not r.get("read"))
            selected = [r for r in rows if (not unread_only or not r.get("read"))]
            if limit > 0:
                selected = selected[-int(limit):]
            if mark_read and selected:
                sel_ids = {str(r.get("id") or "") for r in selected if r.get("id")}
                changed = False
                for r in rows:
                    if not r.get("read") and (not sel_ids or str(r.get("id") or "") in sel_ids):
                        r["read"] = True
                        r["read_at"] = now_str()
                        changed = True
                if changed:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
                    tmp.write_text(
                        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8",
                    )
                    os.replace(tmp, path)
                unread_cnt = sum(1 for r in rows if not r.get("read"))
            return copy.deepcopy(selected), unread_cnt

    def read_wake_inbox(self, agent_id: str, *, unread_only: bool = True, mark_read: bool = False, limit: int = 10) -> tuple[list[dict[str, Any]], int]:
        return self._read_and_optionally_mark_read(self.wake_inbox_path(agent_id), unread_only=unread_only, mark_read=mark_read, limit=limit)

    def append_coaching(self, agent_id: str, item: dict[str, Any]) -> dict[str, Any]:
        row = {"id": str(item.get("id") or f"ch_{int(time.time() * 1000)}"), "ts": now_str(), "read": False, **item}
        return self._append_jsonl(self.coaching_path(agent_id), row)

    def read_coaching(self, agent_id: str, *, unread_only: bool = True, mark_read: bool = False, limit: int = 20) -> tuple[list[dict[str, Any]], int]:
        return self._read_and_optionally_mark_read(self.coaching_path(agent_id), unread_only=unread_only, mark_read=mark_read, limit=limit)

    def pop_unread_replay_lifelines(self, agent_id: str, replay_uid: str) -> list[dict[str, Any]]:
        uid = str(replay_uid or "").strip()
        path = self.coaching_path(agent_id)
        if not uid or not path.is_file():
            return []
        with self._tlock, exclusive_lock(path):
            rows = read_jsonl_safe(path)
            hits: list[dict[str, Any]] = []
            for r in rows:
                if not r.get("read") and str(r.get("kind") or "") == "lifeline" and str(r.get("replay_uid") or "") == uid:
                    r["read"] = True
                    r["read_at"] = now_str()
                    hits.append(copy.deepcopy(r))
            if hits:
                tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
                tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
                os.replace(tmp, path)
            return hits

    def load_soul_capsule(self, agent_id: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        doc = read_json_safe(self.soul_capsule_path(aid), None)
        if not isinstance(doc, dict):
            return default_soul_capsule(aid)
        base = default_soul_capsule(aid)
        base.update(doc)
        return base

    def save_soul_capsule(self, agent_id: str, capsule: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        path = self.soul_capsule_path(aid)
        clean = redact_tokens(copy.deepcopy(capsule))
        clean["agent_id"] = aid
        clean["updated_at"] = now_str()
        with self._tlock, exclusive_lock(path):
            atomic_write_json(path, clean)
        return clean

    def load_replay_campaigns(self, agent_id: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        doc = read_json_safe(self.replay_campaigns_path(aid), None)
        if not isinstance(doc, dict) or not isinstance(doc.get("campaigns"), dict):
            return {"schema_version": 1, "agent_id": aid, "updated_at": now_str(), "campaigns": {}}
        return copy.deepcopy(doc)

    def save_replay_campaigns(self, agent_id: str, doc: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        path = self.replay_campaigns_path(aid)
        clean = redact_tokens(copy.deepcopy(doc))
        clean["schema_version"] = 1
        clean["agent_id"] = aid
        clean["updated_at"] = now_str()
        if not isinstance(clean.get("campaigns"), dict):
            clean["campaigns"] = {}
        with self._tlock, exclusive_lock(path):
            atomic_write_json(path, clean)
        return copy.deepcopy(clean)

    def get_replay_campaign(self, agent_id: str, replay_uid: str) -> dict[str, Any] | None:
        uid = str(replay_uid or "").strip()
        if not uid:
            return None
        doc = self.load_replay_campaigns(agent_id)
        rec = doc["campaigns"].get(uid)
        return copy.deepcopy(rec) if isinstance(rec, dict) else None

    def upsert_replay_campaign(self, agent_id: str, record: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        uid = str(record.get("replay_uid") or "").strip()
        if not uid:
            raise ValueError("campaign record 缺少 replay_uid")
        path = self.replay_campaigns_path(aid)
        with self._tlock, exclusive_lock(path):
            doc = self.load_replay_campaigns(aid)
            prev = doc["campaigns"].get(uid)
            merged = {**(prev if isinstance(prev, dict) else {}), **copy.deepcopy(record)}
            merged["replay_uid"] = uid
            merged["updated_at"] = now_str()
            merged["updated_ts"] = round(time.time(), 3)
            doc["campaigns"][uid] = redact_tokens(merged)
            doc["updated_at"] = now_str()
            atomic_write_json(path, doc)
            return copy.deepcopy(doc["campaigns"][uid])
