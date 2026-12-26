# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/store.py · 面板侧竞技场状态存储（零 import tools.*，经 contract 原子写盘）。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import append_jsonl_line, atomic_write_json_file, exclusive_lock
from app.shared.plugin_kit import load_sibling_module

_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_OB = load_sibling_module(__file__, __package__ or "", "agent_arena", "onboard_meta")
_LIFE = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_lifecycle")
_SKINS = load_sibling_module(__file__, __package__ or "", "agent_arena", "skin_packs")
_SEAT_PATHS = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_paths")

TZ_SH = _dt.timezone(_dt.timedelta(hours=8))
_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_TOKEN_RE = re.compile(r"arena_tok_[A-Za-z0-9_-]+")
VALID_STYLE_PROFILES: tuple[str, ...] = ("balanced", "short_term", "value")
VALID_WAKE_TRANSPORTS: tuple[str, ...] = ("inbox_only", "webhook", "cli", "hana_exec", "bound_session")
VALID_SEAT_SCOPES: tuple[str, ...] = ("full_trade", "readonly_companion")
VALID_LIFELINE_TYPES: tuple[str, ...] = ("block_hint", "clue_drop")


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
        raise ValueError(f"非法 agent_id: {agent_id!r}（仅允许小写字母/数字/_/-，首位字母或数字，长度 1~32）")
    return clean


def redact_tokens(obj: Any) -> Any:
    if isinstance(obj, str):
        return _TOKEN_RE.sub("arena_tok_<REDACTED>", obj)
    if isinstance(obj, dict):
        return {k: redact_tokens(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_tokens(v) for v in obj]
    return obj


def generate_token() -> str:
    return f"arena_tok_{secrets.token_urlsafe(24)}"


def hash_token(raw_token: str, *, salt_hex: str | None = None) -> str:
    if not raw_token or not isinstance(raw_token, str):
        raise ValueError("token 不能为空")
    salt = salt_hex or secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}:{raw_token}".encode("utf-8")).hexdigest()
    return f"sha256${salt}${digest}"


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    if not raw_token or not stored_hash:
        return False
    parts = str(stored_hash).split("$")
    if len(parts) != 3 or parts[0] != "sha256" or not parts[1] or not parts[2]:
        return False
    return hmac.compare_digest(hash_token(raw_token, salt_hex=parts[1]), stored_hash)


