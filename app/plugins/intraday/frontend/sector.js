// intraday 卡 · 板块轮动·当天（四象/网格视图、高亮联动、浮层与事件委托）
import { esc, num, clsUp } from './format.js';
import { snapsOf, latestOf, chgValOf, valOf, lineD } from './caliber.js';
import { quadHtml } from './sector_quad.js';
import { formatCelestialTip } from '../../../web/shared/quad_celestial.js';

const GRID_K = 12;
const CAL_NAMES = { rel: '超额强度（板块−沪深全A amv_pct）', abs: '绝对 amv_pct', contrib: '增量贡献（Δ占比，‰）', amt: '成交额占比' };
const sgn = (v, d) => (v == null ? '—' : `${v > 0 ? '+' : ''}${num(v, d)}`);
const clearHover = (st) => { const had = !!st.hover; st.hover = null; applyHl(st); hideTip(st); if (had && typeof st.hooks?.onHoverBoard === 'function') st.hooks.onHoverBoard(null); };
const emitHover = (st) => { if (typeof st.hooks?.onHoverBoard === 'function') st.hooks.onHoverBoard(st.hover || null); };
const btn = (on, act, k, v, label) => `<button class="${on ? 'on' : ''}" data-act="${act}" data-k="${esc(k)}" data-v="${esc(v)}" aria-pressed="${on}">${esc(label)}</button>`;

export function createState(cardEl, bodyEl, hooks) {
  const st = {
    uid: 'i' + Math.random().toString(36).slice(2, 8), el: cardEl, body: bodyEl, hooks: hooks || {},
    tip: null, track: null, view: 'quad', cal: 'rel', chg: 'e', pins: [], hover: null, extHover: null, rangeLink: null, celestials: null,
    mouse: { x: 0, y: 0 }, ac: new AbortController(),
  };
  try {
    const q = new URLSearchParams(location.search), v = q.get('stview'), c = q.get('stchg'), cal = q.get('stcal');
    if (v === 'quad' || v === 'grid') st.view = v;
    if (c === 'w' || c === 'e') st.chg = c;
    if (cal in CAL_NAMES) st.cal = cal;
  } catch (e) {}
  return st;
}

export function stSet(st, k, v) {
  if (k === 'view') { st.view = v; st.pins = []; st.hover = null; if (v !== 'quad') st.celestials = null; }
  else if (k === 'chg') { st.chg = v; st.pins = []; }
  else st.cal = v;
  paint(st);
}

export function paint(st) {
  if (!st.body) return;
  st.body.innerHTML = html(st);
  if (st.hover) {
    if (hitCode(document.elementFromPoint(st.mouse.x, st.mouse.y)) === st.hover) showTip(st, st.hover, st.mouse.x, st.mouse.y);
    else clearHover(st);
  } else hideTip(st);
}

function html(st) {
  const track = st.track;
  if (!track) return '<p class="muted">板块轮动加载中…（/api/p/sector/track）</p>';
  const snaps = snapsOf(track);
  if (!snaps.length) return '<p class="muted">当天暂无板块快照（盘中 60s 采样后出现；交易日外显示最近收盘）</p>';
  const wt = st.chg === 'w' ? '加权' : '等权', tail = ` ｜ 归属日 ${esc(track.date || '—')} ｜ ${snaps.length} 点`;
  const srcTxt = st.view === 'quad' ? `口径：x=流通市值${wt}真实涨幅 · y=超额${tail}` : `榜：真实涨幅（流通市值${wt}，剔新）· 前10%降序 / 后10%升序${tail}`;
  const staleWarn = track.stale ? `<span class="stale-warn" title="${esc(track.stale_reason || '')}">⚠ 轨迹断更 ${esc(track.stale_reason || '')}</span>` : '';
  const rl = st.rangeLink;
  const rangePill = rl ? `<span class="st-range-pill">框选 ${esc(rl.fromHm)}—${esc(rl.toHm)} · 异动 ${rl.codes.length} 板块</span>` : '';
  const bar = `<div class="st-bar">${staleWarn}${rangePill}<span class="st-grp">${btn(st.view === 'quad', 'st-set', 'view', 'quad', '四象')}${btn(st.view === 'grid', 'st-set', 'view', 'grid', '网格')}</span>`
    + `<span class="st-grp"><span class="st-k">涨幅</span>${btn(st.chg === 'w', 'st-set', 'chg', 'w', '加权')}${btn(st.chg === 'e', 'st-set', 'chg', 'e', '等权')}</span><span class="src">${srcTxt}</span></div>`;
  const body = st.view === 'quad' ? quadHtml(st)
    : ((st.celestials = null), gridHtml(st) + (snaps.length < 2 ? `<div class="src">当天仅 1 点（${esc(CAL_NAMES[st.cal] || CAL_NAMES.amt)}）——盘中 60s 采样累积后走势更完整</div>` : ''));
  return bar + body;
}

