# -*- coding: utf-8 -*-
"""news 插件后端：「消息」与「今日快讯」的只读端点（v0.5.0 重构版）。

职责：
  - 只经 `ctx.db_read("news.db")` 只读 `data/news/news.db`；
  - 清洗去重走 `cleaning.py`（先尊重库内 group_id，再兜底 4 级+5 护栏语义聚类）；
  - 分级走 `grading.py`（统一 S/A/B/C 分级，同时向下兼容 importance/major/usability）；
  - 端点：`GET /meta`、`GET /list`、`GET /home`、`GET /item`。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util as _ilu
import json
import re
import sys as _sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import get_sim_context, is_replay


def _load_sibling(name: str):
    pkg = __package__
    if pkg:
        try:
            mod = __import__(f"{pkg}.{name}", fromlist=[name])
            return mod
        except ImportError:
            pass
    try:
        return __import__(f"app.plugins.news.{name}", fromlist=[name])
    except ImportError:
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


_ingest = _load_sibling("ingest")
_cleaning = _load_sibling("cleaning")
_grading = _load_sibling("grading")

TZ = timezone(timedelta(hours=8))
USABILITY_ORDER = ("U0", "U1", "U2", "U3", "U4", "U5")
TRADEABLE = ("U1", "U2")
VIEWS = ("major", "mine", "tradeable", "all", "unclassified", "must", "important")
DEFAULT_VIEW = "home"
RULE_FILE = _grading.RULE_FILE
_rule_cache = _grading._rule_cache
STALE_MINUTES = 90
DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _sim_replay_clock() -> Tuple[bool, int, Optional[datetime]]:
    """回放态返回 (True, as_of_epoch, as_of_dt)；实盘返回 (False, 0, None)。"""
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
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), TZ).strftime("%m-%d %H:%M")


def _hm(ts: Optional[int]) -> str:
    if not ts:
        return "--:--"
    return datetime.fromtimestamp(int(ts), TZ).strftime("%H:%M")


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
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", s)
    return m.group(1) if m else ""


def _parse_stocks_json(raw: Optional[str]) -> Dict[str, str]:
    s = (raw or "").strip()
    if not s or s == "[]":
        return {}
    try:
        items = json.loads(s)
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(items, list):
        return {}
    out: Dict[str, str] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        code_raw = (
            it.get("StockID") or it.get("stock_id") or it.get("code")
            or it.get("Code") or it.get("secu_code") or ""
        )
        name_raw = (
            it.get("name") or it.get("Name")
            or it.get("stock_name") or it.get("short_name") or ""
        )
        c6 = _normalize_code6(str(code_raw))
        nm = str(name_raw).strip()
        if c6 and nm and c6 not in out:
            out[c6] = nm
    return out


def _resolve_code_names(
    codes: List[str],
    merged_names: Dict[str, str],
    row_stocks: Dict[str, str],
    focus_names: Dict[str, str],
) -> List[str]:
    out: List[str] = []
    for c in codes:
        nm = (merged_names.get(c) or row_stocks.get(c) or focus_names.get(c) or "").strip()
        out.append(nm or c)
    return out


def _code_in_text(
    code: str,
    text: str,
    names: Optional[dict],
    extra_names: Optional[dict] = None,
) -> bool:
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
        return None, {}, "%s: %s" % (type(exc).__name__, exc)
    items = (doc or {}).get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return None, {}, "focus_levels.json 缺少 items 数组"
    out = set()
    fnames: Dict[str, str] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        code = str(it.get("code") or "").strip()
        if not code:
            continue
        six = code.split(".")[0]
        if len(six) == 6 and six.isdigit():
            out.add(six)
            nm = str(it.get("name") or "").strip()
            if nm and six not in fnames:
                fnames[six] = nm
    return out, fnames, ""


def _strip_internal(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out.pop("_codes_all", None)
    out.pop("_names_all", None)
    return out


def register(ctx):  # noqa: ANN001 - 契约签名
    _ingest.bind_ctx(ctx)
    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        reg("news.ingest", lambda trigger="manual": _ingest.run(trigger=trigger, ctx=ctx))
    router = APIRouter()

    def _conn_or_503():
        try:
            return ctx.db_read("news.db")
        except FileNotFoundError as exc:
            raise HTTPException(503, "快讯库不可用：%s（先确认采集侧已跑过一次）" % exc)
        except PermissionError as exc:
            raise HTTPException(503, "快讯库未授权：%s" % exc)

    _names_cache: Dict[str, Any] = {}

    def _load_names() -> Dict[str, str]:
        if "v" in _names_cache:
            return _names_cache["v"]
        names: Dict[str, str] = {}
        try:
            doc = ctx.json_read("stock_names")
            if isinstance(doc, dict):
                etfs = doc.get("etfs")
                if isinstance(etfs, dict):
                    for k, v in etfs.items():
                        if v:
                            names[str(k)] = str(v)
                raw = doc.get("names")
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if v:
                            names[str(k)] = str(v)
        except Exception:  # noqa: BLE001
            names = {}
        _names_cache["v"] = names
        return names

    def _dates() -> List[str]:
        conn = _conn_or_503()
        try:
            rows = conn.execute(
                "SELECT trade_date, COUNT(*) AS n FROM news_raw "
                "WHERE trade_date <> '' GROUP BY trade_date "
                "ORDER BY trade_date DESC LIMIT 7"
            ).fetchall()
        finally:
            conn.close()
        return [r["trade_date"] for r in rows]

    def _latest_date() -> str:
        conn = _conn_or_503()
        try:
            row = conn.execute(
                "SELECT trade_date FROM news_raw WHERE trade_date <> '' "
                "ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        return (row["trade_date"] if row else "") or ""

    def _enrich_raw_rows(
        rows: List[Dict[str, Any]],
        focus: Optional[set],
        focus_names: Dict[str, str],
        kw: str = "",
        target_code6: str = "",
        target_name: str = "",
    ) -> List[Dict[str, Any]]:
        names = _load_names()
        out: List[Dict[str, Any]] = []
        for row in rows:
            row["title_show"] = _cleaning.clean_title_show(row.get("title"), row.get("content"))
            text = (row.get("title") or "") + " " + (row.get("content") or "")
            row_stocks = _parse_stocks_json(row.get("stocks_json"))
            raw_codes = _codes(row.get("stock_codes") or "")
            codes_all = [c for c in raw_codes if _code_in_text(c, text, names, row_stocks)]
            if target_code6:
                target_extra = dict(row_stocks)
                if target_name and target_code6 not in target_extra:
                    target_extra[target_code6] = target_name
                if not _code_in_text(target_code6, text, names, target_extra):
                    continue
                if target_code6 not in codes_all:
                    codes_all = [target_code6] + codes_all
            names_all = _resolve_code_names(codes_all, names, row_stocks, focus_names)
            if kw and kw not in text and kw not in codes_all and kw not in " ".join(names_all):
                continue
            row["codes"] = codes_all[:2]
            row["codes_more"] = max(0, len(codes_all) - 2)
            row["codes_dropped"] = max(0, len(raw_codes) - len([c for c in raw_codes if c in codes_all]))
            row["names"] = names_all[:2]
            row["_codes_all"] = codes_all
            row["_names_all"] = names_all
            row["time"] = _hm(row.get("source_ts"))
            row["usability"] = (row.get("usability") or "U0").strip().upper()
            row["mine"] = bool(focus is not None and set(codes_all) & focus)
            row.pop("stock_codes", None)
            row.pop("stock_names", None)
            row.pop("stocks_json", None)
            out.append(row)
        return out

    def _fold_and_grade(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """先按 DB group_id + 语义去重聚簇合并，再对每个事件簇做统一 S/A/B/C 分级。"""
        rules = _grading.load_grading_rules(RULE_FILE)
        clusters = _cleaning.cluster_rows(rows)
        folded: List[Dict[str, Any]] = []
        for members in clusters:
            rep = _cleaning.merge_cluster(members)
            rep.update(_grading.grade_row(rep, rules))
            folded.append(_strip_internal(rep))
        return folded

    def _fetch_day_raw(
        date8: str,
        keyword: str = "",
        focus: Optional[set] = None,
        focus_names: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        in_rep, _rep_ep, _rep_dt = _sim_replay_clock()
        group_n_expr = "1 AS group_n" if in_rep else "COALESCE(g.member_count, 1) AS group_n"
        sql = (
            "SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, "
            "       r.stock_codes, r.stock_names, r.stocks_json, r.source_level, r.parse_warn, "
            f"       t.usability, m.group_id, {group_n_expr}, "
            "       COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 "
            "                 JOIN news_raw r2 ON r2.uid = m2.uid "
            "                 WHERE m2.group_id = g.group_id), 1) AS group_sources "
            "FROM news_raw r "
            "LEFT JOIN news_tag t          ON t.uid = r.uid "
            "LEFT JOIN news_group_member m ON m.uid = r.uid "
            "LEFT JOIN news_group g        ON g.group_id = m.group_id "
            "WHERE r.trade_date = ?"
        )
        args: List[Any] = [date8]
        kw = (keyword or "").strip()
        if kw:
            sql += " AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ?)"
            like = "%" + kw + "%"
            args.extend([like, like, like, like])
        sql += " ORDER BY r.source_ts DESC, r.uid"
        conn = _conn_or_503()
        try:
            rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()
        return _enrich_raw_rows(rows, focus, focus_names or {}, kw=kw)

    def _load_day_clusters(
        date8: str,
        keyword: str = "",
        focus: Optional[set] = None,
        focus_names: Optional[Dict[str, str]] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        raw_rows = _fetch_day_raw(date8, keyword, focus, focus_names)
        return _fold_and_grade(raw_rows), len(raw_rows)

    def _load_by_code(
        code6: str,
        end_date8: str,
        span_days: int,
        keyword: str = "",
        focus: Optional[set] = None,
        focus_names: Optional[Dict[str, str]] = None,
        hide_noise: bool = False,
    ) -> List[Dict[str, Any]]:
        fnames = focus_names or {}
        names = _load_names()
        stock_name = (names.get(code6) or fnames.get(code6) or "").strip()
        try:
            end_dt = datetime.strptime(end_date8, "%Y%m%d")
            start_date8 = (end_dt - timedelta(days=max(1, span_days) - 1)).strftime("%Y%m%d")
        except ValueError:
            start_date8 = end_date8

        sql = (
            "SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, "
            "       r.stock_codes, r.stock_names, r.stocks_json, r.source_level, r.parse_warn, "
            "       t.usability, m.group_id, COALESCE(g.member_count, 1) AS group_n, "
            "       COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 "
            "                 JOIN news_raw r2 ON r2.uid = m2.uid "
            "                 WHERE m2.group_id = g.group_id), 1) AS group_sources "
            "FROM news_raw r "
            "LEFT JOIN news_tag t          ON t.uid = r.uid "
            "LEFT JOIN news_group_member m ON m.uid = r.uid "
            "LEFT JOIN news_group g        ON g.group_id = m.group_id "
            "WHERE r.trade_date >= ? AND r.trade_date <= ? "
        )
        args: List[Any] = [start_date8, end_date8]
        like_code = "%" + code6 + "%"
        if stock_name:
            like_name = "%" + stock_name + "%"
            sql += "AND (r.stock_codes LIKE ? OR r.title LIKE ? OR r.content LIKE ?)"
            args.extend([like_code, like_name, like_name])
        else:
            sql += "AND (r.stock_codes LIKE ? OR r.title LIKE ? OR r.content LIKE ?)"
            args.extend([like_code, like_code, like_code])
        kw = (keyword or "").strip()
        if kw:
            like_kw = "%" + kw + "%"
            sql += " AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ?)"
            args.extend([like_kw, like_kw, like_kw, like_kw])
        sql += " ORDER BY r.source_ts DESC, r.uid"
        conn = _conn_or_503()
        try:
            rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()
        enriched = _enrich_raw_rows(
            rows, focus, fnames, kw=kw,
            target_code6=code6, target_name=stock_name,
        )
        folded = _fold_and_grade(enriched)
        if hide_noise:
            folded = [r for r in folded if not r.get("is_noise")]
        folded.sort(key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
        return folded

    def _slice_view(
        clusters: List[Dict[str, Any]],
        view: str,
        hide_noise: bool = False,
    ) -> List[Dict[str, Any]]:
        if view == "major":
            sel = [r for r in clusters if int(r.get("major") or 0) >= 1]
        elif view == "must":
            sel = [r for r in clusters if int(r.get("importance") or 1) >= 3]
        elif view == "important":
            sel = [r for r in clusters if int(r.get("importance") or 1) >= 2]
        elif view == "unclassified":
            sel = [r for r in clusters if r.get("usability") == "U0"]
        elif view == "mine":
            sel = [r for r in clusters if r.get("mine")]
        elif view == "tradeable":
            sel = [r for r in clusters if r.get("usability") in TRADEABLE]
        else:
            sel = list(clusters)

        if hide_noise:
            sel = [r for r in sel if not r.get("is_noise")]

        if view == "all":
            sel.sort(key=lambda r: (
                -int(r.get("importance") or 1),
                1 if r.get("is_noise") else 0,
                -(r.get("source_ts") or 0),
                r["uid"],
            ))
        else:
            sel.sort(key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
        return sel

    def _counts(clusters: List[Dict[str, Any]]) -> Dict[str, int]:
        return {v: len(_slice_view(clusters, v)) for v in VIEWS}

    def _cleaning_summary(clusters: List[Dict[str, Any]], raw_total: int) -> Dict[str, Any]:
        grade_counts = {"S": 0, "A": 0, "B": 0, "C": 0}
        noise_total = 0
        for r in clusters:
            g = str(r.get("grade") or "B")
            if g in grade_counts:
                grade_counts[g] += 1
            if r.get("is_noise"):
                noise_total += 1
        dedup_total = len(clusters)
        return {
            "raw_total": raw_total,
            "dedup_total": dedup_total,
            "removed": max(0, raw_total - dedup_total),
            "noise_total": noise_total,
            "grade_counts": grade_counts,
        }

    def _health() -> Dict[str, Any]:
        conn = _conn_or_503()
        run_log_ok_at: Optional[str] = None
        fetched_max_at: Optional[str] = None
        try:
            as_of = conn.execute("SELECT MAX(source_ts) AS ts, MAX(fetched_at) AS ft FROM news_raw").fetchone()
            fetched_max_at = (as_of["ft"] if as_of else None) or None
            states = [dict(r) for r in conn.execute(
                "SELECT source, status, status_reason, last_success_at, last_nonempty_at, "
                "       last_error FROM source_state ORDER BY source"
            ).fetchall()]
            try:
                rl = conn.execute("SELECT MAX(finished_at) AS fin FROM run_log WHERE status = 'ok'").fetchone()
                run_log_ok_at = (rl["fin"] if rl else None) or None
            except Exception:  # noqa: BLE001
                run_log_ok_at = None
        finally:
            conn.close()
        as_of_ts = (as_of["ts"] if as_of else None) or None
        in_rep, _rep_ep, rep_dt = _sim_replay_clock()
        if in_rep:
            now = rep_dt or datetime.now(TZ)
            return {
                "as_of_ts": as_of_ts,
                "as_of": _iso_min(as_of_ts),
                "as_of_hm": _hm(as_of_ts),
                "last_success_at": now.strftime("%Y-%m-%d %H:%M"),
                "lag_collect_min": 0,
                "lag_data_min": int((now.timestamp() - as_of_ts) // 60) if as_of_ts else None,
                "warn": "",
                "schedule_mode": "replay",
                "replay": True,
                "sources": states,
            }
        now = datetime.now(TZ)
        candidates: List[Optional[str]] = [s.get("last_success_at") for s in states]
        candidates.extend([run_log_ok_at, fetched_max_at])
        newest_success = None
        for raw_ts in candidates:
            dt = _parse_dt(raw_ts)
            if dt and (newest_success is None or dt > newest_success):
                newest_success = dt
        lag_collect = int((now - newest_success).total_seconds() // 60) if newest_success else None
        lag_data = int((newest_success.timestamp() - as_of_ts) // 60) if (newest_success and as_of_ts) else None
        warn = ""
        if lag_collect is not None and lag_collect > STALE_MINUTES:
            warn = "采集掉队：最后一次成功抓取在 %d 分钟前" % lag_collect
        elif lag_data is not None and lag_data > STALE_MINUTES:
            warn = "源站 %d 分钟无新条目（采集正常）" % lag_data
        return {
            "as_of_ts": as_of_ts,
            "as_of": _iso_min(as_of_ts),
            "as_of_hm": _hm(as_of_ts),
            "last_success_at": newest_success.strftime("%Y-%m-%d %H:%M") if newest_success else "",
            "lag_collect_min": lag_collect,
            "lag_data_min": lag_data,
            "warn": warn,
            "schedule_mode": "on_demand",
            "sources": states,
        }

    # ---------------------------------------------------------------- 路由

    @router.get("/meta")
    def meta(
        date: str = Query("", description="YYYYMMDD，空=最新交易日"),
        q: str = Query("", description="关键词；带上它计数才跟列表一致"),
    ) -> Dict[str, Any]:
        date8 = (date or "").strip() or _latest_date()
        if not date8:
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        focus, focus_names, focus_reason = _focus_info(ctx)
        clusters, raw_total = _load_day_clusters(date8, q, focus, focus_names)
        health = _health()
        return {
            "ok": True,
            "date": date8,
            "dates": _dates(),
            "latest_date": _latest_date(),
            "counts": _counts(clusters),
            "cleaning": _cleaning_summary(clusters, raw_total),
            "health": health,
            "focus": {"ok": focus is not None, "count": len(focus or ()), "reason": focus_reason},
            "cooldown": _ingest.cooldown_left(),
        }

    @router.get("/list")
    def list_rows(
        view: str = Query("major"),
        date: str = Query(""),
        q: str = Query(""),
        code: str = Query("", description="可选：股票代码（如 300308.SZ / 300308），启用跨日个股检索"),
        days: int = Query(0, ge=0, le=365, description="跨日检索天数（配合 code 使用，默认 30）"),
        hide_noise: bool = Query(False, description="可选：为 true 时过滤 C 级低噪条目"),
        limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
        offset: int = Query(0, ge=0),
    ) -> Dict[str, Any]:
        if view not in VIEWS:
            raise HTTPException(400, "view 只支持 %s" % "/".join(VIEWS))
        date8 = (date or "").strip() or _latest_date()
        if not date8:
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        focus, focus_names, focus_reason = _focus_info(ctx)
        code_raw = (code or "").strip()
        if code_raw:
            code6 = _normalize_code6(code_raw)
            span = days if days > 0 else 30
            rows = _load_by_code(code6, date8, span, q, focus, focus_names, hide_noise=hide_noise) if code6 else []
            page = rows[offset: offset + limit]
            return {
                "ok": True, "view": view, "date": date8,
                "code": code6, "days": span,
                "total": len(rows), "offset": offset, "limit": limit,
                "rows": page,
                "focus_ok": focus is not None,
                "focus_reason": focus_reason,
            }
        clusters, _raw_total = _load_day_clusters(date8, q, focus, focus_names)
        rows = _slice_view(clusters, view, hide_noise=hide_noise)
        page = rows[offset: offset + limit]
        return {
            "ok": True, "view": view, "date": date8,
            "total": len(rows), "offset": offset, "limit": limit,
            "rows": page,
            "focus_ok": focus is not None,
            "focus_reason": focus_reason,
        }

    @router.get("/latest")
    def latest(
        cursor: str = Query("", description="客户端游标（date:max_ts:raw_count），未变时零开销短路"),
        grades: str = Query("S,A", description="逗号分隔分级白名单（S/A/B/C），默认 S,A"),
        mine_only: bool = Query(False, description="为 true 时仅返回命中关注池/持仓条目"),
        limit: int = Query(40, ge=1, le=100),
    ) -> Dict[str, Any]:
        wanted_grades = {
            g.strip().upper()
            for g in (grades or "").split(",")
            if g.strip().upper() in ("S", "A", "B", "C")
        }
        if not wanted_grades:
            wanted_grades = {"S", "A"}

        conn = _conn_or_503()
        try:
            st = conn.execute(
                "SELECT MAX(trade_date) AS latest_date, MAX(source_ts) AS max_ts, COUNT(*) AS raw_count "
                "FROM news_raw WHERE trade_date <> ''"
            ).fetchone()
        finally:
            conn.close()

        latest_date = (st["latest_date"] if st else "") or ""
        max_ts = int((st["max_ts"] if st else 0) or 0)
        raw_count = int((st["raw_count"] if st else 0) or 0)
        in_rep, rep_ep, _rep_dt = _sim_replay_clock()
        server_ts = rep_ep if (in_rep and rep_ep > 0) else int(datetime.now(TZ).timestamp())
        if not latest_date:
            return {
                "ok": True,
                "changed": False,
                "date": "",
                "cursor": "",
                "max_ts": 0,
                "raw_count": 0,
                "server_ts": server_ts,
                "rows": [],
            }

        cur_cursor = f"{latest_date}:{max_ts}:{raw_count}"
        if cursor and cursor.strip() == cur_cursor:
            return {
                "ok": True,
                "changed": False,
                "date": latest_date,
                "cursor": cur_cursor,
                "max_ts": max_ts,
                "raw_count": raw_count,
                "server_ts": server_ts,
                "rows": [],
            }

        focus, focus_names, _focus_reason = _focus_info(ctx)
        clusters, _raw_total = _load_day_clusters(latest_date, "", focus, focus_names)
        rows = [
            r for r in clusters
            if str(r.get("grade") or "B").upper() in wanted_grades
            and (not mine_only or bool(r.get("mine")))
        ]
        rows.sort(key=lambda r: (
            -(r.get("source_ts") or 0),
            -int(r.get("importance") or 1),
            r["uid"],
        ))
        compact_rows: List[Dict[str, Any]] = []
        for r in rows[:limit]:
            uid = str(r.get("uid") or "")
            cuids = r.get("cluster_uids")
            compact_rows.append({
                "uid": uid,
                "cluster_uids": list(cuids) if isinstance(cuids, list) and cuids else ([uid] if uid else []),
                "group_id": r.get("group_id"),
                "source": r.get("source") or "",
                "source_ts": r.get("source_ts"),
                "trade_date": r.get("trade_date") or latest_date,
                "time": r.get("time") or "--:--",
                "title_show": r.get("title_show") or "",
                "snippet": _cleaning.clean_body_lead(r.get("title"), r.get("content"), 140),
                "grade": r.get("grade") or "B",
                "grade_label": r.get("grade_label") or "",
                "grade_why": r.get("grade_why") or "",
                "category": r.get("category") or "",
                "importance": int(r.get("importance") or 1),
                "importance_why": r.get("importance_why") or "",
                "major": int(r.get("major") or 0),
                "major_why": r.get("major_why") or "",
                "mine": bool(r.get("mine")),
                "usability": r.get("usability") or "U0",
                "codes": list(r.get("codes") or []),
                "names": list(r.get("names") or []),
                "codes_more": int(r.get("codes_more") or 0),
                "group_n": int(r.get("group_n") or 1),
                "group_sources": int(r.get("group_sources") or 1),
                "sources_list": list(r.get("sources_list") or []),
                "url": r.get("url") or "",
            })
        return {
            "ok": True,
            "changed": True,
            "date": latest_date,
            "cursor": cur_cursor,
            "max_ts": max_ts,
            "raw_count": raw_count,
            "server_ts": server_ts,
            "total": len(rows),
            "rows": compact_rows,
        }

    @router.get("/home")
    def home(
        date: str = Query(""),
        q: str = Query(""),
        limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    ) -> Dict[str, Any]:
        date8 = (date or "").strip() or _latest_date()
        if not date8:
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        focus, focus_names, focus_reason = _focus_info(ctx)
        clusters, _raw_total = _load_day_clusters(date8, q, focus, focus_names)
        major_rows = _slice_view(clusters, "major")
        mine_rows = _slice_view(clusters, "mine")
        sections = [
            {"id": "major", "title": "必看", "total": len(major_rows),
             "groups": _grading.fold_by_subject(major_rows)},
            {"id": "mine", "title": "跟我有关", "total": len(mine_rows),
             "rows": mine_rows[:limit]},
        ]
        return {
            "ok": True, "date": date8, "sections": sections,
            "empty": all(s["total"] == 0 for s in sections),
            "focus_ok": focus is not None, "focus_reason": focus_reason, "q": q,
        }

    @router.get("/item")
    def item(uid: str = Query(..., description="news_raw.uid")) -> Dict[str, Any]:
        conn = _conn_or_503()
        try:
            row = conn.execute(
                "SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, "
                "       r.stock_codes, r.stock_names, r.stocks_json, r.source_level, t.usability, m.group_id "
                "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
                "LEFT JOIN news_group_member m ON m.uid = r.uid WHERE r.uid = ?",
                (uid,),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "条目不存在：%s" % uid)
            doc = dict(row)
        finally:
            conn.close()

        focus, focus_names, _reason = _focus_info(ctx)
        date8 = (doc.get("trade_date") or "").strip()
        cluster_members: List[Dict[str, Any]] = []
        if date8:
            day_raw = _fetch_day_raw(date8, "", focus, focus_names)
            cluster_members = _cleaning.find_cluster_members(uid, day_raw)

        if cluster_members:
            merged = _cleaning.merge_cluster(cluster_members)
            # 保留所查 uid 自身正文与元信息，同时带上完整簇分级与合并计数
            target_row = next((m for m in cluster_members if m["uid"] == uid), cluster_members[0])
            out_doc = dict(target_row)
            out_doc["codes"] = merged["codes"]
            out_doc["names"] = merged["names"]
            out_doc["codes_more"] = merged["codes_more"]
            out_doc["mine"] = merged["mine"]
            out_doc["usability"] = merged["usability"]
            out_doc["source_level"] = merged["source_level"] or out_doc.get("source_level") or ""
            out_doc["group_n"] = merged["group_n"]
            out_doc["group_sources"] = merged["group_sources"]
            out_doc["merged_count"] = merged["merged_count"]
            out_doc["sources_list"] = merged["sources_list"]
            out_doc.update(_grading.grade_row(out_doc, _grading.load_grading_rules(RULE_FILE)))
            out_doc = _strip_internal(out_doc)
            members_out = [
                {
                    "uid": m["uid"],
                    "source": m["source"],
                    "source_level": m.get("source_level") or "",
                    "source_ts": m.get("source_ts"),
                    "time": _iso_min(m.get("source_ts")),
                    "title_show": m.get("title_show") or _cleaning.clean_title_show(m.get("title"), m.get("content"), 80),
                    "url": m.get("url") or "",
                    "is_current": m["uid"] == uid,
                }
                for m in cluster_members
            ] if len(cluster_members) > 1 else []
            return {"ok": True, "item": out_doc, "members": members_out}

        enriched = _enrich_raw_rows([doc], focus, focus_names)
        out_doc = enriched[0]
        out_doc["group_n"] = 1
        out_doc["group_sources"] = 1
        out_doc["merged_count"] = 0
        out_doc["sources_list"] = [out_doc["source"]] if out_doc.get("source") else []
        out_doc.update(_grading.grade_row(out_doc, _grading.load_grading_rules(RULE_FILE)))
        return {"ok": True, "item": _strip_internal(out_doc), "members": []}

    return router
