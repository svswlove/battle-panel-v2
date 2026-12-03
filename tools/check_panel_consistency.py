#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""面板产物一致性审计（只读）：核对 AMV 双轨 / 仓位上限 / 实时快照口径是否自洽。

铁律：
- 只读 `data/panel/*.json`。不连库、不写生产文件、不发 HTTP、不碰旧 8800/8002。
- 原生结论落 `<OUT_DIR>/consistency_result.json`（默认 `<WS>/data/panel_v2/`），报告落 `docs/consistency_report.md`。
- 提取不到数字或关键字段就标 UNPARSED，不猜、不用近似值顶替。
- 注：`battle_plan.json` 已于 2026-11-06 退役，A1–A6 / B2 / D1 / D2 对应判据作废。

检查项：
  B1  position_cap_latest.regime      ↔ amv_regime_latest.state
  C1  amv_live.(state_date/trade_date) ↔ amv_regime_latest.date（盘中同 state_date，盘后同 trade_date）
  C2  position_cap_latest.trade_date  ↔ amv_live.trade_date
  C3  position_cap_latest.trade_date  ↔ amv_regime_latest.date（盘后齐日；盘中 >= regime.date）

退出码：全 PASS = 0；任一 FAIL = 1；无 FAIL 但有 UNPARSED = 2。

用法：
    python tools/check_panel_consistency.py
    python tools/check_panel_consistency.py --data-dir <dir> --json <path> --md <path>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

TOOL_DIR = Path(__file__).resolve().parent
ROOT = TOOL_DIR.parent                      # panel-v2
DOCS_DIR = ROOT / "docs"
WS_DEFAULT = ROOT.parents[1] if len(ROOT.parents) >= 2 else ROOT.parent


def _resolve_out_dir() -> Path:
    raw = os.environ.get("PANEL_V2_OUT_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    ws = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else WS_DEFAULT
    return ws / "data" / "panel_v2"


DEFAULT_JSON = _resolve_out_dir() / "consistency_result.json"
DEFAULT_MD = DOCS_DIR / "consistency_report.md"

TOL = 1e-6                                   # 数值容差（任务口径）

PASS, FAIL, UNPARSED, SKIP, INFO = "PASS", "FAIL", "UNPARSED", "SKIP", "INFO"
EXIT_OK, EXIT_FAIL, EXIT_UNPARSED = 0, 1, 2


# ---------------------------------------------------------------- 数据目录

def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name)
    return Path(raw).expanduser().resolve() if raw else None


def resolve_panel_dir(explicit: str | None = None) -> Path:
    """数据目录推导，与 app/core/paths.py 同规则（不 import core，保持工具独立）。

    优先级：--data-dir > PANEL_V2_DATA_DIR > PANEL_V2_WS/data > <项目>/../data
    """
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p / "panel" if p.name != "panel" else p
    data_dir = _env_path("PANEL_V2_DATA_DIR")
    if data_dir:
        return data_dir / "panel"
    ws = _env_path("PANEL_V2_WS")
    if ws is None:
        ws = ROOT.parents[1] if len(ROOT.parents) >= 2 else ROOT.parent
    return ws / "data" / "panel"


def load_json(panel_dir: Path, name: str) -> tuple[dict[str, Any] | None, str | None]:
    path = panel_dir / f"{name}.json"
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None, f"文件不存在：{path}"
    except Exception as exc:  # noqa: BLE001
        return None, f"读取失败：{path}：{exc}"
    if not isinstance(data, dict):
        return None, f"顶层不是对象：{path}"
    return data, None


# ---------------------------------------------------------------- 检查项

def make_item(
    item_id: str,
    name: str,
    status: str,
    left_label: str,
    left_value: Any,
    right_label: str,
    right_value: Any,
    note: str = "",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "name": name,
        "status": status,
        "left": {"label": left_label, "value": left_value},
        "right": {"label": right_label, "value": right_value},
        "note": note,
    }


