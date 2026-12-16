# -*- coding: utf-8 -*-
"""news 插件后端：「消息」与「今日快讯」的只读端点。"""
from __future__ import annotations

import importlib.util as _ilu
import json
import re
import sys as _sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import get_sim_context, is_replay


def _load_sibling(name: str):
    for mp in ([f"{__package__}.{name}"] if __package__ else []) + [f"app.plugins.news.{name}"]:
        try:
            return __import__(mp, fromlist=[name])
        except ImportError:
            pass
    alias = f"_panel_v2_news_{name}"
    if alias in _sys.modules:
        return _sys.modules[alias]
    spec = _ilu.spec_from_file_location(alias, Path(__file__).resolve().parent / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 news/{name}.py")
    mod = _ilu.module_from_spec(spec)
    _sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


_ingest, _cleaning, _grading = _load_sibling("ingest"), _load_sibling("cleaning"), _load_sibling("grading")

TZ = timezone(timedelta(hours=8))
USABILITY_ORDER = ("U0", "U1", "U2", "U3", "U4", "U5")
TRADEABLE = ("U1", "U2")
VIEWS = ("major", "mine", "tradeable", "all", "unclassified", "must", "important")
DEFAULT_VIEW = "home"
RULE_FILE, _rule_cache = _grading.RULE_FILE, _grading._rule_cache
STALE_MINUTES, DEFAULT_LIMIT, MAX_LIMIT = 90, 50, 200

_NEWS_JOIN = (
    "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
    "LEFT JOIN news_group_member m ON m.uid = r.uid LEFT JOIN news_group g ON g.group_id = m.group_id "
)
_GROUP_SOURCES_EXPR = (
    "COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 "
    "JOIN news_raw r2 ON r2.uid = m2.uid WHERE m2.group_id = g.group_id), 1) AS group_sources "
)
_NEWS_COLS = (
    "r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, "
    "r.stock_codes, r.stock_names, r.stocks_json, r.source_level, r.parse_warn, t.usability, m.group_id"
)
_VIEW_PRED = {
    "major": lambda r: int(r.get("major") or 0) >= 1,
    "must": lambda r: int(r.get("importance") or 1) >= 3,
    "important": lambda r: int(r.get("importance") or 1) >= 2,
    "unclassified": lambda r: r.get("usability") == "U0",
    "mine": lambda r: bool(r.get("mine")),
    "tradeable": lambda r: r.get("usability") in TRADEABLE,
}


def _sim_replay_clock() -> Tuple[bool, int, Optional[datetime]]:
    if not is_replay():
        return False, 0, None
    sc = get_sim_context()
    epoch = int(getattr(sc, "as_of_epoch", 0) or 0)
    if epoch > 0:
        return True, epoch, datetime.fromtimestamp(epoch, TZ)
    d8 = str(getattr(sc, "as_of_date", "") or "").replace("-", "")[:8]
    hms = str(getattr(sc, "as_of_time", "") or "15:00:00").strip()
    if len(d8) == 8 and d8.isdigit():
        try:
            dt = datetime.strptime(f"{d8} {hms[:8]}", "%Y%m%d %H:%M:%S").replace(tzinfo=TZ)
            return True, int(dt.timestamp()), dt
        except ValueError:
            pass
    return True, 0, None


def _iso_min(ts: Optional[int]) -> str:
    return datetime.fromtimestamp(int(ts), TZ).strftime("%m-%d %H:%M") if ts else ""


def _hm(ts: Optional[int]) -> str:
    return datetime.fromtimestamp(int(ts), TZ).strftime("%H:%M") if ts else "--:--"


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).strip().replace(" ", "T"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def _codes(raw: str) -> List[str]:
    return [c for c in (raw or "").split(" ") if c]


def _normalize_code6(raw: str) -> str:
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", (raw or "").strip())
    return m.group(1) if m else ""


def _parse_stocks_json(raw: Optional[str]) -> Dict[str, str]:
    s = (raw or "").strip()
    if not s or s == "[]":
        return {}
    try:
        items = json.loads(s)
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, str] = {}
    for it in (items if isinstance(items, list) else ()):
        if isinstance(it, dict):
            c6 = _normalize_code6(str(it.get("StockID") or it.get("stock_id") or it.get("code") or it.get("Code") or it.get("secu_code") or ""))
            nm = str(it.get("name") or it.get("Name") or it.get("stock_name") or it.get("short_name") or "").strip()
            if c6 and nm and c6 not in out:
                out[c6] = nm
    return out


