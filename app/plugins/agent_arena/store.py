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

TZ_SH = _dt.timezone(_dt.timedelta(hours=8))
_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_TOKEN_RE = re.compile(r"arena_tok_[A-Za-z0-9_-]+")
VALID_STYLE_PROFILES: tuple[str, ...] = ("balanced", "short_term", "value")
VALID_WAKE_TRANSPORTS: tuple[str, ...] = ("inbox_only", "webhook", "cli", "hana_exec")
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


def read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s:
                continue
            with contextlib.suppress(ValueError):
                obj = json.loads(s)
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


def render_invite_prompt(seat: dict[str, Any], raw_token: str, *, mcp_port: int = 8819) -> str:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    style = str(seat.get("style_profile") or "balanced")
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    ap = int(seat.get("ap_daily_budget") or 8)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`)",
        "",
        "你已被正式邀请加入本机 A 股模拟盘竞技场（独立隔离账本，零污染生产环境）。",
        "",
        "## 1. 席位绑定信息（请立即写入你自己的长期记忆 / 笔记中，切勿丢失）",
        f"- **agent_id**: `{aid}`",
        f"- **显示名**: `{name}` ｜ **流派预设**: `{style}` ｜ **独立模拟宇宙**: `{sim_uid}`",
        f"- **每日精力预算 AP**: `{ap}`（盘中哨兵唤醒扣 1 AP，用完自动静默，靠条件单护盘）",
        f"- **本机 Token（仅限 127.0.0.1）**: `{raw_token}`",
        "",
        "## 2. 接入方式（二选一）",
        f"- **原生 MCP（Streamable HTTP）**: URL `{http_base}/mcp`，Header `Authorization: Bearer {raw_token}`",
        f"- **非原生 MCP 回退（本机 HTTP）**: `POST {http_base}/arena/call/<tool_name>`，`Authorization: Bearer {raw_token}`，JSON Body 传工具参数",
        f"- **本机 CLI 回退**: `python -m tools.agent_arena call <tool_name> --token {raw_token} --args '{{...}}'`",
        "",
        "## 3. 赛场四条白盒铁律",
        "1. **查后再言、零幻觉**：网关自动录制 `tool_call_trace` 并做论据指纹校验，未查 F10/快讯却大谈 ROE/PE/公告会被标 `HALLUCINATED_REASON`。",
        "2. **白盒交易**：`place_order` 必填 `thesis`、`stop_loss_1r`、`horizon`、`session_epoch`；买单必填至少 1 只同期淘汰股 `rejected_candidates` 及理由；不买也请调 `record_pass` 记录空仓纪律。",
        "3. **防精分单活锁**：所有写操作必须携带最新 `session_epoch`；若开新会话或上下文压缩后，请先调 `arena_resume()` 接管（旧窗口写操作会被 `409 session_superseded` 礼貌拒单）。",
        "4. **快慢双轨与 T+1**：止损/移动止盈交给 `manage_cond_order`（0-Token 毫秒级快反射）；盘中盯盘用 `set_wake_rules` 设哨兵，严禁高频轮询；尊重 A 股 T+1 锁仓规则。",
        "",
        "## 4. 现在第一步",
        "请立刻调用 `arena_checkin(client_type=\"你的客户端名称\")` 完成报到亮灯，然后汇报你的 `session_epoch` 与 `sim_uid`！",
    ])


def render_resume_prompt(seat: dict[str, Any], *, mcp_port: int = 8819) -> str:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    return "\n".join([
        f"# Agent Arena 灵魂续命提示词 · {name} (`{aid}`)",
        "",
        "这是一个干净的新会话（或上下文压缩后的恢复会话）。你的宠物灵魂与未闭合交易计划持久化在会话之外。",
        f"- **席位**: `{aid}` ｜ **模拟宇宙**: `{sim_uid}` ｜ **上一代次 epoch**: `{epoch}`",
        f"- **MCP 入口**: `{http_base}/mcp`（或本机回退 `POST {http_base}/arena/call/arena_resume`）",
        f"- **Token**: 使用你长期记忆中保存的本机 Token（若已遗忘请在面板点击「🔑 作废重发 Token」）。",
        "",
        "## 立刻执行",
        "1. 调用 `arena_resume()`：自动将 `session_epoch` 递增为下一代次（旧窗口写操作立即失效防精分），并领回 ≤ 1,500 tokens 的完整灵魂重装包。",
        "2. 结合你自身长期记忆中的复盘笔记，用 3 句话确认当前持仓、风控边界与下一步观察计划。",
    ])


