# -*- coding: utf-8 -*-
"""tools/agent_arena/skill_sync.py · Agent Arena Skill 自动热同步与版本指纹模块（Spec v1.2.1）。

职责：
1. 计算席位系统托管文件（SKILL.md / references/*.md / scripts/arena_client.py）的确定性 12 位哈希；
2. 网关启动与唤醒前原子热更新本机可达席位的技能包（绝对保护 seat_profile.md / .arena_secret.json / .gitignore）；
3. 失效 wake_state.json::loaded_routes_for_session 并投递一次性热更新通知；
4. 为远端/容器席位返回 X-Arena-Skill-Hash 响应头及 `arena_client.py sync` 兜底提示。
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from tools.agent_arena.sdk_templates import build_bootstrap_bundle
from tools.agent_arena.seat_paths import migrate_legacy_seat_files, seat_private_dir
from tools.agent_arena.storage import ArenaStorage, now_sh, now_str, read_json_safe
from tools.agent_arena.wake_context_pack import normalize_wake_state

SKILL_VERSION_FILENAME = ".skill_version.json"
PROTECTED_USER_FILES: frozenset[str] = frozenset({".arena_secret.json", "seat_profile.md", ".gitignore"})
_HASH_CACHE: dict[tuple[str, str, str], str] = {}


def _atomic_write_text(dest: Path, content: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(content, encoding="utf-8")
        for attempt in range(3):
            try:
                os.replace(tmp, dest)
                return
            except OSError:
                if attempt >= 2:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _check_dir_ownership(cand: Path, aid: str) -> str:
    """校验目录归属：返回 'ok' / 'mismatch' / 'unknown'。"""
    sec_path = cand / ".arena_secret.json"
    if sec_path.is_file():
        sec = read_json_safe(sec_path, None)
        if isinstance(sec, dict):
            sec_aid = str(sec.get("agent_id") or "").strip().lower()
            if sec_aid:
                return "ok" if sec_aid == aid else "mismatch"
            return "unknown"
    sk_path = cand / "SKILL.md"
    if sk_path.is_file():
        try:
            head = sk_path.read_text(encoding="utf-8", errors="replace")[:400]
            if f"name: agent-arena-{aid}" in head:
                return "ok"
        except OSError:
            pass
    return "unknown"


def validate_skill_dir(raw: Any, *, require_abs: bool = False) -> tuple[str, bool]:
    """校验 bootstrap 传入的 skill_dir / seat_dir：拒绝 `..`、危险 shell 字符与越界路径。"""
    val = str(raw or "").strip()
    if not val:
        return "", True
    if len(val) > 260 or "\x00" in val or any(ord(ch) < 32 for ch in val):
        return "", False
    if any(ch in val for ch in ("'", '"', "$", "`", ";")):
        return "", False
    norm = val.replace("\\", "/")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return "", False
    if norm in ("/", "~") or (len(norm) == 3 and norm[1:] == ":/"):
        return "", False
    if require_abs and not Path(norm).is_absolute():
        return "", False
    return val, True


def resolve_syncable_skill_dir(seat: dict[str, Any]) -> tuple[Path | None, str]:
    aid = str(seat.get("agent_id") or "").strip().lower()
    if not aid:
        return None, "skill_dir_not_found"
    raw_sd = str(seat.get("skill_dir") or "").strip()
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    bs_cwd = str(bs.get("cwd") or "").strip()

    candidates: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if any(part == ".." for part in p.parts):
            return
        try:
            if p.is_symlink():
                return
        except OSError:
            return
        key = str(p)
        if key not in seen:
            seen.add(key)
            candidates.append(p)

    if raw_sd and any(part == ".." for part in Path(raw_sd).parts):
        raw_sd = ""
    if raw_sd:
        p_sd = Path(raw_sd)
        if p_sd.is_absolute():
            _add(p_sd)
        elif bs_cwd:
            _add(Path(bs_cwd) / p_sd)
    if bs_cwd:
        _add(Path(bs_cwd) / f".agents/skills/agent-arena-{aid}")

    saw_mismatch = False
    for cand in candidates:
        try:
            if cand.is_symlink() or not cand.is_dir():
                continue
            resolved = cand.resolve()
        except OSError:
            continue
        if not resolved.is_dir() or resolved.is_symlink():
            continue
        if any((resolved / name).is_symlink() for name in ("SKILL.md", ".arena_secret.json", ".skill_version.json")):
            continue
        status = _check_dir_ownership(resolved, aid)
        if status == "ok":
            return resolved, ""
        if status == "mismatch":
            saw_mismatch = True

    if saw_mismatch:
        return None, "agent_id_mismatch"
    return None, "skill_dir_not_found"


def get_seat_skill_hash(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    aid = str(seat.get("agent_id") or "").strip().lower()
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    base = str(http_base or "http://127.0.0.1:8819").rstrip("/")
    key = (aid, name, sim_uid)
    if key in _HASH_CACHE:
        return _HASH_CACHE[key]
    bundle = build_bootstrap_bundle(seat, http_base=base, raw_token="")
    bh = str(bundle.get("skill_bundle_hash") or "")
    if bh:
        _HASH_CACHE[key] = bh
    return bh


def get_token_skill_hash(service: Any, token: str, *, http_base: str = "http://127.0.0.1:8819") -> str:
    try:
        seat = service.auth.authenticate(token)
        return get_seat_skill_hash(seat, http_base=http_base)
    except Exception:  # noqa: BLE001
        return ""


def sync_seat_skill_dir(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    http_base: str = "http://127.0.0.1:8819",
    trade_date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    aid = str(seat.get("agent_id") or "").strip().lower()
    if aid:
        migrate_legacy_seat_files(
            storage.base_dir,
            seat,
            persist_fn=lambda a, u: storage.mutate_seat(a, lambda s, upd=u: s.update(upd)),
        )
    target_dir, reason = resolve_syncable_skill_dir(seat)
    sdir = seat_private_dir(storage.base_dir, aid) if aid else None
    if target_dir is None:
        if sdir is not None and ((sdir / "seat_profile.md").is_file() or (sdir / ".arena_secret.json").is_file()):
            return {
                "ok": True,
                "agent_id": aid,
                "status": "up_to_date",
                "builtin_skill": True,
                "seat_dir": sdir.as_posix(),
                "bundle_hash": get_seat_skill_hash(seat, http_base=http_base),
                "updated_files": [],
            }
        return {
            "ok": False,
            "agent_id": aid,
            "status": "remote_or_missing",
            "bundle_hash": get_seat_skill_hash(seat, http_base=http_base),
            "reason": reason,
        }
    if sdir is not None and target_dir.resolve() == sdir.resolve():
        return {
            "ok": True,
            "agent_id": aid,
            "status": "up_to_date",
            "builtin_skill": True,
            "seat_dir": sdir.as_posix(),
            "bundle_hash": get_seat_skill_hash(seat, http_base=http_base),
            "updated_files": [],
        }

    eff_base = str(http_base or "http://127.0.0.1:8819").rstrip("/")
    sec_doc = read_json_safe(target_dir / ".arena_secret.json", None)
    if isinstance(sec_doc, dict) and str(sec_doc.get("base_url") or "").strip():
        eff_base = str(sec_doc["base_url"]).strip().rstrip("/")

    bundle = build_bootstrap_bundle(seat, http_base=eff_base, raw_token="")
    expected_hash = str(bundle.get("skill_bundle_hash") or "")
    files = list(bundle.get("files") or [])
    sys_rels = sorted(
        str(f.get("rel_path") or "")
        for f in files
        if f.get("overwrite", True) is True and str(f.get("rel_path") or "") not in PROTECTED_USER_FILES
    )

    ver_path = target_dir / SKILL_VERSION_FILENAME
    ver_doc = read_json_safe(ver_path, None)
    prev_hash = str(ver_doc.get("bundle_hash") or "") if isinstance(ver_doc, dict) else ""
    all_sys_exist = all((target_dir / rel).is_file() for rel in sys_rels if rel)

    if not force and prev_hash == expected_hash and all_sys_exist:
        if seat.get("skill_bundle_hash") != expected_hash or seat.get("skill_dir") != str(target_dir):
            storage.mutate_seat(
                aid,
                lambda s, h=expected_hash, d=str(target_dir): (
                    s.__setitem__("skill_bundle_hash", h),
                    s.__setitem__("skill_dir", d),
                ),
            )
        return {
            "ok": True,
            "agent_id": aid,
            "status": "up_to_date",
            "bundle_hash": expected_hash,
            "skill_dir": str(target_dir),
            "updated_files": [],
        }

    updated_files: list[str] = []
    failed_files: list[str] = []
    root_resolved = target_dir.resolve()
    for f in files:
        rel = str(f.get("rel_path") or "").replace("\\", "/").lstrip("/")
        if not rel or rel == ".arena_secret.json":
            continue
        dest = (root_resolved / rel).resolve()
        if not dest.is_relative_to(root_resolved):
            continue
        is_protected = (not f.get("overwrite", True)) or (rel in PROTECTED_USER_FILES)
        if is_protected and dest.exists():
            continue
        try:
            _atomic_write_text(dest, str(f.get("content") or ""))
        except OSError:
            failed_files.append(rel)
            continue
        updated_files.append(rel)

    if failed_files:
        return {
            "ok": False,
            "agent_id": aid,
            "status": "write_failed",
            "bundle_hash": expected_hash,
            "skill_dir": str(root_resolved),
            "updated_files": updated_files,
            "failed_files": failed_files,
            "reason": "atomic_write_failed",
        }

    now_s = now_str()
    _atomic_write_text(
        ver_path,
        json.dumps(
            {"agent_id": aid, "bundle_hash": expected_hash, "synced_at": now_s, "files": sys_rels},
            ensure_ascii=False,
        ),
    )
    storage.mutate_seat(
        aid,
        lambda s, h=expected_hash, ts=now_s, d=str(root_resolved): (
            s.__setitem__("skill_bundle_hash", h),
            s.__setitem__("skill_synced_at", ts),
            s.__setitem__("skill_dir", d),
        ),
    )
    td = trade_date or now_sh().strftime("%Y%m%d")

    def _invalidate(st: dict[str, Any], h: str = expected_hash) -> None:
        st["loaded_routes_for_session"] = {}
        st["skill_synced_notice"] = h

    from tools.agent_arena.nightly_review import update_wake_state_atomic  # noqa: PLC0415

    update_wake_state_atomic(storage, aid, td, _invalidate)
    return {
        "ok": True,
        "agent_id": aid,
        "status": "updated",
        "prev_hash": prev_hash,
        "bundle_hash": expected_hash,
        "skill_dir": str(root_resolved),
        "updated_files": updated_files,
    }


def sync_all_seats_skills(
    storage: ArenaStorage,
    *,
    http_base: str = "http://127.0.0.1:8819",
    agent_id: str = "",
    force: bool = False,
) -> dict[str, Any]:
    target_aid = str(agent_id or "").strip().lower()
    seats = storage.list_seats()
    if target_aid:
        seats = [s for s in seats if str(s.get("agent_id") or "").strip().lower() == target_aid]
    results: list[dict[str, Any]] = []
    counts = {"updated": 0, "up_to_date": 0, "skipped": 0}
    for s in seats:
        r = sync_seat_skill_dir(storage, s, http_base=http_base, force=force)
        results.append(r)
        st = r.get("status")
        if st == "updated":
            counts["updated"] += 1
        elif st == "up_to_date":
            counts["up_to_date"] += 1
        else:
            counts["skipped"] += 1
    return {"ok": True, **counts, "results": results}


def clear_skill_synced_notice(storage: ArenaStorage, agent_id: str, trade_date: str) -> None:
    try:
        from tools.agent_arena.nightly_review import update_wake_state_atomic  # noqa: PLC0415

        update_wake_state_atomic(storage, agent_id, trade_date, lambda st: st.__setitem__("skill_synced_notice", ""))
    except Exception:  # noqa: BLE001
        pass


def prepare_seat_skill_before_wake(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    trade_date: str | None = None,
    http_base: str = "http://127.0.0.1:8819",
) -> tuple[str, bool]:
    try:
        aid = str(seat.get("agent_id") or "").strip().lower()
        td = trade_date or now_sh().strftime("%Y%m%d")
        res = sync_seat_skill_dir(storage, seat, http_base=http_base, trade_date=td)
        wstate = normalize_wake_state(read_json_safe(storage.agent_dir(aid) / "wake_state.json", None), td)
        notice_hash = str(wstate.get("skill_synced_notice") or "").strip()
        if res.get("status") == "updated" or notice_hash:
            h = str(res.get("bundle_hash") or notice_hash)
            return f"[技能包已自动热更新(v{h})，本次请按需重读一次对应 references/*.md]", True
        recorded_hash = str(seat.get("skill_bundle_hash") or "").strip()
        expected_hash = str(res.get("bundle_hash") or "").strip()
        if res.get("status") == "remote_or_missing" and recorded_hash and expected_hash and recorded_hash != expected_hash:
            sk_dir = str(seat.get("skill_dir") or f".agents/skills/agent-arena-{aid}").strip()
            return f"[检测到技能包有新版本(v{expected_hash})，请执行 python \"{sk_dir}/scripts/arena_client.py\" sync 更新（保留 seat_profile.md）]", True
        return "", False
    except Exception:  # noqa: BLE001
        return "", False
