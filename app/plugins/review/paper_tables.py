# -*- coding: utf-8 -*-
"""review 纸面 HTML 通用解析、合并表、键值表与语义表格增强。"""
from __future__ import annotations

import html as _html_mod
import re

_TABLE_BLOCK_RE = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')
_EVID_NUM_RE = re.compile(r"(?<![\d.,%％])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％]|pp|亿))?)")
_FULL_NUM_RE = re.compile(r"(?<![\d.,%％])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％]|pp|亿份|亿))?)")
_TRANS_SIGN = str.maketrans("\u2212\uff0d\u2013\uff0b,", "---+ ")

_plain_text = lambda frag: _html_mod.unescape(re.sub(r"<[^>]+>", "", frag or "")).strip()
_signed_cls = lambda val: "" if (val is None or abs(val) < 1e-12) else ("rvp-up" if val > 0 else "rvp-dn")


def _parse_float(text):
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", (text or "").translate(_TRANS_SIGN).replace(" ", ""))
    return float(m.group(1)) if m else None


def _add_tag_cls(tag_html, tag_name, cls):
    m = re.match(rf"<{tag_name}([^>]*)>", tag_html)
    if not m or cls in m.group(1):
        return tag_html
    attrs = m.group(1)
    attrs = re.sub(r'class="', f'class="{cls} ', attrs, count=1) if 'class="' in attrs else f' class="{cls}"{attrs}'
    return f"<{tag_name}{attrs}>{tag_html[m.end():]}"


def _colorize_signed_span(text):
    s = re.sub(r"(\d[\d,]*↓)", r'<span class="rvp-dn">\1</span>',
               re.sub(r"(\d[\d,]*↑)", r'<span class="rvp-up">\1</span>', _html_mod.escape(text)))
    return re.sub(
        r"(?<![\d.,])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?\s*(?:[%％]|pp|亿))",
        lambda m: f'<span class="{"rvp-up" if m.group(1) in ("+", "\uff0b") else "rvp-dn"}">{m.group(1)}{m.group(2)}</span>',
        s,
    )


def _colorize_html_numbers(frag, num_re=_FULL_NUM_RE, unit_chars="%％p亿份"):
    if not frag:
        return frag
    out, skip = [], 0
    for pt in re.split(r"(<[^>]+>)", frag):
        if pt.startswith("<"):
            skip += 1 if re.match(r"<span[^>]*\b(?:pct|rvp-up|rvp-dn)\b", pt) else (-1 if (pt.startswith("</span") and skip > 0) else 0)
            out.append(pt)
        else:
            out.append(num_re.sub(
                lambda m: f'<span class="{"rvp-up" if m.group(1) in ("+", "\uff0b") else "rvp-dn"}">{m.group(1)}{m.group(2)}</span>'
                if (m.group(2)[-1] in unit_chars or "." in m.group(2)) else m.group(0), pt) if skip == 0 else pt)
    return "".join(out)


def _extract_table_block(html, start):
    tw = html.find('<div class="table-wrapper">', start)
    end = html.find("</table></div>", tw) if tw >= 0 else -1
    if end < 0:
        return None
    end += 14
    block = html[tw:end]
    ths, tb = re.findall(r"<th(?=[\s>])[\s\S]*?</th>", block), re.search(r"<tbody>([\s\S]*?)</tbody>", block)
    rows = [tds for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", tb.group(1))
            if (tds := re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr))] if (ths and tb) else []
    if not rows:
        return None
    pre = html[max(0, tw - 160):tw]
    mcap = re.search(r"<p[^>]*>\s*<strong>[\s\S]*?</strong></p>\s*\Z", pre)
    return ths, rows, tw, (tw - (len(pre) - mcap.start()) if mcap else tw), end


def _parse_html_table(wrapper_html):
    hm, bm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", wrapper_html), re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", wrapper_html)
    if not (ths := [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))] if (hm and bm) else []):
        return None
    rows_raw = [tds for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", bm.group(1))
                if len(tds := re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)) == len(ths)]
    return ths, [[_plain_text(x) for x in r] for r in rows_raw], rows_raw