def check_cap_and_dates(
    regime: dict[str, Any],
    cap: dict[str, Any] | None,
    live: dict[str, Any] | None,
    missing: dict[str, str],
) -> list[dict[str, Any]]:
    """B1 + C1/C2/C3：仓位上限与 AMV 状态/日期不变量。"""
    items: list[dict[str, Any]] = []

    def skip(iid: str, name: str, reason: str) -> None:
        items.append(make_item(iid, name, SKIP, "", None, "", None, reason))

    # B1 cap.regime ↔ regime.state
    if cap is None:
        skip("B1", "position_cap.regime ↔ regime.state", missing.get("position_cap_latest", "position_cap_latest 不可用"))
    else:
        cap_regime = cap.get("regime")
        reg_state = regime.get("state")
        if cap_regime is None or reg_state is None:
            items.append(make_item("B1", "position_cap.regime ↔ regime.state", UNPARSED,
                                   "position_cap_latest.regime", cap_regime,
                                   "amv_regime_latest.state", reg_state, "字段缺失"))
        else:
            st = PASS if str(cap_regime) == str(reg_state) else FAIL
            items.append(make_item("B1", "position_cap.regime ↔ regime.state", st,
                                   "position_cap_latest.regime", cap_regime,
                                   "amv_regime_latest.state", reg_state))

    # C1 amv_live.(state_date / trade_date) ↔ amv_regime_latest.date
    if live is None:
        skip("C1", "amv_live ↔ regime.date", missing.get("amv_live", "amv_live 不可用"))
    else:
        state_date = str(live.get("state_date") or "")
        live_td = str(live.get("trade_date") or "")
        reg_date = str(regime.get("date") or "")
        if not state_date or not reg_date:
            items.append(make_item("C1", "amv_live ↔ regime.date", UNPARSED,
                                   "amv_live.state_date", state_date or None,
                                   "amv_regime_latest.date", reg_date or None, "字段缺失"))
        elif state_date == reg_date:
            items.append(make_item("C1", "amv_live ↔ regime.date", PASS,
                                   "amv_live.state_date", state_date,
                                   "amv_regime_latest.date", reg_date,
                                   "盘中：live.state_date 与上一收盘 regime.date 一致"))
        elif live_td and live_td == reg_date and state_date < live_td:
            items.append(make_item("C1", "amv_live ↔ regime.date", PASS,
                                   "amv_live.trade_date", live_td,
                                   "amv_regime_latest.date", reg_date,
                                   f"盘后：regime.date 已推进至收盘日（前收 state_date={state_date}）"))
        else:
            items.append(make_item("C1", "amv_live ↔ regime.date", FAIL,
                                   f"state={state_date}/td={live_td}", state_date,
                                   "amv_regime_latest.date", reg_date,
                                   "state_date 与 trade_date 均未对齐 regime.date"))

    # C2 cap.trade_date ↔ live.trade_date（盘中 live 已跳今日而 position_cap 仍为昨收时对齐 state_date）
    if cap is None or live is None:
        skip("C2", "position_cap.trade_date ↔ amv_live.trade_date",
             missing.get("position_cap_latest") or missing.get("amv_live", "amv_live 不可用"))
    else:
        cap_td = str(cap.get("trade_date") or "")
        live_td = str(live.get("trade_date") or "")
        state_date = str(live.get("state_date") or "")
        reg_date = str(regime.get("date") or "")
        if not cap_td or not live_td:
            items.append(make_item("C2", "position_cap.trade_date ↔ amv_live.trade_date", UNPARSED,
                                   "position_cap_latest.trade_date", cap_td or None,
                                   "amv_live.trade_date", live_td or None, "字段缺失"))
        elif cap_td == live_td:
            items.append(make_item("C2", "position_cap.trade_date ↔ amv_live.trade_date", PASS,
                                   "position_cap_latest.trade_date", cap_td,
                                   "amv_live.trade_date", live_td,
                                   "cap.trade_date 与 amv_live.trade_date 同日"))
        elif state_date and reg_date and state_date == reg_date and cap_td == state_date:
            items.append(make_item("C2", "position_cap.trade_date ↔ amv_live.trade_date", PASS,
                                   "position_cap_latest.trade_date", cap_td,
                                   "amv_live.state_date", state_date,
                                   f"盘中：position_cap 仍为上一收盘日，与 live.state_date/regime.date 一致（live.trade_date={live_td} 待 16:10 盘后推进）"))
        else:
            items.append(make_item("C2", "position_cap.trade_date ↔ amv_live.trade_date", FAIL,
                                   "position_cap_latest.trade_date", cap_td,
                                   "amv_live.trade_date", live_td,
                                   "cap.trade_date 既未对齐 live.trade_date，也未对齐盘中前收 state_date"))

    # C3 cap.trade_date ↔ regime.date
    if cap is None:
        skip("C3", "position_cap.trade_date ↔ regime.date", missing.get("position_cap_latest", "position_cap_latest 不可用"))
    else:
        cap_td = str(cap.get("trade_date") or "")
        reg_date = str(regime.get("date") or "")
        live_td = str((live or {}).get("trade_date") or "")
        state_date = str((live or {}).get("state_date") or "")
        if not cap_td or not reg_date:
            items.append(make_item("C3", "position_cap.trade_date ↔ regime.date", UNPARSED,
                                   "position_cap_latest.trade_date", cap_td or None,
                                   "amv_regime_latest.date", reg_date or None, "字段缺失"))
        else:
            if live_td and live_td == reg_date:
                st = PASS if cap_td == reg_date else FAIL
                note = "盘后：cap.trade_date 与 regime.date 同日"
            elif state_date and state_date == reg_date:
                st = PASS if cap_td >= reg_date else FAIL
                note = "盘中：cap.trade_date 不早于上一收盘 regime.date"
            else:
                st = PASS if cap_td >= reg_date else FAIL
                note = ""
            items.append(make_item("C3", "position_cap.trade_date ↔ regime.date", st,
                                   "position_cap_latest.trade_date", cap_td,
                                   "amv_regime_latest.date", reg_date, note))

    return items


