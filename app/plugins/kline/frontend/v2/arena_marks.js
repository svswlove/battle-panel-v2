/**
 * K线 v2 多宠同图买卖点像素旗帜、1R 止损虚线与白盒论据气泡挂件（纯 ESM，零裸色值，零 sim 耦合，Node 可导入）。
 */
import { d8Of, esc, fmt, lsGet, lsSet, num, readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { isTiIndex } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-arena-marks-css';
const LS_KEY = 'v2.kline.arenaMarks';

const PAL_KEY_OF = Object.freeze({
  amber: 'warn',
  cyan: 'cyan',
  violet: 'purple',
  coral: 'up',
  mint: 'down',
  sakura: 'signalMain',
  cobalt: 'accent',
  tangerine: 'mfOrange',
});

const DEFAULT_AVATAR_ROWS = Object.freeze([
  '..KK........KK..',
  '.KLPK......KPLK.',
  '.KPPKKKKKKKKPPK.',
  '.KPPPPPPPPPPPPK.',
  'KPLLPPPPPPPPLLPK',
  'KPWWKPPPPPPKWWPK',
  'KPWKKPPPPPPKKWPK',
  'KPPPPPPAAAPPPPPK',
  'KKPPPPPPPPPPPPKK',
  '.KDPPPKPPKPPPDK.',
  '..KKDDDDDDDDKK..',
  '...KPPPPPPPPK...',
  '..KPLLPPPPLLPK..',
  '..KPDPKKKKPDPK..',
  '..KKK......KKK..',
  '................',
]);

const fmtDate8 = (d8) => {
  const s = d8Of(d8);
  return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : String(d8 || '');
};

const ARENA_CSS = `
.klv2-arena-btn{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:4px;height:26px;padding:0 8px;border-radius:var(--r-base-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;font-weight:600;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard);}
.klv2-arena-btn:hover{border-color:var(--accent);color:var(--fg-strong);}
.klv2-arena-btn.is-on{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg);}
.klv2-arena-btn.is-lit.is-on{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink);}
.klv2-arena-cnt{font-family:var(--font-num);font-size:11px;font-weight:700;}
.klv2-arena-tip{position:absolute;z-index:86;max-width:310px;padding:8px 10px;border-radius:var(--r-base-sm);border:1px solid var(--accent);background:var(--card);box-shadow:var(--shadow-pop);backdrop-filter:var(--pop-blur);color:var(--fg);font-size:11px;pointer-events:none;display:flex;flex-direction:column;gap:5px;}
.klv2-arena-tip[hidden],[data-aa-disabled="1"] .klv2-arena-btn,[data-aa-disabled="1"] .klv2-arena-tip{display:none;}
.klv2-at-item{display:flex;flex-direction:column;gap:3px;padding-top:4px;border-top:1px dashed var(--line-soft);}
.klv2-at-item:first-child{padding-top:0;border-top:0;}
.klv2-at-hd{display:flex;align-items:center;gap:5px;flex-wrap:wrap;font-weight:700;color:var(--fg-strong);}
.klv2-at-side{padding:0 5px;border-radius:var(--r-base-sm);font-size:10px;font-weight:700;}
.klv2-at-side.is-buy{background:var(--up-bg);color:var(--up-ink);}
.klv2-at-side.is-sell{background:var(--down-bg);color:var(--down-ink);}
.klv2-at-side.is-stop{background:var(--warn-bg);color:var(--warn-ink);}
.klv2-at-meta{font-family:var(--font-mono);font-size:10px;color:var(--dim);}
.klv2-at-th{line-height:1.42;color:var(--fg);word-break:break-word;}
.klv2-at-av{display:inline-block;vertical-align:middle;flex:0 0 auto;}
.klv2-at-av.is-tc-amber{--kl-pet-c:var(--warn);} .klv2-at-av.is-tc-cyan{--kl-pet-c:var(--cyan-300);} .klv2-at-av.is-tc-violet{--kl-pet-c:var(--purple-300);} .klv2-at-av.is-tc-coral{--kl-pet-c:var(--up);}
.klv2-at-av.is-tc-mint{--kl-pet-c:var(--down);} .klv2-at-av.is-tc-sakura{--kl-pet-c:var(--signal-main);} .klv2-at-av.is-tc-cobalt{--kl-pet-c:var(--accent);} .klv2-at-av.is-tc-tangerine{--kl-pet-c:var(--mf-orange);}
.klv2-at-av .px-P{fill:var(--kl-pet-c,var(--accent));} .klv2-at-av .px-L{fill:var(--fg-strong);} .klv2-at-av .px-D{fill:var(--kl-pet-c,var(--accent));}
.klv2-at-av .px-K{fill:var(--bg);} .klv2-at-av .px-W{fill:var(--fg-strong);} .klv2-at-av .px-A{fill:var(--mf-orange);}
`;

export function resolvePetCanvasColor(pal, themeColor) {
  const key = PAL_KEY_OF[String(themeColor || '').trim().toLowerCase()] || 'accent';
  return (pal && pal[key]) || pal?.accent || 'currentColor';
}

function normRows(rows) {
  if (!Array.isArray(rows) || rows.length !== 16) return DEFAULT_AVATAR_ROWS;
  for (let i = 0; i < 16; i += 1) {
    if (typeof rows[i] !== 'string' || rows[i].length !== 16) return DEFAULT_AVATAR_ROWS;
  }
  return rows;
}

function miniAvatarSvg(rows, themeColor) {
  const grid = normRows(rows);
  const tc = PAL_KEY_OF[themeColor] ? themeColor : 'cobalt';
  const rects = [];
  for (let y = 0; y < 16; y += 1) {
    let x = 0;
    while (x < 16) {
      const ch = grid[y][x];
      let end = x + 1;
      while (end < 16 && grid[y][end] === ch) end += 1;
      if (ch !== '.' && 'PLDKWA'.includes(ch)) rects.push(`<rect x="${x}" y="${y}" width="${end - x}" height="1" class="px-${ch}"/>`);
      x = end;
    }
  }
  return `<svg class="klv2-at-av is-tc-${tc}" viewBox="0 0 16 16" width="16" height="16" shape-rendering="crispEdges" aria-hidden="true">${rects.join('')}</svg>`;
}

function paintPixelAvatar(ctx, rows, x, y, pxSize, primaryColor, pal) {
  const grid = normRows(rows);
  const cell = pxSize / 16;
  const cMap = {
    P: primaryColor,
    L: pal?.fgStrong || primaryColor,
    D: primaryColor,
    K: pal?.bg || 'currentColor',
    W: pal?.fgStrong || 'currentColor',
    A: pal?.mfOrange || primaryColor,
  };
  for (let r = 0; r < 16; r += 1) {
    let c = 0;
    while (c < 16) {
      const ch = grid[r][c];
      let end = c + 1;
      while (end < 16 && grid[r][end] === ch) end += 1;
      if (ch !== '.' && cMap[ch]) {
        ctx.fillStyle = cMap[ch];
        ctx.fillRect(Math.round(x + c * cell), Math.round(y + r * cell), Math.max(1, Math.round((end - c) * cell)), Math.max(1, Math.round(cell)));
      }
      c = end;
    }
  }
}

export function matchArenaMarksToBars(marks, bars) {
  if (!Array.isArray(marks) || !marks.length || !Array.isArray(bars) || !bars.length) return [];
  const byDay = Object.create(null);
  const minuteByDay = Object.create(null);
  const dayList = [];
  bars.forEach((b, idx) => {
    const digits = String(b?.t8 ?? '').replace(/\D/g, '');
    const d8 = digits.slice(0, 8);
    if (d8.length !== 8) return;
    byDay[d8] = { bar: b, idx, d8 };
    dayList.push({ bar: b, idx, d8 });
    if (digits.length >= 12) (minuteByDay[d8] ||= []).push({ bar: b, idx, hm: digits.slice(8, 12) });
  });
  if (!dayList.length) return [];

  const buyStack = Object.create(null);
  const sellStack = Object.create(null);
  const out = [];
  marks.forEach((m) => {
    const md8 = d8Of(m?.trade_date);
    if (md8.length !== 8) return;
    let hit = null;
    if (minuteByDay[md8]?.length) {
      const targetHm = String(m?.time_hm || '15:00').replace(/\D/g, '').slice(0, 4).padEnd(4, '0');
      const arr = minuteByDay[md8];
      hit = arr.find((x) => x.hm >= targetHm) || arr[arr.length - 1];
    } else if (byDay[md8]) {
      hit = byDay[md8];
    } else {
      hit = dayList.find((x) => x.d8 >= md8);
    }
    if (!hit) return;
    const isBuy = String(m.side || '').toUpperCase() === 'BUY';
    const stackMap = isBuy ? buyStack : sellStack;
    const slot = stackMap[hit.idx] || 0;
    stackMap[hit.idx] = slot + 1;
    out.push({
      mark: m,
      isBuy,
      slot,
      barIdx: hit.idx,
      time: hit.bar.time,
      anchorPrice: isBuy ? Number(hit.bar.low) : Number(hit.bar.high),
    });
  });
  return out;
}

export function createArenaMarksPrimitive(opts) {
  const S = { chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: true, points: [], stopLines: [], screenBoxes: [], ...(opts || {}) };
  const req = () => { try { S.requestUpdate?.(); } catch {} };

  const view = {
    zOrder: () => 'top',
    renderer: () => ({
      draw(target) {
        S.screenBoxes = [];
        const ts = (S.chart && S.series && S.enabled) ? S.chart.timeScale() : null;
        if (!ts || (!S.points?.length && !S.stopLines?.length)) return;
        const pal = S.palette || readPalette(S.doc);
        target.useBitmapCoordinateSpace(({ context: ctx, bitmapSize, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          ctx.save();
          const paneW = bitmapSize.width / Math.max(0.5, hr);

          // 1. 绘制各席位在持仓位的 1R 止损虚线与右侧像素战袍铭牌
          const pillYs = [];
          (S.stopLines || []).forEach((sl) => {
            const px = num(sl?.stop_loss_1r);
            if (!(px > 0)) return;
            const yCss = S.series.priceToCoordinate(px);
            if (yCss == null || yCss < 4 || yCss > (bitmapSize.height / Math.max(0.5, vr)) - 4) return;
            const color = resolvePetCanvasColor(pal, sl.theme_color);
            const py = Math.round(yCss * vr);
            withCanvasAlpha(ctx, 0.72, () => {
              ctx.strokeStyle = color;
              ctx.lineWidth = Math.max(1, 1.25 * hr);
              ctx.setLineDash([Math.round(5 * hr), Math.round(4 * hr)]);
              ctx.beginPath();
              ctx.moveTo(0, py);
              ctx.lineTo(bitmapSize.width, py);
              ctx.stroke();
              ctx.setLineDash([]);
            });

            let tagY = yCss;
            while (pillYs.some((prev) => Math.abs(prev - tagY) < 17)) tagY += 18;
            pillYs.push(tagY);
            const label = `${String(sl.name || sl.agent_id).slice(0, 4)} 1R ${px.toFixed(2)}`;
            ctx.font = `${Math.round(10 * hr)}px sans-serif`;
            const tw = ctx.measureText(label).width / hr;
            const bw = Math.round(tw + 24), bh = 16;
            const bx = Math.max(8, paneW - bw - 6), by = tagY - bh / 2;
            ctx.fillStyle = pal.card2 || pal.card;
            ctx.strokeStyle = color;
            ctx.lineWidth = Math.max(1, 1.2 * hr);
            ctx.beginPath();
            ctx.rect(Math.round(bx * hr), Math.round(by * vr), Math.round(bw * hr), Math.round(bh * vr));
            ctx.fill();
            ctx.stroke();
            paintPixelAvatar(ctx, sl.avatar_rows, (bx + 3) * hr, (by + 2) * vr, 12 * hr, color, pal);
            ctx.fillStyle = color;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(label, Math.round((bx + 18) * hr), Math.round((by + bh / 2) * vr));
            S.screenBoxes.push({ x0: bx, y0: by, x1: bx + bw, y1: by + bh, kind: 'stop', item: sl });
          });

          // 2. 绘制多宠同图 BUY（下沿实心上指旗帜）/ SELL（上沿空心下指旗帜）
          (S.points || []).forEach((pt) => {
            const xCss = ts.timeToCoordinate(pt.time);
            const anchorY = S.series.priceToCoordinate(pt.anchorPrice);
            if (xCss == null || anchorY == null) return;
            const color = resolvePetCanvasColor(pal, pt.mark.theme_color);
            const bw = 30, bh = 16;
            const cy = pt.isBuy ? (anchorY + 19 + pt.slot * 21) : (anchorY - 19 - pt.slot * 21);
            const bx = xCss - bw / 2, by = cy - bh / 2;

            // 指向 K 线高低点的三角尖角
            ctx.fillStyle = color;
            ctx.beginPath();
            if (pt.isBuy) {
              ctx.moveTo(Math.round(xCss * hr), Math.round((by - 5) * vr));
              ctx.lineTo(Math.round((xCss - 4) * hr), Math.round(by * vr));
              ctx.lineTo(Math.round((xCss + 4) * hr), Math.round(by * vr));
            } else {
              ctx.moveTo(Math.round(xCss * hr), Math.round((by + bh + 5) * vr));
              ctx.lineTo(Math.round((xCss - 4) * hr), Math.round((by + bh) * vr));
              ctx.lineTo(Math.round((xCss + 4) * hr), Math.round((by + bh) * vr));
            }
            ctx.closePath();
            ctx.fill();

            // 买点实心战袍底 vs 卖点空心描边底
            ctx.fillStyle = pt.isBuy ? color : (pal.card || pal.bg);
            ctx.strokeStyle = color;
            ctx.lineWidth = Math.max(1.2, 1.6 * hr);
            ctx.beginPath();
            ctx.rect(Math.round(bx * hr), Math.round(by * vr), Math.round(bw * hr), Math.round(bh * vr));
            ctx.fill();
            ctx.stroke();

            paintPixelAvatar(ctx, pt.mark.avatar_rows, (bx + 2) * hr, (by + 2) * vr, 12 * hr, pt.isBuy ? (pal.bg || color) : color, pal);
            ctx.fillStyle = pt.isBuy ? (pal.bg || pal.fgStrong) : color;
            ctx.font = `bold ${Math.round(10 * hr)}px sans-serif`;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(pt.isBuy ? 'B' : 'S', Math.round((bx + 22) * hr), Math.round((by + bh / 2 + 0.5) * vr));

            S.screenBoxes.push({ x0: bx - 2, y0: by - 4, x1: bx + bw + 2, y1: by + bh + 4, kind: 'mark', item: pt.mark });
          });

          ctx.restore();
        });
      },
    }),
  };

  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = S.series = S.requestUpdate = null; },
    paneViews: () => [view],
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPalette(pal) { S.palette = pal || null; req(); },
    hitTest(x, y) {
      if (!S.enabled || x == null || y == null || !S.screenBoxes.length) return null;
      const hits = S.screenBoxes.filter((b) => x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1);
      return hits.length ? { x, y, hits } : null;
    },
    getState: () => S,
  };
}

