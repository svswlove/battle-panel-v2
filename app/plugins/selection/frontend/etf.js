// 选股卡 ETF 模式：分类筛选、排序与行渲染
import { ETF_ALL, COLS_ETF, LS_MODE } from './css.js';
import { esc, errText, sortVal, numCell } from './cells.js';

export function createEtfController({
  S, api, setStatus, paintTop, paintHead, paintRows, isTradingNow, renderAll, load,
}) {
  const isEtf = () => S.mode === 'etf';
  const etfRowsAll = () => ((S.etf && S.etf.rows) || []);

  const rowHtmlEtf = (r, top) => {
    const lq = S.livePct[r.code];
    const t30 = (r.tail30 == null) ? '<span class="mut">—</span>'
      : '<span class="' + (Number(r.tail30) >= 25 ? 'up' : '') + '">' + Number(r.tail30).toFixed(1) + '%</span>';
    const split = r.split_suspect
      ? '<span class="sel-dk warn" title="疑是份额折算（窗口内单日跳空>50%），价格序列不可比">折算</span>'
      : '';
    const bd = (r.badges || []).map((b) => (
      '<span class="sel-sg ' + esc(b.cls || '') + '" title="' + esc(b.desc || '')
      + '">' + esc(b.label || '') + '</span>'
    )).join('');
    return '<div style="top:' + top + 'px" class="sel-grid sel-r is-etf" data-code="' + esc(r.code) + '">'
      + '<div class="c c-nm" title="' + esc(r.code) + '"><span class="sel-nm is-link" data-open-kline="'
      + esc(r.code) + '" data-open-name="' + esc(r.name || r.code) + '">' + esc(r.name || r.code)
      + '</span>' + bd + split + '</div>'
      + '<div class="c c-cat" title="' + esc(r.sub || '') + '">' + esc(r.cat || '—') + '</div>'
      + '<div class="c num" data-k="pct"'
      + (lq ? ' title="' + (isTradingNow() ? '实时 ' : '收盘 ') + esc(Number(lq.last).toFixed(2) + '（昨收 '
        + Number(lq.pre).toFixed(2) + '）· ' + (lq.asof || '')) + '"' : '')
      + '>' + numCell(lq ? lq.pct : r.pct, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.pct5, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.pct20, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.above_ma20, 2, true) + '</div>'
      + '<div class="c num c-amt">' + numCell(r.amount_yi, 2, false) + '</div>'
      + '<div class="c num">' + numCell(r.ratio, 2, false) + '</div>'
      + '<div class="c num">' + t30 + '</div>'
      + '<div class="c"></div></div>';
  };

  const computeEtfView = () => {
    let out = etfRowsAll();
    if (S.etfCat && S.etfCat !== ETF_ALL) out = out.filter((r) => String(r.cat || '') === S.etfCat);
    const min = Number(S.etfMin);
    if (isFinite(min) && min > 0) out = out.filter((r) => r.amount_yi != null && Number(r.amount_yi) >= min);
    if (S.etfSigOnly === 'b1') {
      out = out.filter((r) => (r.badges || []).some(
        (b) => String(b.label || '').indexOf('B1') >= 0 || String(b.desc || '').indexOf('砖首') >= 0));
    } else if (S.etfSigOnly === 'all') {
      out = out.filter((r) => (r.badges || []).length > 0);
    }
    const k = S.sort.key;
    if (k) {
      const dir = S.sort.dir;
      out = out.slice().sort((a, b) => {
        const va = sortVal(a, k, S), vb = sortVal(b, k, S);
        const na = va == null || va === '' || isNaN(va);
        const nb = vb == null || vb === '' || isNaN(vb);
        if (na && nb) return 0;
        if (na) return 1;
        if (nb) return -1;
        return (va < vb ? 1 : (va > vb ? -1 : 0)) * dir;
      });
    }
    S.view = out;
  };

  const paintEtfTabs = () => {
    const d = S.etf || {};
    const cats = d.cats || [];
    const cur = S.etfCat || ETF_ALL;
    const keys = [ETF_ALL].concat(cats.map((x) => x.key));
    const nOf = (k) => (k === ETF_ALL ? ((d.stats || {}).rows || 0) : (((cats.find((x) => x.key === k) || {}).n) || 0));
    const html = keys.map((k) => '<button type="button" class="sel-tab'
      + (k === cur ? ' on' : '') + '" data-etfcat="' + esc(k) + '">' + esc(k)
      + '<span class="n">' + nOf(k) + '</span></button>').join('');
    if (S.html.etfTabs !== html) { S.html.etfTabs = html; S.el.tabs.innerHTML = html; }
  };

  const paintEtfFilterBar = () => {
    const d = S.etf || {};
    const all = etfRowsAll();
    const sigN = all.filter((r) => (r.badges || []).length > 0).length;
    const b1N = all.filter((r) => (r.badges || []).some(
      (b) => String(b.label || '').indexOf('B1') >= 0 || String(b.desc || '').indexOf('砖首') >= 0)).length;
    const html = '<span class="sel-sub">成交额下限</span>'
      + '<input class="sel-inp" type="number" step="0.5" min="0" data-etfmin value="'
      + esc(String(S.etfMin)) + '" title="只显示当日成交额 ≥ 该值的 ETF（亿）"><span class="sel-sub">亿</span>'
      + '<button type="button" class="sel-chip' + (S.etfSigOnly === 'all' ? ' on' : '')
      + '" data-etfsig="all" title="只看当日命中买点信号的 ETF（B1/B2/B3/B4/单针/砖形图，口径同个股 core.py）">只看买点 <b>' + sigN + '</b></button>'
      + '<button type="button" class="sel-chip' + (S.etfSigOnly === 'b1' ? ' on' : '')
      + '" data-etfsig="b1" title="只看 B1 低位买点（B1 白/黄/青 + 砖首转强）—— ETF 上这类信号很稀缺">只看 B1 <b>' + b1N + '</b></button>'
      + '<span class="sel-grow"></span><span class="sel-sub">显示 <b>' + S.view.length + '</b> 只 · 快照 '
      + esc(d.date || '—') + ' · ' + esc(d.generated_at || '—') + '</span>';
    if (S.html.etfFbar !== html) { S.html.etfFbar = html; S.el.fbar.innerHTML = html; }
  };

  const paintEtfStat = () => {
    const d = S.etf || {};
    const all = etfRowsAll().length;
    const shown = S.view.length;
    let s = 'ETF 快照 <b>' + esc(d.date || '—') + '</b> · 全量 <b>' + all + '</b> 只 · 显示 <b>' + shown + '</b> 只';
    if (shown !== all) s += ' · 过滤掉 ' + (all - shown);
    s += ' · 分类 ' + esc(S.etfCat || ETF_ALL) + ' · 默认按成交额降序（列头可点排序）';
    if (S.html.stat !== s) { S.html.stat = s; S.el.stat.innerHTML = s; }
  };

  const emptyEtfHtml = () => {
    const all = etfRowsAll().length;
    if (!all) return '<div class="sel-hint">ETF 快照未加载（点一下顶部的「ETF」重试）。</div>';
    return '<div class="sel-hint">当前筛选下无 ETF（全量 ' + all + ' 只，分类 '
      + esc(S.etfCat || ETF_ALL) + '，成交额下限 ' + esc(String(S.etfMin)) + ' 亿）。</div>';
  };

  const paintEtfSnapshot = () => {
    const d = S.etf;
    if (!d) return;
    if (!d.ok) { setStatus('⚠ ' + (d.error || 'ETF 快照不可用'), 'err'); return; }
    const dt = new Date();
    const ymd = dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
    const dnum = Number(String(d.date || '').replace(/-/g, ''));
    setStatus('', 'ok');
    if (dnum && dnum < ymd) {
      S.el.note.hidden = false;
      S.el.note.textContent = 'ETF 快照为 ' + (d.date || '—') + ' 收盘口径（盘后链 etf_snapshot 每日 16:50 前后覆盖）；今日收盘后会自动变成今天的。表中不含盘中实时值。';
    } else {
      S.el.note.hidden = true;
    }
  };

  const repaintEtf = () => {
    computeEtfView();
    paintEtfStat();
    paintEtfFilterBar();
    S.html.range = null;
    paintRows();
    if (S.kickLive) S.kickLive();
    if (!S.view.length) {
      const html = emptyEtfHtml();
      if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
      S.html.rowsH = 'auto';
      S.el.rows.style.height = 'auto';
    }
  };

  const renderAllEtf = () => {
    paintTop();
    paintEtfTabs();
    computeEtfView();
    paintEtfFilterBar();
    paintEtfSnapshot();
    paintHead(COLS_ETF);
    paintEtfStat();
    S.html.range = null;
    paintRows();
    if (!S.view.length) {
      const html = emptyEtfHtml();
      if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
      S.html.rowsH = 'auto';
      S.el.rows.style.height = 'auto';
    }
    if (S.kickLive) S.kickLive();
  };

  const loadEtf = async (force) => {
    if (!S.alive || S.etfLoading || (S.etf && !force)) return;
    S.etfLoading = true;
    S.html = Object.create(null);
    S.el.fbar.textContent = 'ETF 数据加载中…';
    S.el.rows.innerHTML = '<div class="sel-hint">ETF 快照加载中（1,500+ 只）…</div>';
    S.html.rowsH = 'auto';
    S.el.rows.style.height = 'auto';
    try {
      const d = await api.get('/api/selection_etf').catch((e) => ({ __error: errText(e) }));
      if (!S.alive) return;
      S.etf = (d && !d.__error) ? d : { ok: false, rows: [], cats: [], error: (d || {}).__error || '空响应' };
      S.html = Object.create(null);
      S.el.vp.scrollTop = 0;
      if (isEtf()) renderAllEtf();
    } finally { S.etfLoading = false; }
  };

  const switchMode = (mode) => {
    const next = (mode === 'etf') ? 'etf' : 'stock';
    if (next === S.mode) return;
    S.mode = next;
    try { localStorage.setItem(LS_MODE, next); } catch (e) { /* 忽略 */ }
    S.html = Object.create(null);
    S.sort = { key: null, dir: 1 };
    S.panel = '';
    S.view = [];
    S.el.panels.textContent = '';
    S.el.vp.scrollTop = 0;
    S.el.note.hidden = true;
    setStatus('', 'ok');
    if (next === 'etf') { if (!S.etf) loadEtf(); else renderAllEtf(); }
    else if (S.data) renderAll();
    else load();
  };

  return { isEtf, rowHtmlEtf, repaintEtf, renderAllEtf, loadEtf, switchMode };
}
