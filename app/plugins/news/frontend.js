// 消息卡 · 一屏看完「跟我有关的消息」，其余折叠成计数；零自动轮询，零裸色。
import { ensureCss, lsGet, lsSet, lsGetJson, lsSetJson } from '/web/shared/dom.js';
import { esc } from '/web/shared/format.js';
import { CSS as CARD_CSS } from './frontend/css.js';

const STYLE_ID = 'news-card-css', LS_VIEW = 'news_view_v1', LS_SEEN = 'news_seen_v1', PAGE = 50, SEEN_MAX = 400, STALE_MIN = 75;
const VIEWS = [['home', '必看', 'major'], ['mine', '跟我有关', 'mine'], ['all', '全部', 'all'], ['unclassified', '未分类', 'unclassified']];
const EMPTY_TXT = { home: '今天既没有必看消息，也没有与你相关的消息', mine: '今天没有与你相关的消息', all: '今天没有条目', unclassified: '今天没有未判定条目' };
const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
const WHY_TXT = { focus_hit: '命中关注池/持仓', cls_level_a: '财联社 A 级', tradeable_with_code: '可交易·带代码', cls_level_b: '财联社 B 级' };
const safeUrl = (u) => (/^https?:\/\//i.test(String(u ?? '').trim()) ? String(u).trim() : '#');
const srcName = (s) => (s === 'cls' ? '财联社' : '东财');
const starStr = (n) => (n >= 3 ? '★★★' : (n === 2 ? '★★' : '★'));
const dateLabel = (d8) => { const s = String(d8 || ''); return s.length !== 8 ? (s || '—') : `${s.slice(4, 6)}-${s.slice(6, 8)} ${WEEK[new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)).getDay()]}`; };
const starLabel = (it) => {
  let w = String(it?.importance_why || '');
  w = w.startsWith('event_multi:') ? `重大事件·多源同报（${w.slice(12)}）` : w.startsWith('event_single:') ? `重大事件（单源）：${w.slice(13)}` : (WHY_TXT[w] || '');
  return `<span class="k">${starStr(Number(it?.importance || 1))}</span>${w ? ` · ${esc(w)}` : ''}`;
};
const stockTagsHtml = (codes, names, more) => (codes || []).map((c, i) => {
  const n = (names || [])[i] || '';
  return `<span class="news-tag" data-ctx="stock" data-code="${esc(c)}" data-name="${esc(n)}" data-open-kline="${esc(c)}" data-open-name="${esc(n)}" title="${esc(`${n && n !== c ? `${n} · ` : ''}${c} · 点击看 K 线`)}">${esc(n || c)}</span>`;
}).join('') + (more ? `<span class="news-tag more">+${more}</span>` : '');

export default {
  cards: [{
    id: 'news.main', title: '消息', slot: 'main', order: 16,
    async mount(el, ctx) {
      ensureCss(STYLE_ID, CARD_CSS);
      el.innerHTML = `<div class="news-card"><div class="news-head"><div class="news-top">
        <div class="news-date"><button type="button" class="news-nav" data-nav="prev" title="前一天">‹</button><b data-k="date">—</b><span data-k="dates"></span><button type="button" class="news-nav" data-nav="next" title="后一天">›</button></div>
        <div class="news-asof" data-k="asof"><span>数据截至</span><b>--:--</b><span class="news-why"></span></div><div class="news-spacer"></div>
        <button type="button" class="news-btn" data-k="ingest" title="手动跑一次增量（约 2 分钟一次自动）">立即抓取</button>
        <div class="news-search"><input type="search" data-k="q" placeholder="代码 / 名称 / 关键词" autocomplete="off" /><button type="button" class="clr" data-k="qclr" title="清空">×</button></div>
      </div><div class="news-chips" data-k="chips"></div><div data-k="err"></div></div><div class="news-list" data-k="list"></div></div>`;

      const q = (sel) => el.querySelector(sel), initView = lsGet(LS_VIEW, 'home'), seenArr = lsGetJson(LS_SEEN, []);
      const S = {
        view: VIEWS.some(([id]) => id === initView) ? initView : 'home',
        date: '', q: '', rows: [], total: 0, meta: null, busy: false, cdLeft: 0, cdTimer: 0,
        seen: new Set(Array.isArray(seenArr) ? seenArr : []), drawer: null, pageTried: false, sections: [], homeEmpty: false, folds: {},
      };
      const [$date, $dates, $asof, $chips, $list, $err, $ingest, $q] = ['date', 'dates', 'asof', 'chips', 'list', 'err', 'ingest', 'q'].map((k) => q(`[data-k="${k}"]`));
      const qp = (extra = {}) => { const p = new URLSearchParams(extra); if (S.date) p.set('date', S.date); if (S.q) p.set('q', S.q); return p.toString(); };
      const setView = (v) => { S.view = v; lsSet(LS_VIEW, v); renderChips(); loadList(false); };
      const setErr = (msg = '') => { $err.innerHTML = msg ? `<div class="news-err">${esc(msg)}</div>` : ''; };
      const closeDrawer = () => { if (S.drawer) { S.drawer.remove(); S.drawer = null; } };
      const setEmpty = (msg) => { $list.innerHTML = `<div class="news-empty">${esc(msg)}</div>`; };

      const renderTop = () => {
        const m = S.meta || {}, dates = m.dates || [], idx = dates.indexOf(S.date), h = m.health || {};
        $date.textContent = dateLabel(S.date); $dates.textContent = '';
        q('[data-nav="prev"]').disabled = !(idx >= 0 && idx < dates.length - 1);
        q('[data-nav="next"]').disabled = !(idx > 0);
        $asof.classList.toggle('stale', !!h.warn);
        $asof.querySelector('b').textContent = h.as_of_hm || '--:--';
        $asof.querySelector('.news-why').textContent = h.warn ? `· ${h.warn}` : '· 每小时更新';
        $asof.title = h.last_success_at ? `最后成功抓取 ${h.last_success_at}` : '';
      };
      const renderChips = () => {
        const c = S.meta?.counts || {}, focusOk = S.meta?.focus?.ok;
        $chips.innerHTML = VIEWS.map(([id, label, ck]) => {
          const dis = id === 'mine' && !focusOk;
          return `<button type="button" class="news-chip${S.view === id ? ' on' : ''}" data-view="${id}"${dis ? ` disabled title="${esc(S.meta?.focus?.reason || '')}"` : ''}>${label} <b>${c[ck] ?? 0}</b>${dis ? '<span class="na">关注池不可用</span>' : ''}</button>`;
        }).join('');
      };
      const rowHtml = (r) => {
        const dot = r.usability === 'U1' ? 'u1' : (r.usability === 'U2' ? 'u2' : ''), stars = Number(r.importance || 1), multi = (r.group_sources || 1) > 1;
        const srcLabel = multi ? `${r.group_sources} 源` : srcName(r.source);
        return `<div class="news-row${r.mine ? ' mine' : ''}${S.seen.has(r.uid) ? ' seen' : ''}" data-ctx="news" data-uid="${esc(r.uid)}" data-name="${esc(r.title_show)}"><div class="news-t">${esc(r.time)}</div><div class="news-dot ${dot}"></div><div class="news-star s${stars}" title="${esc(r.importance_why || '')}">${starStr(stars)}</div><div class="news-main">${stockTagsHtml(r.codes, r.names, r.codes_more)}<span class="news-title" title="${esc(r.title_show)}">${esc(r.title_show)}</span></div><div class="news-src" title="${esc(multi ? `${r.group_sources} 家同报（已折叠为一行）` : srcLabel)}">${esc(srcLabel)}</div></div>`;
      };
      const renderList = () => {
        if (!S.rows.length) return setEmpty((S.view === 'mine' && !S.meta?.focus?.ok) ? '关注池不可用（focus_levels.json 缺失），先跑一次焦点位构建' : (EMPTY_TXT[S.view] || '暂无条目'));
        $list.innerHTML = S.rows.map(rowHtml).join('') + (S.rows.length < S.total ? `<div class="news-more"><button type="button" data-k="more">再看 ${Math.min(PAGE, S.total - S.rows.length)} 条（共 ${S.total}）</button></div>` : '');
      };
      const renderHome = () => {
        if (S.homeEmpty) return setEmpty(S.q ? `没有匹配「${S.q}」的消息` : EMPTY_TXT.home);
        const parts = []; S.folds = {}; let seq = 0;
        for (const sec of (S.sections || [])) {
          if (!sec.total) continue;
          parts.push(`<div class="news-sec"><span>${esc(sec.title)}</span><b>${sec.total}</b></div>`);
          if (sec.groups) {
            for (const g of sec.groups) {
              parts.push(g.rows.map(rowHtml).join(''));
              if (g.hidden?.length) { S.folds[`f${seq}`] = g.hidden; parts.push(`<div class="news-fold" data-fold="f${seq++}">另有 ${g.hidden.length} 条${esc(g.subject)}相关</div>`); }
            }
          } else {
            parts.push((sec.rows || []).map(rowHtml).join(''));
            if (sec.total > (sec.rows || []).length) parts.push(`<div class="news-more"><button type="button" data-goto="${sec.id}">还有 ${sec.total - sec.rows.length} 条（点开看全部）</button></div>`);
          }
        }
        $list.innerHTML = parts.join('');
      };
      const renderIngest = () => {
        $ingest.disabled = S.busy || S.cdLeft > 0;
        if (S.busy) $ingest.innerHTML = '<i class="spin"></i>抓取中';
        else $ingest.textContent = S.cdLeft > 0 ? `立即抓取 · ${S.cdLeft}s` : '立即抓取';
      };
      const startCooldown = (sec, rerender) => {
        S.cdLeft = Math.max(0, Math.round(sec));
        if (S.cdTimer) clearInterval(S.cdTimer);
        if (rerender !== false) renderIngest();
        S.cdTimer = setInterval(() => { if (--S.cdLeft <= 0) { clearInterval(S.cdTimer); S.cdTimer = S.cdLeft = 0; } renderIngest(); }, 1000);
      };

      async function loadMeta() {
        const qs = qp(), m = await ctx.api.get('/meta' + (qs ? `?${qs}` : ''));
        S.meta = m; S.date = m.date || S.date;
        if (m.cooldown > 0) startCooldown(m.cooldown, false);
        renderTop(); renderChips();
      }
      async function loadList(append) {
        if (S.view === 'home') {
          const res = await ctx.api.get('/home?' + qp());
          S.sections = res.sections || []; S.homeEmpty = !!res.empty; S.rows = []; S.total = 0;
          return renderHome();
        }
        const res = await ctx.api.get('/list?' + qp({ view: S.view, limit: String(PAGE), offset: String(append ? S.rows.length : 0) }));
        S.rows = append ? S.rows.concat(res.rows) : res.rows; S.total = res.total;
        renderList();
      }
      async function load() {
        setErr();
        try {
          await loadMeta(); await loadList(false);
          if (!S.pageTried && S.meta?.health?.lag_collect_min > STALE_MIN) {
            S.pageTried = true;
            try { const res = await ctx.api.post('/api/news/ingest', { trigger: 'page' }); if (res?.ok && !S.drawer && !S.busy) { await loadMeta(); await loadList(false); } } catch { /* 静默 */ }
          }
        } catch (e) { setErr('读取失败：' + (e?.message || String(e))); setEmpty('—'); }
      }
      async function doIngest() {
        if (S.busy || S.cdLeft > 0) return;
        S.busy = true; setErr(); renderIngest();
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger: 'manual' });
          if (!res?.ok) { setErr('抓取未完成：' + ((res && (res.detail || res.reason)) || '未知原因')); return startCooldown(res?.retry_after || 60); }
          startCooldown(60); await load();
        } catch (e) { setErr('抓取失败：' + (e?.message || String(e))); startCooldown(10); }
        finally { S.busy = false; renderIngest(); }
      }
      async function openDrawer(uid) {
        closeDrawer();
        const wrap = Object.assign(document.createElement('div'), {
          className: 'news-card',
          innerHTML: '<div class="news-scrim" data-k="scrim"></div><aside class="news-drawer" role="dialog" aria-modal="true"><div class="news-dw-head"><span class="k" data-k="meta"></span><button type="button" class="x" data-k="x" aria-label="关闭">×</button></div><div class="news-dw-body"><div class="news-empty">读取中…</div></div></aside>',
        });
        el.append(wrap); S.drawer = wrap;
        wrap.querySelectorAll('[data-k="scrim"],[data-k="x"]').forEach((n) => n.addEventListener('click', closeDrawer));
        try {
          const { item: it = {}, members = [] } = await ctx.api.get('/item?uid=' + encodeURIComponent(uid));
          wrap.querySelector('[data-k="meta"]').textContent = `${srcName(it.source)} · ${it.time || ''}`;
          let text = it.content || '';
          const t = (it.title_show || '').trim(), m = text.match(/^\s*【([^】]{4,80})】\s*/);
          if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) text = text.slice(m[0].length);
          const links = it.url ? `<div class="news-dw-links"><a href="${esc(safeUrl(it.url))}" target="_blank" rel="noopener">原文链接 ↗</a></div>` : '';
          const rel = members.length ? `<div class="news-dw-rel top"><h5>${members.length} 家同报</h5>${members.map((m2) => `<div class="r${m2.is_current ? ' cur' : ''}"><span>${esc(m2.time)}</span>${srcName(m2.source)}${m2.url ? ` · <a href="${esc(safeUrl(m2.url))}" target="_blank" rel="noopener">原文 ↗</a>` : ''}${m2.is_current ? ' · <i>当前</i>' : ''}</div>`).join('')}</div>` : '';
          const dwTags = it.codes?.length ? `<div class="news-dw-tags">${stockTagsHtml(it.codes, it.names, 0)}</div>` : '';
          wrap.querySelector('.news-dw-body').innerHTML = `<div class="news-dw-title">${esc(t)}</div><div class="news-dw-star">${starLabel(it)}</div>${dwTags}${rel}<div class="news-dw-text">${esc(text)}</div>${links}`;
          S.seen.add(uid); lsSetJson(LS_SEEN, Array.from(S.seen).slice(-SEEN_MAX));
          $list.querySelector(`[data-uid="${window.CSS?.escape ? window.CSS.escape(uid) : uid}"]`)?.classList.add('seen');
        } catch (e) { wrap.querySelector('.news-dw-body').innerHTML = `<div class="news-empty">读取失败：${esc(e?.message || String(e))}</div>`; }
      }

      el.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t?.closest || t.closest('[data-open-kline]')) return;
        const chip = t.closest('[data-view]');
        if (chip && !chip.disabled) return setView(chip.dataset.view);
        const nav = t.closest('[data-nav]');
        if (nav && !nav.disabled && S.meta) {
          const dates = S.meta.dates || [], ni = dates.indexOf(S.date) + (nav.dataset.nav === 'prev' ? 1 : -1);
          if (ni >= 0 && ni < dates.length) { S.date = dates[ni]; load(); }
          return;
        }
        if (t.closest('[data-k="ingest"]')) return doIngest();
        if (t.closest('[data-k="qclr"]')) { $q.value = ''; S.q = ''; return load(); }
        if (t.closest('[data-k="more"]')) return loadList(true);
        const goto = t.closest('[data-goto]');
        if (goto) return setView(goto.dataset.goto);
        const fold = t.closest('[data-fold]');
        if (fold) { fold.outerHTML = (S.folds[fold.dataset.fold] || []).map(rowHtml).join(''); return; }
        const row = t.closest('[data-uid]');
        if (row) openDrawer(row.dataset.uid);
      });
      $q.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { S.q = $q.value.trim(); load(); } else if (ev.key === 'Escape') { $q.value = ''; S.q = ''; load(); } });
      const onEsc = (ev) => { if (ev.key === 'Escape') closeDrawer(); };
      document.addEventListener('keydown', onEsc);
      renderTop(); renderChips(); renderIngest(); await load();
      this._cleanup = () => { if (S.cdTimer) clearInterval(S.cdTimer); document.removeEventListener('keydown', onEsc); closeDrawer(); };
    },
    async unmount() { if (this._cleanup) { this._cleanup(); this._cleanup = null; } },
  }],
};
