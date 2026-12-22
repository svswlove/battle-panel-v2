#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""panel-v2 一键开箱前台启动编排器（Web + 盘中刷新 + 盘后日更，纯标准库）。"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools._common import ROOT, now_sh, read_json, resolve_path, utf8_stdout, write_json_atomic  # noqa: E402

SEED_DEMO_PY, LIVE_COLLECTOR_PY = ROOT / "tools/seed_demo.py", ROOT / "tools/live_collector.py"
DAILY_UPDATE_PY, DRAGON_BUILD_PY, BOOTSTRAP_PY = ROOT / "tools/daily_update.py", ROOT / "tools/dragon_penetration_build.py", ROOT / "tools/bootstrap_standalone.py"
BOARD_WEEKLY_PY = ROOT / "tools/board_weekly.py"


def _is_production_workspace(ws_dir: Path, data_dir: Optional[Path] = None) -> bool:
    candidates = [Path(ws_dir).expanduser().resolve()]
    ws = candidates[0]
    if ws.parent.name == "projects" and len(ws.parents) >= 2:
        candidates.append(ws.parents[1])
    if data_dir is not None:
        candidates.append(Path(data_dir).expanduser().resolve().parent)
    return any((c / "projects" / "panel-v2").is_dir() or (c / "engine").is_dir() for c in candidates)


def should_trigger_weekly(now: dt.datetime, weekly_hhmm: str, last_done_date: str) -> bool:
    if now.weekday() != 6 or last_done_date == now.strftime("%Y-%m-%d"):
        return False
    try:
        hh, mm = (int(x) for x in weekly_hhmm.split(":", 1))
    except ValueError:
        hh, mm = 20, 0
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        hh, mm = 20, 0
    return (now.hour * 60 + now.minute) >= (hh * 60 + mm)


def is_cn_trading_window(now: Optional[dt.datetime] = None) -> bool:
    t = now or now_sh()
    return t.weekday() < 5 and (9 * 60 + 25) <= (t.hour * 60 + t.minute) <= (15 * 60 + 5)


def should_trigger_daily(now: dt.datetime, daily_hhmm: str, last_done_date: str) -> bool:
    if now.weekday() >= 5 or last_done_date == now.strftime("%Y-%m-%d"):
        return False
    try:
        hh, mm = (int(x) for x in daily_hhmm.split(":", 1))
    except ValueError:
        hh, mm = 16, 15
    return (now.hour * 60 + now.minute) >= (hh * 60 + mm)


def refresh_light_snapshots(panel_dir: Path, *, mode: str = "live", now: Optional[dt.datetime] = None) -> None:
    t = now or now_sh()
    date_s, asof, phase = t.strftime("%Y-%m-%d"), t.strftime("%Y-%m-%d %H:%M:%S"), ("TRADING" if is_cn_trading_window(t) else "CLOSED")
    meta = lambda dt_: {"schema_version": "1.0.0", "document_type": dt_, "trade_date": date_s, "generated_at": asof, "producer": "tools/start_panel.py"}
    for fn, doc in (
        ("dashboard.json", {"meta": meta("dashboard"), "engine": {"status": "running", "mode": mode}, "account": {"total_asset": 0.0, "cash": 0.0, "market_value": 0.0}, "positions": [], "orders_today": [], "environment": {}, "alerts": [], "risk_locks": [], "executor": {"status": "paper"}, "watchdog": {"ok": True}}),
        ("alert_todo.json", {"meta": meta("alert_todo"), "date": date_s, "updated_at": asof, "mode": "snapshot", "phase": phase, "alerts": [], "todos": []}),
        ("ops_status.json", {"meta": meta("ops_status"), "summary": {"ok": True, "mode": mode, "note": "由 tools/start_panel.py 前台统一托管"}, "tasks": [], "daemons": [], "freshness": {}}),
    ):
        write_json_atomic(panel_dir / fn, doc)


