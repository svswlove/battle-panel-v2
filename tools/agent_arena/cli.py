# -*- coding: utf-8 -*-
"""tools/agent_arena/cli.py · Agent Arena 外置网关与席位管理 CLI。"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

from tools.agent_arena.auth import ArenaError, AuthManager, TokenRedactingFilter, VALID_STYLE_PROFILES
from tools.agent_arena.mcp_server import (
    DEFAULT_MCP_HOST,
    DEFAULT_MCP_PORT,
    assert_loopback_host,
    build_mcp_server,
    create_default_service,
    dispatch_tool_call,
)
from tools.agent_arena.panel_client import DEFAULT_PANEL_URL
from tools.agent_arena.prompts import render_invite_prompt, render_resume_prompt
from tools.agent_arena.storage import ArenaStorage, VALID_WAKE_TRANSPORTS, redact_tokens


def _setup_logging() -> None:
    root = logging.getLogger()
    redactor = TokenRedactingFilter()
    root.addFilter(redactor)
    for h in root.handlers:
        h.addFilter(redactor)


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m tools.agent_arena", description="Agent Arena 外置独立 MCP 网关与席位管理 CLI")
    p.add_argument("--data-dir", default="", help="覆盖竞技场状态目录（默认 data/panel_v2/agent_arena）")
    p.add_argument("--panel-url", default=DEFAULT_PANEL_URL, help=f"panel-v2 本机地址（默认 {DEFAULT_PANEL_URL}）")
    sub = p.add_subparsers(dest="cmd")

    sv = sub.add_parser("serve", help="前台启动外置 MCP 网关（stdio 或 127.0.0.1 HTTP）")
    sv.add_argument("--transport", choices=("stdio", "http"), default="http")
    sv.add_argument("--host", default=DEFAULT_MCP_HOST)
    sv.add_argument("--port", type=int, default=DEFAULT_MCP_PORT)
    sv.add_argument("--token", default="", help="stdio 模式默认绑定的本机 Token（也可用 ARENA_TOKEN 环境变量）")

    cs = sub.add_parser("create-seat", help="创建新席位并签发一次性本机 Token")
    cs.add_argument("--agent-id", required=True)
    cs.add_argument("--name", required=True)
    cs.add_argument("--style", choices=VALID_STYLE_PROFILES, default="balanced")
    cs.add_argument("--ap-budget", type=int, default=8)
    cs.add_argument("--wake-transport", choices=VALID_WAKE_TRANSPORTS, default="inbox_only")
    cs.add_argument("--print-invite", action="store_true", help="同时打印一键招宠邀请函")
    cs.add_argument("--port", type=int, default=DEFAULT_MCP_PORT)

    rv = sub.add_parser("revoke-token", help="作废或重发席位 Token")
    rv.add_argument("--agent-id", required=True)
    rv.add_argument("--rotate", action="store_true", help="作废旧 Token 并立即重发新 Token")
    rv.add_argument("--print-invite", action="store_true")
    rv.add_argument("--port", type=int, default=DEFAULT_MCP_PORT)

    pi = sub.add_parser("print-invite", help="打印招宠邀请函（需提供 --token，磁盘不保存明文 Token）")
    pi.add_argument("--agent-id", required=True)
    pi.add_argument("--token", default="<YOUR_ARENA_TOKEN>")
    pi.add_argument("--port", type=int, default=DEFAULT_MCP_PORT)

    pr = sub.add_parser("print-resume", help="打印跨会话续命提示词")
    pr.add_argument("--agent-id", required=True)
    pr.add_argument("--port", type=int, default=DEFAULT_MCP_PORT)

    sub.add_parser("list-seats", help="列出全部席位（脱敏，不含明文 Token）")

    cl = sub.add_parser("call", help="非原生 MCP 客户端本机 CLI 工具调用回退")
    cl.add_argument("tool_name")
    cl.add_argument("--token", required=True)
    cl.add_argument("--args", default="{}", help="JSON 对象参数")

    wl = sub.add_parser("wake-loop", help="前台启动外置盘中哨兵调度器（--loop 或 --once）")
    wl.add_argument("--loop", action="store_true", help="前台持续循环（Ctrl+C 停止）")
    wl.add_argument("--once", action="store_true", help="仅执行单轮扫描并输出 JSON")
    wl.add_argument("--interval", type=float, default=15.0, help="循环间隔秒数（默认 15s）")
    wl.add_argument("--force", action="store_true", help="忽略休市/周末限制强制评估")
    wl.add_argument("--no-fixed-pulses", action="store_true", help="关闭 09:25/14:40/15:05 固定脉冲")
    wl.add_argument("--allow-cli-transport", action="store_true", help="显式允许 cli wake_transport（默认禁用）")

    return p


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    _setup_logging()
    args = _build_parser().parse_args(argv)
    if not args.cmd:
        _build_parser().print_help()
        return 0

    storage = ArenaStorage(base_dir=args.data_dir or None)
    auth = AuthManager(storage)

    try:
        if args.cmd == "serve":
            service = create_default_service(data_dir=args.data_dir or None, panel_url=args.panel_url)
            mcp = build_mcp_server(service, default_token=args.token or None)
            if args.transport == "stdio":
                mcp.run(transport="stdio", show_banner=False)
            else:
                host = assert_loopback_host(args.host)
                mcp.run(transport="http", host=host, port=int(args.port), show_banner=False)
            return 0

        if args.cmd == "create-seat":
            seat, raw_tok = auth.create_seat(
                args.agent_id, args.name, style_profile=args.style,
                ap_daily_budget=args.ap_budget, wake_transport=args.wake_transport,
            )
            http_base = f"http://127.0.0.1:{int(args.port)}"
            if args.print_invite:
                print(render_invite_prompt(seat, raw_tok, mcp_url=f"{http_base}/mcp", http_base=http_base))
            else:
                _print_json({"ok": True, "seat": {k: v for k, v in seat.items() if k != "token_hash"}, "token": raw_tok})
            return 0

        if args.cmd == "revoke-token":
            seat, new_tok = auth.revoke_or_rotate_token(args.agent_id, rotate=bool(args.rotate))
            http_base = f"http://127.0.0.1:{int(args.port)}"
            if args.print_invite and new_tok:
                print(render_invite_prompt(seat, new_tok, mcp_url=f"{http_base}/mcp", http_base=http_base))
            else:
                _print_json({
                    "ok": True,
                    "agent_id": seat["agent_id"],
                    "status": seat["status"],
                    "rotated": bool(new_tok),
                    **({"token": new_tok} if new_tok else {}),
                })
            return 0

        if args.cmd == "print-invite":
            seat = storage.get_seat(args.agent_id)
            if seat is None:
                raise ArenaError(f"席位不存在: {args.agent_id}", status_code=404, error_code="not_found")
            http_base = f"http://127.0.0.1:{int(args.port)}"
            print(render_invite_prompt(seat, args.token, mcp_url=f"{http_base}/mcp", http_base=http_base))
            return 0

        if args.cmd == "print-resume":
            seat = storage.get_seat(args.agent_id)
            if seat is None:
                raise ArenaError(f"席位不存在: {args.agent_id}", status_code=404, error_code="not_found")
            http_base = f"http://127.0.0.1:{int(args.port)}"
            print(render_resume_prompt(seat, mcp_url=f"{http_base}/mcp", http_base=http_base))
            return 0

        if args.cmd == "list-seats":
            seats = [{k: v for k, v in s.items() if k != "token_hash"} for s in storage.list_seats()]
            _print_json({"ok": True, "count": len(seats), "seats": seats})
            return 0

        if args.cmd == "call":
            service = create_default_service(data_dir=args.data_dir or None, panel_url=args.panel_url)
            try:
                kw = json.loads(args.args or "{}")
                if not isinstance(kw, dict):
                    raise ValueError("--args 必须是 JSON 对象")
                res = dispatch_tool_call(service, args.tool_name, args.token, kw)
                _print_json(res)
            finally:
                service.panel.close()
            return 0

        if args.cmd == "wake-loop":
            from tools.agent_arena import wake_loop as _wl
            from tools.agent_arena.panel_client import PanelClient

            panel = PanelClient(base_url=args.panel_url)
            try:
                if args.loop and not args.once:
                    return _wl.run_loop(
                        storage, panel, interval_s=args.interval, force=bool(args.force),
                        include_fixed_pulses=not args.no_fixed_pulses,
                        allow_cli_transport=bool(args.allow_cli_transport),
                    )
                res = _wl.run_once(
                    storage, panel, force=bool(args.force),
                    include_fixed_pulses=not args.no_fixed_pulses,
                    allow_cli_transport=bool(args.allow_cli_transport),
                )
                _print_json(redact_tokens(res))
                return 0
            finally:
                panel.close()

    except ArenaError as exc:
        _print_json(exc.to_dict())
        return 1
    except Exception as exc:  # noqa: BLE001
        print(redact_tokens(f"[error] {exc}"), file=sys.stderr)
        return 2
    return 0
