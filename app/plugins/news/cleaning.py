# -*- coding: utf-8 -*-
"""news 插件清洗与多级语义去重模块（只读纯函数，零 DB/网络/跨仓导入）。"""
from __future__ import annotations

import collections
import re
import unicodedata
from typing import Any, Sequence

_DATELINE_RE = re.compile(
    r"^(?:【[^】]{0,120}】\s*)*(?:(?:财联社|东方财富|东财|界面新闻|证券时报|每日经济新闻|上海证券报|中国证券报|央视新闻|新华社|南方财经)\s*\d{1,2}月\d{1,2}日(?:电|讯)"
    r"|每经AI快讯|e公司讯|上证报中国证券网讯|中证报中证网讯|\d{1,2}月\d{1,2}日(?:电|讯))[，,：:\s]*"
)
_MEDIA_PREFIX_RE = re.compile(
    r"^(?:财联社|东方财富|东财|界面新闻|证券时报|每日经济新闻|上海证券报|中国证券报|央视新闻|新华社|南方财经|金十数据|格隆汇|同花顺|新浪财经)"
    r"(?=\s*(?:(?:20\d{2}年)?\d{1,2}月\d{1,2}日|[：:]|\s*(?:早间|午间|晚间|盘前|隔夜)?(?:新闻精选|要闻|电报|早报|晚报|午报)))"
)
_BRACKET_PREFIX_RE = re.compile(r"^\s*【([^】]{2,120})】\s*")
_LEAD_FILLER_RE = re.compile(r"^(?:截至目前|据悉|据报道|最新消息|记者获悉|记者了解到)[，,：:\s]*")
_PAREN_CODE_RE = re.compile(r"[（(]\s*(?:(?:sh|sz|bj|hk)?\d{5,6}(?:\.(?:sh|sz|bj|hk))?|[A-Za-z0-9.\-]{2,12})\s*[)）]", re.I)
_INLINE_CODE6_RE = re.compile(r"[（(]\s*(?:sh|sz|bj)?(\d{6})(?:\.(?:sh|sz|bj))?\s*[)）]", re.I)
_INLINE_HK_CODE_RE = re.compile(r"[（(]\s*(?:hk(\d{5})|(\d{5})\.hk)\s*[)）]", re.I)
_TAIL_NOTE_RE = re.compile(r"(?:小财注|财联社注|注)[：:].*$", re.S)
_DATE_RE = re.compile(r"(?:20\d{2}年)?\d{1,2}月\d{1,2}日(?:\d{1,2}时)?|\d{4}-\d{2}-\d{2}")
_TIME_HM_RE = re.compile(r"\d{1,2}时(?:\d{1,2}分)?")
_MONTH_RE = re.compile(r"(?:20\d{2}年)?(?:\d{1,2}(?:\s*[-—至到~]\s*\d{1,2})?月(?:份)?|前\d{1,2}个月|\d\s*[-—至到~]\s*\d季度)")
_THOUSAND_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_RANGE_HYPHEN_RE = re.compile(r"(\d+(?:\.\d+)?(?:[%℃°]|亿元|万元|万股|美元|港元|万|亿|元|股|点)?)\s*[-—~]\s*(?=\d)")
_TENOR_RE, _ORDINAL_RE = re.compile(r"\d+年期"), re.compile(r"第\d+")
_NUM_RE = re.compile(r"(?<![\d.])((?:(?<![A-Za-z])[+-])?\d+(?:\.\d+)?)(?!\d)")
_LOSS_NUM_RE = re.compile(
    r"(?<![减扭])(?:净亏损?|预亏|首亏|续亏|增亏|转亏|亏损)\s*(?:约|超|逾|近|达|至|为)?\s*"
    r"(\d+(?:\.\d+)?)(?:\s*(?:万|亿|亿元|万元|美元|港元|欧元|元)?\s*[-—至到~]\s*(\d+(?:\.\d+)?))?"
)
_PCT_RE = re.compile(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)%")
_RANGE_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)(万|亿|亿元|万元|万股|美元|港元|元|%)\s*[-—至到~]\s*(\d+(?:\.\d+)?)\2")
_POLICY_BOOK_RE = re.compile(r"《([^》]{4,40})》[^：:]{0,10}[：:](.+)$")
_FISCAL_PERIOD = r"(?:20\d{2}年?(?:度|一季度|二季度|三季度|四季度|上半年|下半年|前三季度|全年)?|一季度|二季度|三季度|四季度|上半年|下半年|前三季度|全年|Q[1-4]|H[12]|去年|今年|明年)?"
_FISCAL_PERIOD_TAIL_RE = re.compile(
    r"(?:20\d{2}年?(?:度|一季度|二季度|三季度|四季度|上半年|下半年|前三季度|全年)?|一季度|二季度|三季度|四季度|上半年|下半年|前三季度|全年)$"
)
_SUBJ_COLON_RE = re.compile(r"^([\u4e00-\u9fa5A-Za-z0-9·*]{2,14})[：:]")
_SUBJ_VERB_RE = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z0-9·*]{2,14}?)" + _FISCAL_PERIOD +
    r"(?:期货|主力合约|首次覆盖|启动覆盖|对[\u4e00-\u9fa5A-Za-z0-9]+启动"
    r"|解读|研报|点评|预计|预期|表示|称|宣布|公告|发布|推出|披露|拟|将于|维持|上调|下调|给予"
    r"|营收|营业收入|净利润|净利|净亏|业绩|利润|增长|同比|环比|下降|下滑|盈利|亏损|扭亏|预增|预减|略增|略减|预盈|预亏|首亏|增亏|续亏|续盈|减亏"
    r"|收到|获得|获批|获准|签署|签订|中标|入围|竞得|投资|斥资|募资|定增|配股|发债|转让|出售|出让|购买|买入|设立|成立|变更|更名|回应|澄清|完成|取得|达成|携手|联合|开工|投产|量产|交付|起诉|召开|举行|启动|斩获|拿下|实现|同意|申请|提交|递交|递表"
    r"|涨停|跌停|复牌|停牌|收购|减持|增持|回购|派息|分红|在港交所|港交所)"
)
_GENERIC_SUBJ = frozenset({
    "机构", "券商", "分析", "分析师", "专家", "人士", "消息人士", "知情人士",
    "媒体", "外媒", "报道", "市场", "公司", "官方", "部门", "两部门", "三部门", "四部门", "多部门", "九部门",
    "中方", "美方", "欧方", "日方", "韩方", "俄方", "乌方",
})
_NON_ENTITY_PREFIX_RE = re.compile(
    r"^(?:今年|去年|明年|今日|昨日|明日|本月|上月|下月|本周|上周|早盘|午盘|尾盘|开盘|收盘|盘前|盘后|午间|早间|晚间"
    r"|截至|前\d+个月|\d+年|\d+月|\d+日|第\d+|据|目前|最新|消息|快讯|热点|重磅|突发|刚刚|快评"
    r"|机构|市场|行业|板块|全国|我国|中国|国内|国际|全球|美国|欧美|欧洲|日本|韩国|香港|港股|美股|a股|沪指|深成指|创业板|北交所|央行|两部门|三部门|多部门)$"
)
_ALIASES = (
    ("摩根士丹利", "大摩"), ("摩根大通", "小摩"), ("高盛集团", "高盛"), ("花旗集团", "花旗"),
    ("美国银行", "美银"), ("瑞银集团", "瑞银"), ("巴克莱银行", "巴克莱"), ("德意志银行", "德银"),
    ("实际控制人", "实控人"), ("全资子公司", "子公司"), ("有限责任公司", "公司"), ("股份有限公司", "公司"),
    ("无偿捐赠", "捐赠"), ("国家卫生健康委", "国家卫健委"), ("德克萨斯州", "德州"),
    ("新闻发言人就", ""), ("答记者问", "回应"), ("公告称", "公告"), ("发布公告", "公告"), ("表示", "称"),
    ("上海黄金交易所", "上金所"), ("上海期货交易所", "上期所"),
    ("大连商品交易所", "大商所"), ("郑州商品交易所", "郑商所"), ("广州期货交易所", "广期所"),
    ("中国人民银行", "央行"), ("人民银行", "央行"),
    ("韩国综指", "韩国KOSPI指数"), ("深成指", "深证成指"), ("上证指数", "沪指"),
)
_SESSION_WORDS = ("早间", "午间", "晚间", "早盘", "午盘", "尾盘", "隔夜", "盘前", "盘后", "开盘", "收盘")
_STRICT_ASYM_SESSIONS = {"早间", "午间", "晚间"}
_DIGEST_MARKERS = ("涨停分析", "新闻精选", "复盘", "要闻", "早报", "午报", "晚报", "避雷针", "盘前必读", "新闻联播")
_WEATHER_WORDS = ("暴雪", "大风", "低温", "寒潮", "台风", "暴雨", "大雾", "霾", "高温", "沙尘暴", "冰雹", "雷电", "强对流", "干旱")
_POS_WORDS = {
    "涨", "上涨", "涨超", "涨逾", "拉升", "走强", "翻红", "高开", "上调", "增持", "净流入", "净买入", "买入",
    "增长", "预增", "略增", "续盈", "预盈", "增盈", "扭亏", "减亏", "盈利", "同比增", "环比增", "增超", "增逾", "大增", "暴增",
}
_NEG_WORDS = {
    "跌", "下跌", "跌超", "跌逾", "下挫", "走弱", "翻绿", "低开", "下调", "减持", "净流出", "净卖出", "卖出",
    "下降", "下滑", "减少", "亏损", "净亏", "预亏", "转亏", "预减", "略减", "首亏", "增亏", "续亏",
    "降超", "降逾", "大降", "骤降", "暴跌", "同比降", "环比降", "略降", "微降",
}
LEVEL_RANK = {"A": 3, "B": 2, "C": 1}
_USABILITY_TIE_ORDER = {"U1": 5, "U2": 4, "U3": 3, "U4": 2, "U5": 1, "U0": 0}

