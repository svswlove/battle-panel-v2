# -*- coding: utf-8 -*-
"""ops_runner 统一调度入口：同花顺云端/浏览器登录/远程读取/批量写回/本地 XML 兜底。"""
from __future__ import annotations

import contextlib, json
from pathlib import Path
from typing import Any, Sequence

from tools.ths_sync.cloud import (
    ThsSyncError,
    apply_remote_group_updates,
    browser_available,
    delete_expired_mmdd_groups,
    load_session,
    login_with_browser,
    login_with_cookie_or_password,
    query_remote_groups,
    session_path,
)
from tools.ths_sync.local_xml import detect_local_ths_xml, is_happ_running, push_local_xml


def _read_and_burn(payload_path: str) -> dict[str, Any]:
    p = Path(payload_path)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    finally:
        with contextlib.suppress(OSError):
            p.unlink()


def _status(probe: bool = False) -> dict[str, Any]:
    sess = load_session()
    local_xml = detect_local_ths_xml()
    out: dict[str, Any] = {
        "ok": True,
        "logged_in": bool(sess),
        "auth_expired": False,
        "account_mask": (sess or {}).get("account_mask", ""),
        "via": (sess or {}).get("via", ""),
        "last_ok_at": (sess or {}).get("last_ok_at", ""),
        "browser_available": browser_available(),
        "local_ths_available": local_xml is not None,
        "local_ths_user": local_xml.parent.name if local_xml is not None else "",
        "happ_running": is_happ_running() if local_xml is not None else False,
    }
    if probe and sess:
        try:
            snap = query_remote_groups(sess["cookies"], sess_for_refresh=sess)
            out["last_ok_at"] = sess.get("last_ok_at", out["last_ok_at"])
            out["remote_groups"] = [
                {"id": g["id"], "name": g["name"], "count": len(g["codes"]), "is_dynamic": g["is_dynamic"]}
                for g in snap["groups"]
            ]
        except ThsSyncError as exc:
            if exc.auth_expired:
                out["logged_in"] = False
                out["auth_expired"] = True
                out["detail"] = str(exc)
            else:
                out["probe_warning"] = str(exc)
    return out


def cli_dispatch(args: Sequence[str]) -> dict[str, Any]:
    if not args:
        raise ValueError("缺少 ths 子命令")
    sub = args[0]
    try:
        if sub == "status":
            return _status(probe=("--probe" in args[1:]))
        if sub == "logout":
            with contextlib.suppress(OSError):
                session_path().unlink()
            return {"ok": True, "logged_in": False}
        if sub == "browser_login":
            timeout_s = float(args[1]) if len(args) >= 2 else 180.0
            return login_with_browser(timeout_s=timeout_s)
        if sub == "login":
            if len(args) < 2:
                raise ValueError("login 缺少载荷路径")
            body = _read_and_burn(args[1])
            return login_with_cookie_or_password(
                username=str(body.get("username") or ""),
                password=str(body.get("password") or ""),
                cookie_str=str(body.get("cookie") or ""),
            )
        if sub == "remote_groups":
            sess = load_session()
            if not sess:
                return {"ok": False, "auth_expired": True, "detail": "尚未登录同花顺，请先扫码登录"}
            snap = query_remote_groups(sess["cookies"], sess_for_refresh=sess)
            return {"ok": True, "version": snap["version"], "groups": snap["groups"], "last_ok_at": sess.get("last_ok_at", "")}
        if sub == "apply_remote":
            if len(args) < 2:
                raise ValueError("apply_remote 缺少载荷路径")
            body = _read_and_burn(args[1])
            return apply_remote_group_updates(body.get("updates") or [])
        if sub == "delete_mmdd":
            if len(args) < 2:
                raise ValueError("delete_mmdd 缺少载荷路径")
            body = _read_and_burn(args[1])
            return delete_expired_mmdd_groups(body.get("names") or [])
        if sub == "push_local":
            if len(args) < 2:
                raise ValueError("push_local 缺少载荷路径")
            body = _read_and_burn(args[1])
            return push_local_xml(
                str(body.get("target_name") or ""),
                [str(x) for x in (body.get("codes") or [])],
                strategy="append" if str(body.get("strategy") or "") == "append" else "replace",
                error_cls=ThsSyncError,
            )
        raise ValueError(f"未知 ths 子命令：{sub}")
    except ThsSyncError as exc:
        return {"ok": False, "auth_expired": bool(exc.auth_expired), "detail": str(exc)}
