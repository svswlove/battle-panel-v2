/**
 * K线 v2 消息灯泡按钮、右侧玻璃关联快讯抽屉与交易日灯泡事件 LC Primitive（纯 ESM，零裸色值，Node 可导入）。
 * 切股时前端只读调用 GET /api/p/news/list?code=<ts_code>&days=30&view=all&limit=40，不增 kline 后端路由。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { isTiIndex } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-news-css';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);

const NEWS_CSS = `
.klv2-news-btn{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:3px;height:26px;padding:0 8px;border-radius:var(--r-base-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;cursor:pointer;transition:background .15s,border-color .15s,color .15s,box-shadow .15s;}
.klv2-news-btn:hover{border-color:var(--warn);color:var(--fg);}
.klv2-news-btn.is-lit{background:var(--warn-bg);border-color:var(--warn);color:var(--warn);box-shadow:0 0 10px var(--warn-bg);}
.klv2-news-btn.is-open{border-color:var(--warn);color:var(--fg-strong);}
.klv2-news-badge{font-family:var(--font-num);font-size:11px;font-weight:700;color:var(--warn-ink);}
.klv2-news-drawer{position:absolute;top:8px;right:8px;bottom:8px;width:340px;max-width:calc(100% - 16px);z-index:85;display:flex;flex-direction:column;border-radius:var(--r-base-md);border:1px solid var(--line);background:var(--card);backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop);color:var(--fg);overflow:hidden;}
.klv2-news-drawer[hidden]{display:none;}
.klv2-nd-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line-soft);background:var(--card2);}
.klv2-nd-title{font-size:13px;font-weight:600;color:var(--fg-strong);}
.klv2-nd-acts{display:flex;align-items:center;gap:8px;}
.klv2-nd-sw{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--dim);cursor:pointer;user-select:none;}
.klv2-nd-sw input{accent-color:var(--warn);cursor:pointer;}
.klv2-nd-list{flex:1;overflow-y:auto;padding:8px;display:flex;flex-direction:column;gap:8px;}
.klv2-nd-item{padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card2);cursor:pointer;transition:border-color .15s,background .15s;}
.klv2-nd-item:hover{border-color:var(--warn);background:var(--card3);}
.klv2-nd-item.is-imp{border-left:3px solid var(--warn);}
.klv2-nd-meta{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11px;color:var(--dim);margin-bottom:4px;}
.klv2-nd-imp{font-size:10px;padding:1px 5px;border-radius:var(--r-base-sm);background:var(--warn-bg);color:var(--warn-ink);font-weight:600;}
.klv2-nd-ttl{font-size:12px;line-height:1.45;color:var(--fg-strong);word-break:break-word;}
.klv2-nd-ft{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:6px;font-size:11px;color:var(--dim);}
.klv2-nd-loc{border:1px solid var(--line);background:var(--card);color:var(--accent-ink);font-size:11px;padding:2px 7px;border-radius:var(--r-base-pill);cursor:pointer;}
.klv2-nd-loc:hover{border-color:var(--accent);background:var(--accent-bg);}
.klv2-nd-empty{padding:24px 12px;text-align:center;font-size:12px;color:var(--dim);}
.klv2-news-tip{position:absolute;z-index:84;max-width:290px;padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--warn);background:var(--card);backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop);color:var(--fg);font-size:11px;pointer-events:none;}
.klv2-news-tip[hidden]{display:none;}
.klv2-nt-hd{font-weight:600;color:var(--warn-ink);margin-bottom:4px;}
.klv2-nt-row{line-height:1.4;margin-top:3px;color:var(--fg);}
.klv2-news-reader{position:fixed;inset:0;z-index:280;display:flex;align-items:center;justify-content:center;background:var(--card2);backdrop-filter:var(--pop-blur);padding:16px;}
.klv2-news-reader[hidden]{display:none;}
.klv2-nr-box{width:min(620px,92vw);max-height:82vh;display:flex;flex-direction:column;border-radius:var(--r-base-md);border:1px solid var(--line);background:var(--card);box-shadow:var(--shadow-pop);overflow:hidden;}
.klv2-nr-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line-soft);background:var(--card2);}
.klv2-nr-ttl{font-size:14px;font-weight:600;color:var(--fg-strong);line-height:1.4;}
.klv2-nr-meta{padding:8px 14px;font-size:11px;color:var(--dim);border-bottom:1px solid var(--line-soft);display:flex;align-items:center;justify-content:space-between;gap:8px;}
.klv2-nr-body{padding:14px;overflow-y:auto;font-size:13px;line-height:1.65;color:var(--fg);white-space:pre-wrap;word-break:break-word;}
`;

function injectNewsCss(doc) {
  if (!doc || !doc.head || doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style');
  s.id = STYLE_ID;
  s.textContent = NEWS_CSS;
  doc.head.appendChild(s);
}

/** 判断一条快讯是否为重要消息（importance >= 3 或 major == 1）。 */
export function isImportantNews(item) {
  if (!item || typeof item !== 'object') return false;
  return Number(item.importance || 0) >= 3 || Number(item.major || 0) === 1 || item.major === true;
}