def _resolve_code_names(codes: List[str], merged_names: Dict[str, str], row_stocks: Dict[str, str], focus_names: Dict[str, str]) -> List[str]:
    return [(merged_names.get(c) or row_stocks.get(c) or focus_names.get(c) or "").strip() or c for c in codes]


def _code_in_text(code: str, text: str, names: Optional[dict], extra_names: Optional[dict] = None) -> bool:
    if not code or not text:
        return False
    if re.search(r"(?<!\d)" + re.escape(code) + r"(?!\d)", text):
        return True
    name = (names or {}).get(code) or (extra_names or {}).get(code)
    return bool(name) and name in text


def _focus_info(ctx) -> Tuple[Optional[set], Dict[str, str], str]:
    try:
        doc = ctx.panel_json("focus_levels")
    except FileNotFoundError:
        return None, {}, "focus_levels.json 不存在"
    except Exception as exc:  # noqa: BLE001
        return None, {}, f"{type(exc).__name__}: {exc}"
    items = (doc or {}).get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return None, {}, "focus_levels.json 缺少 items 数组"
    out, fnames = set(), {}
    for it in items:
        if isinstance(it, dict):
            six = str(it.get("code") or "").strip().split(".")[0]
            if len(six) == 6 and six.isdigit():
                out.add(six)
                nm = str(it.get("name") or "").strip()
                if nm and six not in fnames:
                    fnames[six] = nm
    return out, fnames, ""


def _strip_internal(row: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in row.items() if k not in ("_codes_all", "_names_all")}


