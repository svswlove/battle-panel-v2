# -*- coding: utf-8 -*-
"""review md2html 子模块：节装饰、表格列增强、图表与语义分块（从 md2html.py 拆出，零写盘）。"""
import re
from html import escape as esc, unescape as unesc


def strip_tags(s):
    return unesc(re.sub(r"<[^>]+>", "", s or ""))

# =====================================================================
_TONES = (
    ("三问", "q3"),
    ("情景", "scenario"), ("应对", "scenario"),
    ("温度", "temp"), ("AMV", "temp"), ("基准与操作", "temp"),
    ("消息", "news"),
    ("主线预警", "sector"), ("板块", "sector"), ("复板块", "sector"),
    ("情绪", "mood"),
    ("选股", "pick"),
    ("冷门潜伏", "pool"), ("池内", "pool"), ("买点", "pool"),
    ("持仓", "hold"), ("纪律", "hold"),
    ("五日线", "signal"), ("信号", "signal"),
    ("盯盘", "watch"), ("明日", "watch"),
    ("自查", "check"), ("收尾", "check"), ("缺口", "check"), ("存疑", "check"),
)
# 重节（数据/决策）：白底 + 双线 + 实心序号
_MAJOR_TONES = ("q3", "temp", "sector", "mood", "hold", "scenario")
_SEC_NUM = re.compile(r'^\s*([〇零一二三四五六七八九十\d]{1,3})\s*[、\.．]\s*(.+)$')
_SEC_NOTE = re.compile(r'[（(]([^）)]*)[）)]\s*$')


def _tone_of(text):
    for key, tone in _TONES:
        if key in text:
            return tone
    return "note"   # 未命中关键词（非日复盘文档）→ 中性 tone，不冒充「消息面」


def decorate_sections(html):
    """h2 → 报头式节标题，并把每节内容包进 <section>（供 CSS 做节与节的节奏差）"""
    parts = re.split(r'(?=<h2>)', html)
    out = []
    for p in parts:
        m = re.match(r'<h2>(.*?)</h2>', p, re.S)
        if not m:
            out.append(p)
            continue
        raw = strip_tags(m.group(1))
        num, title, note = "", raw, ""
        mn = _SEC_NUM.match(raw)
        if mn:
            num, title = mn.group(1), mn.group(2).strip()
        mnote = _SEC_NOTE.search(title)
        if mnote:
            note = mnote.group(1).strip()
            title = title[:mnote.start()].strip()
        tone = _tone_of(title)
        if tone == "note":
            tone = _tone_of(raw)
        cls = "sec sec--%s tone-%s" % ("major" if tone in _MAJOR_TONES else "minor", tone)
        head = (
            '<h2 class="sec-h">'
            + ('<span class="s-num">%s</span>' % esc(num) if num else '')
            + '<span class="s-t">%s</span>' % esc(title)
            + ('<span class="s-note">%s</span>' % esc(note) if note else '')
            + '<span class="s-rule"></span></h2>'
        )
        out.append('<section class="%s">%s%s</section>' % (cls, head, p[m.end():]))
    return "".join(out)


# =====================================================================
# 六、表格增强（列语义 → 涨跌幅列当主角）
# =====================================================================
_PCT_KEYS = ("涨跌", "当日", "3日", "5日", "距锚", "涨幅", "跌幅")
_NUM_KEYS = ("家数", "收盘", "成交额", "得分", "量", "成本", "价格", "股数", "板")


def _col_kind(text, idx):
    t = (text or "").strip()
    if idx == 0:
        return "lbl"
    if any(k in t for k in _PCT_KEYS):
        return "num pctcol"
    if any(k in t for k in _NUM_KEYS):
        return "num"
    if re.fullmatch(r'[\d\.,]+', t):
        return "num"
    return ""


def _add_classes(block, tag, kinds):
    idx = [0]

    def _r(m):
        i = idx[0]
        idx[0] += 1
        k = kinds[i] if i < len(kinds) else ""
        if not k:
            return m.group(0)
        t = m.group(0)
        if "class=" in t:
            return re.sub(r'class="', 'class="%s ' % k, t, count=1)
        return t[:-1] + ' class="%s">' % k

    return re.sub(r'<%s\b[^>]*>' % tag, _r, block)


