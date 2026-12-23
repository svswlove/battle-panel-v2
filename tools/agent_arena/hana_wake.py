# -*- coding: utf-8 -*-
"""tools/agent_arena/hana_wake.py · 一席一专属看盘会话自动指纹锁定与原会话续聊唤醒引擎（零新建垃圾会话）。"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
from typing import Any
from urllib.parse import quote

import httpx

import contextlib
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_sh, now_str, read_jsonl_safe, redact_tokens
from tools.agent_arena.wake_heartbeat import sync_agent_streaming_heartbeat

from tools.agent_arena.bind_policy import (
    EMERGENCY_BLOCKED_HANA_AGENTS,
    check_session_collision,
    is_binding_eligible,
    record_wake_result as _record_wake_result,
)
from tools.agent_arena.prompt_router import build_companion_wake_prompt, resolve_companion_route
from tools.agent_arena.skill_sync import clear_skill_synced_notice, prepare_seat_skill_before_wake
from tools.agent_arena.wake_context_pack import (
    clear_in_flight, flight_key_for_seat, format_companion_stock_snapshot,
    is_session_in_flight, mark_cli_in_flight, mark_hana_in_flight,
)


def resolve_hana_home() -> Path:
    raw = str(os.environ.get("HANA_HOME") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".hanako").resolve()


def read_hana_server_info(hana_home: Path | None = None) -> dict[str, Any] | None:
    home = hana_home or resolve_hana_home()
    info_path = home / "server-info.json"
    if not info_path.is_file():
        return None
    try:
        doc = json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    port = doc.get("port")
    token = str(doc.get("token") or "").strip()
    if not isinstance(port, int) or port <= 0 or not token:
        return None
    return {"port": port, "token": token, "pid": doc.get("pid"), "base_url": f"http://127.0.0.1:{port}"}


def _read_file_tail(path_str: str, max_bytes: int = 98304) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.is_file():
        return ""
    try:
        size = p.stat().st_size
        with open(p, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _local_http_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    timeout = kwargs.pop("timeout", 8.0)
    with httpx.Client(trust_env=False, timeout=timeout) as cli: return cli.request(method, url, **kwargs)


def _local_http_get(url: str, **kwargs: Any) -> httpx.Response: return _local_http_request("GET", url, **kwargs)


def _list_hana_sessions(info: dict[str, Any], *, http_get: Any = None) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {info['token']}"}
    resp = (http_get or _local_http_get)(f"{info['base_url']}/api/sessions?namespace=all", headers=headers, timeout=8.0)
    if int(getattr(resp, "status_code", 0)) != 200:
        return []
    body = resp.json()
    raw = body if isinstance(body, list) else (body.get("sessions") if isinstance(body, dict) else [])
    rows = [
        s for s in (raw or [])
        if isinstance(s, dict)
        and not s.get("deletedAt")
        and str(s.get("agentId") or "").strip().lower() not in EMERGENCY_BLOCKED_HANA_AGENTS
        and s.get("sessionId")
    ]
    rows.sort(key=lambda s: str(s.get("modified") or s.get("updatedAt") or ""), reverse=True)
    return rows


def auto_bind_calling_session(
    agent_id: str,
    seat_name: str = "",
    *,
    bind_tag: str = "",
    caller_cwd: str = "",
    exclude_session_ids: set[str] | None = None,
    hana_home: Path | None = None,
    claude_home: Path | None = None,
    codex_home: Path | None = None,
    http_get: Any = None,
) -> dict[str, Any] | None:
    """仅凭精确 ARENA-BIND:<tag> 握手口令锁定专属看盘会话（默认拒绝模糊正文猜测，护住日常私聊）。"""
    _ = (agent_id, seat_name)
    if os.environ.get("PYTEST_CURRENT_TEST") and hana_home is None and claude_home is None and codex_home is None:
        return None
    btag = str(bind_tag or "").strip()
    exact_needle = f"ARENA-BIND:{btag}" if btag else ""
    if not exact_needle:
        return None
    excluded = {str(x).strip() for x in (exclude_session_ids or set()) if str(x).strip()}

    # 1. 优先扫描本机运行中的 HANA 会话列表（仅认精确握手口令，忽略竞技场自身唤醒消息）
    info = read_hana_server_info(hana_home)
    if info:
        try:
            sessions = _list_hana_sessions(info, http_get=http_get)
        except Exception:  # noqa: BLE001
            sessions = []

        tail_cands: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        per_agent_cnt: dict[str, int] = {}
        for idx, s in enumerate(sessions):
            sid = str(s.get("sessionId") or "")
            if not sid or sid in excluded:
                continue
            ag = str(s.get("agentId") or "")
            if idx < 25 or per_agent_cnt.get(ag, 0) < 3:
                if sid not in seen_ids:
                    seen_ids.add(sid)
                    tail_cands.append(s)
                    per_agent_cnt[ag] = per_agent_cnt.get(ag, 0) + 1

        for s in sessions:
            sid = str(s.get("sessionId") or "")
            if sid in excluded:
                continue
            if exact_needle in str(s.get("firstMessage") or ""):
                return _format_hana_bound(s)
        for s in tail_cands:
            if exact_needle in _read_file_tail(str(s.get("path") or ""), 65536):
                return _format_hana_bound(s)

    # 2. 扫描本机 Claude Code 会话记录（~/.claude/projects/**/*.jsonl）
    c_root = claude_home or (Path.home() / ".claude" / "projects")
    if c_root.is_dir():
        hit = _scan_cli_jsonl_sessions(c_root, exact_needle=exact_needle, excluded=excluded)
        if hit is not None:
            return {
                "host": "claude_code", "host_label": "Claude Code",
                "agent_id": "claude", "agent_name": "Claude Code",
                "session_id": hit.stem, "session_path": str(hit),
                "cwd": str(caller_cwd or hit.parent), "state": "BOUND",
                "binding_source": "bind_tag", "auto_wake_enabled": True,
                "bound_at": now_str(),
            }

    # 3. 扫描本机 Codex 会话记录（~/.codex/sessions/**/*.jsonl）
    x_root = codex_home or (Path.home() / ".codex" / "sessions")
    if x_root.is_dir():
        hit = _scan_cli_jsonl_sessions(x_root, exact_needle=exact_needle, excluded=excluded)
        if hit is not None:
            return {
                "host": "codex", "host_label": "Codex",
                "agent_id": "codex", "agent_name": "Codex",
                "session_id": hit.stem, "session_path": str(hit),
                "cwd": str(caller_cwd or os.getcwd()), "state": "BOUND",
                "binding_source": "bind_tag", "auto_wake_enabled": True,
                "bound_at": now_str(),
            }

    return None


def _format_hana_bound(s: dict[str, Any]) -> dict[str, Any]:
    haid = str(s.get("agentId") or "").strip()
    return {
        "host": "hana", "host_label": "HANA", "agent_id": haid, "agent_name": str(s.get("agentName") or haid).strip(),
        "session_id": str(s.get("sessionId") or "").strip(), "session_path": str(s.get("path") or "").strip(),
        "session_title": str(s.get("title") or "").strip()[:60], "cwd": str(s.get("cwd") or "").strip(),
        "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True, "bound_at": now_str(),
    }


def _scan_cli_jsonl_sessions(root: Path, *, exact_needle: str, excluded: set[str] | None = None) -> Path | None:
    if not exact_needle: return None
    excl = excluded or set()
    try: files = sorted(root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    except OSError: return None
    return next((fp for fp in files if fp.stem not in excl and exact_needle in _read_file_tail(str(fp))), None)


def _encode_ws_client_frame(payload_bytes: bytes, opcode: int = 0x1) -> bytes:
    mask_key = os.urandom(4)
    n = len(payload_bytes)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if n < 126: header.append(0x80 | n)
    elif n < 65536: header.append(0x80 | 126); header.extend(struct.pack("!H", n))
    else: header.append(0x80 | 127); header.extend(struct.pack("!Q", n))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload_bytes))
    return bytes(header) + masked


def _ws_send_local_prompt(port: int, path_with_query: str, message_obj: dict[str, Any], *, timeout_s: float = 4.0) -> None:
    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    raw_req = "\r\n".join([
        f"GET {path_with_query} HTTP/1.1", f"Host: 127.0.0.1:{port}",
        "Upgrade: websocket", "Connection: Upgrade",
        f"Sec-WebSocket-Key: {ws_key}", "Sec-WebSocket-Version: 13", "\r\n",
    ]).encode("ascii")
    payload = json.dumps(message_obj, ensure_ascii=False).encode("utf-8")

    with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout_s) as sock:
        sock.settimeout(timeout_s)
        sock.sendall(raw_req)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("HANA WebSocket 握手被提前关闭")
            buf += chunk
            if len(buf) > 32768:
                raise RuntimeError("HANA WebSocket 握手响应头超限")
        status_line = buf.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
        if " 101 " not in status_line:
            raise RuntimeError(f"HANA WebSocket 握手失败: {status_line}")

        sock.sendall(_encode_ws_client_frame(payload, opcode=0x1))
        sock.settimeout(0.6)
        with contextlib.suppress(socket.timeout): _ = sock.recv(4096)
        with contextlib.suppress(OSError): sock.sendall(_encode_ws_client_frame(b"", opcode=0x8))


def deliver_bound_session_wake(
    seat: dict[str, Any],
    wake_prompt: str,
    *,
    hana_home: Path | None = None,
    http_request: Any = None,
    ws_sender: Any = None,
) -> dict[str, Any]:
    """向该席位唯一绑定的专属看盘会话原地续聊追加盘中唤醒消息（绝不新建垃圾会话）。"""
    bound = seat.get("bound_session")
    if not isinstance(bound, dict) or not bound.get("session_id"):
        return {"transport": "bound_session", "delivered": False, "reason": "no_bound_session"}

    ok_bind, bind_reason = is_binding_eligible(seat, bound)
    if not ok_bind:
        return {"transport": "bound_session", "host": str(bound.get("host") or ""), "delivered": False, "reason": bind_reason}

    host = str(bound.get("host") or "").strip().lower()
    sid = str(bound.get("session_id") or "").strip()
    spath = str(bound.get("session_path") or "").strip()
    fkey = flight_key_for_seat(seat)

    if host == "hana":
        bound_ag = str(bound.get("agent_id") or "").strip().lower()
        if bound_ag in EMERGENCY_BLOCKED_HANA_AGENTS:
            return {"transport": "bound_session", "host": "hana", "delivered": False, "reason": f"blocked_hana_agent:{bound_ag}"}
        info = read_hana_server_info(hana_home)
        if not info:
            return {"transport": "bound_session", "host": "hana", "delivered": False, "reason": "hana_server_not_running"}
        req_fn = http_request or _local_http_request
        headers = {"Authorization": f"Bearer {info['token']}", "Content-Type": "application/json"}
        try:
            s_resp = req_fn("GET", f"{info['base_url']}/api/sessions?namespace=all", headers=headers, timeout=8.0)
            s_raw = s_resp.json() if int(getattr(s_resp, "status_code", 0)) == 200 else []
            s_list = s_raw if isinstance(s_raw, list) else (s_raw.get("sessions") if isinstance(s_raw, dict) else [])
            found = next((x for x in (s_list or []) if isinstance(x, dict) and str(x.get("sessionId") or "") == sid), None)
            if found is not None and str(found.get("agentId") or "").strip().lower() in EMERGENCY_BLOCKED_HANA_AGENTS:
                return {"transport": "bound_session", "host": "hana", "delivered": False, "reason": "blocked_hana_agent"}
            if found is None or found.get("deletedAt"):
                clear_in_flight(fkey)
                return {"transport": "bound_session", "host": "hana", "delivered": False, "session_lost": True, "reason": "bound_session_deleted"}
            if found.get("isStreaming") is True:
                return {"transport": "bound_session", "host": "hana", "delivered": False, "busy": True, "reason": "session_busy_streaming"}
            busy_cd, busy_rsn = is_session_in_flight(fkey)
            if busy_cd:
                return {"transport": "bound_session", "host": "hana", "delivered": False, "busy": True, "reason": busy_rsn}
            eff_path = str(found.get("path") or spath).strip()

            ws_path = f"/ws?token={quote(info['token'])}"
            try:
                t_resp = req_fn("POST", f"{info['base_url']}/api/ws-ticket", headers=headers, json={}, timeout=3.0)
                if int(getattr(t_resp, "status_code", 0)) == 200:
                    ticket = str((t_resp.json() or {}).get("ticket") or "").strip()
                    if ticket:
                        ws_path = f"/ws?wsTicket={quote(ticket)}"
            except Exception:  # noqa: BLE001
                pass

            (ws_sender or _ws_send_local_prompt)(
                int(info["port"]),
                ws_path,
                {"type": "prompt", "text": wake_prompt, "sessionId": sid, "sessionPath": eff_path},
            )
            mark_hana_in_flight(fkey)
            return {"transport": "bound_session", "host": "hana", "delivered": True, "session_id": sid, "session_path": eff_path, "agent_name": bound.get("agent_name") or ""}
        except Exception as exc:  # noqa: BLE001
            return {"transport": "bound_session", "host": "hana", "delivered": False, "reason": str(redact_tokens(str(exc)))[:160]}

    if host in ("claude_code", "codex"):
        if spath and not Path(spath).is_file():
            clear_in_flight(fkey)
            return {"transport": "bound_session", "host": host, "delivered": False, "session_lost": True, "reason": "bound_session_file_missing"}
        busy_cli, busy_rsn = is_session_in_flight(fkey)
        if busy_cli: return {"transport": "bound_session", "host": host, "delivered": False, "busy": True, "reason": busy_rsn}
        bin_name = "claude" if host == "claude_code" else "codex"
        exe = shutil.which(bin_name)
        if not exe: return {"transport": "bound_session", "host": host, "delivered": False, "reason": f"{bin_name}_cli_not_found"}
        argv = [exe, "--resume", sid, "-p", wake_prompt] if host == "claude_code" else [exe, "exec", "resume", sid, wake_prompt]
        cwd = str(bound.get("cwd") or "").strip() or None
        try:
            proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
            mark_cli_in_flight(fkey, proc)
            return {"transport": "bound_session", "host": host, "delivered": True, "session_id": sid, "session_path": spath, "pid": proc.pid}
        except Exception as exc:  # noqa: BLE001
            return {"transport": "bound_session", "host": host, "delivered": False, "reason": str(redact_tokens(str(exc)))[:160]}

    return {"transport": "bound_session", "delivered": False, "reason": f"unsupported_bound_host:{host}"}


def probe_bound_sessions_streaming(
    seats: list[dict[str, Any]],
    *,
    hana_home: Path | None = None,
    http_get: Any = None,
) -> dict[str, dict[str, Any]]:
    """探测已验证绑定本机 HANA 会话的实时 isStreaming 与存活状态（trust_env=False，默认拒绝未授权会话）。"""
    hana_seats: list[tuple[str, str]] = []
    for s in seats or []:
        if not isinstance(s, dict) or str(s.get("status") or "") == "PAUSED":
            continue
        aid = str(s.get("agent_id") or "").strip().lower()
        bs = s.get("bound_session") if isinstance(s.get("bound_session"), dict) else {}
        if not aid or str(bs.get("host") or "").strip().lower() != "hana":
            continue
        if not is_binding_eligible(s, bs)[0]:
            continue
        sid = str(bs.get("session_id") or "").strip()
        if sid and str(bs.get("state") or "BOUND").upper() != "LOST":
            hana_seats.append((aid, sid))
    if not hana_seats:
        return {}
    info = read_hana_server_info(hana_home)
    if not info:
        return {}
    try:
        headers = {"Authorization": f"Bearer {info['token']}"}
        resp = (http_get or _local_http_get)(f"{info['base_url']}/api/sessions?namespace=all", headers=headers, timeout=4.0)
        if int(getattr(resp, "status_code", 0)) != 200:
            return {}
        body = resp.json()
        raw = body if isinstance(body, list) else (body.get("sessions") if isinstance(body, dict) else [])
    except Exception:  # noqa: BLE001
        return {}

    by_sid: dict[str, dict[str, Any]] = {}
    for item in raw or []:
        if isinstance(item, dict) and item.get("sessionId"):
            by_sid[str(item["sessionId"])] = item

    out: dict[str, dict[str, Any]] = {}
    for aid, sid in hana_seats:
        hit = by_sid.get(sid)
        if hit is None or hit.get("deletedAt"): out[aid] = {"is_streaming": False, "session_lost": True, "session_id": sid}; continue
        if str(hit.get("agentId") or "").strip().lower() in EMERGENCY_BLOCKED_HANA_AGENTS: out[aid] = {"is_streaming": False, "blocked": True, "session_id": sid}; continue
        out[aid] = {"is_streaming": bool(hit.get("isStreaming")), "session_lost": False, "session_id": sid, "session_path": str(hit.get("path") or "").strip()}
    return out


def _fetch_companion_quote_line(panel: Any, ts_code: str, *, holdings_line: str = "") -> str:
    if panel is None or not ts_code:
        return ""
    with contextlib.suppress(Exception):
        if hasattr(panel, "get_stock_brief"):
            b = panel.get_stock_brief(ts_code, daily_limit=5, include_news=False)
            return format_companion_stock_snapshot(b, holdings_line=holdings_line)
    return ""


def _extract_nonzero_pos_items(pos_map: Any) -> list[str]:
    if not isinstance(pos_map, dict):
        return []
    out: list[str] = []
    for c, p in pos_map.items():
        if not isinstance(p, dict):
            continue
        qty = p.get("qty") if p.get("qty") is not None else p.get("volume")
        if int(float(qty or 0)) <= 0:
            continue
        nm = str(p.get("name") or "").strip()
        out.append(f"{c}{(' ' + nm) if nm and nm != c else ''}")
    return out


def _fetch_companion_holdings_line(storage: ArenaStorage, seat: dict[str, Any]) -> str:
    sim_uid = str(seat.get("sim_uid") or "").strip()
    seat_line = "本席位当前真实持仓: 空仓"
    if sim_uid:
        st_p = storage.base_dir.parent / "sim" / "universes" / sim_uid / "state.json"
        with contextlib.suppress(Exception):
            if st_p.is_file():
                st = json.loads(st_p.read_text(encoding="utf-8"))
                items = _extract_nonzero_pos_items(st.get("positions") if isinstance(st, dict) else None)
                if items:
                    seat_line = f"本席位当前真实持仓({len(items)}只): {', '.join(items[:4])}"
    owner_items: list[str] = []
    for rel in (("real_ledger", "ledger.json"), ("paper", "paper_account.json")):
        op = storage.base_dir.parent.joinpath(*rel)
        with contextlib.suppress(Exception):
            if op.is_file():
                odoc = json.loads(op.read_text(encoding="utf-8"))
                owner_items = _extract_nonzero_pos_items(odoc.get("positions") if isinstance(odoc, dict) else None)
                if owner_items:
                    break
    if owner_items:
        return f"{seat_line}；主人面板持仓({len(owner_items)}只): {', '.join(owner_items[:5])}"
    return seat_line


def _write_companion_status(storage: ArenaStorage, agent_id: str, doc: dict[str, Any]) -> None:
    st_path = storage.agent_dir(agent_id) / "companion_status.json"
    st_path.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in doc.items() if k != "exam_prompt"}
    with exclusive_lock(st_path):
        atomic_write_json(st_path, redact_tokens(clean))


def drain_companion_queue(
    storage: ArenaStorage, panel: Any = None, *, hana_home: Path | None = None,
    http_request: Any = None, ws_sender: Any = None, bound_deliver_fn: Any = None, now_dt: Any = None,
) -> dict[str, Any]:
    """1.5s 快节拍消费 companion_queue.jsonl，短持锁分离网络 I/O，免扣机动 AP 直推原绑定会话。"""
    q_path = storage.base_dir / "companion_queue.jsonl"
    if not q_path.is_file():
        return {"processed": 0, "delivered": [], "busy": [], "failed": []}

    with exclusive_lock(q_path):
        init_rows = read_jsonl_safe(q_path)
        pending = [(i, dict(r)) for i, r in enumerate(init_rows) if str(r.get("status") or "QUEUED").upper() in ("QUEUED", "BUSY_RETRY")]
    if not pending:
        return {"processed": 0, "delivered": [], "busy": [], "failed": []}

    cur_dt = now_dt or now_sh()
    now_s = cur_dt.strftime("%Y-%m-%d %H:%M:%S")
    delivered_ids, busy_ids, failed_ids = [], [], []
    streaming_updates: dict[str, dict[str, Any]] = {}
    updates_by_req, updates_by_idx = {}, {}
    deliver_fn = bound_deliver_fn or deliver_bound_session_wake
    seen_sids_in_tick: set[str] = set()
    for idx, item in pending:
        req_id = str(item.get("req_id") or "")
        aid = str(item.get("agent_id") or "").strip().lower()
        q_raw = str(item.get("queued_at") or "").strip()[:19]
        q_expired = False
        if q_raw and len(q_raw) >= 19:
            with contextlib.suppress(ValueError):
                q_dt = cur_dt.strptime(q_raw.replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=cur_dt.tzinfo)
                q_expired = (cur_dt - q_dt).total_seconds() > 180.0
        seat = storage.get_seat(aid) if aid else None
        if q_expired and isinstance(seat, dict):
            item.update({"status": "TIMEOUT", "reason": "queue_expired", "updated_at": now_s, "feedback": "请求在队列中已超过 3 分钟未送达，已自动过期避免迟到错答"})
            _write_companion_status(storage, aid, item)
            failed_ids.append(req_id)
        elif not isinstance(seat, dict):
            item.update({"status": "FAILED", "reason": "seat_not_found", "updated_at": now_s})
            failed_ids.append(req_id)
        elif str(seat.get("status") or "") == "PAUSED":
            item.update({"status": "FAILED", "reason": "seat_paused", "updated_at": now_s, "feedback": "席位处于休战省流状态，未投递"})
            _record_wake_result(storage, aid, "FAILED", "seat_paused", now_s)
            _write_companion_status(storage, aid, item)
            failed_ids.append(req_id)
        else:
            bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
            bs_sid = str(bs.get("session_id") or "").strip()
            is_camp_wake = str(item.get("prompt_kind") or "").strip().lower() == "campaign_wake"
            act_uid = str(seat.get("active_replay_uid") or "").strip()
            cdoc = (storage.load_replay_campaigns(aid).get("campaigns") or {}).get(act_uid) if (not is_camp_wake and act_uid) else None
            in_active_replay = bool(not is_camp_wake and act_uid and (not isinstance(cdoc, dict) or str(cdoc.get("status") or "ACTIVE").upper() == "ACTIVE"))
            ok_bind, bind_reason = is_binding_eligible(seat, bs)
            collision_other = check_session_collision(storage, aid, bs_sid) if ok_bind else None
            if not ok_bind:
                item.update({"status": "FAILED", "reason": bind_reason, "updated_at": now_s, "feedback": f"未投递（{bind_reason}）：请用 ARENA-BIND 握手绑定专属会话"})
                _record_wake_result(storage, aid, "DELIVER_REFUSED", bind_reason.upper(), now_s)
                _write_companion_status(storage, aid, item)
                failed_ids.append(req_id)
            elif collision_other:
                item.update({"status": "FAILED", "reason": f"session_collision:{collision_other}", "updated_at": now_s, "feedback": f"专属会话与席位 {collision_other} 冲突，已拦截防串台"})
                _record_wake_result(storage, aid, "COLLISION", f"COLLISION:{collision_other}", now_s)
                _write_companion_status(storage, aid, item)
                failed_ids.append(req_id)
            elif in_active_replay:
                item.update({"status": "FAILED", "reason": "active_replay_fence", "updated_at": now_s, "feedback": "席位正在模拟战役考场中，已拦截实盘陪看防泄题"})
                _write_companion_status(storage, aid, item)
                failed_ids.append(req_id)
            elif bs_sid in seen_sids_in_tick:
                item.update({"status": "BUSY_RETRY", "retry_count": int(item.get("retry_count") or 0) + 1, "updated_at": now_s, "feedback": "同一会话本轮已有消息在投递，排队避让…"})
                _write_companion_status(storage, aid, item)
                busy_ids.append(req_id)
            else:
                seen_sids_in_tick.add(bs_sid)
                item_code = str(item.get("ts_code") or "").strip()
                h_line = _fetch_companion_holdings_line(storage, seat)
                q_line = _fetch_companion_quote_line(panel, item_code, holdings_line=h_line) if item_code else ""
                route = resolve_companion_route(str(item.get("prompt_kind") or ""), has_exam_prompt=bool(item.get("exam_prompt")))
                item["prompt_route"] = route
                skill_note, _ = prepare_seat_skill_before_wake(storage, seat, trade_date=cur_dt.strftime("%Y%m%d"))
                prompt = build_companion_wake_prompt(seat, item, quote_line=q_line, holdings_line=h_line, now_dt=cur_dt)
                if skill_note: prompt = f"{skill_note}\n{prompt}"
                res = deliver_fn(seat, prompt, hana_home=hana_home, http_request=http_request, ws_sender=ws_sender) if deliver_fn is deliver_bound_session_wake else deliver_fn(seat, prompt)
                if res.get("delivered"):
                    if skill_note: clear_skill_synced_notice(storage, aid, cur_dt.strftime("%Y%m%d"))
                    item.update({
                        "status": "DELIVERED", "delivered_at": now_s, "updated_at": now_s,
                        "session_id": str(res.get("session_id") or bs_sid),
                        "session_path": str(res.get("session_path") or bs.get("session_path") or ""),
                        "feedback": "已送达原看盘会话，正在思考…",
                    })
                    _record_wake_result(storage, aid, "DELIVERED", "OK", now_s)
                    _write_companion_status(storage, aid, item)
                    streaming_updates[aid] = {"is_streaming": True, "session_id": item["session_id"]}
                    delivered_ids.append(req_id)
                elif res.get("busy"):
                    retries = int(item.get("retry_count") or 0) + 1
                    if retries > 40:
                        item.update({"status": "FAILED", "reason": "busy_timeout", "retry_count": retries, "updated_at": now_s, "feedback": "原会话长时间繁忙超时，请稍后再试"})
                        _record_wake_result(storage, aid, "FAILED", "BUSY_TIMEOUT", now_s)
                        failed_ids.append(req_id)
                    else:
                        item.update({"status": "BUSY_RETRY", "retry_count": retries, "updated_at": now_s, "feedback": "原看盘会话正在思考上一轮，排队等待投递…"})
                        busy_ids.append(req_id)
                    _write_companion_status(storage, aid, item)
                elif res.get("session_lost"):
                    item.update({"status": "LOST", "reason": str(res.get("reason") or "bound_session_deleted"), "updated_at": now_s, "feedback": "原看盘会话已失效，请点击小玩偶复制接续指令换新会话"})
                    storage.mutate_seat(aid, lambda s, _a=aid: s.get("bound_session", {}).__setitem__("state", "LOST") if isinstance(s.get("bound_session"), dict) else None)
                    _record_wake_result(storage, aid, "LOST", "BINDING_LOST", now_s)
                    _write_companion_status(storage, aid, item)
                    failed_ids.append(req_id)
                else:
                    reason = str(res.get("reason") or "deliver_failed")
                    item.update({"status": "FAILED", "reason": reason, "updated_at": now_s, "feedback": f"未送达原看盘会话（{reason}）"})
                    _record_wake_result(storage, aid, "DELIVER_REFUSED", reason.upper()[:48], now_s)
                    _write_companion_status(storage, aid, item)
                    failed_ids.append(req_id)
        if req_id:
            updates_by_req[req_id] = item
        else:
            updates_by_idx[idx] = item

    with exclusive_lock(q_path):
        fresh_rows = read_jsonl_safe(q_path)
        for i, r in enumerate(fresh_rows):
            rid = str(r.get("req_id") or "")
            if rid and rid in updates_by_req:
                fresh_rows[i] = updates_by_req[rid]
            elif not rid and i in updates_by_idx:
                fresh_rows[i] = updates_by_idx[i]
        active_rows = [r for r in fresh_rows if str(r.get("status") or "").upper() in ("QUEUED", "BUSY_RETRY")]
        done_rows = [{k: v for k, v in r.items() if k != "exam_prompt"} for r in fresh_rows if str(r.get("status") or "").upper() not in ("QUEUED", "BUSY_RETRY")][-40:]
        tmp = q_path.parent / f"{q_path.name}.{os.getpid()}.tmp"
        tmp.write_text("".join(json.dumps(redact_tokens(r), ensure_ascii=False) + "\n" for r in (done_rows + active_rows)), encoding="utf-8")
        os.replace(tmp, q_path)

    if streaming_updates:
        sync_agent_streaming_heartbeat(storage, streaming_updates, now_dt=cur_dt, force_write=True)
    return {"processed": len(pending), "delivered": delivered_ids, "delivered_agents": sorted(streaming_updates.keys()), "busy": busy_ids, "failed": failed_ids}
