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

function kTsPlayable(ts) {
  const s = ts == null ? '' : String(ts).trim();
  return Boolean(s && (/^\d{6}\.(SH|SZ|BJ)$/.test(s) || /^[023569]\d{5}$/.test(s)));
}

function makeKName(text, code, openName) {
  const span = document.createElement('span');
  const nm = openName || text;
  span.className = 'k-name';
  span.setAttribute('data-open-kline', code);
  if (nm) span.setAttribute('data-open-name', nm);
  span.setAttribute('title', `${nm && nm !== code ? nm + ' · ' : ''}${code} · 点击看 K 线`);
  span.textContent = text;
  return span;
}

function wireInlineCodeText(el) {
  if (!el || el.classList.contains('k-name') || el.querySelector('.k-name, a, button, code, pre')) return 0;
  const raw = (el.textContent || '').trim();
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
  el.innerHTML = '';
  el.append(frag);
  return count;
}

export function wireTableKNames(scope) {
  if (!scope || !scope.querySelectorAll) return 0;
  const hasCn = (s) => /[\u4e00-\u9fa5]/.test(s);
  let n = 0;
  scope.querySelectorAll('table').forEach((tbl) => {
    const thRow = tbl.querySelector('thead tr') || tbl.querySelector('tr');
    const headers = thRow ? Array.from(thRow.children).map((c) => (c.textContent || '').trim()) : [];
    const isNameCol = (idx) => Boolean(headers[idx] && NAME_COL_RE.test(headers[idx]) && !NON_NAME_COL_RE.test(headers[idx]) && !/代码/.test(headers[idx]));
    const isNonNameCol = (idx) => Boolean(headers[idx] && NON_NAME_COL_RE.test(headers[idx]));
    tbl.querySelectorAll('tr').forEach((tr) => {
      const tds = Array.from(tr.children).filter((td) => td.tagName === 'TD');
      if (!tds.length) return;
      const codeAt = {};
      tds.forEach((td, i) => {
        if (td.classList.contains('k-name') || td.querySelector('.k-name')) return;
        const t = (td.textContent || '').trim();
        if (kTsPlayable(t)) codeAt[i] = t;
      });
      tds.forEach((td, i) => {
        if (td.classList.contains('k-name') || td.querySelector('.k-name')) return;
        const raw = (td.textContent || '').trim();
        if (!raw) return;
        if (codeAt[i]) {
          const candIdx = [i - 1, i + 1].filter((j) => tds[j] && !tds[j].classList.contains('k-name') && !tds[j].querySelector('.k-name') && hasCn((tds[j].textContent || '').trim()));
          const nmIdx = candIdx.find(isNameCol) ?? candIdx.find((j) => !isNonNameCol(j));
          let resolvedName = '';
          if (nmIdx !== undefined) {
            resolvedName = (tds[nmIdx].textContent || '').trim();
            tds[nmIdx].innerHTML = '';
            tds[nmIdx].append(makeKName(resolvedName, codeAt[i], resolvedName));
            n += 1;
          }
          td.innerHTML = '';
          td.append(makeKName(codeAt[i], codeAt[i], resolvedName || codeAt[i]));
          n += 1;
          return;
        }
        const hitN = wireInlineCodeText(td);
        if (hitN > 0) { n += hitN; return; }
        const m = raw.match(/(?:^|\s)(\d{6}(?:\.[A-Z]{2})?)(?:\s|$)/);
        if (!m || !kTsPlayable(m[1])) return;
        const name = raw.replace(m[0], ' ').trim();
        if (!name) return;
        td.innerHTML = '';
        td.append(makeKName(name, m[1], name));
        n += 1;
      });
    });
  });
  scope.querySelectorAll('.rv-paper .doc li, .rv-paper .doc p, .rv-md li, .rv-md p').forEach((el) => { n += wireInlineCodeText(el); });
  return n;
}

