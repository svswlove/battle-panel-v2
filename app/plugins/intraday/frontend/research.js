/** intraday 卡 · 板块与个股研究（每实例状态 + AbortController + data-act 委托）。 */
import { esc, num, clsUp as cls } from './format.js';

export const RS_SRT = { contrib: '指数贡献', px_pct: '涨跌', amv_pct: 'AMV' };
export const RS_LEVELS = [['L2', '同花顺二级'], ['CONCEPT', '自建'], ['L3', '同花顺三级']];
export const RS_TTL_LIVE = 30000, RS_TTL_CLOSE = 120000;
export const REQ_TIMEOUT_MS = 8000, BUSY_RELEASE_MS = 15000, WATCHDOG_MS = 20000;

const ACT_SRT = 'rs-srt', ACT_LVL = 'rs-lvl', ACT_SEL = 'rs-sel', ACT_SCOPE = 'rs-scope';
const ACT_MAP = { [ACT_SRT]: 'srt', [ACT_LVL]: 'lvl', [ACT_SEL]: 'sel', [ACT_SCOPE]: 'scope' };

export function inLiveWindow(now) {
  const d = (now instanceof Date) ? now : new Date(now == null ? Date.now() : now);
  const wd = d.getDay(), m = d.getHours() * 60 + d.getMinutes();
  return wd !== 0 && wd !== 6 && m >= 525 && m <= 935;
}

export function watchdogDue(st, now) {
  if (!st) return false;
  if (!st.rs) return true;
  if (!st.live) return false;
  const t = (now instanceof Date) ? now.getTime() : (now == null ? Date.now() : Number(now));
  return (t - (st.at || 0)) >= RS_TTL_LIVE && inLiveWindow(t);
}

function backBtn(st, scope, idle, busyTxt, tip) {
  const on = !!st.busy;
  return `<button class="rs-back${on ? ' busy' : ''}" data-act="${ACT_SCOPE}" data-v="${scope}"`
    + ` data-idle="${esc(idle)}" data-busy-txt="${esc(busyTxt)}" title="${esc(tip)}"`
    + `${on ? ' aria-busy="true" disabled' : ' aria-busy="false"'}>${esc(on ? busyTxt : idle)}</button>`;
}

export function setBackBusy(st, on) {
  const btn = st?.body?.querySelector('.rs-back');
  if (!btn) return;
  const idle = btn.dataset.idle || btn.textContent;
  btn.textContent = on ? (btn.dataset.busyTxt || `${idle}…`) : idle;
  btn.classList.toggle('busy', !!on);
  btn.setAttribute('aria-busy', on ? 'true' : 'false');
  btn.disabled = !!on;
}

export const rsFmt = (v, u, d) => (v == null || isNaN(v)) ? '—' : `${v > 0 ? '+' : ''}${num(v, d == null ? 2 : d)}${u || ''}`;

export function rsSp(sp) {
  if (!sp || (!sp.up && !sp.dn)) return '<span class="muted">—</span>';
  return '<svg class="rs-sp" viewBox="0 0 100 26" preserveAspectRatio="none" aria-hidden="true">'
    + `${sp.dn ? `<path class="sp-dn" d="${sp.dn}"/>` : ''}${sp.up ? `<path class="sp-up" d="${sp.up}"/>` : ''}`
    + `${sp.ma ? `<path class="sp-ma" d="${sp.ma}"/>` : ''}</svg>`;
}

export function rsSort(list, k) {
  return (list || []).slice().sort((a, b) => {
    const av = (a[k] == null || isNaN(a[k])) ? -Infinity : a[k];
    const bv = (b[k] == null || isNaN(b[k])) ? -Infinity : b[k];
    return bv - av;
  });
}

export function kTsPlayable(ts) {
  const s = ts == null ? '' : String(ts).trim();
  return !!s && (/^\d{6}\.(SH|SZ|BJ)$/.test(s) || /^[023569]\d{5}$/.test(s));
}