def _mark_chips(block):
    """整格只是一个涨跌数字 → 加 chip 类（带底色芯片，让涨跌幅列成为视觉主角）"""
    def td_sub(m):
        cell = m.group(0)
        if "pct " not in cell and 'pct"' not in cell:
            return cell
        txt = strip_tags(cell).strip()
        if re.fullmatch(r'[+＋\-−－–]\d+(?:\.\d+)?[%％]', txt):
            return cell.replace('class="pct ', 'class="pct chip ')
        return cell
    return re.sub(r'<td\b[^>]*>.*?</td>', td_sub, block, flags=re.S)


def enhance_tables(html):
    """按表头语义给列上类：首列 lbl / 涨跌幅列 num pctcol / 其它数字列 num（右对齐等宽）"""
    def repl(m):
        tbl = m.group(0)
        hm = re.search(r'<thead[^>]*>.*?</thead>', tbl, re.S)
        if not hm:
            return _mark_chips(tbl)
        ths = re.findall(r'<th[^>]*>(.*?)</th>', hm.group(0), re.S)
        kinds = [_col_kind(strip_tags(t), i) for i, t in enumerate(ths)]
        head_html = _add_classes(hm.group(0), "th", kinds)
        tbl = tbl[:hm.start()] + head_html + tbl[hm.end():]

        def row_sub(rm):
            return _add_classes(rm.group(0), "td", kinds)

        tbl = re.sub(r'<tr\b[^>]*>.*?</tr>', row_sub, tbl, flags=re.S)
        return _mark_chips(tbl)

    return re.sub(r'<table\b[^>]*>.*?</table>', repl, html, flags=re.S)


# =====================================================================
# 七、图表 / 语义卡
# =====================================================================
def enhance_figures(html):
    """独立成段的图片 → figure + figcaption（图 N）"""
    def repl(m):
        attrs, = m.groups()
        src = re.search(r'src="([^"]+)"', attrs)
        alt = re.search(r'alt="([^"]*)"', attrs)
        if not src:
            return m.group(0)
        cap = esc(unesc(alt.group(1))) if alt else ""
        return ('<figure class="chart"><img src="%s" alt="%s">%s</figure>'
                % (src.group(1), cap,
                   '<figcaption>%s</figcaption>' % cap if cap else ''))
    return re.sub(r'<p>\s*<img((?:(?!>).)*)>\s*</p>', repl, html, flags=re.S)


_SEMANTIC_BLOCKS = (
    ("🎯", "takeaway"),   # 结论
    ("🚨", "alert"),      # 警示
    ("📌", "keycard"),    # 重点
    ("⚠", "warning"),    # 注记（技术备注/口径，不占用风险红）
    ("💡", "highlight"),  # 高亮
    ("📊", "highlight"),  # 高亮
)
# 未命中语义标记的引用（口径脚注 / 梯队结构 / 替代观察 / 指令说明…）统一进默认引用样式，
# 不再以裸 blockquote 形式出现在纸面上（v2.2：配合 apply_semantic_blocks 的配平重写）
_DEFAULT_QUOTE_CLASS = "quote"
# 结论带三兄弟（🎯 一句话 / 📌 三件事 / 🚨 次日方向）：口径要求它们各自独立成块、排在最前
_CONCLUSION_CLASSES = ("takeaway", "keycard", "alert")
_MARK_CLASS = dict(_SEMANTIC_BLOCKS)
# 「行首语义标记」切分点：换行 + 可选缩进 + 紧跟标记字符（只在标签外的换行处生效）
_MARK_LINE = re.compile(r"\n[ \t]*(?=(?:%s))" % "|".join(re.escape(m) for m, _ in _SEMANTIC_BLOCKS))
# 顶层元素扫描（拆 blockquote 内容用）：区分开/闭标签、属性里带引号不误判、自闭标签不入栈
_TAG_TOKEN = re.compile(r"<(/?)([a-zA-Z][\w-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>")
_VOID_TAGS = frozenset(("br", "img", "hr", "input", "meta", "link", "col",
                        "area", "base", "source", "wbr"))


