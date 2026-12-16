# -*- coding: utf-8 -*-
"""review 纸面首屏英雄区、三问台账、消息面驱动与盯盘/自查卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text = _T._plain_text

_NUM_RE = re.compile(r"(?<![\d.,%％])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％]|pp|亿份|亿))?)")
_UNWRAP_P = lambda s: re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", s.strip())


def _colorize_html_numbers(frag):
    if not frag:
        return frag
    out, skip = [], 0
    for pt in re.split(r"(<[^>]+>)", frag):
        if pt.startswith("<"):
            if re.match(r"<span[^>]*\b(?:pct|rvp-up|rvp-dn)\b", pt):
                skip += 1
            elif pt.startswith("</span") and skip > 0:
                skip -= 1
            out.append(pt)
        elif skip == 0:
            out.append(_NUM_RE.sub(
                lambda m: (f'<span class="{"rvp-up" if m.group(1) in ("+", "\uff0b") else "rvp-dn"}">{m.group(1)}{m.group(2)}</span>')
                if (m.group(2)[-1] in "%％p亿份" or "." in m.group(2)) else m.group(0), pt,
            ))
        else:
            out.append(pt)
    return "".join(out)


def _hang_card_html(line):
    m = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*[：:]?\s*([\s\S]*)$", line)
    if m:
        return f'<div class="rvp-hang-card"><span class="rvp-hang-id">{_html_mod.escape(m.group(1))}</span>{_colorize_html_numbers(m.group(2).strip())}</div>'
    return f'<div class="rvp-hang-card">{_colorize_html_numbers(line)}</div>'


def _parse_ledger_blocks(inner):
    tokens = re.findall(r"<(p|ul|ol)\b[^>]*>([\s\S]*?)</\1>", inner)
    blocks, i, n = [], 0, len(tokens)
    while i < n:
        tag, content = tokens[i]
        if tag == "p":
            if i + 1 < n and tokens[i + 1][0] in ("ul", "ol"):
                blocks.append((content.strip(), [_UNWRAP_P(x) for x in re.findall(r"<li>([\s\S]*?)</li>", tokens[i + 1][1])]))
                i += 2
                continue
            blocks.append((content.strip(), [ln.strip() for ln in content.split("\n") if ln.strip()]))
        i += 1
    return blocks


def _transform_q3_ledger(html):
    def _repl(m):
        inner = m.group(1)
        if not any(k in inner for k in ("昨日核销", "今天真正学到的", "今日新挂")):
            return m.group(0)
        blocks = _parse_ledger_blocks(inner)
        if not blocks:
            return m.group(0)
        groups = []
        for raw_p, items in blocks:
            if not items:
                continue
            first = items[0] if raw_p != items[0] and len(items) > 1 and "\n" in raw_p else raw_p.split("\n")[0].strip()
            head_plain = _plain_text(first)
            sub_items = items if ("\n" not in raw_p and items != [raw_p]) else items[1:]

            if head_plain.startswith("今日新挂"):
                m_h = re.match(r"^(<strong>[^<]+</strong>)\s*[：:]\s*([\s\S]+)$", raw_p.strip())
                if m_h:
                    parts = [x.strip() for x in re.split(r"[；;](?=\s*<strong>H\d)", m_h.group(2).strip()) if x.strip()]
                    if parts and any(re.match(r"^<strong>H\d{6,8}-\d+</strong>", pt) for pt in parts):
                        groups.append(f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{_html_mod.escape(_plain_text(m_h.group(1)))}</div><div class="rvp-hang-grid">{"".join(_hang_card_html(pt) for pt in parts)}</div></div>')
                        continue
                if sub_items:
                    cards = "".join(_hang_card_html(re.sub(r"^[-*•]\s+", "", ln)) for ln in sub_items)
                    groups.append(f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{_html_mod.escape(head_plain)}</div><div class="rvp-hang-grid">{cards}</div></div>')
                    continue

            if head_plain.startswith("昨日核销") and sub_items:
                m_sub = re.match(r"^昨日核销\s*[（(]([^）)]+)[）)]", head_plain)
                hd = "昨日核销" + (f" <small>{_html_mod.escape(m_sub.group(1))}</small>" if m_sub else "")
                cards = []
                for ln in sub_items:
                    ml = re.match(r"^<strong>([\s\S]*?)</strong>\s*([\s\S]*)$", re.sub(r"^[-*•]\s+", "", ln))
                    lead_raw, body_raw = (ml.group(1).strip(), ml.group(2).strip()) if ml else (re.sub(r"^[-*•]\s+", "", ln), "")
                    cls = "is-hit" if "✅" in lead_raw else ("is-miss" if "❌" in lead_raw else "is-void")
                    pill = ('<span class="rvp-pill rvp-pill-green">命中</span>' if "✅" in lead_raw else
                            '<span class="rvp-pill rvp-pill-red">未命中</span>' if "❌" in lead_raw else
                            '<span class="rvp-pill rvp-pill-gray">作废</span>' if ("⚪" in lead_raw or "作废" in lead_raw) else "")
                    ls = re.sub(r"\s*→\s*(?:✅|❌|⚪)\s*", " · ", lead_raw).strip(" 。")
                    ls = re.sub(r"\s*·\s*(?:未命中|命中|作废)\s*$", "", ls)
                    ls = re.sub(r"\s*·\s*(?:未命中|命中|作废)[，,、\s]*", " · ", ls)
                    ls = re.sub(r"\s*·\s*[（(]([^）)]+)[）)]\s*$", r" · \1", ls)
                    bhtml = f'<div class="rvp-ver-body">{_colorize_html_numbers(body_raw)}</div>' if body_raw else ""
                    cards.append(f'<div class="rvp-ver-card {cls}"><div class="rvp-ver-top">{pill}<span>{ls}</span></div>{bhtml}</div>')
                groups.append(f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{hd}</div><div class="rvp-ver-list">{"".join(cards)}</div></div>')
                continue

            if "学到的" in head_plain:
                if sub_items:
                    m_sub = re.search(r"[（(]([^）)]+)[）)]", head_plain)
                    hd = _html_mod.escape(re.sub(r"[（(][^）)]+[）)]", "", head_plain).strip()) + (f" <small>{_html_mod.escape(m_sub.group(1))}</small>" if m_sub else "")
                    cards = []
                    for idx, ln in enumerate(sub_items, 1):
                        ml = re.match(r"^<strong>((?:(?!</strong>).)*?)</strong>\s*([\s\S]*)$", re.sub(r"^\d+\.\s+", "", ln))
                        th, bh = (ml.group(1).strip(), ml.group(2).strip()) if ml else (re.sub(r"^\d+\.\s+", "", ln), "")
                        cards.append(f'<div class="rvp-learn-card"><div class="rvp-learn-no">{idx:02d}</div><div><div class="rvp-learn-t">{th}</div>{f"<div class=\"rvp-learn-b\">{_colorize_html_numbers(bh)}</div>" if bh else ""}</div></div>')
                    groups.append(f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{hd}</div><div class="rvp-learn-list">{"".join(cards)}</div></div>')
                    continue
                if m_one := re.match(r"^\s*<strong>([^<]*学到的[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", raw_p.strip()):
                    groups.append(f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{_html_mod.escape(_plain_text(m_one.group(1)))}</div><div class="rvp-learn-list"><div class="rvp-learn-card"><div class="rvp-learn-no">01</div><div class="rvp-learn-b">{m_one.group(2).strip()}</div></div></div></div>')
                    continue
            groups.append(f'<div class="rvp-ver-body">{raw_p}</div>')
        return f'<div class="rvp-ledger" aria-label="三问假设核销与复盘总结">{"".join(groups)}</div>' if groups else m.group(0)
    return re.sub(r'<div class="(?:quote|meta)">([\s\S]*?)</div>', _repl, html)


def _news_verdict_pill(verify_text):
    t = _plain_text(verify_text)
    has_neg = any(k in t for k in ("没有认账", "没认账", "未认账", "不认账", "未获份额认账", "无资金响应", "没有响应", "被无视"))
    if has_neg and any(k in t for k in ("强烈认账", "局部认账", "全面认账")):
        return '<span class="rvp-pill rvp-pill-gold">局部认账 · 分化</span>'
    if has_neg:
        return '<span class="rvp-pill rvp-pill-gold">利好兑现 · 未认账</span>' if "利好兑现" in t else '<span class="rvp-pill rvp-pill-gray">未认账</span>'
    if "全面认账" in t and any(k in t for k in ("抢跑", "提前")):
        return '<span class="rvp-pill rvp-pill-red">全面认账 · 抢跑</span>'
    if any(k in t for k in ("利好彻底兑现", "利好兑现", "反抽兑现")):
        return '<span class="rvp-pill rvp-pill-gold">利好兑现</span>'
    if "只走了前半段" in t or "钱没来" in t or "利空出尽" in t:
        return '<span class="rvp-pill rvp-pill-gold">价涨钱走 · 利空出尽</span>' if "钱没来" in t else '<span class="rvp-pill rvp-pill-gold">利空出尽</span>'
    if "提前定价" in t or "提前布局" in t:
        return '<span class="rvp-pill rvp-pill-green">提前定价</span>'
    if any(k in t for k in ("弱认账", "微幅认账", "小幅认账")):
        return '<span class="rvp-pill rvp-pill-gold">局部/弱认账</span>'
    if "方向上是一致的" in t or "方向一致" in t:
        return '<span class="rvp-pill rvp-pill-gold">方向一致 · 待验</span>'
    return '<span class="rvp-pill rvp-pill-red">资金认账</span>' if "认账" in t else ""


def _split_numbered_post_cards(body_html):
    items = [c.strip().rstrip("；;") for c in re.split(r"(?=[①②③④⑤⑥])", body_html) if c.strip() and c.strip()[0] in "①②③④⑤⑥"]
    if len(items) < 2:
        return ""
    cards = []
    for it in items:
        m = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:→]?\s*([\s\S]*)$", it[1:].strip())
        if m:
            cards.append(f'<div class="rvp-post-card"><div class="rvp-post-k">{it[0]} {_html_mod.escape(_plain_text(m.group(1)).rstrip("：:"))}</div><div class="rvp-post-v">{_colorize_html_numbers(m.group(2).strip())}</div></div>')
        else:
            cards.append(f'<div class="rvp-post-card"><div class="rvp-post-v">{_colorize_html_numbers(it)}</div></div>')
    return f'<div class="rvp-post-hd">盘后与外盘增量（影响明日开盘）</div><div class="rvp-post-grid">{"".join(cards)}</div>'


def _transform_news_section(html):
    def _sec_repl(sm):
        sec = sm.group(0)
        drv_re = re.compile(r"(<p>\s*<strong>[^<]*核心驱动[^<]*</strong>[^<]*</p>\s*)<(ul|ol)>([\s\S]*?)</\2>")

        def _build_news_list(hd, inner):
            lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
            if not lis:
                return None
            cards, post_html, card_idx = [], "", 0
            for li in lis:
                body = _UNWRAP_P(li)
                m_post = re.match(r"^\s*<strong>([^<]*(?:盘后|影响明日开盘)[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", body)
                if m_post and "①" in m_post.group(2) and "②" in m_post.group(2) and (grid := _split_numbered_post_cards(m_post.group(2))):
                    post_html += grid
                    continue
                card_idx += 1
                m_ver = re.search(r"→\s*(资金验证|份额验证)\s*[：:]\s*([\s\S]+)$", body)
                ver_lb, verify_html = (m_ver.group(1), m_ver.group(2).strip()) if m_ver else ("资金验证", "")
                before = body[:m_ver.start()].strip() if m_ver else body
                chain_lb, chain_html, event_html = "传导链", "", before
                if m_ch := re.search(r"→\s*(传导链|受益链|受损链|影响链)\s*[：:]\s*([\s\S]+)$", before):
                    chain_lb, chain_html, event_html = m_ch.group(1), m_ch.group(2).strip(), before[:m_ch.start()].strip()
                elif m_nl := re.search(r"\n\s*→\s*([\s\S]+)$", before):
                    chain_lb, chain_html, event_html = "拆解", m_nl.group(1).strip(), before[:m_nl.start()].strip()
                elif m_ch2 := re.search(r"(</strong>)\s*→\s*([\s\S]+)$", before):
                    chain_html, event_html = m_ch2.group(2).strip(), before[:m_ch2.end(1)].strip()
                if m_ev := re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]+)$", event_html):
                    ev_title, ev_detail = m_ev.group(1).strip(), m_ev.group(2).strip()
                else:
                    m_p = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*$", event_html)
                    ev_title, ev_detail = (m_p.group(1).strip() if m_p else event_html.strip()), ""
                tracks = []
                if ev_detail:
                    tracks.append(f'<div class="rvp-news-tr"><span class="rvp-news-lb">明细</span><div class="rvp-news-v">{ev_detail}</div></div>')
                if chain_html:
                    tracks.append(f'<div class="rvp-news-tr"><span class="rvp-news-lb">{_html_mod.escape(chain_lb)}</span><div class="rvp-news-v">{re.sub(r"\n\s*→\s*", "<br>→ ", chain_html)}</div></div>')
                if verify_html:
                    tracks.append(f'<div class="rvp-news-tr is-verify"><span class="rvp-news-lb">{_html_mod.escape(ver_lb)}</span><div class="rvp-news-v">{_colorize_html_numbers(verify_html)}</div></div>')
                thtml = f'<div class="rvp-news-tracks">{"".join(tracks)}</div>' if tracks else ""
                cards.append(f'<article class="rvp-news-card"><div class="rvp-news-top"><span class="rvp-news-no">{card_idx:02d}</span><div class="rvp-news-title">{ev_title}</div>{_news_verdict_pill(verify_html or chain_html)}</div>{thtml}</article>')
            if not cards and not post_html:
                return None
            return hd + (f'<div class="rvp-news-list">{"".join(cards)}</div>' if cards else "") + post_html

        sec = drv_re.sub(lambda dm: _build_news_list(dm.group(1), dm.group(3)) or dm.group(0), sec, count=1) if drv_re.search(sec) else re.sub(r"<(ul|ol)>([\s\S]*?)</\1>", lambda dm: _build_news_list("", dm.group(2)) or dm.group(0), sec, count=1)

        def _post_repl(pm):
            lis = re.findall(r"<li>([\s\S]*?)</li>", pm.group(2))
            if len(lis) < 2:
                return pm.group(0)
            cards = []
            for li in lis:
                li_c = _UNWRAP_P(li)
                if mm := re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li_c):
                    cards.append(f'<div class="rvp-post-card"><div class="rvp-post-k">{_html_mod.escape(_plain_text(mm.group(1)))}</div><div class="rvp-post-v">{mm.group(2).strip()}</div></div>')
                else:
                    cards.append(f'<div class="rvp-post-card"><div class="rvp-post-v">{li_c}</div></div>')
            return pm.group(1) + f'<div class="rvp-post-grid">{"".join(cards)}</div>'
        return re.sub(r"(<p>\s*<strong>[^<]*盘后增量[^<]*</strong>[^<]*</p>\s*)<ul>([\s\S]*?)</ul>", _post_repl, sec, count=1)
    return re.sub(r'<section class="sec[^"]*tone-news">[\s\S]*?</section>', _sec_repl, html)


def _transform_watch_and_check(html):
    def _split_li(li):
        body = _UNWRAP_P(li)
        if m := re.match(r"^\s*(⭐\s*)?<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", body):
            return bool(m.group(1)), m.group(2).strip(), m.group(3).strip()
        return ("⭐" in body[:6]), "", body

    def _sub_watch(sec):
        def _ol(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2) or not (lis := re.findall(r"<li>([\s\S]*?)</li>", om.group(2))):
                return om.group(0)
            out = []
            for idx, li in enumerate(lis, 1):
                star, th, bh = _split_li(li)
                if th and "⭐" in th:
                    star, th = True, th.replace("⭐", "").strip()
                pill = '<span class="rvp-pill rvp-pill-red" style="margin-left:auto">核心开关</span>' if star else ""
                b_show = bh if th else (bh.replace("⭐", "").strip() if star else bh)
                out.append(f'<article class="rvp-watch-card{" is-star" if star else ""}"><div class="rvp-watch-top"><span class="rvp-watch-no">{idx:02d}</span><div class="rvp-watch-title">{th or f"观察项 {idx:02d}"}</div>{pill}</div><div class="rvp-watch-body">{_colorize_html_numbers(b_show)}</div></article>')
            return f'<div class="rvp-watch-list">{"".join(out)}</div>'
        return re.sub(r"<(ol|ul)>([\s\S]*?)</\1>", _ol, sec, count=1)

    def _sub_check(sec):
        def _ul(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2) or not (lis := re.findall(r"<li>([\s\S]*?)</li>", om.group(2))):
                return om.group(0)
            out, cur_grp, idx = [], "", 0
            for li in lis:
                _, th, bh = _split_li(li)
                tp = _plain_text(th)
                if th and not bh.strip() and any(k in tp for k in ("缺口", "存疑")):
                    cur_grp = "err" if "缺口" in tp else "warn"
                    out.append(f'<div class="rvp-check-grp-hd is-{cur_grp}">{th}</div>')
                    continue
                idx += 1
                pa = _plain_text(th or bh[:40])
                if not th and pa.startswith(("（注", "(注")):
                    cls, hd = " is-note", "口径注记"
                elif "⚠" in pa or "故障" in pa or cur_grp == "err":
                    cls, hd = " is-err", th or f"自查项 {idx:02d}"
                elif any(k in pa for k in ("缺口", "存疑", "过期", "缺失")) or cur_grp == "warn":
                    cls, hd = " is-warn", th or f"自查项 {idx:02d}"
                elif any(k in pa for k in ("认识", "待办", "新增")):
                    cls, hd = " is-note", th or f"自查项 {idx:02d}"
                else:
                    cls, hd = "", th or f"自查项 {idx:02d}"
                out.append(f'<article class="rvp-check-card{cls}"><div class="rvp-check-hd"><span class="rvp-check-no">{idx:02d}</span><span>{hd}</span></div><div class="rvp-check-body">{_colorize_html_numbers(bh)}</div></article>')
            return f'<div class="rvp-check-list">{"".join(out)}</div>'
        return re.sub(r"<(ol|ul)>([\s\S]*?)</\1>", _ul, sec, count=1)

    html = re.sub(r'<section class="sec[^"]*tone-watch">[\s\S]*?</section>', lambda sm: _sub_watch(sm.group(0)), html)
    return re.sub(r'<section class="sec[^"]*tone-check">[\s\S]*?</section>', lambda sm: _sub_check(sm.group(0)), html)


def _format_keycard_tri(kc_html):
    m = re.match(r'^<div class="keycard"><p>([\s\S]*?)</p></div>$', kc_html.strip())
    if not m or "①" not in m.group(1) or "②" not in m.group(1):
        return kc_html
    m_hd = re.match(r"^([\s\S]*?<strong>[^<]*三件事[^<]*</strong>\s*[：:]?\s*)([\s\S]+)$", m.group(1))
    if not m_hd:
        return kc_html
    items = [c.strip().rstrip("；;") for c in re.split(r"(?=[①②③④])", m_hd.group(2)) if c.strip() and c.strip()[0] in "①②③④"]
    if len(items) < 2:
        return kc_html
    lis = "".join(f'<li><span class="rvp-tri-no">{i:02d}</span><span>{_colorize_html_numbers(it[1:].strip())}</span></li>' for i, it in enumerate(items, 1))
    return f'<div class="keycard"><div class="rvp-tri-hd">{m_hd.group(1).strip().rstrip("：:")}</div><ul class="rvp-tri-list">{lis}</ul></div>'


def _hoist_conclusion_hero(html):
    m = re.search(r'(<div class="takeaway">[\s\S]*?</div>)(?:\s*(<div class="keycard">[\s\S]*?</div>))?(?:\s*(<div class="alert">[\s\S]*?</div>))?', html)
    if not m:
        return html
    tk, kc, al = m.group(1), m.group(2) or "", m.group(3) or ""
    if not kc and not al:
        return html
    kc = _format_keycard_tri(kc) if kc else ""
    sub = f'<div class="rvp-hero-sub">{kc}{al}</div>' if (kc and al) else (kc or al)
    hero = f'<div class="rvp-hero" aria-label="核心结论总览">{tk}{sub}</div>'
    cleaned = html[:m.start()] + html[m.end():]
    sec_i = cleaned.find("<section")
    return (hero + "\n" + cleaned.lstrip()) if sec_i < 0 else (cleaned[:sec_i] + hero + "\n" + cleaned[sec_i:])


def _enhance_dense_paragraphs(html):
    p_re = re.compile(r"<p>([\s\S]*?)</p>")

    def _split_dense_p(pm):
        inner = pm.group(1).strip()
        if any(t in inner for t in ("<table", "<div", "<ul", "<ol", "rvp-")):
            return pm.group(0)
        plain = _plain_text(inner)
        if len(plain) < 110:
            return pm.group(0)
        if not (re.search(r"第一[，、]|第二[，、]|一是|二是|①|②", plain)
                or (plain.count("；") >= 2 and len(plain) >= 130)
                or (plain.count("。") >= 3 and len(plain) >= 170)):
            return pm.group(0)
        sents = [x.strip() for x in re.split(r"(?<=[。！？])", inner) if x.strip()]
        if len(sents) < 2:
            sents = [x.strip().rstrip("；;") for x in inner.split("；") if x.strip()]
        if len(sents) < 2:
            return pm.group(0)
        lead, raw_items = _colorize_html_numbers(sents[0]), []
        for seg in re.split(r"(?<=[。！？；])", " ".join(sents[1:])):
            for sub in re.split(r"(?=(?:第一[，、]|第二[，、]|第三[，、]|一是|二是|三是|①|②|③))", seg.strip().rstrip("；;")):
                sub = sub.strip().rstrip("；;")
                if not sub:
                    continue
                if raw_items and len(_plain_text(sub)) < 24 and not _plain_text(raw_items[-1]).endswith(("：", ":")):
                    raw_items[-1] = raw_items[-1].rstrip("。") + "，" + sub
                else:
                    raw_items.append(sub)
        if not raw_items:
            return pm.group(0)
        merged, idx = [], 0
        while idx < len(raw_items):
            if _plain_text(raw_items[idx]).endswith(("：", ":")) and idx + 1 < len(raw_items):
                merged.append(raw_items[idx] + raw_items[idx + 1])
                idx += 2
            else:
                merged.append(raw_items[idx])
                idx += 1
        if len(merged) > 6:
            merged = merged[:5] + ["；".join(merged[5:])]
        lis = "".join(f"<li>{_colorize_html_numbers(it)}</li>" for it in merged)
        return f'<div class="rvp-prose-card"><div class="rvp-prose-lead">{lead}</div><ul class="rvp-prose-list">{lis}</ul></div>'

    def _sec_repl(sm):
        parts = re.split(r'(<(?:div|article|table|details|blockquote)\b[\s\S]*?</(?:div|article|table|details|blockquote)>)', sm.group(2))
        for i in range(0, len(parts), 2):
            parts[i] = p_re.sub(_split_dense_p, parts[i])
        return sm.group(1) + "".join(parts) + sm.group(3)
    return re.sub(r'(<section class="sec[^"]*">)([\s\S]*?)(</section>)', _sec_repl, html)