export function kName(name, tsCode) {
  const nm = name == null ? '' : String(name), ts = tsCode == null ? '' : String(tsCode).trim();
  const txt = esc(nm) || esc(tsCode);
  if (!txt) return '—';
  if (!kTsPlayable(ts)) return `<span class="k-nolink" title="${esc(tsCode)}">${txt}</span>`;
  return `<span class="k-name" data-kname="${esc(ts)}" data-open-kline="${esc(ts)}" data-open-name="${esc(nm)}" title="${esc(ts)}">${txt}</span>`;
}

export function asofText(rs, now) {
  const d = (now instanceof Date) ? now : new Date(), pad = (n) => String(n).padStart(2, '0');
  const today = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const liveOn = !!(rs && rs.live_mode), isToday = String(rs?.live_date || '') === today, asof = esc(rs?.asof || '');
  if (liveOn && isToday && d.getHours() * 60 + d.getMinutes() < 900) return `实时 ${asof}`;
  if (liveOn && isToday) return `收盘定格 ${asof}`;
  return liveOn ? `末帧 ${esc(rs?.live_date || '')} ${asof}（非今日）` : `收盘 ${asof}`;
}

export function rsHead(st) {
  const c = (k, txt) => `<th class="n${st.srt === k ? ' on' : ''}" data-k="${k}" data-act="${ACT_SRT}" data-v="${k}"`
    + ` title="按${txt}降序（再点其他列切换）">${txt}${st.srt === k ? '↓' : ''}</th>`;
  return `<thead><tr><th class="n">#</th><th class="l">名称</th>${c('contrib', '指数贡献')}${c('px_pct', '涨跌')}${c('amv_pct', 'AMV')}`
    + '<th class="n" title="近30交易日活跃市值 + MA10（工作台详情卡同规则）：线上红多 / 线下绿空">近30日AMV</th></tr></thead>';
}

export function rsRows(list, kind, st) {
  if (!list.length) return '<tr><td colspan="6" class="nm muted">（无数据）</td></tr>';
  const maxAbs = (k) => Math.max(0.01, ...list.map((r) => (r[k] == null || isNaN(r[k])) ? 0 : Math.abs(r[k])));
  const mxC = maxAbs('contrib'), mxP = maxAbs('px_pct'), mxA = maxAbs('amv_pct'), isB = kind === 'b';
  const mbar = (v, mx) => (v == null || isNaN(v) || Math.abs(v) < 1e-6)
    ? '' : ` style="background-size:${Math.min(86, Math.max(4, Math.round((Math.abs(v) / mx) * 86)))}% 2px"`;
  return list.map((x, i) => {
    const sel = (isB && x.c === st.sel) ? ' sel' : '';
    const click = isB ? ` class="pk${sel}" data-act="${ACT_SEL}" data-v="${esc(x.c)}"` : ` class="${sel ? 'sel' : ''}"`;
    const nm = isB
      ? `<span class="rs-nm">${esc(x.n)}</span><span class="cd">${esc(String(x.c || '').replace('.TI', ''))}</span>`
      : kName(x.n, x.ts);
    const tip = `${x.n}｜指数贡献 ${rsFmt(x.contrib, '‰', 3)}｜AMV ${rsFmt(x.amv_pct, '%')}｜涨跌 ${rsFmt(x.px_pct, '%')}｜距MA10 ${rsFmt(x.bias, '%')}`;
    const ctx = isB
      ? ` data-ctx="sector" data-code="${esc(x.c)}" data-name="${esc(x.n)}"`
      : ` data-ctx="stock" data-code="${esc(x.ts || '')}" data-name="${esc(x.n || '')}"`;
    return `<tr${click}${ctx} title="${esc(tip)}"><td class="rk">${i + 1}</td><td class="nm">${nm}</td>`
      + `<td class="rs-mbar ${cls(x.contrib)}"${mbar(x.contrib, mxC)}>${rsFmt(x.contrib, '‰', 3)}</td>`
      + `<td class="rs-mbar ${cls(x.px_pct)}"${mbar(x.px_pct, mxP)}>${rsFmt(x.px_pct, '%')}</td>`
      + `<td class="rs-mbar ${cls(x.amv_pct)}"${mbar(x.amv_pct, mxA)}>${rsFmt(x.amv_pct, '%')}</td>`
      + `<td class="sp">${rsSp(x.sp)}</td></tr>`;
  }).join('');
}