def _quote_units(inner):
    """blockquote 内容 → [(kind, html)]，kind 为 "p"（顶层段落）或 "raw"（其余裸内容）。

    只认 depth==0 的 <p>：嵌套结构（已转成 div 的内层引用、列表、表格）整块当 raw，
    绝不从中间切开——切在 <div> 与其子元素之间会让容器开闭错位。
    """
    units, pos, depth, p_start = [], 0, 0, None
    for m in _TAG_TOKEN.finditer(inner):
        closing, name, selfclose = bool(m.group(1)), m.group(2).lower(), m.group(4) == "/"
        if not closing:
            if name == "p" and depth == 0 and p_start is None:
                if m.start() > pos:
                    units.append(("raw", inner[pos:m.start()]))
                p_start = m.start()
            if name in _VOID_TAGS or selfclose:
                continue
            depth += 1
        else:
            depth = max(0, depth - 1)
            if name == "p" and depth == 0 and p_start is not None:
                units.append(("p", inner[p_start:m.end()]))
                p_start = None
                pos = m.end()
    if pos < len(inner):
        units.append(("raw", inner[pos:]))
    return units


def _split_at_mark_lines(html):
    """<p> 内容按「行首语义标记」切段（MD 里 🎯📌🚨 常挤在同一段，靠换行分隔）。

    只在**标签外**的换行处切（文本 token 内匹配，标签整体不参与），且要求切点处
    内联标签已闭合（depth==0）——否则会把 <strong> 拦腰截断，浏览器自动纠错后
    容易出现半边加粗、半边灰字的脏排版。切不动就并回去，宁可不切也不出坏结构。
    """
    out, buf, depth = [], [], 0
    for tok in re.findall(r"<[^>]+>|[^<]+", html):
        if tok.startswith("<"):
            m = _TAG_TOKEN.match(tok)
            if m:
                if m.group(1):
                    depth = max(0, depth - 1)
                elif not m.group(4) and m.group(2).lower() not in _VOID_TAGS:
                    depth += 1
            buf.append(tok)
            continue
        segs = _MARK_LINE.split(tok)
        buf.append(segs[0])
        for s in segs[1:]:
            if depth == 0:
                out.append("".join(buf))
                buf = [s]
            else:
                buf.append("\n")
                buf.append(s)
    out.append("".join(buf))
    return [s for s in out if s.strip() and strip_tags(s).strip()]


def _mark_class(html_seg):
    """段首语义标记 → 块 class；无标记返回 None。"""
    text = strip_tags(html_seg).strip()
    for mark, cls in _SEMANTIC_BLOCKS:
        if text.startswith(mark):
            return cls
    return None


def _quote_to_blocks(inner):
    """一个 blockquote 的内容 → 若干完整 <div class="...">（语义块 / 默认引用块）。

    v3（2026-11-08 修「结论带被埋」）：统计口径——Python-Markdown 会把**相邻**的
    `> a` / 空行 / `> b` 合并进同一个 <blockquote>，段内软换行也不拆 <p>。所以
    「看 blockquote 首字符」只能识别第一段，🎯📌🚨 全被埋进 12.8px 的 .quote。
    改为先把引用拆到「段内行首标记」这一粒度，再逐段定级：
      · 有标记 → 各自独立成块（takeaway / keycard / alert / warning / highlight）
      · 无标记 → 并入上一块（续行语义），没有上一块才新开 .quote
      · 本引用内含 🎯/📌/🚨 时，它们**之前**的段落一律降为 .meta（元信息，
        见 _take_leading_meta：会被收编进报头速览带，不跟结论带挤同一视觉单元）
    """
    parts = []                       # [class 或 None, 完整 html 片段]
    for kind, chunk in _quote_units(inner):
        if kind == "p":
            body = re.sub(r"^<p(?:\s[^>]*)?>", "", chunk)
            body = body[:-4] if body.endswith("</p>") else body
            for seg in _split_at_mark_lines(body):
                parts.append([_mark_class(seg), "<p>%s</p>" % seg])
        else:
            if chunk.strip():            # 纯空白的裸内容丢掉，别让它单独撑出一个空块
                parts.append([None, chunk])
    if not parts:
        return ""
    first_conc = next((i for i, p in enumerate(parts) if p[0] in _CONCLUSION_CLASSES), None)
    _ledger_anchors = ("今日新挂", "昨日核销", "今天真正学到的")
    has_ledger_before = first_conc is not None and any(
        any(k in strip_tags(p[1]) for k in _ledger_anchors) for p in parts[:first_conc]
    )
    groups = []                      # [class, [html 片段]]
    for i, (cls, html) in enumerate(parts):
        if first_conc is not None and i < first_conc and not has_ledger_before:
            cls = "meta"             # 结论带之前 = 元信息，降到第三层（三问台账除外）
        if cls is None:
            if groups:
                groups[-1][1].append(html)
            else:
                groups.append([_DEFAULT_QUOTE_CLASS, [html]])
            continue
        if groups and groups[-1][0] == cls == "meta":
            groups[-1][1].append(html)
            continue
        groups.append([cls, [html]])
    return "".join('<div class="%s">%s</div>' % (c, "".join(h)) for c, h in groups)