function buildPaperToc(scope) {
  const nav = scope && scope.querySelector('.rv-paper-toc'), doc = scope && scope.querySelector('.rv-paper .doc');
  if (!nav || !doc) return;
  const items = [];
  const hero = doc.querySelector('.rvp-hero');
  if (hero) { hero.setAttribute('data-rvsec', '0'); items.push('核心结论'); }
  doc.querySelectorAll('section.sec').forEach((sec) => {
    const h = sec.querySelector('h2.sec-h');
    if (!h) return;
    const num = ((h.querySelector('.s-num') || {}).textContent || '').trim();
    const ttl = ((h.querySelector('.s-t') || {}).textContent || '').trim();
    if (!ttl) return;
    const clean = ttl.replace(/[（(][\s\S]*$/, '').replace(/[·\-—].*$/, '').trim();
    sec.setAttribute('data-rvsec', String(items.length));
    items.push(num ? `${num} ${clean.slice(0, 4)}` : clean.slice(0, 4));
  });
  nav.hidden = items.length < 3;
  if (!nav.hidden) nav.innerHTML = items.map((lb, i) => `<button type="button" class="rv-paper-toc-btn" data-rvjump="${i}">${esc(lb)}</button>`).join('');
}

const CSS_INLINE_COLOR = [
  '#panel-review .rv-md span[style*="#c0392b"] { color:#FF6B6B !important; }',
  '#panel-review .rv-md span[style*="#d9a62e"] { color:var(--rv-amber) !important; }',
  '#panel-review .rv-md span[style*="#4A6B4A"] { color:var(--down) !important; }',
  '#panel-review .rv-md span[style*="#888"] { color:var(--rv-ink3) !important; }',
  '#panel-review .rv-md span[style*="#bbb"] { color:var(--rv-ink3) !important; }',
];
ensureReviewCss(CSS_INLINE_COLOR.concat(CSS_CRAFT));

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
      const api = ctx.api;
      const args = (ctx && ctx.card && ctx.card.args) || {};
      let urlSixDate = '';
      try { urlSixDate = new URLSearchParams(location.search).get('sixdate') || ''; } catch (_) { /* ignore */ }
      const S = {
        alive: true, loading: false,
        view: ['paper', 'doc', 'six', 'penetration'].includes(args.view) ? args.view : 'paper',
        sixFocus: args.cell || '', sixDate: args.date || urlSixDate || '',
        data: null, ledger: null, ledgerOpen: false, pen: null,
        html: Object.create(null), el: {}, themeObs: null,
      };
      this._rv = S;

      const div = (cls, text) => {
        const d = Object.assign(document.createElement('div'), cls ? { className: cls } : {});
        if (text != null) d.textContent = text;
        return d;
      };
      const wrap = div('rv-card-root');
      wrap.id = 'panel-review';
      const head = div('rv-card-hd'), vtabs = div('rv-vtabs'), gap = div('rv-sp-gap');
      const btnAi = Object.assign(document.createElement('button'), {
        type: 'button', className: 'rv-btn', textContent: '✨ AI 复盘 / 提示词',
        title: '一键调用 API 生成今日复盘，或复制提示词与契约 Skill 给 Workbuddy 等 Agent',
      });
      btnAi.addEventListener('click', () => {
        try { document.dispatchEvent(new CustomEvent('panel:open-ai-review', { detail: { source: 'review', date: (S.data && S.data.date) || '' }, bubbles: true, cancelable: true })); } catch (_) { /* ignore */ }
      });
      const btnReload = Object.assign(document.createElement('button'), { type: 'button', className: 'rv-btn', textContent: '刷新' });
      btnReload.addEventListener('click', async () => {
        await load(true);
        try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: '✓ 复盘已刷新' })); } catch (_) { /* ignore */ }
      });
      head.append(vtabs, gap, btnAi, btnReload);

      const status = div('rv-err'), note = div('rv-note-line'), ledgerBar = div('rv-ledger-bar'), body = div('rv-card-body');
      status.hidden = note.hidden = ledgerBar.hidden = true;
      const foot = div('rv-src-foot', '数据源：本地复盘纸面版 · 文档版 · 板块六格 · 判断台账。本卡只读，零写盘；点击个股名可直达当日历史分时与 K 线。');
      wrap.append(head, status, note, ledgerBar, body, foot);
      root.append(wrap);
      S.el = { head, vtabs, status, note, ledgerBar, body };

      const setHtml = (el, html, key) => {
        if (!el) return;
        if (S.html[key] === html) return;
        S.html[key] = html;
        el.innerHTML = html;
        try { wireTableKNames(el); } catch (_) { /* ignore */ }
      };
      const setBanner = (el, text) => { if (!el) return; el.hidden = !text; el.textContent = text || ''; };
      const setStatus = (t) => setBanner(S.el.status, t);
      const setNote = (t) => setBanner(S.el.note, t);
      const renderHead = () => setHtml(S.el.vtabs, VIEWS.map(([k, lb]) =>
        `<button type="button" class="rv-vpill${S.view === k ? ' active' : ''}" data-rvview="${k}" role="tab" aria-selected="${S.view === k}">${lb}</button>`
      ).join(''), 'vtabs');

      const renderPaper = async () => {
        let p = null;
        try { const j = await api.get('/api/review.md?paper=1'); if (j && j.paper === true && !j.degraded && j.html) p = j; } catch (_) { /* fallback */ }
        if (!p) return { ok: false, why: '纸面版不可用' };
        S.data = p;
        injectPaperCss(p.css || '');
        const key = [p.file || '', p.mtime_ns || '', (p.html || '').length, (p.css || '').length, 'paper'].join('|');
        if (S.html['paper-key'] === key && body.querySelector('.rv-paper')) return { ok: true };
        S.html['paper-key'] = key;
        setHtml(S.el.body, topline(p, '纸面') + '<nav class="rv-paper-toc" aria-label="章节快速跳转" hidden></nav>'
          + `<div class="rv-paper"><div class="sheet">${p.masthead || ''}<main class="doc">${p.html || ''}</main>${p.footer || ''}</div></div>`, 'paper');
        buildPaperToc(S.el.body);
        setNote('');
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
        const key = [d.file || '', d.mtime_ns || '', html.length, theme].join('|');
        if (S.html['doc-key'] === key && body.querySelector('.rv-md')) return { ok: true };
        S.html['doc-key'] = key;
        const deg = d.degraded ? `<div class="warning"><p>⚠ 复盘渲染降级：${esc(d.error || '渲染失败')}（显示上一份成功内容）</p></div>` : '';
        setHtml(S.el.body, `${topline(d, '文档')}${deg}<div class="rv-md">${html}${chartsHtml(d.charts)}</div>`, 'doc');
        setNote('');
        return { ok: true };
      };

      const renderSix = async () => {
        const want = S.sixDate || (S.data && (S.data.date || (S.data.meta || {}).trade_date)) || null;
        let d = null, usedWant = false, detail = '';
        try {
          d = await api.get('/api/review_six.json' + (want ? '?date=' + encodeURIComponent(want) : ''));
          usedWant = !!want;
        } catch (e) {
          detail = ((e && e.payload) || {}).detail || errText(e);
          if (want) {
            try { d = await api.get('/api/review_six.json'); } catch (e2) { d = null; detail = ((e2 && e2.payload) || {}).detail || errText(e2) || detail; }
          }
        }
        if (!d) {
          setStatus(''); setNote('');
          setHtml(S.el.body, guideHtml('六格产物没生成', detail, '六格只读 data/panel 下的产物，面板不自己算、也不拿旧日期顶替；生成后点右上「刷新」。'), 'six-miss');
          return { ok: true };
        }
        const meta = d.meta || {}, key = [meta.target_date, (d.cells || []).length, meta.generated_at || ''].join('|');
        if (S.html['six-key'] === key && body.querySelector('.rv-six')) return { ok: true };
        S.html['six-key'] = key;
        const calTxt = meta.caliber_note ? `${meta.caliber_note}（非活跃市值口径）` : '1日/5日份额变动（百分点）· 板块指数涨跌（%）';
        const top = `<div class="src rv-topline">六格产物: ${esc(meta.target_date || '—')} ｜ 生成: ${esc(meta.generated_at || '—')} ｜ 口径: ${esc(calTxt)} ｜ 源: ${esc(Object.keys(meta.sources || {}).join(' / ') || '—')}</div>`;
        setHtml(S.el.body, `${top}<div class="rv-six"><div class="rv-six-head"><b>${esc(d.headline || fallbackHeadline(d))}</b></div>${sixTempBar(d)}`
          + `<div class="rv-six-grid">${(d.cells || []).map(sixCard).join('')}</div>`
          + `<div class="rv-note">数据源：data/panel/review_six_cells_${esc(String(meta.target_date || '').replace(/-/g, ''))}.json（生成器 tools/review_six_build.py）。每格「依据」由数据层生成，动作字段由夏天写入，未写时显示「待填」。</div></div>`, 'six');
        setNote(usedWant && want && meta.target_date && meta.target_date !== want ? `六格产物日期 ${meta.target_date} 与复盘日 ${want} 不一致（已显示产物日期）` : '');
        if (S.sixFocus) {
          const fk = String(S.sixFocus).replace(/[^A-Za-z0-9_]/g, '');
          const target = fk && body.querySelector(`.rv-six-card[data-key="${fk}"]`);
          if (target) {
            try { target.scrollIntoView({ block: 'nearest' }); } catch (_) { /* ignore */ }
            target.classList.add('focus');
            setTimeout(() => { try { target.classList.remove('focus'); } catch (_) { /* ignore */ } }, 1800);
          }
          S.sixFocus = '';
        }
        return { ok: true };
      };

      const renderLedger = () => {
        const box = S.el.ledgerBar, lg = S.ledger;
        if (!box || !lg || !lg.ok) { if (box) box.hidden = true; return; }
        const st = lg.stats_30d || {};
        const rateTxt = st.hit_rate_pct != null ? `${st.hit_rate_pct}%（${st.hit || 0}/${st.closed || 0}）` : '—';
        const curIso = (S.data && S.data.date) || lg.asof || '';
        const showSim = Boolean(lg.has_miss || (curIso && lg.asof && curIso !== lg.asof));
        const headHtml = `<div class="rv-lg-hd"><button type="button" class="rv-lg-toggle" data-rvlg-toggle="1" aria-expanded="${S.ledgerOpen}">🎯 判断台账兑现带 · 近30日命中率 <b>${esc(rateTxt)}</b> · 待验 <b>${lg.pending_count || 0}</b> · 当日核销 <b>${(lg.today_verified || []).length}</b>${S.ledgerOpen ? ' ▴' : ' ▾'}</button>`
          + `<div class="rv-lg-ops"><button type="button" class="rv-lg-btn" data-rvopen="alert.main">🔔 预警台</button>${showSim ? `<button type="button" class="rv-lg-btn" data-rvopen="sim.main" data-rvdate="${esc(curIso)}">⏳ 时光机该日</button>` : ''}</div></div>`;
        let bodyHtml = '';
        if (S.ledgerOpen) {
          const pRows = (lg.pending || []).map((x) => `<li><span class="rv-lg-tag is-pend">待验</span><b>${esc(x.due || '')}</b> ${esc(x.claim || '')} <small>(${esc(x.test || '')})</small></li>`).join('');
          const vRows = (lg.today_verified || []).map((x) => `<li><span class="rv-lg-tag ${x.status === 'hit' ? 'is-hit' : (x.status === 'miss' ? 'is-miss' : 'is-void')}">${esc(x.status === 'hit' ? '命中' : (x.status === 'miss' ? '未中' : '作废'))}</span>${esc(x.claim || '')}${x.actual ? ` <small>实测：${esc(x.actual)}</small>` : ''}</li>`).join('');
          bodyHtml = `<ul class="rv-lg-list">${vRows + pRows || '<li>暂无待验或当日核销记录</li>'}</ul>`;
        }
        box.hidden = false;
        box.innerHTML = headHtml + bodyHtml;
      };

      const fetchLedger = async () => {
        try {
          const dt = (S.data && S.data.date) || S.sixDate || '';
          const res = await api.get('/api/review_ledger.json' + (dt ? '?date=' + encodeURIComponent(dt) : ''));
          if (!S.alive) return;
          S.ledger = res;
          renderLedger();
        } catch (_) { /* ignore */ }
      };

      const destroyPen = () => { if (S.pen) { try { S.pen.destroy(); } catch (_) { /* ignore */ } S.pen = null; } };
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
        if (S.loading) { S.pending = { force: !!force }; return; }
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
              if (view !== S.view) {
                const label = (VIEWS.find((v) => v[0] === view) || [view, view])[1];
                setNote(`已自动回退到「${label}」：${fails.join('；') || '上一级不可用'}`);
              }
              fetchLedger();
              return;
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

      const onWinCaptureClick = (ev) => {
        if (!S.alive || ev.defaultPrevented) return;
        if (typeof window !== 'undefined' && window.__v2Note && typeof window.__v2Note.isOn === 'function' && window.__v2Note.isOn()) return;
        const t = ev.target, kn = t && t.closest && wrap.contains(t) && t.closest('[data-open-kline]');
        if (!kn) return;
        const code = (kn.getAttribute('data-open-kline') || '').trim();
        const name = kn.getAttribute('data-open-name') || (kn.textContent || '').trim();
        const date8 = String((S.data && S.data.date) || '').replace(/-/g, '').slice(0, 8);
        if (!code || !/^\d{8}$/.test(date8)) return;
        ev.stopPropagation();
        try { kn.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code, name, intradayDate: date8 }, bubbles: true, cancelable: true })); } catch (_) { /* ignore */ }
      };
      if (typeof window !== 'undefined') { window.addEventListener('click', onWinCaptureClick, true); S.winClick = onWinCaptureClick; }
      const onAiGenerated = () => { if (!S.alive) return; destroyPen(); S.view = 'paper'; S.html = Object.create(null); load(true); };
      document.addEventListener('panel:review-generated', onAiGenerated);
      S.onAiGenerated = onAiGenerated;

      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        let el;
        if (t.closest('[data-rv-open-ai]')) {
          try { document.dispatchEvent(new CustomEvent('panel:open-ai-review', { detail: { source: 'review-empty', date: S.sixDate || '' }, bubbles: true, cancelable: true })); } catch (_) { /* ignore */ }
          return;
        }
        if (t.closest('[data-rvlg-toggle]')) { S.ledgerOpen = !S.ledgerOpen; return renderLedger(); }
        if ((el = t.closest('[data-rvopen]'))) {
          const cardId = el.getAttribute('data-rvopen'), dIso = el.getAttribute('data-rvdate') || '';
          try { document.dispatchEvent(new CustomEvent('panel:open-card', { detail: dIso ? { cardId, ctx: { date: dIso } } : { cardId } })); } catch (_) { /* ignore */ }
          return;
        }
        if ((el = t.closest('[data-open-kline]'))) {
          const code = el.getAttribute('data-open-kline') || '', name = el.getAttribute('data-open-name') || (el.textContent || '').trim();
          const date8 = String((S.data && S.data.date) || '').replace(/-/g, '').slice(0, 8);
          if (code) {
            ev.stopPropagation();
            try { document.dispatchEvent(new CustomEvent('panel:open-kline', { detail: /^\d{8}$/.test(date8) ? { code, name, intradayDate: date8 } : { code, name } })); } catch (_) { /* ignore */ }
          }
          return;
        }
        if ((el = t.closest('[data-rvview]'))) {
          const next = el.getAttribute('data-rvview');
          if (next === S.view) return;
          if (S.view === 'penetration') destroyPen();
          S.view = next; S.html = Object.create(null); body.textContent = ''; load(true);
          return;
        }
        if ((el = t.closest('[data-rvjump]'))) {
          const target = body.querySelectorAll('.rv-paper .doc [data-rvsec]')[Number(el.getAttribute('data-rvjump'))];
          if (target && target.scrollIntoView) {
            const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
            target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
          }
        }
      });

      if (typeof MutationObserver !== 'undefined' && document.documentElement) {
        try {
          S.themeObs = new MutationObserver(() => { if (S.alive && S.view === 'doc') { S.html = Object.create(null); load(true); } });
          S.themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        } catch (_) { /* ignore */ }
      }
      await load(false);
    },

    async unmount() {
      const S = this._rv;
      if (!S) return;
      S.alive = false;
      if (S.winClick && typeof window !== 'undefined') try { window.removeEventListener('click', S.winClick, true); } catch (_) { /* ignore */ }
      if (S.onAiGenerated) try { document.removeEventListener('panel:review-generated', S.onAiGenerated); } catch (_) { /* ignore */ }
      if (S.themeObs) try { S.themeObs.disconnect(); } catch (_) { /* ignore */ }
      if (S.pen) { try { S.pen.destroy(); } catch (_) { /* ignore */ } S.pen = null; }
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
