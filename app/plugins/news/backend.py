# -*- coding: utf-8 -*-
"""news 插件后端：「消息」卡的三个只读端点。

契约：`docs/CONTRACT.md`；本插件的数据契约：`docs/news_contract.md`。

## 只读边界（任务书 §4.1）

- 只经 `ctx.db_read("news.db")` 只读 `data/news/news.db`；**不重算指标、不改打标**，
  可用性（U0–U5）原样取自 `news_tag`，本插件不产生第二套判定。
- 「我的票」只读 `ctx.panel_json("focus_levels")` 的 `items[].code` 集合
  （口径 = 自选∪实盘持仓，由 focus_levels_builder 生产）；文件缺失时**显式报不可用**，
  不退化成一个空集合冒充「今天没有我的票」。
- 时间一律按 Asia/Shanghai 呈现；「数据截至」= 库内 `MAX(source_ts)`，
  **不用当前时间冒充**（任务书 §2 顶部一行）。

## 端点

| 端点 | 用途 |
|---|---|
| `GET /meta` | 数据截至、采集健康、四个 chip 的计数、可用日期、关注池可用性 |
| `GET /list` | 某个视图（tradeable/mine/all/unclassified）的分页列表 |
| `GET /item` | 单条详情 + 同组「另 N 家同报」 |

## 为什么视图在服务端切

四个 chip 的计数必须与列表同源，否则会出现「点了我的票 14 条，列表只有 3 条」的错位。
所以计数和列表共用同一份当日行集（`_load_day`），在内存里做四种视图切片——
一天 300–600 行，一次读全量比四套 SQL 更不容易漂，也不会慢到影响手感。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from app.core import paths

try:
    from . import ingest as _ingest  # type: ignore
except ImportError:
    try:
        from app.plugins.news import ingest as _ingest  # type: ignore
    except ImportError:
        import importlib.util as _ilu
        import sys as _sys

        _spec = _ilu.spec_from_file_location("_panel_v2_news_ingest", Path(__file__).resolve().parent / "ingest.py")
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 news/ingest.py")
        _ingest = _ilu.module_from_spec(_spec)
        _sys.modules[_spec.name] = _ingest
        _spec.loader.exec_module(_ingest)

TZ = timezone(timedelta(hours=8))
USABILITY_ORDER = ("U0", "U1", "U2", "U3", "U4", "U5")
TRADEABLE = ("U1", "U2")
VIEWS = ("major", "mine", "tradeable", "all", "unclassified", "must", "important")
# 默认视图 = 两段：「必看」（major=1）+「跟我有关」（命中关注池）。
# 2026-11-21 主人批注：不许因为「与持仓无关」把 major 滤掉——那正是这次返工的原因。
DEFAULT_VIEW = "home"
RULE_FILE = Path(__file__).resolve().parent / "rules" / "importance_rules_v1.json"
MAJOR_RULE_FILE = Path(__file__).resolve().parent / "rules" / "major_rules_v1.json"
# 采集健康：这两个阈值只在页面标注用，不改任何数据（口径见任务书 §4.4）
STALE_MINUTES = 90
DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _iso_min(ts: Optional[int]) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), TZ).strftime("%m-%d %H:%M")


def _hm(ts: Optional[int]) -> str:
    if not ts:
        return "--:--"
    return datetime.fromtimestamp(int(ts), TZ).strftime("%H:%M")


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    """把 ``YYYY-MM-DD HH:MM:SS`` / ISO 解析成带 +08:00 的时间；失败返回 None。"""
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).strip().replace(" ", "T"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def _first_sentence(text: str, limit: int = 60) -> str:
    """空标题条目的兜底（库内 cls 夜间有大量无标题快讯，正文是全文）。

    只做展示截断，不改写原文、不猜标题：取第一句（到 。！？），超长再截到 limit。
    """
    s = (text or "").strip().replace("\n", " ")
    if not s:
        return ""
    for sep in ("。", "！", "？"):
        idx = s.find(sep)
        if 0 < idx <= limit:
            return s[: idx + 1]
    return s[:limit] + ("…" if len(s) > limit else "")


def _codes(raw: str) -> List[str]:
    return [c for c in (raw or "").split(" ") if c]


def _normalize_code6(raw: str) -> str:
    """把 300308.SZ / sz300308 / 300308 归一化为 6 位数字代码；非法返回空串。"""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", s)
    return m.group(1) if m else ""


def _parse_stocks_json(raw: Optional[str]) -> Dict[str, str]:
    """解析行级 stocks_json（cls/em 字典列表），提取 {6位码: 中文名} 兜底退市股等。"""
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
    """按校验后代码 1-to-1 查名：merged_names -> stocks_json -> focus_levels -> 代码本身。"""
    out: List[str] = []
    for c in codes:
        nm = (merged_names.get(c) or row_stocks.get(c) or focus_names.get(c) or "").strip()
        out.append(nm or c)
    return out


_rule_cache: Dict[str, Any] = {}


def _load_importance_rules() -> Dict[str, Any]:
    """加载星级规则 + 把「重大事件词」拼齐（地缘部分只认采集侧那一份）。

    地缘词表不复制：按 `event_words_ref` 的 rule_id 去 usability 规则里取 `any`。
    采集侧一个字节不改（只读它的规则文件）。
    """
    if "rules" in _rule_cache:
        return _rule_cache["rules"]
    doc: Dict[str, Any] = {}
    try:
        doc = json.loads(RULE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 规则缺失按 1 星降级，不阻断页面
        doc = {}
    words = set()
    ref = doc.get("event_words_ref") or {}
    rel, rid = ref.get("usability_rules"), ref.get("rule_id")
    if rel and rid:
        try:
            u = json.loads((Path(paths.WS) / rel).read_text(encoding="utf-8"))
            for r in u.get("rules") or []:
                if r.get("id") == rid:
                    words.update(r.get("any") or [])
                    break
        except Exception:  # noqa: BLE001 - 读不到就只剩 extra，不静默假装完整
            pass
    words.update((doc.get("event_words_extra") or {}).get("words") or [])
    doc["_event_words"] = sorted(words)
    _rule_cache["rules"] = doc
    return doc


def _first_event_word(text: str, words: List[str]) -> str:
    for w in words:
        if w and w in text:
            return w
    return ""


def _load_major_rules() -> Dict[str, Any]:
    """加载 major 规则（主体白名单 + 事件类型词 + 日汇总标题词）。

    major 与 usability 完全独立：它回答「这条是不是一件大事」，不看分类。
    2026-11-21 主人批注：APEC/元首外交 12 条被判散（U5/U4/U0），抓到了却被分类藏起来。
    """
    if "major" in _rule_cache:
        return _rule_cache["major"]
    doc: Dict[str, Any] = {}
    try:
        doc = json.loads(MAJOR_RULE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 规则缺失按 0 处理，不阻断页面
        doc = {}
    doc["_subjects"] = (doc.get("subjects") or {}).get("words") or []
    doc["_events"] = (doc.get("event_types") or {}).get("words") or []
    doc["_digest"] = (doc.get("digest_titles") or {}).get("words") or []
    _rule_cache["major"] = doc
    return doc


def _major(row: Dict[str, Any], rules: Dict[str, Any]) -> Tuple[int, str, str]:
    """major（0/1）+ 理由 + **命中主体**（族标签，用于必看段折叠）。

    任一成立即 1：
      ① 主体白名单 & 事件类型词；② 财联社 level=A；③ 同组 ≥3 源；④ 标题是新闻联播/要闻汇总。
    **不参考 usability**——U5 的元首外交照样算必看。

    第三个返回值是族标签：只有①才有主体；其余三类归「其他」。
    2026-11-21 主人：必看按主体折叠（同族最多 3 条），不给美联储开特例——
    换个主体扎堆（地缘/AI）不用再改代码。
    """
    text = (row.get("title") or "") + " " + (row.get("content") or "")
    subj = _first_event_word(text, rules.get("_subjects") or [])
    typ = _first_event_word(text, rules.get("_events") or [])
    if subj and typ:
        return 1, "subject_and_event:%s+%s" % (subj, typ), subj
    if str(row.get("source_level") or "").strip().upper() == "A":
        return 1, "cls_level_a", ""
    if int(row.get("group_sources") or 1) >= 3:
        return 1, "multi_source_3", ""
    title = row.get("title") or ""
    digest = _first_event_word(title, rules.get("_digest") or [])
    if digest:
        return 1, "digest_title:%s" % digest, ""
    return 0, "", ""


def _fold_by_subject(rows: List[Dict[str, Any]], per_group: int = 3) -> List[Dict[str, Any]]:
    """必看段按主体折叠：同族最多露 `per_group` 条，其余进 `hidden`（计数保留，不隐藏）。

    族的顺序 = 该族最新一条在时间倒序里的位置；组内仍按时间倒序。
    """
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for r in rows:
        key = str(r.get("major_subject") or "") or "其他"
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(r)
    return [{"subject": k, "total": len(buckets[k]),
             "rows": buckets[k][:per_group],
             "hidden": buckets[k][per_group:]} for k in order]


def _importance(row: Dict[str, Any], words: List[str]) -> Tuple[int, str]:
    """星级（1–3）：先给档再封顶，判决与理由一起返回（便于人工复核）。

    事件词**只在标题里匹配**（标题空时退回正文首句）：2026-11-21 实测，用全文匹配会把
    行情稿与研报拉进 ★★★——它们正文里提到了「加息」「回购」，但标题本身并不是大事。
    """
    head = (row.get("title") or "").strip() or (row.get("title_show") or "")
    lvl = str(row.get("source_level") or "").strip().upper()
    hit = _first_event_word(head, words)
    if row.get("mine"):
        return 3, "focus_hit"
    if lvl == "A":
        return 3, "cls_level_a"
    if hit and int(row.get("group_sources") or 1) >= 2:
        return 3, "event_multi:%s" % hit
    if row.get("usability") in TRADEABLE and row.get("codes"):
        return 2, "tradeable_with_code"
    if hit:
        return 2, "event_single:%s" % hit
    if lvl == "B":
        return 2, "cls_level_b"
    return 1, ""


def _code_in_text(
    code: str,
    text: str,
    names: Optional[dict],
    extra_names: Optional[dict] = None,
) -> bool:
    """代码标签必须能自证：代码本身或「代码→名称」出现在标题/正文里。

    为什么必须校验：财联社/东财的 stockList 里大半是 ETF 代码与跳市场同码（2026-11-21 实测
    当日 90 个代码只有 34 个能在正文里对上），其中最坑的是同码误命中：`恒生科技指数增加
    20 只成份股` 挂了 300308，而 300308 正好在关注池里 → 一条不相干的指数新闻被标成「我的票」。
    宁可不显示代码，也不让标签骗人。
    """
    if not code or not text:
        return False
    if re.search(r"(?<!\d)" + re.escape(code) + r"(?!\d)", text):
        return True
    name = (names or {}).get(code) or (extra_names or {}).get(code)
    return bool(name) and name in text


def _fold_groups(rows: List[Dict[str, Any]], by_star: bool = False) -> List[Dict[str, Any]]:
    """每个精确去重组只留一行：代表条取组内 `MIN(source_ts)`（最早发布=首发）。

    为什么在视图筛选**之后**折叠：先折叠再筛，会把「组里最早那条不属本视图」的组整组丢掉；
    先筛后折叠，代表条永远是本视图里最早的那条，页面上看到的每一行都是真存在的条目。

    星级取组内**最高**：一行代表 N 家，其中一家是必看，这一行就该是必看。

    排序：只有「全部」视图按星级倒序（2026-11-21 口径：星级降级为全量流的排序依据）；
    其他视图按时间倒序——「我的票」里三条就是三条，不需要再排优先级。
    """
    reps: Dict[Any, Dict[str, Any]] = {}
    order: List[Any] = []
    for r in rows:
        key = ("g", r["group_id"]) if r.get("group_id") else ("u", r["uid"])
        cur = reps.get(key)
        if cur is None:
            reps[key] = r
            order.append(key)
        elif (r.get("source_ts") or 0) < (cur.get("source_ts") or 0):
            reps[key] = r
    # 星级取组内最高（代表条可能不是星级最高的那条）
    best: Dict[Any, Tuple[int, str]] = {}
    for r in rows:
        key = ("g", r["group_id"]) if r.get("group_id") else ("u", r["uid"])
        cand = (int(r.get("importance") or 1), str(r.get("importance_why") or ""))
        if key not in best or cand[0] > best[key][0]:
            best[key] = cand
    out = []
    for k in order:
        rep = reps[k]
        stars, why = best.get(k, (int(rep.get("importance") or 1), ""))
        rep["importance"], rep["importance_why"] = stars, why
        out.append(rep)
    if by_star:
        out.sort(key=lambda r: (-int(r.get("importance") or 1), -(r.get("source_ts") or 0), r["uid"]))
    else:
        out.sort(key=lambda r: (-(r.get("source_ts") or 0), r["uid"]))
    return out


def _names(raw: str) -> List[str]:
    return [n for n in (raw or "").split(" ") if n]


def _focus_codes(ctx) -> Tuple[Optional[set], str]:
    """关注池代码集合（6 位）。返回 (set|None, 不可用原因)。

    None = 文件不可用：页面据此把「我的票」chip 置灰并显示「关注池不可用」，
    **不退化成空集合**（空集合会被读成「今天没有我的票」，那是假信息）。
    """
    codes, _names_map, reason = _focus_info(ctx)
    return codes, reason


def _focus_info(ctx) -> Tuple[Optional[set], Dict[str, str], str]:
    """读取关注池：返回 (codes_set|None, {code6: name}, 不可用原因)。"""
    try:
        doc = ctx.panel_json("focus_levels")
    except FileNotFoundError:
        return None, {}, "focus_levels.json 不存在"
    except Exception as exc:  # noqa: BLE001 - 读失败如实报，不吞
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


def register(ctx):  # noqa: ANN001 - 契约签名
    _ingest.bind_ctx(ctx)
    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        reg("news.ingest", lambda trigger="manual": _ingest.run(trigger=trigger, ctx=ctx))
    router = APIRouter()

    # ---------------------------------------------------------------- 数据读取

    def _conn():
        return ctx.db_read("news.db")

    def _conn_or_503():
        """库不可用 → 503 并说实话（任务书 §4：缺数据就标缺，不伪装空列表）。"""
        try:
            return ctx.db_read("news.db")
        except FileNotFoundError as exc:
            raise HTTPException(503, "快讯库不可用：%s（先确认采集侧已跑过一次）" % exc)
        except PermissionError as exc:
            raise HTTPException(503, "快讯库未授权：%s" % exc)

    _names_cache: Dict[str, Any] = {}

    def _load_names() -> Dict[str, str]:
        """代码→名称（合并 `data/stock_names.json` 的 `etfs` 与 `names`，A 股优先），首次读后缓存。

        读不到不能把标签全关了：降级为「只认代码字面出现」，宁严不漏噪。
        """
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
        except Exception:  # noqa: BLE001 - 名称表缺失/读失败：降级为字面匹配，不阻断页面
            names = {}
        _names_cache["v"] = names
        return names

    def _dates() -> List[str]:
        conn = _conn_or_503()
        try:
            rows = conn.execute(
                "SELECT trade_date, COUNT(*) AS n FROM news_raw "
                "WHERE trade_date <> '' GROUP BY trade_date "
                "ORDER BY trade_date DESC LIMIT 7").fetchall()
        finally:
            conn.close()
        return [r["trade_date"] for r in rows]

    def _latest_date() -> str:
        conn = _conn_or_503()
        try:
            row = conn.execute(
                "SELECT trade_date FROM news_raw WHERE trade_date <> '' "
                "ORDER BY trade_date DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        return (row["trade_date"] if row else "") or ""

    def _enrich_rows(
        rows: List[Dict[str, Any]],
        focus: Optional[set],
        focus_names: Dict[str, str],
        kw: str = "",
        target_code6: str = "",
        target_name: str = "",
    ) -> List[Dict[str, Any]]:
        names = _load_names()
        words = _load_importance_rules().get("_event_words") or []
        major_rules = _load_major_rules()
        out: List[Dict[str, Any]] = []
        for row in rows:
            row["title_show"] = (row["title"] or "").strip() or _first_sentence(row["content"])
            text = ((row["title"] or "") + " " + (row["content"] or ""))
            row_stocks = _parse_stocks_json(row.get("stocks_json"))
            raw_codes = _codes(row["stock_codes"])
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
            # 关键词像代码时，只认「正文提到」或「校验后的代码」：源站 stockList 里的噪码不应搜得出来
            if kw and kw not in text and kw not in codes_all and kw not in " ".join(names_all):
                continue
            row["codes"] = codes_all[:2]
            row["codes_more"] = max(0, len(codes_all) - 2)
            row["codes_dropped"] = max(0, len(raw_codes) - len([c for c in raw_codes if c in codes_all]))
            row["names"] = names_all[:2]
            row["time"] = _hm(row["source_ts"])
            row["usability"] = row["usability"] or "U0"
            row["mine"] = bool(focus is not None and set(codes_all) & focus)
            row["importance"], row["importance_why"] = _importance(row, words)
            row["major"], row["major_why"], row["major_subject"] = _major(row, major_rules)
            row.pop("stock_codes", None)
            row.pop("stock_names", None)
            row.pop("stocks_json", None)
            out.append(row)
        return out

    def _load_day(
        date8: str,
        keyword: str = "",
        focus: Optional[set] = None,
        focus_names: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """当日（或指定日）全部条目，连带可用性、去重组与**校验后的**代码。

        两个口径在这里生效：
          ① 代码标签必须能自证：代码对应名称（stock_names）或代码本身出现在标题/正文里，
             否则该代码不显示、也不参与「我的票」——源站 stockList 大半是 ETF/跨市场同码噪声
             （2026-11-21 实测：90 个代码仅 34 个能在正文里对上）。
          ② 去重组折叠不在这里做（见 `_fold`）：先按视图筛，再折叠，免得代表条被过滤掉。
        """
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
            "WHERE r.trade_date = ?")
        args: List[Any] = [date8]
        kw = (keyword or "").strip()
        if kw:
            sql += (" AND (r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ?"
                    " OR r.stock_names LIKE ?)")
            like = "%" + kw + "%"
            args.extend([like, like, like, like])
        sql += " ORDER BY r.source_ts DESC, r.uid"
        conn = _conn_or_503()
        try:
            rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()
        return _enrich_rows(rows, focus, focus_names or {}, kw=kw)

    def _load_by_code(
        code6: str,
        end_date8: str,
        span_days: int,
        keyword: str = "",
        focus: Optional[set] = None,
        focus_names: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """按 6 位股票代码跨日检索近 span_days 天快讯，经 _code_in_text 精校并按时间倒序折叠。"""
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
            "WHERE r.trade_date >= ? AND r.trade_date <= ? ")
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
        enriched = _enrich_rows(
            rows, focus, fnames, kw=kw,
            target_code6=code6, target_name=stock_name,
        )
        return _fold_groups(enriched, by_star=False)

    def _view_rows(rows: List[Dict[str, Any]], view: str) -> List[Dict[str, Any]]:
        """视图筛选 → 去重组折叠。只有「全部」按星级排序，其余按时间倒序。"""
        if view == "major":
            sel = [r for r in rows if int(r.get("major") or 0) >= 1]
        elif view == "must":
            sel = [r for r in rows if int(r.get("importance") or 1) >= 3]
        elif view == "important":
            sel = [r for r in rows if int(r.get("importance") or 1) >= 2]
        elif view == "unclassified":
            sel = [r for r in rows if r["usability"] == "U0"]
        elif view == "mine":
            sel = [r for r in rows if r["mine"]]
        elif view == "tradeable":
            sel = [r for r in rows if r["usability"] in TRADEABLE]
        else:
            sel = list(rows)
        return _fold_groups(sel, by_star=(view == "all"))

    def _counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
        """四个 chip 的计数（与列表同源同算）+ 两个兼容旧视图的计数。"""
        return {v: len(_view_rows(rows, v)) for v in VIEWS}

    def _health() -> Dict[str, Any]:
        conn = _conn_or_503()
        run_log_ok_at: Optional[str] = None
        fetched_max_at: Optional[str] = None
        try:
            as_of = conn.execute("SELECT MAX(source_ts) AS ts, MAX(fetched_at) AS ft FROM news_raw").fetchone()
            fetched_max_at = (as_of["ft"] if as_of else None) or None
            states = [dict(r) for r in conn.execute(
                "SELECT source, status, status_reason, last_success_at, last_nonempty_at, "
                "       last_error FROM source_state ORDER BY source").fetchall()]
            try:
                rl = conn.execute(
                    "SELECT MAX(finished_at) AS fin FROM run_log WHERE status = 'ok'"
                ).fetchone()
                run_log_ok_at = (rl["fin"] if rl else None) or None
            except Exception:  # noqa: BLE001 - 旧测试库可能不含 run_log 表
                run_log_ok_at = None
        finally:
            conn.close()
        as_of_ts = (as_of["ts"] if as_of else None) or None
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
    def meta(date: str = Query("", description="YYYYMMDD，空=最新交易日"),
             q: str = Query("", description="关键词；带上它计数才跟列表一致")) -> Dict[str, Any]:
        date8 = (date or "").strip() or _latest_date()
        if not date8:
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        focus, focus_names, focus_reason = _focus_info(ctx)
        rows = _load_day(date8, q, focus, focus_names)
        health = _health()
        return {
            "ok": True,
            "date": date8,
            "dates": _dates(),
            "latest_date": _latest_date(),
            "counts": _counts(rows),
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
            rows = _load_by_code(code6, date8, span, q, focus, focus_names) if code6 else []
            page = rows[offset: offset + limit]
            return {
                "ok": True, "view": view, "date": date8,
                "code": code6, "days": span,
                "total": len(rows), "offset": offset, "limit": limit,
                "rows": page,
                "focus_ok": focus is not None,
                "focus_reason": focus_reason,
            }
        rows = _view_rows(_load_day(date8, q, focus, focus_names), view)
        page = rows[offset: offset + limit]
        return {
            "ok": True, "view": view, "date": date8,
            "total": len(rows), "offset": offset, "limit": limit,
            "rows": page,
            "focus_ok": focus is not None,
            "focus_reason": focus_reason,
        }

    @router.get("/home")
    def home(date: str = Query(""), q: str = Query(""),
             limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)) -> Dict[str, Any]:
        """默认视图：两段「必看」（major=1）+「跟我有关」（命中关注池）。

        两段都空才是真空；**不许因为「与持仓无关」把 major 滤掉**——2026-11-21 返工的原因就是
        抓到了元首外交/政策消息，却被「跟我无关」的默认筛选藏起来。
        """
        date8 = (date or "").strip() or _latest_date()
        if not date8:
            raise HTTPException(503, "快讯库还没有数据（先跑一次采集）")
        focus, focus_names, focus_reason = _focus_info(ctx)
        rows = _load_day(date8, q, focus, focus_names)
        major_rows = _view_rows(rows, "major")
        mine_rows = _view_rows(rows, "mine")
        sections = [
            # 必看段按主体折叠：同族最多 3 条，其余进 hidden（前端点开才展开，计数不藏）
            {"id": "major", "title": "必看", "total": len(major_rows),
             "groups": _fold_by_subject(major_rows)},
            {"id": "mine", "title": "跟我有关", "total": len(mine_rows),
             "rows": mine_rows[:limit]},
        ]
        return {"ok": True, "date": date8, "sections": sections,
                "empty": all(s["total"] == 0 for s in sections),
                "focus_ok": focus is not None, "focus_reason": focus_reason, "q": q}

    @router.get("/item")
    def item(uid: str = Query(..., description="news_raw.uid")) -> Dict[str, Any]:
        conn = _conn_or_503()
        try:
            row = conn.execute(
                "SELECT r.uid, r.source, r.source_ts, r.trade_date, r.title, r.content, r.url, "
                "       r.stock_codes, r.stock_names, r.stocks_json, r.source_level, t.usability, m.group_id, "
                "       COALESCE((SELECT COUNT(DISTINCT r2.source) FROM news_group_member m2 "
                "                 JOIN news_raw r2 ON r2.uid = m2.uid "
                "                 WHERE m2.group_id = m.group_id), 1) AS group_sources "
                "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
                "LEFT JOIN news_group_member m ON m.uid = r.uid WHERE r.uid = ?",
                (uid,)).fetchone()
            if row is None:
                raise HTTPException(404, "条目不存在：%s" % uid)
            doc = dict(row)
            members: List[Dict[str, Any]] = []
            if doc.get("group_id"):
                # 同组**所有**来源都列（含当前条）：折叠后一行代表 N 家，抽屉里要能把 N 家逐个看到
                members = [dict(m) for m in conn.execute(
                    "SELECT r.uid, r.source, r.source_ts, r.url, r.title, r.content "
                    "FROM news_group_member gm JOIN news_raw r ON r.uid = gm.uid "
                    "WHERE gm.group_id = ? ORDER BY r.source_ts ASC",
                    (doc["group_id"],)).fetchall()]
        finally:
            conn.close()

        doc["title_show"] = (doc["title"] or "").strip() or _first_sentence(doc["content"], 80)
        focus, focus_names, _reason = _focus_info(ctx)
        raw_codes = _codes(doc["stock_codes"])
        text = (doc.get("title") or "") + " " + (doc.get("content") or "")
        names_map = _load_names()
        row_stocks = _parse_stocks_json(doc.get("stocks_json"))
        valid = [c for c in raw_codes if _code_in_text(c, text, names_map, row_stocks)]
        doc["codes"] = valid
        doc["names"] = _resolve_code_names(valid, names_map, row_stocks, focus_names)
        doc["mine"] = bool(focus is not None and set(valid) & focus)
        doc["importance"], doc["importance_why"] = _importance(
            doc, _load_importance_rules().get("_event_words") or [])
        doc["major"], doc["major_why"], doc["major_subject"] = _major(doc, _load_major_rules())
        doc["time"] = _iso_min(doc["source_ts"])
        doc["usability"] = doc["usability"] or "U0"
        doc.pop("stock_codes", None)
        doc.pop("stock_names", None)
        doc.pop("stocks_json", None)
        for m in members:
            m["time"] = _iso_min(m["source_ts"])
            m["title_show"] = (m["title"] or "").strip() or _first_sentence(m["content"], 40)
            m["is_current"] = (m["uid"] == uid)
            m.pop("content", None)
        if len(members) < 2:
            members = []          # 单条不成组：抽屉不列「另 0 家同报」
        return {"ok": True, "item": doc, "members": members}

    return router
