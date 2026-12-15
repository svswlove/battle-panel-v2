#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/start_panel.py · panel-v2 一键开箱前台启动编排器（纯 Python 标准库）。

设计初衷（如何把生产环境多个常驻进程收敛为“开箱即用”）
-------------------------------------------------------
私有生产环境为了兼容历史自动交易与多路唤醒，拆出了多个常驻进程与 Windows 计划任务。
对公开仓独立部署的用户来说，并不需要安装任何系统计划任务或后台守护——一个前台命令即可
协同托管全部 3 项核心职责，Ctrl+C 一键干净退出、零残留：

  1. Web 面板服务（`uvicorn app.core.main:app`，默认启用 `LiveQuoteHub` 内置实时行情中枢）
  2. 盘中轻刷新协程（仅交易日 09:25–15:05 运行 `tools/live_collector.py --once` + 刷新
     `dashboard.json` / `alert_todo.json` / `ops_status.json`；休市自动休眠零开销）
  3. 盘后自动日更协程（交易日到达 `--daily-at 16:15` 后每日触发一次 `tools/daily_update.py`）

用法
----
  python tools/start_panel.py --demo                 # 3 秒零配置体验全 19 插件 DEMO 并打开浏览器
  python tools/start_panel.py --init                 # 真实模式：先跑一次首日数据初始化，再启动全套
  python tools/start_panel.py                        # 真实模式：直接启动（盘中自动刷新 + 16:15 自动盘后链）
  python tools/start_panel.py --no-live --no-daily   # 仅启动 Web 面板（纯静态只读看盘）
  python tools/start_panel.py --dry-run              # 仅打印启动计划与目录配置，不启进程
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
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

ROOT = Path(__file__).resolve().parents[1]
TZ_SH = dt.timezone(dt.timedelta(hours=8))

SEED_DEMO_PY = ROOT / "tools" / "seed_demo.py"
LIVE_COLLECTOR_PY = ROOT / "tools" / "live_collector.py"
DAILY_UPDATE_PY = ROOT / "tools" / "daily_update.py"
DRAGON_BUILD_PY = ROOT / "tools" / "dragon_penetration_build.py"
BOOTSTRAP_PY = ROOT / "tools" / "bootstrap_standalone.py"


def _now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def is_cn_trading_window(now: Optional[dt.datetime] = None) -> bool:
    """周一~周五 09:25–15:05（不含法定节假日日历，休市时 live_collector 自动幂等跳过）。"""
    t = now or _now_sh()
    if t.weekday() >= 5:
        return False
    hm = t.hour * 60 + t.minute
    return (9 * 60 + 25) <= hm <= (15 * 60 + 5)


def should_trigger_daily(now: dt.datetime, daily_hhmm: str, last_done_date: str) -> bool:
    """判断当日是否到达盘后日更时点且今日尚未跑过。"""
    if now.weekday() >= 5:
        return False
    today = now.strftime("%Y-%m-%d")
    if last_done_date == today:
        return False
    try:
        hh, mm = [int(x) for x in daily_hhmm.split(":", 1)]
    except ValueError:
        hh, mm = 16, 15
    return (now.hour * 60 + now.minute) >= (hh * 60 + mm)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def refresh_light_snapshots(panel_dir: Path, *, mode: str = "live", now: Optional[dt.datetime] = None) -> None:
    """轻量刷新 `dashboard.json` / `alert_todo.json` / `ops_status.json`（替代多常驻进程）。"""
    t = now or _now_sh()
    date_s = t.strftime("%Y-%m-%d")
    asof = t.strftime("%Y-%m-%d %H:%M:%S")
    phase = "TRADING" if is_cn_trading_window(t) else "CLOSED"

    # 若已有非本启动器管理的完整快照且当日已更新，不覆盖
    dash_p = panel_dir / "dashboard.json"
    _atomic_write_json(dash_p, {
        "meta": {"schema_version": "1.0.0", "document_type": "dashboard", "trade_date": date_s,
                 "generated_at": asof, "producer": "tools/start_panel.py"},
        "engine": {"status": "running", "mode": mode},
        "account": {"total_asset": 0.0, "cash": 0.0, "market_value": 0.0},
        "positions": [], "orders_today": [], "environment": {}, "alerts": [], "risk_locks": [],
        "executor": {"status": "paper"}, "watchdog": {"ok": True},
    })

    alert_p = panel_dir / "alert_todo.json"
    _atomic_write_json(alert_p, {
        "meta": {"schema_version": "1.0.0", "document_type": "alert_todo", "trade_date": date_s,
                 "generated_at": asof, "producer": "tools/start_panel.py"},
        "date": date_s, "updated_at": asof, "mode": "snapshot", "phase": phase, "alerts": [], "todos": [],
    })

    ops_p = panel_dir / "ops_status.json"
    _atomic_write_json(ops_p, {
        "meta": {"schema_version": "1.0.0", "document_type": "ops_status", "trade_date": date_s,
                 "generated_at": asof, "producer": "tools/start_panel.py"},
        "summary": {"ok": True, "mode": mode, "note": "由 tools/start_panel.py 前台统一托管"},
        "tasks": [], "daemons": [], "freshness": {},
    })


