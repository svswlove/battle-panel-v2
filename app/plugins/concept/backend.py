# -*- coding: utf-8 -*-
"""concept 插件：概念追踪 Tab（root 挂载 `/api/concept.json`）。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from app.core import paths as core_paths
from app.shared.plugin_kit import load_sibling_module

source = load_sibling_module(__file__, __package__ or "", "concept", "source")
render = load_sibling_module(__file__, __package__ or "", "concept", "render")

PLUGIN_ID, TEXT_DIR_NAME, BOARD_DB, NAMES_JSON = "concept", "concept_tracking", "ths_board.db", "stock_names"
_NAME_CODE_ALIASES: Dict[str, str] = {
    "宇树科技": "688836.SH", "新能源车": "399417.SZ", "创业板指": "399006.SZ",
    "创业板": "395004.SZ", "数据要素": "399418.SZ", "中银证券": "601696.SH",
}
_CHAIN_SPLIT = re.compile(r"[/、]")
_TEMP_NAME_RE = re.compile(r"^(?:XD|XR|DR|N|C)(?=[\u4e00-\u9fff0-9A-Za-z])")
_SURFACE_MIN_LEN = 3
_A_SHARE_TS = re.compile(r"^([0236]\d{5})\.(SH|SZ|BJ)$")
_NORM_FULLWIDTH = {
    **{ord(c): ord(c) - 0xFEE0 for c in
       "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
       "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９"},
    0x3000: 0x20,
}

def _norm_name(name: Any) -> str:
    return re.sub(r"\s+", "", str(name or "").translate(_NORM_FULLWIDTH))

def _ts_code(code6: str) -> str:
    c = str(code6 or "").strip()
    if not c:
        return ""
    if c[:3] == "920" or c[:1] in ("4", "8"):
        return c + ".BJ"
    return c + (".SH" if c[:1] in ("6", "5", "9") else ".SZ")

def _name_table(ctx: Any) -> Dict[str, Any]:
    names: Dict[str, str] = {}
    surface: Dict[str, str] = {}
    doc = None
    if callable(reader := getattr(ctx, "json_read", None)):
        try:
            doc = reader(NAMES_JSON)
        except Exception:  # noqa: BLE001
            doc = None
    raw = doc.get("names") if isinstance(doc, dict) else None
    if isinstance(raw, dict):
        ambiguous: set[str] = set()
        for code6, nm in raw.items():
            code6, key = str(code6 or "").strip(), _norm_name(nm)
            if not key or len(code6) != 6 or not code6.isdigit() or code6[:2] in ("88", "99") or key.endswith(("-W", "W")):
                continue
            ts = _ts_code(code6)
            if (prev := names.get(key)) is not None and prev != ts:
                ambiguous.add(key)
            else:
                names.setdefault(key, ts)
            nm_s = str(nm or "").strip()
            if (m := _TEMP_NAME_RE.match(nm_s)) and len(sk := _norm_name(nm_s[m.end():])) >= _SURFACE_MIN_LEN:
                if (prev_s := surface.get(sk)) is not None and prev_s != ts:
                    surface.pop(sk, None)
                else:
                    surface.setdefault(sk, ts)
        for key in ambiguous:
            names.pop(key, None)
    for alias, ts in _NAME_CODE_ALIASES.items():
        names.setdefault(_norm_name(alias), ts)
    return {"names": names, "surface": surface}

def _name_to_code_map(ctx: Any) -> Dict[str, str]:
    return _name_table(ctx)["names"]

def _make_name_to_code(names: Dict[str, str], surface: Optional[Dict[str, str]] = None):
    surf = surface or {}
    def resolve(name: Any) -> str:
        key = _norm_name(name)
        if not key:
            return ""
        if key in names:
            return names[key]
        if surf and len(hits := {c for s, c in surf.items() if key.startswith(s)}) == 1:
            return hits.pop()
        return ""
    return resolve

def _code_of_stock(name: Any, name_to_code) -> str:
    nm = str(name or "").strip()
    code = (name_to_code(nm) or "") if nm else ""
    return code if (code and _A_SHARE_TS.match(code)) else ""

def _backfill_chain_codes(payload: Dict[str, Any], name_to_code=None) -> Dict[str, Any]:
    if not callable(name_to_code):
        return payload
    try:
        for x in payload.get("chain") or []:
            for key in ("up", "mid", "down"):
                if (dk := key + "_detail") not in x:
                    parts = [p.strip() for p in _CHAIN_SPLIT.split(str(x.get(key) or "")) if p.strip()]
                    x[dk] = [{"name": p, "code": _code_of_stock(p, name_to_code)} for p in parts]
    except Exception:  # noqa: BLE001
        pass
    return payload

def _sector_names(ctx: Any) -> Dict[str, str]:
    names: Dict[str, str] = {}
    try:
        conn = ctx.db_read(BOARD_DB)
    except Exception:  # noqa: BLE001
        return names
    try:
        for table in ("concept", "board"):
            try:
                rows = conn.execute(f"SELECT code, name FROM {table}").fetchall()
            except Exception:  # noqa: BLE001
                continue
            for row in rows:
                try:
                    code, nm = row[0], str(row[1] or "").strip()
                except (TypeError, IndexError):
                    continue
                if nm and nm not in names:
                    names[nm] = str(code or "").strip()
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    return names

def _concept_guide(why: Optional[str] = None) -> str:
    base = core_paths.text_dir(TEXT_DIR_NAME) or (core_paths.SUMMER_DIR / "概念追踪")
    return "\n".join(([f"原因：{why}"] if why else []) + [
        f"缺文件：{source.MASTER_NAME} —— 概念页的唯一数据源（活跃/观察池/链位/已归档都从这里读）",
        f"放这里：{base / source.MASTER_NAME}",
        "怎么生成：python tools/seed_demo.py 一键铺一份自洽的演示数据（复盘 MD + 概念总表）；"
        "正式内容照仓库 docs/ 下的复盘/概念 MD 结构说明写",
    ])

def _load_mainline_by_code(ctx: Any) -> Dict[str, Dict[str, Any]]:
    doc = None
    for key in ("amv_mainline_v3_latest", "amv_mainline_latest"):
        try:
            doc = ctx.panel_json(key)
        except Exception:  # noqa: BLE001
            doc = None
        if isinstance(doc, dict) and (doc.get("by_code") or doc.get("sectors")):
            break
    if not isinstance(doc, dict):
        return {}
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    asof = str(meta.get("asof") or doc.get("date") or doc.get("asof") or "").strip()
    bc = doc.get("by_code")
    raw_map = bc if isinstance(bc, dict) and bc else {
        str(r["code"]): r for r in (doc.get("sectors") or []) if isinstance(r, dict) and r.get("code")
    }
    return {
        str(code): {
            "code": str(r.get("code") or code), "name": str(r.get("name") or ""),
            "grade": str(r.get("grade") or ""),
            "score": r.get("mainline_score") if r.get("mainline_score") is not None else r.get("score"),
            "amv_state": str(r.get("amv_state") or ""),
            "lifecycle": str(r.get("lifecycle_cn") or r.get("label") or r.get("state") or ""),
            "crowd": r.get("crowd_score"), "crowd_warn": bool(r.get("crowd_warn")),
            "is_parasite": bool(r.get("is_parasite")), "d5_pp": r.get("d5_pp"),
            "pct": r.get("pct"), "asof": asof,
        }
        for code, r in raw_map.items() if isinstance(r, dict)
    }

def _load_event_by_slug(ctx: Any) -> Dict[str, Dict[str, Any]]:
    try:
        root = ctx.text_dir("event_ledger")
    except Exception:  # noqa: BLE001
        return {}
    if root is None or not root.is_dir():
        return {}
    today = datetime.now(timezone(timedelta(hours=8))).date()
    out: Dict[str, Dict[str, Any]] = {}
    for path in sorted(root.glob("*.json")):
        if path.name.startswith("_"):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(doc, dict) or not (slug := str(doc.get("concept_slug") or doc.get("主题") or "").strip()):
            continue
        last_raw, days_ago = str(doc.get("最近进展日") or "").strip(), None
        if len(last_raw) == 10:
            try:
                days_ago = (today - datetime.strptime(last_raw, "%Y-%m-%d").date()).days
            except ValueError:
                days_ago = None
        nodes = doc.get("节点") if isinstance(doc.get("节点"), list) else []
        rec = {
            "id": str(doc.get("id") or path.stem), "name": str(doc.get("名称") or path.stem),
            "status": str(doc.get("状态") or ""), "last": last_raw, "days_ago": days_ago,
            "quiet": bool(days_ago is not None and days_ago > 90), "node_count": len(nodes),
        }
        prev = out.get(slug)
        key_fn = lambda r: (r["quiet"], r["days_ago"] if r["days_ago"] is not None else 99999)
        if prev is None or key_fn(rec) < key_fn(prev):
            out[slug] = rec
    return out

def build_concept_index(ctx: Any) -> Dict[str, Any]:
    table = _name_table(ctx)
    resolve = _make_name_to_code(table["names"], table["surface"])
    raw = source.load_index(ctx.text_dir(TEXT_DIR_NAME), _sector_names(ctx), resolve)
    if raw.get("ok") is False:
        return dict(raw, guide=_concept_guide(str(raw.get("error") or "")))
    data = dict(raw)
    ml_map, ev_map, slug_sec = _load_mainline_by_code(ctx), _load_event_by_slug(ctx), getattr(source, "_SLUG_SECTOR_MAP", {})
    ev_of = lambda x: ev_map.get(x.get("slug") or "") or ev_map.get(x.get("name") or "")
    pcode_of = lambda a: ((s[0].get("code") if (s := a.get("sectors_list") or []) and isinstance(s[0], dict) else "")
                          or slug_sec.get(a.get("slug") or "", ""))
    data["active"] = [{**a, "mainline": ml_map.get(p) if (p := pcode_of(a)) else None, "event": ev_of(a)} for a in (raw.get("active") or [])]
    data["watch"] = [{**w, "mainline": ml_map.get(w["codes"][0]) if (w.get("codes") or []) else None} for w in (raw.get("watch") or [])]
    data["archived"] = [{**x, "mainline": ml_map.get(slug_sec.get(x.get("slug") or "", "")), "event": ev_of(x)} for x in (raw.get("archived") or [])]
    data["chain"] = [dict(c) for c in (raw.get("chain") or [])]
    return _backfill_chain_codes(data, resolve)

def build_concept_detail(ctx: Any, slug: str) -> Dict[str, Any]:
    r = source.load_detail(slug, ctx.text_dir(TEXT_DIR_NAME))
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "概念概况缺失")
    return {"ok": True, "slug": r["slug"], "html": render.md_to_html(r["md"], _make_name_to_code(_name_table(ctx)["names"]))}

def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    @router.get("/concept.json")
    def concept(slug: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        try:
            return build_concept_detail(ctx, slug) if slug else build_concept_index(ctx)
        except HTTPException:
            raise
        except FileNotFoundError as e:
            raise HTTPException(status_code=503, detail=f"概念知识库不可用：{e}\n{_concept_guide()}")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"概念数据读取失败：{e}")
    return router
