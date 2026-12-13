# -*- coding: utf-8 -*-
"""tools/seed_starter_docs.py · 概念追踪与每日复盘首跑真实数据引导种子（纯标准库，绝不覆盖已有用户文档）。

职责：
  1. 若 `{ws}/夏天-activity/概念追踪/概念与催化总表.md` 不存在，读取当日真实
     `amv_mainline_v3_latest.json` / `sector_temp_latest.json` + `stock_names.json`，
     按 `docs/CONTENT_SPEC.md` §2 契约生成初始四分区概念总表与对应 `{概念名}/概况.md`。
  2. 若 `{ws}/夏天-activity/每日复盘/` 下尚无任何合法 `日复盘 YYYY-MM-DD.md` 文件，读取当日真实
     `amv_regime_latest.json`、`position_cap_latest.json`、`review_six_cells_latest.json`、
     `amv_mainline_v3_latest.json`、`selection_latest.json`，生成首份真实数据盘后简报，
     并内嵌《如何让你的 AI Agent 自动写每日复盘与维护概念追踪》实操指南。
"""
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
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _safe_slug(name: str) -> str:
    s = UNSAFE_SLUG_RE.sub("_", str(name or "").strip()).strip(".")
    return s or "主线概念"


def _weekday_cn(date_iso: str) -> str:
    try:
        d = dt.date.fromisoformat(date_iso[:10])
        return WEEKDAYS[d.weekday()]
    except ValueError:
        return "交易日"


def _extract_top_sectors(panel_dir: Path, names_map: Dict[str, str]) -> Tuple[str, List[Dict[str, Any]]]:
    ml = _read_json_opt(panel_dir / "amv_mainline_v3_latest.json")
    asof = str((ml.get("meta") or {}).get("asof") or "")
    boards: List[Dict[str, Any]] = []
    by_code = ml.get("by_code") if isinstance(ml.get("by_code"), dict) else {}
    if by_code:
        for bcode, rec in by_code.items():
            if not isinstance(rec, dict):
                continue
            name = str(rec.get("name") or bcode)
            score = float(rec.get("total_score") or rec.get("score") or 0.0)
            grade = str(rec.get("grade") or "B")
            pct = rec.get("pct")
            leaders_raw = rec.get("leaders") or rec.get("u40_leaders") or rec.get("core_mids") or []
            targets: List[str] = []
            for ld in leaders_raw[:4]:
                if isinstance(ld, dict):
                    c6 = str(ld.get("code6") or ld.get("code") or "").split(".")[0].zfill(6)
                    nm = str(names_map.get(c6) or ld.get("name") or c6)
                    if nm and nm not in targets:
                        targets.append(nm)
            boards.append({
                "code": str(bcode), "name": name, "grade": grade, "score": score,
                "pct": pct, "targets": targets,
            })
        boards.sort(key=lambda x: -x["score"])
    if not boards:
        st = _read_json_opt(panel_dir / "sector_temp_latest.json")
        asof = asof or str(st.get("date") or "")
        for rec in (st.get("sectors") or st.get("rows") or [])[:10]:
            if isinstance(rec, dict) and rec.get("name"):
                boards.append({
                    "code": str(rec.get("code") or ""),
                    "name": str(rec["name"]),
                    "grade": "A",
                    "score": float(rec.get("temp") or rec.get("score") or 60.0),
                    "pct": rec.get("pct"),
                    "targets": [],
                })
    if not asof:
        asof = dt.datetime.now(TZ_SH).strftime("%Y-%m-%d")
    return asof[:10], boards


