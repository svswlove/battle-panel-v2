# -*- coding: utf-8 -*-
"""selection 插件公式插槽管理（内置默认 / 公用版公式 / 自定义 Python 插槽）。

所有持久化均落在插件自有目录 `data/panel_v2/selection/`，严格经由
`ctx.output_read` / `ctx.output_write` / `ctx.data_write_text` 完成，
不触碰生产 `data/panel/`，且绝不在服务端进程内执行用户脚本。
"""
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
"""自定义选股公式示例：低位 KDJ + 红砖确认（可直接运行或交给外部 Agent 改写）。"""

SLOT_META = {
    "name": "我的低吸策略",
    "desc": "示例：白线在黄线上方、KDJ J<20 且标准砖型图首日翻红",
    "groups": [
        ("低吸买点", ("MY_LOW",)),
    ],
    "sig_meta": {
        "MY_LOW": ("低吸", "y", "白线>黄线 + J<20 + 红砖确认"),
    },
}


def evaluate(bars, ctx):
    """bars: 升序 [(date8, open, high, low, close, vol), ...]（前复权）。"""
    if len(bars) < 120 or ctx.get("is_st"):
        return []
    h = ctx["helpers"]
    highs = [b[2] for b in bars]
    lows = [b[3] for b in bars]
    closes = [b[4] for b in bars]

    yellow, white = h["yellow_white_lines"](closes)
    if yellow[-1] is None or white[-1] is None or white[-1] <= yellow[-1]:
        return []

    brick = h["compute_brick_series"](highs, lows, closes)
    if not (brick[-1] > brick[-2] and brick[-2] <= brick[-3]):
        return []

    bvars = h["base_vars"]([b[1] for b in bars], highs, lows, closes, [b[5] for b in bars])
    j_val = bvars["J"][-1]
    if j_val == j_val and j_val < 20.0:
        return {"sigs": ["MY_LOW"], "hint": f"J={j_val:.1f} · 红砖启动"}
    return []
