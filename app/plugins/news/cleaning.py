# -*- coding: utf-8 -*-
"""news 插件清洗与多级语义去重模块（只读纯函数，零 DB/网络/跨仓导入）。"""
from __future__ import annotations

import collections
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

_DATELINE_RE = re.compile(
    r"^(?:【[^】]{0,120}】\s*)*"
    r"(?:(?:财联社|东方财富|东财|界面新闻|证券时报|每日经济新闻|上海证券报|中国证券报|央视新闻|新华社|南方财经)\s*\d{1,2}月\d{1,2}日(?:电|讯)"
    r"|每经AI快讯|e公司讯|上证报中国证券网讯|中证报中证网讯|\d{1,2}月\d{1,2}日(?:电|讯))[，,：:\s]*"
)
_BRACKET_PREFIX_RE = re.compile(r"^\s*【([^】]{2,120})】\s*")
_LEAD_FILLER_RE = re.compile(r"^(?:截至目前|据悉|据报道|最新消息|记者获悉|记者了解到)[，,：:\s]*")
_PAREN_CODE_RE = re.compile(r"[（(]\s*(?:(?:sh|sz|bj|hk)?\d{5,6}(?:\.(?:sh|sz|bj|hk))?|[A-Za-z0-9.\-]{2,12})\s*[)）]", re.I)
_INLINE_CODE6_RE = re.compile(r"[（(]\s*(?:sh|sz|bj)?(\d{6})(?:\.(?:sh|sz|bj))?\s*[)）]", re.I)
_TAIL_NOTE_RE = re.compile(r"(?:小财注|财联社注|注)[：:].*$", re.S)
_DATE_RE = re.compile(r"(?:20\d{2}年)?\d{1,2}月\d{1,2}日(?:\d{1,2}时)?|\d{4}-\d{2}-\d{2}")
_TENOR_RE = re.compile(r"\d+年期")
_ORDINAL_RE = re.compile(r"第\d+")
_NUM_RE = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)")
_PCT_RE = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)%")
_RANGE_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)(万|亿|亿元|万元|万股|美元|港元|元|%)\s*[-—至到~]\s*(\d+(?:\.\d+)?)\2")
_POLICY_BOOK_RE = re.compile(r"《([^》]{4,40})》[^：:]{0,10}[：:](.+)$")

_ALIASES: Tuple[Tuple[str, str], ...] = (
    ("摩根士丹利", "大摩"), ("摩根大通", "小摩"), ("高盛集团", "高盛"), ("花旗集团", "花旗"),
    ("美国银行", "美银"), ("瑞银集团", "瑞银"), ("巴克莱银行", "巴克莱"), ("德意志银行", "德银"),
    ("实际控制人", "实控人"), ("全资子公司", "子公司"), ("有限责任公司", "公司"), ("股份有限公司", "公司"),
    ("无偿捐赠", "捐赠"), ("国家卫生健康委", "国家卫健委"), ("德克萨斯州", "德州"),
    ("新闻发言人就", ""), ("答记者问", "回应"), ("公告称", "公告"), ("发布公告", "公告"), ("表示", "称"),
)
_SESSION_WORDS = ("早间", "午间", "晚间", "早盘", "午盘", "尾盘", "隔夜", "盘前", "盘后", "开盘", "收盘")
_STRICT_ASYM_SESSIONS = {"早间", "午间", "晚间"}
_DIGEST_MARKERS = ("涨停分析", "新闻精选", "复盘", "要闻")
_WEATHER_WORDS = ("暴雪", "大风", "低温", "寒潮", "台风", "暴雨", "大雾", "霾", "高温", "沙尘暴", "冰雹", "雷电", "强对流", "干旱")
_OPPOSITE_PAIRS: Tuple[Tuple[Set[str], Set[str]], ...] = ((
    {"涨", "上涨", "涨超", "涨逾", "拉升", "走强", "翻红", "高开", "上调", "增持", "净流入", "净买入", "买入"},
    {"跌", "下跌", "跌超", "跌逾", "下挫", "走弱", "翻绿", "低开", "下调", "减持", "净流出", "净卖出", "卖出"},
),)
_SUBJ_COLON_RE = re.compile(r"^([\u4e00-\u9fa5A-Za-z0-9·*]{2,14})[：:]")
_SUBJ_VERB_RE = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z0-9·*]{2,14}?)"
    r"(?:期货|主力合约|首次覆盖|启动覆盖|对[\u4e00-\u9fa5A-Za-z0-9]+启动"
    r"|解读|研报|点评|预计|预期|表示|称|宣布|公告|发布|推出|披露|拟|将于|维持|上调|下调|给予)"
)

