# -*- coding: utf-8 -*-
"""tools/agent_arena/companion_harvest.py · 主动唤起回程采摘引擎（<!-- CASK:req_id --> 精确锚定 + <pulse>/<think> 剥离 + 锁内防竞态落卡）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
from pathlib import Path
import re
from typing import Any

from tools.agent_arena.storage import (
    ArenaStorage,
    TZ_SH,
    atomic_write_json,
    exclusive_lock,
    now_sh,
    read_json_safe,
    redact_tokens,
)

CASK_ANCHOR_PREFIX = "<!-- CASK:"
_INTERNAL_TAG_RE = re.compile(
    r"<(?:pulse|think|thinking|reasoning|analysis)\b[^>]*>[\s\S]*?</(?:pulse|think|thinking|reasoning|analysis)>",
    re.IGNORECASE,
)
_UNCLOSED_INTERNAL_RE = re.compile(
    r"<(?:pulse|think|thinking|reasoning|analysis)\b[^>]*>[\s\S]*$",
    re.IGNORECASE,
)
_CASK_COMMENT_RE = re.compile(r"<!--\s*CASK:[A-Za-z0-9_:-]+\s*-->")
MAX_REPLY_CHARS = 1600
DEFAULT_ASK_TIMEOUT_S = 95.0
HARD_STREAMING_TIMEOUT_S = 240.0
LATE_REPLY_GRACE_S = 360.0


def _parse_sh_dt(ts_str: Any) -> _dt.datetime | None:
    raw = str(ts_str or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        with contextlib.suppress(ValueError):
            return _dt.datetime.strptime(raw[:19], fmt).replace(tzinfo=TZ_SH)
    return None


def _read_jsonl_tail_rows(path: Path, max_bytes: int = 196608) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                raw_bytes = f.read()
                nl = raw_bytes.find(b"\n")
                if nl >= 0:
                    raw_bytes = raw_bytes[nl + 1 :]
            else:
                raw_bytes = f.read()
        text = raw_bytes.decode("utf-8", errors="replace")
    except OSError:
        return []

    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or not s.startswith("{"):
            continue
        with contextlib.suppress(ValueError):
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def clean_assistant_reply_text(raw: str, *, max_chars: int = MAX_REPLY_CHARS) -> str:
    txt = str(raw or "").replace("\r\n", "\n")
    txt = _INTERNAL_TAG_RE.sub("", txt)
    txt = _UNCLOSED_INTERNAL_RE.sub("", txt)
    txt = _CASK_COMMENT_RE.sub("", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
    txt = str(redact_tokens(txt))
    if len(txt) > max_chars:
        txt = txt[: max_chars - 1].rstrip(" ，,;；:：\n") + "…"
    return txt


def _normalize_session_record(obj: dict[str, Any]) -> dict[str, Any] | None:
    """兼容 HANA / Claude Code / Codex 三种会话 JSONL 结构，提取 role、文本、是否含工具调用与结束原因。"""
    rec_type = str(obj.get("type") or "").strip().lower()
    if rec_type in ("compaction", "summary", "custom", "system", "event_msg", "session_meta", "turn_context"):
        return None

    if rec_type == "response_item" and isinstance(obj.get("payload"), dict):
        pl = obj["payload"]
        ptype = str(pl.get("type") or "").strip().lower()
        if ptype in ("function_call", "custom_tool_call", "local_shell_call"):
            return {"role": "assistant", "text": "", "has_tool_call": True, "stop_reason": "tool_use", "timestamp": str(obj.get("timestamp") or "")}
        if ptype in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
            return {"role": "tool", "text": "", "has_tool_call": False, "stop_reason": "", "timestamp": str(obj.get("timestamp") or "")}
        if ptype in ("reasoning",):
            return None
        msg = pl
    else:
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj

    role = str(msg.get("role") or rec_type or "").strip().lower()
    if role not in ("user", "assistant", "toolresult", "tool"):
        return None

    content = msg.get("content")
    texts: list[str] = []
    has_tool_call = False
    has_tool_result = role in ("toolresult", "tool")

    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for blk in content:
            if isinstance(blk, str):
                texts.append(blk)
            elif isinstance(blk, dict):
                btype = str(blk.get("type") or "").strip().lower()
                if btype in ("text", "input_text", "output_text"):
                    texts.append(str(blk.get("text") or ""))
                elif btype in ("toolcall", "tool_use", "function_call"):
                    has_tool_call = True
                elif btype in ("toolresult", "tool_result"):
                    has_tool_result = True

    stop_reason = str(msg.get("stopReason") or msg.get("stop_reason") or obj.get("stop_reason") or "").strip().lower()
    if stop_reason in ("tooluse", "tool_use", "function_call"):
        has_tool_call = True

    return {
        "role": "tool" if has_tool_result and role == "user" else role,
        "text": "\n".join(t for t in texts if t),
        "has_tool_call": has_tool_call,
        "stop_reason": stop_reason,
        "timestamp": str(obj.get("timestamp") or msg.get("timestamp") or ""),
    }


def extract_reply_from_session_jsonl(session_path: str | Path, req_id: str) -> dict[str, Any] | None:
    """在会话 JSONL 尾部精确定位 <!-- CASK:req_id --> 所属轮次的最终 Assistant 正式回复（大工具输出自动扩容窗口）。"""
    rid = str(req_id or "").strip()
    if not rid or not session_path:
        return None
    p = Path(str(session_path))
    if not p.is_file():
        return None
    needle = f"<!-- CASK:{rid} -->"
    try:
        fsize = p.stat().st_size
    except OSError:
        return None

    parsed: list[dict[str, Any]] = []
    anchor_idx = -1
    for win_bytes in (262144, 1572864):
        rows = _read_jsonl_tail_rows(p, max_bytes=win_bytes)
        parsed = [norm for r in rows if (norm := _normalize_session_record(r)) is not None]
        anchor_idx = -1
        for i in range(len(parsed) - 1, -1, -1):
            if parsed[i]["role"] == "user" and needle in parsed[i]["text"]:
                anchor_idx = i
                break
        if anchor_idx >= 0 or fsize <= win_bytes:
            break
    if anchor_idx < 0:
        return None

    turn_records: list[dict[str, Any]] = []
    for rec in parsed[anchor_idx + 1 :]:
        if rec["role"] == "user":
            break
        turn_records.append(rec)
    if not turn_records:
        return {"state": "IN_PROGRESS"}

    last_rec = turn_records[-1]
    if last_rec["role"] == "tool" or last_rec["has_tool_call"]:
        return {"state": "IN_PROGRESS"}
    if last_rec["role"] != "assistant":
        return {"state": "IN_PROGRESS"}
    if last_rec["stop_reason"] in ("error", "aborted", "cancelled"):
        err_txt = clean_assistant_reply_text(last_rec["text"])
        return {
            "state": "FAILED",
            "reply_text": err_txt or "后台会话本轮被中止或发生模型异常，请重试。",
        }

    cleaned = clean_assistant_reply_text(last_rec["text"])
    if not cleaned:
        return {"state": "IN_PROGRESS"}
    return {"state": "ANSWERED", "reply_text": cleaned, "raw_ts": last_rec["timestamp"]}


def _latest_seat_activity_dt(storage: ArenaStorage, agent_id: str, fallback_dt: _dt.datetime | None) -> _dt.datetime | None:
    best = fallback_dt
    for ev in storage.read_events(agent_id, limit=6):
        if str(ev.get("event_type") or "").upper() == "TOOL_SCAN":
            ev_dt = _parse_sh_dt(ev.get("ts"))
            if ev_dt is not None and (best is None or ev_dt > best):
                best = ev_dt
    return best


def harvest_pending_companion_replies(
    storage: ArenaStorage,
    stream_map: dict[str, dict[str, Any]] | None = None,
    *,
    now_dt: _dt.datetime | None = None,
    timeout_s: float = DEFAULT_ASK_TIMEOUT_S,
) -> dict[str, str]:
    """扫描已投递的主动陪看请求，一旦后台会话完成作答立即采摘正文写回 companion_status.json。"""
    cur_dt = now_dt or now_sh()
    now_s = cur_dt.strftime("%Y-%m-%d %H:%M:%S")
    smap = stream_map or {}
    outcomes: dict[str, str] = {}

    for seat in storage.list_seats():
        if not isinstance(seat, dict):
            continue
        aid = str(seat.get("agent_id") or "").strip().lower()
        if not aid:
            continue
        st_path = storage.agent_dir(aid) / "companion_status.json"
        doc = read_json_safe(st_path, None)
        if not isinstance(doc, dict):
            continue

        req_id = str(doc.get("req_id") or "").strip()
        pkind = str(doc.get("prompt_kind") or "").strip().lower()
        status = str(doc.get("status") or "").strip().upper()
        if not req_id.startswith("cask_") or pkind == "campaign_wake":
            continue
        if status not in ("DELIVERED", "TIMEOUT"):
            continue

        deliv_dt = _parse_sh_dt(doc.get("delivered_at") or doc.get("updated_at") or doc.get("queued_at"))
        age_since_deliv = (cur_dt - deliv_dt).total_seconds() if deliv_dt is not None else 0.0
        if status == "TIMEOUT" and age_since_deliv > LATE_REPLY_GRACE_S:
            continue

        ag_stream = smap.get(aid) if isinstance(smap.get(aid), dict) else {}
        is_stream_stuck = bool(ag_stream.get("is_streaming")) and age_since_deliv >= HARD_STREAMING_TIMEOUT_S
        if bool(ag_stream.get("is_streaming")) and not is_stream_stuck:
            continue

        bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
        sess_path = str(
            ag_stream.get("session_path")
            or doc.get("session_path")
            or bs.get("session_path")
            or ""
        ).strip()

        hit = extract_reply_from_session_jsonl(sess_path, req_id) if sess_path else None
        if hit and hit.get("state") in ("ANSWERED", "FAILED"):
            new_status = str(hit["state"])
            reply_txt = str(hit.get("reply_text") or "").strip()
            with exclusive_lock(st_path):
                cur_doc = read_json_safe(st_path, None)
                if not isinstance(cur_doc, dict) or str(cur_doc.get("req_id") or "") != req_id:
                    continue
                if str(cur_doc.get("status") or "").upper() not in ("DELIVERED", "TIMEOUT"):
                    continue
                cur_doc["status"] = new_status
                cur_doc["reply_text"] = reply_txt
                cur_doc["answered_at"] = now_s
                cur_doc["updated_at"] = now_s
                cur_doc["feedback"] = "伙伴已回复" if new_status == "ANSWERED" else reply_txt[:120]
                atomic_write_json(st_path, redact_tokens(cur_doc))
            outcomes[aid] = new_status
            continue

        if status == "DELIVERED":
            last_act = _latest_seat_activity_dt(storage, aid, deliv_dt)
            idle_s = (cur_dt - last_act).total_seconds() if last_act is not None else 0.0
            if is_stream_stuck or idle_s >= float(timeout_s):
                with exclusive_lock(st_path):
                    cur_doc = read_json_safe(st_path, None)
                    if not isinstance(cur_doc, dict) or str(cur_doc.get("req_id") or "") != req_id:
                        continue
                    if str(cur_doc.get("status") or "").upper() != "DELIVERED":
                        continue
                    cur_doc["status"] = "TIMEOUT"
                    cur_doc["updated_at"] = now_s
                    cur_doc["feedback"] = "等待后台会话回复超时（可能会话忙或工具阻塞），可点关闭后重试"
                    atomic_write_json(st_path, redact_tokens(cur_doc))
                outcomes[aid] = "TIMEOUT"

    return outcomes
