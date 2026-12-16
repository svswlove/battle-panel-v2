# -*- coding: utf-8 -*-
"""concept 插件：概念追踪 Tab（root 挂载 `/api/concept.json`）。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.core import paths as core_paths
from app.shared.codes import suffix_of
from app.shared.plugin_kit import load_sibling_module

source, render = (load_sibling_module(__file__, __package__ or "", "concept", m) for m in ("source", "render"))
PLUGIN_ID, TEXT_DIR_NAME, BOARD_DB, NAMES_JSON = "concept", "concept_tracking", "ths_board.db", "stock_names"
_NAME_CODE_ALIASES = {"宇树科技": "688836.SH", "新能源车": "399417.SZ", "创业板指": "399006.SZ", "创业板": "395004.SZ", "数据要素": "399418.SZ", "中银证券": "601696.SH"}
_CHAIN_SPLIT, _TEMP_NAME_RE, _A_SHARE_TS = re.compile(r"[/、]"), re.compile(r"^(?:XD|XR|DR|N|C)(?=[\u4e00-\u9fff0-9A-Za-z])"), re.compile(r"^([0236]\d{5})\.(SH|SZ|BJ)$")
_NORM_FULLWIDTH = {**{ord(c): ord(c) - 0xFEE0 for c in "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９"}, 0x3000: 0x20}

_norm_name = lambda name: re.sub(r"\s+", "", str(name or "").translate(_NORM_FULLWIDTH))
_ts_code = lambda code6: f"{c}.{suffix_of(c) or 'SZ'}" if (c := str(code6 or "").strip()) else ""
_code_of_stock = lambda name, n2c: code if (nm := str(name or "").strip()) and (code := n2c(nm) or "") and _A_SHARE_TS.match(code) else ""

def _name_table(ctx: Any) -> dict[str, Any]:
    names, surface, doc = {}, {}, None
    if callable(reader := getattr(ctx, "json_read", None)):
        try:
            doc = reader(NAMES_JSON)
        except Exception:  # noqa: BLE001
            pass
    if isinstance(raw := (doc.get("names") if isinstance(doc, dict) else None), dict):
        ambiguous: set[str] = set()
        for code6, nm in raw.items():
            code6, key = str(code6 or "").strip(), _norm_name(nm)
            if not key or len(code6) != 6 or not code6.isdigit() or code6[:2] in ("88", "99") or key.endswith(("-W", "W")):
                continue
            ts = _ts_code(code6)
            ambiguous.add(key) if ((prev := names.get(key)) is not None and prev != ts) else names.setdefault(key, ts)
            nm_s = str(nm or "").strip()
            if (m := _TEMP_NAME_RE.match(nm_s)) and len(sk := _norm_name(nm_s[m.end():])) >= 3:
                surface.pop(sk, None) if ((ps := surface.get(sk)) is not None and ps != ts) else surface.setdefault(sk, ts)
        for key in ambiguous:
            names.pop(key, None)
    for alias, ts in _NAME_CODE_ALIASES.items():
        names.setdefault(_norm_name(alias), ts)
    return {"names": names, "surface": surface}

_name_to_code_map = lambda ctx: _name_table(ctx)["names"]

def _make_name_to_code(names: dict[str, str], surface: dict[str, str] | None = None):
    surf = surface or {}
    def resolve(name: Any) -> str:
        if not (key := _norm_name(name)):
            return ""
        return names[key] if key in names else (hits.pop() if (surf and len(hits := {c for s, c in surf.items() if key.startswith(s)}) == 1) else "")
    return resolve

def _backfill_chain_codes(payload: dict[str, Any], name_to_code=None) -> dict[str, Any]:
    if not callable(name_to_code):
        return payload
    try:
        for x in payload.get("chain") or []:
            for key in ("up", "mid", "down"):
                if (dk := key + "_detail") not in x:
                    x[dk] = [{"name": p, "code": _code_of_stock(p, name_to_code)} for p in (s.strip() for s in _CHAIN_SPLIT.split(str(x.get(key) or ""))) if p]
    except Exception:  # noqa: BLE001
        pass
    return payload

def _sector_names(ctx: Any) -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        conn = ctx.db_read(BOARD_DB)
    except Exception:  # noqa: BLE001
        return names
    try:
        for table in ("concept", "board"):
            try:
                for row in conn.execute(f"SELECT code, name FROM {table}").fetchall():
                    if len(row) >= 2 and (nm := str(row[1] or "").strip()):
                        names.setdefault(nm, str(row[0] or "").strip())
            except Exception:  # noqa: BLE001
                continue
    finally:
        conn.close()
    return names

def _concept_guide(why: str | None = None) -> str:
    base = core_paths.text_dir(TEXT_DIR_NAME) or (core_paths.SUMMER_DIR / "概念追踪")
    return "\n".join(([f"原因：{why}"] if why else []) + [
        f"缺文件：{source.MASTER_NAME} —— 概念页的唯一数据源（活跃/观察池/链位/已归档都从这里读）",
        f"放这里：{base / source.MASTER_NAME}",
        "怎么生成：python tools/seed_demo.py 一键铺一份自洽的演示数据（复盘 MD + 概念总表）；正式内容照仓库 docs/ 下的复盘/概念 MD 结构说明写",
    ])

def _load_mainline_by_code(ctx: Any) -> dict[str, dict[str, Any]]:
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
    raw_map = bc if isinstance(bc, dict) and bc else {str(r["code"]): r for r in (doc.get("sectors") or []) if isinstance(r, dict) and r.get("code")}
    return {
        str(code): {
            "code": str(r.get("code") or code), "name": str(r.get("name") or ""), "grade": str(r.get("grade") or ""),
            "score": r.get("mainline_score") if r.get("mainline_score") is not None else r.get("score"),
            "amv_state": str(r.get("amv_state") or ""), "lifecycle": str(r.get("lifecycle_cn") or r.get("label") or r.get("state") or ""),
            "crowd": r.get("crowd_score"), "crowd_warn": bool(r.get("crowd_warn")), "is_parasite": bool(r.get("is_parasite")),
            "d5_pp": r.get("d5_pp"), "pct": r.get("pct"), "asof": asof,
        }
        for code, r in raw_map.items() if isinstance(r, dict)
    }

def _load_event_by_slug(ctx: Any) -> dict[str, dict[str, Any]]:
    try:
        root = ctx.text_dir("event_ledger")
    except Exception:  # noqa: BLE001
        return {}
    if not (root and root.is_dir()):
        return {}
    today, out = datetime.now(timezone(timedelta(hours=8))).date(), {}
    rank = lambda r: (r["quiet"], r["days_ago"] if r["days_ago"] is not None else 99999)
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
                pass
        rec = {
            "id": str(doc.get("id") or path.stem), "name": str(doc.get("名称") or path.stem),
            "status": str(doc.get("状态") or ""), "last": last_raw, "days_ago": days_ago,
            "quiet": bool(days_ago is not None and days_ago > 90),
            "node_count": len(doc["节点"]) if isinstance(doc.get("节点"), list) else 0,
        }
        if slug not in out or rank(rec) < rank(out[slug]):
            out[slug] = rec
    return out

def build_concept_index(ctx: Any) -> dict[str, Any]:
    table = _name_table(ctx)
    resolve = _make_name_to_code(table["names"], table["surface"])
    raw = source.load_index(ctx.text_dir(TEXT_DIR_NAME), _sector_names(ctx), resolve)
    if raw.get("ok") is False:
        return dict(raw, guide=_concept_guide(str(raw.get("error") or "")))
    ml_map, ev_map, slug_sec = _load_mainline_by_code(ctx), _load_event_by_slug(ctx), getattr(source, "_SLUG_SECTOR_MAP", {})
    ev_of = lambda x: ev_map.get(x.get("slug") or "") or ev_map.get(x.get("name") or "")
    pcode_of = lambda a: ((s[0].get("code") if (s := a.get("sectors_list") or []) and isinstance(s[0], dict) else "") or slug_sec.get(a.get("slug") or "", ""))
    return _backfill_chain_codes({
        **raw,
        "active": [{**a, "mainline": ml_map.get(p) if (p := pcode_of(a)) else None, "event": ev_of(a)} for a in (raw.get("active") or [])],
        "watch": [{**w, "mainline": ml_map.get(w["codes"][0]) if (w.get("codes") or []) else None} for w in (raw.get("watch") or [])],
        "archived": [{**x, "mainline": ml_map.get(slug_sec.get(x.get("slug") or "", "")), "event": ev_of(x)} for x in (raw.get("archived") or [])],
        "chain": [dict(c) for c in (raw.get("chain") or [])],
    }, resolve)

def build_concept_detail(ctx: Any, slug: str) -> dict[str, Any]:
    r = source.load_detail(slug, ctx.text_dir(TEXT_DIR_NAME))
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error") or "概念概况缺失")
    return {"ok": True, "slug": r["slug"], "html": render.md_to_html(r["md"], _make_name_to_code(_name_table(ctx)["names"]))}

def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    @router.get("/concept.json")
    def concept(slug: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            return build_concept_detail(ctx, slug) if slug else build_concept_index(ctx)
        except HTTPException:
            raise
        except FileNotFoundError as e:
            raise HTTPException(status_code=503, detail=f"概念知识库不可用：{e}\n{_concept_guide()}")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"概念数据读取失败：{e}")
    return router
