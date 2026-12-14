# -*- coding: utf-8 -*-
"""review 纸面关键数、指数跷跷板、证据卡与资金主体三层变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text = _T._plain_text
_parse_float = _T._parse_float
_signed_cls = _T._signed_cls
_colorize_signed_span = _T._colorize_signed_span


def _transform_key_metrics(html):
    pat = re.compile(r"<p>\s*<strong>\s*关键数\s*</strong>\s*[：:]([\s\S]*?)</p>")

    def _repl(m):
        raw = _plain_text(m.group(1))
        segs = [s.strip() for s in re.split(r"[｜|]", raw) if s.strip()]
        if len(segs) < 4 or not any("AMV" in s for s in segs) or not any(("两市" in s or "总仓上限" in s) for s in segs):
            return m.group(0)

        buckets = {"amv": [], "struct": [], "mood": [], "mkt": [], "gate": [], "other": []}
        for s in segs:
            if s.startswith(("AMV", "MA10")):
                buckets["amv"].append(s)
            elif any(k in s for k in ("结构", "state", "多头", "板块")):
                buckets["struct"].append(s)
            elif any(k in s for k in ("涨停", "跌停", "连板", "首板", "回封", "炸板", "stage")):
                buckets["mood"].append(s)
            elif any(k in s for k in ("两市", "全A", "上涨", "中位数")):
                buckets["mkt"].append(s)
            elif any(k in s for k in ("总仓上限", "闸门", "实盘", "纸面实际")):
                buckets["gate"].append(s)
            else:
                buckets["other"].append(s)

        cards = []
        if buckets["amv"]:
            amv_s = " ｜ ".join(buckets["amv"])
            mv = re.search(r"AMV\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", amv_s)
            if mv:
                chg_txt = mv.group(2).strip()
                chg_first, *rest_p = [x.strip() for x in chg_txt.split("，")]
                tail = amv_s[mv.end():].strip(" ｜|，,")
                sub_parts = []
                if re.search(r"[%％]|pp", chg_first):
                    val_html = _html_mod.escape(mv.group(1)) + ' <span class="rv-kpi-tag">' + _colorize_signed_span(chg_first) + "</span>"
                    if any(rest_p):
                        sub_parts.append("，".join(p for p in rest_p if p))
                else:
                    val_html = _html_mod.escape(mv.group(1))
                    sub_parts.append(chg_txt)
                if tail:
                    sub_parts.append(tail)
                sub_html = _colorize_signed_span(" · ".join(sub_parts))
            else:
                val_html, sub_html = _colorize_signed_span(buckets["amv"][0]), _colorize_signed_span(" · ".join(buckets["amv"][1:]))
            cards.append(("AMV 活跃市值", val_html, sub_html, ""))

        if buckets["struct"]:
            st_join = " · ".join(buckets["struct"])
            mst = re.search(r"(?:结构|state)\s*[=＝]?\s*(多|空)\s*[（(]([^）)]+)[）)]", st_join)
            st_tone = ""
            if mst:
                st_cls = "rvp-up" if mst.group(1) == "多" else "rvp-dn"
                st_tone = "bull" if mst.group(1) == "多" else "bear"
                val_html = '<span class="%s">%s</span> <span class="rv-kpi-tag" style="color:var(--ink-3)">%s</span>' % (
                    st_cls, _html_mod.escape(mst.group(1)), _html_mod.escape(mst.group(2).strip()))
                sub_html = _colorize_signed_span(" · ".join(x for x in buckets["struct"] if not re.match(r"^(?:结构|state)\b", x)))
            else:
                val_html, sub_html = _colorize_signed_span(buckets["struct"][0]), _colorize_signed_span(" · ".join(buckets["struct"][1:]))
            cards.append(("AMV 结构 · 广度", val_html, sub_html, st_tone))

        if buckets["mood"]:
            md_s = " ／ ".join(buckets["mood"])
            m_dual = re.search(r"涨停\s*(\d+)\s*[（(]([^）)]+)[）)]\s*[／/]\s*(\d+)\s*[（(]([^）)]+)[）)]", md_s)
            m_zt, m_dt = re.search(r"涨停\s*(\d+)", md_s), re.search(r"跌停\s*(\d+)", md_s)
            if m_dual:
                val_html = '<span class="rv-kpi-grp">涨停 <span class="rvp-up">%s</span><span class="rv-kpi-tag" style="color:var(--ink-3)">/ 池 <span class="rvp-up">%s</span></span></span>' % (m_dual.group(1), m_dual.group(3))
                if m_dt:
                    val_html += ' <span class="rv-kpi-grp"><span class="rv-kpi-tag" style="color:var(--ink-3)">· 跌停 <span class="rvp-dn">%s</span></span></span>' % m_dt.group(1)
                rest_after = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", md_s[m_dual.end():].strip(" ／/·")).strip(" ／/·")
                sub_parts = ["%s / %s" % (m_dual.group(2).strip(), m_dual.group(4).strip())] + ([rest_after] if rest_after else [])
                sub_html = _colorize_signed_span(" · ".join(sub_parts))
            elif m_zt:
                val_html = '<span class="rv-kpi-grp">涨停 <span class="rvp-up">%s</span></span>' % m_zt.group(1)
                if m_dt:
                    val_html += ' <span class="rv-kpi-grp"><span class="rv-kpi-tag" style="color:var(--ink-3)">· 跌停 <span class="rvp-dn">%s</span></span></span>' % m_dt.group(1)
                rest_after = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", re.sub(r"^涨停\s*\d+\s*[／/·]*", "", md_s)).strip(" ／/·")
                sub_html = _colorize_signed_span(rest_after) if rest_after else ""
            else:
                val_html, sub_html = _colorize_signed_span(buckets["mood"][0]), _colorize_signed_span(" · ".join(buckets["mood"][1:]))
            cards.append(("涨停 · 情绪", val_html, sub_html, ""))

        if buckets["mkt"]:
            mkt_s = " · ".join(buckets["mkt"])
            m_amt = re.search(r"两市\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", mkt_s)
            if m_amt:
                inner = m_amt.group(2)
                m_pct = re.search(r"([+＋\-−－–]\d+(?:\.\d+)?[%％])", inner)
                tag = _colorize_signed_span(m_pct.group(1)) if m_pct else _colorize_signed_span(inner.split("／")[0])
                val_html = _html_mod.escape(m_amt.group(1)) + ' <span class="rv-kpi-tag">' + tag + "</span>"
                sub_html = _colorize_signed_span(" · ".join([inner] + [x for x in buckets["mkt"] if not x.startswith("两市")]))
            else:
                val_html, sub_html = _colorize_signed_span(buckets["mkt"][0]), _colorize_signed_span(" · ".join(buckets["mkt"][1:]))
            cards.append(("两市成交 · 涨跌", val_html, sub_html, ""))

        if buckets["gate"]:
            g_s = " · ".join(buckets["gate"])
            m_cap = re.search(r"总仓上限\s*(\d+(?:\.\d+)?%)\s*[（(]([^）)]+)[）)]", g_s)
            if m_cap:
                val_html = _html_mod.escape(m_cap.group(1)) + ' <span class="rv-kpi-tag" style="color:var(--ink-3)">' + _html_mod.escape(m_cap.group(2).strip()) + "</span>"
                tail = g_s[m_cap.end():].strip(" ，,·")
                sub_html = _colorize_signed_span(tail) if tail else "—"
            else:
                val_html, sub_html = _colorize_signed_span(g_s), ""
            cards.append(("仓位闸门 · 实盘", val_html, sub_html, ""))

        if buckets["other"]:
            first_o, rest_o = buckets["other"][0], list(buckets["other"][1:])
            if len(first_o) > 28 and ("／" in first_o or "/" in first_o):
                parts_o = [x.strip() for x in re.split(r"[／/]", first_o) if x.strip()]
                head_o, rest_o = parts_o[0], parts_o[1:] + rest_o
            else:
                head_o = first_o
            cards.append(("指数 · 补充", _colorize_signed_span(head_o), _colorize_signed_span(" · ".join(rest_o)), ""))

        if len(cards) < 3:
            return m.group(0)
        items_html = "".join(
            '<div class="rv-kpi-item"%s><div class="rv-kpi-k">%s</div><div class="rv-kpi-v">%s</div>%s</div>'
            % ((' data-tone="%s"' % tone) if tone else "", _html_mod.escape(k), v,
               ('<div class="rv-kpi-s">%s</div>' % sub if sub else ""))
            for k, v, sub, tone in cards
        )
        return '<div class="rv-kpi-bar" data-n="%d" aria-label="关键数总览">%s</div>' % (len(cards), items_html)

    return pat.sub(_repl, html, count=1)


def _transform_index_seesaw(html):
    pat = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')
    time_hdr_re = re.compile(r"^\d{1,2}:\d{2}")

    def _repl(m):
        block = m.group(0)
        hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block)
        bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
        if not hm or not bm:
            return block
        ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
        if len(ths) < 4 or ths[0] != "指数" or sum(1 for h in ths if time_hdr_re.match(h)) >= 3:
            return block
        pct_i = next((i for i, h in enumerate(ths) if "涨跌" in h), None)
        close_is = [i for i, h in enumerate(ths) if "收盘" in h or "昨收" in h]
        amp_i = next((i for i, h in enumerate(ths) if "振幅" in h), None)
        low_i = next((i for i, h in enumerate(ths) if "最低" in h), None)
        if pct_i is None or not close_is:
            return block
        close_i, prev_i = close_is[-1], (close_is[0] if len(close_is) >= 2 else None)

        rows = []
        for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", bm.group(1)):
            tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
            if len(tds) != len(ths):
                return block
            name, pct_val = _plain_text(tds[0]), _parse_float(_plain_text(tds[pct_i]))
            if not name or pct_val is None:
                return block
            amp_txt = _plain_text(tds[amp_i]) if amp_i is not None else "—"
            lt = _plain_text(tds[low_i]) if (low_i is not None and "<strong>" in tds[low_i]) else ""
            rows.append({
                "name": name, "prev": _plain_text(tds[prev_i]) if prev_i is not None else "",
                "close": _plain_text(tds[close_i]), "pct": pct_val, "pct_txt": _plain_text(tds[pct_i]),
                "amp_txt": amp_txt or "—", "amp": _parse_float(amp_txt) if amp_i is not None else None,
                "low_flag": ("低 " + lt) if (lt and lt != "—") else "",
            })
        if not (3 <= len(rows) <= 12):
            return block

        rows.sort(key=lambda r: r["pct"])
        max_pct = max([abs(r["pct"]) for r in rows] + [0.5])
        max_amp = max([r["amp"] for r in rows if r["amp"] is not None] + [1.0])
        has_prev = any(r["prev"] and r["prev"] != "—" for r in rows)
        row_html = []
        for r in rows:
            bar_w = max(2.0, min(49.0, abs(r["pct"]) / max_pct * 48.0))
            bar_cls = "p" if r["pct"] > 0 else "n"
            pct_cls = "u" if r["pct"] > 0 else ("d" if r["pct"] < 0 else "z")
            flag_html = ('<span class="rv-ss-flag">%s</span>' % _html_mod.escape(r["low_flag"])) if r["low_flag"] else ""
            price_html = ('%s<i>→</i>%s' % (_html_mod.escape(r["prev"]), _html_mod.escape(r["close"]))
                          if (has_prev and r["prev"] and r["prev"] != "—") else _html_mod.escape(r["close"]))
            amp_html = ('<i style="width:%dpx"></i>%s' % (max(8, int(round(r["amp"] / max_amp * 54))), _html_mod.escape(r["amp_txt"]))
                        if r["amp"] is not None else _html_mod.escape(r["amp_txt"]))
            row_html.append(
                '<div class="rv-ss-row"><div class="rv-ss-nm"><b>%s%s</b><small>%s</small></div>'
                '<div class="rv-ss-track"><div class="rv-ss-bar %s" style="width:%.1f%%"></div></div>'
                '<div class="rv-ss-pct %s">%s</div><div class="rv-ss-amp">%s</div></div>'
                % (_html_mod.escape(r["name"]), flag_html, price_html, bar_cls, bar_w,
                   pct_cls, _html_mod.escape(r["pct_txt"]), amp_html)
            )
        left_hd = "指数 · 昨收 → 今收" if has_prev else "指数 · 收盘"
        return (
            '<div class="rv-seesaw" aria-label="指数涨跌对比">'
            '<div class="rv-ss-hd"><span>%s</span><span>全天涨跌（零轴居中）</span><span>涨跌幅</span><span>日内振幅</span></div>'
            '%s<details class="rv-fold-tbl"><summary>展开原始开 / 低 / 收点位表（%d 指数）</summary>%s</details></div>'
            % (left_hd, "".join(row_html), len(rows), block)
        )

    return pat.sub(_repl, html)


def _transform_evidence_lists(html):
    ul_re = re.compile(r"<ul>([\s\S]*?)</ul>")

    def _repl(m):
        inner = m.group(1)
        if "<ul>" in inner or "<ol>" in inner:
            return m.group(0)
        lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
        if not (2 <= len(lis) <= 4):
            return m.group(0)
        rows, has_tag = [], False
        for li in lis:
            mm = re.match(r"^\s*(?:<p>)?\s*<strong>([^<]{2,14})</strong>\s*[：:]\s*([\s\S]*?)(?:</p>)?\s*$", li)
            if not mm:
                return m.group(0)
            lb, val_html = mm.group(1).strip(), mm.group(2).strip()
            has_tag = has_tag or lb.startswith("板块标签")
            row_cls = " is-tags" if lb.startswith("板块标签") else (" is-act" if lb.startswith("动作") else "")
            rows.append('<div class="rvp-ev-row%s"><span class="rvp-ev-lb">%s</span><div class="rvp-ev-v">%s</div></div>'
                        % (row_cls, _html_mod.escape(lb), val_html))
        return ('<div class="rvp-ev-card">%s</div>' % "".join(rows)) if has_tag else m.group(0)

    return ul_re.sub(_repl, html)


def _extract_four_tiers_bar(text):
    specs = (
        ("超大单", r"超大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("大单", r"(?<!超)大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("中单", r"中单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("小单", r"小单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
    )
    vals = []
    for nm, pat in specs:
        m = re.search(pat, text)
        v = _parse_float(m.group(1)) if m else None
        if v is None:
            return ""
        vals.append((nm, v, m.group(1)))
    vmax = max([abs(v) for _, v, _ in vals] + [1.0])
    items = []
    for nm, v, raw_s in vals:
        cls = "rvp-up" if v > 0 else ("rvp-dn" if v < 0 else "")
        bcls = "p" if v > 0 else "n"
        bw = max(4.0, min(49.0, abs(v) / vmax * 48.0))
        items.append(
            '<div class="rvp-tier-it"><div class="rvp-tier-top"><span>%s</span><b class="%s">%s 亿</b></div>'
            '<div class="rvp-tier-tr"><div class="rvp-tier-bar %s" style="width:%.1f%%"></div></div></div>'
            % (nm, cls, _html_mod.escape(raw_s), bcls, bw)
        )
    return '<div class="rvp-tiers" aria-label="四档资金净流向">%s</div>' % "".join(items)


def _transform_fund_layers(html):
    sec_re = re.compile(
        r"((?:<h3>[\s\S]*?资金主体[\s\S]*?</h3>|<p>\s*<strong>[^<]*资金主体[^<]*</strong>[\s\S]*?</p>)\s*)"
        r"<ul>([\s\S]*?)</ul>"
    )
    anchors = (("01", "t-etf", ("宽基 ETF", "宽基ETF", "ETF 份额", "宽基指数基金", "宽基基金")),
               ("02", "t-margin", ("两融",)), ("03", "t-flow", ("散户", "主力", "四档")))

    def _repl(m):
        h3, ul_inner = m.group(1), m.group(2)
        raw_lis = re.findall(r"<li>([\s\S]*?)</li>", ul_inner)
        if len(raw_lis) < 3:
            return m.group(0)
        lis = [re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", x.strip()) for x in raw_lis]
        layers, actions = [], []
        act_re = re.compile(r"^\s*(?:<strong>)?(做|不做|验)(?:</strong>)?\s*[：:]\s*([\s\S]*)$")
        for li in lis:
            pt = _plain_text(li)
            m_act = act_re.match(li)
            if m_act:
                actions.append((m_act.group(1), m_act.group(2).strip()))
                continue
            hit = next(((no, tc) for no, tc, kws in anchors if any(pt.startswith(k) for k in kws)), None)
            if hit:
                mh = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li)
                title = _plain_text(mh.group(1)) if mh else pt.split("：")[0]
                layers.append({"no": hit[0], "cls": hit[1], "title": title,
                               "lead": mh.group(2).strip() if mh else li, "subs": []})
            elif layers:
                layers[-1]["subs"].append(li)
            else:
                return m.group(0)
        if len(layers) < 2:
            return m.group(0)

        cards = []
        for lay in layers:
            lead_html = lay["lead"]
            subs = list(lay["subs"])
            # 若 lead 内嵌「。读法：...」，自动切分为独立蓝色读法行
            if not any("读法" in _plain_text(s)[:6] for s in subs):
                m_inread = re.search(r"([。；;])\s*(?:<strong>)?读法(?:</strong>)?\s*[：:]\s*([\s\S]+)$", lead_html)
                if m_inread:
                    subs.append("<strong>读法</strong>：" + m_inread.group(2).strip())
                    lead_html = lead_html[:m_inread.start() + 1].strip()
            lp = _plain_text(lead_html)
            sum_html = ""
            if lay["cls"] == "t-etf":
                ms = re.search(r"(净申购|净赎回|净申赎)?\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?\s*亿份)", lp)
                if ms:
                    val, vnum = ms.group(2).strip(), _parse_float(ms.group(2).strip())
                    dir_lb = "净赎回" if (vnum is not None and vnum < 0) else ("净申购" if (vnum is not None and vnum > 0) else (ms.group(1) or "净申赎"))
                    sum_html = '%s <b class="%s">%s</b>' % (dir_lb, _signed_cls(vnum), _html_mod.escape(val))
            elif lay["cls"] == "t-margin":
                m_bal = re.search(r"融资余额\s*([\d,]+(?:\.\d+)?\s*亿[^、，,]*)", lp)
                m_chg = re.search(r"日变\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp)
                bits = ([_html_mod.escape(m_bal.group(1).strip())] if m_bal else []) + (
                    ['日变 <b class="%s">%s</b>' % (_signed_cls(_parse_float(m_chg.group(1))), _html_mod.escape(m_chg.group(1)))] if m_chg else [])
                sum_html = " · ".join(bits)
            elif lay["cls"] == "t-flow":
                m_main = re.search(r"主力净\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp)
                m_ret = re.search(r"(散户|小单)(?:净|接刀)\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp)
                bits = (['主力 <b class="%s">%s</b>' % (_signed_cls(_parse_float(m_main.group(1))), _html_mod.escape(m_main.group(1)))] if m_main else []) + (
                    ['%s <b class="%s">%s</b>' % (m_ret.group(1), _signed_cls(_parse_float(m_ret.group(2))), _html_mod.escape(m_ret.group(2)))] if m_ret else [])
                sum_html = " · ".join(bits)

            tiers_html = _extract_four_tiers_bar(lp) if lay["cls"] == "t-flow" else ""
            rows_html = ['<div class="rvp-fund-row"><span class="rvp-fund-lb">概况</span><div class="rvp-fund-v">%s</div></div>' % lead_html]
            for sub in subs:
                mlb = re.match(r"^\s*(?:<strong>)?([^<：:]{2,14})(?:</strong>)?\s*[：:]\s*([\s\S]*)$", sub)
                if mlb:
                    lb = _plain_text(mlb.group(1))
                    rcls = " is-read" if ("读法" in lb or "结论" in lb) else ""
                    rows_html.append('<div class="rvp-fund-row%s"><span class="rvp-fund-lb">%s</span><div class="rvp-fund-v">%s</div></div>'
                                     % (rcls, _html_mod.escape(lb), mlb.group(2).strip()))
                else:
                    rows_html.append('<div class="rvp-fund-row is-read"><span class="rvp-fund-lb">读法</span><div class="rvp-fund-v">%s</div></div>' % sub)

            cards.append(
                '<article class="rvp-fund-card %s"><div class="rvp-fund-hd"><span class="rvp-fund-no">%s</span>'
                '<b>%s</b>%s</div>%s<div class="rvp-fund-rows">%s</div></article>'
                % (lay["cls"], lay["no"], _html_mod.escape(lay["title"]),
                   ('<span class="rvp-fund-sum">%s</span>' % sum_html) if sum_html else "",
                   tiers_html, "".join(rows_html))
            )
        act_html = ""
        if actions:
            cls_map = {"做": "t-do", "不做": "t-no", "验": "t-check"}
            act_cards = "".join(
                '<div class="rvp-act-card %s"><div class="rvp-act-hd"><span>%s</span></div><div class="rvp-act-bd">%s</div></div>'
                % (cls_map.get(lb, "t-do"), _html_mod.escape(lb), bd)
                for lb, bd in actions
            )
            act_html = '<div class="rvp-act-strip" aria-label="操作纪律">%s</div>' % act_cards
        return h3 + '<div class="rvp-fund-wrap">%s</div>%s' % ("".join(cards), act_html)

    return sec_re.sub(_repl, html)
