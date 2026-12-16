# -*- coding: utf-8 -*-
"""独立便携版后台状态快照与轻量底座生成器（纯标准库）。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")
TZ_SH = dt.timezone(dt.timedelta(hours=8))
PRODUCER = "tools/build_ops_snapshot.py"


def _now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def _atomic_write_json(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json_opt(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _is_trading(now: dt.datetime) -> bool:
    return now.weekday() < 5 and (9 * 60 + 25) <= (now.hour * 60 + now.minute) <= (15 * 60 + 5)


def ensure_light_base_files(panel_dir: Path, *, now: Optional[dt.datetime] = None) -> None:
    t = now or _now_sh()
    date_s, asof = t.strftime("%Y-%m-%d"), t.strftime("%Y-%m-%d %H:%M:%S")
    meta = lambda dt_, **kw: {"schema_version": "1.0.0", "document_type": dt_, **kw}

    defaults = {
        "watchlist.json": {"meta": meta("watchlist", generated_at=asof, producer=PRODUCER), "groups": [{"id": "default", "name": "默认自选"}], "items": []},
        "selection_pool.json": {"meta": meta("selection_pool", generated_at=asof), "date": date_s, "items": []},
        "selection_filter.json": {"meta": meta("selection_filter", updated_at=asof)},
        "alert_plan_persistent.json": {"meta": meta("alert_plan_persistent", updated_at=asof), "plans": []},
    }
    for fn, payload in defaults.items():
        if not (panel_dir / fn).is_file():
            _atomic_write_json(panel_dir / fn, payload)

    wl_items = _read_json_opt(panel_dir / "watchlist.json").get("items") or []
    focus_items = [{"code": str(it["code"]), "name": str(it.get("name") or it["code"]), "source": "watchlist"} for it in wl_items if isinstance(it, dict) and it.get("code")]
    if not (panel_dir / "focus_levels.json").is_file() or focus_items:
        _atomic_write_json(panel_dir / "focus_levels.json", {"meta": meta("focus_levels", generated_at=asof, producer=PRODUCER), "date": date_s, "items": focus_items})

    _atomic_write_json(panel_dir / "dashboard.json", {
        "meta": meta("dashboard", trade_date=date_s, generated_at=asof, producer=PRODUCER),
        "engine": {"status": "running", "mode": "standalone"}, "account": {"total_asset": 0.0, "cash": 0.0, "market_value": 0.0},
        "positions": [], "orders_today": [], "environment": {}, "alerts": [], "risk_locks": [],
        "executor": {"status": "paper"}, "watchdog": {"ok": True},
    })
    _atomic_write_json(panel_dir / "alert_todo.json", {
        "meta": meta("alert_todo", trade_date=date_s, generated_at=asof, producer=PRODUCER),
        "date": date_s, "updated_at": asof, "mode": "snapshot", "phase": "TRADING" if _is_trading(t) else "CLOSED", "alerts": [], "todos": [],
    })


def build_ops_snapshot(
    ws_dir: Path, data_dir: Path, panel_dir: Optional[Path] = None, *, dry_run: bool = False, log=print,
) -> Dict[str, Any]:
    ws, ddir = Path(ws_dir).expanduser().resolve(), Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    now = _now_sh()
    date_s, asof, now_ts = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M:%S"), time.time()
    if not dry_run:
        ensure_light_base_files(pdir, now=now)

    arts = _read_json_opt(ROOT / "config" / "panel_artifacts.json").get("artifacts") or {}
    freshness: List[Dict[str, Any]] = []
    ok_n = missing_n = 0
    for key in sorted(arts):
        ent = arts.get(key)
        if not isinstance(ent, dict) or not ent.get("path"):
            continue
        rel_path, label, tier = str(ent["path"]), str(ent.get("label") or key), str(ent.get("tier") or "normal")
        prod = ent.get("producer") if isinstance(ent.get("producer"), dict) else {}
        p = (ddir / rel_path[5:]) if rel_path.startswith("data/") else (ws / rel_path)
        base = {"key": key, "label": label, "cadence": str(prod.get("cadence") or "daily"), "source": rel_path, "tier": tier}
        if p.is_file():
            st = p.stat()
            mtime_s = dt.datetime.fromtimestamp(st.st_mtime, TZ_SH).strftime("%Y-%m-%d %H:%M:%S")
            ok_n += 1
            freshness.append({**base, "state": "新鲜", "latest": mtime_s[:10], "exists": True, "status": "ok", "mtime": mtime_s, "age_s": max(0, int(now_ts - st.st_mtime)), "size": int(st.st_size)})
        else:
            missing_n += 1
            freshness.append({**base, "state": "待更新" if tier == "critical" else "未知", "latest": None, "exists": False, "status": "missing", "mtime": None, "age_s": None, "size": 0})

    doc: Dict[str, Any] = {
        "meta": {"schema_version": "1.0.0", "document_type": "ops_status", "trade_date": date_s, "generated_at": asof, "updated_at": asof, "producer": PRODUCER, "mode": "standalone", "registry_ok": True, "in_session": _is_trading(now)},
        "summary": {"ok": True, "mode": "standalone", "artifacts_ok": ok_n, "artifacts_missing": missing_n, "note": f"便携独立模式托管中（已就绪 {ok_n} 项契约产物，缺失 {missing_n} 项）"},
        "daemons": [{"id": "D-BP-01", "group": "桌面管家", "name": "panel-8810", "title": "作战面板 Web 内核", "status": "活", "ok": True, "signal": asof, "watchdog": "BattlePanel 托管", "desc": "由 BattlePanel.exe 桌面管家单进程托管"}],
        "tasks": [{"id": "T-BP-01", "group": "盘后数据链", "name": "BattlePanel_DailyUpdate", "title": "每日盘后数据链 (daily_update.py)", "status": "成功", "ok": True, "last_run": asof, "last_result": 0, "next_run": "交易日 16:15", "desc": "交易日 16:15 自动触发，或在托盘/引导页手动触发"}],
        "freshness": freshness,
    }
    if not dry_run:
        _atomic_write_json(pdir / "ops_status.json", doc)
    log(f"[ops_snap] 已写 {pdir / 'ops_status.json'}（产物就绪 {ok_n} / 缺失 {missing_n}）")
    return doc


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="独立便携版后台状态快照生成器")
    ap.add_argument("--ws", default=str(WS_DEFAULT))
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--panel-dir", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    build_ops_snapshot(Path(args.ws), Path(args.data_dir), Path(args.panel_dir) if args.panel_dir else None, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
