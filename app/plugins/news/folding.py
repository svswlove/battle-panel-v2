# -*- coding: utf-8 -*-
"""news 插件同源/同事件折叠层（Layer 2，纯函数，零 DB/网络/三方依赖）。

与 cleaning.py（Layer 1：真重复去重 S1..S4 -> 已合 X 条重复）严格分离：
- 本模块只把「同份文件 / 同一场会议发言 / 同机构短窗爆发」的子条款折进 1 张父卡的 fold_members，
  不修改任何成员的 source_ts / merged_count / group_n，也不会在 Replay 回放中越过 cutoff。
- 父卡评级取组内 max(grade)（S > A > B > C），避免漏掉高优子条款。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Sequence

GRADE_RANK = {"S": 4, "A": 3, "B": 2, "C": 1}
_STATUS_TAIL_RE = re.compile(
    r"[（(]?\s*(?:公开征求意见稿|征求意见稿|意见稿|修订草案|草案|试行|暂行|实施细则|全文|解读)\s*[)）]?$"
)
_BOOK_RE = re.compile(r"《([^》]{4,48})》")
_ORG_PREFIX_RE = re.compile(r"^([\u4e00-\u9fa5A-Za-z0-9·]{2,12})[：:]")
_CONF_RE = re.compile(
    r"(第\s*[0-9一二三四五六七八九十百]+\s*届[\u4e00-\u9fa5A-Za-z0-9（）()\-\s]{2,22}?(?:年会|论坛|峰会|大会|工作会议|座谈会|发布会|吹风会|新闻发布会))"
)
_OVERVIEW_RE = re.compile(r"(?:行动计划|总体|到20\d{2}年?|要点|汇总|全文|一文读懂|一图|工作会议)")
_GENERIC_BOOKS = frozenset({
    "意见", "通知", "公告", "办法", "条例", "规定", "方案", "计划", "纲要",
    "工作方案", "行动方案", "指导意见", "实施意见", "管理办法", "管理规定",
    "公司法", "证券法", "刑法", "民法典", "宪法", "监管办法", "实施细则",
})
_DIGEST_RE = re.compile(r"(?:要闻汇总|新闻汇总|早间要闻|晚间要闻|隔夜要闻|盘前必读|新闻联播|新闻精选)")

_DOC_WIN_S = 6 * 3600
_CONF_WIN_S = 4 * 3600
_BURST_WIN_S = 30 * 60


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s or "").strip()))


def _bigrams(s: str) -> set[str]:
    clean = "".join(ch for ch in s if not (ch.isspace() or unicodedata.category(ch).startswith(("P", "S", "Z"))))
    return {clean[i:i + 2] for i in range(len(clean) - 1)} if len(clean) >= 2 else set()


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    u = len(a | b)
    return len(a & b) / u if u else 0.0


def extract_doc_anchor(text: str) -> str:
    """提取实质性《文件》锚点，剥离征求意见稿等后缀并过滤泛用书名。"""
    for m in _BOOK_RE.finditer(text or ""):
        raw = _norm(m.group(1))
        base = _STATUS_TAIL_RE.sub("", raw).strip()
        if len(base) >= 6 and base not in _GENERIC_BOOKS:
            return base
    return ""


def extract_conf_anchor(text: str) -> str:
    m = _CONF_RE.search(text or "")
    return _norm(m.group(1)) if m else ""


def extract_org_prefix(title_show: str) -> str:
    m = _ORG_PREFIX_RE.match((title_show or "").strip())
    return m.group(1).strip() if m else ""


def _row_text(row: dict[str, Any]) -> tuple[str, str]:
    head = str(row.get("title_show") or row.get("title") or "").strip()
    body = str(row.get("content") or row.get("snippet") or "").strip()[:220]
    return head, body


def _row_features(row: dict[str, Any]) -> dict[str, Any]:
    head, body = _row_text(row)
    combined = f"{head} {body}"
    is_digest = bool(_DIGEST_RE.search(head))
    org = "" if is_digest else extract_org_prefix(head)
    # 剥离机构前缀后再算 2-gram，避免同机构不同主题因“国家数据局：”等套话虚高重合
    head_stripped = head[len(org) + 1:].strip() if org and head.startswith(org) and len(head) > len(org) + 1 else head
    body_stripped = body[len(f"【{head}】"):].strip() if body.startswith(f"【{head}】") else body
    codes = set(str(c).strip() for c in (row.get("_codes_all") or row.get("codes") or ()) if str(c).strip())
    return {
        "ts": int(row.get("source_ts") or 0),
        "head": head,
        "body": body,
        "org": org,
        "doc": "" if is_digest else extract_doc_anchor(combined),
        "conf": "" if is_digest else extract_conf_anchor(combined),
        "bg": _bigrams(f"{head_stripped} {body_stripped}"),
        "codes": codes,
        "is_digest": is_digest,
        "grade_rank": GRADE_RANK.get(str(row.get("grade") or "B").upper(), 2),
        "has_overview": bool(_OVERVIEW_RE.search(head)),
    }


def _child_view(r: dict[str, Any]) -> dict[str, Any]:
    head = str(r.get("title_show") or r.get("title") or "").strip()
    snip = str(r.get("snippet") or r.get("content") or "").strip()
    if snip.startswith(f"【{head}】"):
        snip = snip[len(head) + 2:].strip()
    return {
        "uid": str(r.get("uid") or ""),
        "time": str(r.get("time") or "--:--"),
        "source_ts": int(r.get("source_ts") or 0),
        "source": str(r.get("source") or ""),
        "title_show": head,
        "grade": str(r.get("grade") or "B").upper(),
        "grade_label": str(r.get("grade_label") or ""),
        "usability": str(r.get("usability") or "U0"),
        "snippet": snip[:160],
        "url": str(r.get("url") or ""),
    }


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def fold_clusters(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """对 Layer 1 去重并定级后的卡片做同源折叠，返回带 fold_members 的父卡列表。"""
    n = len(rows)
    if n <= 1:
        return [
            {**r, "fold_count": 0, "fold_reason": "", "fold_members": []}
            for r in rows
        ]
    feats = [_row_features(r) for r in rows]
    uf = _UnionFind(n)
    reasons: dict[tuple[int, int], str] = {}

    def _link(i: int, j: int, reason: str) -> None:
        ri, rj = uf.find(i), uf.find(j)
        if ri != rj:
            uf.union(i, j)
            reasons[(min(i, j), max(i, j))] = reason

    # 1. F1_doc: 同一份实质性《文件》且时间窗 <= 6h
    by_doc: dict[str, list[int]] = {}
    for i, f in enumerate(feats):
        if f["doc"]:
            by_doc.setdefault(f["doc"], []).append(i)
    for idxs in by_doc.values():
        if len(idxs) < 2:
            continue
        idxs.sort(key=lambda k: feats[k]["ts"])
        for a in range(len(idxs) - 1):
            i, j = idxs[a], idxs[a + 1]
            if not (feats[i]["ts"] and feats[j]["ts"]) or abs(feats[j]["ts"] - feats[i]["ts"]) <= _DOC_WIN_S:
                # 避免把关联不同个股且无共同机构前缀的公告误折
                if feats[i]["org"] and feats[j]["org"] and feats[i]["org"] == feats[j]["org"]:
                    _link(i, j, "F1_doc")
                elif not (feats[i]["codes"] and feats[j]["codes"] and not (feats[i]["codes"] & feats[j]["codes"])):
                    _link(i, j, "F1_doc")

    # 2. F2_conference: 同一发言人/机构 + 同一场会议且时间窗 <= 4h
    by_conf: dict[tuple[str, str], list[int]] = {}
    for i, f in enumerate(feats):
        if f["conf"] and f["org"]:
            by_conf.setdefault((f["org"], f["conf"]), []).append(i)
    for idxs in by_conf.values():
        if len(idxs) < 2:
            continue
        idxs.sort(key=lambda k: feats[k]["ts"])
        for a in range(len(idxs) - 1):
            i, j = idxs[a], idxs[a + 1]
            if not (feats[i]["ts"] and feats[j]["ts"]) or abs(feats[j]["ts"] - feats[i]["ts"]) <= _CONF_WIN_S:
                _link(i, j, "F2_conference")

    # 3. F3_org_burst: 同机构前缀在 30 分钟内 >= 3 条且无冲突个股代码 + 文本 2-gram 重合 >= 0.14
    by_org: dict[str, list[int]] = {}
    for i, f in enumerate(feats):
        if f["org"] and not f["codes"]:
            by_org.setdefault(f["org"], []).append(i)
    for idxs in by_org.values():
        if len(idxs) < 3:
            continue
        idxs.sort(key=lambda k: feats[k]["ts"])
        for a in range(len(idxs)):
            i = idxs[a]
            cluster_hits = []
            for b in range(a + 1, len(idxs)):
                j = idxs[b]
                if feats[i]["ts"] and feats[j]["ts"] and abs(feats[j]["ts"] - feats[i]["ts"]) > _BURST_WIN_S:
                    break
                if _jaccard(feats[i]["bg"], feats[j]["bg"]) >= 0.18:
                    cluster_hits.append(j)
            if len(cluster_hits) >= 2:
                for j in cluster_hits:
                    _link(i, j, "F3_org_burst")

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)

    out: list[dict[str, Any]] = []
    for members_idx in groups.values():
        if len(members_idx) == 1:
            r = rows[members_idx[0]]
            out.append({**r, "fold_count": 0, "fold_reason": "", "fold_members": []})
            continue
        # 父卡选择：最高档位 -> 含总览信号 -> 最早时间戳 -> uid
        rep_i = min(
            members_idx,
            key=lambda k: (
                -feats[k]["grade_rank"],
                -int(feats[k]["has_overview"]),
                feats[k]["ts"] or 10**12,
                str(rows[k].get("uid") or ""),
            ),
        )
        rep = dict(rows[rep_i])
        # 父卡档位取组内 max(grade)（rep 已按 -grade_rank 排序，这里显式兜底）
        best_r = max((rows[k] for k in members_idx), key=lambda x: GRADE_RANK.get(str(x.get("grade") or "B").upper(), 2))
        for gk in ("grade", "grade_label", "grade_why", "importance", "importance_why"):
            if gk in best_r:
                rep[gk] = best_r[gk]
        rep["mine"] = any(bool(rows[k].get("mine")) for k in members_idx)
        # 展示顺序：按时间倒序排列子条款（含全部成员，标记当前主卡）
        ordered = sorted(members_idx, key=lambda k: (-(feats[k]["ts"]), str(rows[k].get("uid") or "")))
        children = [{**_child_view(rows[k]), "is_rep": k == rep_i} for k in ordered if k != rep_i]
        mset = set(members_idx)
        reason = next((rv for (a, b), rv in reasons.items() if a in mset and b in mset), "F1_doc")
        rep.update(
            fold_count=len(children),
            fold_reason=reason,
            fold_members=children,
        )
        out.append(rep)
    return out


def fold_stats(folded_rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    folded_total = sum(int(r.get("fold_count") or 0) for r in folded_rows)
    fold_groups = sum(1 for r in folded_rows if int(r.get("fold_count") or 0) > 0)
    return {"folded_total": folded_total, "fold_groups": fold_groups}
