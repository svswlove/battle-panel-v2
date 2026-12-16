# -*- coding: utf-8 -*-
"""打分引擎 · 两份产物的口径对表。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DIM_KEYS = ("fund", "sector", "trend", "volprice", "value", "quality")


def _rows_by_code(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {str(r["code6"]): r for r in (payload.get("rows") or []) if r.get("code6")}


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def compare(base: Dict[str, Any], other: Dict[str, Any], base_label: str = "基准", other_label: str = "本次") -> Dict[str, Any]:
    a, b = _rows_by_code(base), _rows_by_code(other)
    common = sorted(set(a) & set(b))
    diffs: List[float] = []
    worst: List[Dict[str, Any]] = []
    grade_same = grade_total = grade_null = 0
    dim_max, dim_n = {k: 0.0 for k in DIM_KEYS}, {k: 0 for k in DIM_KEYS}

    for code in common:
        ra, rb = a[code], b[code]
        sa, sb = _num(ra.get("score")), _num(rb.get("score"))
        if sa is not None and sb is not None:
            d = abs(sa - sb)
            diffs.append(d)
            if d > 0:
                worst.append({"code6": code, "name": rb.get("name") or ra.get("name") or "", "base": sa, "other": sb, "diff": round(d, 2)})
        ga, gb = ra.get("grade"), rb.get("grade")
        if ga and gb:
            grade_total += 1
            grade_same += int(ga == gb)
        elif bool(ga) != bool(gb):
            grade_null += 1
        for key in DIM_KEYS:
            va, vb = _num(ra.get("dim_" + key)), _num(rb.get("dim_" + key))
            if va is not None and vb is not None:
                dim_n[key] += 1
                dim_max[key] = max(dim_max[key], abs(va - vb))

    worst.sort(key=lambda x: -x["diff"])
    ma, mb = base.get("meta") or {}, other.get("meta") or {}
    return {
        "base_label": base_label, "other_label": other_label,
        "asof_base": ma.get("asof"), "asof_other": mb.get("asof"),
        "n_base": len(a), "n_other": len(b), "n_common": len(common), "n_compared": len(diffs),
        "score_max_abs_diff": round(max(diffs), 4) if diffs else None,
        "score_mean_abs_diff": round(sum(diffs) / len(diffs), 4) if diffs else None,
        "n_exact_equal": sum(1 for d in diffs if d == 0),
        "grade_compared": grade_total, "grade_same": grade_same,
        "grade_agree_pct": round(100.0 * grade_same / grade_total, 2) if grade_total else None,
        "grade_one_side_null": grade_null,
        "dim_max_abs_diff": {k: round(v, 4) for k, v in dim_max.items()}, "dim_compared": dim_n,
        "worst": worst[:8], "caliber_base": ma.get("caliber"), "caliber_other": mb.get("caliber"),
    }


def format_text(res: Dict[str, Any]) -> str:
    lines = [
        "=== 口径对表：%s → %s ===" % (res["base_label"], res["other_label"]),
        "asof %s vs %s；股票数 %d / %d，共同 %d，参与比分 %d" % (res["asof_base"], res["asof_other"], res["n_base"], res["n_other"], res["n_common"], res["n_compared"]),
    ]
    if res["score_max_abs_diff"] is not None:
        lines.append("总分最大绝对差 %.2f ｜ 平均 %.3f ｜ 完全相等 %d 只" % (res["score_max_abs_diff"], res["score_mean_abs_diff"], res["n_exact_equal"]))
    if res["grade_agree_pct"] is not None:
        lines.append("评级一致率 %.2f%%（%d/%d）｜ 单边无评级 %d 只" % (res["grade_agree_pct"], res["grade_same"], res["grade_compared"], res["grade_one_side_null"]))
    lines.append("各维最大差：" + " ".join("%s %.2f" % (k, v) for k, v in res["dim_max_abs_diff"].items()))
    if res["worst"]:
        lines.append("差得最多的票：")
        for row in res["worst"][:5]:
            lines.append("  %s %-6s %8.2f vs %8.2f  差 %.2f" % (row["code6"], row["name"][:6], row["base"], row["other"], row["diff"]))
    return "\n".join(lines)
