// 预警页 · 纯工具函数与轻量 DOM 构造（import 期零 DOM 副作用，Browser + Node 通用）。

export function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

export function finiteNum(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtNum(v, d = 2, empty = '—') {
  const n = finiteNum(v);
  return n === null ? empty : n.toFixed(d);
}

export function fmtSignedPct(v, d = 1, empty = '—') {
  const n = finiteNum(v);
  if (n === null) return empty;
  return (n > 0 ? '+' : '') + n.toFixed(d) + '%';
}

export function t8(v) {
  const s = String(v == null ? '' : v);
  const m = s.match(/(\d{2}:\d{2}:\d{2})/);
  return m ? m[1] : (s || '—');
}

export function ageText(sec) {
  const n = finiteNum(sec);
  if (n === null || n < 0) return '—';
  if (n < 60) return Math.round(n) + ' 秒前';
  if (n < 3600) return Math.floor(n / 60) + ' 分钟前';
  return (n / 3600).toFixed(1) + ' 小时前';
}

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  if (/^92\d{4}$/.test(s)) return s + '.BJ';
  const head = s.charAt(0);
  if (head === '6' || head === '5') return s + '.SH';
  if (head === '4' || head === '8') return s + '.BJ';
  if (head === '9') return s + '.SH';
  return s + '.SZ';
}

export function el(tag, cls, txt) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (txt != null) node.textContent = String(txt);
  return node;
}

export function div(cls, txt) {
  return el('div', cls, txt);
}

export function btn(label, cls, act, data) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'al-btn' + (cls ? ' ' + cls : '');
  b.textContent = label;
  if (data) {
    Object.entries(data).forEach(([k, v]) => {
      if (v !== undefined && v !== null) b.dataset[k] = String(v);
    });
  }
  if (act) b.dataset.act = act;
  return b;
}
