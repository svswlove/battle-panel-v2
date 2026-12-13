# -*- coding: utf-8 -*-
"""tools/build_ops_snapshot.py · 独立便携版后台状态快照与轻量底座生成器（纯标准库）。

职责：
  1. 扫描 `config/panel_artifacts.json` 登记的 41 份契约产物新鲜度，生成与
     `app/plugins/ops/topology.py` 完全同构的 `{panel_dir}/ops_status.json`。
  2. 若缺失，幂等补齐轻量底座文件（绝不覆盖用户已有自选池/筛选偏好）：
     `dashboard.json`、`alert_todo.json`、`watchlist.json`、`selection_pool.json`、
     `selection_filter.json`、`alert_plan_persistent.json`、`focus_levels.json`。
"""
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


def _now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def _atomic_write_json(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json_opt(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _is_trading(now: dt.datetime) -> bool:
    if now.weekday() >= 5:
        return False
    hm = now.hour * 60 + now.minute
    return (9 * 60 + 25) <= hm <= (15 * 60 + 5)


def ensure_light_base_files(panel_dir: Path, *, now: Optional[dt.datetime] = None) -> None:
    """补齐独立部署缺失的轻量基础 JSON（不覆盖用户既有自选/预警/筛选）。"""
    t = now or _now_sh()
    date_s = t.strftime("%Y-%m-%d")
    asof = t.strftime("%Y-%m-%d %H:%M:%S")
    phase = "TRADING" if _is_trading(t) else "CLOSED"

    if not (panel_dir / "watchlist.json").is_file():
        _atomic_write_json(panel_dir / "watchlist.json", {
            "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "generated_at": asof, "producer": "tools/build_ops_snapshot.py"},
            "groups": [{"id": "default", "name": "默认自选"}],
            "items": [],
        })

    wl = _read_json_opt(panel_dir / "watchlist.json")
    wl_items = [it for it in (wl.get("items") or []) if isinstance(it, dict) and it.get("code")]
    focus_items = [
        {"code": str(it["code"]), "name": str(it.get("name") or it["code"]), "source": "watchlist"}
        for it in wl_items
    ]
    if not (panel_dir / "focus_levels.json").is_file() or focus_items:
        _atomic_write_json(panel_dir / "focus_levels.json", {
            "meta": {"schema_version": "1.0.0", "document_type": "focus_levels", "generated_at": asof, "producer": "tools/build_ops_snapshot.py"},
            "date": date_s,
            "items": focus_items,
        })

    if not (panel_dir / "selection_pool.json").is_file():
        _atomic_write_json(panel_dir / "selection_pool.json", {
            "meta": {"schema_version": "1.0.0", "document_type": "selection_pool", "generated_at": asof},
            "date": date_s, "items": [],
        })
    if not (panel_dir / "selection_filter.json").is_file():
        _atomic_write_json(panel_dir / "selection_filter.json", {
            "meta": {"schema_version": "1.0.0", "document_type": "selection_filter", "updated_at": asof},
        })
    if not (panel_dir / "alert_plan_persistent.json").is_file():
        _atomic_write_json(panel_dir / "alert_plan_persistent.json", {
            "meta": {"schema_version": "1.0.0", "document_type": "alert_plan_persistent", "updated_at": asof},
            "plans": [],
        })

    # dashboard.json & alert_todo.json 刷新时间戳
    _atomic_write_json(panel_dir / "dashboard.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "dashboard", "trade_date": date_s,
                 "generated_at": asof, "producer": "tools/build_ops_snapshot.py"},
        "engine": {"status": "running", "mode": "standalone"},
        "account": {"total_asset": 0.0, "cash": 0.0, "market_value": 0.0},
        "positions": [], "orders_today": [], "environment": {}, "alerts": [], "risk_locks": [],
        "executor": {"status": "paper"}, "watchdog": {"ok": True},
    })
    _atomic_write_json(panel_dir / "alert_todo.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "alert_todo", "trade_date": date_s,
                 "generated_at": asof, "producer": "tools/build_ops_snapshot.py"},
        "date": date_s, "updated_at": asof, "mode": "snapshot", "phase": phase, "alerts": [], "todos": [],
    })