LEVEL_RANK: Dict[str, int] = {"A": 3, "B": 2, "C": 1}
_USABILITY_TIE_ORDER: Dict[str, int] = {"U1": 5, "U2": 4, "U3": 3, "U4": 2, "U5": 1, "U0": 0}


def clean_title_show(title: Optional[str], content: Optional[str], limit: int = 68) -> str:
    t = (title or "").strip()
    if t:
        return _DATELINE_RE.sub("", t).strip() or t
    c = (content or "").strip().replace("\n", " ")
    if not c:
        return ""
    if m := _BRACKET_PREFIX_RE.match(c):
        if inner := _DATELINE_RE.sub("", m.group(1)).strip():
            return inner
    c = _DATELINE_RE.sub("", c).strip()
    for sep in ("。", "！", "？"):
        idx = c.find(sep)
        if 0 < idx <= limit:
            return c[: idx + 1]
    return c[:limit] + ("…" if len(c) > limit else "")


def clean_body_lead(title: Optional[str], content: Optional[str], limit: int = 120) -> str:
    c = (content or "").strip()
    if not c:
        return (title or "").strip()[:limit]
    if m := _BRACKET_PREFIX_RE.match(c):
        c = c[m.end():].strip()
    return _TAIL_NOTE_RE.sub("", _DATELINE_RE.sub("", c).strip()).strip()[:limit]


def canonical_text(text: Optional[str]) -> str:
    if not text:
        return ""
    t = _RANGE_UNIT_RE.sub(r"\1-\3\2", _DATE_RE.sub("", _PAREN_CODE_RE.sub("", _LEAD_FILLER_RE.sub("", _DATELINE_RE.sub("", unicodedata.normalize("NFKC", text.strip()))))))
    for src, dst in _ALIASES:
        if src in t:
            t = t.replace(src, dst)
    return "".join(ch.lower() for ch in t if not (ch.isspace() or unicodedata.category(ch).startswith(("P", "S", "Z"))))


def _bigrams(s: str) -> Set[str]:
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _extract_nums(text: str) -> Set[float]:
    if not text:
        return set()
    t = _ORDINAL_RE.sub("", _TENOR_RE.sub("", _DATE_RE.sub("", _PAREN_CODE_RE.sub("", unicodedata.normalize("NFKC", text)))))
    out: Set[float] = set()
    for m in _NUM_RE.finditer(t):
        v = m.group(1)
        if (len(v) == 6 and "." not in v) or (v.isdigit() and 2020 <= int(v) <= 2035):
            continue
        try:
            out.add(round(float(v), 4))
        except ValueError:
            pass
    return out


def _extract_pcts(text: str) -> Set[float]:
    if not text:
        return set()
    out: Set[float] = set()
    for m in _PCT_RE.finditer(unicodedata.normalize("NFKC", text)):
        try:
            out.add(round(float(m.group(1)), 4))
        except ValueError:
            pass
    return out


def _extract_subject(head: str) -> str:
    t = _PAREN_CODE_RE.sub("", _LEAD_FILLER_RE.sub("", _DATELINE_RE.sub("", unicodedata.normalize("NFKC", head or "").strip())))
    for src, dst in _ALIASES:
        if src in t:
            t = t.replace(src, dst)
    m = _SUBJ_COLON_RE.match(t) or _SUBJ_VERB_RE.match(t)
    return m.group(1) if m else ""