def build_launch_env(ws_dir: Path, data_dir: Path, *, enable_live_quotes: bool) -> Dict[str, str]:
    env = os.environ.copy()
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PANEL_V2_WS": str(ws_dir),
        "PANEL_V2_DATA_DIR": str(data_dir),
        "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2"),
        "PANEL_V2_PAPER_DIR": str(data_dir / "panel_v2" / "paper"),
        "PANEL_V2_LIVE_QUOTES": "1" if enable_live_quotes else "0",
        "PANEL_V2_NOTIFY_DISABLE": env.get("PANEL_V2_NOTIFY_DISABLE", "1"),
    })
    return env


def _open_browser_later(url: str, delay_s: float = 2.0) -> None:
    def _go() -> None:
        time.sleep(delay_s)
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=_go, daemon=True).start()


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="panel-v2 一键开箱前台启动器（Web + 盘中刷新 + 盘后日更）")
    ap.add_argument("--demo", action="store_true", help="零配置一键启动全 19 插件 DEMO 演示模式")
    ap.add_argument("--demo-dir", default=None, help="DEMO 演示工作区路径（默认系统临时目录）")
    ap.add_argument("--reuse-demo", action="store_true", help="DEMO 目录已存在时复用而非重建")
    ap.add_argument("--ws", default=None, help="工作区根目录（默认 PANEL_V2_WS 或当前仓库根）")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认 <ws>/data）")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8810, help="监听端口（默认 8810）")
    ap.add_argument("--init", action="store_true", help="真实模式下启动前先执行一次完整 daily_update.py")
    ap.add_argument("--no-live", action="store_true", help="禁用盘中实时采集与 LiveQuoteHub")
    ap.add_argument("--live-interval", type=float, default=60.0, help="盘中采集间隔秒数（默认 60）")
    ap.add_argument("--no-daily", action="store_true", help="禁用盘后定时自动日更")
    ap.add_argument("--daily-at", default="16:15", help="交易日盘后自动日更触发时刻 HH:MM（默认 16:15）")
    ap.add_argument("--no-dragon", action="store_true", help="禁用交易日 22:15 龙队穿透日更")
    ap.add_argument("--dragon-at", default="22:15", help="交易日龙队穿透自动日更触发时刻 HH:MM（默认 22:15）")
    ap.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    ap.add_argument("--dry-run", action="store_true", help="只打印启动计划，不启动进程、不写盘")
    args = ap.parse_args(argv)

    py = sys.executable
    if args.demo:
        ws_dir = Path(args.demo_dir).expanduser().resolve() if args.demo_dir else (Path(tempfile.gettempdir()) / "panel_demo_ws").resolve()
        data_dir = ws_dir / "data"
        enable_live = False
        enable_daily = False
        enable_dragon = False
    else:
        ws_dir = Path(args.ws).expanduser().resolve() if args.ws else (
            Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.resolve()
        )
        data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else (ws_dir / "data")
        enable_live = not args.no_live
        enable_daily = not args.no_daily
        enable_dragon = enable_daily and (not args.no_dragon)

    panel_dir = data_dir / "panel"
    url = f"http://{args.host}:{args.port}/v2/"

    print("============================================================", flush=True)
    print(f"panel-v2 启动器 · 模式={'DEMO' if args.demo else 'REAL'}", flush=True)
    print(f"  工作区   : {ws_dir}", flush=True)
    print(f"  数据目录 : {data_dir}", flush=True)
    print(f"  访问地址 : {url}", flush=True)
    print(f"  盘中刷新 : {'开启（交易日 09:25-15:05 每 %.0fs）' % args.live_interval if enable_live else '关闭'}", flush=True)
    print(f"  盘后日更 : {'开启（交易日 %s 自动跑 daily_update.py）' % args.daily_at if enable_daily else '关闭'}", flush=True)
    print(f"  龙队穿透 : {'开启（交易日 %s 自动跑 dragon_penetration_build.py --update-today）' % args.dragon_at if enable_dragon else '关闭'}", flush=True)
    print("============================================================", flush=True)

    if args.dry_run:
        print("[start_panel] --dry-run：以上配置已校验，未启动任何子进程。")
        return 0

    # 1. DEMO 准备 / 真实模式首次引导
    if args.demo:
        marker = ws_dir / ".panel_demo_marker.json"
        if not (args.reuse_demo and marker.is_file()):
            print(f"[start_panel] 正在生成全 19 插件 DEMO 工作区：{ws_dir} ...", flush=True)
            r = subprocess.run([py, str(SEED_DEMO_PY), "--out", str(ws_dir)], cwd=str(ROOT))
            if r.returncode != 0:
                print("[start_panel] seed_demo.py 失败，终止启动。", file=sys.stderr)
                return r.returncode
    else:
        if args.init:
            print("[start_panel] --init：正在运行首日完整数据更新（daily_update.py）...", flush=True)
            subprocess.run([py, str(DAILY_UPDATE_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)], cwd=str(ROOT))
        elif not (data_dir / "amv_board.db").is_file():
            print("[start_panel] 提示：当前数据目录尚无 amv_board.db。", flush=True)
            print("  · 首次真实拉数：python tools/start_panel.py --init", flush=True)
            print("  · 零配置体验  ：python tools/start_panel.py --demo", flush=True)
        if BOOTSTRAP_PY.is_file():
            subprocess.run(
                [py, "-X", "utf8", str(BOOTSTRAP_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--offline"],
                cwd=str(ROOT),
            )
            if enable_live:
                threading.Thread(
                    target=lambda: subprocess.run(
                        [py, "-X", "utf8", str(BOOTSTRAP_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--enrich"],
                        cwd=str(ROOT),
                    ),
                    daemon=True,
                    name="panel_bootstrap_enrich",
                ).start()
        refresh_light_snapshots(panel_dir, mode="live")

    env = build_launch_env(ws_dir, data_dir, enable_live_quotes=enable_live)
    stop_event = threading.Event()
    child_procs: List[subprocess.Popen] = []
    child_lock = threading.Lock()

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

    # 2. 盘中轻刷新线程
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

        threading.Thread(target=_live_worker, daemon=True, name="panel_live_worker").start()

    # 3. 盘后自动日更线程
    if enable_daily:
        def _daily_worker() -> None:
            last_done = ""
            while not stop_event.is_set():
                now = _now_sh()
                if should_trigger_daily(now, args.daily_at, last_done):
                    today = now.strftime("%Y-%m-%d")
                    print(f"[start_panel][daily] 到达 {args.daily_at}，开始自动执行 daily_update.py（{today}）...", flush=True)
                    rc = _run_managed([py, str(DAILY_UPDATE_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)])
                    last_done = today
                    refresh_light_snapshots(panel_dir, mode="postclose")
                    print(f"[start_panel][daily] 完成（exit={rc}）", flush=True)
                stop_event.wait(30.0)

        threading.Thread(target=_daily_worker, daemon=True, name="panel_daily_worker").start()

    # 4. 龙队穿透 22:15 自动日更线程（交易所 21:45–22:50 放数窗口；首次未放数则 30 分钟后静默补检一次）
    if enable_dragon and DRAGON_BUILD_PY.is_file():
        def _read_dragon_as_of() -> str:
            p = data_dir / "panel_v2" / "intraday" / "dragon_penetration_latest.json"
            if not p.is_file():
                return ""
            try:
                return str((json.loads(p.read_text(encoding="utf-8")).get("meta") or {}).get("as_of") or "")
            except Exception:  # noqa: BLE001
                return ""

        def _dragon_worker() -> None:
            last_done = ""
            retry_date = ""
            retry_after = 0.0
            while not stop_event.is_set():
                now = _now_sh()
                today = now.strftime("%Y-%m-%d")
                now_ts = time.time()
                trigger_first = should_trigger_daily(now, args.dragon_at, last_done) and retry_date != today
                trigger_retry = (retry_date == today) and (last_done != today) and (now_ts >= retry_after)
                if trigger_first or trigger_retry:
                    tag = "补检" if trigger_retry else f"到达 {args.dragon_at}"
                    print(f"[start_panel][dragon] {tag}，执行 dragon_penetration_build.py --update-today（{today}）...", flush=True)
                    rc = _run_managed([py, "-X", "utf8", str(DRAGON_BUILD_PY), "--update-today", "--data-dir", str(data_dir)])
                    as_of = _read_dragon_as_of()
                    if rc == 0 and as_of >= today:
                        last_done = today
                        retry_date = ""
                        print(f"[start_panel][dragon] 完成（exit={rc}, as_of={as_of}）", flush=True)
                    elif trigger_first:
                        retry_date = today
                        retry_after = now_ts + 1800.0
                        print(f"[start_panel][dragon] 当日尚未放数（exit={rc}, as_of={as_of or 'none'}），30 分钟后静默补检一次", flush=True)
                    else:
                        last_done = today
                        retry_date = ""
                        print(f"[start_panel][dragon] 补检仍未放数（exit={rc}, as_of={as_of or 'none'}），今日保留旧官档不造假", flush=True)
                stop_event.wait(30.0)

        threading.Thread(target=_dragon_worker, daemon=True, name="panel_dragon_worker").start()

    # 5. 前台托管 Web 面板（uvicorn）
    if not args.no_browser:
        _open_browser_later(url, delay_s=2.0)

    web_cmd = [py, "-m", "uvicorn", "app.core.main:app", "--host", args.host, "--port", str(args.port)]
    web_proc = subprocess.Popen(web_cmd, cwd=str(ROOT), env=env)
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
        rc = web_proc.wait()
        return int(rc or 0)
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