def build_launch_env(ws_dir: Path, data_dir: Path, *, enable_live_quotes: bool) -> Dict[str, str]:
    return {
        **os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PANEL_V2_WS": str(ws_dir),
        "PANEL_V2_DATA_DIR": str(data_dir), "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2"), "PANEL_V2_PAPER_DIR": str(data_dir / "panel_v2/paper"),
        "PANEL_V2_LIVE_QUOTES": "1" if enable_live_quotes else "0", "PANEL_V2_NOTIFY_DISABLE": os.environ.get("PANEL_V2_NOTIFY_DISABLE", "1"),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description="panel-v2 一键开箱前台启动器（Web + 盘中刷新 + 盘后日更）")
    for flag, kw in (("--demo", {"action": "store_true"}), ("--demo-dir", {}), ("--reuse-demo", {"action": "store_true"}),
                     ("--ws", {}), ("--data-dir", {}), ("--host", {"default": "127.0.0.1"}), ("--port", {"type": int, "default": 8810}),
                     ("--init", {"action": "store_true"}), ("--no-live", {"action": "store_true"}), ("--live-interval", {"type": float, "default": 60.0}),
                     ("--no-daily", {"action": "store_true"}), ("--daily-at", {"default": "16:15"}), ("--no-dragon", {"action": "store_true"}),
                     ("--dragon-at", {"default": "22:15"}), ("--no-weekly", {"action": "store_true"}), ("--weekly-at", {"default": "20:00"}),
                     ("--no-browser", {"action": "store_true"}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(flag, **kw)
    args, py = ap.parse_args(argv), sys.executable
    if args.demo:
        ws_dir = resolve_path(args.demo_dir, (Path(tempfile.gettempdir()) / "panel_demo_ws").resolve())
        data_dir, enable_live, enable_daily, enable_dragon, enable_weekly = ws_dir / "data", False, False, False, False
    else:
        ws_dir = resolve_path(args.ws or os.environ.get("PANEL_V2_WS"), ROOT)
        data_dir, enable_live, enable_daily = resolve_path(args.data_dir, ws_dir / "data"), not args.no_live, not args.no_daily
        enable_dragon = enable_daily and (not args.no_dragon)
        enable_weekly = enable_daily and (not args.no_weekly) and (not _is_production_workspace(ws_dir, data_dir))

    panel_dir, url = data_dir / "panel", f"http://{args.host}:{args.port}/v2/"
    print(f"{'=' * 60}\npanel-v2 启动器 · 模式={'DEMO' if args.demo else 'REAL'}\n  工作区   : {ws_dir}\n  数据目录 : {data_dir}\n  访问地址 : {url}\n"
          f"  盘中刷新 : {'开启（交易日 09:25-15:05 每 %.0fs）' % args.live_interval if enable_live else '关闭'}\n"
          f"  盘后日更 : {'开启（交易日 %s 自动跑 daily_update.py）' % args.daily_at if enable_daily else '关闭'}\n"
          f"  龙队穿透 : {'开启（交易日 %s 自动跑 dragon_penetration_build.py --update-today）' % args.dragon_at if enable_dragon else '关闭'}\n"
          f"  板块周更 : {'开启（周日 %s 自动跑 board_weekly.py，仅成分股）' % args.weekly_at if enable_weekly else '关闭'}\n{'=' * 60}", flush=True)
    if args.dry_run:
        print("[start_panel] --dry-run：以上配置已校验，未启动任何子进程。")
        return 0
    if args.demo:
        if not (args.reuse_demo and (ws_dir / ".panel_demo_marker.json").is_file()):
            print(f"[start_panel] 正在生成全 19 插件 DEMO 工作区：{ws_dir} ...", flush=True)
            if (r := subprocess.run([py, str(SEED_DEMO_PY), "--out", str(ws_dir)], cwd=str(ROOT))).returncode != 0:
                print("[start_panel] seed_demo.py 失败，终止启动。", file=sys.stderr)
                return r.returncode
    else:
        if args.init:
            print("[start_panel] --init：正在运行首日完整数据更新（daily_update.py）...", flush=True)
            subprocess.run([py, str(DAILY_UPDATE_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)], cwd=str(ROOT))
        elif not (data_dir / "amv_board.db").is_file():
            print("[start_panel] 提示：当前数据目录尚无 amv_board.db。\n  · 首次真实拉数：python tools/start_panel.py --init\n  · 零配置体验  ：python tools/start_panel.py --demo", flush=True)
        if BOOTSTRAP_PY.is_file():
            boot = [py, "-X", "utf8", str(BOOTSTRAP_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
            subprocess.run([*boot, "--offline"], cwd=str(ROOT))
            if enable_live:
                threading.Thread(target=lambda: subprocess.run([*boot, "--enrich"], cwd=str(ROOT)), daemon=True, name="panel_bootstrap_enrich").start()
        refresh_light_snapshots(panel_dir, mode="live")

    env, stop_event, child_procs, child_lock = build_launch_env(ws_dir, data_dir, enable_live_quotes=enable_live), threading.Event(), [], threading.Lock()

    def _run_managed(cmd: List[str]) -> int:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
        with child_lock:
            child_procs.append(proc)
        try:
            return proc.wait()
        finally:
            with child_lock:
                if proc in child_procs:
                    child_procs.remove(proc)

    spawn = lambda fn, name: threading.Thread(target=fn, daemon=True, name=name).start()
    if enable_live:
        interval = max(15.0, float(args.live_interval))
        def _live_worker() -> None:
            while not stop_event.is_set():
                if is_cn_trading_window():
                    try:
                        _run_managed([py, str(LIVE_COLLECTOR_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--once"])
                        refresh_light_snapshots(panel_dir, mode="live")
                    except Exception as exc:  # noqa: BLE001
                        print(f"[start_panel][live] 本轮异常（下轮重试）：{exc}", flush=True)
                stop_event.wait(interval if is_cn_trading_window() else 60.0)
        spawn(_live_worker, "panel_live_worker")
    if enable_daily:
        def _daily_worker() -> None:
            last_done = ""
            while not stop_event.is_set():
                now = now_sh()
                if should_trigger_daily(now, args.daily_at, last_done):
                    today = now.strftime("%Y-%m-%d")
                    print(f"[start_panel][daily] 到达 {args.daily_at}，开始自动执行 daily_update.py（{today}）...", flush=True)
                    rc = _run_managed([py, str(DAILY_UPDATE_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)])
                    last_done = today
                    refresh_light_snapshots(panel_dir, mode="postclose")
                    print(f"[start_panel][daily] 完成（exit={rc}）", flush=True)
                stop_event.wait(30.0)
        spawn(_daily_worker, "panel_daily_worker")
    if enable_dragon and DRAGON_BUILD_PY.is_file():
        def _dragon_worker() -> None:
            last_done, retry_date, retry_after = "", "", 0.0
            while not stop_event.is_set():
                now, now_ts = now_sh(), time.time()
                today = now.strftime("%Y-%m-%d")
                t_first = should_trigger_daily(now, args.dragon_at, last_done) and retry_date != today
                t_retry = (retry_date == today) and (last_done != today) and (now_ts >= retry_after)
                if t_first or t_retry:
                    print(f"[start_panel][dragon] {'补检' if t_retry else f'到达 {args.dragon_at}'}，执行 dragon_penetration_build.py --update-today（{today}）...", flush=True)
                    rc = _run_managed([py, "-X", "utf8", str(DRAGON_BUILD_PY), "--update-today", "--data-dir", str(data_dir)])
                    as_of = str(((read_json(data_dir / "panel_v2/intraday/dragon_penetration_latest.json") or {}).get("meta") or {}).get("as_of") or "")
                    if rc == 0 and as_of >= today:
                        last_done, retry_date = today, ""
                        print(f"[start_panel][dragon] 完成（exit={rc}, as_of={as_of}）", flush=True)
                    elif t_first:
                        retry_date, retry_after = today, now_ts + 1800.0
                        print(f"[start_panel][dragon] 当日尚未放数（exit={rc}, as_of={as_of or 'none'}），30 分钟后静默补检一次", flush=True)
                    else:
                        last_done, retry_date = today, ""
                        print(f"[start_panel][dragon] 补检仍未放数（exit={rc}, as_of={as_of or 'none'}），今日保留旧官档不造假", flush=True)
                stop_event.wait(30.0)
        spawn(_dragon_worker, "panel_dragon_worker")
    if enable_weekly and BOARD_WEEKLY_PY.is_file():
        def _weekly_worker() -> None:
            from tools import board_weekly as _bw
            last_done = ""
            while not stop_event.is_set():
                now = now_sh()
                if should_trigger_weekly(now, args.weekly_at, last_done):
                    today = now.strftime("%Y-%m-%d")
                    key_file = os.environ.get("HITHINK_KEY_FILE") or None
                    plan = _bw.resolve_board_weekly_plan(
                        data_dir=data_dir,
                        requested_source=None,
                        key_file=key_file,
                    )
                    if not plan.allowed:
                        last_done = today
                        print(f"[start_panel][weekly] 已跳过（{today}）：{plan.reason}", flush=True)
                    else:
                        print(f"[start_panel][weekly] 到达周日 {args.weekly_at}，执行 board_weekly.py（{today}, source={plan.board_source}）...", flush=True)
                        cmd = [py, "-X", "utf8", str(BOARD_WEEKLY_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--board-source", plan.board_source]
                        if plan.board_source == "ths" and key_file:
                            cmd.extend(["--ths-key-file", key_file])
                        rc = _run_managed(cmd)
                        last_done = today
                        print(f"[start_panel][weekly] 完成（exit={rc}）", flush=True)
                stop_event.wait(30.0)
        spawn(_weekly_worker, "panel_weekly_worker")
    if not args.no_browser:
        spawn(lambda: (time.sleep(2.0), webbrowser.open(url)), "panel_open_browser")

    web_proc = subprocess.Popen([py, "-m", "uvicorn", "app.core.main:app", "--host", args.host, "--port", str(args.port)], cwd=str(ROOT), env=env)
    with child_lock:
        child_procs.append(web_proc)

    def _shutdown(*_args: Any) -> None:
        stop_event.set()
        with child_lock:
            for p in list(child_procs):
                try:
                    p.terminate()
                except Exception:  # noqa: BLE001
                    pass

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _shutdown)
        except Exception:  # noqa: BLE001
            pass
    try:
        return int(web_proc.wait() or 0)
    except KeyboardInterrupt:
        print("\n[start_panel] 收到 Ctrl+C，正在优雅关闭所有子任务...", flush=True)
        _shutdown()
        return 0
    finally:
        stop_event.set()
        with child_lock:
            for p in list(child_procs):
                if p.poll() is None:
                    try:
                        p.terminate()
                        p.wait(timeout=3.0)
                    except Exception:  # noqa: BLE001
                        try:
                            p.kill()
                        except Exception:  # noqa: BLE001
                            pass


if __name__ == "__main__":
    raise SystemExit(main())