/** 从快讯记录提取 YYYYMMDD 交易日（兼容 trade_date / date / pub_time / source_ts）。 */
export function extractNewsDate8(item) {
  if (!item || typeof item !== 'object') return '';
  const raw = item.trade_date || item.date || item.pub_date || item.pub_time || '';
  const digits = String(raw).replace(/\D/g, '');
  if (digits.length >= 8) return digits.slice(0, 8);
  const ts = Number(item.source_ts);
  if (Number.isFinite(ts) && ts > 1e8) {
    const d = new Date(ts < 1e12 ? ts * 1000 : ts);
    if (!Number.isNaN(d.getTime())) {
      const p = (n) => (n < 10 ? '0' + n : String(n));
      return '' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate());
    }
  }
  return '';
}

function fmtDate8(d8) {
  const s = String(d8 || '').replace(/\D/g, '');
  return s.length >= 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : String(d8 || '');
}

/** 按交易日聚合重要快讯，返回按日期升序排列的标记点列表（纯函数，Node 可单测）。 */
export function groupImportantNewsByDate(rows) {
  const map = Object.create(null);
  (Array.isArray(rows) ? rows : []).forEach((it) => {
    if (!isImportantNews(it)) return;
    const d8 = extractNewsDate8(it);
    if (!d8) return;
    if (!map[d8]) map[d8] = { date8: d8, count: 0, maxImp: 0, isMajor: false, items: [] };
    const g = map[d8];
    g.count += 1;
    g.maxImp = Math.max(g.maxImp, Number(it.importance || 0));
    if (Number(it.major || 0) === 1 || it.major === true) g.isMajor = true;
    g.items.push(it);
  });
  return Object.keys(map).sort().map((k) => map[k]);
}

/** 将聚合后的重要快讯映射到 K 线 bar 坐标序列。 */
export function buildNewsMarkerPoints(groups, bars) {
  if (!Array.isArray(groups) || !groups.length || !Array.isArray(bars) || !bars.length) return [];
  const byDay = Object.create(null);
  bars.forEach((b, idx) => {
    const d8 = String(b?.t8 || '').replace(/\D/g, '').slice(0, 8);
    if (d8) byDay[d8] = { bar: b, idx };
  });
  const out = [];
  groups.forEach((g) => {
    const hit = byDay[g.date8];
    if (!hit) return;
    out.push({
      date8: g.date8,
      time: hit.bar.time,
      low: hit.bar.low,
      idx: hit.idx,
      count: g.count,
      isMajor: g.isMajor,
      items: g.items,
    });
  });
  return out;
}