def _extract_policy_clause(head: str) -> Tuple[str, str]:
    m = _POLICY_BOOK_RE.search(head or "")
    return (m.group(1).strip(), canonical_text(m.group(2))) if m else ("", "")


def _row_codes_set(row: Dict[str, Any]) -> Set[str]:
    out = {s for c in (row.get("_codes_all") or row.get("codes") or ()) if len(s := str(c or "").strip()) == 6 and s.isdigit()}
    head_src = (row.get("title") or "") or (row.get("content") or "")[:120]
    out.update(m.group(1) for m in _INLINE_CODE6_RE.finditer(head_src))
    return out


def _extract_features(row: Dict[str, Any]) -> Dict[str, Any]:
    head = row.get("title_show") or clean_title_show(row.get("title"), row.get("content"))
    bl = clean_body_lead(row.get("title"), row.get("content"))
    ch, cb = canonical_text(head), canonical_text(bl)
    book, clause = _extract_policy_clause(head)
    return {
        "ts": int(row.get("source_ts") or 0), "head": head, "ch": ch, "cb": cb,
        "bg_h": _bigrams(ch), "bg_b": _bigrams(cb), "codes": _row_codes_set(row),
        "nums_h": _extract_nums(head), "nums_all": _extract_nums(head + " " + bl),
        "pcts_h": _extract_pcts(head), "subj": _extract_subject(head),
        "sess": {w for w in _SESSION_WORDS if w in head},
        "is_digest": any(m in head for m in _DIGEST_MARKERS),
        "tenors": set(_TENOR_RE.findall(head)), "weather": {w for w in _WEATHER_WORDS if w in head},
        "book": book, "book_clause_bg": _bigrams(clause) if clause else set(),
    }


def _polarity_conflict(s1: str, s2: str) -> bool:
    for pos, neg in _OPPOSITE_PAIRS:
        p1, n1 = any(w in s1 for w in pos), any(w in s1 for w in neg)
        p2, n2 = any(w in s2 for w in pos), any(w in s2 for w in neg)
        if (p1 and not n1 and n2 and not p2) or (n1 and not p1 and p2 and not n2):
            return True
    return False


def _subjects_conflict(s1: str, s2: str, h1: str, h2: str) -> bool:
    if not s1 or not s2 or s1 == s2 or s1 in s2 or s2 in s1 or s1 in h2 or s2 in h1:
        return False
    if s1[-1] != s2[-1]:
        return True
    b1, b2 = _bigrams(s1), _bigrams(s2)
    return not (b1 and b2 and len(b1 & b2) / min(len(b1), len(b2)) >= 0.5)