def seed_concept_docs(ws_dir: Path, data_dir: Path, panel_dir: Path, *, dry_run: bool = False, log=print) -> bool:
    cdir = ws_dir / "夏天-activity" / "概念追踪"
    master = cdir / "概念与催化总表.md"
    if master.is_file():
        return False

    names_raw = _read_json_opt(data_dir / "stock_names.json")
    names_map = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else {}
    asof, boards = _extract_top_sectors(panel_dir, names_map)

    active_boards = boards[:4] if boards else [
        {"code": "", "name": "首日主线待Agent梳理", "grade": "A", "score": 70.0, "pct": None, "targets": []}
    ]
    watch_boards = boards[4:8] if len(boards) > 4 else active_boards[:2]

    active_rows: List[str] = []
    chain_rows: List[str] = []
    detail_specs: List[Tuple[str, Dict[str, Any]]] = []
    for b in active_boards:
        slug = _safe_slug(b["name"])
        stage = "主升 · 首日自动入池" if b["grade"] == "S" else "催化 · 首日自动入池"
        tgt_txt = " / ".join(b["targets"][:3]) if b["targets"] else "—"
        active_rows.append(
            f"| [{b['name']}](./{slug}/概况.md) | {stage} | 盘面主线（{b['grade']}级 · {b['score']:.1f}分） | 待Agent评估 | {asof} | 结合最新政策/财报催化验证 | {tgt_txt} |"
        )
        mid_txt = f"核心标的（{' / '.join(b['targets'][:3])}）" if b["targets"] else "待Agent补充产业链中游标的"
        chain_rows.append(f"| {b['name']} | 上游材料/设备（待补充） | {mid_txt} | 下游应用场景（待补充） |")
        detail_specs.append((slug, b))

    watch_rows: List[str] = []
    for b in watch_boards:
        sec_ref = f"{b['name']} {b['code']}".strip()
        pct_str = f"（{float(b['pct']):+.2f}%）" if b.get("pct") is not None else ""
        watch_rows.append(f"| {b['name']} | {sec_ref} | 多{pct_str} | 等待你的 AI Agent 补充催化与持续性评估 |")

    master_md = f"""# 概念与催化总表

最后更新：{asof}

> 本表由 BattlePanel 首日基于当日真实 0AMV 主线雷达自动初始化，供「概念追踪」页面开箱即用。
> 内测阶段只需在桌面引导页点击「一键复制 AI 自动安装提示词」，或将 `app/examples/agent_skills/battle-panel/SKILL.md` 交给你的 AI Agent（Claude Code / Cursor / Antigravity / Codex），AI 即可自动安装本技能并结合每日快讯与盘面数据维护本表与各概念 `概况.md`（详见 `app/docs/AI_AGENT_SKILLS_GUIDE.md`）。

## 活跃概念（首日自动入池 · 可交由 AI Agent 维护）

| 概念 | 当前阶段 | 逻辑类型 | 持续性 | 最近更新 | 下一个验证节点 | 核心标的 |
|---|---|---|---|---|---|---|
{chr(10).join(active_rows)}

## 观察池（待催化确认）

| 方向 | AMV 参照板块（THS） | AMV 多空 | 待验证问题 |
|---|---|---|---|
{chr(10).join(watch_rows)}

## 产业链链位映射

| 概念 | 上游 | 本环节 | 下游 |
|---|---|---|---|
{chr(10).join(chain_rows)}

## 已归档

| 概念 | 说明 |
|---|---|
| 初始占位归档 | 当概念退潮结束时，由你或你的 AI Agent 移入本表留档 |
"""
    if dry_run:
        log(f"[starter_docs] dry-run：将生成 {master}")
        return True

    cdir.mkdir(parents=True, exist_ok=True)
    master.write_text(master_md, encoding="utf-8")
    for slug, b in detail_specs:
        dpath = cdir / slug / "概况.md"
        dpath.parent.mkdir(parents=True, exist_ok=True)
        tgts = "、".join(b["targets"]) if b["targets"] else "待补充"
        dpath.write_text(
            f"# {b['name']} · 概念概况\n\n"
            f"- **入池日期**：{asof}\n"
            f"- **0AMV 主线等级**：{b['grade']} 级（综合分 {b['score']:.1f}）\n"
            f"- **当前核心标的**：{tgts}\n\n"
            f"## 催化逻辑与跟踪要点\n\n"
            f"本文件由 BattlePanel 首日自动生成。你可以直接编辑，或让你的 AI Agent 读取 "
            f"`app/examples/agent_skills/battle-panel/SKILL.md` 自动补充政策/产业催化、核心标的与风险点。\n",
            encoding="utf-8",
        )
    log(f"[starter_docs] 已生成初始概念知识库：{master}（{len(active_boards)} 个活跃概念）")
    return True


