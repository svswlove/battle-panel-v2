# -*- coding: utf-8 -*-
"""tools/build_valuation_peg.py · 独立便携版 PEG 估值仪表盘入口（与本地版 peg_dashboard.py 完全同源）。

职责：
  - 在线模式（`--offline` 未设，由估值页「刷新数据」或 `daily_update.py` 触发）：
    直接调用 `tools/peg/peg_dashboard.py`（东财业绩报表 + 腾讯实时行情 + 同花顺机构一致预期），
    输出与本地版 100% 一致的完整交互式「PEG 估值选股仪表盘 · 低估成长股雷达」至
    `{ws}/夏天-activity/工具/peg/output/peg_dashboard.html`，缓存持久化到
    `{ws}/夏天-activity/工具/peg/cache`（热更新不丢）。
  - 离线/冷启模式（`--offline`，如 `bootstrap_standalone.py` 秒开引导，或无网兜底）：
    优先复用 `{ws}/夏天-activity/工具/peg/cache/peg_data_*.json` 经 `peg_dashboard.render_html` 渲染；
    若尚无缓存，则用同一套 `peg_dashboard.render_html` 渲染空态壳，提示点击顶栏「刷新数据」拉取完整 PEG 雷达。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
PEG_SCRIPT = ROOT / "tools" / "peg" / "peg_dashboard.py"
WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")
TZ_SH = dt.timezone(dt.timedelta(hours=8))


def _load_peg_module():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.peg import peg_dashboard  # noqa: PLC0415
    return peg_dashboard


def _build_offline_payload_and_html(ws: Path, ddir: Path, cache_dir: Path, score_path: Path) -> tuple[Dict[str, Any], str]:
    peg = _load_peg_module()
    peg.set_cache_dir(str(cache_dir))
    cached = peg.load_latest_cache()
    if isinstance(cached, dict) and cached.get("pool"):
        cached = dict(cached)
        cached["meta"] = dict(cached.get("meta") or {})
        cached["meta"]["cache_mode"] = True
        cached["meta"]["cache_date"] = (cached.get("generated") or {}).get("date", "未知")
        cached.setdefault("reports", [])
        try:
            peg.attach_scores(cached, str(score_path) if score_path.is_file() else None)
        except Exception:  # noqa: BLE001
            pass
        return cached, peg.render_html(cached)

    now = dt.datetime.now(TZ_SH)
    empty_data: Dict[str, Any] = {
        "generated": {
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "weekday": "周" + "一二三四五六日"[now.weekday()],
        },
        "meta": {
            "report_period": "待首次联网刷新",
            "report_period_short": "待刷新",
            "report_basis": "点击顶栏「刷新数据」拉取 ELTDX 财务/行情/一致预期与估值分位",
            "sources": ["ELTDX 财务与F10摘要", "ELTDX 实时行情", "ELTDX F10机构一致预期"],
            "candidate_limit": 120,
            "exclude_financial": True,
            "excluded": {"st_delisted": 0, "suspended": 0},
            "industry_quota": 10,
            "peg_metrics": {"n_triple": 0, "spearman_1y_cagr": None, "consistent_n": 0},
            "quantile": {"threshold": None, "n_selected": 0, "n_valid": 0, "quantile": 0.20},
            "neutral": {},
            "cache_mode": True,
            "cache_date": "尚未拉取",
            "degraded": True,
            "health": {"首次冷启动": "待刷新（请点击右上角「刷新数据」）"},
            "score": {"ok": False, "reason": "待首次联网刷新后自动关联六维打分"},
        },
        "pool": [],
        "market": {"idx": [], "width": None},
        "news": [],
        "notices": [],
        "reports": [],
        "klines": {},
        "revision": {"ok": False, "reason": "待首次联网刷新后建立快照库"},
    }
    return empty_data, peg.render_html(empty_data)


def _build_offline_html(ws: Path, ddir: Path, cache_dir: Path, score_path: Path) -> str:
    _, html_doc = _build_offline_payload_and_html(ws, ddir, cache_dir, score_path)
    return html_doc


def build_valuation_html(
    ws_dir: Path,
    data_dir: Path,
    *,
    out_path: Optional[Path] = None,
    offline: bool = False,
    dry_run: bool = False,
    candidates: int = 120,
    log=print,
) -> Path:
    t0 = time.time()
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    peg_base = ws / "夏天-activity" / "工具" / "peg"
    target = Path(out_path).expanduser().resolve() if out_path else (peg_base / "output" / "peg_dashboard.html")
    cache_dir = peg_base / "cache"
    score_path = ddir / "panel_v2" / "score" / "latest.json"

    if not offline and not dry_run and PEG_SCRIPT.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PANEL_V2_WS"] = str(ws)
        env["PANEL_V2_DATA_DIR"] = str(ddir)
        env["PANEL_V2_OUT_DIR"] = str(ddir / "panel_v2")
        env["PANEL_PEG_CACHE_DIR"] = str(cache_dir)
        cmd = [
            sys.executable, "-X", "utf8", str(PEG_SCRIPT),
            "--candidates", str(max(20, int(candidates))),
            "--out", str(target),
            "--cache-dir", str(cache_dir),
        ]
        if score_path.is_file():
            cmd.extend(["--score", str(score_path)])
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(PEG_SCRIPT.parent),
                env=env,
                timeout=280,
                check=False,
            )
            if proc.returncode == 0 and target.is_file() and target.stat().st_size > 10000:
                log(f"[build_valuation_peg] 完整 PEG 仪表盘生成完成 -> {target} ({target.stat().st_size // 1024} KB, {time.time() - t0:.1f}s)")
                return target
            log(f"[build_valuation_peg] 联网生成退出码={proc.returncode}，回退至同款模板缓存/空态渲染")
        except Exception as exc:  # noqa: BLE001
            log(f"[build_valuation_peg] 联网生成异常（{type(exc).__name__}: {exc}），回退至同款模板缓存/空态渲染")

    payload, html_doc = _build_offline_payload_and_html(ws, ddir, cache_dir, score_path)
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".html.tmp")
        tmp.write_text(html_doc, encoding="utf-8")
        tmp.replace(target)
        try:
            peg = _load_peg_module()
            peg.write_latest_json(payload, str(target))
        except Exception:  # noqa: BLE001
            pass
    log(f"[build_valuation_peg] 同源模板渲染完成 -> {target} (offline={offline}, {len(html_doc) // 1024} KB, {time.time() - t0:.2f}s)")
    return target


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="生成与本地版同源的 PEG 估值选股仪表盘（peg_dashboard.html）")
    ap.add_argument("--ws", default=str(WS_DEFAULT))
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--candidates", type=int, default=120)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    build_valuation_html(
        Path(args.ws),
        Path(args.data_dir),
        out_path=Path(args.out) if args.out else None,
        offline=args.offline,
        dry_run=args.dry_run,
        candidates=args.candidates,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