def _match_pair(fi: Dict[str, Any], fj: Dict[str, Any]) -> Tuple[Optional[str], float]:
    dt = abs(fi["ts"] - fj["ts"])
    shared_codes = fi["codes"] & fj["codes"]
    if (
        (fi["ts"] and fj["ts"] and dt > 12 * 3600)
        or (fi["codes"] and fj["codes"] and not shared_codes)
        or (fi["sess"] and fj["sess"] and fi["sess"] != fj["sess"])
        or (fi["sess"] != fj["sess"] and (fi["is_digest"] or fj["is_digest"]) and ((fi["sess"] ^ fj["sess"]) & _STRICT_ASYM_SESSIONS))
        or (fi["tenors"] and fj["tenors"] and not (fi["tenors"] & fj["tenors"]))
        or (fi["weather"] and fj["weather"] and fi["weather"] != fj["weather"])
        or _polarity_conflict(fi["head"], fj["head"])
        or (not shared_codes and _subjects_conflict(fi["subj"], fj["subj"], fi["head"], fj["head"]))
    ):
        return None, 0.0
    if fi["book"] and fi["book"] == fj["book"] and fi["book_clause_bg"] and fj["book_clause_bg"]:
        min_c = min(len(fi["book_clause_bg"]), len(fj["book_clause_bg"]))
        if min_c >= 4 and len(fi["book_clause_bg"] & fj["book_clause_bg"]) / min_c < 0.35:
            return None, 0.0
    if fi["nums_h"] and fj["nums_h"] and not (fi["nums_h"] & fj["nums_h"]) and not (shared_codes and (fi["nums_all"] & fj["nums_all"])):
        return None, 0.0
    if fi["pcts_h"] and fj["pcts_h"] and not (fi["pcts_h"] & fj["pcts_h"]) and dt > 3600:
        if min(abs(a - b) for a in fi["pcts_h"] for b in fj["pcts_h"]) >= 1.5 and not (shared_codes and (fi["nums_all"] & fj["nums_all"])):
            return None, 0.0

    if fi["ch"] and fi["ch"] == fj["ch"]:
        return "S1_exact", 1.0
    if dt <= 4 * 3600 and min(len(fi["ch"]), len(fj["ch"])) >= 10:
        sh, lo = (fi["ch"], fj["ch"]) if len(fi["ch"]) <= len(fj["ch"]) else (fj["ch"], fi["ch"])
        if sh in lo:
            return "S2_substr", 0.95
        inter = len(fi["bg_h"] & fj["bg_h"])
        if inter >= 8 and fi["bg_h"] and fj["bg_h"]:
            cont, jacc = inter / min(len(fi["bg_h"]), len(fj["bg_h"])), inter / len(fi["bg_h"] | fj["bg_h"])
            if cont >= 0.80 and jacc >= 0.35:
                return "S2_cont", cont
    if dt <= 4 * 3600 and len(fi["bg_h"]) >= 5 and len(fj["bg_h"]) >= 5:
        inter = len(fi["bg_h"] & fj["bg_h"])
        if inter >= 6:
            jacc, cont = inter / len(fi["bg_h"] | fj["bg_h"]), inter / min(len(fi["bg_h"]), len(fj["bg_h"]))
            if jacc >= 0.50 or (cont >= 0.70 and jacc >= 0.36 and inter >= 8):
                return "S3_sim", jacc
    if shared_codes and len(fi["bg_b"]) >= 10 and len(fj["bg_b"]) >= 10:
        inter_b = len(fi["bg_b"] & fj["bg_b"])
        jacc_b, cont_b = inter_b / len(fi["bg_b"] | fj["bg_b"]), inter_b / min(len(fi["bg_b"]), len(fj["bg_b"]))
        if jacc_b >= 0.42 or (cont_b >= 0.62 and inter_b >= 14):
            return "S4_stkbody", jacc_b
    return None, 0.0