/** 轻量 LC Primitive：在有重要消息的交易日 K 线下方绘制柔和灯泡圆点标记，支持 hitTest。 */
export function createNewsMarkersPrimitive(opts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: true, points: [], screenPts: [],
  }, opts || {});
  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw: (target) => {
        S.screenPts = [];
        if (!S.chart || !S.series || !S.enabled || !Array.isArray(S.points) || !S.points.length) return;
        const ts = S.chart.timeScale();
        if (!ts) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          ctx.save();
          S.points.forEach((pt) => {
            const x0 = ts.timeToCoordinate(pt.time);
            const y0 = S.series.priceToCoordinate(pt.low);
            if (x0 == null || y0 == null) return;
            const sy = y0 + 13;
            S.screenPts.push({ x: x0, y: sy, pt });
            const cx = Math.round(x0 * hr);
            const cy = Math.round(sy * vr);
            const col = pal.warn;
            withCanvasAlpha(ctx, pt.isMajor ? 0.34 : 0.22, () => {
              ctx.fillStyle = col;
              ctx.beginPath();
              ctx.arc(cx, cy, Math.max(5, (pt.isMajor ? 7.5 : 6) * hr), 0, Math.PI * 2);
              ctx.fill();
            });
            ctx.fillStyle = col;
            ctx.beginPath();
            ctx.arc(cx, cy, Math.max(2.6, 3.2 * hr), 0, Math.PI * 2);
            ctx.fill();
          });
          ctx.restore();
        });
      },
    }),
  };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    hitTest(x, y) {
      if (!S.enabled || x == null || y == null || !S.screenPts.length) return null;
      let best = null;
      let bestD = 14;
      for (let i = 0; i < S.screenPts.length; i += 1) {
        const sp = S.screenPts[i];
        const d = Math.hypot(sp.x - x, sp.y - y);
        if (d <= bestD) { bestD = d; best = sp; }
      }
      return best ? { x: best.x, y: best.y, date8: best.pt.date8, items: best.pt.items, count: best.pt.count } : null;
    },
    getState: () => S,
  };
}