def _merge_sector_front_back(html):
    fi, bi = html.find("领涨 TOP10"), html.find("领跌 BOTTOM10")
    front, back = (_extract_table_block(html, fi), _extract_table_block(html, bi)) if (0 <= fi < bi) else (None, None)
    if not front or not back:
        return html
    f_ths, f_rows, _, f_cap, f_end = front
    b_ths, b_rows, _, b_cap, b_end = back
    ncol = len(f_ths)
    if ncol != len(b_ths) or ncol < 2 or abs(len(f_rows) - len(b_rows)) > 3 or any(len(r) != ncol for r in f_rows + b_rows):
        return html
    div = lambda cell, first: _add_tag_cls(cell, cell[1:3], "tb-divide") if (first and cell.startswith(("<th", "<td"))) else cell
    grp = f'<tr class="tb-grp"><th class="tb-front" colspan="{ncol}">前排·领涨 TOP10（价格 pct）</th><th class="tb-back tb-divide" colspan="{ncol}">退潮·领跌 BOTTOM10</th></tr>'
    hdr = "<tr>" + "".join(f_ths + [div(b_ths[k], k == 0) for k in range(ncol)]) + "</tr>"
    pad = ["<td>—</td>"] * ncol
    body_rows = [
        "<tr>" + "".join(f_rows[r] if r < len(f_rows) else pad)
        + "".join(div((b_rows[r] if r < len(b_rows) else pad)[k], k == 0) for k in range(ncol)) + "</tr>"
        for r in range(max(len(f_rows), len(b_rows)))
    ]
    merged = f'<div class="table-wrapper"><table class="rv-tb-merge">\n<thead>\n{grp}\n{hdr}\n</thead>\n<tbody>\n' + "\n".join(body_rows) + "\n</tbody>\n</table></div>"
    if f_cap <= f_end <= b_cap:
        return html[:f_cap] + merged + html[b_end:]
    html = html[:b_cap] + html[b_end:]
    return html[:f_cap] + merged + html[f_end:]


def _transform_kv_tables(html):
    def _repl(m):
        parsed = _parse_html_table(m.group(0))
        if not parsed or parsed[0] != ["项", "值"] or not (2 <= len(parsed[1]) <= 6):
            return m.group(0)
        cells = "".join(f'<div class="rvp-kv-cell"><div class="rvp-kv-k">{_html_mod.escape(rp[0])}</div>'
                        f'<div class="rvp-kv-v">{re.sub(r"^<td[^>]*>|</td>$", "", rr[1]).strip()}</div></div>'
                        for rp, rr in zip(parsed[1], parsed[2]))
        return f'<div class="rvp-kv-strip">{cells}</div>'
    return _TABLE_BLOCK_RE.sub(_repl, html)


def _enhance_semantic_tables(html):
    pill_map = {"撤出": "rvp-pill-red", "收紧": "rvp-pill-gold", "保持": "rvp-pill-green"}
    def _repl(m):
        block = m.group(0)
        hm, bm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block), re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
        if not (ths := [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))] if (hm and bm) else []):
            return block
        verdict_i, ledger_i, evid_i = (next((i for i, h in enumerate(ths) if h == "裁决"), None),
                                       next((i for i, h in enumerate(ths) if h == "台账"), None),
                                       next((i for i, h in enumerate(ths) if "证据" in h), None))
        is_q3, is_scenario = (ledger_i is not None and any("问题" in h for h in ths)), (ths[0] == "情景")
        if verdict_i is None and ledger_i is None and not is_scenario:
            return block
        def _row_sub(rm):
            tr, idx = rm.group(0), [0]
            def _td_sub(tm):
                i, idx[0], cell = idx[0], idx[0] + 1, tm.group(0)
                if i == verdict_i:
                    t = _plain_text(cell)
                    if pcls := pill_map.get(t):
                        return f'{re.match(r"<td[^>]*>", cell).group(0)}<span class="rvp-pill {pcls}">{_html_mod.escape(t)}</span></td>'
                    if mp := re.match(r"^(<td[^>]*>)\s*(?:<strong>)?(撤出|收紧|保持)(?:</strong>)?(\s*[—\-·：:][\s\S]*)(</td>)$", cell):
                        return f'{mp.group(1)}<span class="rvp-pill {pill_map[mp.group(2)]}">{_html_mod.escape(mp.group(2))}</span>{mp.group(3)}{mp.group(4)}'
                elif i == ledger_i:
                    for pat, rep in ((r"<strong>\s*未命中", '<strong><span class="rvp-pill rvp-pill-red">未命中</span>'),
                                     (r"<strong>\s*命中\s*</strong>", '<span class="rvp-pill rvp-pill-green">命中</span>'),
                                     (r"<strong>\s*解除\s*</strong>", '<span class="rvp-pill rvp-pill-gray">解除</span>'),
                                     (r"(H\d{6,8}-\d+\s*→\s*<span class=\"rvp-pill[^\"]*\">[^<]+</span>)", r'<span class="rvp-q3-ref">\1</span>')):
                        cell = re.sub(pat, rep, cell)
                elif is_q3 and i == evid_i:
                    cell = _colorize_html_numbers(cell, _EVID_NUM_RE, "%％p亿")
                return cell
            new_tr = re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, tr)
            return _add_tag_cls(new_tr, "tr", "rvp-row-base") if (is_scenario and "基准" in _plain_text(tr)) else new_tr
        out_blk = block[:bm.start(1)] + re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1)) + block[bm.end(1):]
        return out_blk.replace("<table>", '<table class="rvp-q3-tbl">', 1) if is_q3 else out_blk
    return _TABLE_BLOCK_RE.sub(_repl, html)