def register(ctx):  # noqa: ANN001
    _ingest.bind_ctx(ctx)
    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        reg("news.ingest", lambda trigger="manual": _ingest.run(trigger=trigger, ctx=ctx))
    router = APIRouter()
    _names_cache: Dict[str, Any] = {}

    def _conn_or_503():
        try:
            return ctx.db_read("news.db")
        except FileNotFoundError as exc:
            raise HTTPException(503, f"快讯库不可用：{exc}（先确认采集侧已跑过一次）")
        except PermissionError as exc:
            raise HTTPException(503, f"快讯库未授权：{exc}")

    def _query_rows(sql: str, args: List[Any] = ()) -> List[Dict[str, Any]]:  # type: ignore[assignment]
        conn = _conn_or_503()
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()

    def _load_names() -> Dict[str, str]:
        if "v" not in _names_cache:
            names: Dict[str, str] = {}
            try:
                doc = ctx.json_read("stock_names")
                if isinstance(doc, dict):
                    for sec in ("etfs", "names"):
                        if isinstance(sub := doc.get(sec), dict):
                            names.update({str(k): str(v) for k, v in sub.items() if v})
            except Exception:  # noqa: BLE001
                pass
            _names_cache["v"] = names
        return _names_cache["v"]

    def _dates() -> List[str]:
        return [r["trade_date"] for r in _query_rows("SELECT trade_date, COUNT(*) AS n FROM news_raw WHERE trade_date <> '' GROUP BY trade_date ORDER BY trade_date DESC LIMIT 7")]

    def _latest_date() -> str:
        rows = _query_rows("SELECT trade_date FROM news_raw WHERE trade_date <> '' ORDER BY trade_date DESC LIMIT 1")
        return (rows[0]["trade_date"] if rows else "") or ""

    def _enrich_raw_rows(rows: List[Dict[str, Any]], focus: Optional[set], focus_names: Dict[str, str], kw: str = "", target_code6: str = "", target_name: str = "") -> List[Dict[str, Any]]:
        names, out = _load_names(), []
        for row in rows:
            row["title_show"] = _cleaning.clean_title_show(row.get("title"), row.get("content"))
            text = (row.get("title") or "") + " " + (row.get("content") or "")
            row_stocks, raw_codes = _parse_stocks_json(row.get("stocks_json")), _codes(row.get("stock_codes") or "")
            codes_all = [c for c in raw_codes if _code_in_text(c, text, names, row_stocks)]
            if target_code6:
                extra = {**row_stocks, **({target_code6: target_name} if target_name and target_code6 not in row_stocks else {})}
                if not _code_in_text(target_code6, text, names, extra):
                    continue
                if target_code6 not in codes_all:
                    codes_all = [target_code6] + codes_all
            names_all = _resolve_code_names(codes_all, names, row_stocks, focus_names)
            if kw and kw not in text and kw not in codes_all and kw not in " ".join(names_all):
                continue
            row.update({
                "codes": codes_all[:2], "codes_more": max(0, len(codes_all) - 2),
                "codes_dropped": max(0, len(raw_codes) - sum(1 for c in raw_codes if c in codes_all)),
                "names": names_all[:2], "_codes_all": codes_all, "_names_all": names_all,
                "time": _hm(row.get("source_ts")), "usability": (row.get("usability") or "U0").strip().upper(),
                "mine": bool(focus is not None and set(codes_all) & focus),
            })
            for k in ("stock_codes", "stock_names", "stocks_json"):
                row.pop(k, None)
            out.append(row)
        return out

    def _fold_and_grade(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        rules = _grading.load_grading_rules(RULE_FILE)
        return [_strip_internal({**rep, **_grading.grade_row(rep, rules)}) for rep in (_cleaning.merge_cluster(m) for m in _cleaning.cluster_rows(rows))]

    def _fetch_day_raw(date8: str, keyword: str = "", focus: Optional[set] = None, focus_names: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        in_rep, _, _ = _sim_replay_clock()
        gn = "1 AS group_n" if in_rep else "COALESCE(g.member_count, 1) AS group_n"
        sql, args, kw = f"SELECT {_NEWS_COLS}, {gn}, {_GROUP_SOURCES_EXPR} {_NEWS_JOIN} WHERE r.trade_date = ?", [date8], (keyword or "").strip()
        if kw:
            sql += " AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ?)"
            args.extend([f"%{kw}%"] * 4)
        return _enrich_raw_rows(_query_rows(sql + " ORDER BY r.source_ts DESC, r.uid", args), focus, focus_names or {}, kw=kw)

    def _load_day_clusters(date8: str, keyword: str = "", focus: Optional[set] = None, focus_names: Optional[Dict[str, str]] = None) -> Tuple[List[Dict[str, Any]], int]:
        raw = _fetch_day_raw(date8, keyword, focus, focus_names)
        return _fold_and_grade(raw), len(raw)

    def _load_by_code(code6: str, end_date8: str, span_days: int, keyword: str = "", focus: Optional[set] = None, focus_names: Optional[Dict[str, str]] = None, hide_noise: bool = False) -> List[Dict[str, Any]]:
        fnames = focus_names or {}
        stock_name = (_load_names().get(code6) or fnames.get(code6) or "").strip()
        try:
            start_date8 = (datetime.strptime(end_date8, "%Y%m%d") - timedelta(days=max(1, span_days) - 1)).strftime("%Y%m%d")
        except ValueError:
            start_date8 = end_date8
        sql = f"SELECT {_NEWS_COLS}, COALESCE(g.member_count, 1) AS group_n, {_GROUP_SOURCES_EXPR} {_NEWS_JOIN} WHERE r.trade_date >= ? AND r.trade_date <= ? AND (r.stock_codes LIKE ? OR r.title LIKE ? OR r.content LIKE ?)"
        args: List[Any] = [start_date8, end_date8, f"%{code6}%", f"%{stock_name or code6}%", f"%{stock_name or code6}%"]
        kw = (keyword or "").strip()
        if kw:
            sql += " AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ?)"
            args.extend([f"%{kw}%"] * 4)
        folded = _fold_and_grade(_enrich_raw_rows(_query_rows(sql + " ORDER BY r.source_ts DESC, r.uid", args), focus, fnames, kw=kw, target_code6=code6, target_name=stock_name))
        if hide_noise:
            folded = [r for r in folded if not r.get("is_noise")]
        folded.sort(key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
        return folded

    def _slice_view(clusters: List[Dict[str, Any]], view: str, hide_noise: bool = False) -> List[Dict[str, Any]]:
        pred = _VIEW_PRED.get(view)
        sel = [r for r in clusters if (pred(r) if pred else True) and (not hide_noise or not r.get("is_noise"))]
        key = (lambda r: (-int(r.get("importance") or 1), int(bool(r.get("is_noise"))), -(r.get("source_ts") or 0), r["uid"])) if view == "all" else (lambda r: (-(r.get("source_ts") or 0), r["uid"]))
        sel.sort(key=key)
        return sel

    def _cleaning_summary(clusters: List[Dict[str, Any]], raw_total: int) -> Dict[str, Any]:
        gc = {"S": 0, "A": 0, "B": 0, "C": 0}
        for r in clusters:
            if (g := str(r.get("grade") or "B")) in gc:
                gc[g] += 1
        return {"raw_total": raw_total, "dedup_total": len(clusters), "removed": max(0, raw_total - len(clusters)), "noise_total": sum(1 for r in clusters if r.get("is_noise")), "grade_counts": gc}

    def _health() -> Dict[str, Any]:
        conn, run_log_ok_at = _conn_or_503(), None
        try:
            as_of = conn.execute("SELECT MAX(source_ts) AS ts, MAX(fetched_at) AS ft FROM news_raw").fetchone()
            fetched_max_at = (as_of["ft"] if as_of else None) or None
            states = [dict(r) for r in conn.execute("SELECT source, status, status_reason, last_success_at, last_nonempty_at, last_error FROM source_state ORDER BY source").fetchall()]
            try:
                rl = conn.execute("SELECT MAX(finished_at) AS fin FROM run_log WHERE status = 'ok'").fetchone()
                run_log_ok_at = (rl["fin"] if rl else None) or None
            except Exception:  # noqa: BLE001
                pass
        finally:
            conn.close()
        as_of_ts = (as_of["ts"] if as_of else None) or None
        in_rep, _, rep_dt = _sim_replay_clock()
        if in_rep:
            now = rep_dt or datetime.now(TZ)
            return {"as_of_ts": as_of_ts, "as_of": _iso_min(as_of_ts), "as_of_hm": _hm(as_of_ts), "last_success_at": now.strftime("%Y-%m-%d %H:%M"), "lag_collect_min": 0, "lag_data_min": int((now.timestamp() - as_of_ts) // 60) if as_of_ts else None, "warn": "", "schedule_mode": "replay", "replay": True, "sources": states}
        now = datetime.now(TZ)
        dts = [dt for raw in [*(s.get("last_success_at") for s in states), run_log_ok_at, fetched_max_at] if (dt := _parse_dt(raw))]
        newest = max(dts) if dts else None
        lag_c = int((now - newest).total_seconds() // 60) if newest else None
        lag_d = int((newest.timestamp() - as_of_ts) // 60) if (newest and as_of_ts) else None
        warn = (f"采集掉队：最后一次成功抓取在 {lag_c} 分钟前" if (lag_c is not None and lag_c > STALE_MINUTES) else (f"源站 {lag_d} 分钟无新条目（采集正常）" if (lag_d is not None and lag_d > STALE_MINUTES) else ""))
        return {"as_of_ts": as_of_ts, "as_of": _iso_min(as_of_ts), "as_of_hm": _hm(as_of_ts), "last_success_at": newest.strftime("%Y-%m-%d %H:%M") if newest else "", "lag_collect_min": lag_c, "lag_data_min": lag_d, "warn": warn, "schedule_mode": "on_demand", "sources": states}

    def _resolve_date8(date: str) -> str:
        if not (date8 := (date or "").strip() or _latest_date()):
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        return date8

    @router.get("/meta")
    def meta(date: str = Query(""), q: str = Query("")) -> Dict[str, Any]:
        date8 = _resolve_date8(date)
        focus, focus_names, focus_reason = _focus_info(ctx)
        clusters, raw_total = _load_day_clusters(date8, q, focus, focus_names)
        return {"ok": True, "date": date8, "dates": _dates(), "latest_date": _latest_date(), "counts": {v: len(_slice_view(clusters, v)) for v in VIEWS}, "cleaning": _cleaning_summary(clusters, raw_total), "health": _health(), "focus": {"ok": focus is not None, "count": len(focus or ()), "reason": focus_reason}, "cooldown": _ingest.cooldown_left()}

    @router.get("/list")
    def list_rows(view: str = Query("major"), date: str = Query(""), q: str = Query(""), code: str = Query(""), days: int = Query(0, ge=0, le=365), hide_noise: bool = Query(False), limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT), offset: int = Query(0, ge=0)) -> Dict[str, Any]:
        if view not in VIEWS:
            raise HTTPException(400, f"view 只支持 {'/'.join(VIEWS)}")
        date8 = _resolve_date8(date)
        focus, focus_names, focus_reason = _focus_info(ctx)
        extra: Dict[str, Any] = {}
        if code_raw := (code or "").strip():
            code6, span = _normalize_code6(code_raw), (days if days > 0 else 30)
            rows = _load_by_code(code6, date8, span, q, focus, focus_names, hide_noise=hide_noise) if code6 else []
            extra = {"code": code6, "days": span}
        else:
            rows = _slice_view(_load_day_clusters(date8, q, focus, focus_names)[0], view, hide_noise=hide_noise)
        return {"ok": True, "view": view, "date": date8, **extra, "total": len(rows), "offset": offset, "limit": limit, "rows": rows[offset: offset + limit], "focus_ok": focus is not None, "focus_reason": focus_reason}

    @router.get("/latest")
    def latest(cursor: str = Query(""), grades: str = Query("S,A"), mine_only: bool = Query(False), limit: int = Query(40, ge=1, le=100)) -> Dict[str, Any]:
        wanted = {g.strip().upper() for g in (grades or "").split(",") if g.strip().upper() in ("S", "A", "B", "C")} or {"S", "A"}
        st = (_query_rows("SELECT MAX(trade_date) AS latest_date, MAX(source_ts) AS max_ts, COUNT(*) AS raw_count FROM news_raw WHERE trade_date <> ''") or [{}])[0]
        latest_date, max_ts, raw_count = st.get("latest_date") or "", int(st.get("max_ts") or 0), int(st.get("raw_count") or 0)
        in_rep, rep_ep, _ = _sim_replay_clock()
        server_ts = rep_ep if (in_rep and rep_ep > 0) else int(datetime.now(TZ).timestamp())
        cur_cursor = f"{latest_date}:{max_ts}:{raw_count}" if latest_date else ""
        base = {"ok": True, "changed": False, "date": latest_date, "cursor": cur_cursor, "max_ts": max_ts, "raw_count": raw_count, "server_ts": server_ts, "rows": []}
        if not latest_date or (cursor and cursor.strip() == cur_cursor):
            return base
        focus, focus_names, _ = _focus_info(ctx)
        rows = [r for r in _load_day_clusters(latest_date, "", focus, focus_names)[0] if str(r.get("grade") or "B").upper() in wanted and (not mine_only or bool(r.get("mine")))]
        rows.sort(key=lambda r: (-(r.get("source_ts") or 0), -int(r.get("importance") or 1), r["uid"]))
        compact = [{
            "uid": (uid := str(r.get("uid") or "")),
            "cluster_uids": list(cuids) if isinstance(cuids := r.get("cluster_uids"), list) and cuids else ([uid] if uid else []),
            "group_id": r.get("group_id"), "source": r.get("source") or "", "source_ts": r.get("source_ts"),
            "trade_date": r.get("trade_date") or latest_date, "time": r.get("time") or "--:--",
            "title_show": r.get("title_show") or "", "snippet": _cleaning.clean_body_lead(r.get("title"), r.get("content"), 140),
            "grade": r.get("grade") or "B", "grade_label": r.get("grade_label") or "", "grade_why": r.get("grade_why") or "",
            "category": r.get("category") or "", "importance": int(r.get("importance") or 1),
            "importance_why": r.get("importance_why") or "", "major": int(r.get("major") or 0),
            "major_why": r.get("major_why") or "", "mine": bool(r.get("mine")), "usability": r.get("usability") or "U0",
            "codes": list(r.get("codes") or []), "names": list(r.get("names") or []), "codes_more": int(r.get("codes_more") or 0),
            "group_n": int(r.get("group_n") or 1), "group_sources": int(r.get("group_sources") or 1),
            "sources_list": list(r.get("sources_list") or []), "url": r.get("url") or "",
        } for r in rows[:limit]]
        return {**base, "changed": True, "total": len(rows), "rows": compact}

    @router.get("/home")
    def home(date: str = Query(""), q: str = Query(""), limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)) -> Dict[str, Any]:
        date8 = _resolve_date8(date)
        focus, focus_names, focus_reason = _focus_info(ctx)
        clusters, _ = _load_day_clusters(date8, q, focus, focus_names)
        major_rows, mine_rows = _slice_view(clusters, "major"), _slice_view(clusters, "mine")
        sections = [{"id": "major", "title": "必看", "total": len(major_rows), "groups": _grading.fold_by_subject(major_rows)}, {"id": "mine", "title": "跟我有关", "total": len(mine_rows), "rows": mine_rows[:limit]}]
        return {"ok": True, "date": date8, "sections": sections, "empty": all(s["total"] == 0 for s in sections), "focus_ok": focus is not None, "focus_reason": focus_reason, "q": q}

    @router.get("/item")
    def item(uid: str = Query(...)) -> Dict[str, Any]:
        rows = _query_rows("SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, r.stock_codes, r.stock_names, r.stocks_json, r.source_level, t.usability, m.group_id FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid LEFT JOIN news_group_member m ON m.uid = r.uid WHERE r.uid = ?", [uid])
        if not rows:
            raise HTTPException(404, f"条目不存在：{uid}")
        doc, (focus, focus_names, _) = rows[0], _focus_info(ctx)
        date8 = (doc.get("trade_date") or "").strip()
        members = _cleaning.find_cluster_members(uid, _fetch_day_raw(date8, "", focus, focus_names)) if date8 else []
        if members:
            merged = _cleaning.merge_cluster(members)
            out_doc = dict(next((m for m in members if m["uid"] == uid), members[0]))
            for k in ("codes", "names", "codes_more", "mine", "usability", "group_n", "group_sources", "merged_count", "sources_list"):
                out_doc[k] = merged[k]
            out_doc["source_level"] = merged["source_level"] or out_doc.get("source_level") or ""
            out_doc.update(_grading.grade_row(out_doc, _grading.load_grading_rules(RULE_FILE)))
            m_out = [{"uid": m["uid"], "source": m["source"], "source_level": m.get("source_level") or "", "source_ts": m.get("source_ts"), "time": _iso_min(m.get("source_ts")), "title_show": m.get("title_show") or _cleaning.clean_title_show(m.get("title"), m.get("content"), 80), "url": m.get("url") or "", "is_current": m["uid"] == uid} for m in members] if len(members) > 1 else []
            return {"ok": True, "item": _strip_internal(out_doc), "members": m_out}
        out_doc = _enrich_raw_rows([doc], focus, focus_names)[0]
        out_doc.update({"group_n": 1, "group_sources": 1, "merged_count": 0, "sources_list": [out_doc["source"]] if out_doc.get("source") else []})
        out_doc.update(_grading.grade_row(out_doc, _grading.load_grading_rules(RULE_FILE)))
        return {"ok": True, "item": _strip_internal(out_doc), "members": []}

    return router