'''


def build_agent_prompt(formulas_dir: str) -> str:
    """生成交给外部 Agent（Antigravity / WorkBuddy / Claude / Cursor / ChatGPT 等）的标准提示词。"""
    return (
        "请帮我把下面的选股公式/选股思路，转换为 battle-panel-v2「选股插槽」可直接运行的单文件 Python 公式脚本。\n\n"
        "### 一、交付方式（按你的权限二选一）\n"
        f"1. **若你有本机文件写入权限**：直接把脚本写到 `{formulas_dir}/<slot_id>.py`（`<slot_id>` 仅用小写字母/数字/下划线/短横线，如 `my_low_buy`），"
        "并运行 `python tools/selection_engine.py --slot <slot_id>` 自检且生成快照；完成后我在选股页右上角 ⚙ 点「扫描目录」即可一键切换查看。\n"
        "2. **若你是纯网页聊天 AI（无本地权限）**：请直接输出完整、零省略的 `.py` 代码块，我粘贴到选股页右上角 ⚙ 的公式框里点击「保存并重算」即可。\n\n"
        "### 二、单文件公式契约\n"
        "1. 顶层可选声明 `SLOT_META` 字典：\n"
        "```python\n"
        'SLOT_META = {\n'
        '    "name": "策略中文名（<=20字）",\n'
        '    "desc": "一句话说明核心条件",\n'
        '    "groups": [("分组名", ("SIG_CODE_1",))],\n'
        '    "sig_meta": {"SIG_CODE_1": ("徽标2字", "y", "悬停说明")},  # cls 可选: y/w/q/r/mo/wk/p\n'
        '}\n'
        "```\n"
        "2. 必须实现顶层函数 `def evaluate(bars, ctx):`：\n"
        "   - `bars`：升序前复权日线列表 `[(date8, open, high, low, close, vol), ...]`，最后一根为最新交易日；\n"
        "   - `ctx`：字典，含 `code`、`code6`、`name`、`is_st`、`float_shares`、`mcap_yi`（流通市值/亿，可能为 None）、`pct`（当日涨跌幅%）、`vol_ratio`（量比）、`helpers`；\n"
        "   - `ctx[\"helpers\"]` 内置通达信原语：`MA`, `EMA`, `SMA`, `HHV`, `LLV`, `REF`, `SUM`, `STD`, `CROSS`, `COUNT`, `EVERY`, `BARSLAST`, `VALUEWHEN`, `compute_brick_series`, `base_vars`, `yellow_white_lines`；\n"
        "   - 返回值：`[]` / `False`（不命中）；`True` 或 `[\"SIG_CODE_1\"]`（命中）；或 `{\"sigs\": [\"SIG_CODE_1\"], \"hint\": \"简短触发理由\"}`。\n\n"
        "### 三、硬红线\n"
        "- 仅允许 Python 标准库，禁止第三方包、禁止联网请求、禁止读写磁盘；\n"
        "- 严格因果（零未来函数），做好短 K 线（`len(bars) < N`）、除零与 `NaN`（`x == x`）防护。\n\n"
        "### 四、我的选股公式 / 选股思路\n"
        "【请在这里粘贴你的通达信选股公式或自然语言选股条件】\n"
    )


def _formulas_dir(ctx: Any) -> Optional[Path]:
    ddir = getattr(ctx, "data_dir", None)
    if ddir is None:
        return None
    return Path(ddir) / "formulas"


def _read_config(ctx: Any) -> Dict[str, Any]:
    rd = getattr(ctx, "output_read", None)
    if not callable(rd):
        return {"slots": [], "hidden_ids": []}
    try:
        doc = rd("selection", CONFIG_NAME, default=None)
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict):
        return {"slots": [], "hidden_ids": []}
    slots = doc.get("slots") if isinstance(doc.get("slots"), list) else []
    hidden = doc.get("hidden_ids") if isinstance(doc.get("hidden_ids"), list) else []
    return {
        "slots": [dict(x) for x in slots if isinstance(x, dict) and x.get("id")],
        "hidden_ids": [str(x) for x in hidden if isinstance(x, str) and x],
    }


def _write_config(ctx: Any, cfg: Dict[str, Any]) -> None:
    wr = getattr(ctx, "output_write", None)
    if not callable(wr):
        raise HTTPException(status_code=503, detail="插件输出写通道未就绪（ctx.output_write）")
    wr(CONFIG_NAME, cfg)


def extract_slot_meta_ast(code: str) -> Dict[str, str]:
    """纯静态 AST 提取顶层 `SLOT_META = {...}` 的 name/desc，绝不执行代码。"""
    out: Dict[str, str] = {}
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return out
    for node in tree.body:
        target_hit = False
        value_node = None
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "SLOT_META":
                    target_hit = True
                    value_node = node.value
                    break
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "SLOT_META":
                target_hit = True
                value_node = node.value
        if target_hit and value_node is not None:
            try:
                val = ast.literal_eval(value_node)
            except Exception:  # noqa: BLE001
                val = None
            if isinstance(val, dict):
                if isinstance(val.get("name"), str) and val["name"].strip():
                    out["name"] = val["name"].strip()[:40]
                if isinstance(val.get("desc"), str) and val["desc"].strip():
                    out["desc"] = val["desc"].strip()[:200]
            break
    return out


def validate_formula_code(code: str) -> Optional[str]:
    """静态校验自定义 Python 公式脚本，通过返回 None，否则返回错误说明。"""
    if not isinstance(code, str) or not code.strip():
        return "公式代码不能为空"
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        return f"公式代码过大（上限 {MAX_CODE_BYTES // 1024} KB）"
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Python 语法错误（第 {exc.lineno or '?'} 行）：{exc.msg}"
    has_eval = any(
        isinstance(node, ast.FunctionDef) and node.name == "evaluate"
        for node in tree.body
    )
    if not has_eval:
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
        if fpath.is_file():
            return fpath.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""
    return ""


def read_slot_snapshot(ctx: Any, slot_id: str) -> Optional[Dict[str, Any]]:
    sid = str(slot_id or "").strip()
    if not SLOT_ID_RE.fullmatch(sid) or sid == BUILTIN_DEFAULT_ID:
        return None
    rd = getattr(ctx, "output_read", None)
    if not callable(rd):
        return None
    try:
        doc = rd("selection", f"slot_{sid}", default=None)
    except Exception:  # noqa: BLE001
        return None
    return doc if isinstance(doc, dict) else None


def _snap_summary(doc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(doc, dict) or not doc.get("groups"):
        return {"has_snapshot": False, "snapshot_date": "", "generated_at": "", "hits": 0, "producer": ""}
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
    return {
        "has_snapshot": True,
        "snapshot_date": str(doc.get("date") or meta.get("signal_date") or ""),
        "generated_at": str(meta.get("generated_at") or ""),
        "hits": int(stats.get("hits") or 0),
        "producer": str(meta.get("producer") or ""),
    }


def list_slots(ctx: Any) -> Dict[str, Any]:
    """返回全部可用插槽（内置默认 + 内置公用版 + 自定义/自动发现 Python 公式）与外部 Agent 提示词。"""
    cfg = _read_config(ctx)
    hidden = set(cfg.get("hidden_ids") or ())
    fdir = _formulas_dir(ctx)
    fdir_str = str(fdir) if fdir is not None else "data/panel_v2/selection/formulas"

    default_snap = _panel(ctx, "selection_latest")
    public_snap = read_slot_snapshot(ctx, BUILTIN_PUBLIC_ID)

    slots: List[Dict[str, Any]] = [
        {
            "id": BUILTIN_DEFAULT_ID,
            "name": "本机私有",
            "kind": "default",
            "desc": "读取本机主力选股快照（data/panel/selection_latest.json）",
            "builtin": True,
            "runnable": False,
            "editable": False,
            **_snap_summary(default_snap if isinstance(default_snap, dict) else None),
        },
        {
            "id": BUILTIN_PUBLIC_ID,
            "name": "通用选股",
            "kind": "builtin_public",
            "desc": "GitHub 公开通用版经典徽标去重公式（B1/B2/B3/B4/单针/砖形图三档/动能/周B1，0 绿砖、0 重叠）",
            "builtin": True,
            "runnable": True,
            "editable": False,
            **_snap_summary(public_snap),
        },
    ]

    seen_ids = set(RESERVED_IDS)
    for item in cfg.get("slots") or []:
        sid = str(item.get("id") or "").strip()
        if not SLOT_ID_RE.fullmatch(sid) or sid in seen_ids:
            continue
        seen_ids.add(sid)
        code = _read_formula_file(ctx, sid) or str(item.get("code") or "")
        ast_meta = extract_slot_meta_ast(code) if code else {}
        snap = read_slot_snapshot(ctx, sid)
        slots.append({
            "id": sid,
            "name": str(item.get("name") or ast_meta.get("name") or sid),
            "kind": "custom_python",
            "desc": str(item.get("desc") or ast_meta.get("desc") or "自定义 Python 选股公式"),
            "builtin": False,
            "runnable": bool(code.strip()),
            "editable": True,
            "formula_file": f"formulas/{sid}.py",
            "updated_at": str(item.get("updated_at") or ""),
            "code": code,
            **_snap_summary(snap),
        })

    # 自动发现外部 Agent 直接写入 formulas/<id>.py 的脚本
    if fdir is not None and fdir.is_dir():
        try:
            for p in sorted(fdir.glob("*.py"), key=lambda x: x.name):
                sid = p.stem.strip()
                if not SLOT_ID_RE.fullmatch(sid) or sid in seen_ids or sid in hidden:
                    continue
                seen_ids.add(sid)
                code = _read_formula_file(ctx, sid)
                ast_meta = extract_slot_meta_ast(code) if code else {}
                snap = read_slot_snapshot(ctx, sid)
                slots.append({
                    "id": sid,
                    "name": ast_meta.get("name") or sid,
                    "kind": "custom_python",
                    "desc": ast_meta.get("desc") or "由外部 Agent / 本地目录自动发现的 Python 公式",
                    "builtin": False,
                    "runnable": bool(code.strip()),
                    "editable": True,
                    "discovered": True,
                    "formula_file": f"formulas/{sid}.py",
                    "updated_at": "",
                    "code": code,
                    **_snap_summary(snap),
                })
        except OSError:
            pass

    return {
        "ok": True,
        "formulas_dir": fdir_str,
        "template": FORMULA_TEMPLATE,
        "agent_prompt": build_agent_prompt(fdir_str),
        "slots": slots,
    }


def slot_info(ctx: Any, slot_id: str) -> Optional[Dict[str, Any]]:
    sid = str(slot_id or "").strip() or BUILTIN_DEFAULT_ID
    for it in list_slots(ctx).get("slots") or []:
        if it.get("id") == sid:
            return it
    return None


def save_slot(ctx: Any, *, slot_id: str, name: str, desc: str, code: str) -> Dict[str, Any]:
    """新增或更新一个自定义 Python 公式插槽（含 AST 语法校验，不执行代码）。"""
    sid = str(slot_id or "").strip().lower()
    if not SLOT_ID_RE.fullmatch(sid):
        raise HTTPException(status_code=400, detail="插槽 ID 须为 1~32 位小写字母/数字/下划线/短横线，且以字母或数字开头")
    if sid in RESERVED_IDS:
        raise HTTPException(status_code=400, detail=f"插槽 ID {sid!r} 为内置保留名，请换一个自定义 ID")

    err = validate_formula_code(code)
    if err:
        raise HTTPException(status_code=400, detail=err)

    ast_meta = extract_slot_meta_ast(code)
    clean_name = str(name or "").strip()[:40] or ast_meta.get("name") or sid
    clean_desc = str(desc or "").strip()[:200] or ast_meta.get("desc") or "自定义 Python 选股公式"

    writer = getattr(ctx, "data_write_text", None)
    if not callable(writer):
        raise HTTPException(status_code=503, detail="插件文件写通道未就绪（ctx.data_write_text）")
    writer(f"formulas/{sid}.py", code)

    cfg = _read_config(ctx)
    now_s = _now()
    rec = {
        "id": sid,
        "name": clean_name,
        "desc": clean_desc,
        "kind": "custom_python",
        "updated_at": now_s,
    }
    slots_list = [x for x in cfg.get("slots") or [] if str(x.get("id") or "") != sid]
    slots_list.append(rec)
    cfg["slots"] = slots_list
    cfg["hidden_ids"] = [x for x in (cfg.get("hidden_ids") or []) if x != sid]
    _write_config(ctx, cfg)

    res = list_slots(ctx)
    saved = next((x for x in res["slots"] if x["id"] == sid), rec)
    return {"ok": True, "slot": saved, "slots": res["slots"]}


def delete_slot(ctx: Any, slot_id: str) -> Dict[str, Any]:
    """删除自定义插槽（内置 default / public_classic 禁止删除）。"""
    sid = str(slot_id or "").strip()
    if sid in RESERVED_IDS:
        raise HTTPException(status_code=400, detail=f"内置插槽 {sid!r} 不可删除")
    if not SLOT_ID_RE.fullmatch(sid):
        raise HTTPException(status_code=400, detail=f"非法插槽 ID：{sid!r}")

    cfg = _read_config(ctx)
    before = len(cfg.get("slots") or [])
    cfg["slots"] = [x for x in (cfg.get("slots") or []) if str(x.get("id") or "") != sid]
    fdir = _formulas_dir(ctx)
    has_disk_file = bool(fdir is not None and (fdir / f"{sid}.py").is_file())
    hidden = list(cfg.get("hidden_ids") or [])
    if has_disk_file and sid not in hidden:
        hidden.append(sid)
    cfg["hidden_ids"] = hidden

    if len(cfg["slots"]) == before and not has_disk_file:
        raise HTTPException(status_code=404, detail=f"未找到自定义插槽：{sid}")

    _write_config(ctx, cfg)
    res = list_slots(ctx)
    return {"ok": True, "deleted": sid, "slots": res["slots"]}
