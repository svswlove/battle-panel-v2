// 复盘卡片 · 前端（纸面 / 文档 v6 / 六格 / 龙队穿透）。
import { esc, errText } from '/web/shared/format.js';
import { createDragonPenetration } from '/web/shared/dragon_penetration.js';
import { STYLE_ID, ensureReviewCss } from './frontend/css.js';
import { CSS_CRAFT } from './frontend/craft_css.js';
import {
  guideHtml, curTheme, chartsHtml,
  toplineHtml as topline, injectPaperCss, sixCard, fallbackHeadline, sixTempBar,
} from './frontend/views.js';

const PAPER_CSS_ID = 'review-paper-css';
const VIEWS = [['paper', '纸面'], ['doc', '文档'], ['six', '六格'], ['penetration', '龙队穿透']];
const NAME_COL_RE = /标的|名称|简称|个股|股票|龙头|核心|代表|领涨/;
const NON_NAME_COL_RE = /行业|板块|概念|赛道|主线|信号|触发|动作|阶段|催化|逻辑|备注|原因|点评|评级|状态|方向|归因|结论|仓位/;
const INLINE_STK_RE = /([\u4e00-\u9fa5A-Za-z*][\u4e00-\u9fa5A-Za-z0-9*]{1,9})\s*[（(\[【/\s]\s*([023569]\d{5}(?:\.(?:SH|SZ|BJ))?)\s*[）)\]】]?/g;
const CSS_INLINE_COLOR = [
  '#panel-review .rv-md span[style*="#c0392b"] { color:#FF6B6B !important; }',
  '#panel-review .rv-md span[style*="#d9a62e"] { color:var(--rv-amber) !important; }',
  '#panel-review .rv-md span[style*="#4A6B4A"] { color:var(--down) !important; }',
  '#panel-review .rv-md span[style*="#888"] { color:var(--rv-ink3) !important; }',
  '#panel-review .rv-md span[style*="#bbb"] { color:var(--rv-ink3) !important; }',
];
ensureReviewCss(CSS_INLINE_COLOR.concat(CSS_CRAFT));

const safe = (fn) => { try { return fn(); } catch (_) { return undefined; } };
const emit = (target, name, detail, opts = {}) => safe(() => target.dispatchEvent(new CustomEvent(name, { detail, ...opts })));
const kTsPlayable = (ts) => Boolean(ts != null && (/^\d{6}\.(SH|SZ|BJ)$/.test(String(ts).trim()) || /^[023569]\d{5}$/.test(String(ts).trim())));

function makeKName(text, code, openName) {
  const span = Object.assign(document.createElement('span'), { className: 'k-name', textContent: text }), nm = openName || text;
  span.setAttribute('data-open-kline', code);
  if (nm) span.setAttribute('data-open-name', nm);
  span.setAttribute('title', `${nm && nm !== code ? `${nm} · ` : ''}${code} · 点击看 K 线`);
  return span;
}

function wireInlineCodeText(el) {
  const raw = el && !el.classList.contains('k-name') && !el.querySelector('.k-name, a, button, code, pre') ? (el.textContent || '').trim() : '';
  if (!raw || !/[023569]\d{5}/.test(raw)) return 0;
  INLINE_STK_RE.lastIndex = 0;
  let m, last = 0, count = 0;
  const frag = document.createDocumentFragment();
  while ((m = INLINE_STK_RE.exec(raw)) !== null) {
    const nm = (m[1] || '').trim(), code = (m[2] || '').trim();
    if (!nm || !kTsPlayable(code) || !/[\u4e00-\u9fa5]/.test(nm)) continue;
    if (m.index > last) frag.append(document.createTextNode(raw.slice(last, m.index)));
    frag.append(makeKName(m[0], code, nm));
    last = m.index + m[0].length;
    count += 1;
  }
  if (!count) return 0;
  if (last < raw.length) frag.append(document.createTextNode(raw.slice(last)));
  el.replaceChildren(frag);
  return count;
}

