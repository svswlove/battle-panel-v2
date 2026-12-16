# -*- coding: utf-8 -*-
"""review 纸面关键数、指数跷跷板、证据卡与资金主体三层变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text, _parse_float, _signed_cls, _colorize_signed_span = (
    _T._plain_text, _T._parse_float, _T._signed_cls, _T._colorize_signed_span,
)


def _transform_key_metrics(html):
    def _repl(m):
        segs = [s.strip() for s in re.split(r"[｜|]", _plain_text(m.group(1))) if s.strip()]
        if len(segs) < 4 or not any("AMV" in s for s in segs) or not any(("两市" in s or "总仓上限" in s) for s in segs):
            return m.group(0)
        b = {k: [] for k in ("amv", "struct", "mood", "mkt", "gate", "other")}
        for s in segs:
            if s.startswith(("AMV", "MA10")):
                b["amv"].append(s)
            elif any(k in s for k in ("结构", "state", "多头", "板块")):
                b["struct"].append(s)
            elif any(k in s for k in ("涨停", "跌停", "连板", "首板", "回封", "炸板", "stage")):
                b["mood"].append(s)
            elif any(k in s for k in ("两市", "全A", "上涨", "中位数")):
                b["mkt"].append(s)
            elif any(k in s for k in ("总仓上限", "闸门", "实盘", "纸面实际")):
                b["gate"].append(s)
            else:
                b["other"].append(s)

        cards = []
        if b["amv"]:
            amv_s = " ｜ ".join(b["amv"])
            if mv := re.search(r"AMV\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", amv_s):
                chg_first, *rest_p = [x.strip() for x in mv.group(2).strip().split("，")]
                tail = amv_s[mv.end():].strip(" ｜|，,")
                if re.search(r"[%％]|pp", chg_first):
                    val_h = f'{_html_mod.escape(mv.group(1))} <span class="rv-kpi-tag">{_colorize_signed_span(chg_first)}</span>'
                    sub_p = ([x for x in ("，".join(p for p in rest_p if p), tail) if x])
                else:
                    val_h, sub_p = _html_mod.escape(mv.group(1)), [x for x in (mv.group(2).strip(), tail) if x]
                sub_h = _colorize_signed_span(" · ".join(sub_p))
            else:
                val_h, sub_h = _colorize_signed_span(b["amv"][0]), _colorize_signed_span(" · ".join(b["amv"][1:]))
            cards.append(("AMV 活跃市值", val_h, sub_h, ""))

        if b["struct"]:
            st_join = " · ".join(b["struct"])
            st_tone = ""
            if mst := re.search(r"(?:结构|state)\s*[=＝]?\s*(多|空)\s*[（(]([^）)]+)[）)]", st_join):
                is_bull = mst.group(1) == "多"
                st_tone = "bull" if is_bull else "bear"
                val_h = f'<span class="{"rvp-up" if is_bull else "rvp-dn"}">{_html_mod.escape(mst.group(1))}</span> <span class="rv-kpi-tag" style="color:var(--ink-3)">{_html_mod.escape(mst.group(2).strip())}</span>'
                sub_h = _colorize_signed_span(" · ".join(x for x in b["struct"] if not re.match(r"^(?:结构|state)\b", x)))
            else:
                val_h, sub_h = _colorize_signed_span(b["struct"][0]), _colorize_signed_span(" · ".join(b["struct"][1:]))
            cards.append(("AMV 结构 · 广度", val_h, sub_h, st_tone))

        if b["mood"]:
            md_s = " ／ ".join(b["mood"])
            m_dual = re.search(r"涨停\s*(\d+)\s*[（(]([^）)]+)[）)]\s*[／/]\s*(\d+)\s*[（(]([^）)]+)[）)]", md_s)
            m_zt, m_dt = re.search(r"涨停\s*(\d+)", md_s), re.search(r"跌停\s*(\d+)", md_s)
            dt_tag = f' <span class="rv-kpi-grp"><span class="rv-kpi-tag" style="color:var(--ink-3)">· 跌停 <span class="rvp-dn">{m_dt.group(1)}</span></span></span>' if m_dt else ""
            if m_dual:
                val_h = f'<span class="rv-kpi-grp">涨停 <span class="rvp-up">{m_dual.group(1)}</span><span class="rv-kpi-tag" style="color:var(--ink-3)">/ 池 <span class="rvp-up">{m_dual.group(3)}</span></span></span>{dt_tag}'
                rest_a = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", md_s[m_dual.end():].strip(" ／/·")).strip(" ／/·")
                sub_h = _colorize_signed_span(" · ".join([f"{m_dual.group(2).strip()} / {m_dual.group(4).strip()}"] + ([rest_a] if rest_a else [])))
            elif m_zt:
                val_h = f'<span class="rv-kpi-grp">涨停 <span class="rvp-up">{m_zt.group(1)}</span></span>{dt_tag}'
                rest_a = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", re.sub(r"^涨停\s*\d+\s*[／/·]*", "", md_s)).strip(" ／/·")
                sub_h = _colorize_signed_span(rest_a) if rest_a else ""
            else:
                val_h, sub_h = _colorize_signed_span(b["mood"][0]), _colorize_signed_span(" · ".join(b["mood"][1:]))
            cards.append(("涨停 · 情绪", val_h, sub_h, ""))

        if b["mkt"]:
            mkt_s = " · ".join(b["mkt"])
            if m_amt := re.search(r"两市\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", mkt_s):
                inner = m_amt.group(2)
                m_pct = re.search(r"([+＋\-−－–]\d+(?:\.\d+)?[%％])", inner)
                tag = _colorize_signed_span(m_pct.group(1) if m_pct else inner.split("／")[0])
                val_h = f'{_html_mod.escape(m_amt.group(1))} <span class="rv-kpi-tag">{tag}</span>'
                sub_h = _colorize_signed_span(" · ".join([inner] + [x for x in b["mkt"] if not x.startswith("两市")]))
            else:
                val_h, sub_h = _colorize_signed_span(b["mkt"][0]), _colorize_signed_span(" · ".join(b["mkt"][1:]))
            cards.append(("两市成交 · 涨跌", val_h, sub_h, ""))

        if b["gate"]:
            g_s = " · ".join(b["gate"])
            if m_cap := re.search(r"总仓上限\s*(\d+(?:\.\d+)?%)\s*[（(]([^）)]+)[）)]", g_s):
                val_h = f'{_html_mod.escape(m_cap.group(1))} <span class="rv-kpi-tag" style="color:var(--ink-3)">{_html_mod.escape(m_cap.group(2).strip())}</span>'
                tail = g_s[m_cap.end():].strip(" ，,·")
                sub_h = _colorize_signed_span(tail) if tail else "—"
            else:
                val_h, sub_h = _colorize_signed_span(g_s), ""
            cards.append(("仓位闸门 · 实盘", val_h, sub_h, ""))

        if b["other"]:
            f_o, r_o = b["other"][0], list(b["other"][1:])
            if len(f_o) > 28 and ("／" in f_o or "/" in f_o):
                p_o = [x.strip() for x in re.split(r"[／/]", f_o) if x.strip()]
                f_o, r_o = p_o[0], p_o[1:] + r_o
            cards.append(("指数 · 补充", _colorize_signed_span(f_o), _colorize_signed_span(" · ".join(r_o)), ""))

        if len(cards) < 3:
            return m.group(0)
        items_h = "".join(
            f'<div class="rv-kpi-item"{f" data-tone=\"{tone}\"" if tone else ""}><div class="rv-kpi-k">{_html_mod.escape(k)}</div><div class="rv-kpi-v">{v}</div>{f"<div class=\"rv-kpi-s\">{sub}</div>" if sub else ""}</div>'
            for k, v, sub, tone in cards
        )
        return f'<div class="rv-kpi-bar" data-n="{len(cards)}" aria-label="关键数总览">{items_h}</div>'

    return re.sub(r"<p>\s*<strong>\s*关键数\s*</strong>\s*[：:]([\s\S]*?)</p>", _repl, html, count=1)


def _transform_index_seesaw(html):
    time_hdr_re = re.compile(r"^\d{1,2}:\d{2}")

    def _repl(m):
        block = m.group(0)
        hm, bm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block), re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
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
                "low_flag": f"低 {lt}" if (lt and lt != "—") else "",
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
            pct_cls = "u" if r["pct"] > 0 else ("d" if r["pct"] < 0 else "z")
            flag_h = f'<span class="rv-ss-flag">{_html_mod.escape(r["low_flag"])}</span>' if r["low_flag"] else ""
            px_h = f'{_html_mod.escape(r["prev"])}<i>→</i>{_html_mod.escape(r["close"])}' if (has_prev and r["prev"] and r["prev"] != "—") else _html_mod.escape(r["close"])
            amp_h = f'<i style="width:{max(8, int(round(r["amp"] / max_amp * 54)))}px"></i>{_html_mod.escape(r["amp_txt"])}' if r["amp"] is not None else _html_mod.escape(r["amp_txt"])
            row_html.append(
                f'<div class="rv-ss-row"><div class="rv-ss-nm"><b>{_html_mod.escape(r["name"])}{flag_h}</b><small>{px_h}</small></div>'
                f'<div class="rv-ss-track"><div class="rv-ss-bar {"p" if r["pct"] > 0 else "n"}" style="width:{bar_w:.1f}%"></div></div>'
                f'<div class="rv-ss-pct {pct_cls}">{_html_mod.escape(r["pct_txt"])}</div><div class="rv-ss-amp">{amp_h}</div></div>'
            )
        return (f'<div class="rv-seesaw" aria-label="指数涨跌对比">'
                f'<div class="rv-ss-hd"><span>{"指数 · 昨收 → 今收" if has_prev else "指数 · 收盘"}</span><span>全天涨跌（零轴居中）</span><span>涨跌幅</span><span>日内振幅</span></div>'
                f'{"".join(row_html)}<details class="rv-fold-tbl"><summary>展开原始开 / 低 / 收点位表（{len(rows)} 指数）</summary>{block}</details></div>')

    return re.sub(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>', _repl, html)


def _transform_evidence_lists(html):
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
            lb = mm.group(1).strip()
            has_tag = has_tag or lb.startswith("板块标签")
            rcls = " is-tags" if lb.startswith("板块标签") else (" is-act" if lb.startswith("动作") else "")
            rows.append(f'<div class="rvp-ev-row{rcls}"><span class="rvp-ev-lb">{_html_mod.escape(lb)}</span><div class="rvp-ev-v">{mm.group(2).strip()}</div></div>')
        return f'<div class="rvp-ev-card">{"".join(rows)}</div>' if has_tag else m.group(0)
    return re.sub(r"<ul>([\s\S]*?)</ul>", _repl, html)


def _extract_four_tiers_bar(text):
    specs = (("超大单", r"超大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"), ("大单", r"(?<!超)大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
             ("中单", r"中单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"), ("小单", r"小单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"))
    vals = []
    for nm, pat in specs:
        m = re.search(pat, text)
        v = _parse_float(m.group(1)) if m else None
        if v is None:
            return ""
        vals.append((nm, v, m.group(1)))
    vmax = max([abs(v) for _, v, _ in vals] + [1.0])
    items = [
        f'<div class="rvp-tier-it"><div class="rvp-tier-top"><span>{nm}</span><b class="{"rvp-up" if v > 0 else ("rvp-dn" if v < 0 else "")}">{_html_mod.escape(raw_s)} 亿</b></div>'
        f'<div class="rvp-tier-tr"><div class="rvp-tier-bar {"p" if v > 0 else "n"}" style="width:{max(4.0, min(49.0, abs(v) / vmax * 48.0)):.1f}%"></div></div></div>'
        for nm, v, raw_s in vals
    ]
    return f'<div class="rvp-tiers" aria-label="四档资金净流向">{"".join(items)}</div>'


def _transform_fund_layers(html):
    anchors = (("01", "t-etf", ("宽基 ETF", "宽基ETF", "ETF 份额", "宽基指数基金", "宽基基金")),
               ("02", "t-margin", ("两融",)), ("03", "t-flow", ("散户", "主力", "四档")))

    def _repl(m):
        h3, raw_lis = m.group(1), re.findall(r"<li>([\s\S]*?)</li>", m.group(2))
        if len(raw_lis) < 3:
            return m.group(0)
        lis = [re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", x.strip()) for x in raw_lis]
        layers, actions = [], []
        act_re = re.compile(r"^\s*(?:<strong>)?(做|不做|验)(?:</strong>)?\s*[：:]\s*([\s\S]*)$")
        for li in lis:
            if m_act := act_re.match(li):
                actions.append((m_act.group(1), m_act.group(2).strip()))
                continue
            pt = _plain_text(li)
            if hit := next(((no, tc) for no, tc, kws in anchors if any(pt.startswith(k) for k in kws)), None):
                mh = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li)
                layers.append({"no": hit[0], "cls": hit[1], "title": _plain_text(mh.group(1)) if mh else pt.split("：")[0],
                               "lead": mh.group(2).strip() if mh else li, "subs": []})
            elif layers:
                layers[-1]["subs"].append(li)
            else:
                return m.group(0)
        if len(layers) < 2:
            return m.group(0)

        cards = []
        for lay in layers:
            lead_html, subs = lay["lead"], list(lay["subs"])
            if not any("读法" in _plain_text(s)[:6] for s in subs) and (m_in := re.search(r"([。；;])\s*(?:<strong>)?读法(?:</strong>)?\s*[：:]\s*([\s\S]+)$", lead_html)):
                subs.append("<strong>读法</strong>：" + m_in.group(2).strip())
                lead_html = lead_html[:m_in.start() + 1].strip()
            lp, sum_h = _plain_text(lead_html), ""
            if lay["cls"] == "t-etf" and (ms := re.search(r"(净申购|净赎回|净申赎)?\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?\s*亿份)", lp)):
                val, vnum = ms.group(2).strip(), _parse_float(ms.group(2).strip())
                dir_lb = "净赎回" if (vnum is not None and vnum < 0) else ("净申购" if (vnum is not None and vnum > 0) else (ms.group(1) or "净申赎"))
                sum_h = f'{dir_lb} <b class="{_signed_cls(vnum)}">{_html_mod.escape(val)}</b>'
            elif lay["cls"] == "t-margin":
                m_bal, m_chg = re.search(r"融资余额\s*([\d,]+(?:\.\d+)?\s*亿[^、，,]*)", lp), re.search(r"日变\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp)
                sum_h = " · ".join(([_html_mod.escape(m_bal.group(1).strip())] if m_bal else []) + ([f'日变 <b class="{_signed_cls(_parse_float(m_chg.group(1)))}">{_html_mod.escape(m_chg.group(1))}</b>'] if m_chg else []))
            elif lay["cls"] == "t-flow":
                m_mn, m_rt = re.search(r"主力净\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp), re.search(r"(散户|小单)(?:净|接刀)\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lp)
                sum_h = " · ".join(([f'主力 <b class="{_signed_cls(_parse_float(m_mn.group(1)))}">{_html_mod.escape(m_mn.group(1))}</b>'] if m_mn else []) + ([f'{m_rt.group(1)} <b class="{_signed_cls(_parse_float(m_rt.group(2)))}">{_html_mod.escape(m_rt.group(2))}</b>'] if m_rt else []))
            tiers_h = _extract_four_tiers_bar(lp) if lay["cls"] == "t-flow" else ""
            rows_h = [f'<div class="rvp-fund-row"><span class="rvp-fund-lb">概况</span><div class="rvp-fund-v">{lead_html}</div></div>']
            for sub in subs:
                if mlb := re.match(r"^\s*(?:<strong>)?([^<：:]{2,14})(?:</strong>)?\s*[：:]\s*([\s\S]*)$", sub):
                    lb = _plain_text(mlb.group(1))
                    rcls = " is-read" if ("读法" in lb or "结论" in lb) else ""
                    rows_h.append(f'<div class="rvp-fund-row{rcls}"><span class="rvp-fund-lb">{_html_mod.escape(lb)}</span><div class="rvp-fund-v">{mlb.group(2).strip()}</div></div>')
                else:
                    rows_h.append(f'<div class="rvp-fund-row is-read"><span class="rvp-fund-lb">读法</span><div class="rvp-fund-v">{sub}</div></div>')
            cards.append(f'<article class="rvp-fund-card {lay["cls"]}"><div class="rvp-fund-hd"><span class="rvp-fund-no">{lay["no"]}</span><b>{_html_mod.escape(lay["title"])}</b>{f"<span class=\"rvp-fund-sum\">{sum_h}</span>" if sum_h else ""}</div>{tiers_h}<div class="rvp-fund-rows">{"".join(rows_h)}</div></article>')
        act_h = ""
        if actions:
            cmap = {"做": "t-do", "不做": "t-no", "验": "t-check"}
            ac = "".join(
                f'<div class="rvp-act-card {cmap.get(lb, "t-do")}"><div class="rvp-act-hd"><span>{_html_mod.escape(lb)}</span></div><div class="rvp-act-bd">{bd}</div></div>'
                for lb, bd in actions
            )
            act_h = f'<div class="rvp-act-strip" aria-label="操作纪律">{ac}</div>'
        return f'{h3}<div class="rvp-fund-wrap">{"".join(cards)}</div>{act_h}'

    return re.sub(r"((?:<h3>[\s\S]*?资金主体[\s\S]*?</h3>|<p>\s*<strong>[^<]*资金主体[^<]*</strong>[\s\S]*?</p>)\s*)<ul>([\s\S]*?)</ul>", _repl, html)
