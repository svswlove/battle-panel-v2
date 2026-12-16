# -*- coding: utf-8 -*-
"""concept · Markdown 知识库表格/链位/板块规则纯解析器（零 IO 与零 db/common）。"""
from __future__ import annotations

import re
from typing import Callable, Mapping

NameResolver = Callable[[str], str]
_COOL_KEYS = ("降温", "回撤", "蓄势", "退潮", "防守", "冷却", "待归档", "归档", "破位", "破线", "全破", "同跌", "跟跌", "失守", "证伪", "夭折", "结束", "随市回落", "份额转出", "底部磨", "涨价未验")
_HOT_HEAD_KEYS = ("主升", "量产元年", "独立主线", "分化上行", "农化续强", "万科收复", "防御回补")
_HOT_KEYS = ("催化", "放量", "启动", "量产", "点火", "收复", "站线", "续强", "钱进场", "钱回补")
_WARM_KEYS = ("兑现", "验证", "回落", "高位", "分歧", "止跌", "吐回", "回补")
_TAIL_DOWN_KEYS = ("分歧", "回调", "回落", "分化", "未进", "未起", "未验", "未续", "未认", "试水", "待开工", "等新车", "仍无公告", "无新催化", "钱撤", "钱续撤", "钱先撤", "回吐")
_NEG_TAIL_KEYS = ("结束", "证伪", "夭折", "失守", "破位", "全破", "破线扩", "仍无公告", "无新催化", "钱续撤", "钱撤")
_SLUG_SECTOR_MAP = {
    "物理AI": "999001.TI", "AI应用数据要素": "999002.TI", "极端天气厄尔尼诺链": "999018.TI", "兵装重组": "886101.TI", "AI短剧出版传媒": "886060.TI",
    "房地产现房销售": "881153.TI", "汽车华为智行链": "885834.TI", "稀土永磁": "885343.TI", "磷化铟InP": "881129.TI", "PCB覆铜板": "884092.TI",
    "MLCC": "886112.TI", "薄膜铌酸锂TFLN": "886033.TI", "光通信CPO": "886033.TI", "玻璃基板": "886111.TI", "CRO创新药": "885927.TI",
    "风电海上风电": "881280.TI", "光伏反内卷": "881279.TI", "数字货币稳定币": "885866.TI", "中药": "881141.TI", "铜工业金属": "884054.TI",
    "量子安全": "885730.TI", "大消费扩内需": "881160.TI", "国产DUV光刻机量产": "886054.TI", "电子特气": "881172.TI", "光刻胶": "885864.TI",
    "先进存储DRAM": "886042.TI", "固态电池": "886032.TI", "商业航天": "886078.TI",
}
_THS_CODE_RE, _NUM_RE = re.compile(r"\b(\d{6}\.(?:TI|SH|SZ|BJ))\b"), re.compile(r"[+\-\u2212]\s*\d+(?:\.\d+)?")
_CHAIN_OUTER_SEP, _CHAIN_INNER_SEP = "/+→、，；;", "/、，；;"
_CHAIN_LABEL_MARK_RE, _ASCII_WORD_RE = re.compile(r"[：=]"), re.compile(r"[0-9A-Za-z]")

_clean = lambda s: re.sub(r"\*\*", "", s or "").strip()
_stage_short = lambda stage: re.sub(r"[（(].*$", "", c := _clean(stage)).strip() or c
_field = lambda d, *keys: next((v for k in keys for hk, v in d.items() if k in hk), "")
_pick_section = lambda secs, *kws: next((s for s in secs if any(k in s["title"] for k in kws)), None)
_extract_updated = lambda md: m.group(1) if (m := re.search(r"最后更新[：:]\s*(\d{4}-\d{2}-\d{2})", md or "")) else ""
_watch_kind = lambda amv: "bull" if (s := _clean(amv)).startswith("多") else ("bear" if s.startswith("空") else "na")
_split_targets = lambda cell: [] if not (s := _clean(cell)) or s == "—" else [t.strip() for t in re.split(r"[/、]", s) if t.strip()]
_safe_slug = lambda slug: None if not (s := str(slug or "").strip()) or s in (".", "..") or any(ch in s for ch in '/\\:*?"<>|') else s

def _heat(stage) -> str:
    parts = re.split(r"[·・]", _stage_short(stage))
    head, tail = (parts[0].strip() if parts else ""), "·".join(parts[1:])
    if any(k in head for k in _COOL_KEYS):
        return "warm" if "破位回补" in head else "cool"
    if any(k in tail for k in _NEG_TAIL_KEYS):
        return "cool"
    if any(k in head for k in _HOT_HEAD_KEYS):
        return "hot"
    if any(k in head for k in _HOT_KEYS) or any(k in tail for k in ("钱进场", "钱回补")):
        return "warm" if any(k in tail for k in _TAIL_DOWN_KEYS) else "hot"
    return "warm"

def _resolve_code(name: str, name_to_code: NameResolver | None) -> str:
    try:
        return str(name_to_code(name) or "") if callable(name_to_code) else ""
    except Exception:  # noqa: BLE001
        return ""

_targets_detail = lambda cell, n2c=None: [{"name": nm, "code": _resolve_code(nm, n2c)} for nm in _split_targets(cell)]
_table_dicts = lambda lines: [{h[i]: (r[i] if i < len(r) else "") for i in range(len(h))} for r in rows] if (t := _table(lines)) and (h := t[0]) and (rows := t[1]) is not None else []
_watch_sectors = lambda sectors: [{"name": _THS_CODE_RE.sub("", p).strip(" ·,，/\t") or p, "code": (codes[0] if (codes := _THS_CODE_RE.findall(p)) else "")} for p in (x.strip() for x in re.split(r"\s*/\s*", _clean(sectors)) if x.strip())]

