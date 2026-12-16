// 消息卡 · 一屏看完「跟我有关的消息」，其余折叠成计数；零自动轮询，零裸色。
import { CSS as CARD_CSS } from './frontend/css.js';

const STYLE_ID = 'news-card-css';
const LS_VIEW = 'news_view_v1';
const LS_SEEN = 'news_seen_v1';
const PAGE = 50;
const SEEN_MAX = 400;
const STALE_MIN = 75;

const VIEWS = [
  { id: 'home', label: '必看', countKey: 'major' },
  { id: 'mine', label: '跟我有关', countKey: 'mine' },
  { id: 'all', label: '全部', countKey: 'all' },
  { id: 'unclassified', label: '未分类', countKey: 'unclassified' },
];
const EMPTY_TXT = {
  home: '今天既没有必看消息，也没有与你相关的消息',
  mine: '今天没有与你相关的消息',
  all: '今天没有条目',
  unclassified: '今天没有未判定条目',
};
const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
const WHY_TXT = { focus_hit: '命中关注池/持仓', cls_level_a: '财联社 A 级', tradeable_with_code: '可交易·带代码', cls_level_b: '财联社 B 级' };
const _ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => _ESC[c]);
const safeUrl = (u) => (/^https?:\/\//i.test(String(u ?? '').trim()) ? String(u).trim() : '#');
const srcName = (s) => (s === 'cls' ? '财联社' : '东财');
const starStr = (n) => (n >= 3 ? '★★★' : (n === 2 ? '★★' : '★'));

function dateLabel(d8) {
  const s = String(d8 || '');
  if (s.length !== 8) return s || '—';
  const wd = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)).getDay();
  return `${s.slice(4, 6)}-${s.slice(6, 8)} ${WEEK[wd]}`;
}

function loadSeen() {
  try {
    const arr = JSON.parse(localStorage.getItem(LS_SEEN) || '[]');
    return new Set(Array.isArray(arr) ? arr : []);
  } catch { return new Set(); }
}

function saveSeen(set) {
  try { localStorage.setItem(LS_SEEN, JSON.stringify(Array.from(set).slice(-SEEN_MAX))); } catch { /* 忽略 */ }
}

function starLabel(it) {
  const stars = starStr(Number(it?.importance || 1));
  let why = String(it?.importance_why || '');
  if (why.startsWith('event_multi:')) why = `重大事件·多源同报（${why.slice(12)}）`;
  else if (why.startsWith('event_single:')) why = `重大事件（单源）：${why.slice(13)}`;
  else why = WHY_TXT[why] || '';
  return `<span class="k">${stars}</span>${why ? ` · ${esc(why)}` : ''}`;
}

