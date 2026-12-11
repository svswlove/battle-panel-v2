# -*- coding: utf-8 -*-
"""review 纸面 HTML 通用解析、合并表、键值表与语义表格增强。"""
from __future__ import annotations

import html as _html_mod
import re

_TABLE_BLOCK_RE = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')


def _plain_text(fragment):
    return _html_mod.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def _parse_float(text):
    s = (text or "").replace("\u2212", "-").replace("\uff0d", "-").replace("\u2013", "-")
    s = s.replace("\uff0b", "+").replace(",", "")
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else None


def _signed_cls(val):
    if val is None or abs(val) < 1e-12:
        return ""
    return "rvp-up" if val > 0 else "rvp-dn"


def _add_tag_cls(tag_html, tag_name, cls):
    m = re.match(r"<%s([^>]*)>" % tag_name, tag_html)
    if not m:
        return tag_html
    attrs = m.group(1)
    if cls in attrs:
        return tag_html
    if 'class="' in attrs:
        attrs = re.sub(r'class="', 'class="%s ' % cls, attrs, count=1)
    else:
        attrs = ' class="%s"' % cls + attrs
    return "<%s%s>%s" % (tag_name, attrs, tag_html[m.end():])


def _colorize_signed_span(text):
    esc_s = _html_mod.escape(text)
    esc_s = re.sub(r"(\d[\d,]*↑)", r'<span class="rvp-up">\1</span>', esc_s)
    esc_s = re.sub(r"(\d[\d,]*↓)", r'<span class="rvp-dn">\1</span>', esc_s)

    def _sgn(m):
        sign, body = m.group(1), m.group(2)
        cls = "rvp-up" if sign in ("+", "\uff0b") else "rvp-dn"
        return '<span class="%s">%s%s</span>' % (cls, sign, body)

    return re.sub(r"(?<![\d.,])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?\s*(?:[%％]|pp|亿))", _sgn, esc_s)


def _extract_table_block(html, start):
    tw = html.find('<div class="table-wrapper">', start)
    if tw < 0:
        return None
    end = html.find("</table></div>", tw)
    if end < 0:
        return None
    end += len("</table></div>")
    block = html[tw:end]
    ths = re.findall(r"<th(?=[\s>])[\s\S]*?</th>", block)
    tb = re.search(r"<tbody>([\s\S]*?)</tbody>", block)
    if not ths or not tb:
        return None
    rows = []
    for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", tb.group(1)):
        tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
        if tds:
            rows.append(tds)
    if not rows:
        return None
    caption_start = tw
    pre = html[max(0, tw - 160):tw]
    mcap = re.search(r"<p[^>]*>\s*<strong>[\s\S]*?</strong></p>\s*\Z", pre)
    if mcap:
        caption_start = tw - (len(pre) - mcap.start())
    return ths, rows, tw, caption_start, end


def _parse_html_table(wrapper_html):
    hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", wrapper_html)
    bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", wrapper_html)
    if not hm or not bm:
        return None
    ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
    if not ths:
        return None
    rows_plain, rows_raw = [], []
    for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", bm.group(1)):
        tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
        if len(tds) != len(ths):
            continue
        rows_plain.append([_plain_text(x) for x in tds])
        rows_raw.append(tds)
    return ths, rows_plain, rows_raw


def _merge_sector_front_back(html):
    fi = html.find("领涨 TOP10")
    bi = html.find("领跌 BOTTOM10")
    if fi < 0 or bi < 0 or bi <= fi:
        return html
    front = _extract_table_block(html, fi)
    back = _extract_table_block(html, bi)
    if not front or not back:
        return html
    f_ths, f_rows, _f_start, f_cap, f_end = front
    b_ths, b_rows, _b_start, b_cap, b_end = back
    if len(f_ths) != len(b_ths) or len(f_ths) < 2:
        return html
    if any(len(r) != len(f_ths) for r in f_rows) or any(len(r) != len(b_ths) for r in b_rows):
        return html
    if abs(len(f_rows) - len(b_rows)) > 3:
        return html
    ncol = len(f_ths)

    def _divide(cell, first):
        if not first:
            return cell
        if cell.startswith("<th"):
            return _add_tag_cls(cell, "th", "tb-divide")
        if cell.startswith("<td"):
            return _add_tag_cls(cell, "td", "tb-divide")
        return cell

    grp = ('<tr class="tb-grp">'
           '<th class="tb-front" colspan="' + str(ncol) + '">前排·领涨 TOP10（价格 pct）</th>'
           '<th class="tb-back tb-divide" colspan="' + str(ncol) + '">退潮·领跌 BOTTOM10</th></tr>')
    hdr = "<tr>" + "".join(f_ths + [_divide(b_ths[k], k == 0) for k in range(ncol)]) + "</tr>"
    nrow = max(len(f_rows), len(b_rows))
    body_rows = []
    for r in range(nrow):
        left = f_rows[r] if r < len(f_rows) else ["<td>—</td>"] * ncol
        right = b_rows[r] if r < len(b_rows) else ["<td>—</td>"] * ncol
        cells = "".join(left) + "".join(_divide(right[k], k == 0) for k in range(ncol))
        body_rows.append("<tr>" + cells + "</tr>")
    merged = (
        '<div class="table-wrapper"><table class="rv-tb-merge">\n'
        "<thead>\n" + grp + "\n" + hdr + "\n</thead>\n"
        "<tbody>\n" + "\n".join(body_rows) + "\n</tbody>\n"
        "</table></div>"
    )
    if f_cap <= f_end <= b_cap:
        return html[:f_cap] + merged + html[b_end:]
    html = html[:b_cap] + html[b_end:]
    return html[:f_cap] + merged + html[f_end:]


