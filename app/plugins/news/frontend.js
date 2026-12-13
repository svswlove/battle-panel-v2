// ============================================================================
// 消息卡 · v0.1.0（2026-11-21，任务书 OH-Works/任务书/2026-11-21_消息页面设计.md）
// ----------------------------------------------------------------------------
// 一屏看完「跟我有关的消息」，其余折叠成计数。不做流、不做图、不做结论。
//
// 契约（docs/CONTRACT.md §5）：
//   1. 原生 ES module，零构建；只操作自己的 el；不写全局变量。
//   2. 数据只走 ctx.api.get/post：本插件自己的端点用相对路径（/meta /list /item），
//      「立即抓取」走 core 的绝对路径 /api/news/ingest（插件禁子进程，入口在 core）。
//   3. 颜色一律 themes.css 语义 token（css.js 里零裸 hex）；全页只有主色+灰，不用红绿。
//   4. refreshEvery 不声明 = 0：**不做自动轮询**。采集每小时一次，轮询只会制造
//      「页面在动＝行情在动」的错觉（任务书 §3）。
//
// 与设计稿的一处主动收敛（不改口径，只减噪）：
//   来源标记不做第二列文字块，而是行尾 26px 定宽灰字——否则 50 行会形成第二条视觉竖线。
// ============================================================================

import { CSS as CARD_CSS } from './frontend/css.js';

const STYLE_ID = 'news-card-css';
const LS_VIEW = 'news_view_v1';
const LS_SEEN = 'news_seen_v1';
const PAGE = 50;
const SEEN_MAX = 400;
// 兜底补救阈值：采集器最后一次成功抓取落后超过这个分钟数，就在页面打开时静默跑一次增量。
// 判据用 last_success_at（采集掉队），**不是** MAX(source_ts)——后者周末永远落后，会变成白跑。
const STALE_MIN = 75;

const VIEWS = [
  { id: 'home', label: '必看', countKey: 'major' },
  { id: 'mine', label: '跟我有关', countKey: 'mine' },
  { id: 'all', label: '全部', countKey: 'all' },
  { id: 'unclassified', label: '未分类', countKey: 'unclassified' },
];
// 空态文案：默认视图两段都空才显示；不拿全量流填首屏
const EMPTY_TXT = {
  home: '今天既没有必看消息，也没有与你相关的消息',
  mine: '今天没有与你相关的消息',
  all: '今天没有条目',
  unclassified: '今天没有未判定条目',
};

const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const safeUrl = (u) => {
  const s = String(u == null ? '' : u).trim();
  return /^https?:\/\//i.test(s) ? s : '#';
};

function dateLabel(d8) {
  const s = String(d8 || '');
  if (s.length !== 8) return s || '—';
  const y = +s.slice(0, 4), m = +s.slice(4, 6), d = +s.slice(6, 8);
  const wd = new Date(y, m - 1, d).getDay();
  return s.slice(4, 6) + '-' + s.slice(6, 8) + ' ' + WEEK[wd];
}

function loadSeen() {
  try {
    const arr = JSON.parse(localStorage.getItem(LS_SEEN) || '[]');
    return new Set(Array.isArray(arr) ? arr : []);
  } catch (e) { return new Set(); }
}