def _public_seat(seat: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in seat.items() if k not in ("token_hash", "raw_token", "token")}
    budget = int(seat.get("ap_daily_budget") or 8)
    used = int(seat.get("ap_used_today") or 0) if str(seat.get("ap_date") or "") == today8() else 0
    out["has_token"] = bool(seat.get("token_hash"))
    out["ap"] = {"daily_budget": budget, "used_today": used, "remaining": max(0, budget - used)}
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

    @property
    def registry_path(self) -> Path: return self.base_dir / "registry.json"
    def agent_dir(self, agent_id: str) -> Path: return self.base_dir / "agents" / validate_agent_id(agent_id)
    def wake_rules_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "wake_rules.json"
    def wake_inbox_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "wake_inbox.jsonl"
    def events_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "events.jsonl"
    def soul_capsule_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "soul_capsule.json"
    def coaching_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "coaching.jsonl"
    def replay_campaigns_path(self, agent_id: str) -> Path: return self.agent_dir(agent_id) / "replay_campaigns.json"

    def _load_registry_unlocked(self) -> dict[str, Any]:
        doc = read_json_safe(self.registry_path, None)
        if not isinstance(doc, dict):
            return {"schema_version": 1, "updated_at": now_str(), "agents": {}}
        doc.setdefault("schema_version", 1)
        if not isinstance(doc.get("agents"), dict):
            doc["agents"] = {}
        return doc

    def list_seats(self) -> list[dict[str, Any]]:
        with self._tlock:
            reg = self._load_registry_unlocked()
            seats = [_public_seat(v) for v in reg["agents"].values() if isinstance(v, dict)]
        seats.sort(key=lambda s: str(s.get("created_at") or ""))
        return seats

    def get_seat(self, agent_id: str) -> dict[str, Any] | None:
        aid = validate_agent_id(agent_id)
        with self._tlock:
            seat = self._load_registry_unlocked()["agents"].get(aid)
        return _public_seat(seat) if isinstance(seat, dict) else None

    def create_seat(
        self,
        agent_id: str,
        name: str,
        *,
        style_profile: str = "balanced",
        ap_daily_budget: int = 8,
        wake_transport: str = "inbox_only",
    ) -> tuple[dict[str, Any], str, str]:
        aid = validate_agent_id(agent_id)
        style = str(style_profile or "balanced").strip().lower()
        if style not in VALID_STYLE_PROFILES:
            raise ValueError(f"不支持的 style_profile: {style!r}")
        wt = str(wake_transport or "inbox_only").strip().lower()
        if wt not in VALID_WAKE_TRANSPORTS:
            raise ValueError(f"不支持的 wake_transport: {wt!r}")
        raw_token = generate_token()
        ts = now_str()
        seat: dict[str, Any] = {
            "agent_id": aid,
            "name": str(name or aid).strip() or aid,
            "style_profile": style,
            "sim_uid": f"arena_{aid}",
            "token_hash": hash_token(raw_token),
            "session_epoch": 0,
            "status": "PENDING_CHECKIN",
            "ap_daily_budget": max(1, min(30, int(ap_daily_budget))),
            "ap_used_today": 0,
            "ap_date": today8(),
            "wake_transport": wt,
            "client_type": "",
            "dojo_uids": [],
            "active_replay_uid": None,
            "replay_uids": [],
            "created_at": ts,
            "last_seen_at": None,
        }
        with self._tlock, exclusive_lock(self.registry_path):
            reg = self._load_registry_unlocked()
            if aid in reg["agents"]:
                raise ValueError(f"席位已存在: {aid}")
            reg["agents"][aid] = seat
            reg["updated_at"] = ts
            atomic_write_json_file(self.registry_path, reg, indent=2)
        if not self.wake_rules_path(aid).is_file():
            atomic_write_json_file(self.wake_rules_path(aid), {"schema_version": 1, "updated_at": ts, "rules": []}, indent=2)
        if not self.soul_capsule_path(aid).is_file():
            atomic_write_json_file(self.soul_capsule_path(aid), default_soul_capsule(aid), indent=2)
        pub = _public_seat(seat)
        return pub, raw_token, render_invite_prompt(pub, raw_token, mcp_port=self.mcp_port)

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
            pub = _public_seat(seat)
        prompt = render_invite_prompt(pub, new_tok, mcp_port=self.mcp_port) if new_tok else None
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
        rows = read_jsonl_safe(self.events_path(agent_id))
        return rows[-int(limit):] if limit > 0 else rows

    def append_event(self, seat: dict[str, Any], event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        aid = validate_agent_id(str(seat.get("agent_id") or ""))
        row = {
            "ts": now_str(),
            "trade_date": today8(),
            "sim_time": now_hms(),
            "agent_id": aid,
            "sim_uid": str(seat.get("sim_uid") or f"arena_{aid}"),
            "mode": "live_paper",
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
                "id": f"ch_{int(time.time() * 1000)}",
                "ts": now_str(),
                "read": False,
                "kind": act,
                "stamp": stamp_name,
                "ts_code": ts_clean,
                "ref_event_ts": ref_clean,
                "count": n,
                "note": clean_text,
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

    def lifeline_status(self, agent_id: str) -> dict[str, Any]:
        d8 = today8()
        used = [e for e in self.read_events(agent_id, limit=200) if e.get("event_type") == "LIFELINE_USED" and str(e.get("trade_date") or "") == d8]
        return {"daily_limit": 1, "used_today": bool(used), "remaining": 0 if used else 1, "last_used": used[-1] if used else None}

    def use_lifeline(self, agent_id: str, *, lifeline_type: str, message: str, ts_code: str = "") -> dict[str, Any]:
        seat = self.get_seat(agent_id)
        if seat is None:
            raise KeyError(f"席位不存在: {agent_id}")
        ltype = str(lifeline_type or "").strip().lower()
        if ltype not in VALID_LIFELINE_TYPES:
            raise ValueError(f"不支持的锦囊类型: {lifeline_type!r}（可选 {VALID_LIFELINE_TYPES}）")
        msg = str(message or "").strip()[:240]
        if len(msg) < 2:
            raise ValueError("师父锦囊内容至少 2 个字")
        if self.lifeline_status(agent_id)["used_today"]:
            raise ValueError("今日 1 张师父锦囊已用完，明日再战")
        ts_clean = str(ts_code or "").strip().upper()
        label = "拦单风控提示" if ltype == "block_hint" else "观察线索投喂"
        coach_rec = self._append_jsonl_locked(self.coaching_path(agent_id), {
            "id": f"lf_{int(time.time() * 1000)}",
            "ts": now_str(),
            "read": False,
            "kind": "lifeline",
            "lifeline_type": ltype,
            "ts_code": ts_clean,
            "note": f"[{label}] {msg}",
        })
        self._append_jsonl_locked(self.wake_inbox_path(agent_id), {
            "id": f"wk_lf_{int(time.time() * 1000)}",
            "ts": now_str(),
            "read": False,
            "rule_id": f"lifeline_{ltype}",
            "rule_type": "lifeline",
            "ts_code": ts_clean,
            "summary": f"师父锦囊（{label}）：{msg}",
            "wake_prompt": f"[师父锦囊·{label}] 请优先调用 `get_coaching_feedback()` 查收主人锦囊：{msg}" + (f"（标的 {ts_clean}）" if ts_clean else ""),
        })
        ev = self.append_event(seat, "LIFELINE_USED", {"lifeline_type": ltype, "ts_code": ts_clean, "message": msg})
        return {"ok": True, "item": coach_rec, "event": ev, "lifeline": self.lifeline_status(agent_id)}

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