export function rsPartsHtml(st, allMode) {
  const rs = st.rs, p = rs && (allMode ? rs.all_parts : rs.sel_parts);
  if (!p) return '';
  const items = [['涨跌贡献', p.px], ['流通股贡献', p.sh], ['活跃度贡献', p.act], ['新股上市贡献', p.new]];
  if (Math.abs(p.susp || 0) >= 0.01) items.push(['停牌/缺数', p.susp]);
  items.push(['大盘基准', p.den]);
  const mx = Math.max(0.01, ...items.map((x) => Math.abs(x[1] || 0)));
  const bars = items.map(([k, v]) => {
    const val = v ?? 0, w = Math.min(50, (Math.abs(val) / mx) * 50), left = val >= 0 ? 50 : 50 - w, c = cls(val);
    return `<div class="rs-part${Math.abs(val) < 0.0005 ? ' zero' : ''}"><span class="rs-part-k">${k}</span>`
      + `<span class="rs-part-bar"><i class="${c}" style="left:${left.toFixed(1)}%;width:${w.toFixed(1)}%"></i></span>`
      + `<span class="rs-part-v ${c}">${rsFmt(val, '‰', 3)}</span></div>`;
  }).join('');
  const name = allMode ? '沪深全A' : (rs.sel_name || ''), code = allMode ? 'ALL' : String(rs.sel || '').replace('.TI', '');
  const openBtn = allMode ? '' : `<button class="rs-open" data-open-amv="${esc(rs.sel || '')}" data-open-name="${esc(rs.sel_name || '')}"`
    + ' title="打开 0AMV 工作台详情卡（权威实现：AMV+MA10 / 板块指数+黄白线 / 成分股全表）">▤ 工作台详情</button>';
  const note = allMode
    ? '全A 汇总：四档分项 + 大盘基准（−1×全A涨幅），明细与全A 总量对齐时合计为 0‰'
    : '四档行业分项 + 大盘基准（−权重×全A涨幅）= 指数贡献，与左侧同名次一致';
  return `<div class="rs-parts"><div class="rs-parts-h"><span class="rs-parts-t">${esc(name)}`
    + ` <span class="src">${esc(code)} · 贡献分项</span></span>${openBtn}</div>${bars}`
    + `<div class="rs-parts-f">合计 <b class="${cls(p.total)}">${rsFmt(p.total, '‰', 3)}</b><span class="src">${note}</span></div></div>`;
}