export function wireTableKNames(scope) {
  if (!scope || !scope.querySelectorAll) return 0;
  const skip = (td) => td.classList.contains('k-name') || td.querySelector('.k-name');
  let n = 0;
  scope.querySelectorAll('table').forEach((tbl) => {
    const thRow = tbl.querySelector('thead tr') || tbl.querySelector('tr');
    const hdrs = thRow ? Array.from(thRow.children, (c) => (c.textContent || '').trim()) : [];
    const isName = (i) => Boolean(hdrs[i] && NAME_COL_RE.test(hdrs[i]) && !NON_NAME_COL_RE.test(hdrs[i]) && !/代码/.test(hdrs[i]));
    tbl.querySelectorAll('tr').forEach((tr) => {
      const tds = Array.from(tr.children).filter((td) => td.tagName === 'TD'), codeAt = {};
      tds.forEach((td, i) => { const t = (td.textContent || '').trim(); if (!skip(td) && kTsPlayable(t)) codeAt[i] = t; });
      tds.forEach((td, i) => {
        const raw = skip(td) ? '' : (td.textContent || '').trim();
        if (!raw) return;
        if (codeAt[i]) {
          const cands = [i - 1, i + 1].filter((j) => tds[j] && !skip(tds[j]) && /[\u4e00-\u9fa5]/.test((tds[j].textContent || '').trim()));
          const nmIdx = cands.find(isName) ?? cands.find((j) => !(hdrs[j] && NON_NAME_COL_RE.test(hdrs[j])));
          const nm = nmIdx !== undefined ? (tds[nmIdx].textContent || '').trim() : '';
          if (nmIdx !== undefined) { tds[nmIdx].replaceChildren(makeKName(nm, codeAt[i], nm)); n += 1; }
          td.replaceChildren(makeKName(codeAt[i], codeAt[i], nm || codeAt[i]));
          return void (n += 1);
        }
        const hitN = wireInlineCodeText(td);
        if (hitN > 0) return void (n += hitN);
        const m = raw.match(/(?:^|\s)(\d{6}(?:\.[A-Z]{2})?)(?:\s|$)/);
        const name = m && kTsPlayable(m[1]) ? raw.replace(m[0], ' ').trim() : '';
        if (name) { td.replaceChildren(makeKName(name, m[1], name)); n += 1; }
      });
    });
  });
  scope.querySelectorAll('.rv-paper .doc li, .rv-paper .doc p, .rv-md li, .rv-md p').forEach((el) => { n += wireInlineCodeText(el); });
  return n;
}

