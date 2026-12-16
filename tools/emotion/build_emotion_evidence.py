# -*- coding: utf-8 -*-
"""emotion 插件 · 离线证据导出（CLI，与页面同源 source.build_payload）。"""
from __future__ import annotations

import argparse
import importlib.util as _ilu
import sys
from pathlib import Path
from typing import Any, Dict

_ROOT = Path(__file__).resolve().parents[2]
_PLUGIN_DIR = _ROOT / "app" / "plugins" / "emotion"
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.core import paths  # noqa: E402
from tools._common import ro_connect, write_json_atomic  # noqa: E402


def _load_sibling(name: str):
    try:
        return __import__(f"app.plugins.emotion.{name}", fromlist=[name])
    except Exception:  # noqa: BLE001
        spec = _ilu.spec_from_file_location(f"_panel_v2_emotion_{name}_cli", _PLUGIN_DIR / f"{name}.py")
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载 {name}")
        mod = _ilu.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod


source = _load_sibling("source")


def open_db():
    path = paths.db_path("track_pool.db")
    if path is None or not Path(path).is_file():
        raise SystemExit(f"track_pool.db 不在只读白名单或不存在: {path}")
    conn = ro_connect(Path(path).resolve(), row_factory=True)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _fmt(v: Any, digits: int = 2) -> str:
    return "—" if v is None else (f"{v:.{digits}f}" if isinstance(v, float) else str(v))


def print_today(payload: Dict[str, Any]) -> None:
    today = payload.get("today") or {}
    print(f"== 数据日 {payload.get('asof')} · 样本 {payload.get('n_trade_dates') or 0} 个交易日（收盘口径）· 窗口 {payload.get('window') or 0} 日 ==")
    print(f"总分 {today.get('score') or 0.0:.2f}  档位 {today.get('band')}   |  规则 stage={today.get('stage')}")
    print(f"stage_note: {today.get('stage_note') or ''}\n" + "-" * 78)
    print(f"{'因子':<14} {'原始值':>12} {'阈值/基准':>12} {'加减分':>8} {'参与':>6}")
    for f in today.get("factors") or []:
        raw = f.get("raw")
        if isinstance(raw, dict):
            raw = f"dt {_fmt(raw.get('dt'), 0)} / zt {_fmt(raw.get('zt'), 0)}"
        print(f"{str(f.get('label')):<14} {_fmt(raw, 4):>12} {_fmt(f.get('threshold'), 4):>12} {_fmt(f.get('points')):>8} {'是' if f.get('participated') else '否':>6}  {f.get('note') or ''}")
    print("-" * 78)
    print(f"基准 {payload.get('base_score') or 0.0:.1f} + 各因子 = {today.get('score') or 0.0:.2f}（clamp 0–100）")
    hist = payload.get("history") or []
    if hist:
        vals = sorted(p["score"] for p in hist)
        n = len(vals)
        q = lambda p: vals[min(n - 1, max(0, int(round(p * (n - 1)))))]
        print(f"\n近 {n} 日分数分布：min {vals[0]:.2f} / q25 {q(0.25):.2f} / q50 {q(0.5):.2f} / q75 {q(0.75):.2f} / max {vals[-1]:.2f} / mean {sum(vals) / n:.2f}")
        counts: Dict[str, int] = {}
        for p in hist:
            counts[p["band"]] = counts.get(p["band"], 0) + 1
        print("档位分布：" + "  ".join(f"{k} {counts[k]}" for k in ("亢奋", "偏热", "中性", "偏冷", "冰点") if k in counts))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60, help="曲线窗口（交易日）")
    ap.add_argument("--no-save", action="store_true", help="只打印，不写证据 JSON")
    args = ap.parse_args()
    conn = open_db()
    try:
        payload = source.build_payload(conn, history_days=args.days)
    finally:
        conn.close()
    print_today(payload)
    if not args.no_save:
        target = Path(paths.OUT_DIR) / "emotion" / f"evidence_{payload.get('asof') or 'unknown'}.json"
        write_json_atomic(target, payload, indent=1)
        print(f"\n证据已落盘：{target}（{target.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
