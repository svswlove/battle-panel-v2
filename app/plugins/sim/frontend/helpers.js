// 模拟道场 · 纯前端工具与共享常量（零 DOM 副作用、零裸色值）

export const LOGIC_TAGS = Object.freeze([
  { key: '1', id: '突破先锋', label: '[1] 突破先锋', hint: '放量突破平台/前高领涨' },
  { key: '2', id: '回踩均线', label: '[2] 回踩均线', hint: '趋势缩量回踩支撑确认' },
  { key: '3', id: '冰点先手', label: '[3] 冰点先手', hint: '情绪冰点恐慌错杀低吸' },
  { key: '4', id: '分歧转一致', label: '[4] 分歧转一致', hint: '主线强分歧弱转强确认' },
  { key: '5', id: '计划外试探', label: '[5] 计划外试探', hint: '盘中临时起意小仓观察' },
]);
export const MOOD_TAGS = Object.freeze([
  { id: '冷静', label: '冷静', tone: 'ok' }, { id: '果断', label: '果断', tone: 'ok' },
  { id: '焦躁', label: '焦躁', tone: 'warn' }, { id: 'FOMO', label: 'FOMO', tone: 'bad' },
  { id: '报复', label: '报复', tone: 'bad' },
]);
export const COND_TYPES = Object.freeze([
  { id: 'stop_loss', label: '止损卖出', side: 'SELL', needPrice: true },
  { id: 'take_profit', label: '止盈卖出', side: 'SELL', needPrice: true },
  { id: 'trailing_sell', label: '移动止盈', side: 'SELL', needTrail: true },
  { id: 'breakout_buy', label: '突破买入', side: 'BUY', needPrice: true },
  { id: 'ma5_break', label: '破MA5卖出', side: 'SELL', needPrice: false },
]);
export const OVERRIDE_REASONS = Object.freeze([
  '情绪极度恐慌，左侧小仓试错博弈反核', '主线核心龙头分歧买点，愿承担 1R 回撤',
  '刻意演练逆势反例，事后纳入错题本复盘', '盘中突发重大催化，调整原计划执行',
]);
export const WORKSPACE_TABS = Object.freeze([
  { id: 'dojo_kline', icon: '📈', label: 'K线训练', keyHint: '' },
  { id: 'dojo_intraday', icon: '⚡', label: '分时训练', keyHint: '' },
  { id: 'replay', icon: '⏳', label: '整面板时光机', keyHint: '' },
  { id: 'analytics', icon: '📊', label: '归因 & 错题本', keyHint: '' },
]);

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (val) => String(val ?? '').replace(/[&<>"']/g, (c) => ESC_MAP[c]);
export const date8 = (d) => String(d || '').replace(/\D/g, '').slice(0, 8);
export const setTxt = (node, text) => { if (node && node.textContent !== text) node.textContent = text; };
export const setCls = (node, cls) => { if (node && node.className !== cls) node.className = cls; };
export const numOrNull = (v) => (v === null || v === undefined || v === '') ? null : (Number.isFinite(Number(v)) ? Number(v) : null);
export const fmtNum = (v, d = 2, fb = '—') => { const n = numOrNull(v); return n === null ? fb : n.toFixed(d); };
export const fmtPct = (v, d = 2, s = true) => { const n = numOrNull(v); return n === null ? '—' : `${s && n > 0 ? '+' : ''}${n.toFixed(d)}%`; };
export const fmtDate = (d) => { const s = date8(d); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : (String(d || '') || '—'); };
export const signCls = (v) => { const n = numOrNull(v); return (n === null || n === 0) ? 'sim-flat' : (n > 0 ? 'sim-up' : 'sim-down'); };
export const getSimShell = () => (typeof window !== 'undefined' && window.__v2SimShell) || null;
export const isTypingTarget = (ev) => !!(ev?.target?.tagName && (/^(INPUT|TEXTAREA|SELECT)$/i.test(ev.target.tagName) || ev.target.isContentEditable));

export function fmtMoney(v, compact = true) {
  const n = numOrNull(v);
  if (n === null) return '—';
  const abs = Math.abs(n);
  if (compact && abs >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (compact && abs >= 1e5) return (n / 1e4).toFixed(2) + '万';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function normalizeCode(raw) {
  const s = String(raw || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  if (s.startsWith('920') || /^[48]/.test(s)) return s + '.BJ';
  return s + (/^[569]/.test(s) ? '.SH' : '.SZ');
}

export function emitToast(text) {
  if (!text || typeof document === 'undefined') return;
  try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: String(text) } })); } catch (e) {}
}

export function openPanelCard(pluginId, args) {
  if (!pluginId || typeof document === 'undefined') return false;
  try {
    const ev = new CustomEvent('panel:open-card', { detail: { pluginId: String(pluginId), args: args || null }, bubbles: true, cancelable: true });
    document.dispatchEvent(ev);
    return !!ev.defaultPrevented;
  } catch (e) { return false; }
}