def pick_representative(members: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return min(members, key=lambda m: (
        int(m.get("source_ts") or 0) or 10**12,
        -int(bool((m.get("title") or "").strip())),
        -int(bool((m.get("url") or "").strip())),
        -LEVEL_RANK.get(str(m.get("source_level") or "").strip().upper(), 0),
        -len(m.get("content") or ""),
        str(m.get("uid") or ""),
    ))


def _consensus_usability(members: Sequence[Dict[str, Any]], rep: Dict[str, Any]) -> str:
    votes: Dict[str, Tuple[int, int]] = {}
    for m in members:
        u = str(m.get("usability") or "U0").strip().upper()
        if u != "U0":
            lvl = LEVEL_RANK.get(str(m.get("source_level") or "").strip().upper(), 0)
            cnt, best = votes.get(u, (0, 0))
            votes[u] = (cnt + 1, max(best, lvl))
    if not votes:
        return str(rep.get("usability") or "U0").strip().upper()
    return max(votes.items(), key=lambda kv: (kv[1][0], kv[1][1], _USABILITY_TIE_ORDER.get(kv[0], 0)))[0]


def cluster_rows(rows: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    if not rows:
        return []
    by_gid: Dict[Any, List[Dict[str, Any]]] = collections.OrderedDict()
    for r in rows:
        by_gid.setdefault(("g", r["group_id"]) if r.get("group_id") else ("u", r["uid"]), []).append(r)

    seeds = sorted(
        ({"members": ms, "rep": pick_representative(ms)} for ms in by_gid.values()),
        key=lambda c: (int(c["rep"].get("source_ts") or 0), str(c["rep"].get("uid") or "")),
    )
    merged: List[Dict[str, Any]] = []
    by_ch: Dict[str, List[int]] = collections.defaultdict(list)
    by_bg: Dict[str, List[int]] = collections.defaultdict(list)
    by_code: Dict[str, List[int]] = collections.defaultdict(list)

    for sc in seeds:
        feat = _extract_features(sc["rep"])
        cands: Set[int] = set(by_ch.get(feat["ch"], ())) if feat["ch"] else set()
        for bg in feat["bg_h"]:
            lst = by_bg.get(bg)
            if lst and len(lst) <= 45:
                cands.update(lst[-25:])
        for c in feat["codes"]:
            cands.update(by_code.get(c, ())[-30:])

        best_cid, best_score = None, 0.0
        for cid in cands:
            reason, score = _match_pair(feat, merged[cid]["rep_feat"])
            if reason is not None and score > best_score:
                best_cid, best_score = cid, score

        if best_cid is not None:
            merged[best_cid]["members"].extend(sc["members"])
            rep_f = merged[best_cid]["rep_feat"]
            for c in feat["codes"]:
                if c not in rep_f["codes"]:
                    rep_f["codes"].add(c)
                    by_code[c].append(best_cid)
        else:
            cid = len(merged)
            merged.append({"rep_feat": feat, "members": list(sc["members"])})
            if feat["ch"]:
                by_ch[feat["ch"]].append(cid)
            for bg in feat["bg_h"]:
                by_bg[bg].append(cid)
            for c in feat["codes"]:
                by_code[c].append(cid)

    return [c["members"] for c in merged]


def merge_cluster(members: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rep = dict(pick_representative(members))
    ordered = sorted(members, key=lambda m: (int(m.get("source_ts") or 0), str(m.get("uid") or "")))
    if not (rep.get("title") or "").strip():
        for m in ordered:
            if t := (m.get("title") or "").strip():
                rep["title_show"] = clean_title_show(t, m.get("content"))
                break
    if not (rep.get("url") or "").strip():
        for m in ordered:
            if u := (m.get("url") or "").strip():
                rep["url"] = u
                break

    code_list, name_list, seen_codes = [], [], set()
    for m in [rep, *(x for x in ordered if x["uid"] != rep["uid"])]:
        mcodes = m["_codes_all"] if m.get("_codes_all") is not None else (m.get("codes") or [])
        mnames = m["_names_all"] if m.get("_names_all") is not None else (m.get("names") or [])
        for idx, c in enumerate(mcodes):
            if c and c not in seen_codes:
                seen_codes.add(c)
                code_list.append(c)
                name_list.append((mnames[idx] if idx < len(mnames) else c) or c)

    sources_list = sorted({str(m.get("source") or "").strip() for m in members if m.get("source")})
    best_lvl = max((str(m.get("source_level") or "").strip().upper() for m in members), key=lambda lv: LEVEL_RANK.get(lv, 0), default="")
    group_n = max(len(members), int(rep.get("group_n") or 1))
    rep.update({
        "codes": code_list[:2], "names": name_list[:2], "codes_more": max(0, len(code_list) - 2),
        "_codes_all": code_list, "_names_all": name_list,
        "mine": any(bool(m.get("mine")) for m in members),
        "source_level": best_lvl if LEVEL_RANK.get(best_lvl, 0) > 0 else "",
        "usability": _consensus_usability(members, rep),
        "group_n": group_n, "group_sources": max(len(sources_list), int(rep.get("group_sources") or 1)),
        "merged_count": max(0, group_n - 1), "sources_list": sources_list,
        "cluster_uids": [str(m.get("uid") or "") for m in ordered if m.get("uid")],
    })
    return rep


def find_cluster_members(target_uid: str, day_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    for members in cluster_rows(day_rows):
        if any(str(m.get("uid") or "") == target_uid for m in members):
            return sorted(members, key=lambda m: (int(m.get("source_ts") or 0), str(m.get("uid") or "")))
    return []