export default {
  cards: [{
    id: 'news.main',
    title: '消息',
    slot: 'main',
    order: 16,

    async mount(el, ctx) {
      if (!document.getElementById(STYLE_ID)) {
        const st = document.createElement('style');
        st.id = STYLE_ID;
        st.textContent = CARD_CSS;
        document.head.append(st);
      }
      el.innerHTML = `<div class="news-card"><div class="news-head"><div class="news-top">
        <div class="news-date"><button type="button" class="news-nav" data-nav="prev" title="前一天">‹</button><b data-k="date">—</b><span data-k="dates"></span><button type="button" class="news-nav" data-nav="next" title="后一天">›</button></div>
        <div class="news-asof" data-k="asof"><span>数据截至</span><b>--:--</b><span class="news-why"></span></div>
        <div class="news-spacer"></div>
        <button type="button" class="news-btn" data-k="ingest" title="手动跑一次增量（约 2 分钟一次自动）">立即抓取</button>
        <div class="news-search"><input type="search" data-k="q" placeholder="代码 / 名称 / 关键词" autocomplete="off" /><button type="button" class="clr" data-k="qclr" title="清空">×</button></div>
      </div><div class="news-chips" data-k="chips"></div><div data-k="err"></div></div><div class="news-list" data-k="list"></div></div>`;

      const q = (sel) => el.querySelector(sel);
      let initView = 'home';
      try { initView = localStorage.getItem(LS_VIEW) || 'home'; } catch { /* 忽略 */ }
      const S = {
        view: VIEWS.some((v) => v.id === initView) ? initView : 'home',
        date: '', q: '', rows: [], total: 0, maybeMore: false, meta: null, busy: false,
        cdLeft: 0, cdTimer: 0, error: '', seen: loadSeen(), drawer: null, pageTried: false,
        sections: [], homeEmpty: false, folds: {},
      };
      const $date = q('[data-k="date"]'), $dates = q('[data-k="dates"]'), $asof = q('[data-k="asof"]');
      const $chips = q('[data-k="chips"]'), $list = q('[data-k="list"]'), $err = q('[data-k="err"]');
      const $ingest = q('[data-k="ingest"]'), $q = q('[data-k="q"]');

      const setView = (v) => {
        S.view = v;
        try { localStorage.setItem(LS_VIEW, v); } catch { /* 忽略 */ }
        renderChips(); loadList(false);
      };
      const qp = (extra = {}) => {
        const p = new URLSearchParams(extra);
        if (S.date) p.set('date', S.date);
        if (S.q) p.set('q', S.q);
        return p.toString();
      };

      function renderTop() {
        const m = S.meta || {}, dates = m.dates || [], idx = dates.indexOf(S.date), h = m.health || {};
        $date.textContent = dateLabel(S.date);
        $dates.textContent = '';
        q('[data-nav="prev"]').disabled = !(idx >= 0 && idx < dates.length - 1);
        q('[data-nav="next"]').disabled = !(idx > 0);
        $asof.classList.toggle('stale', !!h.warn);
        $asof.querySelector('b').textContent = h.as_of_hm || '--:--';
        $asof.querySelector('.news-why').textContent = h.warn ? `· ${h.warn}` : '· 每小时更新';
        $asof.title = h.last_success_at ? `最后成功抓取 ${h.last_success_at}` : '';
      }

      function renderChips() {
        const c = S.meta?.counts || {}, focusOk = S.meta?.focus?.ok;
        $chips.innerHTML = VIEWS.map((v) => {
          const n = c[v.countKey || v.id] ?? 0;
          const dis = v.id === 'mine' && !focusOk;
          return `<button type="button" class="news-chip${S.view === v.id ? ' on' : ''}" data-view="${v.id}"${dis ? ` disabled title="${esc(S.meta?.focus?.reason || '')}"` : ''}>${v.label} <b>${n}</b>${dis ? '<span class="na">关注池不可用</span>' : ''}</button>`;
        }).join('');
      }

      function stockTagsHtml(codes, names, moreCount) {
        const tags = (codes || []).map((code, i) => {
          const name = (names || [])[i] || '';
          const tip = `${name && name !== code ? `${name} · ` : ''}${code} · 点击看 K 线`;
          return `<span class="news-tag" data-open-kline="${esc(code)}" data-open-name="${esc(name)}" title="${esc(tip)}">${esc(name || code)}</span>`;
        }).join('');
        return tags + (moreCount ? `<span class="news-tag more">+${moreCount}</span>` : '');
      }

      function rowHtml(r) {
        const dot = r.usability === 'U1' ? 'u1' : (r.usability === 'U2' ? 'u2' : '');
        const stars = Number(r.importance || 1);
        const multi = (r.group_sources || 1) > 1;
        const srcLabel = multi ? `${r.group_sources} 源` : srcName(r.source);
        const srcTitle = multi ? `${r.group_sources} 家同报（已折叠为一行）` : srcLabel;
        return `<div class="news-row${r.mine ? ' mine' : ''}${S.seen.has(r.uid) ? ' seen' : ''}" data-uid="${esc(r.uid)}">`
          + `<div class="news-t">${esc(r.time)}</div><div class="news-dot ${dot}"></div>`
          + `<div class="news-star s${stars}" title="${esc(r.importance_why || '')}">${starStr(stars)}</div>`
          + `<div class="news-main">${stockTagsHtml(r.codes, r.names, r.codes_more)}<span class="news-title" title="${esc(r.title_show)}">${esc(r.title_show)}</span></div>`
          + `<div class="news-src" title="${esc(srcTitle)}">${esc(srcLabel)}</div></div>`;
      }

      function renderList() {
        if (!S.rows.length) {
          const msg = (S.view === 'mine' && !S.meta?.focus?.ok)
            ? '关注池不可用（focus_levels.json 缺失），先跑一次焦点位构建'
            : (EMPTY_TXT[S.view] || '暂无条目');
          $list.innerHTML = `<div class="news-empty">${esc(msg)}</div>`;
          return;
        }
        const more = S.rows.length < S.total
          ? `<div class="news-more"><button type="button" data-k="more">再看 ${Math.min(PAGE, S.total - S.rows.length)} 条（共 ${S.total}）</button></div>` : '';
        $list.innerHTML = S.rows.map(rowHtml).join('') + more;
      }

      const renderErr = () => { $err.innerHTML = S.error ? `<div class="news-err">${esc(S.error)}</div>` : ''; };
      function renderIngest() {
        if (S.busy) { $ingest.disabled = true; $ingest.innerHTML = '<i class="spin"></i>抓取中'; return; }
        if (S.cdLeft > 0) { $ingest.disabled = true; $ingest.textContent = `立即抓取 · ${S.cdLeft}s`; return; }
        $ingest.disabled = false; $ingest.textContent = '立即抓取';
      }

      async function loadMeta() {
        const qs = qp();
        const m = await ctx.api.get('/meta' + (qs ? `?${qs}` : ''));
        S.meta = m;
        S.date = m.date || S.date;
        if (m.cooldown > 0) startCooldown(m.cooldown, false);
        renderTop(); renderChips();
      }

      function renderHome() {
        if (S.homeEmpty) {
          $list.innerHTML = `<div class="news-empty">${esc(S.q ? `没有匹配「${S.q}」的消息` : EMPTY_TXT.home)}</div>`;
          return;
        }
        const parts = [];
        S.folds = {};
        let seq = 0;
        for (const sec of (S.sections || [])) {
          if (!sec.total) continue;
          parts.push(`<div class="news-sec"><span>${esc(sec.title)}</span><b>${sec.total}</b></div>`);
          if (sec.groups) {
            for (const g of sec.groups) {
              parts.push(g.rows.map(rowHtml).join(''));
              if (g.hidden?.length) {
                const fid = `f${seq++}`;
                S.folds[fid] = g.hidden;
                parts.push(`<div class="news-fold" data-fold="${fid}">另有 ${g.hidden.length} 条${esc(g.subject)}相关</div>`);
              }
            }
          } else {
            parts.push((sec.rows || []).map(rowHtml).join(''));
            if (sec.total > (sec.rows || []).length) {
              parts.push(`<div class="news-more"><button type="button" data-goto="${sec.id}">还有 ${sec.total - sec.rows.length} 条（点开看全部）</button></div>`);
            }
          }
        }
        $list.innerHTML = parts.join('');
      }

      async function loadList(append) {
        if (S.view === 'home') {
          const res = await ctx.api.get('/home?' + qp());
          S.sections = res.sections || []; S.homeEmpty = !!res.empty; S.rows = []; S.total = 0;
          renderHome();
          return;
        }
        const res = await ctx.api.get('/list?' + qp({ view: S.view, limit: String(PAGE), offset: String(append ? S.rows.length : 0) }));
        S.rows = append ? S.rows.concat(res.rows) : res.rows;
        S.total = res.total;
        renderList();
      }

      async function load() {
        S.error = ''; renderErr();
        try {
          await loadMeta();
          await loadList(false);
          maybePageTrigger();
        } catch (e) {
          S.error = '读取失败：' + (e?.message || String(e));
          renderErr();
          $list.innerHTML = '<div class="news-empty">—</div>';
        }
      }

      async function maybePageTrigger() {
        if (S.pageTried) return;
        const lag = S.meta?.health?.lag_collect_min;
        if (lag == null || lag <= STALE_MIN) return;
        S.pageTried = true;
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger: 'page' });
          if (res?.ok && !S.drawer && !S.busy) { await loadMeta(); await loadList(false); }
        } catch { /* 静默 */ }
      }

      function startCooldown(sec, rerender) {
        S.cdLeft = Math.max(0, Math.round(sec));
        if (S.cdTimer) clearInterval(S.cdTimer);
        if (rerender !== false) renderIngest();
        S.cdTimer = setInterval(() => {
          if (--S.cdLeft <= 0) { clearInterval(S.cdTimer); S.cdTimer = 0; S.cdLeft = 0; }
          renderIngest();
        }, 1000);
      }

      async function doIngest() {
        if (S.busy || S.cdLeft > 0) return;
        S.busy = true; S.error = ''; renderErr(); renderIngest();
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger: 'manual' });
          if (!res?.ok) {
            S.error = '抓取未完成：' + ((res && (res.detail || res.reason)) || '未知原因');
            renderErr(); startCooldown(res?.retry_after || 60);
            return;
          }
          startCooldown(60);
          await load();
        } catch (e) {
          S.error = '抓取失败：' + (e?.message || String(e));
          renderErr(); startCooldown(10);
        } finally { S.busy = false; renderIngest(); }
      }

      function closeDrawer() { if (S.drawer) { S.drawer.remove(); S.drawer = null; } }

      async function openDrawer(uid) {
        closeDrawer();
        const wrap = document.createElement('div');
        wrap.className = 'news-card';
        wrap.innerHTML = '<div class="news-scrim" data-k="scrim"></div><aside class="news-drawer" role="dialog" aria-modal="true">'
          + '<div class="news-dw-head"><span class="k" data-k="meta"></span><button type="button" class="x" data-k="x" aria-label="关闭">×</button></div>'
          + '<div class="news-dw-body"><div class="news-empty">读取中…</div></div></aside>';
        el.append(wrap);
        S.drawer = wrap;
        wrap.querySelector('[data-k="scrim"]').addEventListener('click', closeDrawer);
        wrap.querySelector('[data-k="x"]').addEventListener('click', closeDrawer);
        try {
          const res = await ctx.api.get('/item?uid=' + encodeURIComponent(uid));
          const it = res.item || {}, members = res.members || [];
          wrap.querySelector('[data-k="meta"]').textContent = `${srcName(it.source)} · ${it.time || ''}`;
          let text = it.content || '';
          const t = (it.title_show || '').trim();
          const m = text.match(/^\s*【([^】]{4,80})】\s*/);
          if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) text = text.slice(m[0].length);
          const links = it.url ? `<div class="news-dw-links"><a href="${esc(safeUrl(it.url))}" target="_blank" rel="noopener">原文链接 ↗</a></div>` : '';
          const rel = members.length
            ? `<div class="news-dw-rel top"><h5>${members.length} 家同报</h5>${members.map((m2) =>
              `<div class="r${m2.is_current ? ' cur' : ''}"><span>${esc(m2.time)}</span>${srcName(m2.source)}${m2.url ? ` · <a href="${esc(safeUrl(m2.url))}" target="_blank" rel="noopener">原文 ↗</a>` : ''}${m2.is_current ? ' · <i>当前</i>' : ''}</div>`
            ).join('')}</div>` : '';
          const dwTags = it.codes?.length ? `<div class="news-dw-tags">${stockTagsHtml(it.codes, it.names, 0)}</div>` : '';
          wrap.querySelector('.news-dw-body').innerHTML = `<div class="news-dw-title">${esc(t)}</div><div class="news-dw-star">${starLabel(it)}</div>${dwTags}${rel}<div class="news-dw-text">${esc(text)}</div>${links}`;
          S.seen.add(uid); saveSeen(S.seen);
          const row = $list.querySelector(`[data-uid="${window.CSS?.escape ? window.CSS.escape(uid) : uid}"]`);
          if (row) row.classList.add('seen');
        } catch (e) {
          wrap.querySelector('.news-dw-body').innerHTML = `<div class="news-empty">读取失败：${esc(e?.message || String(e))}</div>`;
        }
      }

      el.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t?.closest || t.closest('[data-open-kline]')) return;
        const chip = t.closest('[data-view]');
        if (chip && !chip.disabled) { setView(chip.dataset.view); return; }
        const nav = t.closest('[data-nav]');
        if (nav && !nav.disabled && S.meta) {
          const dates = S.meta.dates || [], i = dates.indexOf(S.date);
          const ni = nav.dataset.nav === 'prev' ? i + 1 : i - 1;
          if (ni >= 0 && ni < dates.length) { S.date = dates[ni]; load(); }
          return;
        }
        if (t.closest('[data-k="ingest"]')) { doIngest(); return; }
        if (t.closest('[data-k="qclr"]')) { $q.value = ''; S.q = ''; load(); return; }
        if (t.closest('[data-k="more"]')) { loadList(true); return; }
        const goto = t.closest('[data-goto]');
        if (goto) { setView(goto.dataset.goto); return; }
        const fold = t.closest('[data-fold]');
        if (fold) { fold.outerHTML = (S.folds[fold.dataset.fold] || []).map(rowHtml).join(''); return; }
        const row = t.closest('[data-uid]');
        if (row) openDrawer(row.dataset.uid);
      });

      $q.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { S.q = $q.value.trim(); load(); }
        else if (ev.key === 'Escape') { $q.value = ''; S.q = ''; load(); }
      });
      const onEsc = (ev) => { if (ev.key === 'Escape') closeDrawer(); };
      document.addEventListener('keydown', onEsc);

      renderTop(); renderChips(); renderIngest();
      await load();
      this._cleanup = () => { if (S.cdTimer) clearInterval(S.cdTimer); document.removeEventListener('keydown', onEsc); closeDrawer(); };
    },

    async unmount() {
      if (this._cleanup) { this._cleanup(); this._cleanup = null; }
    },
  }],
};