def _strip_alias(text: str) -> str:
    t = unicodedata.normalize("NFKC", text.strip())
    t = _PAREN_CODE_RE.sub("", _LEAD_FILLER_RE.sub("", _MEDIA_PREFIX_RE.sub("", _DATELINE_RE.sub("", t))))
    for src, dst in _ALIASES:
        t = t.replace(src, dst)
    return t

def clean_title_show(title: str | None, content: str | None, limit: int = 68) -> str:
    if t := (title or "").strip():
        return _DATELINE_RE.sub("", t).strip() or t
    if not (c := (content or "").strip().replace("\n", " ")):
        return ""
    if (m := _BRACKET_PREFIX_RE.match(c)) and (inner := _DATELINE_RE.sub("", m.group(1)).strip()):
        return inner[:limit] + ("…" if len(inner) > limit else "")
    c = _DATELINE_RE.sub("", c).strip()
    for sep in ("。", "！", "？"):
        if 0 < (idx := c.find(sep)) <= limit:
            return c[: idx + 1]
    return c[:limit] + ("…" if len(c) > limit else "")

def clean_body_lead(title: str | None, content: str | None, limit: int = 120) -> str:
    if not (c := (content or "").strip()):
        return (title or "").strip()[:limit]
    if m := _BRACKET_PREFIX_RE.match(c):
        c = c[m.end():].strip()
    return _TAIL_NOTE_RE.sub("", _DATELINE_RE.sub("", c).strip()).strip()[:limit]

