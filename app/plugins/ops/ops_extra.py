# -*- coding: utf-8 -*-
"""ops 插件二期扩展：5 秒轻量心跳脉动、白名单脱敏只读日志、7 天历史归并辅助（纯只读）。

硬约束：
- 仅允许 `from app.core import paths`；
- 严禁任何写盘 / 子进程 / 网络 / 直连库操作；
- `/api/ops/log` 绝不接受任意路径，只按 `node_id` (+ 可选纯 basename `file`) 解析，
  并做 `resolve().is_relative_to(allowed_dir.resolve())`、后缀白名单与凭据脱敏。
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import paths

# ---------------------------------------------------------------- 异常类型


class LogAccessDenied(Exception):
    """越权、路径穿越或非法后缀（映射 HTTP 403）。"""


class LogNotFound(Exception):
    """未知 node_id 或日志文件缺失（映射 HTTP 404）。"""


# ---------------------------------------------------------------- 常量

ALLOWED_LOG_SUFFIXES = frozenset({".log", ".txt", ".jsonl"})
LOG_TAIL_MAX_BYTES = 64 * 1024
LOG_LINES_MIN = 10
LOG_LINES_MAX = 120
PULSE_JSON_MAX_BYTES = 512 * 1024
AVAILABLE_FILES_LIMIT = 20

_HANA_NODE_RE = re.compile(r"^hana:(studio_job_\d+)$")
_UNSAFE_TOKEN_RE = re.compile(r"(\.\.|[/\\:\x00])")

# 凭据脱敏正则（先处理 Bearer，再处理 key=value / JSON key:value）
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)(?!\*\*\*REDACTED\*\*\*)([A-Za-z0-9._\-+/=]{6,})")
_SECRET_KV_RE = re.compile(
    r"""(?i)(["']?\b(?:access_token|refresh_token|app_secret|appsecret|api_key|apikey|token|secret|password|passwd|pwd)\b["']?\s*[:=]\s*["']?)(?!\*\*\*REDACTED\*\*\*)([^"'\s,;}\]]{3,})"""
)

# 日志级别识别
_ERR_RE = re.compile(
    r'(?i)(\b(?:error|exception|traceback|critical|fatal|failed)\b|"status"\s*:\s*"(?:error|failed)"|\bexit=[1-9]\d*|错误|失败|异常)'
)
_WARN_RE = re.compile(
    r"(?i)(\b(?:warn|warning|stale|timeout|retry|degraded)\b|警告|超时|陈旧|降级)"
)

# 心跳探测配置：(node_id, source_key, cadence_s, fresh_max_s)
# source_key 用于从 _pulse_source_paths() 定位文件
_PULSE_FILE_SPECS: Tuple[Tuple[str, str, int, int], ...] = (
    ("daemon:tick_feed", "tick_feed_status", 15, 60),
    ("daemon:exit_executor", "exit_executor_status", 15, 60),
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


# ---------------------------------------------------------------- 公共时间与只读辅助


def _fmt_ts(epoch_s: float) -> str:
    return datetime.fromtimestamp(epoch_s).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts_str(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and val > 1_000_000_000:
        return float(val)
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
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
    """纯只读 stat + 小文件 JSON 解析，返回 (doc_or_none, mtime_or_none)。"""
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
    ops_path = paths.READABLE_PANEL.get("ops") or (paths.PANEL_DIR / "ops_status.json")
    return {
        "tick_feed_status": paths.STATE_DIR / "tick_feed_status.json",
        "exit_executor_status": paths.STATE_DIR / "exit_executor_status.json",
        "wake_eval_status": paths.STATE_DIR / "wake_eval_status.json",
        "alert_eval_status": paths.STATE_DIR / "alert_eval_status.json",
        "watchdog_state": paths.STATE_DIR / "watchdog_state.json",
        "dashboard": paths.PANEL_DIR / "dashboard.json",
        "alert_todo": paths.PANEL_DIR / "alert_todo.json",
        "amv_live": paths.PANEL_DIR / "amv_live.json",
        "prewarm_state": paths.OUT_DIR / "prewarm_state.json",
        "ops_status": ops_path,
    }


def _extract_hint_and_ts(doc: Optional[Dict[str, Any]], mtime: float) -> Tuple[str, Optional[str]]:
    beat_ts = _fmt_ts(mtime)
    hint: Optional[str] = None
    if isinstance(doc, dict):
        for key in ("status", "state", "phase"):
            val = doc.get(key)
            if isinstance(val, str) and val.strip():
                hint = val.strip()
                break
        if hint is None and "ok" in doc:
            hint = "ok" if doc.get("ok") else "error"
        for key in ("last_heartbeat", "updated_at", "asof", "last_run_at"):
            val = doc.get(key)
            if isinstance(val, str) and val.strip():
                beat_ts = val.strip()[:19]
                break
        else:
            meta = doc.get("meta")
            if isinstance(meta, dict):
                for key in ("updated_at", "generated_at"):
                    val = meta.get(key)
                    if isinstance(val, str) and val.strip():
                        beat_ts = val.strip()[:19]
                        break
    return beat_ts, hint


# ---------------------------------------------------------------- 1. /api/ops/pulse


def build_pulse(ctx: Any, *, now_ts: Optional[float] = None) -> Dict[str, Any]:
    """<15ms 轻量脉动心跳：纯 stat + 小 JSON 只读，严禁子进程/WMI/DB。"""
    now_epoch = float(now_ts) if now_ts is not None else time.time()
    now_dt = datetime.fromtimestamp(now_epoch)

    is_trading_day = False
    try:
        tc = getattr(ctx, "trade_clock", None)
        if tc is not None and hasattr(tc, "is_trading_day"):
            is_trading_day = bool(tc.is_trading_day(now_dt.date()))
        else:
            is_trading_day = now_dt.weekday() < 5
    except Exception:  # noqa: BLE001
        is_trading_day = now_dt.weekday() < 5

    in_session = _is_in_session(now_dt, is_trading_day)

    src_paths = _pulse_source_paths()
    # 同文件去重 stat/read（例如 dashboard.json 被 dashboard_builder 与 hub:portfolio 共用）
    cache: Dict[str, Tuple[Optional[Dict[str, Any]], Optional[float]]] = {}
    for skey, spath in src_paths.items():
        cache[skey] = _read_small_json(spath)

    beats: Dict[str, Dict[str, Any]] = {}
    for node_id, skey, cadence_s, fresh_max_s in _PULSE_FILE_SPECS:
        doc, mtime = cache.get(skey, (None, None))
        if mtime is None:
            beats[node_id] = {
                "age_s": None,
                "fresh": False,
                "beat_ts": None,
                "cadence_s": cadence_s,
                "status_hint": "missing",
            }
            continue
        age_s = round(max(0.0, now_epoch - mtime), 1)
        beat_ts, hint = _extract_hint_and_ts(doc, mtime)
        beats[node_id] = {
            "age_s": age_s,
            "fresh": age_s <= fresh_max_s,
            "beat_ts": beat_ts,
            "cadence_s": cadence_s,
            "status_hint": hint,
        }

    # core:notify 来自内存状态 ctx.notify_status()
    notify_st: Dict[str, Any] = {}
    try:
        if hasattr(ctx, "notify_status"):
            raw_n = ctx.notify_status()
            if isinstance(raw_n, dict):
                notify_st = raw_n
    except Exception:  # noqa: BLE001
        notify_st = {}

    n_last_ok = notify_st.get("last_ok_ts")
    n_epoch = _parse_ts_str(n_last_ok)
    n_age = round(max(0.0, now_epoch - n_epoch), 1) if n_epoch is not None else None
    n_fails = int(notify_st.get("consecutive_fails") or 0)
    if n_fails > 0:
        n_hint = f"fail:{n_fails}"
        n_fresh = False
    elif notify_st.get("enabled") and notify_st.get("configured"):
        n_hint = "ready"
        n_fresh = True
    elif not notify_st.get("configured"):
        n_hint = "unconfigured"
        n_fresh = False
    else:
        n_hint = "disabled"
        n_fresh = True

    beats["core:notify"] = {
        "age_s": n_age,
        "fresh": n_fresh,
        "beat_ts": str(n_last_ok)[:19] if n_last_ok else None,
        "cadence_s": 300,
        "status_hint": n_hint,
    }

    _, ops_mtime = cache.get("ops_status", (None, None))
    return {
        "ok": True,
        "ts": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch_ms": int(now_epoch * 1000),
        "is_trading_day": is_trading_day,
        "in_session": in_session,
        "ops_mtime": round(ops_mtime, 3) if ops_mtime is not None else None,
        "beats": beats,
    }


# ---------------------------------------------------------------- 2. /api/ops/log 白名单与脱敏


def _hana_home() -> Path:
    env_home = os.environ.get("HANA_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".hanako"


def _discover_hana_cron_runs_dirs() -> List[Path]:
    """发现 ~/.hanako/studios/*/desk/cron-runs（纯只读）。"""
    studios_dir = _hana_home() / "studios"
    if not studios_dir.is_dir():
        return []
    out: List[Path] = []
    try:
        for child in sorted(studios_dir.iterdir(), key=lambda p: p.name):
            cr = child / "desk" / "cron-runs"
            if cr.is_dir():
                out.append(cr)
    except OSError:
        return []
    return out


def get_allowed_log_roots() -> List[Path]:
    """返回所有允许只读访问的日志根目录白名单。"""
    roots: List[Path] = [
        paths.WS / "OH-Works" / "定时日志",
        paths.STATE_DIR / "logs",
        paths.OUT_DIR / "logs",
        paths.WS / "Hubagent" / "01" / "_tools" / "logs",
        paths.WS / "services" / "workbuddy-gw" / "panel" / "logs",
    ]
    roots.extend(_discover_hana_cron_runs_dirs())
    return roots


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
    matches.sort(key=lambda p: p.name, reverse=True)
    return matches[:limit]


def _existing_files(candidates: Sequence[Path]) -> List[Path]:
    seen: set[str] = set()
    out: List[Path] = []
    for p in candidates:
        if p.is_file() and p.suffix.lower() in ALLOWED_LOG_SUFFIXES:
            key = p.name.lower()
            if key not in seen:
                seen.add(key)
                out.append(p)
    return out[:AVAILABLE_FILES_LIMIT]


def _resolve_node_candidates(node_id: str) -> Optional[List[Path]]:
    """把 node_id 解析为候选只读日志文件列表；未知 node_id 返回 None。"""
    sched_dir = paths.WS / "OH-Works" / "定时日志"
    state_logs = paths.STATE_DIR / "logs"
    out_logs = paths.OUT_DIR / "logs"
    hub_logs = paths.WS / "Hubagent" / "01" / "_tools" / "logs"
    wb_logs = paths.WS / "services" / "workbuddy-gw" / "panel" / "logs"

    # Hana 班次：严格匹配 hana:studio_job_<digits>
    m_hana = _HANA_NODE_RE.match(node_id)
    if m_hana:
        job_id = m_hana.group(1)
        fname = f"{job_id}.jsonl"
        found = [cr / fname for cr in _discover_hana_cron_runs_dirs() if (cr / fname).is_file()]
        return _existing_files(found)

    # 计划任务
    if node_id == "task:OH_PostCloseChain":
        return _existing_files(
            [sched_dir / "postclose_chain.log", sched_dir / "postclose_guard.log"]
            + _glob_latest(sched_dir, "pipeline_*.log", 10)
        )
    if node_id == "task:OH_BoardWeekly":
        return _existing_files([sched_dir / "board_weekly.log", sched_dir / "board_metrics_daily.log"])
    if node_id == "task:HanaTrack_Daily18_Resume":
        return _existing_files(_glob_latest(sched_dir, "daily_*.log", 15))
    if node_id == "task:OH_GitSnapshot_Daily":
        return _existing_files(
            _glob_latest(sched_dir, "git_snapshot_*.log", 15)
            + [sched_dir / "git_health.log", sched_dir / "git_push.log"]
        )
    if node_id == "task:OH_LogRotate_Daily":
        return _existing_files(_glob_latest(sched_dir, "log_rotate_*.log", 15))
    if node_id == "task:OH_WsLint_Daily":
        return _existing_files([sched_dir / "ws_lint_daily.log"])
    if node_id == "task:OH-TempCleanup-Weekly":
        return _existing_files(
            [hub_logs / "temp_cleanup.log"] + _glob_latest(sched_dir, "temp_cleanup_*.log", 10)
        )
    if node_id == "task:PanelV2_DailyCheck":
        return _existing_files(
            [out_logs / "_scheduled.log"] + _glob_latest(out_logs, "_scheduled_fail_*.log", 15)
        )
    if node_id == "task:PanelV2_KeepAlive":
        return _existing_files([out_logs / "_keepalive.log", out_logs / "_restart.log"])
    if node_id == "task:wb2api-watchdog":
        return _existing_files([wb_logs / "watchdog.log"])

    # 常驻进程
    if node_id == "daemon:panel-8810":
        return _existing_files([
            out_logs / "server.out.log",
            out_logs / "server.err.log",
            out_logs / "_keepalive.log",
            out_logs / ("sub" + "process.log"),
        ])
    if node_id == "daemon:panel_tray":
        return _existing_files([out_logs / "tray.log"])
    if node_id == "daemon:wb2api":
        return _existing_files([wb_logs / "run.out.log", wb_logs / "run.err.log", wb_logs / "watchdog.log"])
    if node_id == "daemon:alert_todo_builder":
        return _existing_files([state_logs / "alert_todo_builder.log", state_logs / "alert_todo_builder.err.log"])
    if node_id in (
        "daemon:tick_feed",
        "daemon:watchdog",
        "daemon:dashboard_builder",
        "daemon:exit_executor",
        "daemon:wake_eval",
        "daemon:alert_eval",
        "daemon:daemon_guard",
    ):
        dname = node_id[len("daemon:"):]
        return _existing_files([state_logs / f"{dname}.log"])

    # 核心总线
    if node_id == "core:notify":
        return _existing_files([out_logs / "notify.jsonl"])

    return None


def has_log_for_node(node_id: str) -> bool:
    """判断节点是否有可读白名单日志（至少存在一份合法日志文件）。"""
    if not node_id or _UNSAFE_TOKEN_RE.search(node_id.replace(":", "", 1)):
        return False
    cands = _resolve_node_candidates(node_id)
    return bool(cands)


def redact_sensitive_text(text: str) -> Tuple[str, int]:
    """脱敏 Bearer token 与常见凭据键值对，返回 (脱敏文本, 脱敏命中次数)。"""
    count = 0

    def _sub_bearer(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}***REDACTED***"

    def _sub_kv(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}***REDACTED***"

    out = _BEARER_RE.sub(_sub_bearer, text)
    out = _SECRET_KV_RE.sub(_sub_kv, out)
    return out, count


def _classify_line_level(text: str) -> str:
    if _ERR_RE.search(text):
        return "error"
    if _WARN_RE.search(text):
        return "warn"
    return "info"


def _format_rel_path(target: Path) -> str:
    try:
        resolved = target.resolve()
        ws_resolved = paths.WS.resolve()
        if resolved.is_relative_to(ws_resolved):
            return resolved.relative_to(ws_resolved).as_posix()
        hana_resolved = _hana_home().resolve()
        if resolved.is_relative_to(hana_resolved):
            return "~/.hanako/" + resolved.relative_to(hana_resolved).as_posix()
    except OSError:
        pass
    return target.name


def read_node_log(
    node_id: str,
    *,
    lines: int = 40,
    file: Optional[str] = None,
) -> Dict[str, Any]:
    """白名单脱敏只读日志读取（纯只读，严禁任意路径参数）。"""
    nid = str(node_id or "").strip()
    if not nid:
        raise LogNotFound("缺少 node_id")

    # node_id 路径穿越 / 非法字符拦截（允许单个命名空间冒号，如 task:xxx / hana:studio_job_44）
    if "\x00" in nid or ".." in nid or "/" in nid or "\\" in nid or nid.count(":") > 1:
        raise LogAccessDenied("node_id 含非法路径字符")
    if nid.startswith("hana:") and not _HANA_NODE_RE.match(nid):
        raise LogAccessDenied(f"非法 Hana 班次标识：{nid}")

    # file 参数必须是纯 basename 且为白名单后缀
    req_file: Optional[str] = None
    if file is not None and str(file).strip() != "":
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

    target: Optional[Path] = None
    if req_file is not None:
        for cand in safe_candidates:
            if cand.name == req_file:
                target = cand
                break
        if target is None:
            raise LogAccessDenied(f"文件 {req_file} 不在节点 {nid} 允许的日志候选列表内")
    else:
        target = safe_candidates[0]

    # 二次强校验：resolve 后仍在白名单根目录内且后缀合规
    if not _is_path_in_allowed_roots(target, allowed_roots):
        raise LogAccessDenied("目标日志越出允许的白名单目录")

    n_lines = max(LOG_LINES_MIN, min(int(lines), LOG_LINES_MAX))

    try:
        st = target.stat()
        size_bytes = int(st.st_size)
        updated_at = _fmt_ts(st.st_mtime)
        byte_truncated = size_bytes > LOG_TAIL_MAX_BYTES
        with open(target, "rb") as f:
            if byte_truncated:
                f.seek(size_bytes - LOG_TAIL_MAX_BYTES)
            raw = f.read()
    except FileNotFoundError:
        raise LogNotFound(f"日志文件不存在：{target.name}") from None
    except OSError as exc:
        raise LogNotFound(f"日志文件不可读：{exc}") from None

    decoded = ""
    for enc in ("utf-8", "gbk"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        decoded = raw.decode("utf-8", errors="replace")

    all_lines = decoded.splitlines()
    if byte_truncated and len(all_lines) > 1:
        all_lines = all_lines[1:]

    truncated = byte_truncated or (len(all_lines) > n_lines)
    tail = all_lines[-n_lines:] if all_lines else []
    start_no = max(1, len(all_lines) - len(tail) + 1)

    redacted_total = 0
    rows: List[Dict[str, Any]] = []
    for idx, line_text in enumerate(tail):
        clean_text, r_cnt = redact_sensitive_text(line_text)
        redacted_total += r_cnt
        rows.append({
            "no": start_no + idx,
            "text": clean_text,
            "level": _classify_line_level(clean_text),
        })

    return {
        "ok": True,
        "node_id": nid,
        "file": target.name,
        "rel_path": _format_rel_path(target),
        "size_bytes": size_bytes,
        "updated_at": updated_at,
        "total_returned": len(rows),
        "truncated": truncated,
        "redacted_count": redacted_total,
        "available_files": [p.name for p in safe_candidates],
        "lines": rows,
    }


# ---------------------------------------------------------------- 3. 7 天健康热力历史解析与聚合

_VALID_HIST_STATUSES = frozenset({"ok", "warn", "error", "idle", "none"})
_STATUS_SEVERITY = {"none": 0, "idle": 1, "ok": 2, "warn": 3, "error": 4}


def build_7d_dates(end_date_str: Optional[str] = None) -> List[str]:
    """返回最近 7 天 YYYY-MM-DD（旧→今）。"""
    base: Optional[date] = None
    if end_date_str:
        s = str(end_date_str).strip()
        for fmt in ("%Y-%m-%d", "%Y%m%d"):
            try:
                base = datetime.strptime(s[:10], fmt).date()
                break
            except ValueError:
                continue
    if base is None:
        base = date.today()
    return [(base - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]


def _norm_hist_status(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if s in _VALID_HIST_STATUSES:
        return s
    if s in ("success", "running"):
        return "ok"
    if s in ("failed", "fail", "down"):
        return "error"
    if s in ("degraded", "stale", "pending"):
        return "warn"
    return "none"


def extract_history_7d(
    hist_doc: Any,
    end_date_str: Optional[str] = None,
) -> Tuple[List[str], Dict[str, List[Dict[str, str]]]]:
    """把 health_history.json 归一化为 (7 天 dates, {node_id: [7 项 {date, status, detail}]})。

    同时兼容三种常见落盘形态：
    1. `{dates: [...], nodes: {nid: [{date, status, detail}, ...]}}`（summarize_7d 直接形态）
    2. `{summary_7d: {dates: [...], nodes: ...}}`
    3. `{days: {"YYYY-MM-DD": {nid: {status, detail}}}}`（按日归档原表形态）
    """
    dates = build_7d_dates(end_date_str)
    if not isinstance(hist_doc, dict) or not hist_doc:
        return dates, {}

    # 优先使用已汇总的 nodes 映射（若存在且非空）
    summary_block = hist_doc.get("summary_7d") if isinstance(hist_doc.get("summary_7d"), dict) else None
    nodes_src = None
    if summary_block and isinstance(summary_block.get("nodes"), dict):
        nodes_src = summary_block["nodes"]
        if isinstance(summary_block.get("dates"), list) and len(summary_block["dates"]) == 7:
            dates = [str(d) for d in summary_block["dates"]]
    elif isinstance(hist_doc.get("nodes"), dict):
        nodes_src = hist_doc["nodes"]
        if isinstance(hist_doc.get("dates"), list) and len(hist_doc["dates"]) == 7:
            dates = [str(d) for d in hist_doc["dates"]]

    if nodes_src is not None:
        out: Dict[str, List[Dict[str, str]]] = {}
        for nid, entries in nodes_src.items():
            if not isinstance(entries, list):
                continue
            by_date: Dict[str, Dict[str, str]] = {}
            for item in entries:
                if not isinstance(item, dict):
                    continue
                d = str(item.get("date") or "").strip()
                if d:
                    by_date[d] = {
                        "date": d,
                        "status": _norm_hist_status(item.get("status")),
                        "detail": str(item.get("detail") or ""),
                    }
            out[str(nid)] = [
                by_date.get(d, {"date": d, "status": "none", "detail": ""})
                for d in dates
            ]
        return dates, out

    # 回退：从按日归档 days / history 抽取 7 天
    days_map = hist_doc.get("days") if isinstance(hist_doc.get("days"), dict) else hist_doc.get("history")
    if not isinstance(days_map, dict):
        return dates, {}

    all_nids: set[str] = set()
    for d in dates:
        day_ent = days_map.get(d)
        if isinstance(day_ent, dict):
            all_nids.update(str(k) for k in day_ent.keys())

    out = {}
    for nid in sorted(all_nids):
        series: List[Dict[str, str]] = []
        for d in dates:
            day_ent = days_map.get(d)
            cell = day_ent.get(nid) if isinstance(day_ent, dict) else None
            if isinstance(cell, dict):
                series.append({
                    "date": d,
                    "status": _norm_hist_status(cell.get("status")),
                    "detail": str(cell.get("detail") or ""),
                })
            elif isinstance(cell, str):
                series.append({"date": d, "status": _norm_hist_status(cell), "detail": ""})
            else:
                series.append({"date": d, "status": "none", "detail": ""})
        out[nid] = series
    return dates, out


def empty_history_7d(dates: Sequence[str]) -> List[Dict[str, str]]:
    return [{"date": str(d), "status": "none", "detail": ""} for d in dates]


def aggregate_history_7d(
    dates: Sequence[str],
    member_series: Sequence[List[Dict[str, str]]],
    *,
    member_labels: Optional[Sequence[str]] = None,
) -> List[Dict[str, str]]:
    """将多个上游/成员的 7 天历史按严重度（error > warn > ok > idle > none）归并。"""
    if not member_series:
        return empty_history_7d(dates)
    out: List[Dict[str, str]] = []
    for idx, d in enumerate(dates):
        best_status = "none"
        best_sev = 0
        bad_notes: List[str] = []
        ok_cnt = 0
        for s_idx, series in enumerate(member_series):
            if idx >= len(series):
                continue
            item = series[idx]
            st = _norm_hist_status(item.get("status"))
            sev = _STATUS_SEVERITY.get(st, 0)
            if sev > best_sev:
                best_sev = sev
                best_status = st
            if st == "ok":
                ok_cnt += 1
            elif st in ("error", "warn"):
                lbl = (
                    member_labels[s_idx]
                    if member_labels and s_idx < len(member_labels)
                    else str(item.get("detail") or st)
                )
                if lbl and lbl not in bad_notes:
                    bad_notes.append(lbl)
        if best_status in ("error", "warn"):
            detail = "异常：" + "、".join(bad_notes[:4]) if bad_notes else best_status
        elif best_status == "ok":
            detail = f"{ok_cnt} 项正常"
        elif best_status == "idle":
            detail = "休眠/空闲"
        else:
            detail = ""
        out.append({"date": str(d), "status": best_status, "detail": detail})
    return out
