# -*- coding: utf-8 -*-
"""tools/seed_starter_docs.py · 概念追踪与每日复盘首跑引导种子（绝不覆盖已有用户文档）。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")
TZ_SH = dt.timezone(dt.timedelta(hours=8))
REVIEW_FNAME_RE = re.compile(r"^日复盘 (\d{4})-(\d{2})-(\d{2})\.md$")
UNSAFE_SLUG_RE = re.compile(r'[/\\:*?"<>|]+')
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _read_json_opt(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _safe_slug(name: str) -> str:
    return UNSAFE_SLUG_RE.sub("_", str(name or "").strip()).strip(".") or "主线概念"


def _weekday_cn(date_iso: str) -> str:
    try:
        return WEEKDAYS[dt.date.fromisoformat(date_iso[:10]).weekday()]
    except ValueError:
        return "交易日"


def _extract_top_sectors(panel_dir: Path, names_map: Dict[str, str]) -> Tuple[str, List[Dict[str, Any]]]:
    ml = _read_json_opt(panel_dir / "amv_mainline_v3_latest.json")
    asof = str((ml.get("meta") or {}).get("asof") or "")
    boards: List[Dict[str, Any]] = []
    by_code = ml.get("by_code") if isinstance(ml.get("by_code"), dict) else {}
    for bcode, rec in by_code.items():
        if not isinstance(rec, dict):
            continue
        targets: List[str] = []
        for ld in (rec.get("leaders") or rec.get("u40_leaders") or rec.get("core_mids") or [])[:4]:
            if isinstance(ld, dict):
                c6 = str(ld.get("code6") or ld.get("code") or "").split(".")[0].zfill(6)
                nm = str(names_map.get(c6) or ld.get("name") or c6)
                if nm and nm not in targets:
                    targets.append(nm)
        boards.append({"code": str(bcode), "name": str(rec.get("name") or bcode), "grade": str(rec.get("grade") or "B"),
                       "score": float(rec.get("total_score") or rec.get("score") or 0.0), "pct": rec.get("pct"), "targets": targets})
    boards.sort(key=lambda x: -x["score"])
    if not boards:
        st = _read_json_opt(panel_dir / "sector_temp_latest.json")
        asof = asof or str(st.get("date") or "")
        for rec in (st.get("sectors") or st.get("rows") or [])[:10]:
            if isinstance(rec, dict) and rec.get("name"):
                boards.append({"code": str(rec.get("code") or ""), "name": str(rec["name"]), "grade": "A",
                               "score": float(rec.get("temp") or rec.get("score") or 60.0), "pct": rec.get("pct"), "targets": []})
    return (asof or dt.datetime.now(TZ_SH).strftime("%Y-%m-%d"))[:10], boards


def seed_concept_docs(ws_dir: Path, data_dir: Path, panel_dir: Path, *, dry_run: bool = False, log=print) -> bool:
    cdir = ws_dir / "夏天-activity" / "概念追踪"
    master = cdir / "概念与催化总表.md"
    if master.is_file():
        return False
    names_raw = _read_json_opt(data_dir / "stock_names.json")
    asof, boards = _extract_top_sectors(panel_dir, names_raw.get("names") if isinstance(names_raw.get("names"), dict) else {})
    active = boards[:4] or [{"code": "", "name": "首日主线待Agent梳理", "grade": "A", "score": 70.0, "pct": None, "targets": []}]
    watch = boards[4:8] if len(boards) > 4 else active[:2]
    active_rows, chain_rows, details = [], [], []
    for b in active:
        slug = _safe_slug(b["name"])
        stage = "主升 · 首日自动入池" if b["grade"] == "S" else "催化 · 首日自动入池"
        tgt = " / ".join(b["targets"][:3]) if b["targets"] else "—"
        active_rows.append(f"| [{b['name']}](./{slug}/概况.md) | {stage} | 盘面主线（{b['grade']}级 · {b['score']:.1f}分） | 待Agent评估 | {asof} | 结合最新政策/财报催化验证 | {tgt} |")
        chain_rows.append(f"| {b['name']} | 上游材料/设备（待补充） | {'核心标的（' + tgt + '）' if b['targets'] else '待Agent补充中游标的'} | 下游应用场景（待补充） |")
        details.append((slug, b))
    watch_rows = [
        f"| {b['name']} | {(b['name'] + ' ' + b['code']).strip()} | "
        f"多{('（' + format(float(b['pct']), '+.2f') + '%）') if b.get('pct') is not None else ''} | 等待 AI Agent 补充催化评估 |"
        for b in watch
    ]
    master_md = (
        f"# 概念与催化总表\n\n最后更新：{asof}\n\n"
        "> 本表由 BattlePanel 首日基于当日 0AMV 主线雷达自动初始化，可由 AI Agent 读取 `app/examples/agent_skills/battle-panel/SKILL.md` 持续维护。\n\n"
        "## 活跃概念（首日自动入池 · 可交由 AI Agent 维护）\n\n"
        "| 概念 | 当前阶段 | 逻辑类型 | 持续性 | 最近更新 | 下一个验证节点 | 核心标的 |\n|---|---|---|---|---|---|---|\n"
        + "\n".join(active_rows) + "\n\n## 观察池（待催化确认）\n\n"
        "| 方向 | AMV 参照板块（THS） | AMV 多空 | 待验证问题 |\n|---|---|---|---|\n"
        + "\n".join(watch_rows) + "\n\n## 产业链链位映射\n\n| 概念 | 上游 | 本环节 | 下游 |\n|---|---|---|---|\n"
        + "\n".join(chain_rows) + "\n\n## 已归档\n\n| 概念 | 说明 |\n|---|---|\n| 初始占位归档 | 概念退潮后移入留档 |\n"
    )
    if dry_run:
        log(f"[starter_docs] dry-run：将生成 {master}")
        return True
    cdir.mkdir(parents=True, exist_ok=True)
    master.write_text(master_md, encoding="utf-8")
    for slug, b in details:
        dpath = cdir / slug / "概况.md"
        dpath.parent.mkdir(parents=True, exist_ok=True)
        dpath.write_text(
            f"# {b['name']} · 概念概况\n\n- **入池日期**：{asof}\n- **0AMV 主线等级**：{b['grade']} 级（综合分 {b['score']:.1f}）\n"
            f"- **当前核心标的**：{'、'.join(b['targets']) if b['targets'] else '待补充'}\n\n"
            "## 催化逻辑与跟踪要点\n\n本文件由 BattlePanel 首日自动生成，可由 AI Agent 结合 `SKILL.md` 持续补充。\n",
            encoding="utf-8",
        )
    log(f"[starter_docs] 已生成初始概念知识库：{master}（{len(active)} 个活跃概念）")
    return True


def seed_review_doc(ws_dir: Path, data_dir: Path, panel_dir: Path, *, dry_run: bool = False, log=print) -> bool:
    rdir = ws_dir / "夏天-activity" / "每日复盘"
    if rdir.is_dir() and any(REVIEW_FNAME_RE.match(fn) for fn in os.listdir(rdir)):
        return False
    names_raw = _read_json_opt(data_dir / "stock_names.json")
    regime, cap, sel = (_read_json_opt(panel_dir / f) for f in ("amv_regime_latest.json", "position_cap_latest.json", "selection_latest.json"))
    asof, boards = _extract_top_sectors(panel_dir, names_raw.get("names") if isinstance(names_raw.get("names"), dict) else {})
    trade_date = str(regime.get("date") or sel.get("date") or asof or dt.datetime.now(TZ_SH).strftime("%Y-%m-%d"))[:10]
    state = str(regime.get("state") or "观察")
    cap_v = cap.get("final_pct") if cap.get("final_pct") is not None else (cap.get("cap_pct") if cap.get("cap_pct") is not None else cap.get("position_cap"))
    cap_pct = f"{float(cap_v):.0f}%" if isinstance(cap_v, (int, float)) else (cap_v or "—")
    hits_n = ((sel.get("stats") or {}).get("hits")) or 0
    sec_table = "\n".join(
        f"| {i} | {b['name']} | {b['grade']}级 | {b['score']:.1f} | "
        f"{(format(float(b['pct']), '+.2f') + '%') if b.get('pct') is not None else '—'} | {b['targets'][0] if b['targets'] else '—'} |"
        for i, b in enumerate(boards[:6], 1)
    ) or "| 1 | 暂无主线数据 | — | — | — | — |"
    md = (
        f"# 日复盘 {trade_date}（{_weekday_cn(trade_date)} · 大盘{state} · 首日真实数据简报）\n\n"
        f"> **数据时点**：{trade_date} 盘后收盘\n> **口径**：本地 0AMV 双轨 + 0AMV 主线雷达 v3（首日自动引导版）\n"
        f"> **指令**：当前大盘状态「{state}」，参考仓位上限 {cap_pct}\n\n"
        "> 后续每日盘后可点击「选股 / 复盘」页右上角 **「✨ AI 复盘 / 提示词」** 一键直出或复制契约给 AI（契约源：`app/examples/agent_skills/battle-panel/references/daily-review.md`）。\n\n"
        f"## 一、大盘状态与仓位闸门\n\n| 维度 | 当前读数 | 说明 |\n|---|---|---|\n"
        f"| 全A 0AMV 状态 | {state} | 来源 `data/panel/amv_regime_latest.json` |\n"
        f"| 参考仓位上限 | {cap_pct} | 来源 `data/panel/position_cap_latest.json` |\n"
        f"| 当日公开选股命中 | {hits_n} 只 | 来源 `data/panel/selection_latest.json` |\n\n"
        f"## 二、板块轮动（0AMV 主线雷达 Top 6）\n\n| 排名 | 板块名称 | 主线评级 | 综合得分 | 当日涨跌 | 代表龙头 |\n|---|---|---|---|---|---|\n{sec_table}\n"
    )
    target = rdir / f"日复盘 {trade_date}.md"
    if dry_run:
        log(f"[starter_docs] dry-run：将生成 {target}")
        return True
    rdir.mkdir(parents=True, exist_ok=True)
    target.write_text(md, encoding="utf-8")
    log(f"[starter_docs] 已生成首日引导复盘：{target}")
    return True


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="概念追踪与每日复盘首跑引导文档生成器")
    ap.add_argument("--ws", default=str(WS_DEFAULT))
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--panel-dir", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    ws, ddir = Path(args.ws).expanduser().resolve(), Path(args.data_dir).expanduser().resolve()
    pdir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (ddir / "panel")
    seed_concept_docs(ws, ddir, pdir, dry_run=args.dry_run)
    seed_review_doc(ws, ddir, pdir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