export function createArenaMarksAddon(store, chrome, candleChart, opts) {
  const o = opts || {}, doc = o.doc || chrome?.root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
  const win = o.win || doc?.defaultView || (typeof window !== 'undefined' ? window : null);
  const fetchFn = typeof o.fetch === 'function' ? o.fetch : (typeof fetch === 'function' ? fetch : null);
  const mounted = Boolean(doc && chrome?.els?.head && chrome?.els?.candlePane);
  let enabled = lsGet(LS_KEY) !== '0', blindMuted = false, pluginUnavailableUntil = 0, rawMarks = [], rawStops = [], lastBars = [], fetchSeq = 0, abortCtl = null, btnEl = null, tipEl = null;
  const cleanups = [], prim = createArenaMarksPrimitive({ doc, enabled, points: [], stopLines: [] });
  const isGlobalOff = () => (pluginUnavailableUntil > Date.now()) || lsGet('v2.aa.disabled') === '1' || doc?.documentElement?.getAttribute?.('data-aa-disabled') === '1';

  const updatePrim = () => {
    const show = enabled && !blindMuted && !isGlobalOff();
    const pts = show ? matchArenaMarksToBars(rawMarks, lastBars) : [];
    prim.update({ enabled: show, palette: doc ? readPalette(doc) : null, points: pts, stopLines: show ? rawStops : [] });
    return pts;
  };

  function syncBtn() {
    updatePrim();
    if (!btnEl) return;
    const total = rawMarks.length + rawStops.length;
    btnEl.hidden = blindMuted || isGlobalOff();
    btnEl.classList.toggle('is-on', enabled);
    btnEl.classList.toggle('is-lit', total > 0);
    btnEl.setAttribute('aria-pressed', String(enabled));
    const cnt = btnEl.querySelector('.klv2-arena-cnt');
    if (cnt) { cnt.textContent = total > 0 ? String(total) : ''; cnt.hidden = total <= 0; }
    btnEl.title = total > 0
      ? `AI 席位同图买卖点与 1R 止损线（共 ${rawMarks.length} 笔成交 / ${rawStops.length} 条止损线，点击开关）`
      : 'AI 席位同图买卖点与 1R 止损线（点击开关）';
  }

  function currentReplayQuery() {
    const sh = win?.__v2SimShell;
    if (!sh?.isReplay?.()) return '';
    const sess = sh.getSession?.() || {};
    const uid = String(sess.session_id || '').trim();
    if (!uid) return '';
    const d8 = d8Of(sess.as_of_date);
    const hm = String(sess.as_of_time || '').trim();
    return `&replay_uid=${encodeURIComponent(uid)}${d8 ? `&as_of_date=${encodeURIComponent(d8)}` : ''}${hm ? `&as_of_time=${encodeURIComponent(hm)}` : ''}`;
  }

  async function fetchMarksForCode(code) {
    const c = String(code || store?.get?.()?.code || '').trim().toUpperCase(), seq = ++fetchSeq;
    if (abortCtl) { try { abortCtl.abort(); } catch {} abortCtl = null; }
    if (!c || isTiIndex(c) || !fetchFn || blindMuted || isGlobalOff()) { rawMarks = []; rawStops = []; syncBtn(); return []; }
    if (win?.location && !o.fetch) {
      const sname = String(chrome?.getHeaderName?.() || store?.get?.()?.name || '').trim();
      import('/plugins/agent_arena/frontend/companion_overlay.js?v=0.9.0').then((m) => m?.syncCompanionStockContext?.({ code: c, name: sname })).catch(() => {});
    }
    try {
      const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      abortCtl = ctl;
      const url = `/api/p/agent_arena/kline_marks?code=${encodeURIComponent(c)}${currentReplayQuery()}`;
      const res = await fetchFn(url, ctl ? { cache: 'no-store', signal: ctl.signal } : { cache: 'no-store' });
      if (res?.status === 404) { pluginUnavailableUntil = Date.now() + 300000; rawMarks = []; rawStops = []; syncBtn(); return []; }
      if (!res?.ok) throw new Error(`HTTP ${res?.status || 0}`);
      pluginUnavailableUntil = 0;
      const data = await res.json().catch(() => null);
      if (seq !== fetchSeq) return rawMarks;
      rawMarks = Array.isArray(data?.marks) ? data.marks : [];
      rawStops = Array.isArray(data?.stop_lines) ? data.stop_lines : [];
      syncBtn();
      return rawMarks;
    } catch (err) {
      if (err?.name !== 'AbortError' && seq === fetchSeq) { rawMarks = []; rawStops = []; syncBtn(); }
      return [];
    }
  }

  if (mounted) {
    if (doc.head && !doc.getElementById(STYLE_ID)) doc.head.appendChild(Object.assign(doc.createElement('style'), { id: STYLE_ID, textContent: ARENA_CSS }));
    try { candleChart?.getLcHandle?.()?.candleSeries?.attachPrimitive?.(prim); } catch {}
    btnEl = Object.assign(doc.createElement('button'), {
      type: 'button',
      className: 'klv2-arena-btn',
      innerHTML: '<span aria-hidden="true">🐾</span><span>AI</span><span class="klv2-arena-cnt" hidden></span>',
    });
    btnEl.dataset.act = 'arena-marks';
    if (chrome.els.watchBtn?.parentNode) chrome.els.watchBtn.parentNode.insertBefore(btnEl, chrome.els.watchBtn);
    else chrome.els.head.appendChild(btnEl);

    tipEl = Object.assign(doc.createElement('div'), { className: 'klv2-arena-tip notranslate', hidden: true });
    tipEl.setAttribute('translate', 'no');
    chrome.els.candlePane.appendChild(tipEl);

    const on = (el, ev, fn) => { if (!el?.addEventListener) return; el.addEventListener(ev, fn); cleanups.push(() => el.removeEventListener(ev, fn)); };
    on(btnEl, 'click', (ev) => {
      ev.stopPropagation();
      enabled = !enabled;
      lsSet(LS_KEY, enabled ? '1' : '0');
      if (!enabled && tipEl) tipEl.hidden = true;
      syncBtn();
      chrome?.showToast?.(enabled ? '🐾 已开启多宠同图买卖点与 1R 止损线' : '🐾 已隐藏多宠同图买卖点', 'ok');
      if (enabled && !rawMarks.length && !rawStops.length) void fetchMarksForCode(store?.get?.()?.code);
    });
    on(win, 'panel:sim-clock-change', () => {
      const c = store?.get?.()?.code;
      if (c && !blindMuted && !isGlobalOff()) void fetchMarksForCode(c);
    });
    on(doc, 'aa:enabled-change', () => {
      const c = store?.get?.()?.code;
      if (isGlobalOff()) { rawMarks = []; rawStops = []; if (tipEl) tipEl.hidden = true; syncBtn(); }
      else if (c && !blindMuted) void fetchMarksForCode(c);
      else syncBtn();
    });
    syncBtn();
  }

  return {
    onStockChange: fetchMarksForCode,
    onCandleData(bars) { lastBars = Array.isArray(bars) ? bars : []; updatePrim(); },
    onCrosshairMove(x, y) {
      if (!tipEl) return;
      const hit = prim.hitTest(x, y);
      if (!hit) { tipEl.hidden = true; return; }
      tipEl.innerHTML = hit.hits.slice(0, 4).map((h) => {
        const it = h.item;
        const av = miniAvatarSvg(it.avatar_rows, it.theme_color);
        if (h.kind === 'stop') {
          return `<div class="klv2-at-item"><div class="klv2-at-hd">${av}<span>${esc(it.name)}</span><span class="klv2-at-side is-stop">1R 止损 ${fmt(it.stop_loss_1r)}</span></div><div class="klv2-at-meta">在持 ${esc(it.qty || 0)} 股${it.avg_cost ? ` · 成本 ${fmt(it.avg_cost)}` : ''}</div></div>`;
        }
        const isBuy = String(it.side || '').toUpperCase() === 'BUY';
        const slTxt = num(it.stop_loss_1r) > 0 ? ` · 1R止损 ${fmt(it.stop_loss_1r)}` : '';
        return `<div class="klv2-at-item"><div class="klv2-at-hd">${av}<span>${esc(it.name)}</span><span class="klv2-at-side ${isBuy ? 'is-buy' : 'is-sell'}">${isBuy ? '▲ 买入' : '▼ 卖出'} @ ${fmt(it.price)}</span></div><div class="klv2-at-meta">${esc(fmtDate8(it.trade_date))} ${esc(it.time_hm || '')}${it.qty ? ` · ${esc(it.qty)}股` : ''}${esc(slTxt)}</div>${it.thesis ? `<div class="klv2-at-th">“${esc(it.thesis)}”</div>` : ''}</div>`;
      }).join('');
      tipEl.hidden = false;
      const paneW = chrome.els.candlePane.clientWidth || 640;
      tipEl.style.left = `${Math.min(Math.max(8, hit.x + 12), Math.max(8, paneW - 320))}px`;
      tipEl.style.top = `${Math.max(8, hit.y - 76)}px`;
    },
    onChartClick: () => false,
    setBlindMuted(v) { blindMuted = !!v; if (blindMuted && tipEl) tipEl.hidden = true; syncBtn(); },
    setMarkersEnabled(v) { enabled = !!v; syncBtn(); },
    applyTheme() { if (mounted) prim.setPalette(readPalette(doc)); },
    close() { if (tipEl) tipEl.hidden = true; },
    isOpen: () => false,
    getArenaPrimitive: () => prim,
    destroy() {
      if (abortCtl) { try { abortCtl.abort(); } catch {} abortCtl = null; }
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch {} });
      [btnEl, tipEl].forEach((el) => el?.parentNode?.removeChild(el));
      btnEl = tipEl = null;
    },
  };
}