_META_HEAD = re.compile(r'\A\s*(?:<div class="meta">[\s\S]*?</div>\s*)+')


def _take_leading_meta(html):
    """摘出正文最前面的元信息块（数据时点/口径/降级项这类前导注记）。

    返回 (去掉元信息的正文, 元信息内层 html)。由 convert_md_to_html 交给报头速览带
    收编（口径：元信息 ≤12px 灰字、归第三层，不得与结论带同视觉单元）。
    """
    m = _META_HEAD.match(html or "")
    if not m:
        return html, ""
    notes = "".join(re.findall(r'<div class="meta">([\s\S]*?)</div>', m.group(0)))
    return html[m.end():], notes


def apply_semantic_blocks(html):
    """blockquote 语义分块（MD 保持纯文本可读，视觉层次交给 CSS）

    v2.2（2026-09-16 修「标签失衡导致版面崩坏」P0）：
      旧实现 = 两步字符串替换：
        ① <blockquote>\\n<p>MARK  →  <div class="cls">\\n<p>MARK   （只换「命中语义」的开标签）
        ② 所有 </blockquote>      →  </div>                        （无差别全换）
      ⇒ N 个引用里只有 M 个命中语义时，凭空多出 (N-M) 个 </div>。
      09-15 实例：6 个引用 / 1 个命中 ⚠ ⇒ 多 5 个 </div>，第一个就在字符位 3885 处
      提前关闭 <div class="sheet">，导致「〇」之后的一~九节全部脱出纸面（宽 1379、left 16）。

      新实现 = **单遍扫描 + 显式栈**，开闭严格一一对应：
        · 命中语义标记 → <div class="takeaway|alert|keycard|warning|highlight"> ... </div>
        · 未命中       → <div class="quote"> ... </div>（默认引用样式，不再裸奔）
        · 栈内残留     → 结尾补闭合（兜底，保证 div / blockquote / section 三类容器全部配平）
      副作用可控：语义卡视觉不变；非语义引用（口径脚注/梯队结构/替代观察/指令说明）
      统一拿到 .quote 样式，不再是没有归属的裸 blockquote。
      统一用 div（而非给 blockquote 挂 class）是刻意的：容器内只有一种元素类型时，
      「open 数 == close 数」这条机械校验才不会被带属性的开标签漏计（<blockquote class=…>）。
      面板路径（server.py._md_to_body_html）不经过本函数，裸 blockquote 的兜底样式保留在 CSS。
    """
    if "<blockquote>" not in html and "</blockquote>" not in html:
        return html

    # 单遍扫描 + 层栈：每个 </blockquote> 就地把它那一层内容转成若干完整 <div> 块，
    # 开闭严格一一对应（内层先转完，外层拿到的内容里已无裸引用）。
    bufs = [[]]
    pos = 0
    for m in re.finditer(r'<blockquote>|</blockquote>', html):
        bufs[-1].append(html[pos:m.start()])
        pos = m.end()
        if m.group(0) == "<blockquote>":
            bufs.append([])
        elif len(bufs) > 1:                             # 配对的闭合：就地出块
            inner = "".join(bufs.pop())
            bufs[-1].append(_quote_to_blocks(inner))
        # 无主闭合直接丢弃：它就是旧实现凭空造出的多余 </div> 的来源，
        # 留着只会提前关掉 .sheet，丢掉不丢信息。
    bufs[-1].append(html[pos:])
    while len(bufs) > 1:                                # 兜底：未闭合的引用按嵌套收口（不丢文字）
        inner = "".join(bufs.pop())
        bufs[-1].append(_quote_to_blocks(inner))
    return "".join(bufs[0])