# ---------------------------------------------------------------- 输出

def summarize(items: list[dict[str, Any]]) -> dict[str, int]:
    """计数；INFO 是证据项，不计入 PASS/FAIL/UNPARSED。"""
    counts = {PASS: 0, FAIL: 0, UNPARSED: 0, SKIP: 0, INFO: 0}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    return counts


def exit_code_for(counts: dict[str, int]) -> int:
    if counts.get(FAIL):
        return EXIT_FAIL
    if counts.get(UNPARSED):
        return EXIT_UNPARSED
    return EXIT_OK


def verdict_for(counts: dict[str, int]) -> str:
    if counts.get(FAIL):
        return "FAIL"
    if counts.get(UNPARSED):
        return "UNPARSED"
    return "PASS"


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value}"
    return str(value)


def render_md(payload: dict[str, Any]) -> str:
    items = payload["items"]
    counts = payload["counts"]
    lines: list[str] = []
    lines.append("# 面板产物一致性审计报告")
    lines.append("")
    lines.append(f"**结论：{payload['verdict']}**"
                 f"（PASS {counts[PASS]} / FAIL {counts[FAIL]} / UNPARSED {counts[UNPARSED]}"
                 f"{f' / SKIP {counts[SKIP]}' if counts[SKIP] else ''}）")
    lines.append("")
    lines.append(f"- 运行时间：{payload['generated_at']}")
    lines.append(f"- 数据目录（只读）：`{payload['panel_dir']}`")
    lines.append(f"- 原始结果：`{payload.get('json_path', str(DEFAULT_JSON))}`")
    lines.append(f"- 退出码：{payload['exit_code']}")
    lines.append("")

    fails = [it for it in items if it["status"] == FAIL]
    unparsed = [it for it in items if it["status"] == UNPARSED]
    if fails:
        lines.append("## 冲突项（必须处理）")
        lines.append("")
        for it in fails:
            lines.append(f"- **{it['id']} {it['name']}**："
                         f"`{it['left']['label']}` = {_fmt(it['left']['value'])} ／ "
                         f"`{it['right']['label']}` = {_fmt(it['right']['value'])}")
        lines.append("")
    if unparsed:
        lines.append("## 未解析项（需人工确认，不判冲突）")
        lines.append("")
        for it in unparsed:
            lines.append(f"- **{it['id']} {it['name']}**：{it['note'] or '无法提取'}")
        lines.append("")

    lines.append("## 逐项结果")
    lines.append("")
    lines.append("| ID | 检查项 | 结果 | 左值 | 右值 | 说明 |")
    lines.append("|---|---|---|---|---|---|")
    for it in items:
        left = f"{it['left']['label']} = {_fmt(it['left']['value'])}" if it["left"]["label"] else "—"
        right = f"{it['right']['label']} = {_fmt(it['right']['value'])}" if it["right"]["label"] else "—"
        note = (it.get("note") or "").replace("|", "\\|")
        lines.append(f"| {it['id']} | {it['name']} | **{it['status']}** | {left} | {right} | {note} |")
    lines.append("")

    lines.append("## 证据：源字段原值")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(payload["evidence"], ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")

    lines.append("## 边界")
    lines.append("")
    lines.append("- 只读 `data/panel/*.json`；不连库、不发 HTTP、不写生产文件、不碰旧 8800/8002。")
    lines.append("- `battle_plan.json` 已于 2026-11-06 退役，原 A1–A6 / B2 / D1 / D2 判据作废。")
    lines.append("- C1 同时覆盖盘中（`live.state_date == regime.date`）与盘后（`live.trade_date == regime.date` 且 `state_date < trade_date`）两种状态。")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程

def run(panel_dir: Path, *, json_path: str | None = None) -> dict[str, Any]:
    names = ("amv_regime_latest", "position_cap_latest", "amv_live")
    loaded: dict[str, dict[str, Any] | None] = {}
    missing: dict[str, str] = {}
    for name in names:
        data, err = load_json(panel_dir, name)
        loaded[name] = data
        if err:
            missing[name] = err

    regime = loaded["amv_regime_latest"] or {}
    items = check_cap_and_dates(regime, loaded["position_cap_latest"], loaded["amv_live"], missing)

    counts = summarize(items)
    code = exit_code_for(counts)

    cap = loaded["position_cap_latest"] or {}
    live = loaded["amv_live"] or {}

    evidence = {
        "amv_regime_latest": {
            "date": regime.get("date"),
            "state": regime.get("state"),
            "ma10": regime.get("ma10"),
            "pct": regime.get("pct"),
            "amv": regime.get("amv"),
            "resonance": regime.get("resonance"),
            "last_switch": regime.get("last_switch"),
            "generated_at": regime.get("generated_at"),
        },
        "position_cap_latest": {
            "trade_date": cap.get("trade_date"),
            "regime": cap.get("regime"),
            "final_pct": cap.get("final_pct"),
            "cap_amount": cap.get("cap_amount"),
            "degraded_mode": (cap.get("degraded") or {}).get("mode")
            if isinstance(cap.get("degraded"), dict) else None,
            "computed_at": cap.get("computed_at"),
        },
        "amv_live": {
            "trade_date": live.get("trade_date"),
            "state_date": live.get("state_date"),
            "asof": live.get("asof"),
        },
        "derived": {
            "amv_div_ma10": round(regime.get("amv") / regime.get("ma10"), 6)
            if isinstance(regime.get("amv"), (int, float)) and isinstance(regime.get("ma10"), (int, float))
            and regime.get("ma10") else None,
            "gap_pct": round((regime.get("amv") / regime.get("ma10") - 1) * 100, 2)
            if isinstance(regime.get("amv"), (int, float)) and isinstance(regime.get("ma10"), (int, float))
            and regime.get("ma10") else None,
        },
    }

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "panel_dir": str(panel_dir),
        "json_path": json_path or str(DEFAULT_JSON),
        "verdict": verdict_for(counts),
        "counts": counts,
        "exit_code": code,
        "missing": missing,
        "items": items,
        "evidence": evidence,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="面板产物一致性审计（只读）")
    ap.add_argument("--data-dir", default=None,
                    help="data 目录或 panel 目录；默认按 PANEL_V2_DATA_DIR / PANEL_V2_WS 推导")
    ap.add_argument("--json", default=str(DEFAULT_JSON), help="原始结果输出路径")
    ap.add_argument("--md", default=str(DEFAULT_MD), help="报告输出路径")
    ap.add_argument("--quiet", action="store_true", help="不打印逐项结果")
    args = ap.parse_args(argv)

    panel_dir = resolve_panel_dir(args.data_dir)
    if not panel_dir.is_dir():
        print(f"数据目录不存在：{panel_dir}", file=sys.stderr)
        return EXIT_FAIL

    payload = run(panel_dir, json_path=args.json)

    json_path = Path(args.json)
    md_path = Path(args.md)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_md(payload), encoding="utf-8")

    if not args.quiet:
        print(f"结论：{payload['verdict']}  "
              f"PASS {payload['counts'][PASS]} / FAIL {payload['counts'][FAIL]} / "
              f"UNPARSED {payload['counts'][UNPARSED]}"
              + (f" / SKIP {payload['counts'][SKIP]}" if payload["counts"][SKIP] else ""))
        for it in payload["items"]:
            if it["status"] in (FAIL, UNPARSED):
                print(f"  {it['status']:8} {it['id']} {it['name']}: "
                      f"{_fmt(it['left']['value'])} vs {_fmt(it['right']['value'])}"
                      + (f"  # {it['note']}" if it.get("note") else ""))
        print(f"报告：{md_path}")
        print(f"原始：{json_path}")
    return payload["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
