// 模拟道场 · 纯前端工具与共享常量（零 DOM 副作用、零裸色值）

export const LOGIC_TAGS = Object.freeze([
  { key: '1', id: '突破先锋', label: '[1] 突破先锋', hint: '放量突破平台/前高领涨' },
  { key: '2', id: '回踩均线', label: '[2] 回踩均线', hint: '趋势缩量回踩支撑确认' },
  { key: '3', id: '冰点先手', label: '[3] 冰点先手', hint: '情绪冰点恐慌错杀低吸' },
  { key: '4', id: '分歧转一致', label: '[4] 分歧转一致', hint: '主线强分歧弱转强确认' },
  { key: '5', id: '计划外试探', label: '[5] 计划外试探', hint: '盘中临时起意小仓观察' },
]);

export const MOOD_TAGS = Object.freeze([
  { id: '冷静', label: '冷静', tone: 'ok' },
  { id: '果断', label: '果断', tone: 'ok' },
  { id: '焦躁', label: '焦躁', tone: 'warn' },
  { id: 'FOMO', label: 'FOMO', tone: 'bad' },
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
  '情绪极度恐慌，左侧小仓试错博弈反核',
  '主线核心龙头分歧买点，愿承担 1R 回撤',
  '刻意演练逆势反例，事后纳入错题本复盘',
  '盘中突发重大催化，调整原计划执行',
]);

export const WORKSPACE_TABS = Object.freeze([
  { id: 'dojo_kline', icon: '📈', label: 'K线训练', keyHint: '' },
  { id: 'dojo_intraday', icon: '⚡', label: '分时训练', keyHint: '' },
  { id: 'replay', icon: '⏳', label: '整面板时光机', keyHint: '' },
  { id: 'analytics', icon: '📊', label: '归因 & 错题本', keyHint: '' },
]);