def seed_review_doc(ws_dir: Path, data_dir: Path, panel_dir: Path, *, dry_run: bool = False, log=print) -> bool:
    rdir = ws_dir / "夏天-activity" / "每日复盘"
    if rdir.is_dir():
        for fn in os.listdir(rdir):
            if REVIEW_FNAME_RE.match(fn):
                return False

    names_raw = _read_json_opt(data_dir / "stock_names.json")
    names_map = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else {}
    regime = _read_json_opt(panel_dir / "amv_regime_latest.json")
    cap = _read_json_opt(panel_dir / "position_cap_latest.json")
    six = _read_json_opt(panel_dir / "review_six_cells_latest.json")
    sel = _read_json_opt(panel_dir / "selection_latest.json")
    asof, boards = _extract_top_sectors(panel_dir, names_map)

    trade_date = str(regime.get("date") or sel.get("date") or asof or dt.datetime.now(TZ_SH).strftime("%Y-%m-%d"))[:10]
    wd = _weekday_cn(trade_date)
    state = str(regime.get("state") or "观察")
    cap_v = cap.get("final_pct")
    if cap_v is None:
        cap_v = cap.get("cap_pct") if cap.get("cap_pct") is not None else cap.get("position_cap")
    cap_pct = f"{float(cap_v):.0f}%" if isinstance(cap_v, (int, float)) else (cap_v or "—")
    hits_n = ((sel.get("stats") or {}).get("hits")) or 0

    sec_lines: List[str] = []
    for idx, b in enumerate(boards[:6], 1):
        pct_s = f"{float(b['pct']):+.2f}%" if b.get("pct") is not None else "—"
        lead = b["targets"][0] if b["targets"] else "—"
        sec_lines.append(f"| {idx} | {b['name']} | {b['grade']}级 | {b['score']:.1f} | {pct_s} | {lead} |")
    sec_table = "\n".join(sec_lines) or "| 1 | 暂无主线数据 | — | — | — | — |"

    top_picks: List[str] = []
    for g in (sel.get("groups") or []):
        if g.get("key") == "精选Top30":
            for r in (g.get("rows") or [])[:6]:
                c6 = str(r.get("code6") or "")
                nm = str(names_map.get(c6) or r.get("name") or c6)
                sec_nm = str((r.get("sector") or {}).get("name") or "—")
                pct_v = r.get("pct")
                pct_s = f"{float(pct_v):+.2f}%" if pct_v is not None else "—"
                top_picks.append(f"| {nm} | {c6} | {sec_nm} | {r.get('sig') or '—'} | {pct_s} |")
            break
    picks_table = "\n".join(top_picks) or "| — | — | — | — | — |"

    md = f"""# 日复盘 {trade_date}（{wd} · 大盘{state} · 首日真实数据简报）

> **数据时点**：{trade_date} 盘后收盘
> **口径**：本地 0AMV 双轨 + 社区公开选股快照（首日自动引导版）
> **温度**：50°C 中性引导档（接入你的 AI Agent 后自动按情绪与恐慌分位定档）
> **指令**：当前大盘状态「{state}」，参考仓位上限 {cap_pct}

> 🎯 本篇复盘由 BattlePanel 首日根据你的本地真实数据自动生成，确保「复盘」页开箱即用。你可以直接让自己的 AI Agent（Claude Code / Cursor / Antigravity / Codex）读取内置 Skill 模板，每日盘后自动调用面板数据生成专属复盘，或把你自己原有的复盘 Markdown 放入目录直接渲染！

> 📌 **30 秒让你的 AI Agent 自动安装技能并接管每日复盘**：在桌面引导页（托盘右键 → 数据源与同花顺 Key → 打开引导中心）点击「一键复制 AI 自动安装提示词」，或直接把 `app/examples/agent_skills/battle-panel/SKILL.md` 发给你的 AI Agent，它会自动完成技能安装并学会读本地 `data/panel/*.json` 写出本文件。

## 一、大盘状态与仓位闸门

| 维度 | 当前读数 | 说明 |
|---|---|---|
| 全A 0AMV 状态 | {state} | 来源 `data/panel/amv_regime_latest.json` |
| 参考仓位上限 | {cap_pct} | 来源 `data/panel/position_cap_latest.json` |
| 当日公开选股命中 | {hits_n} 只 | 来源 `data/panel/selection_latest.json` |

## 二、板块轮动（0AMV 主线雷达 Top 6）

| 排名 | 板块名称 | 主线评级 | 综合得分 | 当日涨跌 | 代表龙头 |
|---|---|---|---|---|---|
{sec_table}

## 三、选股精选速览（点击个股名直达 K 线）

| 标的 | 代码 | 所属行业 | 触发信号 | 当日涨跌 |
|---|---|---|---|---|
{picks_table}

## 四、如何让你的 AI Agent 自动写复盘（契约与 Skill 指南）

1. **文件路径与命名红线（严格匹配）**：
   - 存放目录：`夏天-activity/每日复盘/`
   - 文件名格式：`日复盘 YYYY-MM-DD.md`（注意：`日复盘` 与日期之间**必须恰好一个半角空格**，不能多空格或全角空格；后缀小写 `.md`）。
2. **如何创建复盘 Skill**：
   - 仓库已内置统一的渐进式披露 Agent Skill：`app/examples/agent_skills/battle-panel/SKILL.md`（按需加载 `references/` 下的复盘/概念/数据参考文件，完整说明见 `app/docs/AI_AGENT_SKILLS_GUIDE.md`）。
   - 你可以直接在桌面引导页点击「一键复制 AI 自动安装提示词」发给你的 AI Agent，或直接对它说：「请读取 `app/examples/agent_skills/battle-panel/SKILL.md` 并按其中的自动安装流程安装为本地 Skill，然后根据当前 `data/panel/` 的最新数据为我生成今天的日复盘」。
3. **如何把你自己现有的复盘放进面板**：
   - 面板不强制章节结构！只要把你自己的 Markdown 复盘改名为 `日复盘 YYYY-MM-DD.md` 放进 `夏天-activity/每日复盘/`，首行写 `# 日复盘 YYYY-MM-DD（周X · 一句话总结）`，等待最多 30 秒刷新即可呈现报纸级排版；表格里的 `名称 600519` 还会自动变成可点击的历史分时 K 线入口！
   - 进阶联动：复盘明日盯盘位还可按 `references/daily-review.md` §6 输出至 `data/panel_v2/review/alert_drafts_latest.json`（≤3 条），在「预警」页顶部一键确认入库。
"""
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
    ap = argparse.ArgumentParser(description="概念追踪与每日复盘首跑引导文档生成器（不覆盖已有文件）")
    ap.add_argument("--ws", default=str(WS_DEFAULT), help="工作区根目录")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--panel-dir", default=None, help="面板目录（默认 <data-dir>/panel）")
    ap.add_argument("--dry-run", action="store_true", help="只检查不落盘")
    args = ap.parse_args(argv)

    ws = Path(args.ws).expanduser().resolve()
    ddir = Path(args.data_dir).expanduser().resolve()
    pdir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (ddir / "panel")
    seed_concept_docs(ws, ddir, pdir, dry_run=args.dry_run)
    seed_review_doc(ws, ddir, pdir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
