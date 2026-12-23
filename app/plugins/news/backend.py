# -*- coding: utf-8 -*-
"""news 插件后端：「消息」与「今日快讯」的只读端点。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import get_sim_context, is_replay
from app.shared.plugin_kit import load_sibling_module

_ingest, _cleaning, _folding, _grading, _stock_filter = (
    load_sibling_module(__file__, __package__ or "", "news", m) for m in ("ingest", "cleaning", "folding", "grading", "stock_filter")
)
TZ = timezone(timedelta(hours=8))
USABILITY_ORDER, TRADEABLE, DEFAULT_VIEW = ("U0", "U1", "U2", "U3", "U4", "U5"), ("U1", "U2"), "home"
VIEWS = ("major", "mine", "tradeable", "all", "unclassified", "must", "important")
RULE_FILE, _rule_cache = _grading.RULE_FILE, _grading._rule_cache
STALE_MINUTES, DEFAULT_LIMIT, MAX_LIMIT = 90, 50, 200

_NEWS_JOIN = "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid LEFT JOIN news_group_member m ON m.uid = r.uid LEFT JOIN news_group g ON g.group_id = m.group_id"
_GROUP_SOURCES_EXPR = "COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 JOIN news_raw r2 ON r2.uid = m2.uid WHERE m2.group_id = g.group_id), 1) AS group_sources"
_NEWS_COLS = "r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, r.stock_codes, r.stock_names, r.stocks_json, r.source_level, r.parse_warn, t.usability, m.group_id"
_KW_SQL = " AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ?)"
_VIEW_PRED = {
    "major": lambda r: int(r.get("major") or 0) >= 1, "must": lambda r: int(r.get("importance") or 1) >= 3,
    "important": lambda r: int(r.get("importance") or 1) >= 2, "unclassified": lambda r: r.get("usability") == "U0",
    "mine": lambda r: bool(r.get("mine")), "tradeable": lambda r: r.get("usability") in TRADEABLE,
}
_STOCK_CODE_KEYS = ("StockID", "stock_id", "code", "Code", "secu_code")
_STOCK_NAME_KEYS = ("name", "Name", "stock_name", "short_name")
_LATEST_STR = (("source", ""), ("time", "--:--"), ("title_show", ""), ("grade", "B"), ("grade_label", ""), ("grade_why", ""), ("category", ""), ("importance_why", ""), ("major_why", ""), ("usability", "U0"), ("url", ""))
_LATEST_INT = (("importance", 1), ("major", 0), ("codes_more", 0), ("group_n", 1), ("group_sources", 1))
_MERGE_KEYS = ("codes", "names", "codes_more", "mine", "usability", "group_n", "group_sources", "merged_count", "sources_list")

def _sim_replay_clock() -> tuple[bool, int, datetime | None, str]:
    if not is_replay():
        return False, 0, None, ""
    sc = get_sim_context()
    rep_d8 = str(getattr(sc, "as_of_date", "") or "").replace("-", "")[:8]
    if (epoch := int(getattr(sc, "as_of_epoch", 0) or 0) or int(getattr(sc, "stream_ts", 0) or 0)) > 0:
        dt = datetime.fromtimestamp(epoch, TZ)
        return True, epoch, dt, (rep_d8 if len(rep_d8) == 8 and rep_d8.isdigit() else dt.strftime("%Y%m%d"))
    try:
        hms = str(getattr(sc, "as_of_time", "") or "").strip()[:8] or "00:00:00"
        if len(hms) == 5:
            hms += ":00"
        dt = datetime.strptime(f"{rep_d8} {hms}", "%Y%m%d %H:%M:%S").replace(tzinfo=TZ)
        return True, int(dt.timestamp()), dt, dt.strftime("%Y%m%d")
    except ValueError:
        return True, -1, None, (rep_d8 if len(rep_d8) == 8 and rep_d8.isdigit() else "")

_fmt_ts = lambda ts, fmt, empty="": datetime.fromtimestamp(int(ts), TZ).strftime(fmt) if ts else empty
_normalize_code6 = lambda raw: m.group(1) if (m := re.search(r"(?<!\d)(\d{6})(?!\d)", (raw or "").strip())) else ""
_strip_internal = lambda row: {k: v for k, v in row.items() if k not in ("_codes_all", "_names_all")}

def _parse_dt(s: str | None) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(s or "").strip().replace(" ", "T"))
        return dt if dt.tzinfo else dt.replace(tzinfo=TZ)
    except ValueError:
        return None

def _parse_stocks_json(raw: str | None) -> dict[str, str]:
    s = (raw or "").strip()
    try:
        items = json.loads(s) if s and s != "[]" else ()
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, str] = {}
    for it in (items if isinstance(items, list) else ()):
        if isinstance(it, dict):
            c6 = _normalize_code6(str(next((it[k] for k in _STOCK_CODE_KEYS if it.get(k)), "")))
            nm = str(next((it[k] for k in _STOCK_NAME_KEYS if it.get(k)), "")).strip()
            if c6 and nm:
                out.setdefault(c6, nm)
    return out

def _code_in_text(code: str, text: str, names: dict | None, extra: dict | None = None) -> bool:
    if not code or not text:
        return False
    name = (names or {}).get(code) or (extra or {}).get(code) or ""
    return _stock_filter.has_entity_mention(text, code, name)

def _focus_info(ctx) -> tuple[set | None, dict[str, str], str]:
    try:
        doc = ctx.panel_json("focus_levels")
    except FileNotFoundError:
        return None, {}, "focus_levels.json 不存在"
    except Exception as exc:  # noqa: BLE001
        return None, {}, f"{type(exc).__name__}: {exc}"
    if not isinstance(doc, dict) or not isinstance(items := doc.get("items"), list):
        return None, {}, "focus_levels.json 缺少 items 数组"
    out, fnames = set(), {}
    for it in items:
        if isinstance(it, dict) and len(six := str(it.get("code") or "").strip().split(".")[0]) == 6 and six.isdigit():
            out.add(six)
            if nm := str(it.get("name") or "").strip():
                fnames.setdefault(six, nm)
    return out, fnames, ""

def register(ctx):  # noqa: ANN001
    _ingest.bind_ctx(ctx)
    router, _names_cache, _delta_cache = APIRouter(), {}, {}

    def _conn_or_503():
        try:
            return ctx.db_read("news.db")
        except (FileNotFoundError, PermissionError) as exc:
            raise HTTPException(503, f"快讯库{'不可用' if isinstance(exc, FileNotFoundError) else '未授权'}：{exc}")

    def _query_rows(sql: str, args: list[Any] = ()) -> list[dict[str, Any]]:  # type: ignore[assignment]
        conn = _conn_or_503()
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()

    def _load_names() -> dict[str, str]:
        if "v" not in _names_cache:
            names: dict[str, str] = {}
            try:
                doc = ctx.json_read("stock_names")
                for sec in ("etfs", "names"):
                    if isinstance(doc, dict) and isinstance(sub := doc.get(sec), dict):
                        names.update({str(k): str(v) for k, v in sub.items() if v})
            except Exception:  # noqa: BLE001
                pass
            _names_cache["v"] = names
        return _names_cache["v"]

    def _dates() -> list[str]:
        in_rep, rep_ep, _, rep_d8 = _sim_replay_clock()
        if in_rep and rep_ep < 0:
            return []
        where, args = "WHERE trade_date <> ''", []
        if in_rep and rep_d8:
            where, args = f"{where} AND trade_date <= ?", [*args, rep_d8]
        if in_rep and rep_ep > 0:
            where, args = f"{where} AND source_ts <= ?", [*args, rep_ep]
        return [r["trade_date"] for r in _query_rows(f"SELECT trade_date, COUNT(*) AS n FROM news_raw {where} GROUP BY trade_date ORDER BY trade_date DESC LIMIT 7", args)]

    def _resolve_date8(date: str, dates: list[str] | None = None) -> str:
        in_rep, _, _, rep_d8 = _sim_replay_clock()
        req = (date or "").strip().replace("-", "")[:8]
        # 回放态请求未来日：不回落为回放日（fail-closed），保留请求日，由调用方返回空集
        if not (d := req or ((dates if dates is not None else _dates()) or [rep_d8 if in_rep else ""])[0]):
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        return d

    def _enrich_raw_rows(rows: list[dict], focus: set | None, fnames: dict[str, str], kw: str = "", tc: str = "", tn: str = "") -> list[dict]:
        names, out = _load_names(), []
        for row in rows:
            row["title_show"] = _cleaning.clean_title_show(row.get("title"), row.get("content"))
            text, row_stocks = f"{row.get('title') or ''} {row.get('content') or ''}", _parse_stocks_json(row.get("stocks_json"))
            raw_codes = [c for c in (row.get("stock_codes") or "").split(" ") if c]
            codes_all = [c for c in raw_codes if _code_in_text(c, text, names, row_stocks)]
            if tc:
                if not _code_in_text(tc, text, names, {**row_stocks, **({tc: tn} if tn and tc not in row_stocks else {})}):
                    continue
                if tc not in codes_all:
                    codes_all.insert(0, tc)
            name_map = {c: (names.get(c) or row_stocks.get(c) or fnames.get(c) or "").strip() for c in codes_all}
            codes_all = _stock_filter.rank_codes_for_text(codes_all, name_map, row.get("title_show") or row.get("title") or "", row.get("content") or "", tc=tc)
            names_all = [name_map.get(c) or c for c in codes_all]
            if kw and kw not in text and kw not in codes_all and kw not in " ".join(names_all):
                continue
            row.update(
                codes=codes_all[:2], codes_more=max(0, len(codes_all) - 2),
                codes_dropped=max(0, len(raw_codes) - sum(1 for c in raw_codes if c in codes_all)),
                names=names_all[:2], _codes_all=codes_all, _names_all=names_all,
                time=_fmt_ts(row.get("source_ts"), "%H:%M", "--:--"),
                usability=(row.get("usability") or "U0").strip().upper(),
                mine=bool(focus is not None and set(codes_all) & focus),
            )
            for k in ("stock_codes", "stock_names", "stocks_json"):
                row.pop(k, None)
            out.append(row)
        return out

    def _rerank_merged(rep: dict) -> dict:
        mcodes = list(rep.get("_codes_all") or rep.get("codes") or [])
        if len(mcodes) <= 1:
            return rep
        mnames = list(rep.get("_names_all") or rep.get("names") or [])
        nmap = {c: (mnames[i] if i < len(mnames) else "") for i, c in enumerate(mcodes)}
        ranked = _stock_filter.rank_codes_for_text(mcodes, nmap, rep.get("title_show") or rep.get("title") or "", rep.get("content") or "")
        rnames = [nmap.get(c) or c for c in ranked]
        rep.update(codes=ranked[:2], names=rnames[:2], codes_more=max(0, len(ranked) - 2), _codes_all=ranked, _names_all=rnames)
        return rep

    def _fold_and_grade(rows: list[dict]) -> list[dict]:
        rules = _grading.load_grading_rules(RULE_FILE)
        return [_strip_internal({**rep, **_grading.grade_row(rep, rules)}) for rep in (_rerank_merged(_cleaning.merge_cluster(m)) for m in _cleaning.cluster_rows(rows))]

    def _replay_delta(date8: str, prev_ts: int, curr_ts: int, focus_codes: Any = None, *, db_read_fn: Any = None) -> list[dict[str, Any]]:
        d8, p_ts, c_ts = str(date8 or "").strip(), int(prev_ts or 0), int(curr_ts or 0)
        if not d8 or c_ts <= 0 or c_ts < p_ts:
            return []
        if focus_codes is None:
            foc, fnames, _ = _focus_info(ctx)
        else:
            foc, fnames = {c6 for x in focus_codes if (c6 := _normalize_code6(str(x or "")))}, {}
        grp_src_sql = "COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 JOIN news_raw r2 ON r2.uid = m2.uid WHERE m2.group_id = g.group_id AND r2.source_ts <= ?), 1) AS group_sources"
        sql = f"SELECT {_NEWS_COLS}, 1 AS group_n, {grp_src_sql} {_NEWS_JOIN} WHERE r.trade_date = ? AND r.source_ts <= ? ORDER BY r.source_ts DESC, r.uid"
        reader = db_read_fn if callable(db_read_fn) else ctx.db_read
        try:
            conn = reader("news.db")
        except (FileNotFoundError, PermissionError):
            return []
        if conn is None:
            return []
        try:
            cur = conn.execute(sql, [c_ts, d8, c_ts])
            cols = [d[0] for d in (cur.description or ())]
            qrows = [dict(zip(cols, tuple(r))) for r in cur.fetchall()]
        finally:
            conn.close()
        if not qrows:
            return []
        owner = getattr(reader, "__self__", reader)
        foc_key = None if foc is None else tuple(sorted(foc))
        ckey = (id(owner), str(getattr(owner, "db_path", "")), d8, c_ts, len(qrows), str(qrows[0].get("uid") or ""), foc_key)
        if (cached := _delta_cache.get(ckey)) is None:
            raw = _enrich_raw_rows(qrows, foc, fnames)
            rules = _grading.load_grading_rules(RULE_FILE)
            built: list[dict[str, Any]] = []
            for members in _cleaning.cluster_rows(raw):
                rep = _rerank_merged(_cleaning.merge_cluster(members))
                graded = {**rep, **_grading.grade_row(rep, rules)}
                graded["_member_ts"] = sorted({int(m.get("source_ts") or 0) for m in members if int(m.get("source_ts") or 0) > 0})
                built.append(graded)
            if len(_delta_cache) >= 32:
                _delta_cache.clear()
            _delta_cache[ckey] = built
            cached = built
        out: list[dict[str, Any]] = []
        for r in cached:
            if not (win_ts := [ts for ts in (r.get("_member_ts") or ()) if p_ts < ts <= c_ts]):
                continue
            uid, trig_ts = str(r.get("uid") or ""), win_ts[0]
            out.append({
                "cluster_key": uid, "uid": uid,
                "cluster_uids": list(cu) if isinstance(cu := r.get("cluster_uids"), list) and cu else ([uid] if uid else []),
                "source": str(r.get("source") or ""), "source_ts": int(r.get("source_ts") or 0),
                "trigger_ts": trig_ts, "window_ts_list": win_ts,
                "time": _fmt_ts(trig_ts, "%H:%M", str(r.get("time") or "--:--")),
                "rep_time": str(r.get("time") or "--:--"), "trade_date": d8,
                "title_show": str(r.get("title_show") or ""),
                "snippet": _cleaning.clean_body_lead(r.get("title"), r.get("content"), 140),
                "grade": str(r.get("grade") or "B"), "grade_label": str(r.get("grade_label") or ""),
                "grade_why": str(r.get("grade_why") or ""), "category": str(r.get("category") or ""),
                "is_noise": bool(r.get("is_noise")), "major": int(r.get("major") or 0),
                "major_why": str(r.get("major_why") or ""), "major_subject": str(r.get("major_subject") or ""),
                "importance": int(r.get("importance") or 1), "usability": str(r.get("usability") or "U0"),
                "mine": bool(r.get("mine")),
                "codes": list(r.get("codes") or []), "names": list(r.get("names") or []),
                "codes_all": list(r.get("_codes_all") or r.get("codes") or []),
                "names_all": list(r.get("_names_all") or r.get("names") or []),
                "codes_more": int(r.get("codes_more") or 0), "group_n": int(r.get("group_n") or 1),
                "group_sources": int(r.get("group_sources") or 1), "merged_count": int(r.get("merged_count") or 0),
                "sources_list": list(r.get("sources_list") or []), "url": str(r.get("url") or ""),
            })
        return out

    if callable(reg := getattr(ctx, "register_hook", None)):
        reg("news.ingest", lambda trigger="manual": _ingest.run(trigger=trigger, ctx=ctx))
        reg("news.replay_delta", _replay_delta)

    def _fetch_news(where: str, args: list, group_expr: str, kw: str, focus: set | None, fnames: dict[str, str], tc: str = "", tn: str = "") -> list[dict]:
        in_rep, rep_ep, _, rep_d8 = _sim_replay_clock()
        if in_rep and rep_ep < 0:
            return []
        if in_rep and rep_d8:
            where, args = f"({where}) AND r.trade_date <= ?", [*args, rep_d8]
        if in_rep and rep_ep > 0:
            where, args = f"({where}) AND r.source_ts <= ?", [*args, rep_ep]
        sql = f"SELECT {_NEWS_COLS}, {group_expr}, {_GROUP_SOURCES_EXPR} {_NEWS_JOIN} WHERE {where}"
        if kw:
            sql, args = sql + _KW_SQL, [*args, *[f"%{kw}%"] * 4]
        return _enrich_raw_rows(_query_rows(sql + " ORDER BY r.source_ts DESC, r.uid", args), focus, fnames, kw, tc, tn)

    def _fetch_day_raw(date8: str, kw: str = "", focus: set | None = None, fnames: dict | None = None) -> list[dict]:
        return _fetch_news("r.trade_date = ?", [date8], "1 AS group_n" if _sim_replay_clock()[0] else "COALESCE(g.member_count, 1) AS group_n", (kw or "").strip(), focus, fnames or {})

    def _load_day_clusters(date8: str, kw: str = "", focus: set | None = None, fnames: dict | None = None) -> tuple[list[dict], int]:
        raw = _fetch_day_raw(date8, kw, focus, fnames)
        return _fold_and_grade(raw), len(raw)

    def _fold_display_rows(clusters: list[dict]) -> tuple[list[dict], dict[str, int]]:
        folded = _folding.fold_clusters(clusters)
        return folded, _folding.fold_stats(folded)

    def _slice_view(clusters: list[dict], view: str, hide_noise: bool = False) -> list[dict]:
        pred = _VIEW_PRED.get(view)
        sel = [r for r in clusters if (not pred or pred(r)) and not (hide_noise and r.get("is_noise"))]
        sel.sort(key=(lambda r: (-int(r.get("importance") or 1), int(bool(r.get("is_noise"))), -(r.get("source_ts") or 0), r["uid"])) if view == "all" else (lambda r: (-(r.get("source_ts") or 0), r["uid"])))
        return sel

    def _health() -> dict[str, Any]:
        conn, run_log_ok_at = _conn_or_503(), None
        try:
            as_of = conn.execute("SELECT MAX(source_ts) AS ts, MAX(fetched_at) AS ft FROM news_raw").fetchone()
            states = [dict(r) for r in conn.execute("SELECT source, status, status_reason, last_success_at, last_nonempty_at, last_error FROM source_state ORDER BY source").fetchall()]
            try:
                rl = conn.execute("SELECT MAX(finished_at) AS fin FROM run_log WHERE status = 'ok'").fetchone()
                run_log_ok_at = rl["fin"] if rl else None
            except Exception:  # noqa: BLE001
                pass
        finally:
            conn.close()
        as_of_ts, (in_rep, _, rep_dt, _) = ((as_of["ts"] if as_of else None) or None), _sim_replay_clock()
        base = {"as_of_ts": as_of_ts, "as_of": _fmt_ts(as_of_ts, "%m-%d %H:%M"), "as_of_hm": _fmt_ts(as_of_ts, "%H:%M", "--:--"), "sources": states}
        if in_rep:
            now = rep_dt or datetime.now(TZ)
            return {**base, "last_success_at": now.strftime("%Y-%m-%d %H:%M"), "lag_collect_min": 0, "lag_data_min": int((now.timestamp() - as_of_ts) // 60) if as_of_ts else None, "warn": "", "schedule_mode": "replay", "replay": True}
        dts = [dt for raw in [*(s.get("last_success_at") for s in states), run_log_ok_at, as_of["ft"] if as_of else None] if (dt := _parse_dt(raw))]
        newest = max(dts) if dts else None
        lag_c = int((datetime.now(TZ) - newest).total_seconds() // 60) if newest else None
        lag_d = int((newest.timestamp() - as_of_ts) // 60) if (newest and as_of_ts) else None
        warn = f"采集掉队：最后一次成功抓取在 {lag_c} 分钟前" if (lag_c is not None and lag_c > STALE_MINUTES) else (f"源站 {lag_d} 分钟无新条目（采集正常）" if (lag_d is not None and lag_d > STALE_MINUTES) else "")
        return {**base, "last_success_at": newest.strftime("%Y-%m-%d %H:%M") if newest else "", "lag_collect_min": lag_c, "lag_data_min": lag_d, "warn": warn, "schedule_mode": "on_demand"}

    @router.get("/meta")
    def meta(date: str = Query(""), q: str = Query("")) -> dict[str, Any]:
        dates = _dates()
        date8, (focus, fnames, focus_reason) = _resolve_date8(date, dates), _focus_info(ctx)
        clusters, raw_total = _load_day_clusters(date8, q, focus, fnames)
        folded_rows, fstats = _fold_display_rows(clusters)
        gc = {g: sum(1 for r in folded_rows if str(r.get("grade") or "B") == g) for g in ("S", "A", "B", "C")}
        cleaning = {"raw_total": raw_total, "dedup_total": len(clusters), "removed": max(0, raw_total - len(clusters)), "folded_total": fstats["folded_total"], "fold_groups": fstats["fold_groups"], "noise_total": sum(1 for r in folded_rows if r.get("is_noise")), "grade_counts": gc}
        return {"ok": True, "date": date8, "dates": dates, "latest_date": dates[0] if dates else "", "counts": {v: len(_slice_view(folded_rows, v)) for v in VIEWS}, "cleaning": cleaning, "health": _health(), "focus": {"ok": focus is not None, "count": len(focus or ()), "reason": focus_reason}, "cooldown": _ingest.cooldown_left()}

    @router.get("/list")
    def list_rows(view: str = Query("major"), date: str = Query(""), q: str = Query(""), code: str = Query(""), days: int = Query(0, ge=0, le=365), hide_noise: bool = Query(False), strict: bool = Query(True), limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT), offset: int = Query(0, ge=0)) -> dict[str, Any]:
        if view not in VIEWS:
            raise HTTPException(400, f"view 只支持 {'/'.join(VIEWS)}")
        date8, (focus, fnames, focus_reason), extra = _resolve_date8(date), _focus_info(ctx), {}
        in_rep, _, _, rep_d8 = _sim_replay_clock()
        if in_rep and rep_d8 and date8 > rep_d8:
            return {"ok": True, "view": view, "date": date8, "total": 0, "offset": offset, "limit": limit, "rows": [], "focus_ok": focus is not None, "focus_reason": focus_reason}
        if code_raw := (code or "").strip():
            code6, span = _normalize_code6(code_raw), (days if days > 0 else 30)
            extra, rows = {"code": code6, "days": span, "strict": strict, "filtered_out": 0}, []
            if code6:
                sname = (_load_names().get(code6) or fnames.get(code6) or "").strip()
                try:
                    start8 = (datetime.strptime(date8, "%Y%m%d") - timedelta(days=max(1, span) - 1)).strftime("%Y%m%d")
                except ValueError:
                    start8 = date8
                variants = list(_stock_filter.name_variants(sname))
                if sname and sname not in variants:
                    variants.insert(0, sname)
                if not variants:
                    variants = [code6]
                like_clauses = ["r.stock_codes LIKE ?"]
                sql_args: list[Any] = [start8, date8, f"%{code6}%"]
                for v in variants:
                    like_clauses.append("r.title LIKE ? OR r.content LIKE ?")
                    sql_args.extend([f"%{v}%", f"%{v}%"])
                raw = _fetch_news(f"r.trade_date >= ? AND r.trade_date <= ? AND ({' OR '.join(like_clauses)})", sql_args, "COALESCE(g.member_count, 1) AS group_n", (q or "").strip(), focus, fnames, code6, sname)
                graded = _fold_and_grade(raw)
                if strict:
                    kept, dropped = [], 0
                    for r in graded:
                        if hide_noise and r.get("is_noise"):
                            dropped += 1
                            continue
                        tshow = r.get("title_show") or _cleaning.clean_title_show(r.get("title"), r.get("content"))
                        lead = _cleaning.clean_body_lead(r.get("title"), r.get("content"), 140)
                        ok_stk, _ = _stock_filter.is_stock_relevant_important(r, code6, sname, tshow, lead)
                        if ok_stk:
                            r["stock_important"] = _stock_filter.is_stock_important_marker(r, tshow)
                            kept.append(r)
                        else:
                            dropped += 1
                    extra["filtered_out"] = dropped
                    rows = sorted(kept, key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
                else:
                    rows = sorted([r for r in graded if not (hide_noise and r.get("is_noise"))], key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
        else:
            rows = _slice_view(_fold_display_rows(_load_day_clusters(date8, q, focus, fnames)[0])[0], view, hide_noise=hide_noise)
        return {"ok": True, "view": view, "date": date8, **extra, "total": len(rows), "offset": offset, "limit": limit, "rows": rows[offset: offset + limit], "focus_ok": focus is not None, "focus_reason": focus_reason}

    @router.get("/latest")
    def latest(cursor: str = Query(""), grades: str = Query("S,A"), mine_only: bool = Query(False), limit: int = Query(40, ge=1, le=100)) -> dict[str, Any]:
        wanted = {g.strip().upper() for g in (grades or "").split(",") if g.strip().upper() in ("S", "A", "B", "C")} or {"S", "A"}
        in_rep, rep_ep, _, rep_d8 = _sim_replay_clock()
        if in_rep and rep_ep < 0:
            return {"ok": True, "changed": False, "date": "", "cursor": "", "max_ts": 0, "raw_count": 0, "server_ts": 0, "rows": []}
        where, args = "WHERE trade_date <> ''", []
        if in_rep and rep_d8:
            where += " AND trade_date <= ?"
            args.append(rep_d8)
        if in_rep and rep_ep > 0:
            where += " AND source_ts <= ?"
            args.append(rep_ep)
        st = (_query_rows(f"SELECT MAX(trade_date) AS latest_date, MAX(source_ts) AS max_ts, COUNT(*) AS raw_count FROM news_raw {where}", args) or [{}])[0]
        latest_date, max_ts, raw_count = st.get("latest_date") or "", int(st.get("max_ts") or 0), int(st.get("raw_count") or 0)
        cur_cursor = f"{latest_date}:{max_ts}:{raw_count}" if latest_date else ""
        base = {"ok": True, "changed": False, "date": latest_date, "cursor": cur_cursor, "max_ts": max_ts, "raw_count": raw_count, "server_ts": rep_ep if (in_rep and rep_ep > 0) else int(datetime.now(TZ).timestamp()), "rows": []}
        if not latest_date or (cursor and cursor.strip() == cur_cursor):
            return base
        focus, fnames, _ = _focus_info(ctx)
        rows = sorted([r for r in _load_day_clusters(latest_date, "", focus, fnames)[0] if str(r.get("grade") or "B").upper() in wanted and (not mine_only or bool(r.get("mine")))], key=lambda r: (-(r.get("source_ts") or 0), -int(r.get("importance") or 1), r["uid"]))
        compact = [{
            "uid": (uid := str(r.get("uid") or "")), "cluster_uids": list(cu) if isinstance(cu := r.get("cluster_uids"), list) and cu else ([uid] if uid else []),
            "group_id": r.get("group_id"), "source_ts": r.get("source_ts"), "trade_date": r.get("trade_date") or latest_date,
            "snippet": _cleaning.clean_body_lead(r.get("title"), r.get("content"), 140), "mine": bool(r.get("mine")),
            **{k: r.get(k) or d for k, d in _LATEST_STR}, **{k: int(r.get(k) or d) for k, d in _LATEST_INT},
            **{k: list(r.get(k) or []) for k in ("codes", "names", "sources_list")},
        } for r in rows[:limit]]
        return {**base, "changed": True, "total": len(rows), "rows": compact}

    @router.get("/home")
    def home(date: str = Query(""), q: str = Query(""), limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)) -> dict[str, Any]:
        date8, (focus, fnames, focus_reason) = _resolve_date8(date), _focus_info(ctx)
        clusters, _ = _load_day_clusters(date8, q, focus, fnames)
        major_rows, mine_rows = _slice_view(clusters, "major"), _slice_view(clusters, "mine")
        sections = [{"id": "major", "title": "必看", "total": len(major_rows), "groups": _grading.fold_by_subject(major_rows)}, {"id": "mine", "title": "跟我有关", "total": len(mine_rows), "rows": mine_rows[:limit]}]
        return {"ok": True, "date": date8, "sections": sections, "empty": all(s["total"] == 0 for s in sections), "focus_ok": focus is not None, "focus_reason": focus_reason, "q": q}

    @router.get("/item")
    def item(uid: str = Query(...)) -> dict[str, Any]:
        rows = _query_rows("SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, r.stock_codes, r.stock_names, r.stocks_json, r.source_level, t.usability, m.group_id FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid LEFT JOIN news_group_member m ON m.uid = r.uid WHERE r.uid = ?", [uid])
        if not rows:
            raise HTTPException(404, f"条目不存在：{uid}")
        doc, (focus, fnames, _) = rows[0], _focus_info(ctx)
        date8 = (doc.get("trade_date") or "").strip()
        members = _cleaning.find_cluster_members(uid, _fetch_day_raw(date8, "", focus, fnames)) if date8 else []
        if members:
            merged = _rerank_merged(_cleaning.merge_cluster(members))
            out_doc = dict(next((m for m in members if m["uid"] == uid), members[0]))
            out_doc.update({k: merged[k] for k in _MERGE_KEYS}, source_level=merged["source_level"] or out_doc.get("source_level") or "")
            m_out = [{"uid": m["uid"], "source": m["source"], "source_level": m.get("source_level") or "", "source_ts": m.get("source_ts"), "time": _fmt_ts(m.get("source_ts"), "%m-%d %H:%M"), "title_show": m.get("title_show") or _cleaning.clean_title_show(m.get("title"), m.get("content"), 80), "url": m.get("url") or "", "is_current": m["uid"] == uid} for m in members] if len(members) > 1 else []
        else:
            out_doc = _enrich_raw_rows([doc], focus, fnames)[0]
            out_doc.update(group_n=1, group_sources=1, merged_count=0, sources_list=[out_doc["source"]] if out_doc.get("source") else [])
            m_out = []
        out_doc.update(_grading.grade_row(out_doc, _grading.load_grading_rules(RULE_FILE)))
        return {"ok": True, "item": _strip_internal(out_doc), "members": m_out}

    return router
