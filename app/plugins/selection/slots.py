# -*- coding: utf-8 -*-
"""selection 插件公式插槽管理（内置默认 / 公用版公式 / 自定义 Python 插槽）。"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.panel_io import read_panel as _panel
from app.shared.values import now_str as _now

SLOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
BUILTIN_DEFAULT_ID = "default"
BUILTIN_PUBLIC_ID = "public_classic"
RESERVED_IDS = frozenset((BUILTIN_DEFAULT_ID, BUILTIN_PUBLIC_ID))
MAX_CODE_BYTES = 65536
CONFIG_NAME = "slots_config"

FORMULA_TEMPLATE = '''# -*- coding: utf-8 -*-
"""自定义选股公式示例：低位 KDJ + 红砖确认。"""
SLOT_META = {
    "name": "我的低吸策略",
    "desc": "示例：白线在黄线上方、KDJ J<20 且标准砖型图首日翻红",
    "groups": [("低吸买点", ("MY_LOW",))],
    "sig_meta": {"MY_LOW": ("低吸", "y", "白线>黄线 + J<20 + 红砖确认")},
}


def evaluate(bars, ctx):
    if len(bars) < 120 or ctx.get("is_st"):
        return []
    h = ctx["helpers"]
    highs, lows, closes = [b[2] for b in bars], [b[3] for b in bars], [b[4] for b in bars]
    yellow, white = h["yellow_white_lines"](closes)
    if yellow[-1] is None or white[-1] is None or white[-1] <= yellow[-1]:
        return []
    brick = h["compute_brick_series"](highs, lows, closes)
    if not (brick[-1] > brick[-2] and brick[-2] <= brick[-3]):
        return []
    j_val = h["base_vars"]([b[1] for b in bars], highs, lows, closes, [b[5] for b in bars])["J"][-1]
    return {"sigs": ["MY_LOW"], "hint": f"J={j_val:.1f} · 红砖启动"} if j_val == j_val and j_val < 20.0 else []
'''


def build_agent_prompt(formulas_dir: str) -> str:
    return (
        f"请将选股公式/思路转换为 battle-panel-v2 单文件 Python 公式脚本：\n"
        f"1. 本机写入 `{formulas_dir}/<slot_id>.py` 并运行 `python tools/selection_engine.py --slot <slot_id>`，点右上角 ⚙「扫描目录」；\n"
        "2. 网页 AI 输出完整 `.py` 代码块，粘贴到 ⚙ 公式框点击「保存并重算」。\n"
        "契约：顶层可选 `SLOT_META={name,desc,groups,sig_meta}`；须实现 `def evaluate(bars, ctx):`"
        "（bars 为升序前复权 `[(date8,o,h,l,c,v),...]`；ctx 含 `code/code6/name/is_st/float_shares/mcap_yi/pct/vol_ratio/helpers`；"
        "返回 `[]`/`False`/`True`/`[sig]`/`{sigs,hint}`）。仅标准库、禁联网与磁盘读写、严格因果防短K/除零/NaN。\n"
        "【请在此粘贴通达信选股公式或选股条件】\n"
    )


def _formulas_dir(ctx: Any) -> Optional[Path]:
    ddir = getattr(ctx, "data_dir", None)
    return Path(ddir) / "formulas" if ddir is not None else None


def _read_config(ctx: Any) -> Dict[str, Any]:
    rd = getattr(ctx, "output_read", None)
    try:
        doc = rd("selection", CONFIG_NAME, default=None) if callable(rd) else None
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict):
        return {"slots": [], "hidden_ids": []}
    return {
        "slots": [dict(x) for x in (doc.get("slots") if isinstance(doc.get("slots"), list) else ()) if isinstance(x, dict) and x.get("id")],
        "hidden_ids": [str(x) for x in (doc.get("hidden_ids") if isinstance(doc.get("hidden_ids"), list) else ()) if isinstance(x, str) and x],
    }


def _write_config(ctx: Any, cfg: Dict[str, Any]) -> None:
    if not callable(wr := getattr(ctx, "output_write", None)):
        raise HTTPException(status_code=503, detail="插件输出写通道未就绪（ctx.output_write）")
    wr(CONFIG_NAME, cfg)


def extract_slot_meta_ast(code: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return out
    for node in tree.body:
        val_node = (
            node.value if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SLOT_META" for t in node.targets))
            else (node.value if (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "SLOT_META") else None)
        )
        if val_node is not None:
            try:
                val = ast.literal_eval(val_node)
            except Exception:  # noqa: BLE001
                val = None
            if isinstance(val, dict):
                for key, limit in (("name", 40), ("desc", 200)):
                    if isinstance(val.get(key), str) and val[key].strip():
                        out[key] = val[key].strip()[:limit]
            break
    return out


def validate_formula_code(code: str) -> Optional[str]:
    if not isinstance(code, str) or not code.strip():
        return "公式代码不能为空"
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        return f"公式代码过大（上限 {MAX_CODE_BYTES // 1024} KB）"
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Python 语法错误（第 {exc.lineno or '?'} 行）：{exc.msg}"
    if not any(isinstance(n, ast.FunctionDef) and n.name == "evaluate" for n in tree.body):
        return "公式脚本必须定义顶层函数 def evaluate(bars, ctx):"
    return None


def _read_formula_file(ctx: Any, slot_id: str) -> str:
    fdir = _formulas_dir(ctx)
    if fdir is None or not SLOT_ID_RE.fullmatch(slot_id):
        return ""
    try:
        base = fdir.resolve()
        fpath = (base / f"{slot_id}.py").resolve()
        fpath.relative_to(base)
        return fpath.read_text(encoding="utf-8", errors="replace") if fpath.is_file() else ""
    except Exception:  # noqa: BLE001
        return ""


def read_slot_snapshot(ctx: Any, slot_id: str) -> Optional[Dict[str, Any]]:
    sid, rd = str(slot_id or "").strip(), getattr(ctx, "output_read", None)
    if not SLOT_ID_RE.fullmatch(sid) or sid == BUILTIN_DEFAULT_ID or not callable(rd):
        return None
    try:
        doc = rd("selection", f"slot_{sid}", default=None)
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _snap_summary(doc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(doc, dict) or not doc.get("groups"):
        return {"has_snapshot": False, "snapshot_date": "", "generated_at": "", "hits": 0, "producer": ""}
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
    return {"has_snapshot": True, "snapshot_date": str(doc.get("date") or meta.get("signal_date") or ""),
            "generated_at": str(meta.get("generated_at") or ""), "hits": int(stats.get("hits") or 0), "producer": str(meta.get("producer") or "")}


def _custom_slot_entry(
    ctx: Any, sid: str, code: str, *, name: str = "", desc: str = "", updated_at: str = "", discovered: bool = False
) -> Dict[str, Any]:
    ast_meta = extract_slot_meta_ast(code) if code else {}
    entry: Dict[str, Any] = {
        "id": sid, "name": str(name or ast_meta.get("name") or sid), "kind": "custom_python",
        "desc": str(desc or ast_meta.get("desc") or ("由外部 Agent / 本地目录自动发现的 Python 公式" if discovered else "自定义 Python 选股公式")),
        "builtin": False, "runnable": bool(code.strip()), "editable": True, "formula_file": f"formulas/{sid}.py",
        "updated_at": updated_at, "code": code, **_snap_summary(read_slot_snapshot(ctx, sid)),
    }
    if discovered:
        entry["discovered"] = True
    return entry


def list_slots(ctx: Any) -> Dict[str, Any]:
    cfg, fdir = _read_config(ctx), _formulas_dir(ctx)
    hidden, fdir_str = set(cfg.get("hidden_ids") or ()), (str(fdir) if fdir is not None else "data/panel_v2/selection/formulas")
    default_snap = _panel(ctx, "selection_latest")
    slots: List[Dict[str, Any]] = [
        {"id": BUILTIN_DEFAULT_ID, "name": "本机私有", "kind": "default", "desc": "读取本机主力选股快照（data/panel/selection_latest.json）",
         "builtin": True, "runnable": False, "editable": False, **_snap_summary(default_snap if isinstance(default_snap, dict) else None)},
        {"id": BUILTIN_PUBLIC_ID, "name": "通用选股", "kind": "builtin_public",
         "desc": "GitHub 公开通用版经典徽标去重公式（B1/B2/B3/B4/单针/砖形图三档/动能/周B1，0 绿砖、0 重叠）",
         "builtin": True, "runnable": True, "editable": False, **_snap_summary(read_slot_snapshot(ctx, BUILTIN_PUBLIC_ID))},
    ]
    seen_ids = set(RESERVED_IDS)
    for item in cfg.get("slots") or []:
        sid = str(item.get("id") or "").strip()
        if SLOT_ID_RE.fullmatch(sid) and sid not in seen_ids:
            seen_ids.add(sid)
            slots.append(_custom_slot_entry(ctx, sid, _read_formula_file(ctx, sid) or str(item.get("code") or ""),
                                            name=str(item.get("name") or ""), desc=str(item.get("desc") or ""), updated_at=str(item.get("updated_at") or "")))
    if fdir is not None and fdir.is_dir():
        try:
            for p in sorted(fdir.glob("*.py"), key=lambda x: x.name):
                sid = p.stem.strip()
                if SLOT_ID_RE.fullmatch(sid) and sid not in seen_ids and sid not in hidden:
                    seen_ids.add(sid)
                    slots.append(_custom_slot_entry(ctx, sid, _read_formula_file(ctx, sid), discovered=True))
        except OSError:
            pass
    return {"ok": True, "formulas_dir": fdir_str, "template": FORMULA_TEMPLATE, "agent_prompt": build_agent_prompt(fdir_str), "slots": slots}


def slot_info(ctx: Any, slot_id: str) -> Optional[Dict[str, Any]]:
    sid = str(slot_id or "").strip() or BUILTIN_DEFAULT_ID
    return next((it for it in (list_slots(ctx).get("slots") or []) if it.get("id") == sid), None)


def save_slot(ctx: Any, *, slot_id: str, name: str, desc: str, code: str) -> Dict[str, Any]:
    sid = str(slot_id or "").strip().lower()
    if not SLOT_ID_RE.fullmatch(sid):
        raise HTTPException(status_code=400, detail="插槽 ID 须为 1~32 位小写字母/数字/下划线/短横线，且以字母或数字开头")
    if sid in RESERVED_IDS:
        raise HTTPException(status_code=400, detail=f"插槽 ID {sid!r} 为内置保留名，请换一个自定义 ID")
    if err := validate_formula_code(code):
        raise HTTPException(status_code=400, detail=err)
    if not callable(writer := getattr(ctx, "data_write_text", None)):
        raise HTTPException(status_code=503, detail="插件文件写通道未就绪（ctx.data_write_text）")
    writer(f"formulas/{sid}.py", code)
    ast_meta = extract_slot_meta_ast(code)
    rec = {"id": sid, "name": str(name or "").strip()[:40] or ast_meta.get("name") or sid,
           "desc": str(desc or "").strip()[:200] or ast_meta.get("desc") or "自定义 Python 选股公式",
           "kind": "custom_python", "updated_at": _now()}
    cfg = _read_config(ctx)
    cfg["slots"] = [x for x in (cfg.get("slots") or []) if str(x.get("id") or "") != sid] + [rec]
    cfg["hidden_ids"] = [x for x in (cfg.get("hidden_ids") or []) if x != sid]
    _write_config(ctx, cfg)
    res = list_slots(ctx)
    return {"ok": True, "slot": next((x for x in res["slots"] if x["id"] == sid), rec), "slots": res["slots"]}


def delete_slot(ctx: Any, slot_id: str) -> Dict[str, Any]:
    sid = str(slot_id or "").strip()
    if sid in RESERVED_IDS:
        raise HTTPException(status_code=400, detail=f"内置插槽 {sid!r} 不可删除")
    if not SLOT_ID_RE.fullmatch(sid):
        raise HTTPException(status_code=400, detail=f"非法插槽 ID：{sid!r}")
    cfg, fdir = _read_config(ctx), _formulas_dir(ctx)
    before = len(cfg.get("slots") or [])
    cfg["slots"] = [x for x in (cfg.get("slots") or []) if str(x.get("id") or "") != sid]
    has_disk_file = bool(fdir is not None and (fdir / f"{sid}.py").is_file())
    if has_disk_file and sid not in (hidden := list(cfg.get("hidden_ids") or [])):
        hidden.append(sid)
        cfg["hidden_ids"] = hidden
    if len(cfg["slots"]) == before and not has_disk_file:
        raise HTTPException(status_code=404, detail=f"未找到自定义插槽：{sid}")
    _write_config(ctx, cfg)
    return {"ok": True, "deleted": sid, "slots": list_slots(ctx)["slots"]}