function buildPaperToc(scope) {
  const nav = scope && scope.querySelector('.rv-paper-toc'), doc = scope && scope.querySelector('.rv-paper .doc');
  if (!nav || !doc) return;
  const items = [], hero = doc.querySelector('.rvp-hero');
  if (hero) { hero.setAttribute('data-rvsec', '0'); items.push('核心结论'); }
  doc.querySelectorAll('section.sec').forEach((sec) => {
    const h = sec.querySelector('h2.sec-h'), ttl = h ? ((h.querySelector('.s-t') || {}).textContent || '').trim() : '';
    if (!ttl) return;
    const num = ((h.querySelector('.s-num') || {}).textContent || '').trim();
    const clean = ttl.replace(/[（(][\s\S]*$/, '').replace(/[·\-—].*$/, '').trim().slice(0, 4);
    sec.setAttribute('data-rvsec', String(items.length));
    items.push(num ? `${num} ${clean}` : clean);
  });
  nav.hidden = items.length < 3;
  if (!nav.hidden) nav.innerHTML = items.map((lb, i) => `<button type="button" class="rv-paper-toc-btn" data-rvjump="${i}">${esc(lb)}</button>`).join('');
}

function convertBlockquotes(html) {
  return String(html || '').replace(
    /<blockquote>\s*<p>(⚠|💡|📊)([\s\S]*?)<\/blockquote>/g,
    (_m, mark, rest) => `<div class="${mark === '⚠' ? 'warning' : 'highlight'}"><p>${mark}${rest}</div>`
  );
}

export default {
  cards: [{
    id: 'review.main', title: '每日复盘', slot: 'main', order: 60,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api, args = (ctx && ctx.card && ctx.card.args) || {};
      const S = {
        alive: true, loading: false,
        view: ['paper', 'doc', 'six', 'penetration'].includes(args.view) ? args.view : 'paper',
        sixFocus: args.cell || '', sixDate: args.date || safe(() => new URLSearchParams(location.search).get('sixdate')) || '',
        data: null, ledger: null, ledgerOpen: false, pen: null, html: Object.create(null), el: {}, themeObs: null,
      };
      this._rv = S;

      const div = (cls, text) => Object.assign(document.createElement('div'), cls ? { className: cls } : {}, text != null ? { textContent: text } : {});
      const btn = (text, title, onClick) => {
        const b = Object.assign(document.createElement('button'), { type: 'button', className: 'rv-btn', textContent: text }, title ? { title } : {});
        b.addEventListener('click', onClick);
        return b;
      };
      const wrap = div('rv-card-root');
      wrap.id = 'panel-review';
      const head = div('rv-card-hd'), vtabs = div('rv-vtabs'), gap = div('rv-sp-gap');
      head.append(
        vtabs, gap,
        btn('✨ AI 复盘 / 提示词', '一键调用 API 生成今日复盘，或复制提示词与契约 Skill 给 Workbuddy 等 Agent',
          () => emit(document, 'panel:open-ai-review', { source: 'review', date: (S.data && S.data.date) || '' }, { bubbles: true, cancelable: true })),
        btn('刷新', '', async () => { await load(true); emit(document, 'panel:toast', '✓ 复盘已刷新'); }),
      );
      const status = div('rv-err'), note = div('rv-note-line'), ledgerBar = div('rv-ledger-bar'), body = div('rv-card-body');
      status.hidden = note.hidden = ledgerBar.hidden = true;
      wrap.append(head, status, note, ledgerBar, body, div('rv-src-foot', '数据源：本地复盘纸面版 · 文档版 · 板块六格 · 判断台账。本卡只读，零写盘；点击个股名可直达当日历史分时与 K 线。'));
      root.append(wrap);
      S.el = { head, vtabs, status, note, ledgerBar, body };

      const setHtml = (el, html, key) => {
        if (!el) return;
        if (S.html[key] === html) return;
        S.html[key] = html;
        el.innerHTML = html;
        safe(() => wireTableKNames(el));
      };
      const setBanner = (el, t) => { if (el) { el.hidden = !t; el.textContent = t || ''; } };
      const setStatus = (t) => setBanner(S.el.status, t), setNote = (t) => setBanner(S.el.note, t);
      const hitCache = (k, val, sel) => { if (S.html[k] === val && body.querySelector(sel)) return true; S.html[k] = val; return false; };
      const renderHead = () => setHtml(S.el.vtabs, VIEWS.map(([k, lb]) =>
        `<button type="button" class="rv-vpill${S.view === k ? ' active' : ''}" data-rvview="${k}" role="tab" aria-selected="${S.view === k}">${lb}</button>`).join(''), 'vtabs');

      const renderPaper = async () => {
        let p = null;
        try { const j = await api.get('/api/review.md?paper=1'); if (j && j.paper === true && !j.degraded && j.html) p = j; } catch (_) {}
        if (!p) return { ok: false, why: '纸面版不可用' };
        S.data = p;
        injectPaperCss(p.css || '');
        if (hitCache('paper-key', [p.file || '', p.mtime_ns || '', (p.html || '').length, (p.css || '').length, 'paper'].join('|'), '.rv-paper')) return { ok: true };
        setHtml(S.el.body, topline(p, '纸面') + '<nav class="rv-paper-toc" aria-label="章节快速跳转" hidden></nav>'
          + `<div class="rv-paper"><div class="sheet">${p.masthead || ''}<main class="doc">${p.html || ''}</main>${p.footer || ''}</div></div>`, 'paper');
        buildPaperToc(S.el.body); setNote('');
        return { ok: true };
      };
      const renderDoc = async () => {
        const theme = curTheme();
        let d = null;
        try { d = await api.get('/api/review.md?theme=' + encodeURIComponent(theme)); } catch (e) {
          const st = e && e.status, payload = (e && e.payload) || {};
          setNote('');
          setHtml(S.el.body, guideHtml(st === 404 ? '复盘 MD 缺失' : '复盘暂不可用', payload.detail || errText(e),
            `面板只读夏天-activity/每日复盘/，不会自己造文件；补齐后点右上「刷新」即可。${st ? `（HTTP ${st}）` : ''}`,
            st === 404 ? '<button type="button" class="rv-btn" data-rv-open-ai="1">✨ 打开 AI 复盘与契约提示词工坊</button>' : ''), 'doc-miss');
          return { ok: true };
        }
        if (!d) return { ok: false, why: '文档数据为空' };
        S.data = d;
        const html = convertBlockquotes(d.html || '');
        if (hitCache('doc-key', [d.file || '', d.mtime_ns || '', html.length, theme].join('|'), '.rv-md')) return { ok: true };
        const deg = d.degraded ? `<div class="warning"><p>⚠ 复盘渲染降级：${esc(d.error || '渲染失败')}（显示上一份成功内容）</p></div>` : '';
        setHtml(S.el.body, `${topline(d, '文档')}${deg}<div class="rv-md">${html}${chartsHtml(d.charts)}</div>`, 'doc');
        setNote('');
        return { ok: true };
      };
      const renderSix = async () => {
        const want = S.sixDate || (S.data && (S.data.date || (S.data.meta || {}).trade_date)) || null;
        let d = null, usedWant = false, detail = '';
        try { d = await api.get('/api/review_six.json' + (want ? '?date=' + encodeURIComponent(want) : '')); usedWant = !!want; } catch (e) {
          detail = ((e && e.payload) || {}).detail || errText(e);
          if (want) try { d = await api.get('/api/review_six.json'); } catch (e2) { detail = ((e2 && e2.payload) || {}).detail || errText(e2) || detail; }
        }
        if (!d) {
          setStatus(''); setNote('');
          setHtml(S.el.body, guideHtml('六格产物没生成', detail, '六格只读 data/panel 下的产物，面板不自己算、也不拿旧日期顶替；生成后点右上「刷新」。'), 'six-miss');
          return { ok: true };
        }
        const meta = d.meta || {};
        if (hitCache('six-key', [meta.target_date, (d.cells || []).length, meta.generated_at || ''].join('|'), '.rv-six')) return { ok: true };
        const calTxt = meta.caliber_note ? `${meta.caliber_note}（非活跃市值口径）` : '1日/5日份额变动（百分点）· 板块指数涨跌（%）';
        const top = `<div class="src rv-topline">六格产物: ${esc(meta.target_date || '—')} ｜ 生成: ${esc(meta.generated_at || '—')} ｜ 口径: ${esc(calTxt)} ｜ 源: ${esc(Object.keys(meta.sources || {}).join(' / ') || '—')}</div>`;
        setHtml(S.el.body, `${top}<div class="rv-six"><div class="rv-six-head"><b>${esc(d.headline || fallbackHeadline(d))}</b></div>${sixTempBar(d)}`
          + `<div class="rv-six-grid">${(d.cells || []).map(sixCard).join('')}</div>`
          + `<div class="rv-note">数据源：data/panel/review_six_cells_${esc(String(meta.target_date || '').replace(/-/g, ''))}.json（生成器 tools/review_six_build.py）。每格「依据」由数据层生成，动作字段由夏天写入，未写时显示「待填」。</div></div>`, 'six');
        setNote(usedWant && want && meta.target_date && meta.target_date !== want ? `六格产物日期 ${meta.target_date} 与复盘日 ${want} 不一致（已显示产物日期）` : '');
        if (S.sixFocus) {
          const fk = String(S.sixFocus).replace(/[^A-Za-z0-9_]/g, ''), target = fk && body.querySelector(`.rv-six-card[data-key="${fk}"]`);
          if (target) { safe(() => target.scrollIntoView({ block: 'nearest' })); target.classList.add('focus'); setTimeout(() => safe(() => target.classList.remove('focus')), 1800); }
          S.sixFocus = '';
        }
        return { ok: true };
      };
      const renderLedger = () => {
        const box = S.el.ledgerBar, lg = S.ledger;
        if (!box || !lg || !lg.ok) return void (box && (box.hidden = true));
        const st = lg.stats_30d || {}, rateTxt = st.hit_rate_pct != null ? `${st.hit_rate_pct}%（${st.hit || 0}/${st.closed || 0}）` : '—';
        const curIso = (S.data && S.data.date) || lg.asof || '', showSim = Boolean(lg.has_miss || (curIso && lg.asof && curIso !== lg.asof));
        const headHtml = `<div class="rv-lg-hd"><button type="button" class="rv-lg-toggle" data-rvlg-toggle="1" aria-expanded="${S.ledgerOpen}">🎯 判断台账兑现带 · 近30日命中率 <b>${esc(rateTxt)}</b> · 待验 <b>${lg.pending_count || 0}</b> · 当日核销 <b>${(lg.today_verified || []).length}</b>${S.ledgerOpen ? ' ▴' : ' ▾'}</button>`
          + `<div class="rv-lg-ops"><button type="button" class="rv-lg-btn" data-rvopen="alert.main">🔔 预警台</button>${showSim ? `<button type="button" class="rv-lg-btn" data-rvopen="sim.main" data-rvdate="${esc(curIso)}">⏳ 时光机该日</button>` : ''}</div></div>`;
        const bodyHtml = !S.ledgerOpen ? '' : `<ul class="rv-lg-list">${
          (lg.today_verified || []).map((x) => `<li><span class="rv-lg-tag ${x.status === 'hit' ? 'is-hit' : (x.status === 'miss' ? 'is-miss' : 'is-void')}">${esc(x.status === 'hit' ? '命中' : (x.status === 'miss' ? '未中' : '作废'))}</span>${esc(x.claim || '')}${x.actual ? ` <small>实测：${esc(x.actual)}</small>` : ''}</li>`).join('')
          + (lg.pending || []).map((x) => `<li><span class="rv-lg-tag is-pend">待验</span><b>${esc(x.due || '')}</b> ${esc(x.claim || '')} <small>(${esc(x.test || '')})</small></li>`).join('')
          || '<li>暂无待验或当日核销记录</li>'
        }</ul>`;
        box.hidden = false; box.innerHTML = headHtml + bodyHtml;
      };
      const fetchLedger = async () => {
        try {
          const dt = (S.data && S.data.date) || S.sixDate || '';
          const res = await api.get('/api/review_ledger.json' + (dt ? '?date=' + encodeURIComponent(dt) : ''));
          if (S.alive) { S.ledger = res; renderLedger(); }
        } catch (_) {}
      };
      const destroyPen = () => { if (S.pen) { safe(() => S.pen.destroy()); S.pen = null; } };
      const renderPenetration = async () => {
        destroyPen(); setStatus(''); setNote(''); S.el.body.textContent = '';
        const host = div('rv-pen-host'); S.el.body.appendChild(host);
        S.pen = createDragonPenetration(host, { api, mode: 'review', reviewDate: S.sixDate || (S.data && (S.data.date || (S.data.meta || {}).trade_date)) || '' });
        await S.pen.load(true);
        return { ok: true };
      };
      const RENDER = { paper: renderPaper, doc: renderDoc, six: renderSix, penetration: renderPenetration };
      const CHAIN = { paper: ['paper', 'doc'], doc: ['doc'], six: ['six'], penetration: ['penetration'] };
      const load = async (force) => {
        if (!S.alive) return;
        if (S.loading) return void (S.pending = { force: !!force });
        S.loading = true;
        if (force) S.html = Object.create(null);
        renderHead(); setStatus('');
        try {
          const fails = [];
          for (const view of (CHAIN[S.view] || CHAIN.doc)) {
            if (!S.alive) return;
            const res = await RENDER[view]();
            if (!S.alive) return;
            if (res && res.ok) {
              if (view !== S.view) setNote(`已自动回退到「${(VIEWS.find((v) => v[0] === view) || [view, view])[1]}」：${fails.join('；') || '上一级不可用'}`);
              return void fetchLedger();
            }
            fails.push((res && res.why) || '不可用');
          }
          setStatus('复盘渲染失败：' + (fails.join('；') || '全部视图不可用'));
          setHtml(S.el.body, `<div class="rv-err">复盘渲染失败：${esc(fails.join('；'))}</div>`, 'allfail');
        } finally {
          S.loading = false;
          if (S.pending) { const p = S.pending; S.pending = null; load(p.force); }
        }
      };
      S.load = load;
      const openKlineEl = (el, requireDate, target, opts) => {
        const code = (el.getAttribute('data-open-kline') || '').trim(), name = el.getAttribute('data-open-name') || (el.textContent || '').trim();
        const date8 = String((S.data && S.data.date) || '').replace(/-/g, '').slice(0, 8), hasDate = /^\d{8}$/.test(date8);
        if (!code || (requireDate && !hasDate)) return false;
        emit(target, 'panel:open-kline', hasDate ? { code, name, intradayDate: date8 } : { code, name }, opts);
        return true;
      };
      const onWinCaptureClick = (ev) => {
        if (!S.alive || ev.defaultPrevented || (typeof window !== 'undefined' && window.__v2Note && window.__v2Note.isOn && window.__v2Note.isOn())) return;
        const kn = ev.target && ev.target.closest && wrap.contains(ev.target) && ev.target.closest('[data-open-kline]');
        if (kn && openKlineEl(kn, true, kn, { bubbles: true, cancelable: true })) ev.stopPropagation();
      };
      if (typeof window !== 'undefined') { window.addEventListener('click', onWinCaptureClick, true); S.winClick = onWinCaptureClick; }
      S.onAiGenerated = () => { if (!S.alive) return; destroyPen(); S.view = 'paper'; S.html = Object.create(null); load(true); };
      document.addEventListener('panel:review-generated', S.onAiGenerated);
      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        let el;
        if (t.closest('[data-rv-open-ai]')) return emit(document, 'panel:open-ai-review', { source: 'review-empty', date: S.sixDate || '' }, { bubbles: true, cancelable: true });
        if (t.closest('[data-rvlg-toggle]')) { S.ledgerOpen = !S.ledgerOpen; return renderLedger(); }
        if ((el = t.closest('[data-rvopen]'))) { const dIso = el.getAttribute('data-rvdate') || '', cardId = el.getAttribute('data-rvopen'); return emit(document, 'panel:open-card', dIso ? { cardId, ctx: { date: dIso } } : { cardId }); }
        if ((el = t.closest('[data-open-kline]'))) return void (openKlineEl(el, false, document) && ev.stopPropagation());
        if ((el = t.closest('[data-rvview]'))) {
          const next = el.getAttribute('data-rvview');
          if (next === S.view) return;
          if (S.view === 'penetration') destroyPen();
          S.view = next; S.html = Object.create(null); body.textContent = ''; return void load(true);
        }
        if ((el = t.closest('[data-rvjump]'))) {
          const target = body.querySelectorAll('.rv-paper .doc [data-rvsec]')[Number(el.getAttribute('data-rvjump'))];
          if (target && target.scrollIntoView) target.scrollIntoView({ behavior: typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
        }
      });
      if (typeof MutationObserver !== 'undefined' && document.documentElement) {
        safe(() => {
          S.themeObs = new MutationObserver(() => { if (S.alive && S.view === 'doc') { S.html = Object.create(null); load(true); } });
          S.themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        });
      }
      await load(false);
    },

    async unmount() {
      const S = this._rv;
      if (!S) return;
      S.alive = false;
      if (S.winClick && typeof window !== 'undefined') safe(() => window.removeEventListener('click', S.winClick, true));
      if (S.onAiGenerated) safe(() => document.removeEventListener('panel:review-generated', S.onAiGenerated));
      if (S.themeObs) safe(() => S.themeObs.disconnect());
      if (S.pen) { safe(() => S.pen.destroy()); S.pen = null; }
      S.html = Object.create(null);
      const paper = document.getElementById(PAPER_CSS_ID);
      if (paper && paper.parentNode) paper.parentNode.removeChild(paper);
      this._rv = null;
    },

    async refresh() { const S = this._rv; if (S && S.alive && !S.loading) await S.load(false); },
    async onSimClockChange(ev) {
      if (!ev || (!ev.dateChanged && !ev.revealChanged)) return;
      const S = this._rv;
      if (S && S.alive) { S.data = null; await S.load(false); }
    },
  }],
};