def read_json_safe(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return copy.deepcopy(default)


def read_jsonl_safe(path: Path, *, tail_bytes: int = 0) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        sz = path.stat().st_size if tail_bytes > 0 else 0
        if tail_bytes > 0 and sz > tail_bytes:
            with open(path, "rb") as f:
                f.seek(sz - tail_bytes)
                raw = f.read()
                nl = raw.find(b"\n")
                text = (raw[nl + 1 :] if nl >= 0 else raw).decode("utf-8", errors="replace")
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            if s := line.strip():
                with contextlib.suppress(ValueError):
                    if isinstance(obj := json.loads(s), dict):
                        rows.append(obj)
    except OSError:
        return []
    return rows


def default_soul_capsule(agent_id: str) -> dict[str, Any]:
    return {"schema_version": 1, "agent_id": agent_id, "updated_at": now_str(), "open_plans": [], "top_gems": [], "top_mistakes": [], "mood": {"state": "CALM", "diary": "刚踏入赛场，静待开盘观察。"}}


def render_invite_prompt(
    seat: dict[str, Any], raw_token: str, *, mcp_port: int = 8819,
    existing_seats: list[dict[str, Any]] | None = None, onboarding_mode: str = "", extra_skins: Any = None,
    base_dir: Path | str | None = None,
) -> str:
    return _OB.render_invite_prompt_v3(seat, raw_token, mcp_port=mcp_port, existing_seats=existing_seats, onboarding_mode=onboarding_mode, extra_skins=extra_skins, base_dir=base_dir)


def render_resume_prompt(seat: dict[str, Any], *, mcp_port: int = 8819, base_dir: Path | str | None = None) -> str:
    return _OB.render_resume_prompt_v3(seat, mcp_port=mcp_port, base_dir=base_dir)


def _public_seat(seat: dict[str, Any], *, slot_idx: int = 0) -> dict[str, Any]:
    out = {k: v for k, v in seat.items() if k not in ("token_hash", "raw_token", "token")}
    budget = int(seat.get("ap_daily_budget") or 8)
    used = int(seat.get("ap_used_today") or 0) if str(seat.get("ap_date") or "") == today8() else 0
    vis = _AV.resolve_seat_visuals(seat, slot_idx=slot_idx)
    out["has_token"] = bool(seat.get("token_hash"))
    out["scope"] = str(seat.get("scope") or "full_trade").strip().lower() or "full_trade"
    out["ap"] = {"daily_budget": budget, "used_today": used, "remaining": max(0, budget - used)}
    out.update(vis)
    out.update(_OB.resolve_seat_onboarding(seat))
    return out


class ArenaPluginStore:
    """线程安全 + 跨进程文件锁的面板侧 Agent Arena 状态读写器。"""

    def __init__(self, base_dir: Path | str | None = None, *, ctx: Any = None, mcp_port: int = 8819) -> None:
        if base_dir is not None:
            self.base_dir = Path(base_dir).expanduser().resolve()
        elif ctx is not None and getattr(ctx, "data_dir", None) is not None:
            self.base_dir = Path(ctx.data_dir).resolve()
        else:
            self.base_dir = _paths.plugin_out_dir("agent_arena").resolve()
        self.mcp_port = int(mcp_port or 8819)
        self._tlock = threading.RLock()

    validate_id = staticmethod(validate_agent_id)
    now_ts = staticmethod(now_str)
    read_json_fn = staticmethod(read_json_safe)

    @property
    def registry_path(self) -> Path: return self.base_dir / "registry.json"
    def agent_dir(self, agent_id: str) -> Path: return self.base_dir / "agents" / validate_agent_id(agent_id)
    def seat_dir(self, agent_id: str) -> Path: return self.base_dir / "seats" / validate_agent_id(agent_id)
    def wake_rules_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "wake_rules.json"
    def wake_inbox_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "wake_inbox.jsonl"
    def events_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "events.jsonl"
    def soul_capsule_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "soul_capsule.json"
    def coaching_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "coaching.jsonl"
    def replay_campaigns_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "replay_campaigns.json"

    def _load_registry_unlocked(self) -> dict[str, Any]:
        doc = read_json_safe(self.registry_path, None)
        if not isinstance(doc, dict): return {"schema_version": 1, "updated_at": now_str(), "agents": {}}
        doc.setdefault("schema_version", 1)
        if not isinstance(doc.get("agents"), dict): doc["agents"] = {}
        return doc

    def list_seats(self) -> list[dict[str, Any]]:
        with self._tlock:
            reg = self._load_registry_unlocked()
            raw_list = [copy.deepcopy(v) for v in reg["agents"].values() if isinstance(v, dict)]
        pending_updates: dict[str, dict[str, Any]] = {}
        for s in raw_list:
            _SEAT_PATHS.migrate_legacy_seat_files(self.base_dir, s, persist_fn=lambda a, u: pending_updates.__setitem__(a, u))
        if pending_updates:
            with self._tlock, exclusive_lock(self.registry_path):
                reg = self._load_registry_unlocked()
                for aid, upd in pending_updates.items():
                    if isinstance(reg["agents"].get(aid), dict): reg["agents"][aid].update(upd)
                reg["updated_at"] = now_str()
                atomic_write_json_file(self.registry_path, reg, indent=2)
        raw_list.sort(key=lambda s: str(s.get("created_at") or ""))
        return [_public_seat(v, slot_idx=i) for i, v in enumerate(raw_list)]

    def get_seat(self, agent_id: str) -> dict[str, Any] | None:
        aid = validate_agent_id(agent_id)
        return next((s for s in self.list_seats() if s["agent_id"] == aid), None)

    def create_seat(
        self, agent_id: str, name: str, *, style_profile: str = "balanced", ap_daily_budget: int = 8,
        wake_transport: str = "inbox_only", theme_color: str = "", avatar: Any = None, chibi_skin: str = "",
        onboarding_mode: str = "standard", scope: str = "full_trade", sim_base_dir: Path | None = None,
    ) -> tuple[dict[str, Any], str, str]:
        aid = validate_agent_id(agent_id)
        style = str(style_profile or "balanced").strip().lower()
        if style not in VALID_STYLE_PROFILES: raise ValueError(f"不支持的 style_profile: {style!r}")
        wt = str(wake_transport or "inbox_only").strip().lower()
        if wt not in VALID_WAKE_TRANSPORTS: raise ValueError(f"不支持的 wake_transport: {wt!r}")
        sc = str(scope or "full_trade").strip().lower()
        if sc not in VALID_SEAT_SCOPES: raise ValueError(f"不支持的 scope: {scope!r}")
        ob_mode = _OB.normalize_onboarding_mode(onboarding_mode)
        raw_token, ts = generate_token(), now_str()
        sdir = self.seat_dir(aid)
        if not (sdir / ".gitignore").exists(): atomic_write_json_file(sdir / ".gitignore", ".arena_secret.json\n__pycache__/\n*.pyc\n")
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            if aid in reg["agents"]: raise ValueError(f"席位已存在: {aid}")
            existing = sorted([v for v in reg["agents"].values() if isinstance(v, dict)], key=lambda x: str(x.get("created_at") or ""))
            extra_skins = _SKINS.list_skin_packs(self).get("skins") or []
            chosen_color, norm_av, norm_skin = _AV.resolve_new_seat_visuals(
                existing, exclude_agent_id=aid, theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin, extra_skins=extra_skins,
            )
            fresh_uid = _LIFE.allocate_fresh_sim_uid(aid, sim_base_dir=sim_base_dir)
            seat: dict[str, Any] = {
                "agent_id": aid, "name": str(name or aid).strip() or aid, "style_profile": style,
                "onboarding_mode": ob_mode, "scope": sc, "seat_dir": sdir.as_posix(),
                "theme_color": chosen_color, "chibi_skin": norm_skin, "avatar": norm_av, "sim_uid": fresh_uid,
                "token_hash": hash_token(raw_token), "session_epoch": 0, "status": "PENDING_CHECKIN",
                "ap_daily_budget": max(1, min(30, int(ap_daily_budget))), "ap_used_today": 0, "ap_date": today8(),
                "wake_transport": wt, "client_type": "",
                "capabilities": {"has_local_files": None, "has_local_python": None, "trading_experience": "unknown", "declared": False},
                "onboarding": {"mode": ob_mode, "status": "SKIPPED" if ob_mode == "autonomous" else "PENDING", "graduated": ob_mode == "autonomous", "completed_stages": [], "script_verified": False, "updated_at": ts},
                "dojo_uids": [], "active_replay_uid": None, "replay_uids": [], "created_at": ts, "last_seen_at": None,
            }
            reg["agents"][aid] = seat
            reg["updated_at"] = ts
            atomic_write_json_file(self.registry_path, reg, indent=2)
        if not self.wake_rules_path(aid).is_file(): atomic_write_json_file(self.wake_rules_path(aid), {"schema_version": 1, "updated_at": ts, "rules": []}, indent=2)
        if not self.soul_capsule_path(aid).is_file(): atomic_write_json_file(self.soul_capsule_path(aid), default_soul_capsule(aid), indent=2)
        all_seats = self.list_seats()
        pub = next((s for s in all_seats if s["agent_id"] == aid), _public_seat(seat, slot_idx=len(existing)))
        return pub, raw_token, render_invite_prompt(pub, raw_token, mcp_port=self.mcp_port, existing_seats=all_seats, extra_skins=extra_skins, base_dir=self.base_dir)

    def update_seat_profile(
        self,
        agent_id: str,
        *,
        theme_color: str | None = None,
        avatar: Any = None,
        chibi_skin: str | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            seat = reg["agents"].get(aid)
            if not isinstance(seat, dict):
                raise KeyError(f"席位不存在: {aid}")
            ordered = sorted([v for v in reg["agents"].values() if isinstance(v, dict)], key=lambda x: str(x.get("created_at") or ""))
            extra_skins = _SKINS.list_skin_packs(self).get("skins") or []
            _AV.apply_seat_profile_visuals(
                seat, ordered, exclude_agent_id=aid,
                theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin, extra_skins=extra_skins,
            )
            if name is not None and str(name).strip():
                seat["name"] = str(name).strip()[:48]
            reg["updated_at"] = now_str()
            atomic_write_json_file(self.registry_path, reg, indent=2)
        updated = self.get_seat(aid)
        assert updated is not None
        return updated

    def revoke_or_rotate_token(self, agent_id: str, *, rotate: bool = False) -> tuple[dict[str, Any], str | None, str | None]:
        aid = validate_agent_id(agent_id)
        new_tok = generate_token() if rotate else None
        new_hash = hash_token(new_tok) if new_tok else ""
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            seat = reg["agents"].get(aid)
            if not isinstance(seat, dict):
                raise KeyError(f"席位不存在: {aid}")
            seat["token_hash"] = new_hash
            seat["revoked_at"] = now_str()
            seat["status"] = "PENDING_CHECKIN" if rotate else "PAUSED"
            reg["updated_at"] = now_str()
            atomic_write_json_file(self.registry_path, reg, indent=2)
        all_seats = self.list_seats()
        pub = next((s for s in all_seats if s["agent_id"] == aid), _public_seat(seat))
        extra_skins = _SKINS.list_skin_packs(self).get("skins") or []
        prompt = render_invite_prompt(pub, new_tok, mcp_port=self.mcp_port, existing_seats=all_seats, extra_skins=extra_skins, base_dir=self.base_dir) if new_tok else None
        return pub, new_tok, prompt

    def load_wake_rules(self, agent_id: str) -> list[dict[str, Any]]:
        doc = read_json_safe(self.wake_rules_path(agent_id), None)
        return [r for r in (doc.get("rules") or []) if isinstance(r, dict)] if isinstance(doc, dict) else []

    def read_wake_inbox(self, agent_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        rows = read_jsonl_safe(self.wake_inbox_path(agent_id))
        return rows[-int(limit):] if limit > 0 else rows

    def ack_wake_inbox(self, agent_id: str, item_id: str) -> bool:
        aid = validate_agent_id(agent_id)
        path = self.wake_inbox_path(aid)
        if not path.is_file():
            return False
        changed = False
        with self._tlock, exclusive_lock(path):
            rows = read_jsonl_safe(path)
            for r in rows:
                if str(r.get("id") or "") == str(item_id) and not r.get("read"):
                    r["read"] = True
                    r["read_at"] = now_str()
                    changed = True
            if changed:
                text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
                atomic_write_json_file(path, text)
        return changed

    def _append_jsonl_locked(self, path: Path, row: dict[str, Any]) -> dict[str, Any]:
        safe = redact_tokens(row)
        line = json.dumps(safe, ensure_ascii=False)
        with self._tlock, exclusive_lock(path):
            append_jsonl_line(path, line)
        return safe

    def read_events(self, agent_id: str, *, limit: int = 120) -> list[dict[str, Any]]:
        tb = max(131072, int(limit) * 1536) if limit > 0 else 0
        rows = read_jsonl_safe(self.events_path(agent_id), tail_bytes=tb)
        return rows[-int(limit):] if limit > 0 else rows

    def append_event(
        self,
        seat: dict[str, Any],
        event_type: str,
        payload: dict[str, Any],
        *,
        mode: str = "live_paper",
        sim_uid: str = "",
        trade_date: str = "",
        sim_time: str = "",
    ) -> dict[str, Any]:
        aid = validate_agent_id(str(seat.get("agent_id") or ""))
        eff_td = str(trade_date or "").strip().replace("-", "") or today8()
        eff_tm = str(sim_time or "").strip() or now_hms()
        row = {
            "ts": now_str(),
            "trade_date": eff_td,
            "sim_time": eff_tm,
            "agent_id": aid,
            "sim_uid": str(sim_uid or seat.get("sim_uid") or f"arena_{aid}"),
            "mode": str(mode or "live_paper"),
            "session_epoch": int(seat.get("session_epoch") or 0),
            "event_type": str(event_type).upper(),
            "payload": copy.deepcopy(payload or {}),
        }
        return self._append_jsonl_locked(self.events_path(aid), row)

    def load_soul_capsule(self, agent_id: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        base = default_soul_capsule(aid)
        doc = read_json_safe(self.soul_capsule_path(aid), None)
        if isinstance(doc, dict):
            base.update(doc)
        return base

    def save_soul_capsule(self, agent_id: str, capsule: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        path = self.soul_capsule_path(aid)
        clean = redact_tokens(copy.deepcopy(capsule))
        clean["agent_id"] = aid
        clean["updated_at"] = now_str()
        with self._tlock, exclusive_lock(path):
            atomic_write_json_file(path, clean, indent=2)
        return clean

    def read_coaching(self, agent_id: str, *, limit: int = 40) -> list[dict[str, Any]]:
        rows = read_jsonl_safe(self.coaching_path(agent_id))
        return rows[-int(limit):] if limit > 0 else rows

    def apply_coach_action(
        self,
        agent_id: str,
        *,
        action: str,
        text: str,
        ts_code: str = "",
        ref_event_ts: str = "",
        count: int = 1,
    ) -> dict[str, Any]:
        seat = self.get_seat(agent_id)
        if seat is None:
            raise KeyError(f"席位不存在: {agent_id}")
        act = str(action or "").strip().lower()
        clean_text = str(text or "").strip()
        if act not in ("gem", "mistake", "note"):
            raise ValueError(f"不支持的批改动作: {action!r}（可选 gem/mistake/note）")
        if len(clean_text) < 2:
            raise ValueError("批改/投喂内容至少 2 个字")
        clean_text = clean_text[:240]
        n = max(1, min(999, int(count or 1)))
        ts_clean = str(ts_code or "").strip().upper()
        ref_clean = str(ref_event_ts or "").strip()
        stamp_name = {"gem": "fish_gem", "mistake": "woodfish_mistake", "note": "feed_note"}[act]

        c_path = self.coaching_path(agent_id)
        rec: dict[str, Any]
        merged = False
        if act in ("gem", "mistake"):
            with self._tlock, exclusive_lock(c_path):
                rows = read_jsonl_safe(c_path)
                match_idx = -1
                for idx in range(len(rows) - 1, -1, -1):
                    row = rows[idx]
                    if row.get("read"):
                        break
                    if (
                        str(row.get("kind") or "") == act
                        and str(row.get("note") or "") == clean_text
                        and str(row.get("ref_event_ts") or "") == ref_clean
                    ):
                        match_idx = idx
                        break
                if match_idx >= 0:
                    target = rows.pop(match_idx)
                    target["count"] = int(target.get("count") or 1) + n
                    target["ts"] = now_str()
                    rows.append(target)
                    text_out = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
                    atomic_write_json_file(c_path, text_out)
                    rec = copy.deepcopy(target)
                    merged = True
        if not merged:
            rec = self._append_jsonl_locked(c_path, {
                "id": f"ch_{int(time.time() * 1000)}", "ts": now_str(), "read": False, "kind": act,
                "stamp": stamp_name, "ts_code": ts_clean, "ref_event_ts": ref_clean, "count": n, "note": clean_text,
            })

        capsule = self.load_soul_capsule(agent_id)
        if act == "gem":
            gems = [str(x) for x in (capsule.get("top_gems") or []) if str(x) != clean_text]
            capsule["top_gems"] = ([clean_text] + gems)[:5]
            capsule["fish_count"] = int(capsule.get("fish_count") or 0) + n
            capsule = self.save_soul_capsule(agent_id, capsule)
            self.append_event(seat, "COACH_STAMP", {"stamp": "fish_gem", "ts_code": ts_clean, "count": n, "note": clean_text})
        elif act == "mistake":
            mistakes = [str(x) for x in (capsule.get("top_mistakes") or []) if str(x) != clean_text]
            capsule["top_mistakes"] = ([clean_text] + mistakes)[:5]
            capsule["woodfish_count"] = int(capsule.get("woodfish_count") or 0) + n
            capsule = self.save_soul_capsule(agent_id, capsule)
            self.append_event(seat, "COACH_STAMP", {"stamp": "woodfish_mistake", "ts_code": ts_clean, "count": n, "note": clean_text})
        else:
            self.append_event(seat, "COACH_NOTE", {"ts_code": ts_clean, "note": clean_text})
        return {"ok": True, "item": rec, "soul_capsule": capsule}

    def lifeline_status(self, agent_id: str, *, replay_uid: str = "", trade_date: str = "") -> dict[str, Any]:
        ruid = str(replay_uid or "").strip()
        evs = self.read_events(agent_id, limit=240)
        if ruid:
            td = str(trade_date or "").strip().replace("-", "")
            used = [
                e for e in evs
                if e.get("event_type") == "LIFELINE_USED"
                and str(e.get("mode") or "") == "replay_campaign"
                and str(e.get("sim_uid") or "") == ruid
                and (not td or str(e.get("trade_date") or "").replace("-", "") == td)
            ]
        else:
            d8 = today8()
            used = [
                e for e in evs
                if e.get("event_type") == "LIFELINE_USED"
                and str(e.get("mode") or "live_paper") == "live_paper"
                and str(e.get("trade_date") or "") == d8
            ]
        return {"daily_limit": 1, "used_today": bool(used), "remaining": 0 if used else 1, "last_used": used[-1] if used else None}

    def use_lifeline(
        self,
        agent_id: str,
        *,
        lifeline_type: str,
        message: str,
        ts_code: str = "",
        replay_uid: str = "",
        trade_date: str = "",
        sim_time: str = "",
    ) -> dict[str, Any]:
        seat = self.get_seat(agent_id)
        if seat is None:
            raise KeyError(f"席位不存在: {agent_id}")
        ltype = str(lifeline_type or "").strip().lower()
        if ltype not in VALID_LIFELINE_TYPES:
            raise ValueError(f"不支持的锦囊类型: {lifeline_type!r}（可选 {VALID_LIFELINE_TYPES}）")
        msg = str(message or "").strip()[:240]
        if len(msg) < 2:
            raise ValueError("师父锦囊内容至少 2 个字")
        ruid = str(replay_uid or "").strip()
        is_replay_lf = bool(ruid)
        eff_td = (str(trade_date or "").strip().replace("-", "") or today8()) if is_replay_lf else today8()
        eff_tm = (str(sim_time or "").strip() or now_hms()) if is_replay_lf else now_hms()
        if self.lifeline_status(agent_id, replay_uid=ruid, trade_date=eff_td if is_replay_lf else "")["used_today"]:
            raise ValueError("当前模拟交易日 1 张师父锦囊已用完，推进至下一日后可再发" if is_replay_lf else "今日 1 张师父锦囊已用完，明日再战")
        ts_clean = str(ts_code or "").strip().upper()
        label = "拦单风控提示" if ltype == "block_hint" else "观察线索投喂"
        eff_mode = "replay_campaign" if is_replay_lf else "live_paper"
        coach_rec = self._append_jsonl_locked(self.coaching_path(agent_id), {
            "id": f"lf_{int(time.time() * 1000)}", "ts": now_str(), "read": False, "kind": "lifeline",
            "mode": eff_mode, "replay_uid": ruid, "trade_date": eff_td, "sim_time": eff_tm,
            "lifeline_type": ltype, "ts_code": ts_clean, "note": f"[{label}] {msg}",
        })
        if not is_replay_lf:
            self._append_jsonl_locked(self.wake_inbox_path(agent_id), {
                "id": f"wk_lf_{int(time.time() * 1000)}", "ts": now_str(), "read": False, "mode": "live_paper",
                "rule_id": f"lifeline_{ltype}", "rule_type": "lifeline", "ts_code": ts_clean,
                "summary": f"师父锦囊（{label}）：{msg}",
                "wake_prompt": f"[师父锦囊·{label}] 请优先调用 `get_coaching_feedback()` 查收主人锦囊：{msg}" + (f"（标的 {ts_clean}）" if ts_clean else ""),
            })
        ev = self.append_event(
            seat, "LIFELINE_USED",
            {"lifeline_type": ltype, "ts_code": ts_clean, "message": msg, **({"replay_uid": ruid} if is_replay_lf else {})},
            mode=eff_mode, sim_uid=ruid if is_replay_lf else "", trade_date=eff_td, sim_time=eff_tm,
        )
        return {"ok": True, "item": coach_rec, "event": ev, "lifeline": self.lifeline_status(agent_id, replay_uid=ruid, trade_date=eff_td if is_replay_lf else "")}

    def load_replay_campaigns(self, agent_id: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        doc = read_json_safe(self.replay_campaigns_path(aid), None)
        if not isinstance(doc, dict) or not isinstance(doc.get("campaigns"), dict):
            return {"schema_version": 1, "agent_id": aid, "updated_at": now_str(), "campaigns": {}}
        return copy.deepcopy(doc)

    def archive_replay_campaign(self, agent_id: str, replay_uid: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        uid = str(replay_uid or "").strip()
        if not uid:
            raise ValueError("缺少 replay_uid")
        c_path = self.replay_campaigns_path(aid)
        with self._tlock, exclusive_lock(c_path):
            doc = self.load_replay_campaigns(aid)
            rec = doc["campaigns"].get(uid) if isinstance(doc["campaigns"].get(uid), dict) else {"replay_uid": uid}
            rec = {**rec, "replay_uid": uid, "status": "ARCHIVED", "ended_at": rec.get("ended_at") or now_str(), "updated_at": now_str()}
            doc["campaigns"][uid] = rec
            doc["updated_at"] = now_str()
            atomic_write_json_file(c_path, doc, indent=2)
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            seat = reg["agents"].get(aid)
            if isinstance(seat, dict) and str(seat.get("active_replay_uid") or "") == uid:
                seat["active_replay_uid"] = None
                reg["updated_at"] = now_str()
                atomic_write_json_file(self.registry_path, reg, indent=2)
        return {"ok": True, "agent_id": aid, "replay_uid": uid, "status": "ARCHIVED"}

    def dispatch_campaign_notice(self, agent_id: str, summary: str, wake_prompt: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        return self._append_jsonl_locked(self.wake_inbox_path(aid), {
            "id": f"wk_camp_{int(time.time() * 1000)}",
            "ts": now_str(),
            "read": False,
            "rule_id": "campaign_exam_assign",
            "rule_type": "campaign_exam",
            "ts_code": "",
            "summary": str(summary or "主人已下发全景模拟战役开考指令")[:240],
            "wake_prompt": str(wake_prompt or ""),
        })