def _transform_kv_tables(html):
    def _repl(m):
        block = m.group(0)
        parsed = _parse_html_table(block)
        if not parsed:
            return block
        ths, rows_plain, rows_raw = parsed
        if ths != ["项", "值"] or not (2 <= len(rows_plain) <= 6):
            return block
        cells = [
            '<div class="rvp-kv-cell"><div class="rvp-kv-k">%s</div>'
            '<div class="rvp-kv-v">%s</div></div>'
            % (_html_mod.escape(rp[0]), re.sub(r"^<td[^>]*>|</td>$", "", rr[1]).strip())
            for rp, rr in zip(rows_plain, rows_raw)
        ]
        return '<div class="rvp-kv-strip">%s</div>' % "".join(cells)

    return _TABLE_BLOCK_RE.sub(_repl, html)


def _enhance_semantic_tables(html):
    pill_map = {"撤出": "rvp-pill-red", "收紧": "rvp-pill-gold", "保持": "rvp-pill-green"}

    def _repl(m):
        block = m.group(0)
        hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block)
        bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
        if not hm or not bm:
            return block
        ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
        if not ths:
            return block
        verdict_i = next((i for i, h in enumerate(ths) if h == "裁决"), None)
        ledger_i = next((i for i, h in enumerate(ths) if h == "台账"), None)
        evid_i = next((i for i, h in enumerate(ths) if "证据" in h), None)
        is_q3 = ledger_i is not None and any("问题" in h for h in ths)
        is_scenario = ths[0] == "情景"
        if verdict_i is None and ledger_i is None and not is_scenario:
            return block

        def _row_sub(rm):
            tr = rm.group(0)
            idx = [0]

            def _td_sub(tm):
                i = idx[0]
                idx[0] += 1
                cell = tm.group(0)
                if i == verdict_i:
                    t = _plain_text(cell)
                    pcls = pill_map.get(t)
                    if pcls:
                        m_o = re.match(r"<td[^>]*>", cell)
                        return '%s<span class="rvp-pill %s">%s</span></td>' % (
                            m_o.group(0), pcls, _html_mod.escape(t))
                    m_pre = re.match(
                        r"^(<td[^>]*>)\s*(?:<strong>)?(撤出|收紧|保持)(?:</strong>)?(\s*[—\-·：:][\s\S]*)(</td>)$",
                        cell,
                    )
                    if m_pre:
                        return '%s<span class="rvp-pill %s">%s</span>%s%s' % (
                            m_pre.group(1), pill_map[m_pre.group(2)],
                            _html_mod.escape(m_pre.group(2)), m_pre.group(3), m_pre.group(4),
                        )
                elif i == ledger_i:
                    cell = re.sub(r"<strong>\s*未命中", '<strong><span class="rvp-pill rvp-pill-red">未命中</span>', cell)
                    cell = re.sub(r"<strong>\s*命中\s*</strong>", '<span class="rvp-pill rvp-pill-green">命中</span>', cell)
                    cell = re.sub(r"<strong>\s*解除\s*</strong>", '<span class="rvp-pill rvp-pill-gray">解除</span>', cell)
                    cell = re.sub(
                        r"(H\d{6,8}-\d+\s*→\s*<span class=\"rvp-pill[^\"]*\">[^<]+</span>)",
                        r'<span class="rvp-q3-ref">\1</span>',
                        cell,
                    )
                elif is_q3 and i == evid_i:
                    parts = re.split(r"(<[^>]+>)", cell)
                    out_p, skip_depth = [], 0
                    for pt in parts:
                        if pt.startswith("<"):
                            if re.match(r"<span[^>]*\b(?:pct|rvp-up|rvp-dn)\b", pt):
                                skip_depth += 1
                            elif pt.startswith("</span") and skip_depth > 0:
                                skip_depth -= 1
                            out_p.append(pt)
                        elif skip_depth == 0:
                            out_p.append(re.sub(
                                r"(?<![\d.,%％])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％]|pp|亿))?)",
                                lambda sm: ('<span class="%s">%s%s</span>' % (
                                    "rvp-up" if sm.group(1) in ("+", "\uff0b") else "rvp-dn",
                                    sm.group(1), sm.group(2),
                                )) if (sm.group(2)[-1] in "%％p亿" or "." in sm.group(2)) else sm.group(0),
                                pt,
                            ))
                        else:
                            out_p.append(pt)
                    cell = "".join(out_p)
                return cell

            new_tr = re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, tr)
            if is_scenario and "基准" in _plain_text(tr):
                new_tr = _add_tag_cls(new_tr, "tr", "rvp-row-base")
            return new_tr

        new_body = re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1))
        out_blk = block[:bm.start(1)] + new_body + block[bm.end(1):]
        if is_q3:
            out_blk = out_blk.replace("<table>", '<table class="rvp-q3-tbl">', 1)
        return out_blk

    return _TABLE_BLOCK_RE.sub(_repl, html)