export function createSimApi(base = '/api/p/sim') {
  async function req(method, path, body, init) {
    const url = (path.startsWith('http') || path.startsWith('/api/')) ? path : (base + path);
    const headers = method === 'POST' ? { Accept: 'application/json', 'Content-Type': 'application/json' } : { Accept: 'application/json' };
    const opts = Object.assign({ method, headers, cache: 'no-store' }, method === 'POST' ? { body: JSON.stringify(body ?? {}) } : null, init || {});
    const res = await fetch(url, opts);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) {
      const detail = (data && typeof data === 'object' && (data.detail || data.error)) || text || res.statusText;
      const err = new Error(`${method} ${url} -> ${res.status}: ${detail}`);
      err.status = res.status; err.payload = data; throw err;
    }
    return data;
  }
  return { base, get: (p, init) => req('GET', p, null, init), post: (p, body, init) => req('POST', p, body, init) };
}

export function stockLinkHtml(tsCode, name, extraCls = '') {
  const code = normalizeCode(tsCode), label = name || code || '—';
  if (!code) return `<span class="sim-muted">${esc(label)}</span>`;
  return `<button type="button" class="sim-stk-link ${esc(extraCls)}" data-open-kline="${esc(code)}" data-open-name="${esc(name || code)}" title="打开 K 线：${esc(code)}">${esc(label)}</button>`;
}

export const renderLoading = (msg) => `<div class="sim-loading"><i class="sim-spin"></i><span>${esc(msg)}</span></div>`;
export const renderCard = (titleHtml, bodyHtml, rightHtml = '') =>
  `<section class="sim-card"><div class="sim-card-hd"><h3>${titleHtml}</h3>${rightHtml}</div>${bodyHtml}</section>`;
export const renderTable = (cols, rowsHtml, emptyText) => rowsHtml
  ? `<div class="sim-tbl-wrap"><table class="sim-tbl"><thead><tr>${cols.map(([t, c]) => `<th${c ? ` class="${c}"` : ''}>${t}</th>`).join('')}</tr></thead><tbody>${rowsHtml}</tbody></table></div>`
  : `<div class="sim-empty-inline">${emptyText}</div>`;
export const btnHtml = (cls, attrs, label) => `<button type="button" class="sim-btn${cls ? ' ' + cls : ''}" ${attrs}>${label}</button>`;

export function buildSparklineSvg(values, opts = {}) {
  const nums = (Array.isArray(values) ? values : []).map(Number).filter(Number.isFinite);
  const w = opts.width || 220, h = opts.height || 64, pad = opts.pad || 5;
  if (nums.length < 2) {
    return `<svg class="sim-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><line x1="${pad}" y1="${h / 2}" x2="${w - pad}" y2="${h / 2}" class="sim-spark-base"/></svg>`;
  }
  const min = Math.min(...nums), span = (Math.max(...nums) - min) || 1;
  const pts = nums.map((v, i) => `${(pad + (i / (nums.length - 1)) * (w - pad * 2)).toFixed(1)},${(h - pad - ((v - min) / span) * (h - pad * 2)).toFixed(1)}`);
  const cls = opts.tone || (nums[nums.length - 1] >= nums[0] ? 'is-up' : 'is-down');
  const area = `${pad.toFixed(1)},${(h - pad).toFixed(1)} ${pts.join(' ')} ${(w - pad).toFixed(1)},${(h - pad).toFixed(1)}`;
  return `<svg class="sim-spark ${esc(cls)}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polygon points="${area}" class="sim-spark-area"/><polyline points="${pts.join(' ')}" class="sim-spark-line"/></svg>`;
}

export function renderMarkdownSafe(md) {
  const raw = String(md || '').trim();
  if (!raw) return '<div class="sim-empty-inline">暂无复盘原文</div>';
  const inline = (s) => esc(s).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
  const out = [], tagMap = { '#': 'h2', '##': 'h3', '###': 'h4', '>': 'blockquote' };
  let inList = false;
  const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
  for (const line of raw.split(/\r?\n/)) {
    const t = line.trim();
    if (!t) { closeList(); continue; }
    const m = /^(#{1,3}|>|[-*+])\s+(.*)$/.exec(t);
    if (m && /^[-*+]$/.test(m[1])) { if (!inList) { out.push('<ul>'); inList = true; } out.push(`<li>${inline(m[2])}</li>`); }
    else { closeList(); const tag = (m && tagMap[m[1]]) || 'p'; out.push(`<${tag}>${inline(m ? m[2] : t)}</${tag}>`); }
  }
  closeList();
  return `<div class="sim-md">${out.join('')}</div>`;
}

export function extractErrorMessage(err) {
  if (!err) return '未知错误';
  const p = err.payload;
  return (p && typeof p === 'object') ? String(p.detail || p.error || p.message || err.message || '请求失败') : String(err.message || err);
}