export function esc(val) {
  return String(val == null ? '' : val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function numOrNull(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtNum(v, digits = 2, fallback = '—') {
  const n = numOrNull(v);
  return n === null ? fallback : n.toFixed(digits);
}

export function fmtPct(v, digits = 2, withSign = true) {
  const n = numOrNull(v);
  if (n === null) return '—';
  const sign = withSign && n > 0 ? '+' : '';
  return sign + n.toFixed(digits) + '%';
}

export function fmtMoney(v, compact = true) {
  const n = numOrNull(v);
  if (n === null) return '—';
  const abs = Math.abs(n);
  if (compact && abs >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (compact && abs >= 1e5) return (n / 1e4).toFixed(2) + '万';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtDate(d) {
  const s = String(d || '').replace(/\D/g, '').slice(0, 8);
  return s.length === 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : (String(d || '') || '—');
}

export function signCls(v) {
  const n = numOrNull(v);
  if (n === null || n === 0) return 'sim-flat';
  return n > 0 ? 'sim-up' : 'sim-down';
}

export function normalizeCode(raw) {
  const s = String(raw || '').trim().toUpperCase();
  if (!s) return '';
  if (s.includes('.')) return s;
  if (/^\d{6}$/.test(s)) {
    if (s.startsWith('920') || s.startsWith('4') || s.startsWith('8')) return s + '.BJ';
    if (s.startsWith('6') || s.startsWith('5') || s.startsWith('9')) return s + '.SH';
    return s + '.SZ';
  }
  return s;
}

export function getSimShell() {
  return (typeof window !== 'undefined' && window.__v2SimShell) ? window.__v2SimShell : null;
}

export function emitToast(text) {
  if (!text || typeof document === 'undefined') return;
  try {
    document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text: String(text) } }));
  } catch (err) { /* ignore */ }
}

export function openPanelCard(pluginId, args) {
  if (!pluginId || typeof document === 'undefined') return false;
  try {
    const ev = new CustomEvent('panel:open-card', {
      detail: { pluginId: String(pluginId), args: args || null },
      bubbles: true,
      cancelable: true,
    });
    document.dispatchEvent(ev);
    return !!ev.defaultPrevented;
  } catch (err) {
    return false;
  }
}

export function createSimApi(base = '/api/p/sim') {
  async function req(method, path, body, init) {
    const url = path.startsWith('http') || path.startsWith('/api/') ? path : (base + path);
    const opts = method === 'POST'
      ? { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body == null ? {} : body), cache: 'no-store' }
      : { headers: { Accept: 'application/json' }, cache: 'no-store' };
    const res = await fetch(url, Object.assign(opts, init || {}));
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (err) { data = text; }
    if (!res.ok) {
      const detail = (data && typeof data === 'object' && (data.detail || data.error)) || text || res.statusText;
      const err = new Error(method + ' ' + url + ' -> ' + res.status + ': ' + detail);
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }
  return {
    base,
    get: (path, init) => req('GET', path, null, init),
    post: (path, body, init) => req('POST', path, body, init),
  };
}

export function stockLinkHtml(tsCode, name, extraCls = '') {
  const code = normalizeCode(tsCode);
  const label = name || code || '—';
  if (!code) return '<span class="sim-muted">' + esc(label) + '</span>';
  return '<button type="button" class="sim-stk-link ' + esc(extraCls) + '" data-open-kline="'
    + esc(code) + '" data-open-name="' + esc(name || code) + '" title="打开 K 线：' + esc(code) + '">'
    + esc(label) + '</button>';
}

export function isTypingTarget(ev) {
  const t = ev && ev.target;
  if (!t || !t.tagName) return false;
  const tag = t.tagName.toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!t.isContentEditable;
}

export function buildSparklineSvg(values, opts = {}) {
  const nums = (Array.isArray(values) ? values : []).map(Number).filter(Number.isFinite);
  const w = opts.width || 220;
  const h = opts.height || 64;
  const pad = opts.pad || 5;
  if (nums.length < 2) {
    return '<svg class="sim-spark" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none">'
      + '<line x1="' + pad + '" y1="' + (h / 2) + '" x2="' + (w - pad) + '" y2="' + (h / 2) + '" class="sim-spark-base"/></svg>';
  }
  const min = Math.min.apply(null, nums);
  const max = Math.max.apply(null, nums);
  const span = max - min || 1;
  const pts = nums.map((v, i) => {
    const x = pad + (i / (nums.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return x.toFixed(1) + ',' + y.toFixed(1);
  });
  const trendCls = opts.tone || (nums[nums.length - 1] >= nums[0] ? 'is-up' : 'is-down');
  const firstX = pad.toFixed(1);
  const lastX = (w - pad).toFixed(1);
  const baseY = (h - pad).toFixed(1);
  const areaPts = firstX + ',' + baseY + ' ' + pts.join(' ') + ' ' + lastX + ',' + baseY;
  return '<svg class="sim-spark ' + esc(trendCls) + '" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none">'
    + '<polygon points="' + areaPts + '" class="sim-spark-area"/>'
    + '<polyline points="' + pts.join(' ') + '" class="sim-spark-line"/></svg>';
}

export function renderMarkdownSafe(md) {
  const raw = String(md || '').trim();
  if (!raw) return '<div class="sim-empty-inline">暂无复盘原文</div>';
  const lines = raw.split(/\r?\n/);
  const out = [];
  let inList = false;
  for (const line of lines) {
    const t = line.trim();
    if (!t) {
      if (inList) { out.push('</ul>'); inList = false; }
      continue;
    }
    const inline = (s) => esc(s)
      .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
    if (t.startsWith('### ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<h4>' + inline(t.slice(4)) + '</h4>');
    } else if (t.startsWith('## ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<h3>' + inline(t.slice(3)) + '</h3>');
    } else if (t.startsWith('# ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<h2>' + inline(t.slice(2)) + '</h2>');
    } else if (t.startsWith('> ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<blockquote>' + inline(t.slice(2)) + '</blockquote>');
    } else if (/^[-*+]\s+/.test(t)) {
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push('<li>' + inline(t.replace(/^[-*+]\s+/, '')) + '</li>');
    } else {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<p>' + inline(t) + '</p>');
    }
  }
  if (inList) out.push('</ul>');
  return '<div class="sim-md">' + out.join('') + '</div>';
}

export function extractErrorMessage(err) {
  if (!err) return '未知错误';
  if (err.payload && typeof err.payload === 'object') {
    return String(err.payload.detail || err.payload.error || err.payload.message || err.message || '请求失败');
  }
  return String(err.message || err);
}
