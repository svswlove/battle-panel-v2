# -*- coding: utf-8 -*-
"""ops 任务中心执行器（严格经 ctx.run_subprocess('ops_runner', ...)，影子模式默认不自动调度）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Dict, Optional

from app.shared.plugin_kit import load_sibling_module

_reg = load_sibling_module(__file__, __package__ or "", "ops", "task_registry")
_store = load_sibling_module(__file__, __package__ or "", "ops", "task_store")
_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")

SENTINEL = "__OPS_RUNNER_JSON__:"
AUTO_SCHEDULE_DEFAULT = False  # 影子模式：默认绝不自动触发，避免与 Windows 计划任务双写
_DATE_RE = re.compile(r"^\d{8}$")


def normalize_date(raw: Optional[str]) -> str:
    clean = str(raw or "").strip().replace("-", "")
    if not clean:
        return datetime.now().strftime("%Y%m%d")
    if not _DATE_RE.fullmatch(clean):
        raise ValueError(f"日期格式必须为 YYYYMMDD：{raw}")
    return clean


def _parse_envelope(stdout: str, stderr: str) -> Dict[str, Any]:
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(SENTINEL):
            parsed = json.loads(line[len(SENTINEL):])
            if isinstance(parsed, dict):
                return parsed
    raise RuntimeError((stderr or stdout or "ops_runner 无结构化返回")[-400:])


def _invoke_ops_runner(ctx: Any, args: list[str], timeout_s: float) -> Dict[str, Any]:
    runner = getattr(ctx, "run_subprocess", None)
    if not callable(runner):
        raise RuntimeError("ops 插件上下文未就绪（缺少 run_subprocess 通道）")
    res = runner("ops_runner", args, timeout_s=timeout_s)
    if res.get("timed_out"):
        return {"ok": False, "timed_out": True, "detail": f"执行超时（>{timeout_s:.0f}s）"}
    env = _parse_envelope(res.get("stdout") or "", res.get("stderr") or "")
    if not env.get("ok"):
        return {"ok": False, "detail": str(env.get("detail") or "ops_runner 执行失败"), "error_type": env.get("error_type")}
    return {"ok": True, "result": env.get("result")}


def run_task(
    ctx: Any,
    job_id: str,
    *,
    target_date: Optional[str] = None,
    force: bool = False,
    downstream: bool = False,
    ledger_path: Optional[Any] = None,
) -> Dict[str, Any]:
    """手动重试 / 单日补跑入口；返回含 http 状态码语义的 dict。"""
    jid = str(job_id or "").strip()
    if _reg.is_redline_job(jid):
        return {"ok": False, "http": 403, "status": "forbidden", "job_id": jid, "detail": f"红线安全拦截：禁止手动触发 {jid}"}
    spec = _reg.get_task_spec(jid)
    if spec is None:
        return {"ok": False, "http": 404, "status": "not_found", "job_id": jid, "detail": f"未登记的任务：{jid}"}
    day = normalize_date(target_date)
    if not spec.ops_runner_mode or not spec.ops_runner_key:
        rec = _store.finish_job_run(
            jid, day, status="incomplete", exit_code=None,
            error_summary="shadow_mode_no_cutover",
            message=f"{spec.title} 当前处于影子只读模式（由 Windows {spec.windows_task or '外部'} 实跑，防双写）",
            path=ledger_path,
        )
        return {
            "ok": False,
            "http": 409,
            "status": "incomplete",
            "job_id": jid,
            "target_date": day,
            "detail": rec["message"],
            "record": rec,
        }
    acquired, existing = _store.acquire_job_lock(jid, day, path=ledger_path)
    if not acquired:
        return {
            "ok": False,
            "http": 409,
            "status": "busy",
            "job_id": jid,
            "target_date": day,
            "detail": f"{spec.title}（{day}）正在运行（attempt={existing.get('attempt')}），已拦截重复触发",
            "record": existing,
        }
    mode = spec.ops_runner_mode
    key = spec.ops_runner_key
    args = ["action", key] if mode == "action" else (["script", key] if mode == "script" else ["manual", key, "--timeout", "30"])
    timeout_s = float(min(max(spec.timeout_s, 30), 310)) if mode != "manual" else 35.0
    try:
        env = _invoke_ops_runner(ctx, args, timeout_s=timeout_s)
    except Exception as exc:  # noqa: BLE001
        rec = _store.finish_job_run(
            jid, day, status="failed", exit_code=1,
            error_summary=f"{type(exc).__name__}: {exc}",
            message=f"触发异常：{type(exc).__name__}: {exc}",
            path=ledger_path,
        )
        return {"ok": False, "http": 503, "status": "failed", "job_id": jid, "target_date": day, "detail": rec["error_summary"], "record": rec}
    if env.get("timed_out"):
        rec = _store.finish_job_run(
            jid, day, status="incomplete", exit_code=None,
            error_summary=str(env.get("detail") or "timeout"),
            message=f"{spec.title} 超时未返回，已标记为 incomplete 并释放锁",
            path=ledger_path,
        )
        return {"ok": False, "http": 504, "status": "incomplete", "job_id": jid, "target_date": day, "detail": rec["message"], "record": rec}
    if not env.get("ok"):
        rec = _store.finish_job_run(
            jid, day, status="failed", exit_code=1,
            error_summary=str(env.get("detail") or "ops_runner failed"),
            message=str(env.get("detail") or "执行失败"),
            path=ledger_path,
        )
        return {"ok": False, "http": 500, "status": "failed", "job_id": jid, "target_date": day, "detail": rec["error_summary"], "record": rec}
    res = env.get("result")
    ok = bool(isinstance(res, dict) and res.get("ok") is True)
    msg = str((res or {}).get("message") or (res or {}).get("detail") or ("已触发完成" if ok else "执行未成功")) if isinstance(res, dict) else "执行完成"
    is_busy = isinstance(res, dict) and (res.get("status") == "busy" or res.get("reason") == "busy")
    status = "done" if ok else ("incomplete" if (isinstance(res, dict) and (is_busy or res.get("status") in ("timeout", "incomplete"))) else "failed")
    rc = 0 if ok else (None if status == "incomplete" else 1)
    rec = _store.finish_job_run(
        jid, day, status=status, exit_code=rc,
        error_summary="" if ok else msg,
        message=msg,
        path=ledger_path,
    )
    http_code = 200 if ok else (409 if is_busy else 500)
    return {"ok": ok, "http": http_code, "status": status, "job_id": jid, "target_date": day, "downstream": bool(downstream), "force": bool(force), "message": msg, "record": rec}


def pause_task(job_id: str, paused: bool, *, ledger_path: Optional[Any] = None) -> Dict[str, Any]:
    jid = str(job_id or "").strip()
    if _reg.is_redline_job(jid):
        return {"ok": False, "http": 403, "detail": f"红线任务禁止修改：{jid}"}
    if _reg.get_task_spec(jid) is None:
        return {"ok": False, "http": 404, "detail": f"未登记的任务：{jid}"}
    out = _store.set_job_paused(jid, paused, path=ledger_path)
    return {"ok": True, **out}


def read_task_log(job_id: str, lines: int = 80) -> Dict[str, Any]:
    jid = str(job_id or "").strip()
    spec = _reg.get_task_spec(jid)
    if spec is None:
        return {"ok": False, "http": 404, "detail": f"未登记的任务：{jid}"}
    if not spec.log_node_id:
        return {"ok": True, "job_id": jid, "lines": [], "message": "该任务暂无可直读日志文件"}
    clamped = max(10, min(int(lines or 80), 400))
    try:
        doc = _ops_extra.read_node_log(spec.log_node_id, lines=clamped)
        return {"ok": True, "job_id": jid, **doc}
    except _ops_extra.LogAccessDenied as exc:
        return {"ok": False, "http": 403, "job_id": jid, "detail": str(exc)}
    except _ops_extra.LogNotFound as exc:
        return {"ok": False, "http": 404, "job_id": jid, "detail": str(exc)}