function gridHtml(st) {
  const track = st.track, latest = latestOf(track), snaps = snapsOf(track);
  if (!latest) return '<p class="muted">网格：暂无数据</p>';
  const wmap = track?.weights || {}, boards = latest.boards || {};
  const rankOf = (snap) => {
    const m = {};
    Object.keys(boards).map((c) => ({ c, v: chgValOf(snap, c, st.chg) })).filter((x) => x.v != null).sort((a, b) => b.v - a.v).forEach((x, i) => { m[x.c] = i + 1; });
    return m;
  };
  const all = Object.keys(boards).map((c) => {
    const b = boards[c] || {}, s0 = wmap[c];
    const s1 = (s0 != null && b.amv_pct != null && latest.all != null) ? s0 * (1 + b.amv_pct / 100) / (1 + latest.all / 100) : null;
    return { code: c, name: b.name || c, chg: chgValOf(latest, c, st.chg), amv: b.amv_pct, dw: (s0 != null && s1 != null) ? s1 - s0 : null, series: snaps.map((s) => chgValOf(s, c, st.chg)) };
  }).filter((r) => r.chg != null);
  if (!all.length) return '<p class="muted">网格：无数据（涨幅口径缺失）</p>';
  const rkNow = rankOf(latest), rkRef = rankOf(snaps.find((s) => (s.ts || '').slice(11, 16) >= '10:00') || snaps[0]);
  const desc = all.map((r) => ({ ...r, rk: rkNow[r.code], rkDelta: (rkRef[r.code] != null && rkNow[r.code] != null) ? (rkRef[r.code] - rkNow[r.code]) : null })).sort((a, b) => b.chg - a.chg);

  const spark = (series) => {
    const s = series.filter((v) => v != null);
    if (s.length < 2) return '';
    const ma = s.map((_, i) => { const seg = s.slice(Math.max(0, i - 9), i + 1); return seg.reduce((p, q) => p + q, 0) / seg.length; });
    const vals = s.concat(ma), mn = Math.min(...vals), mx = Math.max(...vals), rg = (mx - mn) || 1;
    const n = series.length, X = (i) => (n <= 1 ? 50 : i / (n - 1) * 100), Y = (v) => 38 - (v - mn) / rg * 34;
    let si = 0;
    const d = lineD(snaps, series, X, Y), dm = lineD(snaps, series.map((v) => (v == null ? null : ma[si++])), X, Y);
    const lastV = s[s.length - 1], stroke = lastV > 0 ? 'var(--up)' : (lastV < 0 ? 'var(--down)' : 'var(--dim)');
    const crossZero = mn < 0 && mx > 0, y0 = Y(0), baseY = (crossZero ? y0 : 40).toFixed(1);
    const areaD = d ? d.split(/(?=M)/).map((seg) => {
      const pts = seg.trim().match(/[ML]([\d.-]+),([\d.-]+)/g);
      return (!pts || pts.length < 2) ? '' : `${seg.trim()} L${pts[pts.length - 1].slice(1).split(',')[0]},${baseY} L${pts[0].slice(1).split(',')[0]},${baseY} Z`;
    }).filter(Boolean).join(' ') : '';
    return `<svg class="st-cell-sp" viewBox="0 0 100 42" preserveAspectRatio="none">${crossZero ? `<line x1="0" y1="${y0.toFixed(1)}" x2="100" y2="${y0.toFixed(1)}" stroke="var(--dim)" stroke-width="0.7" stroke-dasharray="2.5 2.5" opacity="0.35"/>` : ''}`
      + `${areaD ? `<path d="${areaD}" fill="${stroke}" fill-opacity="0.12" stroke="none"/>` : ''}`
      + `<path d="${dm}" fill="none" stroke="${stroke}" stroke-width="0.9" stroke-dasharray="2 1.6" stroke-linecap="round" stroke-linejoin="round" opacity="0.55"/>`
      + `<path d="${d}" fill="none" stroke="${stroke}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  };

  const cell = (x) => `<div class="st-cell" data-act="st-goto" data-code="${esc(x.code)}" data-ctx="sector" data-name="${esc(x.name)}"`
    + ` title="${esc(x.name)} ｜ 涨幅 ${sgn(x.chg, 2)}% ｜ 权重变化 ${sgn(x.dw, 4)}pp ｜ 活跃涨跌 ${sgn(x.amv, 2)}% ｜ 涨幅名次 ${x.rk ?? '—'}${x.rkDelta ? `（当天 ${x.rkDelta}）` : ''} ｜ 点击看工作台详情">`
    + `<div class="st-cell-h"><span class="st-cell-n">${esc(x.name)}</span><span class="st-cell-rk">#${x.rk ?? '—'}${x.rkDelta ? `<b class="${x.rkDelta > 0 ? 'up' : 'down'}">${x.rkDelta > 0 ? '▲' + x.rkDelta : '↓' + (-x.rkDelta)}</b>` : ''}</span></div>`
    + `${spark(x.series)}<div class="st-cell-f"><span class="st-cell-v ${clsUp(x.chg)}">${sgn(x.chg, 2)}%</span><span class="st-cell-dw">${sgn(x.dw, 2)}pp</span><span class="st-cell-v ${clsUp(x.amv)}">${sgn(x.amv, 2)}%</span></div></div>`;

  const panels = [['前 10% 榜 · 涨幅降序', desc.slice(0, GRID_K)], ['后 10% 榜 · 涨幅升序', desc.slice(-GRID_K).reverse()]]
    .map(([title, list]) => `<div class="st-panel"><div class="st-col-hd">${title}（${list.length}）</div><div class="st-cells">${list.map(cell).join('')}</div></div>`).join('');
  return `<div class="st-grids">${panels}</div><div class="src">工作台样式：榜按<b>真实涨幅（流通市值${st.chg === 'w' ? '加权' : '等权'}，剔新）</b>排序 · 前 10% 降序（最强左上）/ 后 10% 升序（最弱左上）｜ 每格=板块名 · #涨幅名次（▲N/↓N=当天名次变化）· 涨幅当天走势（虚线=MA10）· 真实涨幅 % ｜ Δ占比 pp ｜ 活跃涨跌 % ｜ 二级 ${all.length} → 各 ${GRID_K} 格</div>`;
}

export const hitCode = (t) => t?.closest?.('.st-bub, .st-line, .st-line-lab, .st-ql')?.dataset.code || null;

export function setExternalHover(st, code) {
  if (!st) return;
  const next = code || null;
  if (st.extHover === next) return;
  st.extHover = next; applyHl(st);
}

export function setRangeLink(st, info) {
  if (!st) return;
  st.rangeLink = (info && info.fromHm != null && Array.isArray(info.codes)) ? info : null;
  const bar = st.body?.querySelector?.('.st-bar');
  if (bar) {
    let pill = bar.querySelector('.st-range-pill');
    if (st.rangeLink) {
      if (!pill) {
        pill = bar.ownerDocument.createElement('span');
        pill.className = 'st-range-pill';
        bar.insertBefore(pill, bar.firstChild);
      }
      pill.textContent = `框选 ${st.rangeLink.fromHm}—${st.rangeLink.toHm} · 异动 ${st.rangeLink.codes.length} 板块`;
    } else if (pill) pill.remove();
  }
  applyHl(st);
}

export function applyHl(st) {
  if (!st.body) return;
  const h = st.hover || st.extHover, any = st.pins.length > 0 || !!h, isOn = (k) => st.pins.includes(k) || k === h;
  const rSet = st.rangeLink?.codes?.length ? new Set(st.rangeLink.codes) : null;
  st.body.querySelectorAll('[data-code]').forEach((n) => {
    const code = n.getAttribute('data-code'), on = isOn(code);
    if (n.classList.contains('st-trail')) { n.style.opacity = on ? '0.45' : (any ? '0.025' : '0.08'); return; }
    n.classList.toggle('dim', any && !on); n.classList.toggle('hi', on);
    n.classList.toggle('st-range-hi', !!(rSet && rSet.has(code)));
  });
  const noFx = (() => {
    try {
      const doc = st.el?.ownerDocument || (typeof document !== 'undefined' ? document : null);
      if (doc?.documentElement?.getAttribute('data-userfx') === 'off') return true;
      const win = doc?.defaultView || (typeof window !== 'undefined' ? window : null);
      return !!(win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
    } catch (e) { return false; }
  })();
  st.body.querySelectorAll('.st-tf, .st-tg').forEach((n) => {
    const on = !noFx && isOn(n.getAttribute('data-code')), glow = n.classList.contains('st-tg');
    n.style.opacity = on ? (glow ? '0.22' : '0.85') : '0';
    n.style.animation = on ? `stFlow 1.8s linear ${glow ? '0.22s' : '0s'} infinite` : 'none';
  });
}

function tipEl(st) {
  if (st.tip?.isConnected) return st.tip;
  const t = document.createElement('div'); t.className = 'st-tip'; t.hidden = true; st.el.appendChild(t);
  return (st.tip = t);
}
export const hideTip = (st) => { if (st.tip) st.tip.hidden = true; };

export function showTip(st, code, clientX, clientY) {
  const snap = latestOf(st.track);
  if (!snap || !code) return;
  const b = (snap.boards || {})[code] || {}, w = st.track?.weights?.[code];
  const chg = chgValOf(snap, code, st.chg), val = valOf(st.track, snap, code, st.cal);
  const cel = st.celestials?.map?.get(code) || null;
  const celTip = cel ? formatCelestialTip(cel, st.celestials.items?.get(code) || {}, st.celestials.ctx) : null;
  const t = tipEl(st);
  t.innerHTML = `<b>${esc(b.name || code)}</b> <span style="color:var(--dim)">${esc(code)}</span>`
    + `<br>真实涨幅 <b class="${clsUp(chg)}" style="font-family:var(--font-mono)">${sgn(chg, 2)}%</b>`
    + `<br>超额 <b class="${clsUp(val)}" style="font-family:var(--font-mono)">${sgn(val, 2)}pp</b>`
    + `<br>权重 ${w == null ? '—' : num(w, 2) + '%'} ｜ 活跃涨跌 <b class="${clsUp(b.amv_pct)}" style="font-family:var(--font-mono)">${sgn(b.amv_pct, 2)}%</b>${celTip ? celTip.html : ''}`;
  t.hidden = false; moveTip(st, clientX, clientY);
}

export function moveTip(st, clientX, clientY) {
  const t = tipEl(st);
  if (t.hidden) return;
  const cx = clientX ?? st.mouse.x, cy = clientY ?? st.mouse.y, pad = 12, cr = st.el.getBoundingClientRect(), r = t.getBoundingClientRect();
  const x = (cx + pad + r.width > window.innerWidth - 8) ? cx - cr.left - r.width - pad : cx - cr.left + pad;
  const y = (cy + pad + r.height > window.innerHeight - 8) ? cy - cr.top - r.height - pad : cy - cr.top + pad;
  t.style.left = `${Math.max(4, Math.min(x, Math.max(4, st.el.clientWidth - r.width - 4))).toFixed(0)}px`;
  t.style.top = `${Math.max(4, Math.min(y, Math.max(4, st.el.clientHeight - r.height - 4))).toFixed(0)}px`;
}

export function bind(st) {
  const host = st.el, opt = { signal: st.ac.signal }, inBody = (t) => Boolean(t?.closest?.('.st-body'));
  host.addEventListener('mouseover', (ev) => {
    if (!inBody(ev.target)) return;
    st.mouse = { x: ev.clientX, y: ev.clientY };
    const k = hitCode(ev.target);
    if (!k) { if (st.hover) clearHover(st); return; }
    if (k === st.hover) { moveTip(st, ev.clientX, ev.clientY); return; }
    st.hover = k; applyHl(st); emitHover(st); showTip(st, k, ev.clientX, ev.clientY);
  }, opt);
  host.addEventListener('mousemove', (ev) => { if (!inBody(ev.target)) return; st.mouse = { x: ev.clientX, y: ev.clientY }; if (st.hover) moveTip(st, ev.clientX, ev.clientY); }, opt);
  host.addEventListener('mouseout', (ev) => { if (!inBody(ev.target)) return; const k = hitCode(ev.target); if (k && hitCode(ev.relatedTarget) !== k && st.hover === k) clearHover(st); }, opt);
  host.addEventListener('mouseleave', () => { if (st.hover || (st.tip && !st.tip.hidden)) clearHover(st); }, opt);
  host.addEventListener('click', (ev) => {
    if (!inBody(ev.target)) return;
    const setBtn = ev.target.closest('[data-act="st-set"]');
    if (setBtn) { stSet(st, setBtn.dataset.k, setBtn.dataset.v); return; }
    const go = ev.target.closest('[data-act="st-goto"]');
    if (go?.dataset.code) { ev.preventDefault(); const fn = st.hooks && st.hooks.pickBoard; if (typeof fn === 'function') fn(go.dataset.code); return; }
    const g = ev.target.closest('.st-bub, .st-line');
    if (!g?.dataset.code) return;
    const c = g.dataset.code, i = st.pins.indexOf(c);
    if (i >= 0) st.pins.splice(i, 1); else st.pins.push(c);
    paint(st);
    if (st.pins.includes(c) && typeof st.hooks?.pickBoard === 'function') st.hooks.pickBoard(c, { noScroll: true });
  }, opt);
  window.addEventListener('scroll', () => { if (st.tip && !st.tip.hidden) moveTip(st, null, null); }, { passive: true, capture: true, signal: st.ac.signal });
  window.addEventListener('blur', () => clearHover(st), { passive: true, signal: st.ac.signal });
}

export function unbind(st) { try { st.ac.abort(); } catch (e) {} st.tip = null; st.hover = null; }
