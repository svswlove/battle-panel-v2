# -*- coding: utf-8 -*-
"""ops 插件二期扩展：5 秒轻量心跳脉动、白名单脱敏只读日志、7 天历史归并辅助（纯只读）。"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import paths


class LogAccessDenied(Exception):
    """越权、路径穿越或非法后缀（映射 HTTP 403）。"""


class LogNotFound(Exception):
    """未知 node_id 或日志文件缺失（映射 HTTP 404）。"""


ALLOWED_LOG_SUFFIXES = frozenset({".log", ".txt", ".jsonl"})
LOG_TAIL_MAX_BYTES = 64 * 1024
LOG_LINES_MIN, LOG_LINES_MAX = 10, 120
PULSE_JSON_MAX_BYTES = 512 * 1024
AVAILABLE_FILES_LIMIT = 20

_HANA_NODE_RE = re.compile(r"^hana:(studio_job_\d+)$")
_UNSAFE_TOKEN_RE = re.compile(r"(\.\.|[/\\:\x00])")
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)(?!\*\*\*REDACTED\*\*\*)([A-Za-z0-9._\-+/=]{6,})")
_SECRET_KV_RE = re.compile(
    r"""(?i)(["']?\b(?:access_token|refresh_token|app_secret|appsecret|api_key|apikey|token|secret|password|passwd|pwd)\b["']?\s*[:=]\s*["']?)(?!\*\*\*REDACTED\*\*\*)([^"'\s,;}\]]{3,})"""
)
_ERR_RE = re.compile(r'(?i)(\b(?:error|exception|traceback|critical|fatal|failed)\b|"status"\s*:\s*"(?:error|failed)"|\bexit=[1-9]\d*|错误|失败|异常)')
_WARN_RE = re.compile(r"(?i)(\b(?:warn|warning|stale|timeout|retry|degraded)\b|警告|超时|陈旧|降级)")

_PULSE_FILE_SPECS: Tuple[Tuple[str, str, int, int], ...] = (
    ("daemon:tick_feed", "tick_feed_status", 15, 60),
    ("daemon:wake_eval", "wake_eval_status", 30, 90),
    ("daemon:alert_eval", "alert_eval_status", 30, 90),
    ("daemon:watchdog", "watchdog_state", 60, 180),
    ("daemon:dashboard_builder", "dashboard", 60, 180),
    ("daemon:alert_todo_builder", "alert_todo", 60, 180),
    ("hub:sector_amv", "amv_live", 60, 180),
    ("hub:portfolio", "dashboard", 60, 180),
    ("core:prewarm", "prewarm_state", 86400, 90000),
    ("hub:ops", "ops_status", 300, 1800),
)

_STATE_DAEMON_NODES = frozenset({
    "daemon:tick_feed", "daemon:watchdog", "daemon:dashboard_builder",
    "daemon:exit_executor", "daemon:wake_eval", "daemon:alert_eval", "daemon:daemon_guard",
})


def _fmt_ts(epoch_s: float) -> str:
    return datetime.fromtimestamp(epoch_s).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts_str(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and val > 1_000_000_000:
        return float(val)
    if not isinstance(val, str) or not (s := val.strip()):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).timestamp()
        except ValueError:
            continue
    return None


def _is_in_session(now: datetime, is_trading_day: bool) -> bool:
    if not is_trading_day:
        return False
    hm = (now.hour, now.minute)
    return ((9, 15) <= hm <= (11, 35)) or ((12, 55) <= hm <= (15, 5))


def _read_small_json(path: Path, max_bytes: int = PULSE_JSON_MAX_BYTES) -> Tuple[Optional[Dict[str, Any]], Optional[float]]:
    try:
        st = path.stat()
    except OSError:
        return None, None
    mtime = float(st.st_mtime)
    if st.st_size <= 0 or st.st_size > max_bytes:
        return None, mtime
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return (doc if isinstance(doc, dict) else None), mtime
    except (OSError, ValueError):
        return None, mtime


def _pulse_source_paths() -> Dict[str, Path]:
    return {
        "tick_feed_status": paths.STATE_DIR / "tick_feed_status.json",
        "wake_eval_status": paths.STATE_DIR / "wake_eval_status.json",
        "alert_eval_status": paths.STATE_DIR / "alert_eval_status.json",
        "watchdog_state": paths.STATE_DIR / "watchdog_state.json",
        "dashboard": paths.PANEL_DIR / "dashboard.json",
        "alert_todo": paths.PANEL_DIR / "alert_todo.json",
        "amv_live": paths.PANEL_DIR / "amv_live.json",
        "prewarm_state": paths.OUT_DIR / "prewarm_state.json",
        "ops_status": paths.READABLE_PANEL.get("ops") or (paths.PANEL_DIR / "ops_status.json"),
    }


def _extract_hint_and_ts(doc: Optional[Dict[str, Any]], mtime: float) -> Tuple[str, Optional[str]]:
    beat_ts, hint = _fmt_ts(mtime), None
    if isinstance(doc, dict):
        hint = next((v.strip() for k in ("status", "state", "phase") if isinstance(v := doc.get(k), str) and v.strip()), None)
        if hint is None and "ok" in doc:
            hint = "ok" if doc.get("ok") else "error"
        ts_val = next((v.strip()[:19] for k in ("last_heartbeat", "updated_at", "asof", "last_run_at")
                       if isinstance(v := doc.get(k), str) and v.strip()), None)
        if ts_val is None and isinstance(meta := doc.get("meta"), dict):
            ts_val = next((v.strip()[:19] for k in ("updated_at", "generated_at")
                           if isinstance(v := meta.get(k), str) and v.strip()), None)
        if ts_val:
            beat_ts = ts_val
    return beat_ts, hint


def build_pulse(ctx: Any, *, now_ts: Optional[float] = None) -> Dict[str, Any]:
    """<15ms 轻量脉动心跳：纯 stat + 小 JSON 只读。"""
    now_epoch = float(now_ts) if now_ts is not None else time.time()
    now_dt = datetime.fromtimestamp(now_epoch)
    try:
        tc = getattr(ctx, "trade_clock", None)
        is_trading_day = bool(tc.is_trading_day(now_dt.date())) if (tc and hasattr(tc, "is_trading_day")) else (now_dt.weekday() < 5)
    except Exception:  # noqa: BLE001
        is_trading_day = now_dt.weekday() < 5

    cache = {k: _read_small_json(p) for k, p in _pulse_source_paths().items()}
    beats: Dict[str, Dict[str, Any]] = {}
    for node_id, skey, cadence_s, fresh_max_s in _PULSE_FILE_SPECS:
        doc, mtime = cache.get(skey, (None, None))
        if mtime is None:
            beats[node_id] = {"age_s": None, "fresh": False, "beat_ts": None, "cadence_s": cadence_s, "status_hint": "missing"}
        else:
            age_s = round(max(0.0, now_epoch - mtime), 1)
            beat_ts, hint = _extract_hint_and_ts(doc, mtime)
            beats[node_id] = {"age_s": age_s, "fresh": age_s <= fresh_max_s, "beat_ts": beat_ts, "cadence_s": cadence_s, "status_hint": hint}

    try:
        raw_n = ctx.notify_status() if hasattr(ctx, "notify_status") else {}
        notify_st = raw_n if isinstance(raw_n, dict) else {}
    except Exception:  # noqa: BLE001
        notify_st = {}
    n_last_ok = notify_st.get("last_ok_ts")
    n_epoch = _parse_ts_str(n_last_ok)
    n_fails = int(notify_st.get("consecutive_fails") or 0)
    if n_fails > 0:
        n_hint, n_fresh = f"fail:{n_fails}", False
    elif notify_st.get("enabled") and notify_st.get("configured"):
        n_hint, n_fresh = "ready", True
    elif not notify_st.get("configured"):
        n_hint, n_fresh = "unconfigured", False
    else:
        n_hint, n_fresh = "disabled", True
    beats["core:notify"] = {
        "age_s": round(max(0.0, now_epoch - n_epoch), 1) if n_epoch is not None else None,
        "fresh": n_fresh, "beat_ts": str(n_last_ok)[:19] if n_last_ok else None, "cadence_s": 300, "status_hint": n_hint,
    }
    _, ops_mtime = cache.get("ops_status", (None, None))
    return {
        "ok": True, "ts": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "epoch_ms": int(now_epoch * 1000),
        "is_trading_day": is_trading_day, "in_session": _is_in_session(now_dt, is_trading_day),
        "ops_mtime": round(ops_mtime, 3) if ops_mtime is not None else None, "beats": beats,
    }


def _hana_home() -> Path:
    return Path(env).expanduser() if (env := os.environ.get("HANA_HOME")) else (Path.home() / ".hanako")


def _discover_hana_cron_runs_dirs() -> List[Path]:
    studios_dir = _hana_home() / "studios"
    if not studios_dir.is_dir():
        return []
    try:
        return [cr for c in sorted(studios_dir.iterdir(), key=lambda p: p.name) if (cr := c / "desk" / "cron-runs").is_dir()]
    except OSError:
        return []


def get_allowed_log_roots() -> List[Path]:
    return [
        paths.WS / "OH-Works" / "定时日志", paths.STATE_DIR / "logs", paths.OUT_DIR / "logs",
        paths.WS / "Hubagent" / "01" / "_tools" / "logs", paths.WS / "services" / "workbuddy-gw" / "panel" / "logs",
        *_discover_hana_cron_runs_dirs(),
    ]


def _is_path_in_allowed_roots(target: Path, roots: Sequence[Path]) -> bool:
    try:
        resolved = target.resolve()
    except OSError:
        return False
    if resolved.suffix.lower() not in ALLOWED_LOG_SUFFIXES:
        return False
    for root in roots:
        try:
            if resolved.is_relative_to(root.resolve()):
                return True
        except OSError:
            continue
    return False


def _glob_latest(directory: Path, pattern: str, limit: int = AVAILABLE_FILES_LIMIT) -> List[Path]:
    if not directory.is_dir():
        return []
    try:
        matches = [p for p in directory.glob(pattern) if p.is_file() and p.suffix.lower() in ALLOWED_LOG_SUFFIXES]
    except OSError:
        return []
    return sorted(matches, key=lambda p: p.name, reverse=True)[:limit]


def _existing_files(candidates: Sequence[Path]) -> List[Path]:
    seen, out = set(), []
    for p in candidates:
        if p.is_file() and p.suffix.lower() in ALLOWED_LOG_SUFFIXES and (k := p.name.lower()) not in seen:
            seen.add(k)
            out.append(p)
    return out[:AVAILABLE_FILES_LIMIT]


def _resolve_node_candidates(node_id: str) -> Optional[List[Path]]:
    sched, slogs, ologs = paths.WS / "OH-Works" / "定时日志", paths.STATE_DIR / "logs", paths.OUT_DIR / "logs"
    hlogs = paths.WS / "Hubagent" / "01" / "_tools" / "logs"
    wlogs = paths.WS / "services" / "workbuddy-gw" / "panel" / "logs"

    if m := _HANA_NODE_RE.match(node_id):
        fname = f"{m.group(1)}.jsonl"
        return _existing_files([cr / fname for cr in _discover_hana_cron_runs_dirs() if (cr / fname).is_file()])
    if node_id in _STATE_DAEMON_NODES:
        return _existing_files([slogs / f"{node_id[7:]}.log"])

    table: Dict[str, List[Path]] = {
        "task:OH_PostCloseChain": [sched / "postclose_chain.log", sched / "postclose_guard.log", *_glob_latest(sched, "pipeline_*.log", 10)],
        "task:OH_BoardWeekly": [sched / "board_weekly.log", sched / "board_metrics_daily.log"],
        "task:HanaTrack_Daily18_Resume": _glob_latest(sched, "daily_*.log", 15),
        "task:OH_GitSnapshot_Daily": [*_glob_latest(sched, "git_snapshot_*.log", 15), sched / "git_health.log", sched / "git_push.log"],
        "task:OH_LogRotate_Daily": _glob_latest(sched, "log_rotate_*.log", 15),
        "task:OH_WsLint_Daily": [sched / "ws_lint_daily.log"],
        "task:OH-TempCleanup-Weekly": [hlogs / "temp_cleanup.log", *_glob_latest(sched, "temp_cleanup_*.log", 10)],
        "task:PanelV2_DailyCheck": [ologs / "_scheduled.log", *_glob_latest(ologs, "_scheduled_fail_*.log", 15)],
        "task:PanelV2_KeepAlive": [ologs / "_keepalive.log", ologs / "_restart.log"],
        "task:wb2api-watchdog": [wlogs / "watchdog.log"],
        "daemon:panel-8810": [ologs / "server.out.log", ologs / "server.err.log", ologs / "_keepalive.log", ologs / ("sub" + "process.log")],
        "daemon:panel_tray": [ologs / "tray.log"],
        "daemon:wb2api": [wlogs / "run.out.log", wlogs / "run.err.log", wlogs / "watchdog.log"],
        "daemon:alert_todo_builder": [slogs / "alert_todo_builder.log", slogs / "alert_todo_builder.err.log"],
        "core:notify": [ologs / "notify.jsonl"],
    }
    return _existing_files(table[node_id]) if node_id in table else None


def has_log_for_node(node_id: str) -> bool:
    if not node_id or _UNSAFE_TOKEN_RE.search(node_id.replace(":", "", 1)):
        return False
    return bool(_resolve_node_candidates(node_id))


def redact_sensitive_text(text: str) -> Tuple[str, int]:
    out, c1 = _BEARER_RE.subn(r"\1***REDACTED***", text)
    out, c2 = _SECRET_KV_RE.subn(r"\1***REDACTED***", out)
    return out, c1 + c2


def _classify_line_level(text: str) -> str:
    return "error" if _ERR_RE.search(text) else ("warn" if _WARN_RE.search(text) else "info")


def _format_rel_path(target: Path) -> str:
    try:
        resolved = target.resolve()
        ws = paths.WS.resolve()
        if resolved.is_relative_to(ws):
            return resolved.relative_to(ws).as_posix()
        hana = _hana_home().resolve()
        if resolved.is_relative_to(hana):
            return "~/.hanako/" + resolved.relative_to(hana).as_posix()
    except OSError:
        pass
    return target.name


def read_node_log(node_id: str, *, lines: int = 40, file: Optional[str] = None) -> Dict[str, Any]:
    nid = str(node_id or "").strip()
    if not nid:
        raise LogNotFound("缺少 node_id")
    if "\x00" in nid or ".." in nid or "/" in nid or "\\" in nid or nid.count(":") > 1:
        raise LogAccessDenied("node_id 含非法路径字符")
    if nid.startswith("hana:") and not _HANA_NODE_RE.match(nid):
        raise LogAccessDenied(f"非法 Hana 班次标识：{nid}")

    req_file: Optional[str] = None
    if file is not None and str(file).strip():
        raw_file = str(file).strip()
        if _UNSAFE_TOKEN_RE.search(raw_file) or Path(raw_file).name != raw_file:
            raise LogAccessDenied("file 参数禁止包含路径或穿越字符")
        if Path(raw_file).suffix.lower() not in ALLOWED_LOG_SUFFIXES:
            raise LogAccessDenied(f"不允许读取该文件后缀：{Path(raw_file).suffix or '(无)'}")
        req_file = raw_file

    candidates = _resolve_node_candidates(nid)
    if candidates is None:
        raise LogNotFound(f"未配置该节点的只读日志：{nid}")
    if not candidates:
        raise LogNotFound(f"节点 {nid} 当前无可用日志文件")

    allowed_roots = get_allowed_log_roots()
    safe_candidates = [p for p in candidates if _is_path_in_allowed_roots(p, allowed_roots)]
    if not safe_candidates:
        raise LogAccessDenied(f"节点 {nid} 日志路径不在白名单目录内")

    if req_file is not None:
        target = next((c for c in safe_candidates if c.name == req_file), None)
        if target is None:
            raise LogAccessDenied(f"文件 {req_file} 不在节点 {nid} 允许的日志候选列表内")
    else:
        target = safe_candidates[0]
    if not _is_path_in_allowed_roots(target, allowed_roots):
        raise LogAccessDenied("目标日志越出允许的白名单目录")

    n_lines = max(LOG_LINES_MIN, min(int(lines), LOG_LINES_MAX))
    try:
        st = target.stat()
        size_bytes, updated_at = int(st.st_size), _fmt_ts(st.st_mtime)
        byte_truncated = size_bytes > LOG_TAIL_MAX_BYTES
        with open(target, "rb") as f:
            if byte_truncated:
                f.seek(size_bytes - LOG_TAIL_MAX_BYTES)
            raw = f.read()
    except FileNotFoundError:
        raise LogNotFound(f"日志文件不存在：{target.name}") from None
    except OSError as exc:
        raise LogNotFound(f"日志文件不可读：{exc}") from None

    decoded = None
    for enc in ("utf-8", "gbk"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    all_lines = (decoded if decoded is not None else raw.decode("utf-8", errors="replace")).splitlines()
    if byte_truncated and len(all_lines) > 1:
        all_lines = all_lines[1:]
    tail = all_lines[-n_lines:] if all_lines else []
    start_no = max(1, len(all_lines) - len(tail) + 1)

    redacted_total, rows = 0, []
    for idx, line_text in enumerate(tail):
        clean_text, r_cnt = redact_sensitive_text(line_text)
        redacted_total += r_cnt
        rows.append({"no": start_no + idx, "text": clean_text, "level": _classify_line_level(clean_text)})

    return {
        "ok": True, "node_id": nid, "file": target.name, "rel_path": _format_rel_path(target),
        "size_bytes": size_bytes, "updated_at": updated_at, "total_returned": len(rows),
        "truncated": byte_truncated or (len(all_lines) > n_lines), "redacted_count": redacted_total,
        "available_files": [p.name for p in safe_candidates], "lines": rows,
    }


_VALID_HIST_STATUSES = frozenset({"ok", "warn", "error", "idle", "none"})
_STATUS_SEVERITY = {"none": 0, "idle": 1, "ok": 2, "warn": 3, "error": 4}
_HIST_ALIASES = {"success": "ok", "running": "ok", "failed": "error", "fail": "error",
                 "down": "error", "degraded": "warn", "stale": "warn", "pending": "warn"}


def build_7d_dates(end_date_str: Optional[str] = None) -> List[str]:
    base: Optional[date] = None
    if end_date_str:
        s = str(end_date_str).strip()
        for fmt in ("%Y-%m-%d", "%Y%m%d"):
            try:
                base = datetime.strptime(s[:10], fmt).date()
                break
            except ValueError:
                continue
    base = base or date.today()
    return [(base - timedelta(days=o)).isoformat() for o in range(6, -1, -1)]


def _norm_hist_status(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    return s if s in _VALID_HIST_STATUSES else _HIST_ALIASES.get(s, "none")


def extract_history_7d(hist_doc: Any, end_date_str: Optional[str] = None) -> Tuple[List[str], Dict[str, List[Dict[str, str]]]]:
    dates = build_7d_dates(end_date_str)
    if not isinstance(hist_doc, dict) or not hist_doc:
        return dates, {}
    src = hist_doc.get("summary_7d") if isinstance(hist_doc.get("summary_7d"), dict) and isinstance(hist_doc["summary_7d"].get("nodes"), dict) else (
        hist_doc if isinstance(hist_doc.get("nodes"), dict) else None
    )
    if src is not None:
        if isinstance(src.get("dates"), list) and len(src["dates"]) == 7:
            dates = [str(d) for d in src["dates"]]
        out: Dict[str, List[Dict[str, str]]] = {}
        for nid, entries in src["nodes"].items():
            if not isinstance(entries, list):
                continue
            by_d = {str(it["date"]).strip(): {"date": str(it["date"]).strip(), "status": _norm_hist_status(it.get("status")), "detail": str(it.get("detail") or "")}
                    for it in entries if isinstance(it, dict) and str(it.get("date") or "").strip()}
            out[str(nid)] = [by_d.get(d, {"date": d, "status": "none", "detail": ""}) for d in dates]
        return dates, out

    days_map = hist_doc.get("days") if isinstance(hist_doc.get("days"), dict) else hist_doc.get("history")
    if not isinstance(days_map, dict):
        return dates, {}
    all_nids = sorted({str(k) for d in dates if isinstance(ent := days_map.get(d), dict) for k in ent})
    out = {}
    for nid in all_nids:
        out[nid] = [
            {"date": d, "status": _norm_hist_status(cell.get("status")), "detail": str(cell.get("detail") or "")}
            if isinstance(cell := (days_map.get(d) or {}).get(nid) if isinstance(days_map.get(d), dict) else None, dict)
            else {"date": d, "status": _norm_hist_status(cell) if isinstance(cell, str) else "none", "detail": ""}
            for d in dates
        ]
    return dates, out


def empty_history_7d(dates: Sequence[str]) -> List[Dict[str, str]]:
    return [{"date": str(d), "status": "none", "detail": ""} for d in dates]


def aggregate_history_7d(
    dates: Sequence[str], member_series: Sequence[List[Dict[str, str]]], *, member_labels: Optional[Sequence[str]] = None
) -> List[Dict[str, str]]:
    if not member_series:
        return empty_history_7d(dates)
    out: List[Dict[str, str]] = []
    for idx, d in enumerate(dates):
        best_status, best_sev, bad_notes, ok_cnt = "none", 0, [], 0
        for s_idx, series in enumerate(member_series):
            if idx >= len(series):
                continue
            item = series[idx]
            st = _norm_hist_status(item.get("status"))
            if (sev := _STATUS_SEVERITY.get(st, 0)) > best_sev:
                best_sev, best_status = sev, st
            if st == "ok":
                ok_cnt += 1
            elif st in ("error", "warn"):
                lbl = member_labels[s_idx] if (member_labels and s_idx < len(member_labels)) else str(item.get("detail") or st)
                if lbl and lbl not in bad_notes:
                    bad_notes.append(lbl)
        if best_status in ("error", "warn"):
            detail = ("异常：" + "、".join(bad_notes[:4])) if bad_notes else best_status
        elif best_status == "ok":
            detail = f"{ok_cnt} 项正常"
        else:
            detail = "休眠/空闲" if best_status == "idle" else ""
        out.append({"date": str(d), "status": best_status, "detail": detail})
    return out
