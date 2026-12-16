# -*- coding: utf-8 -*-
"""tools/build_valuation_peg.py · 独立便携版 PEG 估值仪表盘入口（与 peg_dashboard.py 同源）。"""
from __future__ import annotations

import argparse, contextlib, os, subprocess, sys, time
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools._common import TZ_SH, default_data_dir, default_ws, now_sh, utf8_stdout  # noqa: E402

PEG_SCRIPT = ROOT / "tools" / "peg" / "peg_dashboard.py"
WS_DEFAULT, DATA_DIR_DEFAULT = default_ws(), default_data_dir()

def _load_peg_module():
    from tools.peg import peg_dashboard  # noqa: PLC0415
    return peg_dashboard

def _build_offline_payload_and_html(ws: Path, ddir: Path, cache_dir: Path, score_path: Path) -> tuple[Dict[str, Any], str]:
    peg = _load_peg_module()
    peg.set_cache_dir(str(cache_dir))
    if isinstance(cached := peg.load_latest_cache(), dict) and cached.get("pool"):
        cached = {**cached, "meta": {**(cached.get("meta") or {}), "cache_mode": True, "cache_date": (cached.get("generated") or {}).get("date", "未知")}}
        cached.setdefault("reports", [])
        with contextlib.suppress(Exception):
            peg.attach_scores(cached, str(score_path) if score_path.is_file() else None)
        return cached, peg.render_html(cached)
    now = now_sh()
    empty: Dict[str, Any] = {
        "generated": {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M:%S"), "weekday": "周" + "一二三四五六日"[now.weekday()]},
        "meta": {"report_period": "待首次联网刷新", "report_period_short": "待刷新", "report_basis": "点击顶栏「刷新数据」拉取 ELTDX 财务/行情/一致预期与估值分位", "sources": ["ELTDX 财务与F10摘要", "ELTDX 实时行情", "ELTDX F10机构一致预期"], "candidate_limit": 120, "exclude_financial": True, "excluded": {"st_delisted": 0, "suspended": 0}, "industry_quota": 10, "peg_metrics": {"n_triple": 0, "spearman_1y_cagr": None, "consistent_n": 0}, "quantile": {"threshold": None, "n_selected": 0, "n_valid": 0, "quantile": 0.20}, "neutral": {}, "cache_mode": True, "cache_date": "尚未拉取", "degraded": True, "health": {"首次冷启动": "待刷新（请点击右上角「刷新数据」）"}, "score": {"ok": False, "reason": "待首次联网刷新后自动关联六维打分"}},
        "pool": [], "market": {"idx": [], "width": None}, "news": [], "notices": [], "reports": [], "klines": {}, "revision": {"ok": False, "reason": "待首次联网刷新后建立快照库"},
    }
    return empty, peg.render_html(empty)

def _build_offline_html(ws: Path, ddir: Path, cache_dir: Path, score_path: Path) -> str:
    return _build_offline_payload_and_html(ws, ddir, cache_dir, score_path)[1]

def build_valuation_html(ws_dir: Path, data_dir: Path, *, out_path: Optional[Path] = None, offline: bool = False, dry_run: bool = False, candidates: int = 120, log=print) -> Path:
    t0, ws, ddir = time.time(), Path(ws_dir).expanduser().resolve(), Path(data_dir).expanduser().resolve()
    peg_base = ws / "夏天-activity" / "工具" / "peg"
    target = Path(out_path).expanduser().resolve() if out_path else (peg_base / "output" / "peg_dashboard.html")
    cache_dir, score_path = peg_base / "cache", ddir / "panel_v2" / "score" / "latest.json"
    if not offline and not dry_run and PEG_SCRIPT.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PANEL_V2_WS": str(ws), "PANEL_V2_DATA_DIR": str(ddir), "PANEL_V2_OUT_DIR": str(ddir / "panel_v2"), "PANEL_PEG_CACHE_DIR": str(cache_dir)}
        cmd = [sys.executable, "-X", "utf8", str(PEG_SCRIPT), "--candidates", str(max(20, int(candidates))), "--out", str(target), "--cache-dir", str(cache_dir), *(["--score", str(score_path)] if score_path.is_file() else [])]
        try:
            proc = subprocess.run(cmd, cwd=str(PEG_SCRIPT.parent), env=env, timeout=280, check=False)
            if proc.returncode == 0 and target.is_file() and target.stat().st_size > 10000:
                log(f"[build_valuation_peg] 生成完成 -> {target} ({target.stat().st_size // 1024} KB, {time.time() - t0:.1f}s)")
                return target
        except Exception as exc:  # noqa: BLE001
            log(f"[build_valuation_peg] 联网生成异常（{type(exc).__name__}: {exc}），回退离线渲染")
    payload, html_doc = _build_offline_payload_and_html(ws, ddir, cache_dir, score_path)
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".html.tmp")
        tmp.write_text(html_doc, encoding="utf-8")
        tmp.replace(target)
        with contextlib.suppress(Exception):
            _load_peg_module().write_latest_json(payload, str(target))
    log(f"[build_valuation_peg] 同源模板渲染完成 -> {target} (offline={offline}, {len(html_doc) // 1024} KB, {time.time() - t0:.2f}s)")
    return target

def main(argv=None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description="生成与本地版同源的 PEG 估值选股仪表盘")
    for flag, kw in (("--ws", {"default": str(WS_DEFAULT)}), ("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--out", {"default": None}), ("--candidates", {"type": int, "default": 120}), ("--offline", {"action": "store_true"}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(flag, **kw)
    a = ap.parse_args(argv)
    build_valuation_html(Path(a.ws), Path(a.data_dir), out_path=Path(a.out) if a.out else None, offline=a.offline, dry_run=a.dry_run, candidates=a.candidates)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
