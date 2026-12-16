#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""面板产物一致性审计（只读）：核对 AMV 双轨 / 仓位上限 / 实时快照口径是否自洽。"""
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
ROOT, DOCS_DIR = TOOL_DIR.parent, TOOL_DIR.parent / "docs"
WS_DEFAULT = ROOT.parents[1] if len(ROOT.parents) >= 2 else ROOT.parent
TOL = 1e-6
PASS, FAIL, UNPARSED, SKIP, INFO = "PASS", "FAIL", "UNPARSED", "SKIP", "INFO"
EXIT_OK, EXIT_FAIL, EXIT_UNPARSED = 0, 1, 2


def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name)
    return Path(raw).expanduser().resolve() if raw else None


DEFAULT_JSON = (_env_path("PANEL_V2_OUT_DIR") or ((_env_path("PANEL_V2_WS") or WS_DEFAULT) / "data" / "panel_v2")) / "consistency_result.json"
DEFAULT_MD = DOCS_DIR / "consistency_report.md"


def resolve_panel_dir(explicit: str | None = None) -> Path:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if p.name == "panel" else p / "panel"
    data_dir = _env_path("PANEL_V2_DATA_DIR")
    return (data_dir / "panel") if data_dir else ((_env_path("PANEL_V2_WS") or WS_DEFAULT) / "data" / "panel")


def load_json(panel_dir: Path, name: str) -> tuple[dict[str, Any] | None, str | None]:
    path = panel_dir / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"文件不存在：{path}"
    except Exception as exc:  # noqa: BLE001
        return None, f"读取失败：{path}：{exc}"
    return (data, None) if isinstance(data, dict) else (None, f"顶层不是对象：{path}")


def make_item(
    item_id: str, name: str, status: str, left_label: str, left_value: Any,
    right_label: str, right_value: Any, note: str = "",
) -> dict[str, Any]:
    return {"id": item_id, "name": name, "status": status, "left": {"label": left_label, "value": left_value}, "right": {"label": right_label, "value": right_value}, "note": note}