export function html(st, now) {
  const rs = st.rs;
  if (!rs) {
    return `<p class="muted">${st.err ? `板块与个股研究数据不可用：${esc(st.err)}` : '数据加载中…（/api/p/amv/research）'}</p>`;
  }
  const liveErr = rs.live_err || st.liveErr || '';
  const liveWarn = liveErr ? `<span class="stale-warn" title="${esc(liveErr)}">⚠ 实时不可用，当前为收盘（${esc(liveErr)}）</span>` : '';
  const staleTip = (st.err || rs.stale)
    ? `<span class="stale-warn" title="${esc(st.err || '接口本次未返回新数据，沿用上一次成功结果')}">⚠ 未更新</span>` : '';
  const lvlBtns = RS_LEVELS.map(([k, t]) => `<button class="${st.lvl === k ? 'on' : ''}" data-act="${ACT_LVL}" data-v="${k}">${t}</button>`).join('');
  const srtBtns = Object.keys(RS_SRT).map((k) => `<button class="${st.srt === k ? 'on' : ''}" data-act="${ACT_SRT}" data-v="${k}">${RS_SRT[k]}</button>`).join('');
  const bar = `<div class="rs-bar st-bar"><span class="st-grp">${lvlBtns}</span>`
    + `<span class="st-grp"><span class="st-k">排序</span>${srtBtns}</span>`
    + `<span class="rs-tone-pill ${cls(rs.total_pct)}">全A AMV ${rsFmt(rs.total_pct, '%')}</span>`
    + `<span class="src">${asofText(rs, now)}${liveWarn}${staleTip} ｜ 基准 ${esc(rs.prev || '')} ｜ ${esc(rs.level_label || '')} ${rs.n} 个</span></div>`;
  const bRows = rsSort(rs.boards || [], st.srt), mAll = rs.members || [], mRows = rsSort(mAll, st.srt);
  const cap = (rs.n_members || 0) > mAll.length ? ` · 共 ${rs.n_members} 只，按指数贡献列前 ${mAll.length}` : '';
  const allMode = ((rs.scope || st.scope) === 'all'), head = rsHead(st);
  const mTtl = allMode
    ? `<span class="rs-ttl">全A个股</span>${backBtn(st, 'board', '← 回成分股', '回成分股…', '回到选中板块的成分股')}`
    : `<span class="rs-ttl">${esc(rs.sel_name || '')} · 成分股</span>${backBtn(st, 'all', '返回全A', '返回全A…', '看全A 个股里到底哪些在做贡献（按指数贡献排序）')}`;
  return `${bar}<div class="rs-split"><div class="rs-col">`
    + '<div class="rs-hd"><span class="rs-ttl">板块排名</span><span class="src">点行选板块 · 涨跌 = 成分股按昨收 AMV 加权 · 线色 = AMV 对 MA10（红多/绿空）</span></div>'
    + `<div class="rs-scroll" data-rs-col="b"><table class="rs-tbl">${head}<tbody>${rsRows(bRows, 'b', st)}</tbody></table></div></div>`
    + `<div class="rs-col">${rsPartsHtml(st, allMode)}`
    + `<div class="rs-hd">${mTtl}<span class="src">${mAll.length} 只${cap} · 点名称开 K 线</span></div>`
    + `<div class="rs-scroll" data-rs-col="m"><table class="rs-tbl">${head}<tbody>${rsRows(mRows, 'm', st)}</tbody></table></div></div></div>`
    + `<div class="src" style="margin-top:4px">${esc(rs.note || '')} ｜ 成分表已剔北交所（与板块 AMV 聚合同口径）</div>`;
}

export function createState(cardEl, bodyEl, api) {
  const st = {
    el: cardEl, body: bodyEl, api: api || null, alive: true,
    rs: null, lvl: 'L2', sel: '', srt: 'contrib', busy: false, busyAt: 0,
    err: '', liveErr: '', at: 0, live: 1, scope: 'board', pending: false,
    scroll: {}, node: null, sig: '', watch: 0, ac: new AbortController(),
  };
  st.load = (force) => load(st, force);
  st.watch = setInterval(() => {
    try {
      if (!st.alive || !st.body?.isConnected || (typeof document !== 'undefined' && document.hidden)) return;
      if (watchdogDue(st, Date.now())) retry(st);
    } catch (e) { /* ignore */ }
  }, WATCHDOG_MS);
  return st;
}

export function rsSet(st, k, v) {
  if (k === 'srt') { st.srt = v; paint(st); return; }
  if (k === 'lvl' || k === 'live') {
    if (st[k] === v) return;
    st[k] = v; if (k === 'lvl') st.sel = '';
    st.rs = null; st.at = 0; st.load(true); return;
  }
  if (k === 'sel') {
    if (st.sel === v && st.rs?.sel === v && st.scope === 'board') return;
    st.sel = v; st.scope = 'board'; st.at = 0; st.load(true); return;
  }
  if (k === 'scope' && st.scope !== v) { st.scope = v; st.at = 0; st.load(true); }
}