/** 创建 K 线顶栏消息灯泡、右侧关联快讯抽屉与交易日灯泡标记控制器。 */
export function createNewsBulb(store, chrome, candleChart, opts) {
  const o = opts || {};
  const doc = o.doc || (chrome?.root?.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  const fetchFn = typeof o.fetch === 'function' ? o.fetch : (typeof fetch === 'function' ? fetch : null);
  let markersEnabled = true;
  let curCode = '';
  let allNews = [];
  let impGroups = [];
  let lastBars = [];
  let fetchSeq = 0;
  let abortCtl = null;
  let bulbBtn = null;
  let drawerEl = null;
  let tipEl = null;
  let readerEl = null;
  const cleanups = [];

  const newsPrim = createNewsMarkersPrimitive({ doc, enabled: true, points: [] });

  async function fetchNewsForCode(code) {
    const c = String(code || '').trim().toUpperCase();
    curCode = c;
    if (abortCtl) { try { abortCtl.abort(); } catch (e) {} abortCtl = null; }
    const seq = ++fetchSeq;
    if (!c || isTiIndex(c) || !fetchFn) {
      allNews = []; impGroups = []; syncUi(); return [];
    }
    try {
      const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      abortCtl = ctl;
      const url = '/api/p/news/list?code=' + encodeURIComponent(c) + '&days=30&view=all&limit=40';
      const res = await fetchFn(url, ctl ? { cache: 'no-store', signal: ctl.signal } : { cache: 'no-store' });
      if (!res || !res.ok) throw new Error('HTTP ' + (res ? res.status : 0));
      const data = await res.json().catch(() => null);
      if (seq !== fetchSeq) return allNews;
      const rows = Array.isArray(data?.rows) ? data.rows : (Array.isArray(data?.items) ? data.items : []);
      allNews = rows;
      impGroups = groupImportantNewsByDate(rows);
      syncUi();
      return allNews;
    } catch (err) {
      if (err?.name !== 'AbortError' && seq === fetchSeq) {
        allNews = []; impGroups = []; syncUi();
      }
      return [];
    }
  }

  function updatePrim() {
    const pts = buildNewsMarkerPoints(impGroups, lastBars);
    newsPrim.update({ enabled: markersEnabled, palette: doc ? readPalette(doc) : null, points: pts });
    return pts;
  }

  function syncUi() {
    updatePrim();
    if (!bulbBtn) return;
    const impCount = allNews.filter(isImportantNews).length;
    bulbBtn.classList.toggle('is-lit', impCount > 0);
    bulbBtn.classList.toggle('is-open', isOpen());
    const badge = bulbBtn.querySelector('.klv2-news-badge');
    if (badge) {
      badge.textContent = impCount > 0 ? String(impCount) : '';
      badge.hidden = impCount <= 0;
    }
    bulbBtn.title = impCount > 0 ? `近30日有 ${impCount} 条重要关联快讯` : '关联快讯（近30日）';
    if (isOpen()) renderDrawer();
  }

  function locateDate(date8) {
    const d8 = String(date8 || '').replace(/\D/g, '').slice(0, 8);
    if (!d8 || !lastBars.length) return false;
    const idx = lastBars.findIndex((b) => String(b?.t8 || '').replace(/\D/g, '').slice(0, 8) === d8);
    if (idx < 0) return false;
    try {
      const handle = candleChart?.getLcHandle?.();
      const ts = handle?.chart?.timeScale?.();
      if (ts && typeof ts.setVisibleLogicalRange === 'function') {
        const span = 30;
        ts.setVisibleLogicalRange({ from: Math.max(-2, idx - span), to: Math.min(lastBars.length + 3, idx + span) });
      }
      candleChart?.setAnchorDate?.(d8);
      chrome?.showToast?.('已定位至 ' + fmtDate8(d8) + ' K线', 'ok');
    } catch (e) {}
    return true;
  }

  if (!doc || !chrome?.els?.head || !chrome?.els?.stage) {
    return {
      onStockChange: fetchNewsForCode,
      onCandleData: (bars) => { lastBars = Array.isArray(bars) ? bars : []; updatePrim(); },
      onCrosshairMove: () => {},
      onChartClick: () => false,
      setMarkersEnabled: (v) => { markersEnabled = !!v; updatePrim(); },
      locateDate,
      applyTheme: () => {},
      close: () => {},
      isOpen: () => false,
      getNewsPrimitive: () => newsPrim,
      destroy: () => {},
    };
  }

  injectNewsCss(doc);
  try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(newsPrim); } catch (e) {}

  bulbBtn = doc.createElement('button');
  bulbBtn.type = 'button';
  bulbBtn.className = 'klv2-news-btn';
  bulbBtn.dataset.act = 'news-bulb';
  bulbBtn.title = '关联快讯（近30日）';
  bulbBtn.innerHTML = '<span aria-hidden="true">💡</span><span class="klv2-news-badge" hidden></span>';
  const watchBtn = chrome.els.watchBtn;
  if (watchBtn && watchBtn.parentNode) watchBtn.parentNode.insertBefore(bulbBtn, watchBtn);
  else chrome.els.head.appendChild(bulbBtn);

  drawerEl = doc.createElement('aside');
  drawerEl.className = 'klv2-news-drawer notranslate';
  drawerEl.setAttribute('translate', 'no');
  drawerEl.hidden = true;
  chrome.els.stage.appendChild(drawerEl);

  tipEl = doc.createElement('div');
  tipEl.className = 'klv2-news-tip notranslate';
  tipEl.setAttribute('translate', 'no');
  tipEl.hidden = true;
  chrome.els.candlePane.appendChild(tipEl);

  function closeReader() { if (readerEl) readerEl.hidden = true; }
  async function openReader(item) {
    if (!item) return;
    if (!readerEl || !doc.body.contains(readerEl)) {
      readerEl = doc.createElement('div');
      readerEl.className = 'klv2-news-reader notranslate';
      readerEl.setAttribute('translate', 'no');
      doc.body.appendChild(readerEl);
      readerEl.addEventListener('click', (ev) => {
        if (ev.target === readerEl || ev.target?.closest?.('[data-nr-close]')) closeReader();
        const loc = ev.target?.closest?.('[data-nr-loc]');
        if (loc) { closeReader(); locateDate(loc.dataset.nrLoc); }
      });
    }
    const d8 = extractNewsDate8(item);
    let content = item.content || item.summary || '';
    const renderBox = (bodyText) => {
      const ttl = item.title_show || item.title || '关联快讯';
      const meta = [fmtDate8(d8), item.time || '', item.source || ''].filter(Boolean).join(' · ');
      readerEl.innerHTML = `<div class="klv2-nr-box" role="dialog">`
        + `<div class="klv2-nr-hd"><div class="klv2-nr-ttl">${esc(ttl)}</div><button type="button" class="klv2-mini-btn" data-nr-close="1">✕</button></div>`
        + `<div class="klv2-nr-meta"><span>${esc(meta)}</span>`
        + (d8 ? `<button type="button" class="klv2-nd-loc" data-nr-loc="${esc(d8)}">定位到当日 K 线</button>` : '')
        + `</div><div class="klv2-nr-body">${esc(bodyText || ttl)}</div></div>`;
      readerEl.hidden = false;
    };
    renderBox(content || (item.uid ? '正在加载正文…' : ''));
    if (!content && item.uid && fetchFn) {
      try {
        const r = await fetchFn('/api/p/news/item?uid=' + encodeURIComponent(item.uid), { cache: 'no-store' });
        if (r && r.ok) {
          const j = await r.json().catch(() => null);
          const full = j?.content || j?.item?.content || j?.title_show || '';
          if (full && readerEl && !readerEl.hidden) renderBox(full);
        }
      } catch (e) {}
    }
  }

  function renderDrawer(filterDate8) {
    const list = filterDate8 ? allNews.filter((it) => extractNewsDate8(it) === filterDate8) : allNews;
    const rowsHtml = list.length ? list.map((it, i) => {
      const imp = isImportantNews(it);
      const d8 = extractNewsDate8(it);
      const ttl = it.title_show || it.title || it.summary || '（无标题）';
      const impTag = imp ? `<span class="klv2-nd-imp">${Number(it.major) === 1 ? '必看' : ('重要 ★' + (it.importance || 3))}</span>` : '';
      return `<div class="klv2-nd-item${imp ? ' is-imp' : ''}" data-nd-idx="${i}">`
        + `<div class="klv2-nd-meta"><span>${esc(fmtDate8(d8))}${it.time ? (' ' + esc(it.time)) : ''}</span>${impTag}</div>`
        + `<div class="klv2-nd-ttl">${esc(ttl)}</div>`
        + `<div class="klv2-nd-ft"><span>${esc(it.source || '')}</span>`
        + (d8 ? `<button type="button" class="klv2-nd-loc" data-nd-loc="${esc(d8)}">定位K线</button>` : '')
        + `</div></div>`;
    }).join('') : '<div class="klv2-nd-empty">近 30 日暂无关联快讯</div>';
    drawerEl.innerHTML = `<div class="klv2-nd-hd"><span class="klv2-nd-title">关联快讯 (${list.length})</span>`
      + `<div class="klv2-nd-acts"><label class="klv2-nd-sw" title="在K线下方显示重要消息灯泡标记"><input type="checkbox" data-nd-marks="1"${markersEnabled ? ' checked' : ''}><span>K线标记</span></label>`
      + `<button type="button" class="klv2-mini-btn" data-nd-close="1">✕</button></div></div>`
      + `<div class="klv2-nd-list">${rowsHtml}</div>`;
    drawerEl._shownList = list;
  }

  function close() {
    if (drawerEl) drawerEl.hidden = true;
    if (tipEl) tipEl.hidden = true;
    closeReader();
    if (bulbBtn) bulbBtn.classList.remove('is-open');
  }
  const isOpen = () => !!(drawerEl && !drawerEl.hidden) || !!(readerEl && !readerEl.hidden);

  function open(filterDate8) {
    renderDrawer(filterDate8);
    drawerEl.hidden = false;
    bulbBtn.classList.add('is-open');
  }

  const onBulbClick = (ev) => { ev.stopPropagation(); if (drawerEl && !drawerEl.hidden) close(); else open(); };
  bulbBtn.addEventListener('click', onBulbClick);
  cleanups.push(() => bulbBtn.removeEventListener('click', onBulbClick));

  const onDrawerClick = (ev) => {
    const t = ev.target;
    if (t.closest?.('[data-nd-close]')) return close();
    const mk = t.closest?.('[data-nd-marks]');
    if (mk) { markersEnabled = !!mk.checked; updatePrim(); return; }
    const loc = t.closest?.('[data-nd-loc]');
    if (loc) { ev.stopPropagation(); locateDate(loc.dataset.ndLoc); return; }
    const row = t.closest?.('[data-nd-idx]');
    if (row && Array.isArray(drawerEl._shownList)) {
      const item = drawerEl._shownList[Number(row.dataset.ndIdx)];
      if (item) openReader(item);
    }
  };
  drawerEl.addEventListener('click', onDrawerClick);
  cleanups.push(() => drawerEl.removeEventListener('click', onDrawerClick));

  function onCrosshairMove(x, y) {
    if (!tipEl) return;
    const hit = newsPrim.hitTest(x, y);
    if (!hit) { tipEl.hidden = true; return; }
    const heads = hit.items.slice(0, 3).map((it) => `<div class="klv2-nt-row">• ${esc(it.title_show || it.title || '')}</div>`).join('');
    tipEl.innerHTML = `<div class="klv2-nt-hd">💡 ${esc(fmtDate8(hit.date8))} · ${hit.count} 条重要消息</div>${heads}`;
    tipEl.hidden = false;
    const pw = chrome.els.candlePane.clientWidth || 600;
    tipEl.style.left = Math.min(Math.max(8, hit.x + 10), Math.max(8, pw - 300)) + 'px';
    tipEl.style.top = Math.max(8, hit.y - 64) + 'px';
  }

  function onChartClick(x, y) {
    const hit = newsPrim.hitTest(x, y);
    if (!hit) return false;
    if (hit.items.length === 1) openReader(hit.items[0]);
    else open(hit.date8);
    return true;
  }

  return {
    onStockChange: fetchNewsForCode,
    onCandleData(bars) { lastBars = Array.isArray(bars) ? bars : []; updatePrim(); },
    onCrosshairMove,
    onChartClick,
    setMarkersEnabled(v) { markersEnabled = !!v; updatePrim(); if (isOpen()) renderDrawer(); },
    locateDate,
    applyTheme() { newsPrim.setPalette(readPalette(doc)); },
    close,
    isOpen,
    getNewsPrimitive: () => newsPrim,
    destroy() {
      close();
      if (abortCtl) { try { abortCtl.abort(); } catch (e) {} abortCtl = null; }
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      if (bulbBtn && bulbBtn.parentNode) bulbBtn.parentNode.removeChild(bulbBtn);
      if (drawerEl && drawerEl.parentNode) drawerEl.parentNode.removeChild(drawerEl);
      if (tipEl && tipEl.parentNode) tipEl.parentNode.removeChild(tipEl);
      if (readerEl && readerEl.parentNode) readerEl.parentNode.removeChild(readerEl);
      bulbBtn = null; drawerEl = null; tipEl = null; readerEl = null;
    },
  };
}