def check_cap_and_dates(
    regime: dict[str, Any], cap: dict[str, Any] | None, live: dict[str, Any] | None, missing: dict[str, str],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    add = items.append
    skip = lambda iid, name, reason: add(make_item(iid, name, SKIP, "", None, "", None, reason))

    b1 = "position_cap.regime ↔ regime.state"
    if cap is None:
        skip("B1", b1, missing.get("position_cap_latest", "position_cap_latest 不可用"))
    else:
        cr, rs = cap.get("regime"), regime.get("state")
        st, note = (UNPARSED, "字段缺失") if (cr is None or rs is None) else (PASS if str(cr) == str(rs) else FAIL, "")
        add(make_item("B1", b1, st, "position_cap_latest.regime", cr, "amv_regime_latest.state", rs, note))

    reg_date, state_date = str(regime.get("date") or ""), str((live or {}).get("state_date") or "")
    live_td, cap_td = str((live or {}).get("trade_date") or ""), str((cap or {}).get("trade_date") or "")

    c1 = "amv_live ↔ regime.date"
    if live is None:
        skip("C1", c1, missing.get("amv_live", "amv_live 不可用"))
    elif not state_date or not reg_date:
        add(make_item("C1", c1, UNPARSED, "amv_live.state_date", state_date or None, "amv_regime_latest.date", reg_date or None, "字段缺失"))
    elif state_date == reg_date:
        add(make_item("C1", c1, PASS, "amv_live.state_date", state_date, "amv_regime_latest.date", reg_date, "盘中：live.state_date 与上一收盘 regime.date 一致"))
    elif live_td and live_td == reg_date and state_date < live_td:
        add(make_item("C1", c1, PASS, "amv_live.trade_date", live_td, "amv_regime_latest.date", reg_date, f"盘后：regime.date 已推进至收盘日（前收 state_date={state_date}）"))
    else:
        add(make_item("C1", c1, FAIL, f"state={state_date}/td={live_td}", state_date, "amv_regime_latest.date", reg_date, "state_date 与 trade_date 均未对齐 regime.date"))

    c2 = "position_cap.trade_date ↔ amv_live.trade_date"
    if cap is None or live is None:
        skip("C2", c2, missing.get("position_cap_latest") or missing.get("amv_live", "amv_live 不可用"))
    elif not cap_td or not live_td:
        add(make_item("C2", c2, UNPARSED, "position_cap_latest.trade_date", cap_td or None, "amv_live.trade_date", live_td or None, "字段缺失"))
    elif cap_td == live_td:
        add(make_item("C2", c2, PASS, "position_cap_latest.trade_date", cap_td, "amv_live.trade_date", live_td, "cap.trade_date 与 amv_live.trade_date 同日"))
    elif state_date and reg_date and state_date == reg_date and cap_td == state_date:
        add(make_item("C2", c2, PASS, "position_cap_latest.trade_date", cap_td, "amv_live.state_date", state_date, f"盘中：position_cap 仍为上一收盘日，与 live.state_date/regime.date 一致（live.trade_date={live_td} 待 16:10 盘后推进）"))
    else:
        add(make_item("C2", c2, FAIL, "position_cap_latest.trade_date", cap_td, "amv_live.trade_date", live_td, "cap.trade_date 既未对齐 live.trade_date，也未对齐盘中前收 state_date"))

    c3 = "position_cap.trade_date ↔ regime.date"
    if cap is None:
        skip("C3", c3, missing.get("position_cap_latest", "position_cap_latest 不可用"))
    elif not cap_td or not reg_date:
        add(make_item("C3", c3, UNPARSED, "position_cap_latest.trade_date", cap_td or None, "amv_regime_latest.date", reg_date or None, "字段缺失"))
    else:
        if live_td and live_td == reg_date:
            st, note = (PASS if cap_td == reg_date else FAIL), "盘后：cap.trade_date 与 regime.date 同日"
        else:
            st = PASS if cap_td >= reg_date else FAIL
            note = "盘中：cap.trade_date 不早于上一收盘 regime.date" if (state_date and state_date == reg_date) else ""
        add(make_item("C3", c3, st, "position_cap_latest.trade_date", cap_td, "amv_regime_latest.date", reg_date, note))
    return items


def summarize(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {PASS: 0, FAIL: 0, UNPARSED: 0, SKIP: 0, INFO: 0}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    return counts


def exit_code_for(counts: dict[str, int]) -> int:
    return EXIT_FAIL if counts.get(FAIL) else (EXIT_UNPARSED if counts.get(UNPARSED) else EXIT_OK)


def verdict_for(counts: dict[str, int]) -> str:
    return FAIL if counts.get(FAIL) else (UNPARSED if counts.get(UNPARSED) else PASS)


def _fmt(v: Any) -> str:
    return "—" if v is None else (("true" if v else "false") if isinstance(v, bool) else str(v))


def render_md(payload: dict[str, Any]) -> str:
    items, c = payload["items"], payload["counts"]
    lines = [
        "# 面板产物一致性审计报告", "",
        f"**结论：{payload['verdict']}**（PASS {c[PASS]} / FAIL {c[FAIL]} / UNPARSED {c[UNPARSED]}{f' / SKIP {c[SKIP]}' if c[SKIP] else ''}）", "",
        f"- 运行时间：{payload['generated_at']}",
        f"- 数据目录（只读）：`{payload['panel_dir']}`",
        f"- 原始结果：`{payload.get('json_path', str(DEFAULT_JSON))}`",
        f"- 退出码：{payload['exit_code']}", "",
    ]
    fails = [it for it in items if it["status"] == FAIL]
    if fails:
        lines += ["## 冲突项（必须处理）", ""] + [f"- **{it['id']} {it['name']}**：`{it['left']['label']}` = {_fmt(it['left']['value'])} ／ `{it['right']['label']}` = {_fmt(it['right']['value'])}" for it in fails] + [""]
    unparsed = [it for it in items if it["status"] == UNPARSED]
    if unparsed:
        lines += ["## 未解析项（需人工确认，不判冲突）", ""] + [f"- **{it['id']} {it['name']}**：{it['note'] or '无法提取'}" for it in unparsed] + [""]
    lines += ["## 逐项结果", "", "| ID | 检查项 | 结果 | 左值 | 右值 | 说明 |", "|---|---|---|---|---|---|"]
    for it in items:
        left = f"{it['left']['label']} = {_fmt(it['left']['value'])}" if it["left"]["label"] else "—"
        right = f"{it['right']['label']} = {_fmt(it['right']['value'])}" if it["right"]["label"] else "—"
        lines.append(f"| {it['id']} | {it['name']} | **{it['status']}** | {left} | {right} | {(it.get('note') or '').replace('|', '\\|')} |")
    lines += [
        "", "## 证据：源字段原值", "", "```json", json.dumps(payload["evidence"], ensure_ascii=False, indent=2), "```", "",
        "## 边界", "",
        "- 只读 `data/panel/*.json`；不连库、不发 HTTP、不写生产文件、不碰旧 8800/8002。",
        "- `battle_plan.json` 已于 2026-11-06 退役，原 A1–A6 / B2 / D1 / D2 判据作废。",
        "- C1 同时覆盖盘中（`live.state_date == regime.date`）与盘后（`live.trade_date == regime.date` 且 `state_date < trade_date`）两种状态。", "",
    ]
    return "\n".join(lines)


def run(panel_dir: Path, *, json_path: str | None = None) -> dict[str, Any]:
    loaded, missing = {}, {}
    for name in ("amv_regime_latest", "position_cap_latest", "amv_live"):
        loaded[name], err = load_json(panel_dir, name)
        if err:
            missing[name] = err
    regime, cap, live = loaded["amv_regime_latest"] or {}, loaded["position_cap_latest"] or {}, loaded["amv_live"] or {}
    items = check_cap_and_dates(regime, loaded["position_cap_latest"], loaded["amv_live"], missing)
    counts = summarize(items)
    amv_v, ma10_v = regime.get("amv"), regime.get("ma10")
    ratio_ok = isinstance(amv_v, (int, float)) and isinstance(ma10_v, (int, float)) and ma10_v
    evidence = {
        "amv_regime_latest": {k: regime.get(k) for k in ("date", "state", "ma10", "pct", "amv", "resonance", "last_switch", "generated_at")},
        "position_cap_latest": {
            **{k: cap.get(k) for k in ("trade_date", "regime", "final_pct", "cap_amount", "computed_at")},
            "degraded_mode": (cap.get("degraded") or {}).get("mode") if isinstance(cap.get("degraded"), dict) else None,
        },
        "amv_live": {k: live.get(k) for k in ("trade_date", "state_date", "asof")},
        "derived": {"amv_div_ma10": round(amv_v / ma10_v, 6) if ratio_ok else None, "gap_pct": round((amv_v / ma10_v - 1) * 100, 2) if ratio_ok else None},
    }
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "panel_dir": str(panel_dir), "json_path": json_path or str(DEFAULT_JSON),
        "verdict": verdict_for(counts), "counts": counts, "exit_code": exit_code_for(counts),
        "missing": missing, "items": items, "evidence": evidence,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="面板产物一致性审计（只读）")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--json", default=str(DEFAULT_JSON))
    ap.add_argument("--md", default=str(DEFAULT_MD))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    panel_dir = resolve_panel_dir(args.data_dir)
    if not panel_dir.is_dir():
        print(f"数据目录不存在：{panel_dir}", file=sys.stderr)
        return EXIT_FAIL
    payload = run(panel_dir, json_path=args.json)
    for p, txt in ((Path(args.json), json.dumps(payload, ensure_ascii=False, indent=2)), (Path(args.md), render_md(payload))):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    if not args.quiet:
        c = payload["counts"]
        print(f"结论：{payload['verdict']}  PASS {c[PASS]} / FAIL {c[FAIL]} / UNPARSED {c[UNPARSED]}" + (f" / SKIP {c[SKIP]}" if c[SKIP] else ""))
        for it in payload["items"]:
            if it["status"] in (FAIL, UNPARSED):
                print(f"  {it['status']:8} {it['id']} {it['name']}: {_fmt(it['left']['value'])} vs {_fmt(it['right']['value'])}" + (f"  # {it['note']}" if it.get("note") else ""))
        print(f"报告：{args.md}\n原始：{args.json}")
    return payload["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