export async function load(st, force, noFallback, liveOv) {
  if (!st?.alive || typeof st.api?.get !== 'function') return;
  if (st.busy) {
    if (Date.now() - st.busyAt < BUSY_RELEASE_MS) { if (force) st.pending = true; return; }
    st.busy = false;
  }
  const ttl = st.live ? RS_TTL_LIVE : RS_TTL_CLOSE, useLive = liveOv === 0 ? 0 : st.live;
  if (!force && st.rs && (Date.now() - st.at) < ttl) { paint(st); return; }
  st.busy = true; st.busyAt = Date.now(); st.err = '';
  setBackBusy(st, true);
  let timer = 0;
  try {
    const q = `?level=${encodeURIComponent(st.lvl)}${st.sel ? `&code=${encodeURIComponent(st.sel)}` : ''}`
      + `${st.scope === 'all' ? '&scope=all' : ''}${useLive ? '&live=1' : ''}`;
    const ctrl = new AbortController();
    timer = setTimeout(() => { try { ctrl.abort(); } catch (e) { /* done */ } }, REQ_TIMEOUT_MS);
    const r = await st.api.get(`/api/p/amv/research${q}`, { signal: ctrl.signal });
    if (r && r.ok) {
      st.rs = r; st.at = Date.now(); st.sel = r.sel || '';
      if (useLive) st.liveErr = r.live_err || '';
    } else {
      st.err = r?.detail || '接口返回异常'; st.sel = st.rs?.sel || '';
      if (useLive) st.liveErr = st.err;
    }
  } catch (e) {
    st.err = e?.name === 'AbortError' ? '请求超时（8s）' : '接口不可达';
    st.sel = st.rs?.sel || '';
    if (useLive) st.liveErr = st.err;
  } finally {
    if (timer) clearTimeout(timer);
    st.busy = false; setBackBusy(st, false);
    if (st.pending && st.alive) {
      st.pending = false;
      setTimeout(() => { if (st.alive) { try { load(st, true); } catch (e) { /* retry */ } } }, 0);
    }
  }
  if (!st.rs && st.err && useLive && !noFallback) return load(st, true, true, 0);
  paint(st);
}

export function retry(st) {
  if (!st?.alive) return;
  st.busy = false; st.err = ''; st.at = 0;
  try { load(st, true); } catch (e) { /* watchdog */ }
}

export function signature(st) {
  const rs = st.rs;
  return (rs ? [rs.asof, rs.prev, st.sel, (rs.scope || st.scope), st.lvl, st.srt, st.live ? 1 : 0,
    (rs.boards || []).length, (rs.members || []).length, rs.live_err || st.liveErr || ''].join('|') : '')
    + '#' + (st.err || '');
}

export function paint(st, now) {
  const el = st.body;
  if (!el) return;
  const sig = signature(st);
  if (!st.node || sig !== st.sig) {
    const doc = el.ownerDocument || (typeof document !== 'undefined' ? document : null);
    const node = doc.createElement('div');
    node.className = 'rs-wrap'; node.innerHTML = html(st, now);
    st.node = node; st.sig = sig;
  }
  if (st.node.parentNode !== el) el.replaceChildren(st.node);
  ['b', 'm'].forEach((k) => {
    const box = el.querySelector(`[data-rs-col="${k}"]`);
    if (box && st.scroll[k]) box.scrollTop = st.scroll[k];
  });
  const selChanged = st.selSeen !== st.sel;
  st.selSeen = st.sel;
  if (selChanged) {
    try {
      const box = el.querySelector('[data-rs-col="b"]'), row = el.querySelector('tr.pk.sel');
      if (box && row) {
        const br = box.getBoundingClientRect(), rr = row.getBoundingClientRect();
        if (rr.top < br.top || rr.bottom > br.bottom) box.scrollTop += (rr.top - br.top) - (br.height - rr.height) / 2;
      }
    } catch (e) { /* ignore */ }
  }
}

export function bind(st) {
  const host = st.el;
  if (!host) return;
  host.addEventListener('click', (ev) => {
    const node = ev.target?.closest?.('[data-act]');
    const k = node && ACT_MAP[node.getAttribute('data-act')];
    if (k) rsSet(st, k, node.getAttribute('data-v'));
  }, { signal: st.ac.signal });
  host.addEventListener('scroll', (ev) => {
    const k = ev.target?.getAttribute?.('data-rs-col');
    if (k) st.scroll[k] = ev.target.scrollTop;
  }, { passive: true, capture: true, signal: st.ac.signal });
  paint(st);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  if (st.watch) { clearInterval(st.watch); st.watch = 0; }
  try { st.ac.abort(); } catch (e) { /* aborted */ }
  st.node = null; st.sig = '';
}
