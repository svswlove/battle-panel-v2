// 选股卡 ETF 模式：分类筛选、统一筛选坞（信号/成交额预设/搜索）、排序与行渲染
import { ETF_ALL, COLS_ETF, LS_MODE } from './css.js';
import { esc, errText, sortVal, numCell } from './cells.js';
import { liveBadgeHtml, syncLiveMeta } from './live.js';

const ETF_MIN_PRESETS = [
  { val: 0, label: '不限' }, { val: 0.5, label: '≥0.5亿' },
  { val: 2, label: '≥2亿' }, { val: 5, label: '≥5亿' },
];
const isB1Badge = (b) => String(b.label || '').indexOf('B1') >= 0 || String(b.desc || '').indexOf('砖首') >= 0;
const hasB1Signal = (r) => (r.badges || []).some(isB1Badge);
const matchEtfQuery = (r, q) => [r.code, r.code6, r.name, r.cat, r.sub]
  .some((v) => v && String(v).toLowerCase().indexOf(q) >= 0);

export function createEtfController({
  S, api, setStatus, paintTop, paintHead, paintSortBar, paintRows, isTradingNow, renderAll, load,
}) {
  const isEtf = () => S.mode === 'etf';
  const etfRowsAll = () => ((S.etf && S.etf.rows) || []);

  const rowHtmlEtf = (r, top) => {
    const lq = S.livePct[r.code];
    const pctVal = (lq && lq.pct != null) ? lq.pct : r.pct;
    const p5Val = (lq && lq.pct_5m != null) ? lq.pct_5m : r.pct_5m;
    const isLivePhase = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
    const pctTip = lq && lq.last != null
      ? ((isLivePhase ? '实时 ' : '收盘 ') + Number(lq.last).toFixed(2) + '（昨收 '
        + Number(lq.pre).toFixed(2) + '）· ' + (lq.asof || ''))
      : (S.liveApplied && S.liveAt ? ((isLivePhase ? '盘中实时 ' : '收盘实时 ') + S.liveAt) : '');
    const t30 = (r.tail30 == null) ? '<span class="mut">—</span>'
      : '<span class="' + (Number(r.tail30) >= 25 ? 'up' : '') + '">' + Number(r.tail30).toFixed(1) + '%</span>';
    const split = r.split_suspect
      ? '<span class="sel-dk warn" title="疑是份额折算（窗口内单日跳空>50%），价格序列不可比">折算</span>' : '';
    const bd = (r.badges || []).map((b) => '<span class="sel-sg ' + esc(b.cls || '')
      + '" title="' + esc(b.desc || '') + '">' + esc(b.label || '') + '</span>').join('');
    return '<div style="top:' + top + 'px" class="sel-grid sel-r is-etf" data-code="' + esc(r.code) + '">'
      + '<div class="c c-nm" title="' + esc(r.code) + '"><span class="sel-nm is-link" data-open-kline="'
      + esc(r.code) + '" data-open-name="' + esc(r.name || r.code) + '">' + esc(r.name || r.code)
      + '</span>' + bd + split + '</div>'
      + '<div class="c c-cat" title="' + esc(r.sub || '') + '">' + esc(r.cat || '—') + '</div>'
      + '<div class="c num" data-k="pct"' + (pctTip ? ' title="' + esc(pctTip) + '"' : '')
      + '>' + numCell(pctVal, 2, true) + '</div>'
      + '<div class="c num" data-k="pct_5m"'
      + (p5Val != null ? ' title="近5分钟涨速' + (S.liveAt ? (' · ' + esc(S.liveAt)) : '') + '"' : '')
      + '>' + numCell(p5Val, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.pct5, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.pct20, 2, true) + '</div>'
      + '<div class="c num">' + numCell(r.above_ma20, 2, true) + '</div>'
      + '<div class="c num c-amt">' + numCell(r.amount_yi, 2, false) + '</div>'
      + '<div class="c num">' + numCell(r.ratio, 2, false) + '</div>'
      + '<div class="c num">' + t30 + '</div><div class="c"></div></div>';
  };

  const computeEtfView = () => {
    let out = etfRowsAll();
    if (S.etfCat && S.etfCat !== ETF_ALL) out = out.filter((r) => String(r.cat || '') === S.etfCat);
    const min = Number(S.etfMin);
    if (isFinite(min) && min > 0) out = out.filter((r) => r.amount_yi != null && Number(r.amount_yi) >= min);
    if (S.etfSigOnly === 'b1') out = out.filter(hasB1Signal);
    else if (S.etfSigOnly === 'all') out = out.filter((r) => (r.badges || []).length > 0);
    const q = String(S.etfQuery || '').trim().toLowerCase();
    if (q) out = out.filter((r) => matchEtfQuery(r, q));
    const k = S.sort.key;
    if (k) {
      const dir = S.sort.dir;
      out = out.slice().sort((a, b) => {
        const va = sortVal(a, k, S), vb = sortVal(b, k, S);
        const na = va == null || va === '' || isNaN(va), nb = vb == null || vb === '' || isNaN(vb);
        if (na && nb) return 0;
        if (na) return 1;
        if (nb) return -1;
        return (va < vb ? 1 : (va > vb ? -1 : 0)) * dir;
      });
    }
    S.view = out;
  };

  const paintEtfTabs = () => {
    const d = S.etf || {}, cats = d.cats || [], cur = S.etfCat || ETF_ALL;
    const keys = [ETF_ALL].concat(cats.map((x) => x.key));
    const nOf = (k) => (k === ETF_ALL ? ((d.stats || {}).rows || 0) : (((cats.find((x) => x.key === k) || {}).n) || 0));
    const html = keys.map((k) => '<button type="button" class="sel-tab'
      + (k === cur ? ' on' : '') + '" data-etfcat="' + esc(k) + '">' + esc(k)
      + '<span class="n">' + nOf(k) + '</span></button>').join('');
    if (S.html.etfTabs !== html) { S.html.etfTabs = html; S.el.tabs.innerHTML = html; }
  };

  const paintEtfFilterBar = () => {
    const fbar = S.el.fbar;
    if (!fbar) return;
    const all = etfRowsAll(), sigN = all.filter((r) => (r.badges || []).length > 0).length;
    const b1N = all.filter(hasB1Signal).length, sig = S.etfSigOnly || '';
    const minNum = isFinite(Number(S.etfMin)) ? Number(S.etfMin) : 0, query = String(S.etfQuery || '');
    const searchInp = fbar.querySelector('[data-etf-search]'), minInp = fbar.querySelector('[data-etfmin]');
    if (!searchInp || !minInp) {
      fbar.innerHTML = '<div class="sel-fgrp"><div class="sel-seg" role="group" aria-label="ETF 信号筛选">'
        + '<span class="sel-seg-lbl">信号</span>'
        + '<button type="button" class="sel-seg-btn' + (sig === '' ? ' on' : '') + '" data-etfsig="">全部ETF</button>'
        + '<button type="button" class="sel-seg-btn' + (sig === 'all' ? ' on' : '')
        + '" data-etfsig="all" title="只看当日命中买点信号的 ETF（B1/B2/B3/单针/砖形图）">含买点 <b data-etf-sign>' + sigN + '</b></button>'
        + '<button type="button" class="sel-seg-btn' + (sig === 'b1' ? ' on' : '')
        + '" data-etfsig="b1" title="只看 B1 低位买点（B1 黄/白 + 砖首转强）">仅B1低位 <b data-etf-b1n>' + b1N + '</b></button>'
        + '</div></div><span class="sel-fsep" aria-hidden="true"></span>'
        + '<div class="sel-fgrp"><span class="sel-sub">成交额</span><div class="sel-presets">'
        + ETF_MIN_PRESETS.map((p) => '<button type="button" class="sel-preset'
          + (Math.abs(minNum - p.val) < 1e-9 ? ' on' : '')
          + '" data-etfmin-preset="' + p.val + '">' + p.label + '</button>').join('')
        + '</div><input class="sel-inp" type="number" step="0.5" min="0" data-etfmin value="'
        + esc(String(minNum)) + '" aria-label="ETF 成交额下限" title="只显示当日成交额 ≥ 该值的 ETF（亿）">'
        + '<span class="sel-sub">亿</span></div>'
        + '<div class="sel-fgrp-end"><div class="sel-search-wrap">'
        + '<input class="sel-search-inp" type="text" data-etf-search placeholder="搜代码/名称/分类" value="'
        + esc(query) + '" aria-label="搜索 ETF">'
        + '<button type="button" class="sel-search-clr" data-act="etf-search-clear" title="清空搜索"'
        + (query ? '' : ' hidden') + '>×</button></div></div>';
      return;
    }
    const activeEl = (typeof document !== 'undefined') ? document.activeElement : null;
    fbar.querySelectorAll('[data-etfsig]').forEach((b) => {
      b.classList.toggle('on', (b.getAttribute('data-etfsig') || '') === sig);
    });
    const sigEl = fbar.querySelector('[data-etf-sign]'), b1El = fbar.querySelector('[data-etf-b1n]');
    if (sigEl && sigEl.textContent !== String(sigN)) sigEl.textContent = String(sigN);
    if (b1El && b1El.textContent !== String(b1N)) b1El.textContent = String(b1N);
    fbar.querySelectorAll('[data-etfmin-preset]').forEach((b) => {
      const pv = parseFloat(b.getAttribute('data-etfmin-preset'));
      b.classList.toggle('on', isFinite(pv) && Math.abs(minNum - pv) < 1e-9);
    });
    if (activeEl !== minInp && minInp.value !== String(minNum)) minInp.value = String(minNum);
    if (activeEl !== searchInp && searchInp.value !== query) searchInp.value = query;
    const clrBtn = fbar.querySelector('[data-act="etf-search-clear"]');
    if (clrBtn) clrBtn.hidden = !query;
  };

  const etfActiveTags = () => {
    const tags = [];
    const add = (key, label) => tags.push('<span class="sel-atag">' + esc(label)
      + '<button type="button" class="sel-atag-x" data-clear-etf="' + key + '" title="清除此筛选">×</button></span>');
    if (S.etfCat && S.etfCat !== ETF_ALL) add('cat', '分类: ' + S.etfCat);
    if (S.etfSigOnly === 'all') add('sig', '信号: 含买点');
    else if (S.etfSigOnly === 'b1') add('sig', '信号: 仅B1低位');
    const min = Number(S.etfMin);
    if (isFinite(min) && min > 0) add('min', '成交额 ≥' + min + '亿');
    const q = String(S.etfQuery || '').trim();
    if (q) add('query', '搜: ' + q);
    return tags;
  };

  const paintEtfStat = () => {
    const d = S.etf || {}, all = etfRowsAll().length, shown = S.view.length, tags = etfActiveTags();
    let s = '<span>ETF 快照 <b>' + esc(d.date || '—') + '</b> · 全量 <b>' + all
      + '</b> → 显示 <b>' + shown + '</b> 只' + (shown !== all ? '（滤除 ' + (all - shown) + '）' : '') + '</span>';
    if (tags.length) s += '<span class="sel-atags">' + tags.join('') + '</span>';
    const meta = [];
    const lb = liveBadgeHtml(S);
    if (lb) meta.push(lb);
    if (d.generated_at) meta.push('生成 ' + esc(d.generated_at));
    if (S.viewMode === 'list' && shown >= 2) {
      meta.push('<button type="button" class="sel-mini" data-act="open-kline-pool" title="打开 K 线并透传当前筛选列表">并列 K线 (' + shown + ')</button>');
    }
    if (meta.length) s += '<span class="sel-stat-meta">' + meta.join(' · ') + '</span>';
    if (S.html.stat !== s) { S.html.stat = s; S.el.stat.innerHTML = s; }
  };

  const emptyEtfHtml = () => {
    const all = etfRowsAll().length;
    if (!all) return '<div class="sel-empty-box"><span>ETF 快照未加载（点一下顶部的「ETF」重试）。</span></div>';
    const conds = [];
    if (S.etfCat && S.etfCat !== ETF_ALL) conds.push('分类 ' + S.etfCat);
    if (S.etfSigOnly === 'all') conds.push('含买点');
    else if (S.etfSigOnly === 'b1') conds.push('仅B1低位');
    if (isFinite(Number(S.etfMin)) && Number(S.etfMin) > 0) conds.push('成交额 ≥ ' + S.etfMin + ' 亿');
    if (String(S.etfQuery || '').trim()) conds.push('关键词「' + String(S.etfQuery).trim() + '」');
    const btn = conds.length ? '<button type="button" class="sel-mini" data-clear-etf="all">重置筛选</button>' : '';
    return '<div class="sel-empty-box"><span>当前筛选下无 ETF（全量 ' + all + ' 只'
      + (conds.length ? ' · ' + esc(conds.join(' · ')) : '') + '）。</span>' + btn + '</div>';
  };

  const paintEtfSnapshot = () => {
    const d = S.etf;
    if (!d) return;
    if (!d.ok) { setStatus('⚠ ' + (d.error || 'ETF 快照不可用'), 'err'); return; }
    const dt = new Date(), ymd = dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
    const dnum = Number(String(d.date || '').replace(/-/g, ''));
    setStatus('', 'ok');
    if (dnum && dnum < ymd) {
      S.el.note.hidden = false;
      S.el.note.textContent = 'ETF 快照为 ' + (d.date || '—') + ' 收盘口径（盘后链 etf_snapshot 每日 16:50 前后覆盖）；今日收盘后会自动变成今天的。';
    } else S.el.note.hidden = true;
  };

  const paintEtfRows = () => {
    S.html.range = null;
    paintRows();
    if (!S.view.length) {
      const html = emptyEtfHtml();
      if (S.html.empty !== html) { S.html.empty = html; S.el.rows.innerHTML = html; }
      S.el.rows.style.paddingTop = '';
      S.el.rows.style.paddingBottom = '';
      S.html.rowsH = 'auto'; S.el.rows.style.height = 'auto';
    }
    if (S.kickLive) S.kickLive();
  };

  const repaintEtf = () => {
    paintEtfTabs(); computeEtfView(); paintEtfFilterBar();
    if (paintSortBar) paintSortBar(COLS_ETF);
    paintEtfStat(); paintEtfRows();
  };
  const renderAllEtf = () => {
    if (S.el.regime) { S.el.regime.hidden = true; S.el.regime.textContent = ''; S.html.regime = ''; }
    paintTop(); paintEtfTabs(); computeEtfView(); paintEtfFilterBar();
    paintEtfSnapshot();
    if (paintSortBar) paintSortBar(COLS_ETF);
    paintHead(COLS_ETF); paintEtfStat(); paintEtfRows();
  };

  const loadEtf = async (force) => {
    if (!S.alive || S.etfLoading || (S.etf && !force)) return;
    S.etfLoading = true; S.html = Object.create(null);
    S.el.fbar.textContent = 'ETF 数据加载中…';
    S.el.rows.innerHTML = '<div class="sel-hint">ETF 快照加载中（1,500+ 只）…</div>';
    S.html.rowsH = 'auto'; S.el.rows.style.height = 'auto';
    try {
      const d = await api.get('/api/selection_etf').catch((e) => ({ __error: errText(e) }));
      if (!S.alive) return;
      S.etf = (d && !d.__error) ? d : { ok: false, rows: [], cats: [], error: (d || {}).__error || '空响应' };
      S.livePct = Object.create(null);
      S.html = Object.create(null); S.el.vp.scrollTop = 0;
      if (isEtf()) { syncLiveMeta(S, S.etf); renderAllEtf(); }
    } finally { S.etfLoading = false; }
  };

  const switchMode = (mode) => {
    const next = (mode === 'etf') ? 'etf' : 'stock';
    if (next === S.mode) return;
    S.mode = next;
    try { localStorage.setItem(LS_MODE, next); } catch (e) { /* 忽略 */ }
    if (typeof S.closeLiveMenu === 'function') S.closeLiveMenu();
    S.html = Object.create(null); S.sort = { key: null, dir: 1 }; S.panel = ''; S.view = [];
    S.el.fbar.textContent = ''; S.el.panels.textContent = ''; S.el.panels.hidden = true;
    S.el.vp.scrollTop = 0; S.el.note.hidden = true; setStatus('', 'ok');
    if (next === 'etf') { if (!S.etf) loadEtf(); else { syncLiveMeta(S, S.etf); renderAllEtf(); } }
    else if (S.data) { syncLiveMeta(S, S.data); renderAll(); }
    else load();
  };

  const handleEtfClick = (target) => {
    if (!target || !target.closest) return false;
    const ec = target.closest('[data-etfcat]');
    if (ec) {
      const k = ec.getAttribute('data-etfcat');
      if (k && k !== S.etfCat) { S.etfCat = k; S.el.vp.scrollTop = 0; repaintEtf(); }
      return true;
    }
    const sg = target.closest('[data-etfsig]');
    if (sg) {
      const k = sg.getAttribute('data-etfsig') || '';
      if (S.etfSigOnly !== k) { S.etfSigOnly = k; S.el.vp.scrollTop = 0; repaintEtf(); }
      return true;
    }
    const mp = target.closest('[data-etfmin-preset]');
    if (mp) {
      const v = parseFloat(mp.getAttribute('data-etfmin-preset'));
      S.etfMin = (isFinite(v) && v >= 0) ? v : 0; S.el.vp.scrollTop = 0; repaintEtf();
      return true;
    }
    const clr = target.closest('[data-act="etf-search-clear"]');
    if (clr) {
      S.etfQuery = '';
      const inp = S.el.fbar && S.el.fbar.querySelector('[data-etf-search]');
      if (inp) { inp.value = ''; inp.focus(); }
      S.el.vp.scrollTop = 0; repaintEtf();
      return true;
    }
    const cf = target.closest('[data-clear-etf]');
    if (cf) {
      const w = cf.getAttribute('data-clear-etf');
      if (w === 'all') { S.etfCat = ETF_ALL; S.etfMin = 0; S.etfSigOnly = ''; S.etfQuery = ''; }
      else if (w === 'cat') S.etfCat = ETF_ALL; else if (w === 'min') S.etfMin = 0;
      else if (w === 'sig') S.etfSigOnly = ''; else if (w === 'query') S.etfQuery = '';
      S.el.vp.scrollTop = 0; repaintEtf();
      return true;
    }
    return false;
  };

  const handleEtfInput = (target) => {
    if (!target || !target.getAttribute) return false;
    if (target.getAttribute('data-etf-search') != null) {
      S.etfQuery = String(target.value || ''); S.el.vp.scrollTop = 0; repaintEtf();
      return true;
    }
    if (target.getAttribute('data-etfmin') != null) {
      const raw = String(target.value || '').trim();
      if (raw === '') S.etfMin = 0;
      else { const v = parseFloat(raw); if (!isFinite(v) || v < 0) return true; S.etfMin = v; }
      S.el.vp.scrollTop = 0; repaintEtf();
      return true;
    }
    return false;
  };

  S.paintEtfStat = paintEtfStat;
  return {
    isEtf, rowHtmlEtf, repaintEtf, renderAllEtf, loadEtf, switchMode,
    handleEtfClick, handleEtfInput,
  };
}