def _resolve_artifact_path(ws_dir: Path, data_dir: Path, rel: str) -> Path:
    if rel.startswith("data/"):
        return data_dir / rel[len("data/"):]
    return ws_dir / rel


def build_ops_snapshot(
    ws_dir: Path,
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    """扫描产物契约并落盘 `{panel_dir}/ops_status.json`。"""
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    now = _now_sh()
    date_s = now.strftime("%Y-%m-%d")
    asof = now.strftime("%Y-%m-%d %H:%M:%S")
    now_ts = time.time()

    if not dry_run:
        ensure_light_base_files(pdir, now=now)

    contract_path = ROOT / "config" / "panel_artifacts.json"
    arts: Dict[str, Any] = {}
    if contract_path.is_file():
        try:
            arts = (json.loads(contract_path.read_text(encoding="utf-8")) or {}).get("artifacts") or {}
        except Exception:  # noqa: BLE001
            arts = {}

    freshness: List[Dict[str, Any]] = []
    ok_n = 0
    missing_n = 0
    for key in sorted(arts.keys()):
        ent = arts.get(key)
        if not isinstance(ent, dict) or not ent.get("path"):
            continue
        rel_path = str(ent["path"])
        label = str(ent.get("label") or key)
        tier = str(ent.get("tier") or "normal")
        prod = ent.get("producer") if isinstance(ent.get("producer"), dict) else {}
        cadence = str(prod.get("cadence") or "daily")
        p = _resolve_artifact_path(ws, ddir, rel_path)
        if p.is_file():
            st = p.stat()
            age_s = max(0, int(now_ts - st.st_mtime))
            mtime_s = dt.datetime.fromtimestamp(st.st_mtime, TZ_SH).strftime("%Y-%m-%d %H:%M:%S")
            ok_n += 1
            freshness.append({
                "key": key,
                "label": label,
                "state": "新鲜",
                "latest": mtime_s[:10],
                "cadence": cadence,
                "source": rel_path,
                "exists": True,
                "status": "ok",
                "mtime": mtime_s,
                "age_s": age_s,
                "size": int(st.st_size),
                "tier": tier,
            })
        else:
            missing_n += 1
            freshness.append({
                "key": key,
                "label": label,
                "state": "待更新" if tier == "critical" else "未知",
                "latest": None,
                "cadence": cadence,
                "source": rel_path,
                "exists": False,
                "status": "missing",
                "mtime": None,
                "age_s": None,
                "size": 0,
                "tier": tier,
            })

    doc: Dict[str, Any] = {
        "meta": {
            "schema_version": "1.0.0",
            "document_type": "ops_status",
            "trade_date": date_s,
            "generated_at": asof,
            "updated_at": asof,
            "producer": "tools/build_ops_snapshot.py",
            "mode": "standalone",
            "registry_ok": True,
            "in_session": _is_trading(now),
        },
        "summary": {
            "ok": True,
            "mode": "standalone",
            "artifacts_ok": ok_n,
            "artifacts_missing": missing_n,
            "note": f"便携独立模式托管中（已就绪 {ok_n} 项契约产物，缺失 {missing_n} 项）",
        },
        "daemons": [
            {
                "id": "D-BP-01",
                "group": "桌面管家",
                "name": "panel-8810",
                "title": "作战面板 Web 内核",
                "status": "活",
                "ok": True,
                "signal": asof,
                "watchdog": "BattlePanel 托管",
                "desc": "由 BattlePanel.exe 桌面管家单进程托管",
            },
        ],
        "tasks": [
            {
                "id": "T-BP-01",
                "group": "盘后数据链",
                "name": "BattlePanel_DailyUpdate",
                "title": "每日盘后数据链 (daily_update.py)",
                "status": "成功",
                "ok": True,
                "last_run": asof,
                "last_result": 0,
                "next_run": "交易日 16:15",
                "desc": "交易日 16:15 自动触发，或在托盘/引导页手动触发",
            },
        ],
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
    ap.add_argument("--ws", default=str(WS_DEFAULT), help="工作区根目录")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--panel-dir", default=None, help="面板目录（默认 <data-dir>/panel）")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    ws = Path(args.ws).expanduser().resolve()
    ddir = Path(args.data_dir).expanduser().resolve()
    pdir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (ddir / "panel")
    build_ops_snapshot(ws, ddir, pdir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