def _name_slug(cell):
    raw = (cell or "").strip()
    if not (m := re.match(r"\[([^\]]+)\]\(([^)]+)\)", raw)):
        return _clean(raw), None
    slug = next((p for p in m.group(2).strip().replace("\\", "/").split("/") if p and p not in (".", "..")), "")
    return _clean(m.group(1).strip()), (_safe_slug(slug) or None)

def _sections(md: str) -> list[dict]:
    secs, cur = [], {"title": "", "lines": []}
    for ln in md.splitlines():
        if m := re.match(r"^#{2,3}\s+(.*)$", ln):
            secs.append(cur)
            cur = {"title": m.group(1).strip(), "lines": []}
        else:
            cur["lines"].append(ln)
    return [s for s in (*secs, cur) if s["title"]]

def _table(lines):
    raw = [[c.strip() for c in s.strip("|").split("|")] for ln in lines if (s := ln.strip()).startswith("|") and s.endswith("|")]
    raw = [r for r in raw if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
    return (raw[0], raw[1:]) if len(raw) >= 2 else ([], [])

def _watch_deltas(amv) -> list[float]:
    out = []
    for m in _NUM_RE.findall(_clean(amv)):
        try:
            out.append(float(m.replace("\u2212", "-").replace(" ", "")))
        except ValueError:
            pass
    return out

def _chain_split(text: str, seps: str) -> list[str]:
    out, buf = [], []
    for i, ch in enumerate(text):
        latin = ch == "/" and 0 < i < len(text) - 1 and _ASCII_WORD_RE.match(text[i - 1]) and _ASCII_WORD_RE.match(text[i + 1])
        if ch in seps and not latin:
            if tok := "".join(buf).strip():
                out.append(tok)
            buf = []
        else:
            buf.append(ch)
    if tok := "".join(buf).strip():
        out.append(tok)
    return out

def _chain_segments(text: str) -> list[tuple[str, bool]]:
    segs, buf, depth = [], [], 0
    def flush(in_grp: bool) -> None:
        if tok := "".join(buf).strip():
            segs.append((tok, in_grp))
        buf.clear()
    for ch in text:
        if ch in "（(":
            flush(False) if depth == 0 else buf.append(ch)
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
            flush(True) if depth == 0 else buf.append(ch)
        else:
            buf.append(ch)
    flush(False)
    return segs

def _chain_item(tok: str, in_group: bool, n2c: NameResolver | None, as_label: bool = False, allow_trim: bool = False) -> dict:
    code = ""
    if not as_label:
        code = _resolve_code(tok, n2c)
        if not code and allow_trim and callable(n2c):
            code = next((c for end in range(len(tok) - 1, 1, -1) if (c := _resolve_code(tok[:end], n2c))), "")
    return {"name": tok, "code": code, "kind": "stock" if code else "label", "in_group": bool(in_group)}

def _chain_detail(cell, name_to_code: NameResolver | None = None) -> list[dict]:
    if not (text := _clean(cell)) or text == "—":
        return []
    out: list[dict] = []
    for seg, in_grp in _chain_segments(text):
        seps = _CHAIN_INNER_SEP if in_grp else _CHAIN_OUTER_SEP
        if m := _CHAIN_LABEL_MARK_RE.search(seg):
            out.extend(_chain_item(t, in_grp, name_to_code, as_label=True) for t in _chain_split(seg[:m.start()], seps))
            out.extend(_chain_item(t, in_grp, name_to_code, as_label=not in_grp, allow_trim=True) for t in _chain_split(seg[m.end():], seps))
        else:
            out.extend(_chain_item(t, in_grp, name_to_code, as_label=not in_grp) for t in _chain_split(seg, seps))
    return out

def _sector_resolve(tok, names: Mapping[str, str]):
    if not tok:
        return None, "", ""
    if tok in names:
        return names[tok], "精确", tok
    if (tok + "概念") in names:
        return names[tok + "概念"], "加概念", tok + "概念"
    hits = [n for n in names if tok in n]
    return (names[hits[0]], "唯一包含", hits[0]) if len(hits) == 1 else (None, "", "")

def _active_sectors(name, names: Mapping[str, str], slug: str | None = None) -> list[dict]:
    if slug and slug in _SLUG_SECTOR_MAP and names:
        if hit := next(((nm, c) for nm, c in names.items() if c == _SLUG_SECTOR_MAP[slug]), None):
            return [{"name": hit[0], "code": hit[1], "src": "主参照"}]
    for t in sorted({x.strip() for x in re.split(r"[/、·]", name or "") if x.strip()}, key=lambda x: (-len(x), x)):
        code, src, real = _sector_resolve(t, names)
        if code:
            return [{"name": real, "code": code, "src": src}]
    return []

def _build_sector_map(active, watch) -> dict:
    codes = {c: w["name"] for w in watch for c in w.get("codes", [])}
    names: list[str] = []
    for a in active:
        for s in a.get("sectors_list") or []:
            if isinstance(s, dict) and s.get("code"):
                codes.setdefault(s["code"], a["name"])
        for tok in (a["name"], *(t.strip() for t in re.split(r"[/、]", a["name"]) if t.strip())):
            if tok not in names:
                names.append(tok)
    return {"codes": codes, "names": names}
