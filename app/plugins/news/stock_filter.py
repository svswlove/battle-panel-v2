# -*- coding: utf-8 -*-
"""news 插件个股 K 线快讯强清洗纯函数模块（零 DB/网络/跨插件导入）。

面向单只个股 `/api/p/news/list?code=...` 与 K 线 💡 灯泡：
  · 统一 NFKC + 去空格股票简称归一，修复全角/空格简称（如「万 科Ａ」「京东方Ａ」）漏匹配；
  · 中文实体边界校验，挡掉子串误撞（如「深圳华强北」「深圳市怡海能达」「中国核电工程有限公司」）；
  · 剔除板块拉升/涨跌停播报、大盘午评收评/连板分析/资金监控、综合要闻汇总、公募 ETF 软文、
    财联社付费导流专栏、上市券商对外研报、别家公司公告、被动客户陪衬与正文顺带提及，
    仅保留与目标个股直接相关的重要实质性信息。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

_BROKERAGE_EXTRA = frozenset({
    "中信建投", "中金公司", "申万宏源", "国泰海通", "中国银河", "东方财富",
    "国泰君安", "海通证券", "湘财股份", "锦龙股份", "国盛金控", "华鑫股份",
    "国投资本", "中油资本", "哈投股份",
})

_RIGHT_COMPOUND_BAD = re.compile(
    r"^(?:北(?:$|[\s，。！？、商电区路街门站口片])|广场|大厦|电子城|商业城|工程有限公司|工程公司|建工)"
)
_LEFT_COMPOUND_BAD = re.compile(r"(?:市|省|县|区|公司|集团|有限)[\u4e00-\u9fa5]{1,3}$")
_LEFT_BAD_PREFIX_CHAR = frozenset("怡鑫瑞恒宏泰盛华锦嘉裕荣昌顺兴隆茂康")
_LEFT_VERB_ALLOW = re.compile(
    r"(?:接入|携手|联合|搭载|覆盖|旗下|参股|控股|投资|增资|收购|并购|配套|供应|服务|交付"
    r"|合作|签约|看好|调研|买入|卖出|减持|增持|持有|持股|围绕|包括|涉及|对标|来自|赋能"
    r"|助力|驱动|引领|打造|纳入|调入|调出|剔除|加入)$"
)

_PAID_COL_RE = re.compile(
    r"玩转ETF|盘中宝|风口研报|一图看懂|东财图解|电报解读|机构龙虎榜解读|财联社早知道"
    r"|公告全知道|点金互动易|九点特供|金牌纪要库|掘金行业龙头|大佬持仓跟踪|风口专家会议|研选[·•.]"
    r"|财联社早报|午间公告一览|会员专享|直播预告|VIP|付费|研报掘金|今日投资舆情热点"
    r"|新闻精选|早间要闻|晚间要闻|全球要闻|隔夜要闻|盘前必读|盘前要闻|新闻联播|避雷针|大事提醒|精华摘要|头版头条"
    r"|这家公司|这家企业|另有一家公司|【机构调研】这家",
    re.I,
)

_MARKET_RECAP_RE = re.compile(
    r"^(?:午评|收评|早评|盘前|竞价看龙头|早间看盘|午间看盘|尾盘速递)"
    r"|连板股分析|涨停分析|涨跌停股分析|主力资金监控|主力今日尾盘|南向资金|北向资金|融资买入|获资金净流入"
    r"|龙虎榜数据|龙虎榜营业部|净买逾|净卖逾|净买入超|净卖出超"
    r"|(?:港股|A股|美股|亚太股市|欧股)(?:开盘|午盘|午评|收盘|早盘|尾盘|午后)"
    r"|^(?:香港)?(?:恒生指数|恒生科技指数|沪指|深成指|创业板指|科创50|上证指数|三大指数|北证50|深证成指)"
    r"|A股公司回购增持|家A股上市公司|重要指数样本|概念股获\d+家以上机构|涨跌停股|公募基金前\d+个月",
    re.I,
)

_ETF_PROMO_RE = re.compile(
    r"ETF|LOF|联接[AC]|主动ETF|十大重仓股|基金重仓|标的指数|跟踪指数|申购达|连续吸金",
    re.I,
)

_OPINION_OR_RATING_RE = re.compile(
    r"目标价|评级上调|评级下调|上调至|下调至|维持买入|维持增持|维持中性|维持持有|维持评级"
    r"|给予.?买入|给予.?增持|首次覆盖|启动覆盖|跑赢大盘|高调唱多|抄底赚了|生意模式|ESG评级"
    r"|首席分析师|出任.*首席|座谈会|亮相.*高交会|测试标准成焦点|格局重塑|悼念"
)

_SECTOR_MOVE_RE = re.compile(
    r"(?:板块|概念|产业链|方向|赛道|题材|权重股|科技股|汽车股|芯片股|存储芯片股|银行股|消费股"
    r"|算力硬件股|光通信股|半导体股|软件股|电池股|医药股|机器人股|算力股|AI股|红利股)"
    r"[^，。！？：:]{0,16}(?:拉升|走强|走高|走弱|走低|回升|回落|反弹|活跃|爆发|大涨|大跌"
    r"|高开|低开|下挫|重挫|跳水|分化|异动|调整|回暖|涨停|跌停|集体|全线|局部|延续强势"
    r"|持续走高|持续走强|持续走弱|表现活跃|震荡|上涨|下跌)"
    r"|^(?:港股|A股)?(?:半导体|芯片|光刻机|算力|存储芯片|端侧AI|人形机器人|固态电池|锂电池"
    r"|光伏|军工|医药|白酒|消费|券商|银行|地产|化工|民爆|PCB|CPO|华为|AI)"
    r"[^，。！？：:]{0,10}(?:拉升|走强|走高|走弱|走低|回升|回落|反弹|活跃|爆发|大涨|大跌"
    r"|高开|低开|下挫|重挫|跳水|震荡|集体|延续强势|持续走高|持续走强|持续走弱)"
)

_PRICE_MOVE_RE = re.compile(
    r"(?:涨停|跌停|连板|封板|炸板|开板|触及涨停|触及跌停|一字涨停|一字跌停|直线涨停|直线跌停"
    r"|直线拉升|直线跳水|拉升封板|涨停潮|跌停潮"
    r"|涨超\d|跌超\d|涨逾\d|跌逾\d|大涨\d|大跌\d|上涨\d|下跌\d|涨幅扩大|跌幅扩大|延续跌势|延续涨势"
    r"|翻红|翻绿|高开\d|低开\d|飙升|暴涨|暴跌|齐涨|齐跌|领涨|领跌"
    r"|刷新年内新高|创历史新高|创年内新高|创半年新高|创阶段新高|创新低|创\d+个月新低"
    r"|总市值跌破|市值居|市值超越|反超|成交额超|成交额达|成交额突破|主力资金净流入|主力资金净流出|换手率超|量比)"
)

_EVENT_RESCUE_RE = re.compile(
    r"退市|停牌|复牌|异动|异常波动|提示风险|风险提示|公告|回应|澄清|辟谣|否认|报案|不实信息"
    r"|立案|调查|处罚|罚单|警示函|监管函|问询函|造假|违约|逾期|展期|持有人会议|诉讼|仲裁|上诉|侵权"
    r"|重整|停业|停产|事故|被查|留置"
    r"|重组|并购|收购|增资|入股|参投|参设|出资|购买|出售|回购|增持|减持|举牌|定增|募资|发债|发行.*债"
    r"|股权转让|转让|实控人|控制权|捐赠|托管|整合|过户|注销|分拆|终止"
    r"|业绩|营收|净利|财报|季报|年报|半年报|预增|预亏|销量|订单|合同|中标|签约|签署|合作|供货"
    r"|导入|搭载|量产|投产|扩产|出货|开工|商运|吊装|预研|建设项目|获批|获准|注册批复|注册证|牌照|临床"
    r"|赴港上市|上市进展|持股比例|纳入|调入|调出|剔除|超额配售|总股本|产能利用率|批量下线|需求.*强劲"
)

_BROKER_SELF_CORP_RE = re.compile(
    r"公告|收购|并购|资产重组|重大重组|战略重组|合并|增持|减持|回购|注销|过户|分红|派现"
    r"|业绩|营收|净利|定增|配股|公司债|短期公司债|次级债|批复|立案|处罚|警示函|监管函|罚款|诉讼"
    r"|实控人|控制权|股权|停牌|复牌|赴港上市|增资|分拆|总股本|变更.*用途|新增股份"
)

_HEAD_SUBJ_RE = re.compile(r"^(?:\d+天\d+板|\d+连板)?([\u4e00-\u9fa5A-Za-z0-9*·]{2,12})[：:]")
_NON_COMP_PREFIX = frozenset({
    "独家", "快讯", "重磅", "热点", "公告", "提示", "突发", "消息", "最新", "关注", "焦点", "直击",
    "财联社", "东财", "证券时报", "上证报", "中证报", "科创板日报",
    "香港交易所", "港交所", "上交所", "深交所", "北交所",
    "证监会", "央行", "发改委", "工信部", "商务部", "财政部", "国务院",
})
_NON_COMP_SUFFIXES = ("日报", "时报", "证券", "网", "评", "报", "部", "委", "局", "会", "院", "所")
_PASSIVE_REF_PREFIX = r"(?:客户包括|客户覆盖|终端客户|深度配套|配套|对标|供货给|供应给)[^，。！？；]{0,20}"
_BODY_DIRECT_VERB_RE = re.compile(
    r"(?:公告|发布|披露|回应|澄清|参与|投资控股|签订|签署|中标|回购|增持|减持|收购|并购|重组"
    r"|出货|量产|投产|获批|立案|停牌|退市|表示|拟|已|机构调研)"
)
_BODY_NON_SUBJ_TITLE_RE = re.compile(
    r"首富|巴菲特|华尔街|车展|预售|独家供应|走向工程验证|长时储能需求|头部企业订单"
)


def _norm_text(s: str | None) -> str:
    return unicodedata.normalize("NFKC", s or "")


def normalize_stock_name(name: str | None) -> str:
    return re.sub(r"\s+", "", _norm_text(name)).strip()


def name_variants(name: str | None) -> tuple[str, ...]:
    raw_nfkc = _norm_text(name).strip()
    compact = normalize_stock_name(name)
    out: list[str] = []
    for cand in (raw_nfkc, compact):
        if cand and cand not in out:
            out.append(cand)
    return tuple(out)


def is_etf_or_fund(code6: str, name: str = "") -> bool:
    nm = normalize_stock_name(name).upper()
    if nm and ("ETF" in nm or "LOF" in nm):
        return True
    return str(code6 or "").startswith(("51", "56", "58", "15", "16"))


def is_brokerage(name: str) -> bool:
    nm = normalize_stock_name(name)
    return bool(nm) and (nm.endswith("证券") or nm in _BROKERAGE_EXTRA)


def has_entity_mention(text: str | None, code6: str, name: str = "") -> bool:
    if not text:
        return False
    nt = _norm_text(text)
    if code6 and re.search(r"(?<!\d)" + re.escape(code6) + r"(?!\d)", nt):
        return True
    for nm in name_variants(name):
        for m in re.finditer(re.escape(nm), nt):
            pre = nt[max(0, m.start() - 8):m.start()]
            post = nt[m.end():m.end() + 8]
            if post and _RIGHT_COMPOUND_BAD.match(post):
                continue
            if pre and _LEFT_COMPOUND_BAD.search(pre):
                continue
            if len(nm) <= 3 and pre and pre[-1] in _LEFT_BAD_PREFIX_CHAR and not _LEFT_VERB_ALLOW.search(pre):
                continue
            return True
    return False


def is_stock_relevant_important(
    row: dict[str, Any], code6: str, name: str, title_show: str, body_lead: str
) -> tuple[bool, str]:
    nm = normalize_stock_name(name)
    u = str(row.get("usability") or "U0").strip().upper()
    if row.get("is_noise") or u == "U5":
        return False, "noise_u5"

    nttl = _norm_text(title_show)
    nbody = _norm_text(row.get("content") or "")
    in_title = has_entity_mention(nttl, code6, name)
    in_body = has_entity_mention(nbody, code6, name)
    if not in_title and not in_body:
        return False, "no_entity"

    if _PAID_COL_RE.search(nttl) or _PAID_COL_RE.search(nbody[:120]):
        return False, "paid_digest"
    if _MARKET_RECAP_RE.search(nttl):
        return False, "market_recap"
    if not is_etf_or_fund(code6, name) and _ETF_PROMO_RE.search(nttl):
        return False, "etf_promo"
    if _OPINION_OR_RATING_RE.search(nttl):
        return False, "opinion_rating"

    m_head = _HEAD_SUBJ_RE.match(nttl)
    head_subj = normalize_stock_name(m_head.group(1)) if m_head else ""
    is_self_head = bool(head_subj and nm and (nm == head_subj or nm in head_subj))
    is_other_comp_head = bool(
        head_subj
        and not is_self_head
        and head_subj not in _NON_COMP_PREFIX
        and not head_subj.endswith(_NON_COMP_SUFFIXES)
    )
    if is_other_comp_head:
        return False, "other_company_head"

    if is_brokerage(name) and not _BROKER_SELF_CORP_RE.search(nttl):
        return False, "broker_research"

    if in_title and nm and not is_self_head and re.search(_PASSIVE_REF_PREFIX + re.escape(nm), nttl):
        return False, "passive_customer_ref"

    if not is_self_head and _SECTOR_MOVE_RE.search(nttl):
        return False, "sector_move"
    if _PRICE_MOVE_RE.search(nttl) and not _EVENT_RESCUE_RE.search(nttl):
        return False, "price_limit_move"
    if u == "U3" and not _EVENT_RESCUE_RE.search(nttl):
        return False, "u3_quote"

    if not in_title:
        if u in ("U3", "U4"):
            return False, "body_u3_u4"
        if _BODY_NON_SUBJ_TITLE_RE.search(nttl):
            return False, "body_non_subject_title"
        lead = _norm_text(body_lead)
        if not has_entity_mention(lead[:45], code6, name):
            return False, "body_not_lead_subject"
        if _SECTOR_MOVE_RE.search(lead) or _PRICE_MOVE_RE.search(lead):
            return False, "body_sector_move"
        total_codes = len(row.get("_codes_all") or ()) or (
            len(row.get("codes") or ()) + int(row.get("codes_more") or 0)
        )
        if total_codes >= 3:
            return False, "body_multi_enum"
        for cand in name_variants(name):
            if (pos := lead.find(cand)) >= 0:
                win = lead[max(0, pos - 12):pos + len(cand) + 12]
                if win.count("、") >= 2 or ("、" in win and "等" in win[len(cand):]):
                    return False, "body_multi_enum"
                break
        if not (_EVENT_RESCUE_RE.search(f"{nttl} {lead}") and _BODY_DIRECT_VERB_RE.search(lead)):
            return False, "body_non_important"
    else:
        if not (is_self_head or _EVENT_RESCUE_RE.search(nttl)):
            return False, "title_non_important"

    return True, "kept"


def is_stock_important_marker(row: dict[str, Any], title_show: str) -> bool:
    grade = str(row.get("grade") or "").strip().upper()
    if grade in ("S", "A") or int(row.get("importance") or 0) >= 3:
        return True
    if str(row.get("usability") or "U0").strip().upper() in ("U1", "U2"):
        return True
    return bool(_EVENT_RESCUE_RE.search(_norm_text(title_show)))


_CLAUSE_SPLIT_RE = re.compile(r"[，,。；;！!?？]+")
_CLAUSE_ROLE_RE = re.compile(
    r"(?P<limit>涨停|跌停|封板|炸板|连板|\d+天\d+板|触及涨停|触及跌停|一字板|一字涨停|一字跌停)"
    r"|(?P<strong>涨超|跌超|涨逾|跌逾|大涨|大跌|领涨|领跌|直线拉升|直线跳水|飙升|暴涨|暴跌|刷新年内新高|创历史新高|创年内新高|创半年新高|创阶段新高)"
    r"|(?P<follow>跟涨|跟跌|跟随|伴随|小幅上涨|小幅下跌|小涨|小跌)"
)
_ROLE_RANK = {"limit": 0, "strong": 1, "neutral": 2, "follow": 3}


def _entity_spans(text: str, code6: str, name: str) -> list[tuple[int, int]]:
    if not text:
        return []
    spans: list[tuple[int, int]] = []
    if code6:
        for m in re.finditer(r"(?<!\d)" + re.escape(code6) + r"(?!\d)", text):
            spans.append((m.start(), m.end()))
    for nm in name_variants(name):
        for m in re.finditer(re.escape(nm), text):
            pre = text[max(0, m.start() - 8):m.start()]
            post = text[m.end():m.end() + 8]
            if post and _RIGHT_COMPOUND_BAD.match(post):
                continue
            if pre and _LEFT_COMPOUND_BAD.search(pre):
                continue
            if len(nm) <= 3 and pre and pre[-1] in _LEFT_BAD_PREFIX_CHAR and not _LEFT_VERB_ALLOW.search(pre):
                continue
            spans.append((m.start(), m.end()))
    spans.sort()
    return spans


def rank_codes_for_text(
    codes: list[str],
    name_lookup: dict[str, str],
    title_text: str,
    content_text: str,
    tc: str = "",
) -> list[str]:
    """按「目标股 > 标题提及 > 涨停/封板 > 大涨/领涨 > 普通 > 跟涨/跟跌 > 首次出现位置」排序关联标的。"""
    if len(codes) <= 1:
        return list(codes)
    nttl = _norm_text(title_text)
    nbody = _norm_text(content_text)
    clauses: list[tuple[int, int, str]] = []
    pos = 0
    for m in _CLAUSE_SPLIT_RE.finditer(nbody):
        if m.start() > pos:
            clauses.append((pos, m.start(), nbody[pos:m.start()]))
        pos = m.end()
    if pos < len(nbody):
        clauses.append((pos, len(nbody), nbody[pos:]))

    def _role_for_pos(s_idx: int, e_idx: int) -> int:
        for cs, ce, cl in clauses:
            if cs <= s_idx < ce:
                rel_e = max(0, min(len(cl), e_idx - cs))
                rm = _CLAUSE_ROLE_RE.search(cl, rel_e)
                if rm is not None and rm.lastgroup:
                    return _ROLE_RANK[rm.lastgroup]
                return _ROLE_RANK["neutral"]
        return _ROLE_RANK["neutral"]

    scored: list[tuple[tuple[int, int, int, int, int], str]] = []
    for orig_i, c in enumerate(codes):
        nm = (name_lookup.get(c) or "").strip()
        is_tc = 0 if (tc and c == tc) else 1
        t_spans = _entity_spans(nttl, c, nm)
        in_title = 0 if t_spans else 1
        t_pos = t_spans[0][0] if t_spans else 10**9
        b_spans = _entity_spans(nbody, c, nm)
        if b_spans:
            best_role = min(_role_for_pos(s, e) for s, e in b_spans)
            b_pos = b_spans[0][0]
        else:
            best_role = _ROLE_RANK["neutral"]
            b_pos = 10**9
        scored.append(((is_tc, in_title, best_role, t_pos if in_title == 0 else b_pos, orig_i), c))
    scored.sort(key=lambda item: item[0])
    return [c for _, c in scored]