// 星级 + 判据理由（抽屉里一行，便于人工复核“为什么是必看”）
const WHY_TXT = {
  focus_hit: '命中关注池/持仓',
  cls_level_a: '财联社 A 级',
  tradeable_with_code: '可交易·带代码',
  cls_level_b: '财联社 B 级',
};
function starLabel(it) {
  const n = Number(it && it.importance || 1);
  const stars = n >= 3 ? '★★★' : (n === 2 ? '★★' : '★');
  let why = String((it && it.importance_why) || '');
  if (why.indexOf('event_multi:') === 0) why = '重大事件·多源同报（' + why.slice(12) + '）';
  else if (why.indexOf('event_single:') === 0) why = '重大事件（单源）：' + why.slice(13);
  else why = WHY_TXT[why] || '';
  return '<span class="k">' + stars + '</span>' + (why ? ' · ' + esc(why) : '');
}
function saveSeen(set) {
  try {
    const arr = Array.from(set).slice(-SEEN_MAX);
    localStorage.setItem(LS_SEEN, JSON.stringify(arr));
  } catch (e) { /* 存不了就算了，不阻断阅读 */ }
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
      el.innerHTML = `
        <div class="news-card">
          <div class="news-head">
            <div class="news-top">
              <div class="news-date">
                <button type="button" class="news-nav" data-nav="prev" title="前一天">‹</button>
                <b data-k="date">—</b><span data-k="dates"></span>
                <button type="button" class="news-nav" data-nav="next" title="后一天">›</button>
              </div>
              <div class="news-asof" data-k="asof"><span>数据截至</span><b>--:--</b><span class="news-why"></span></div>
              <div class="news-spacer"></div>
              <button type="button" class="news-btn" data-k="ingest" title="手动跑一次增量（约 2 分钟一次自动）">立即抓取</button>
              <div class="news-search">
                <input type="search" data-k="q" placeholder="代码 / 名称 / 关键词" autocomplete="off" />
                <button type="button" class="clr" data-k="qclr" title="清空">×</button>
              </div>
            </div>
            <div class="news-chips" data-k="chips"></div>
            <div data-k="err"></div>
          </div>
          <div class="news-list" data-k="list"></div>
        </div>`;

      const q = (sel) => el.querySelector(sel);
      const S = {
        view: (() => { try { return localStorage.getItem(LS_VIEW) || 'home'; } catch (e) { return 'home'; } })(),
        date: '', q: '', rows: [], total: 0, maybeMore: false,
        meta: null, busy: false, cdLeft: 0, cdTimer: 0, error: '',
        seen: loadSeen(), drawer: null, pageTried: false,
        sections: [], homeEmpty: false, folds: {},
      };
      if (!VIEWS.some((v) => v.id === S.view)) S.view = 'home';

      const $date = q('[data-k="date"]'), $dates = q('[data-k="dates"]');
      const $asof = q('[data-k="asof"]'), $chips = q('[data-k="chips"]');
      const $list = q('[data-k="list"]'), $err = q('[data-k="err"]');
      const $ingest = q('[data-k="ingest"]'), $q = q('[data-k="q"]');

      // ---------------------------------------------------------------- 渲染

      function renderTop() {
        const m = S.meta || {};
        const dates = m.dates || [];
        const idx = dates.indexOf(S.date);
        $date.textContent = dateLabel(S.date);
        $dates.textContent = '';
        const prev = el.querySelector('[data-nav="prev"]');
        const next = el.querySelector('[data-nav="next"]');
        prev.disabled = !(idx >= 0 && idx < dates.length - 1);
        next.disabled = !(idx > 0);

        const h = m.health || {};
        $asof.classList.toggle('stale', !!h.warn);
        $asof.querySelector('b').textContent = h.as_of_hm || '--:--';
        $asof.querySelector('.news-why').textContent = h.warn ? '· ' + h.warn : '· 每小时更新';
        $asof.title = h.last_success_at ? '最后成功抓取 ' + h.last_success_at : '';
      }

      function renderChips() {
        const c = (S.meta || {}).counts || {};
        const focusOk = ((S.meta || {}).focus || {}).ok;
        $chips.innerHTML = VIEWS.map((v) => {
          const n = c[v.countKey || v.id] == null ? 0 : c[v.countKey || v.id];
          const dis = v.id === 'mine' && !focusOk;
          const na = dis ? '<span class="na">关注池不可用</span>' : '';
          return '<button type="button" class="news-chip' + (S.view === v.id ? ' on' : '') +
            '" data-view="' + v.id + '"' + (dis ? ' disabled title="' + esc(((S.meta || {}).focus || {}).reason || '') + '"' : '') + '>' +
            v.label + ' <b>' + n + '</b>' + na + '</button>';
        }).join('');
      }

      function stockTagsHtml(codes, names, moreCount) {
        const tags = (codes || []).map((code, i) => {
          const name = (names || [])[i] || '';
          const text = name || code;
          const tip = (name && name !== code ? (name + ' · ') : '') + code + ' · 点击看 K 线';
          return '<span class="news-tag" data-open-kline="' + esc(code) + '" data-open-name="' + esc(name) +
            '" title="' + esc(tip) + '">' + esc(text) + '</span>';
        }).join('');
        const more = moreCount ? '<span class="news-tag more">+' + moreCount + '</span>' : '';
        return tags + more;
      }

      function rowHtml(r) {
        const mine = !!r.mine;
        const tags = stockTagsHtml(r.codes, r.names, r.codes_more);
        const dot = r.usability === 'U1' ? 'u1' : (r.usability === 'U2' ? 'u2' : '');
        const seen = S.seen.has(r.uid) ? ' seen' : '';
        const stars = Number(r.importance || 1);
        const starTxt = stars >= 3 ? '★★★' : (stars === 2 ? '★★' : '★');
        // 行尾：多源叠成一条时只给「N 源」极简标记（不做第二个文字列）
        const srcLabel = (r.group_sources || 1) > 1
          ? (r.group_sources + ' 源')
          : (r.source === 'cls' ? '财联社' : '东财');
        const srcTitle = (r.group_sources || 1) > 1
          ? (r.group_sources + ' 家同报（已折叠为一行）')
          : srcLabel;
        return '<div class="news-row' + (mine ? ' mine' : '') + seen + '" data-uid="' + esc(r.uid) + '">' +
          '<div class="news-t">' + esc(r.time) + '</div>' +
          '<div class="news-dot ' + dot + '"></div>' +
          '<div class="news-star s' + stars + '" title="' + esc(r.importance_why || '') + '">' + starTxt + '</div>' +
          '<div class="news-main">' + tags +
          '<span class="news-title" title="' + esc(r.title_show) + '">' + esc(r.title_show) + '</span></div>' +
          '<div class="news-src" title="' + esc(srcTitle) + '">' + esc(srcLabel) + '</div>' +
          '</div>';
      }

      function renderList() {
        if (!S.rows.length) {
          const focusOk = ((S.meta || {}).focus || {}).ok;
          const msg = (S.view === 'mine' && !focusOk)
            ? '关注池不可用（focus_levels.json 缺失），先跑一次焦点位构建'
            : (EMPTY_TXT[S.view] || '暂无条目');
          $list.innerHTML = '<div class="news-empty">' + esc(msg) + '</div>';
          return;
        }
        const html = S.rows.map(rowHtml).join('');
        const more = S.rows.length < S.total
          ? '<div class="news-more"><button type="button" data-k="more">再看 ' +
            Math.min(PAGE, S.total - S.rows.length) + ' 条（共 ' + S.total + '）</button></div>'
          : '';
        $list.innerHTML = html + more;
      }

      function renderErr() {
        $err.innerHTML = S.error ? '<div class="news-err">' + esc(S.error) + '</div>' : '';
      }

      function renderIngest() {
        if (S.busy) {
          $ingest.disabled = true;
          $ingest.innerHTML = '<i class="spin"></i>抓取中';
          return;
        }
        if (S.cdLeft > 0) {
          $ingest.disabled = true;
          $ingest.textContent = '立即抓取 · ' + S.cdLeft + 's';
          return;
        }
        $ingest.disabled = false;
        $ingest.textContent = '立即抓取';
      }

      // ---------------------------------------------------------------- 取数

      async function loadMeta() {
        const p = new URLSearchParams();
        if (S.date) p.set('date', S.date);
        if (S.q) p.set('q', S.q);
        const m = await ctx.api.get('/meta' + (p.toString() ? '?' + p.toString() : ''));
        S.meta = m;
        S.date = m.date || S.date;
        if (m.cooldown > 0) startCooldown(m.cooldown, false);
        renderTop(); renderChips();
      }

      async function loadList(append) {
        if (S.view === 'home') {
          const p = new URLSearchParams();
          if (S.date) p.set('date', S.date);
          if (S.q) p.set('q', S.q);
          const res = await ctx.api.get('/home?' + p.toString());
          S.sections = res.sections || [];
          S.homeEmpty = !!res.empty;
          S.rows = [];
          S.total = 0;
          renderHome();
          return;
        }
        const p = new URLSearchParams({ view: S.view, limit: String(PAGE), offset: String(append ? S.rows.length : 0) });
        if (S.date) p.set('date', S.date);
        if (S.q) p.set('q', S.q);
        const res = await ctx.api.get('/list?' + p.toString());
        S.rows = append ? S.rows.concat(res.rows) : res.rows;
        S.total = res.total;
        renderList();
      }

      function renderHome() {
        if (S.homeEmpty) {
          const msg = S.q ? ('没有匹配「' + S.q + '」的消息') : EMPTY_TXT.home;
          $list.innerHTML = '<div class="news-empty">' + esc(msg) + '</div>';
          return;
        }
        const parts = [];
        S.folds = {};
        let seq = 0;
        for (const sec of (S.sections || [])) {
          if (!sec.total) continue;
          parts.push('<div class="news-sec"><span>' + esc(sec.title) + '</span><b>' + sec.total + '</b></div>');
          if (sec.groups) {
            // 必看按主体折叠：同族先露 3 条，其余一行「另有 N 条」点开才展开
            for (const g of sec.groups) {
              parts.push(g.rows.map(rowHtml).join(''));
              if (g.hidden && g.hidden.length) {
                const fid = 'f' + (seq++);
                S.folds[fid] = g.hidden;
                parts.push('<div class="news-fold" data-fold="' + fid + '">另有 ' +
                  g.hidden.length + ' 条' + esc(g.subject) + '相关</div>');
              }
            }
          } else {
            parts.push((sec.rows || []).map(rowHtml).join(''));
            if (sec.total > (sec.rows || []).length) {
              parts.push('<div class="news-more"><button type="button" data-goto="' + sec.id +
                '">还有 ' + (sec.total - sec.rows.length) + ' 条（点开看全部）</button></div>');
            }
          }
        }
        $list.innerHTML = parts.join('');
      }

      async function load() {
        S.error = '';
        renderErr();
        try {
          await loadMeta();
          await loadList(false);
          maybePageTrigger();          // 不 await：静默后台，不拖慢首屏
        } catch (e) {
          S.error = '读取失败：' + (e && e.message ? e.message : String(e));
          renderErr();
          $list.innerHTML = '<div class="news-empty">—</div>';
        }
      }

      // 兜底触发（2026-11-21 夏天批准）：页面打开时若采集掉队 >75 分钟，静默跑一次增量。
      // 不是轮询：本页只试一次（S.pageTried）；服务端 60s 冷却仍是硬门。
      // 静默：不转圈、不报错（顶部黄色「采集掉队」已经说明问题）；成功后才默默刷新计数与列表。
      async function maybePageTrigger() {
        if (S.pageTried) return;
        const lag = S.meta && S.meta.health ? S.meta.health.lag_collect_min : null;
        if (lag == null || lag <= STALE_MIN) return;
        S.pageTried = true;
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger: 'page' });
          if (res && res.ok && !S.drawer && !S.busy) {
            await loadMeta();
            await loadList(false);
          }
        } catch (e) { /* 静默失败：不弹错，不打断阅读 */ }
      }

      function startCooldown(sec, rerender) {
        S.cdLeft = Math.max(0, Math.round(sec));
        if (S.cdTimer) clearInterval(S.cdTimer);
        if (rerender !== false) renderIngest();
        S.cdTimer = setInterval(() => {
          S.cdLeft -= 1;
          if (S.cdLeft <= 0) {
            clearInterval(S.cdTimer); S.cdTimer = 0; S.cdLeft = 0;
          }
          renderIngest();
        }, 1000);
      }

      async function doIngest() {
        if (S.busy || S.cdLeft > 0) return;
        S.busy = true; S.error = ''; renderErr(); renderIngest();
        try {
          const res = await ctx.api.post('/api/news/ingest', { trigger: 'manual' });
          if (!res || !res.ok) {
            S.error = '抓取未完成：' + ((res && (res.detail || res.reason)) || '未知原因');
            renderErr();
            startCooldown((res && res.retry_after) || 60);
            return;
          }
          startCooldown(60);
          await load();            // 以库为准：抓完重新读 meta+list，不看子进程自报
        } catch (e) {
          S.error = '抓取失败：' + (e && e.message ? e.message : String(e));
          renderErr();
          startCooldown(10);
        } finally {
          S.busy = false;
          renderIngest();
        }
      }

      // ---------------------------------------------------------------- 抽屉

      function closeDrawer() {
        if (!S.drawer) return;
        S.drawer.remove(); S.drawer = null;
      }

      async function openDrawer(uid) {
        closeDrawer();
        const wrap = document.createElement('div');
        wrap.className = 'news-card';
        wrap.innerHTML =
          '<div class="news-scrim" data-k="scrim"></div>' +
          '<aside class="news-drawer" role="dialog" aria-modal="true">' +
          '<div class="news-dw-head"><span class="k" data-k="meta"></span>' +
          '<button type="button" class="x" data-k="x" aria-label="关闭">×</button></div>' +
          '<div class="news-dw-body"><div class="news-empty">读取中…</div></div></aside>';
        el.append(wrap);
        S.drawer = wrap;
        wrap.querySelector('[data-k="scrim"]').addEventListener('click', closeDrawer);
        wrap.querySelector('[data-k="x"]').addEventListener('click', closeDrawer);

        try {
          const res = await ctx.api.get('/item?uid=' + encodeURIComponent(uid));
          const it = res.item || {};
          const members = res.members || [];
          const head = wrap.querySelector('[data-k="meta"]');
          head.textContent = (it.source === 'cls' ? '财联社' : '东财') + ' · ' + (it.time || '');
          const body = wrap.querySelector('.news-dw-body');
          // 正文开头的【标题】是源格式，与抽屉标题重复，展示层去掉；原文另存在库里不改
          let text = it.content || '';
          const t = (it.title_show || '').trim();
          const m = text.match(/^\s*【([^】]{4,80})】\s*/);
          if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) {
            text = text.slice(m[0].length);
          }
          const links = it.url ? '<div class="news-dw-links"><a href="' + esc(safeUrl(it.url)) +
            '" target="_blank" rel="noopener">原文链接 ↗</a></div>' : '';
          // 同组所有来源列在标题下方（含当前条），各自带时间和链接
          const rel = members.length
            ? '<div class="news-dw-rel top"><h5>' + members.length + ' 家同报</h5>' +
              members.map((m2) => '<div class="r' + (m2.is_current ? ' cur' : '') + '">' +
                '<span>' + esc(m2.time) + '</span>' +
                (m2.source === 'cls' ? '财联社' : '东财') +
                (m2.url ? ' · <a href="' + esc(safeUrl(m2.url)) + '" target="_blank" rel="noopener">原文 ↗</a>' : '') +
                (m2.is_current ? ' · <i>当前</i>' : '') +
                '</div>').join('') +
              '</div>'
            : '';
          const dwTags = (it.codes && it.codes.length)
            ? '<div class="news-dw-tags">' + stockTagsHtml(it.codes, it.names, 0) + '</div>'
            : '';
          body.innerHTML =
            '<div class="news-dw-title">' + esc(t || '') + '</div>' +
            '<div class="news-dw-star">' + starLabel(it) + '</div>' + dwTags + rel +
            '<div class="news-dw-text">' + esc(text) + '</div>' + links;
          // 已读标记：只影响行标题灰度，不做红点/未读计数（任务书 §3 不做信息轰炸）
          S.seen.add(uid); saveSeen(S.seen);
          const row = $list.querySelector('[data-uid="' + (window.CSS && window.CSS.escape ? window.CSS.escape(uid) : uid) + '"]');
          if (row) row.classList.add('seen');
        } catch (e) {
          wrap.querySelector('.news-dw-body').innerHTML =
            '<div class="news-empty">读取失败：' + esc(e && e.message ? e.message : String(e)) + '</div>';
        }
      }

      // ---------------------------------------------------------------- 事件

      el.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (t.closest('[data-open-kline]')) return;
        const chip = t.closest('[data-view]');
        if (chip && !chip.disabled) {
          S.view = chip.dataset.view;
          try { localStorage.setItem(LS_VIEW, S.view); } catch (e) { /* 忽略 */ }
          renderChips(); loadList(false);
          return;
        }
        const nav = t.closest('[data-nav]');
        if (nav && !nav.disabled && S.meta) {
          const dates = S.meta.dates || [];
          const i = dates.indexOf(S.date);
          const ni = nav.dataset.nav === 'prev' ? i + 1 : i - 1;
          if (ni >= 0 && ni < dates.length) { S.date = dates[ni]; load(); }
          return;
        }
        if (t.closest('[data-k="ingest"]')) { doIngest(); return; }
        if (t.closest('[data-k="qclr"]')) { $q.value = ''; S.q = ''; load(); return; }
        if (t.closest('[data-k="more"]')) { loadList(true); return; }
        const goto = t.closest('[data-goto]');
        if (goto) {
          S.view = goto.dataset.goto;
          try { localStorage.setItem(LS_VIEW, S.view); } catch (e) { /* 忽略 */ }
          renderChips(); loadList(false);
          return;
        }
        const fold = t.closest('[data-fold]');
        if (fold) {
          const rest = S.folds[fold.dataset.fold] || [];
          fold.outerHTML = rest.map(rowHtml).join('');
          return;
        }
        const row = t.closest('[data-uid]');
        if (row) { openDrawer(row.dataset.uid); }
      });

      $q.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') {
          S.q = $q.value.trim();
          load();                 // 搜索同时刷计数，否则 chip 会跟列表对不上
        } else if (ev.key === 'Escape') {
          $q.value = ''; S.q = ''; load();
        }
      });

      const onEsc = (ev) => { if (ev.key === 'Escape') closeDrawer(); };
      document.addEventListener('keydown', onEsc);

      renderTop(); renderChips(); renderIngest();
      await load();

      // unmount：清定时器/抽屉/监听，卡片不留下任何全局痕迹
      this._cleanup = () => {
        if (S.cdTimer) clearInterval(S.cdTimer);
        document.removeEventListener('keydown', onEsc);
        closeDrawer();
      };
    },

    async unmount() {
      if (this._cleanup) { this._cleanup(); this._cleanup = null; }
    },
  }],
};