def canonical_text(text: str | None) -> str:
    if not text:
        return ""
    t = _RANGE_UNIT_RE.sub(r"\1-\3\2", _DATE_RE.sub("", _strip_alias(text)))
    return "".join(ch.lower() for ch in t if not (ch.isspace() or unicodedata.category(ch).startswith(("P", "S", "Z"))))

_bigrams = lambda s: {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()
_ts_uid = lambda m: (int(m.get("source_ts") or 0), str(m.get("uid") or ""))

def _overlap(a: set[str], b: set[str]) -> tuple[int, float, float]:
    inter = len(a & b)
    return inter, inter / len(a | b), inter / min(len(a), len(b))

def _body_4grams(cb: str) -> list[str]:
    if len(cb) < 8:
        return []
    end = min(len(cb), 180) - 3
    return [cb[i:i + 4] for i in range(0, end, 2)]

def _nums(text: str, pat: re.Pattern = _NUM_RE, strip_meta: bool = True) -> set[float]:
    if not text:
        return set()
    t = _THOUSAND_COMMA_RE.sub("", unicodedata.normalize("NFKC", text))
    if strip_meta:
        t = _ORDINAL_RE.sub("", _TENOR_RE.sub("", _MONTH_RE.sub("", _DATE_RE.sub("", _PAREN_CODE_RE.sub("", t)))))
    if pat is _NUM_RE:
        t = _LOSS_NUM_RE.sub(lambda m: f" -{m.group(1)}; -{m.group(2)}" if m.group(2) else f" -{m.group(1)}", t)
    t = _RANGE_HYPHEN_RE.sub(r"\1 ", t)
    out: set[float] = set()
    for m in pat.finditer(t):
        v = m.group(1)
        abs_v = v.lstrip("+-")
        if not (strip_meta and ((len(abs_v) == 6 and "." not in abs_v) or (abs_v.isdigit() and 2020 <= int(abs_v) <= 2035))):
            try:
                val = round(float(v), 4)
                out.add(0.0 if val == 0.0 else val)
            except ValueError:
                pass
    return out

def _extract_codes(row: dict[str, Any]) -> set[str]:
    codes: set[str] = set()
    for c in (row.get("_codes_all") or row.get("codes") or ()):
        s = str(c or "").strip().lower()
        if s.endswith(".hk") and len(s[:-3]) == 5 and s[:-3].isdigit():
            codes.add(f"hk{s[:-3]}")
        elif s.startswith("hk") and len(s[2:]) == 5 and s[2:].isdigit():
            codes.add(s)
        elif len(s) == 5 and s.isdigit():
            codes.add(f"hk{s}")
        elif len(s) == 6 and s.isdigit():
            codes.add(s)
    src_txt = (row.get("title") or "") or (row.get("content") or "")[:120]
    codes.update(m.group(1) for m in _INLINE_CODE6_RE.finditer(src_txt))
    hk_txt = f"{row.get('title') or ''} {(row.get('content') or '')[:80]}"
    for m in _INLINE_HK_CODE_RE.finditer(hk_txt):
        codes.add(f"hk{m.group(1) or m.group(2)}")
    return codes

def _subj_compatible(fi: dict, fj: dict) -> bool:
    s1, s2 = fi["subj"], fj["subj"]
    if s1 and s2:
        if s1 in _GENERIC_SUBJ or s2 in _GENERIC_SUBJ:
            return True
        return s1 == s2 or s1 in s2 or s2 in s1 or s1 in fj["head"] or s2 in fi["head"]
    if s1 and s1 not in _GENERIC_SUBJ:
        return s1 in fj["head"] or (bool(fi["subj_c"]) and fi["subj_c"] in fj["cb"])
    if s2 and s2 not in _GENERIC_SUBJ:
        return s2 in fi["head"] or (bool(fj["subj_c"]) and fj["subj_c"] in fi["cb"])
    return True

def _prefix_divergent(fi: dict, fj: dict) -> bool:
    ch1, ch2 = fi["ch"], fj["ch"]
    if len(ch1) < 8 or len(ch2) < 8 or ch1 == ch2:
        return False
    idx2: dict[str, int] = {}
    for j in range(min(len(ch2) - 3, 14)):
        g = ch2[j:j + 4]
        if g not in idx2:
            idx2[g] = j
    anchor = None
    for i in range(min(len(ch1) - 3, 14)):
        if (j := idx2.get(ch1[i:i + 4])) is not None:
            anchor = (i, j)
            break
    if not anchor:
        return False
    i0, j0 = anchor
    if not (2 <= i0 <= 8 and 2 <= j0 <= 8):
        return False
    p1, p2 = ch1[:i0], ch2[:j0]
    if p1 == p2 or p1 in p2 or p2 in p1 or "的" in p1 or "的" in p2:
        return False
    if p1 in ch2 or p2 in ch1 or p1 in fj["cb"] or p2 in fi["cb"]:
        return False
    if p1 in _GENERIC_SUBJ or p2 in _GENERIC_SUBJ:
        return False
    if _NON_ENTITY_PREFIX_RE.match(p1) or _NON_ENTITY_PREFIX_RE.match(p2):
        return False
    if any(c.isdigit() for c in p1) and any(c.isdigit() for c in p2):
        return False
    return True

def _extract_features(row: dict[str, Any], extra_sources: set[str] | None = None) -> dict[str, Any]:
    head = row.get("title_show") or clean_title_show(row.get("title"), row.get("content"))
    bl = clean_body_lead(row.get("title"), row.get("content"), limit=220)
    ch, cb = canonical_text(head), canonical_text(bl)
    pm = _POLICY_BOOK_RE.search(head or "")
    book, clause = (pm.group(1).strip(), canonical_text(pm.group(2))) if pm else ("", "")
    subj_t = _TIME_HM_RE.sub("", _DATE_RE.sub("", _strip_alias(head or ""))).strip()
    sm = _SUBJ_COLON_RE.match(subj_t) or _SUBJ_VERB_RE.match(subj_t)
    subj = sm.group(1) if sm else ""
    if subj and (sm2 := _SUBJ_VERB_RE.match(subj)):
        subj = sm2.group(1)
    subj = _FISCAL_PERIOD_TAIL_RE.sub("", subj).strip()
    codes = _extract_codes(row)
    nums_h, nums_b = _nums(head), _nums(bl)
    pcts_h = _nums(head, _PCT_RE, False) if "%" in head else set()
    neg_h = any(w in head for w in _NEG_WORDS) or any(x < 0 for x in nums_h) or any(x < 0 for x in pcts_h)
    pos_h = any(w in head for w in _POS_WORDS)
    srcs = set(extra_sources or ())
    if s := str(row.get("source") or "").strip().lower():
        srcs.add(s)
    return {
        "ts": int(row.get("source_ts") or 0), "head": head, "ch": ch, "cb": cb,
        "bg_h": _bigrams(ch), "bg_b": _bigrams(cb), "b4": _body_4grams(cb), "codes": codes,
        "nums_h": nums_h, "nums_b": nums_b, "nums_all": nums_h | nums_b,
        "pcts_h": pcts_h, "pos_h": pos_h, "neg_h": neg_h,
        "subj": subj, "subj_c": canonical_text(subj) if subj else "",
        "sess": {w for w in _SESSION_WORDS if w in head},
        "is_digest": any(m in head for m in _DIGEST_MARKERS),
        "tenors": set(_TENOR_RE.findall(head)), "weather": {w for w in _WEATHER_WORDS if w in head},
        "book": book, "book_clause_bg": _bigrams(clause) if clause else set(),
        "sources": srcs,
    }

def _match_pair(fi: dict, fj: dict) -> tuple[str | None, float]:
    dt = abs(fi["ts"] - fj["ts"])
    if fi["ts"] and fj["ts"] and dt > 12 * 3600:
        return None, 0.0
    if fi["is_digest"] != fj["is_digest"]:
        return None, 0.0
    shared, both_digest = fi["codes"] & fj["codes"], fi["is_digest"] and fj["is_digest"]
    if fi["codes"] and fj["codes"] and not shared and not (both_digest and fi["ch"] and fi["ch"] == fj["ch"]):
        return None, 0.0
    if (
        (fi["sess"] and fj["sess"] and fi["sess"] != fj["sess"])
        or (fi["weather"] and fj["weather"] and fi["weather"] != fj["weather"])
        or (both_digest and fi["sess"] != fj["sess"] and ((fi["sess"] ^ fj["sess"]) & _STRICT_ASYM_SESSIONS))
        or (fi["tenors"] and fj["tenors"] and not (fi["tenors"] & fj["tenors"]))
        or (fi["pos_h"] and not fi["neg_h"] and fj["neg_h"] and not fj["pos_h"])
        or (fi["neg_h"] and not fi["pos_h"] and fj["pos_h"] and not fj["neg_h"])
    ):
        return None, 0.0
    if not shared and not _subj_compatible(fi, fj):
        return None, 0.0
    if fi["book"] and fi["book"] == fj["book"] and fi["book_clause_bg"] and fj["book_clause_bg"]:
        min_c = min(len(fi["book_clause_bg"]), len(fj["book_clause_bg"]))
        if min_c >= 4 and len(fi["book_clause_bg"] & fj["book_clause_bg"]) / min_c < 0.35:
            return None, 0.0
    if any(x != 0 and -x in fj["nums_h"] for x in fi["nums_h"]):
        return None, 0.0
    if fi["pcts_h"] and fj["pcts_h"]:
        if (all(x > 0 for x in fi["pcts_h"]) and all(x < 0 for x in fj["pcts_h"])) or (
            all(x < 0 for x in fi["pcts_h"]) and all(x > 0 for x in fj["pcts_h"])
        ):
            return None, 0.0
    cross_src = bool(fi["sources"] and fj["sources"] and not (fi["sources"] & fj["sources"]))
    shared_nums = bool(shared and (fi["nums_all"] & fj["nums_all"]))
    pct_conflict = bool(fi["pcts_h"] and fj["pcts_h"] and not (fi["pcts_h"] & fj["pcts_h"]))
    pct_gap = min(abs(a - b) for a in fi["pcts_h"] for b in fj["pcts_h"]) if pct_conflict else 0.0
    if pct_conflict and dt > 3600 and not shared_nums and pct_gap >= 1.5:
        return None, 0.0
    cross_hb_nums = bool(cross_src and not (pct_conflict and pct_gap >= 0.5) and ((fi["nums_h"] & fj["nums_b"]) or (fj["nums_h"] & fi["nums_b"])))
    if fi["nums_h"] and fj["nums_h"] and not (fi["nums_h"] & fj["nums_h"]) and not shared_nums and not cross_hb_nums:
        return None, 0.0
    if fi["ch"] and fi["ch"] == fj["ch"]:
        return "S1_exact", 1.0
    _ok = lambda tag, sc: (None, 0.0) if (not shared and not fi["subj"] and not fj["subj"] and _prefix_divergent(fi, fj)) else (tag, sc)
    sh, lo = (fi["ch"], fj["ch"]) if len(fi["ch"]) <= len(fj["ch"]) else (fj["ch"], fi["ch"])
    if dt <= 4 * 3600:
        min_ch = len(sh)
        if min_ch >= 10 and sh in lo:
            return _ok("S2_substr", 0.95)
        if fi["bg_h"] and fj["bg_h"]:
            inter, jacc, cont = _overlap(fi["bg_h"], fj["bg_h"])
            if min_ch >= 10 and inter >= 8 and cont >= 0.80 and jacc >= 0.35:
                return _ok("S2_cont", cont)
            if len(fi["bg_h"]) >= 5 and len(fj["bg_h"]) >= 5 and inter >= 6 and (jacc >= 0.50 or (cont >= 0.70 and jacc >= 0.36 and inter >= 8)):
                return _ok("S3_sim", jacc)
    if shared and len(fi["bg_b"]) >= 10 and len(fj["bg_b"]) >= 10:
        inter_b, jacc_b, cont_b = _overlap(fi["bg_b"], fj["bg_b"])
        if jacc_b >= 0.42 or (cont_b >= 0.62 and inter_b >= 14):
            return _ok("S4_stkbody", jacc_b)
    if dt <= 3600 and len(fi["bg_b"]) >= 12 and len(fj["bg_b"]) >= 12:
        if not (pct_conflict and pct_gap >= 0.5 and not shared) and not (fi["nums_b"] and fj["nums_b"] and not (fi["nums_b"] & fj["nums_b"])):
            inter_b, jacc_b, cont_b = _overlap(fi["bg_b"], fj["bg_b"])
            if cross_src:
                if (jacc_b >= 0.78 and inter_b >= 15) or (cont_b >= 0.90 and jacc_b >= 0.42 and inter_b >= 18):
                    return _ok("S5_body", max(jacc_b, cont_b * 0.9))
                if dt <= 600 and inter_b >= 22 and ((jacc_b >= 0.55 and cont_b >= 0.78) or (dt <= 180 and cont_b >= 0.85 and jacc_b >= 0.35)):
                    return _ok("S5_body_near", max(jacc_b, cont_b * 0.85))
            elif dt <= 60 and jacc_b >= 0.96 and inter_b >= 15 and sh and sh in lo:
                return _ok("S5_body_dup", jacc_b)
    return None, 0.0

def pick_representative(members: Sequence[dict]) -> dict:
    return min(members, key=lambda m: (
        int(m.get("source_ts") or 0) or 10**12, -int(bool((m.get("title") or "").strip())),
        -int(bool((m.get("url") or "").strip())), -LEVEL_RANK.get(str(m.get("source_level") or "").strip().upper(), 0),
        -len(m.get("content") or ""), str(m.get("uid") or ""),
    ))

def _consensus_usability(members: Sequence[dict], rep: dict) -> str:
    votes: dict[str, tuple[int, int]] = {}
    for m in members:
        if (u := str(m.get("usability") or "U0").strip().upper()) != "U0":
            cnt, best = votes.get(u, (0, 0))
            votes[u] = (cnt + 1, max(best, LEVEL_RANK.get(str(m.get("source_level") or "").strip().upper(), 0)))
    return max(votes.items(), key=lambda kv: (kv[1][0], kv[1][1], _USABILITY_TIE_ORDER.get(kv[0], 0)))[0] if votes else str(rep.get("usability") or "U0").strip().upper()

def cluster_rows(rows: Sequence[dict]) -> list[list[dict]]:
    if not rows:
        return []
    by_gid: dict[Any, list[dict]] = collections.OrderedDict()
    for r in rows:
        by_gid.setdefault(("g", r["group_id"]) if r.get("group_id") else ("u", r["uid"]), []).append(r)
    seeds = sorted(({"members": ms, "rep": pick_representative(ms)} for ms in by_gid.values()), key=lambda c: _ts_uid(c["rep"]))
    merged, by_ch, by_bg, by_b4, by_code, by_min = (
        [], collections.defaultdict(list), collections.defaultdict(list),
        collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list),
    )
    for sc in seeds:
        mem_srcs = {str(m.get("source") or "").strip().lower() for m in sc["members"] if m.get("source")}
        feat = _extract_features(sc["rep"], mem_srcs)
        cands: set[int] = set(by_ch.get(feat["ch"], ())) if feat["ch"] else set()
        hot_bg, bg_hits = [], 0
        for bg in feat["bg_h"]:
            if lst := by_bg.get(bg):
                if len(lst) <= 45:
                    cands.update(lst[-25:])
                    bg_hits += 1
                else:
                    hot_bg.append((len(lst), lst))
        if bg_hits < 2 and hot_bg:
            hot_bg.sort(key=lambda x: x[0])
            for _, lst in hot_bg[:2]:
                cands.update(lst[-25:])
        hot_b4, b4_hits = [], 0
        for g4 in feat["b4"]:
            if lst := by_b4.get(g4):
                if len(lst) <= 25:
                    cands.update(lst[-15:])
                    b4_hits += 1
                else:
                    hot_b4.append((len(lst), lst))
        if b4_hits == 0 and hot_b4:
            hot_b4.sort(key=lambda x: x[0])
            for _, lst in hot_b4[:2]:
                cands.update(lst[-15:])
        for c in feat["codes"]:
            cands.update(by_code.get(c, ())[-30:])
        if feat["ts"]:
            mb = feat["ts"] // 60
            for k in (mb - 1, mb, mb + 1):
                cands.update(by_min.get(k, ())[-25:])
        best_cid, best_score = max(
            ((cid, s) for cid in cands if (m := _match_pair(feat, merged[cid]["rep_feat"]))[0] is not None and (s := m[1]) > 0.0),
            key=lambda x: (x[1], -x[0]),
            default=(None, 0.0),
        )
        if best_cid is not None:
            merged[best_cid]["members"].extend(sc["members"])
            rep_f = merged[best_cid]["rep_feat"]
            for c in feat["codes"] - rep_f["codes"]:
                rep_f["codes"].add(c)
                by_code[c].append(best_cid)
            rep_f["sources"].update(feat["sources"])
        else:
            cid = len(merged)
            merged.append({"rep_feat": feat, "members": list(sc["members"])})
            if feat["ch"]:
                by_ch[feat["ch"]].append(cid)
            for idx_map, keys in ((by_bg, feat["bg_h"]), (by_b4, feat["b4"]), (by_code, feat["codes"])):
                for k in keys:
                    idx_map[k].append(cid)
            if feat["ts"]:
                by_min[feat["ts"] // 60].append(cid)
    return [c["members"] for c in merged]

def merge_cluster(members: Sequence[dict]) -> dict:
    rep, ordered = dict(pick_representative(members)), sorted(members, key=_ts_uid)
    if not (rep.get("title") or "").strip() and (t_row := next((m for m in ordered if (m.get("title") or "").strip()), None)):
        rep["title_show"] = clean_title_show(t_row["title"].strip(), t_row.get("content"))
    if not (rep.get("url") or "").strip() and (u := next(((m.get("url") or "").strip() for m in ordered if (m.get("url") or "").strip()), "")):
        rep["url"] = u
    longest = max(ordered, key=lambda m: len((m.get("content") or "").strip()))
    rep_c, long_c = (rep.get("content") or "").strip(), (longest.get("content") or "").strip()
    if long_c:
        if not rep_c:
            rep["content"] = longest["content"]
        elif len(long_c) > len(rep_c) * 1.5:
            bg_rep = _bigrams(canonical_text(clean_body_lead(rep.get("title"), rep.get("content"), limit=220)))
            bg_long = _bigrams(canonical_text(clean_body_lead(longest.get("title"), longest.get("content"), limit=220)))
            if not bg_rep or (bg_long and len(bg_rep & bg_long) / len(bg_rep) >= 0.85):
                rep["content"] = longest["content"]
    code_list, name_list, seen = [], [], set()
    for m in [rep, *(x for x in ordered if x["uid"] != rep["uid"])]:
        mcodes = m["_codes_all"] if m.get("_codes_all") is not None else (m.get("codes") or [])
        mnames = m["_names_all"] if m.get("_names_all") is not None else (m.get("names") or [])
        for idx, c in enumerate(mcodes):
            if c and c not in seen:
                seen.add(c)
                code_list.append(c)
                name_list.append((mnames[idx] if idx < len(mnames) else c) or c)
    sources_list = sorted({str(m.get("source") or "").strip() for m in members if m.get("source")})
    best_lvl = max((str(m.get("source_level") or "").strip().upper() for m in members), key=lambda lv: LEVEL_RANK.get(lv, 0), default="")
    group_n = max(len(members), int(rep.get("group_n") or 1))
    rep.update(
        codes=code_list[:2], names=name_list[:2], codes_more=max(0, len(code_list) - 2),
        _codes_all=code_list, _names_all=name_list, mine=any(bool(m.get("mine")) for m in members),
        source_level=best_lvl if LEVEL_RANK.get(best_lvl, 0) > 0 else "",
        usability=_consensus_usability(members, rep), group_n=group_n,
        group_sources=max(len(sources_list), int(rep.get("group_sources") or 1)),
        merged_count=max(0, group_n - 1), sources_list=sources_list,
        cluster_uids=[str(m.get("uid") or "") for m in ordered if m.get("uid")],
    )
    return rep

def find_cluster_members(target_uid: str, day_rows: Sequence[dict]) -> list[dict]:
    for members in cluster_rows(day_rows):
        if any(str(m.get("uid") or "") == target_uid for m in members):
            return sorted(members, key=_ts_uid)
    return []
